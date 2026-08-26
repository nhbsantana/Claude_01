import datetime
import json
from typing import List, Optional

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import Nota, Parcela, ClassificacaoOpcoes, ItemNota
from gestao_rural.nota_parser import ItemNotaImport, parse_nota_fiscal
from gestao_rural.components.layout import page_layout
from gestao_rural.pages.itens_nota import UNIDADES, ItemNotaState, itens_nota_dialog

FORMAS_PAGAMENTO = ["Pix", "Dinheiro", "Cartão de Crédito", "Boleto", "Transferência"]


# ── Helpers ────────────────────────────────────────────────────────────────────

def _parse_ids(val) -> list:
    """Garante que campos JSON do SQLite sejam sempre lista Python."""
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return []
    return []


def _add_months(base: datetime.date, months: int) -> datetime.date:
    total = base.month - 1 + months
    year = base.year + total // 12
    month = total % 12 + 1
    day = min(base.day, 28)
    return datetime.date(year, month, day)


def _compute_status(parcelas: list, hoje: str) -> str:
    if not parcelas:
        return "em dia"
    if all(p.id_financeiro is not None for p in parcelas):
        return "quitado"
    if any(
        p.id_financeiro is None and p.data_vencimento and p.data_vencimento < hoje
        for p in parcelas
    ):
        return "vencido"
    return "pendente"


# ── Pydantic models (para estado Reflex) ───────────────────────────────────────

class ContabilRecord(BaseModel):
    id: int = 0
    data: str = ""
    num_nota: str = ""
    fornecedor: str = ""
    valor: float = 0.0
    classificacao_1: str = ""
    classificacao_2: str = ""
    classificacao_3: str = ""
    classificacao_4: str = ""
    responsavel: str = ""
    reembolsado: bool = False
    quitado: bool = False
    status: str = "em dia"
    observacao: str = ""
    forma_pagamento: str = ""
    tipo_pagamento: str = "à vista"
    ids_parcela: List[int] = []


class ParcelaRecord(BaseModel):
    id: int = 0
    num_parcela: int = 1
    total_parcelas: int = 1
    data_vencimento: str = ""
    valor: float = 0.0
    pago: bool = False
    vencido: bool = False


# ── State ──────────────────────────────────────────────────────────────────────

class ContabilState(AuthState):
    records: List[ContabilRecord] = []
    opcoes_1: List[str] = []
    opcoes_2: List[str] = []
    opcoes_3: List[str] = []
    opcoes_4: List[str] = []

    filtro_data_inicio: str = ""
    filtro_data_fim: str = ""
    filtro_fornecedor: str = ""
    filtro_valor_min: str = ""
    filtro_valor_max: str = ""
    show_all: bool = False

    total_geral: float = 0.0
    total_mes: float = 0.0
    total_ano: float = 0.0

    # --- Importação de nota fiscal ---
    nota_import_dialog_open: bool = False
    nota_import_step: str = "upload"
    nota_import_error: str = ""
    nota_import_items: List[ItemNotaImport] = []

    nota_h_data: str = ""
    nota_h_num_nota: str = ""
    nota_h_fornecedor: str = ""
    nota_h_valor: str = "0"
    nota_h_forma_pagamento: str = ""
    nota_h_observacao: str = ""

    nota_edit_idx: int = -1
    nota_edit_produto: str = ""
    nota_edit_quantidade: str = "1"
    nota_edit_unidade: str = "un"
    nota_edit_preco_unitario: str = "0"
    nota_edit_observacao: str = ""

    @rx.var
    def total_geral_fmt(self) -> str:
        return f"R$ {self.total_geral:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_mes_fmt(self) -> str:
        return f"R$ {self.total_mes:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_ano_fmt(self) -> str:
        return f"R$ {self.total_ano:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    dialog_open: bool = False
    editing_id: int = 0
    editing_parcelas: List[ParcelaRecord] = []

    f_data: str = ""
    f_num_nota: str = ""
    f_fornecedor: str = ""
    f_valor: str = "0"
    f_observacao: str = ""
    f_forma_pagamento: str = ""
    f_responsavel: str = ""
    f_reembolsado: bool = False
    f_classificacao_1: str = ""
    f_classificacao_2: str = ""
    f_classificacao_3: str = ""
    f_classificacao_4: str = ""
    f_tipo_pagamento: str = "à vista"
    f_data_vencimento: str = ""
    f_num_parcelas: int = 2
    f_data_primeira_parcela: str = ""

    def toggle_show_all(self):
        self.show_all = not self.show_all

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_opcoes()
        self._load_records()

    def _load_opcoes(self):
        with rx.session() as session:
            for i in range(1, 5):
                opcoes = session.exec(
                    select(ClassificacaoOpcoes).where(
                        ClassificacaoOpcoes.campo == f"classificacao_{i}"
                    )
                ).all()
                setattr(self, f"opcoes_{i}", [o.valor for o in opcoes])

    def _load_records(self):
        hoje = datetime.date.today()
        mes_atual = hoje.strftime("%Y-%m")
        ano_atual = hoje.strftime("%Y")
        hoje_str = hoje.isoformat()

        with rx.session() as session:
            all_rows = session.exec(select(Nota)).all()
            self.total_geral = sum(r.valor_total for r in all_rows)
            self.total_mes = sum(r.valor_total for r in all_rows if r.data.startswith(mes_atual))
            self.total_ano = sum(r.valor_total for r in all_rows if r.data.startswith(ano_atual))

            query = select(Nota)
            if self.filtro_data_inicio:
                query = query.where(Nota.data >= self.filtro_data_inicio)
            if self.filtro_data_fim:
                query = query.where(Nota.data <= self.filtro_data_fim)
            if self.filtro_fornecedor:
                query = query.where(Nota.fornecedor.ilike(f"%{self.filtro_fornecedor}%"))
            if self.filtro_valor_min:
                try:
                    query = query.where(
                        Nota.valor_total >= float(self.filtro_valor_min.replace(",", "."))
                    )
                except ValueError:
                    pass
            if self.filtro_valor_max:
                try:
                    query = query.where(
                        Nota.valor_total <= float(self.filtro_valor_max.replace(",", "."))
                    )
                except ValueError:
                    pass
            query = query.order_by(Nota.data.desc())
            rows = session.exec(query).all()

            c_ids = [r.id_nota for r in rows if r.id_nota]
            parcelas_map: dict = {}
            if c_ids:
                for p in session.exec(
                    select(Parcela).where(Parcela.id_nota.in_(c_ids))
                ).all():
                    parcelas_map.setdefault(p.id_nota, []).append(p)

            self.records = [
                ContabilRecord(
                    id=r.id_nota or 0,
                    data=r.data,
                    num_nota=r.num_nota,
                    fornecedor=r.fornecedor,
                    valor=r.valor_total,
                    classificacao_1="",
                    classificacao_2="",
                    classificacao_3="",
                    classificacao_4="",
                    responsavel=r.responsavel,
                    reembolsado=r.reembolsado,
                    quitado=r.quitado,
                    status=_compute_status(parcelas_map.get(r.id_nota, []), hoje_str),
                    observacao=r.observacao,
                    forma_pagamento=r.forma_pagamento,
                    tipo_pagamento=r.tipo_pagamento,
                    ids_parcela=_parse_ids(r.ids_parcela),
                )
                for r in rows
            ]

    def _recalculate_quitado(self, nota_id: int, session):
        c = session.get(Nota, nota_id)
        if not c:
            return
        parcelas = session.exec(
            select(Parcela).where(Parcela.id_nota == nota_id)
        ).all()
        c.quitado = bool(parcelas) and all(p.id_financeiro is not None for p in parcelas)
        session.add(c)

    def _build_parcelas(self, nota_id: int, valor: float) -> list:
        if self.f_tipo_pagamento == "à vista":
            return [Parcela(
                id_nota=nota_id,
                num_parcela=1,
                total_parcelas=1,
                data_vencimento=self.f_data,
                valor=valor,
            )]
        elif self.f_tipo_pagamento == "à prazo":
            return [Parcela(
                id_nota=nota_id,
                num_parcela=1,
                total_parcelas=1,
                data_vencimento=self.f_data_vencimento or self.f_data,
                valor=valor,
            )]
        elif self.f_tipo_pagamento == "parcelado":
            n = max(2, self.f_num_parcelas)
            valor_parcela = round(valor / n, 2)
            try:
                base = datetime.date.fromisoformat(self.f_data_primeira_parcela or self.f_data)
            except ValueError:
                base = datetime.date.fromisoformat(self.f_data)
            return [
                Parcela(
                    id_nota=nota_id,
                    num_parcela=i + 1,
                    total_parcelas=n,
                    data_vencimento=_add_months(base, i).isoformat(),
                    valor=valor_parcela,
                )
                for i in range(n)
            ]
        return []

    def set_filtro_data_inicio(self, v: str): self.filtro_data_inicio = v
    def set_filtro_data_fim(self, v: str): self.filtro_data_fim = v
    def set_filtro_fornecedor(self, v: str): self.filtro_fornecedor = v
    def set_filtro_valor_min(self, v: str): self.filtro_valor_min = v
    def set_filtro_valor_max(self, v: str): self.filtro_valor_max = v

    def aplicar_filtros(self): self._load_records()

    def limpar_filtros(self):
        self.filtro_data_inicio = ""
        self.filtro_data_fim = ""
        self.filtro_fornecedor = ""
        self.filtro_valor_min = ""
        self.filtro_valor_max = ""
        self._load_records()

    def open_new(self):
        self.editing_id = 0
        self.editing_parcelas = []
        self.f_data = datetime.date.today().isoformat()
        self.f_num_nota = ""
        self.f_fornecedor = ""
        self.f_valor = "0"
        self.f_observacao = ""
        self.f_forma_pagamento = ""
        self.f_responsavel = ""
        self.f_reembolsado = False
        self.f_classificacao_1 = ""
        self.f_classificacao_2 = ""
        self.f_classificacao_3 = ""
        self.f_classificacao_4 = ""
        self.f_tipo_pagamento = "à vista"
        self.f_data_vencimento = ""
        self.f_num_parcelas = 2
        self.f_data_primeira_parcela = ""
        self.dialog_open = True

    def open_edit(self, rec: ContabilRecord):
        hoje_str = datetime.date.today().isoformat()
        self.editing_id = rec.id
        self.f_data = rec.data
        self.f_num_nota = rec.num_nota
        self.f_fornecedor = rec.fornecedor
        self.f_valor = str(rec.valor)
        self.f_observacao = rec.observacao
        self.f_forma_pagamento = rec.forma_pagamento
        self.f_responsavel = rec.responsavel
        self.f_reembolsado = rec.reembolsado
        self.f_classificacao_1 = rec.classificacao_1
        self.f_classificacao_2 = rec.classificacao_2
        self.f_classificacao_3 = rec.classificacao_3
        self.f_classificacao_4 = rec.classificacao_4
        self.f_tipo_pagamento = rec.tipo_pagamento
        self.f_data_vencimento = ""
        self.f_num_parcelas = 2
        self.f_data_primeira_parcela = ""

        with rx.session() as session:
            parcelas = session.exec(
                select(Parcela)
                .where(Parcela.id_nota == rec.id)
                .order_by(Parcela.num_parcela)
            ).all()
            self.editing_parcelas = [
                ParcelaRecord(
                    id=p.id_parcela or 0,
                    num_parcela=p.num_parcela,
                    total_parcelas=p.total_parcelas,
                    data_vencimento=p.data_vencimento,
                    valor=p.valor,
                    pago=p.id_financeiro is not None,
                    vencido=(
                        p.id_financeiro is None
                        and bool(p.data_vencimento)
                        and p.data_vencimento < hoje_str
                    ),
                )
                for p in parcelas
            ]
        self.dialog_open = True

    def close_dialog(self):
        self.dialog_open = False

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def set_f_data(self, v: str): self.f_data = v
    def set_f_num_nota(self, v: str): self.f_num_nota = v
    def set_f_fornecedor(self, v: str): self.f_fornecedor = v
    def set_f_valor(self, v: str): self.f_valor = v
    def set_f_observacao(self, v: str): self.f_observacao = v
    def set_f_forma_pagamento(self, v: str): self.f_forma_pagamento = v
    def set_f_responsavel(self, v: str): self.f_responsavel = v
    def set_f_reembolsado(self, v: bool): self.f_reembolsado = v
    def set_f_classificacao_1(self, v: str): self.f_classificacao_1 = v
    def set_f_classificacao_2(self, v: str): self.f_classificacao_2 = v
    def set_f_classificacao_3(self, v: str): self.f_classificacao_3 = v
    def set_f_classificacao_4(self, v: str): self.f_classificacao_4 = v
    def set_f_tipo_pagamento(self, v: str): self.f_tipo_pagamento = v
    def set_f_data_vencimento(self, v: str): self.f_data_vencimento = v
    def set_f_data_primeira_parcela(self, v: str): self.f_data_primeira_parcela = v

    def set_f_num_parcelas(self, v: str):
        try:
            self.f_num_parcelas = max(2, int(v))
        except ValueError:
            pass

    def save(self):
        try:
            valor = float(self.f_valor.replace(",", "."))
        except ValueError:
            return

        with rx.session() as session:
            if self.editing_id:
                rec = session.get(Nota, self.editing_id)
                if rec:
                    rec.data = self.f_data
                    rec.num_nota = self.f_num_nota
                    rec.fornecedor = self.f_fornecedor
                    rec.valor_total = valor
                    rec.observacao = self.f_observacao
                    rec.forma_pagamento = self.f_forma_pagamento
                    rec.responsavel = self.f_responsavel
                    rec.reembolsado = self.f_reembolsado
                    rec.tipo_pagamento = self.f_tipo_pagamento
                    session.add(rec)
                    session.commit()
                    self._recalculate_quitado(self.editing_id, session)
                    session.commit()
            else:
                rec = Nota(
                    data=self.f_data,
                    num_nota=self.f_num_nota,
                    fornecedor=self.f_fornecedor,
                    valor_total=valor,
                    observacao=self.f_observacao,
                    forma_pagamento=self.f_forma_pagamento,
                    tipo_pagamento=self.f_tipo_pagamento,
                    responsavel=self.f_responsavel,
                    reembolsado=self.f_reembolsado,
                    ids_parcela=[],
                )
                session.add(rec)
                session.commit()
                session.refresh(rec)
                nota_id = rec.id_nota or 0

                parcelas = self._build_parcelas(nota_id, valor)
                for p in parcelas:
                    session.add(p)
                session.commit()
                for p in parcelas:
                    session.refresh(p)

                rec.ids_parcela = [p.id_parcela for p in parcelas if p.id_parcela]
                session.add(rec)
                session.commit()
                self._recalculate_quitado(nota_id, session)
                session.commit()

        self.dialog_open = False
        self._load_records()

    def delete(self, rec_id: int):
        with rx.session() as session:
            for p in session.exec(select(Parcela).where(Parcela.id_nota == rec_id)).all():
                session.delete(p)
            rec = session.get(Nota, rec_id)
            if rec:
                session.delete(rec)
            session.commit()
        self._load_records()

    # --- Handlers de importação de nota fiscal ---

    def open_nota_import(self):
        self.nota_import_step = "upload"
        self.nota_import_error = ""
        self.nota_import_items = []
        self.nota_h_data = ""
        self.nota_h_num_nota = ""
        self.nota_h_fornecedor = ""
        self.nota_h_valor = "0"
        self.nota_h_forma_pagamento = ""
        self.nota_h_observacao = ""
        self.nota_edit_idx = -1
        self.nota_import_dialog_open = True

    def set_nota_import_dialog_open(self, v: bool):
        self.nota_import_dialog_open = v
        if not v:
            self.nota_import_step = "upload"
            self.nota_import_items = []
            self.nota_import_error = ""
            self.nota_edit_idx = -1

    def set_nota_import_step(self, v: str):
        self.nota_import_step = v

    async def handle_nota_upload(self, files: list[rx.UploadFile]):
        if not files:
            return
        self.nota_import_step = "loading"
        yield
        try:
            data = await files[0].read()
            result = parse_nota_fiscal(data)
            self.nota_h_data = result.data
            self.nota_h_num_nota = result.num_nota
            self.nota_h_fornecedor = result.fornecedor
            self.nota_h_valor = str(result.valor_total)
            self.nota_h_forma_pagamento = result.forma_pagamento
            self.nota_h_observacao = result.observacao
            self.nota_import_items = result.itens
            self.nota_import_step = "preview"
        except Exception as e:
            self.nota_import_error = str(e)
            self.nota_import_step = "upload"

    def toggle_nota_item(self, idx: int):
        for item in self.nota_import_items:
            if item.idx == idx:
                item.selecionado = not item.selecionado
        self.nota_import_items = list(self.nota_import_items)

    def start_edit_nota_item(self, idx: int):
        for item in self.nota_import_items:
            if item.idx == idx:
                self.nota_edit_idx = idx
                self.nota_edit_produto = item.produto
                self.nota_edit_quantidade = str(item.quantidade)
                self.nota_edit_unidade = item.unidade
                self.nota_edit_preco_unitario = str(item.preco_unitario)
                self.nota_edit_observacao = item.observacao
                break

    def cancel_edit_nota_item(self):
        self.nota_edit_idx = -1

    def save_edit_nota_item(self):
        try:
            qtd = float(self.nota_edit_quantidade.replace(",", "."))
            preco = float(self.nota_edit_preco_unitario.replace(",", "."))
            total = round(qtd * preco, 2)
        except ValueError:
            return
        for item in self.nota_import_items:
            if item.idx == self.nota_edit_idx:
                item.produto = self.nota_edit_produto.strip()
                item.quantidade = qtd
                item.unidade = self.nota_edit_unidade
                item.preco_unitario = preco
                item.valor_total = total
                item.observacao = self.nota_edit_observacao
                break
        self.nota_import_items = list(self.nota_import_items)
        self.nota_edit_idx = -1

    def confirmar_nota_import(self):
        try:
            valor = float(self.nota_h_valor.replace(",", "."))
        except ValueError:
            valor = 0.0

        data_nota = self.nota_h_data or datetime.date.today().isoformat()

        with rx.session() as session:
            rec = Nota(
                data=data_nota,
                num_nota=self.nota_h_num_nota,
                fornecedor=self.nota_h_fornecedor,
                valor_total=valor,
                observacao=self.nota_h_observacao,
                forma_pagamento=self.nota_h_forma_pagamento,
                tipo_pagamento="à vista",
                responsavel="",
                reembolsado=False,
                ids_parcela=[],
            )
            session.add(rec)
            session.commit()
            session.refresh(rec)
            nota_id = rec.id_nota or 0

            parcela = Parcela(
                id_nota=nota_id,
                num_parcela=1,
                total_parcelas=1,
                data_vencimento=data_nota,
                valor=valor,
            )
            session.add(parcela)
            session.commit()
            session.refresh(parcela)
            rec.ids_parcela = [parcela.id_parcela]
            session.add(rec)

            for item in self.nota_import_items:
                if item.selecionado and item.produto.strip():
                    session.add(ItemNota(
                        id_nota=nota_id,
                        data=data_nota,
                        num_nota=self.nota_h_num_nota,
                        produto=item.produto,
                        fornecedor=self.nota_h_fornecedor,
                        quantidade=item.quantidade,
                        unidade=item.unidade,
                        preco_unitario=item.preco_unitario,
                        valor_total=item.valor_total,
                        observacao=item.observacao,
                    ))
            session.commit()

        self.nota_import_dialog_open = False
        self.nota_import_items = []
        self._load_records()

    def set_nota_h_data(self, v: str): self.nota_h_data = v
    def set_nota_h_num_nota(self, v: str): self.nota_h_num_nota = v
    def set_nota_h_fornecedor(self, v: str): self.nota_h_fornecedor = v
    def set_nota_h_valor(self, v: str): self.nota_h_valor = v
    def set_nota_h_forma_pagamento(self, v: str): self.nota_h_forma_pagamento = v
    def set_nota_h_observacao(self, v: str): self.nota_h_observacao = v
    def set_nota_edit_produto(self, v: str): self.nota_edit_produto = v
    def set_nota_edit_quantidade(self, v: str): self.nota_edit_quantidade = v
    def set_nota_edit_unidade(self, v: str): self.nota_edit_unidade = v
    def set_nota_edit_preco_unitario(self, v: str): self.nota_edit_preco_unitario = v
    def set_nota_edit_observacao(self, v: str): self.nota_edit_observacao = v


# ── UI ─────────────────────────────────────────────────────────────────────────

def _bool_badge(value: bool, true_label: str, false_label: str) -> rx.Component:
    return rx.cond(
        value,
        rx.badge(true_label, color_scheme="green", variant="soft"),
        rx.badge(false_label, color_scheme="gray", variant="soft"),
    )


def _status_badge(status: rx.Var) -> rx.Component:
    return rx.match(
        status,
        ("quitado", rx.badge("Quitado", color_scheme="green", variant="soft")),
        ("vencido", rx.badge("Vencido!", color_scheme="red", variant="soft")),
        rx.badge("Em dia", color_scheme="amber", variant="soft"),
    )


def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _parcela_row(p: ParcelaRecord) -> rx.Component:
    return rx.hstack(
        rx.text(
            "Parc. " + p.num_parcela.to_string() + "/" + p.total_parcelas.to_string(),
            size="1",
            width="70px",
        ),
        rx.text(p.data_vencimento, size="1", color="#475569", width="90px"),
        rx.text("R$ " + p.valor.to_string(), size="1", font_weight="500", width="90px"),
        rx.cond(
            p.pago,
            rx.badge("Pago", color_scheme="green", size="1", variant="soft"),
            rx.cond(
                p.vencido,
                rx.badge("Vencido", color_scheme="red", size="1", variant="soft"),
                rx.badge("Em dia", color_scheme="amber", size="1", variant="soft"),
            ),
        ),
        spacing="2",
        align="center",
        width="100%",
    )


def _contabil_form() -> rx.Component:
    return rx.vstack(
        rx.grid(
            _form_field(
                "Data",
                rx.input(
                    type="date",
                    value=ContabilState.f_data,
                    on_change=ContabilState.set_f_data,
                    width="100%",
                ),
            ),
            _form_field(
                "Nº Nota",
                rx.input(
                    placeholder="Número da nota",
                    value=ContabilState.f_num_nota,
                    on_change=ContabilState.set_f_num_nota,
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Fornecedor",
                rx.input(
                    placeholder="Nome do fornecedor",
                    value=ContabilState.f_fornecedor,
                    on_change=ContabilState.set_f_fornecedor,
                    width="100%",
                ),
            ),
            _form_field(
                "Valor (R$)",
                rx.input(
                    placeholder="0.00",
                    value=ContabilState.f_valor,
                    on_change=ContabilState.set_f_valor,
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Classificação 1",
                rx.select(
                    ContabilState.opcoes_1,
                    value=ContabilState.f_classificacao_1,
                    on_change=ContabilState.set_f_classificacao_1,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            _form_field(
                "Classificação 2",
                rx.select(
                    ContabilState.opcoes_2,
                    value=ContabilState.f_classificacao_2,
                    on_change=ContabilState.set_f_classificacao_2,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            _form_field(
                "Classificação 3",
                rx.select(
                    ContabilState.opcoes_3,
                    value=ContabilState.f_classificacao_3,
                    on_change=ContabilState.set_f_classificacao_3,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            _form_field(
                "Classificação 4",
                rx.select(
                    ContabilState.opcoes_4,
                    value=ContabilState.f_classificacao_4,
                    on_change=ContabilState.set_f_classificacao_4,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Forma de Pagamento",
                rx.select(
                    FORMAS_PAGAMENTO,
                    value=ContabilState.f_forma_pagamento,
                    on_change=ContabilState.set_f_forma_pagamento,
                    placeholder="Selecionar...", width="100%",
                ),
            ),
            _form_field(
                "Responsável",
                rx.input(
                    placeholder="Nome do responsável",
                    value=ContabilState.f_responsavel,
                    on_change=ContabilState.set_f_responsavel,
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        _form_field(
            "Observação",
            rx.text_area(
                placeholder="Observações adicionais...",
                value=ContabilState.f_observacao,
                on_change=ContabilState.set_f_observacao,
                width="100%",
                rows="2",
            ),
        ),
        rx.hstack(
            rx.checkbox(
                "Reembolsado",
                checked=ContabilState.f_reembolsado,
                on_change=ContabilState.set_f_reembolsado,
            ),
            spacing="2",
        ),
        rx.separator(width="100%"),
        # --- Tipo de pagamento e parcelas ---
        _form_field(
            "Tipo de Pagamento",
            rx.select(
                ["à vista", "à prazo", "parcelado"],
                value=ContabilState.f_tipo_pagamento,
                on_change=ContabilState.set_f_tipo_pagamento,
                width="100%",
            ),
        ),
        rx.cond(
            ContabilState.f_tipo_pagamento == "à prazo",
            _form_field(
                "Data de Vencimento",
                rx.input(
                    type="date",
                    value=ContabilState.f_data_vencimento,
                    on_change=ContabilState.set_f_data_vencimento,
                    width="100%",
                ),
            ),
            rx.box(),
        ),
        rx.cond(
            ContabilState.f_tipo_pagamento == "parcelado",
            rx.grid(
                _form_field(
                    "Nº de Parcelas",
                    rx.input(
                        type="number",
                        min="2",
                        value=ContabilState.f_num_parcelas.to_string(),
                        on_change=ContabilState.set_f_num_parcelas,
                        width="100%",
                    ),
                ),
                _form_field(
                    "Data da 1ª Parcela",
                    rx.input(
                        type="date",
                        value=ContabilState.f_data_primeira_parcela,
                        on_change=ContabilState.set_f_data_primeira_parcela,
                        width="100%",
                    ),
                ),
                columns="2",
                spacing="3",
                width="100%",
            ),
            rx.box(),
        ),
        # --- Parcelas existentes (apenas no modo edição) ---
        rx.cond(
            ContabilState.editing_id > 0,
            rx.box(
                rx.text(
                    "Parcelas cadastradas",
                    size="1",
                    font_weight="500",
                    color="#1e293b",
                    margin_bottom="6px",
                ),
                rx.cond(
                    ContabilState.editing_parcelas.length() > 0,
                    rx.vstack(
                        rx.foreach(ContabilState.editing_parcelas, _parcela_row),
                        spacing="1",
                        padding="0.5em",
                        border="1px solid #e2e8f0",
                        border_radius="6px",
                        max_height="140px",
                        overflow_y="auto",
                    ),
                    rx.text("Nenhuma parcela encontrada.", size="1", color="#94a3b8"),
                ),
                width="100%",
            ),
            rx.box(),
        ),
        spacing="3",
        width="100%",
    )


def _table_row(rec: ContabilRecord) -> rx.Component:
    _hidden = rx.cond(ContabilState.show_all, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(
            rx.text(rec.id.to_string(), size="1", color="#94a3b8"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(rec.data, white_space="nowrap"),
        rx.table.cell(rec.num_nota, white_space="nowrap"),
        rx.table.cell(rec.fornecedor, white_space="nowrap"),
        rx.table.cell(
            rx.text(rx.cond(rec.valor > 0, f"R$ {rec.valor:.2f}", "—"), size="2"),
            white_space="nowrap",
        ),
        rx.table.cell(rec.classificacao_1, white_space="nowrap"),
        rx.table.cell(rec.classificacao_2, white_space="nowrap"),
        rx.table.cell(rec.classificacao_3, white_space="nowrap"),
        rx.table.cell(rec.classificacao_4, white_space="nowrap"),
        rx.table.cell(_bool_badge(rec.reembolsado, "Sim", "Não"), white_space="nowrap"),
        rx.table.cell(rx.badge(rec.tipo_pagamento, variant="outline", size="1"), white_space="nowrap"),
        rx.table.cell(_status_badge(rec.status), white_space="nowrap"),
        rx.table.cell(
            rx.text(rec.responsavel, size="2", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            _bool_badge(rec.quitado, "Sim", "Não"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.badge(rec.forma_pagamento, variant="outline", size="1"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(rec.observacao, size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(rec.ids_parcela.to_string(), size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("package", size=14),
                    variant="ghost",
                    color_scheme="violet",
                    size="1",
                    title="Ver produtos",
                    on_click=lambda: ItemNotaState.open_for_nota(
                        rec.id, rec.num_nota, rec.fornecedor, rec.data
                    ),
                ),
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost",
                    color_scheme="blue",
                    size="1",
                    on_click=lambda: ContabilState.open_edit(rec),
                ),
                rx.icon_button(
                    rx.icon("trash-2", size=14),
                    variant="ghost",
                    color_scheme="red",
                    size="1",
                    on_click=lambda: ContabilState.delete(rec.id),
                ),
                spacing="1",
            )
        ),
    )


def _kpi_card(title: str, value: rx.Var, icon: str, color: str) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text(title, size="2", color="#475569"),
                rx.spacer(),
                rx.icon(icon, size=16, color=color),
            ),
            rx.text(value, size="6", font_weight="700", color="#1e293b"),
        ),
        background="white",
        padding="1.25em",
        width="100%",
    )


def _nota_import_item_row(item: ItemNotaImport) -> rx.Component:
    return rx.table.row(
        rx.table.cell(
            rx.checkbox(
                checked=item.selecionado,
                on_change=lambda _: ContabilState.toggle_nota_item(item.idx),
            )
        ),
        rx.table.cell(rx.text(item.produto, size="1", font_weight="500")),
        rx.table.cell(rx.text(item.quantidade.to_string(), size="1")),
        rx.table.cell(rx.badge(item.unidade, variant="soft", size="1")),
        rx.table.cell(rx.text("R$ " + item.preco_unitario.to_string(), size="1")),
        rx.table.cell(rx.text("R$ " + item.valor_total.to_string(), size="1", font_weight="600")),
        rx.table.cell(
            rx.icon_button(
                rx.icon("pencil", size=12),
                variant="ghost",
                color_scheme="blue",
                size="1",
                title="Editar item",
                on_click=lambda: ContabilState.start_edit_nota_item(item.idx),
            )
        ),
    )


def _nota_import_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.trigger(
            rx.button(
                rx.icon("scan-text", size=16),
                "Importar Nota Fiscal",
                on_click=ContabilState.open_nota_import,
                color_scheme="violet",
                variant="soft",
            ),
        ),
        rx.dialog.content(
            rx.dialog.title("Importar Nota Fiscal"),
            rx.cond(
                ContabilState.nota_import_step == "upload",
                rx.vstack(
                    rx.cond(
                        ContabilState.nota_import_error != "",
                        rx.callout(
                            ContabilState.nota_import_error,
                            icon="circle-alert",
                            color="red",
                            variant="soft",
                            width="100%",
                        ),
                        rx.box(),
                    ),
                    rx.upload(
                        rx.vstack(
                            rx.icon("upload", size=36, color="#94a3b8"),
                            rx.text("Arraste o arquivo ou clique para selecionar", size="3", color="#475569"),
                            rx.text("PDF, JPG ou PNG — DANFE, NFS-e, cupom fiscal, foto de nota", size="1", color="#94a3b8"),
                            align="center",
                            spacing="2",
                            padding="2em",
                        ),
                        id="nota_upload",
                        accept={"application/pdf": [".pdf"], "image/jpeg": [".jpg", ".jpeg"], "image/png": [".png"]},
                        max_files=1,
                        border="2px dashed #e2e8f0",
                        border_radius="8px",
                        width="100%",
                        cursor="pointer",
                        _hover={"border_color": "#94a3b8", "background": "#f8fafc"},
                    ),
                    rx.cond(
                        rx.selected_files("nota_upload").length() > 0,
                        rx.hstack(
                            rx.icon("file-check", size=14, color="#16a34a"),
                            rx.text(
                                rx.selected_files("nota_upload")[0],
                                size="2", color="#1e293b", font_weight="500",
                            ),
                            spacing="2", align="center",
                            padding="0.5em 0.75em",
                            background="#f0fdf4",
                            border="1px solid #86efac",
                            border_radius="6px",
                            width="100%",
                        ),
                        rx.box(),
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button("Cancelar", variant="soft", color_scheme="gray",
                                  on_click=ContabilState.set_nota_import_dialog_open(False)),
                        rx.button(
                            rx.icon("scan", size=14), "Processar", color_scheme="violet",
                            on_click=ContabilState.handle_nota_upload(
                                rx.upload_files(upload_id="nota_upload")
                            ),
                        ),
                        spacing="2",
                        margin_top="1em",
                        width="100%",
                    ),
                    spacing="3",
                    width="100%",
                ),
            ),
            rx.cond(
                ContabilState.nota_import_step == "loading",
                rx.vstack(
                    rx.spinner(size="3"),
                    rx.text("Analisando a nota fiscal com IA...", size="3", color="#475569"),
                    align="center",
                    padding="3em",
                    spacing="3",
                ),
            ),
            rx.cond(
                ContabilState.nota_import_step == "preview",
                rx.vstack(
                    rx.box(
                        rx.text("Dados da Nota", size="2", font_weight="600", color="#1e293b", margin_bottom="0.75em"),
                        rx.grid(
                            rx.box(
                                rx.text("Data", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(type="date", value=ContabilState.nota_h_data,
                                         on_change=ContabilState.set_nota_h_data, width="100%", size="2"),
                                width="100%",
                            ),
                            rx.box(
                                rx.text("Nº Nota", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(placeholder="Número da nota", value=ContabilState.nota_h_num_nota,
                                         on_change=ContabilState.set_nota_h_num_nota, width="100%", size="2"),
                                width="100%",
                            ),
                            rx.box(
                                rx.text("Fornecedor", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(placeholder="Nome do fornecedor", value=ContabilState.nota_h_fornecedor,
                                         on_change=ContabilState.set_nota_h_fornecedor, width="100%", size="2"),
                                width="100%",
                            ),
                            rx.box(
                                rx.text("Valor Total (R$)", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(placeholder="0.00", value=ContabilState.nota_h_valor,
                                         on_change=ContabilState.set_nota_h_valor, width="100%", size="2"),
                                width="100%",
                            ),
                            rx.box(
                                rx.text("Forma de Pagamento", size="1", color="#475569", margin_bottom="3px"),
                                rx.select(
                                    FORMAS_PAGAMENTO,
                                    value=ContabilState.nota_h_forma_pagamento,
                                    on_change=ContabilState.set_nota_h_forma_pagamento,
                                    placeholder="Selecionar...", width="100%", size="2",
                                ),
                                width="100%",
                            ),
                            rx.box(
                                rx.text("Observação", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(placeholder="Observações...", value=ContabilState.nota_h_observacao,
                                         on_change=ContabilState.set_nota_h_observacao, width="100%", size="2"),
                                width="100%",
                            ),
                            columns="2",
                            spacing="3",
                            width="100%",
                        ),
                        padding="0.75em",
                        background="#f8fafc",
                        border="1px solid #e2e8f0",
                        border_radius="6px",
                        width="100%",
                    ),
                    rx.hstack(
                        rx.text("Itens da Nota", size="2", font_weight="600", color="#1e293b"),
                        rx.text(ContabilState.nota_import_items.length().to_string() + " item(s)",
                                size="1", color="#64748b"),
                        spacing="3",
                        align="center",
                    ),
                    rx.box(
                        rx.table.root(
                            rx.table.header(
                                rx.table.row(
                                    rx.table.column_header_cell("✓", color="#334155"),
                                    rx.table.column_header_cell("Produto", color="#334155"),
                                    rx.table.column_header_cell("Qtd", color="#334155"),
                                    rx.table.column_header_cell("Un", color="#334155"),
                                    rx.table.column_header_cell("P. Unit.", color="#334155"),
                                    rx.table.column_header_cell("Total", color="#334155"),
                                    rx.table.column_header_cell("", color="#334155"),
                                )
                            ),
                            rx.table.body(
                                rx.foreach(ContabilState.nota_import_items, _nota_import_item_row)
                            ),
                            width="100%",
                        ),
                        max_height="220px",
                        overflow_y="auto",
                        border="1px solid #e2e8f0",
                        border_radius="6px",
                        width="100%",
                    ),
                    rx.cond(
                        ContabilState.nota_edit_idx >= 0,
                        rx.box(
                            rx.separator(width="100%", margin_y="0.5em"),
                            rx.text("Editar Item", size="2", font_weight="600", color="#1e293b", margin_bottom="0.5em"),
                            rx.grid(
                                rx.box(
                                    rx.text("Produto *", size="1", color="#475569", margin_bottom="3px"),
                                    rx.input(value=ContabilState.nota_edit_produto,
                                             on_change=ContabilState.set_nota_edit_produto, width="100%", size="2"),
                                    width="100%",
                                ),
                                rx.box(
                                    rx.text("Quantidade", size="1", color="#475569", margin_bottom="3px"),
                                    rx.input(value=ContabilState.nota_edit_quantidade,
                                             on_change=ContabilState.set_nota_edit_quantidade, width="100%", size="2"),
                                    width="100%",
                                ),
                                rx.box(
                                    rx.text("Unidade", size="1", color="#475569", margin_bottom="3px"),
                                    rx.select(UNIDADES, value=ContabilState.nota_edit_unidade,
                                              on_change=ContabilState.set_nota_edit_unidade, width="100%", size="2"),
                                    width="100%",
                                ),
                                rx.box(
                                    rx.text("Preço Unitário (R$)", size="1", color="#475569", margin_bottom="3px"),
                                    rx.input(value=ContabilState.nota_edit_preco_unitario,
                                             on_change=ContabilState.set_nota_edit_preco_unitario, width="100%", size="2"),
                                    width="100%",
                                ),
                                columns="4",
                                spacing="3",
                                width="100%",
                            ),
                            rx.box(
                                rx.text("Observação", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(value=ContabilState.nota_edit_observacao,
                                         on_change=ContabilState.set_nota_edit_observacao, width="100%", size="2"),
                                width="100%",
                                margin_top="0.5em",
                            ),
                            rx.hstack(
                                rx.spacer(),
                                rx.button("Cancelar", variant="soft", color_scheme="gray", size="2",
                                          on_click=ContabilState.cancel_edit_nota_item),
                                rx.button("Salvar Item", color_scheme="blue", size="2",
                                          on_click=ContabilState.save_edit_nota_item),
                                spacing="2",
                                margin_top="0.5em",
                            ),
                            width="100%",
                        ),
                        rx.box(),
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button("Voltar", variant="soft", color_scheme="gray",
                                  on_click=ContabilState.set_nota_import_step("upload")),
                        rx.button(rx.icon("download", size=14), "Importar", color_scheme="green",
                                  on_click=ContabilState.confirmar_nota_import),
                        spacing="2",
                        margin_top="0.75em",
                        width="100%",
                    ),
                    spacing="3",
                    width="100%",
                ),
            ),
            max_width="800px",
            max_height="88vh",
            overflow_y="auto",
        ),
        open=ContabilState.nota_import_dialog_open,
        on_open_change=ContabilState.set_nota_import_dialog_open,
    )


def contabil_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            itens_nota_dialog(),
            _nota_import_dialog(),
            rx.grid(
                _kpi_card("Valor Total", ContabilState.total_geral_fmt, "sigma", "#3b82f6"),
                _kpi_card("Total do Mês", ContabilState.total_mes_fmt, "calendar", "#16a34a"),
                _kpi_card("Total do Ano", ContabilState.total_ano_fmt, "trending-up", "#f59e0b"),
                columns="3",
                spacing="4",
                width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.icon("scan-text", size=16),
                    "Importar Nota Fiscal",
                    on_click=ContabilState.open_nota_import,
                    color_scheme="violet",
                    variant="soft",
                ),
                rx.dialog.root(
                    rx.dialog.trigger(
                        rx.button(
                            rx.icon("plus", size=16),
                            "Novo Registro",
                            on_click=ContabilState.open_new,
                            color_scheme="blue",
                        ),
                    ),
                    rx.dialog.content(
                        rx.dialog.title("Registro Contábil"),
                        _contabil_form(),
                        rx.hstack(
                            rx.spacer(),
                            rx.button("Cancelar", variant="soft", color_scheme="gray",
                                      on_click=ContabilState.close_dialog),
                            rx.button("Salvar", on_click=ContabilState.save, color_scheme="blue"),
                            spacing="2",
                            margin_top="1em",
                        ),
                        max_width="680px",
                    ),
                    open=ContabilState.dialog_open,
                    on_open_change=ContabilState.set_dialog_open,
                ),
                width="100%",
                margin_bottom="1em",
            ),
            rx.card(
                rx.vstack(
                    rx.hstack(
                        rx.icon("filter", size=15, color="#475569"),
                        rx.text("Filtros", size="2", font_weight="600", color="#1e293b"),
                        spacing="2",
                        align="center",
                    ),
                    rx.grid(
                        rx.box(
                            rx.text("Data inicial", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(type="date", value=ContabilState.filtro_data_inicio,
                                     on_change=ContabilState.set_filtro_data_inicio, width="100%", size="2"),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Data final", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(type="date", value=ContabilState.filtro_data_fim,
                                     on_change=ContabilState.set_filtro_data_fim, width="100%", size="2"),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Fornecedor", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(
                                placeholder="Buscar por nome...",
                                value=ContabilState.filtro_fornecedor,
                                on_change=ContabilState.set_filtro_fornecedor,
                                on_key_down=lambda k: rx.cond(
                                    k == "Enter", ContabilState.aplicar_filtros(), rx.noop()
                                ),
                                width="100%",
                                size="2",
                            ),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Valor mínimo (R$)", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(placeholder="0,00", value=ContabilState.filtro_valor_min,
                                     on_change=ContabilState.set_filtro_valor_min, width="100%", size="2"),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Valor máximo (R$)", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(placeholder="0,00", value=ContabilState.filtro_valor_max,
                                     on_change=ContabilState.set_filtro_valor_max, width="100%", size="2"),
                            width="100%",
                        ),
                        rx.hstack(
                            rx.button(rx.icon("search", size=14), "Filtrar",
                                      on_click=ContabilState.aplicar_filtros,
                                      color_scheme="blue", size="2", width="100%"),
                            rx.button(rx.icon("x", size=14), "Limpar",
                                      on_click=ContabilState.limpar_filtros,
                                      variant="soft", color_scheme="gray", size="2", width="100%"),
                            spacing="2",
                            width="100%",
                            align_self="end",
                            padding_top="1.2em",
                        ),
                        columns="6",
                        spacing="3",
                        width="100%",
                    ),
                    spacing="3",
                    width="100%",
                ),
                background="white",
                width="100%",
                padding="1em 1.25em",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.cond(
                        ContabilState.show_all,
                        rx.icon("eye-off", size=14),
                        rx.icon("eye", size=14),
                    ),
                    rx.cond(ContabilState.show_all, "Visão Resumida", "Visão Completa"),
                    on_click=ContabilState.toggle_show_all,
                    variant="soft", color_scheme="gray", size="2",
                ),
                width="100%",
            ),
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell(
                                "ID", color="#334155",
                                display=rx.cond(ContabilState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell("Data", color="#334155"),
                            rx.table.column_header_cell("Nota", color="#334155"),
                            rx.table.column_header_cell("Fornecedor", color="#334155"),
                            rx.table.column_header_cell("Valor", color="#334155"),
                            rx.table.column_header_cell("Cl.1", color="#334155"),
                            rx.table.column_header_cell("Cl.2", color="#334155"),
                            rx.table.column_header_cell("Cl.3", color="#334155"),
                            rx.table.column_header_cell("Cl.4", color="#334155"),
                            rx.table.column_header_cell("Reemb.", color="#334155"),
                            rx.table.column_header_cell("Tipo Pgto.", color="#334155"),
                            rx.table.column_header_cell("Status", color="#334155"),
                            rx.table.column_header_cell(
                                "Responsável", color="#334155",
                                display=rx.cond(ContabilState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(
                                "Quitado", color="#334155",
                                display=rx.cond(ContabilState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(
                                "Forma Pgto.", color="#334155",
                                display=rx.cond(ContabilState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(
                                "Observação", color="#334155",
                                display=rx.cond(ContabilState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(
                                "IDs Parcela", color="#334155",
                                display=rx.cond(ContabilState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(""),
                        )
                    ),
                    rx.table.body(rx.foreach(ContabilState.records, _table_row)),
                    min_width="100%",
                ),
                width="100%",
                background="white",
                overflow_x="auto",
            ),
            spacing="0",
            width="100%",
        ),
        title="Contábil",
    )
