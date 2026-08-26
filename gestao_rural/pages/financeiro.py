import datetime
import json
from typing import List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import Nota, Financeiro, Parcela, Conta
from gestao_rural.components.layout import page_layout
from gestao_rural.extrato_parser import TransacaoImport, parse_extrato_caixa
from gestao_rural.money_mask import format_money_mask, money_str_to_float, float_to_money_mask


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


# ── Pydantic models ────────────────────────────────────────────────────────────

class FinanceiroRecord(BaseModel):
    id: int = 0
    data: str = ""
    banco_origem: str = ""
    conta: str = ""
    conta_nome: str = ""
    id_conta: int = 0
    valor_extrato: float = 0.0
    valor_sitio: float = 0.0
    observacao: str = ""
    modalidade: str = ""
    recebedor: str = ""
    ids_parcela: List[int] = []


class ParcelaOption(BaseModel):
    id: int = 0
    label: str = ""


class ContaOpcao(BaseModel):
    id: int = 0
    nome: str = ""
    banco: str = ""
    numero_conta: str = ""


# ── State ──────────────────────────────────────────────────────────────────────

class FinanceiroState(AuthState):
    records: List[FinanceiroRecord] = []
    parcela_options: List[ParcelaOption] = []
    todas_contas: List[ContaOpcao] = []

    dialog_open: bool = False
    editing_id: int = 0

    f_data: str = ""
    f_id_conta: int = 0
    f_conta_display: str = ""
    f_valor_extrato: str = "0,00"
    f_valor_sitio: str = "0,00"
    f_observacao: str = ""
    f_modalidade: str = ""
    f_recebedor: str = ""
    f_ids_parcela: List[int] = []

    # Dialog inline de nova conta (dentro do form do pagamento)
    f_new_conta_open: bool = False
    nc_nome: str = ""
    nc_banco: str = ""
    nc_agencia: str = ""
    nc_numero_conta: str = ""
    nc_observacao: str = ""
    nc_error: str = ""

    filtro_data_inicio: str = ""
    filtro_data_fim: str = ""
    filtro_recebedor: str = ""
    filtro_valor_min: str = ""
    filtro_valor_max: str = ""
    filtro_id_conta: int = 0
    filtro_conta_display: str = ""

    total_geral: float = 0.0
    total_mes: float = 0.0
    total_ano: float = 0.0

    import_dialog_open: bool = False
    import_step: str = "upload"
    import_transacoes: List[TransacaoImport] = []
    import_conta: str = ""
    import_error: str = ""

    fin_sort_col: str = "data"
    fin_sort_asc: bool = False
    show_all: bool = False

    @rx.var
    def conta_display_opcoes(self) -> List[str]:
        return [f"{c.nome} — {c.banco} — {c.numero_conta}" for c in self.todas_contas]

    @rx.var
    def conta_filtro_opcoes(self) -> List[str]:
        return ["Todas as contas", *self.conta_display_opcoes]

    @rx.var
    def total_geral_fmt(self) -> str:
        return f"R$ {self.total_geral:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_mes_fmt(self) -> str:
        return f"R$ {self.total_mes:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_ano_fmt(self) -> str:
        return f"R$ {self.total_ano:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_contas()
        self._load_parcela_options()
        self._load_records()

    def _load_contas(self):
        with rx.session() as session:
            rows = session.exec(select(Conta).order_by(Conta.nome)).all()
            self.todas_contas = [
                ContaOpcao(id=c.id_conta or 0, nome=c.nome, banco=c.banco, numero_conta=c.numero_conta)
                for c in rows
            ]

    def _load_parcela_options(self, also_include_ids: List[int] = None):
        also_include_ids = also_include_ids or []
        with rx.session() as session:
            if also_include_ids:
                parcelas = session.exec(
                    select(Parcela)
                    .where(
                        (Parcela.id_financeiro == None)
                        | (Parcela.id_parcela.in_(also_include_ids))
                    )
                    .order_by(Parcela.data_vencimento)
                ).all()
            else:
                parcelas = session.exec(
                    select(Parcela)
                    .where(Parcela.id_financeiro == None)
                    .order_by(Parcela.data_vencimento)
                ).all()

            nota_ids = list(set(p.id_nota for p in parcelas))
            notas: dict = {}
            if nota_ids:
                for n in session.exec(
                    select(Nota).where(Nota.id_nota.in_(nota_ids))
                ).all():
                    notas[n.id_nota] = n

            self.parcela_options = [
                ParcelaOption(
                    id=p.id_parcela or 0,
                    label=(
                        f"#{p.id_parcela} — "
                        f"{notas[p.id_nota].fornecedor if p.id_nota in notas else '?'} — "
                        f"R${p.valor:.2f} — "
                        f"Parc.{p.num_parcela}/{p.total_parcelas} — "
                        f"Vence {p.data_vencimento}"
                    ),
                )
                for p in parcelas
            ]

    def _load_records(self):
        hoje = datetime.date.today()
        mes_atual = hoje.strftime("%Y-%m")
        ano_atual = hoje.strftime("%Y")

        with rx.session() as session:
            all_rows = session.exec(select(Financeiro)).all()
            self.total_geral = sum(r.valor_sitio for r in all_rows)
            self.total_mes = sum(r.valor_sitio for r in all_rows if r.data.startswith(mes_atual))
            self.total_ano = sum(r.valor_sitio for r in all_rows if r.data.startswith(ano_atual))

            query = select(Financeiro)
            if self.filtro_data_inicio:
                query = query.where(Financeiro.data >= self.filtro_data_inicio)
            if self.filtro_data_fim:
                query = query.where(Financeiro.data <= self.filtro_data_fim)
            if self.filtro_recebedor:
                query = query.where(Financeiro.recebedor.ilike(f"%{self.filtro_recebedor}%"))
            if self.filtro_id_conta:
                query = query.where(Financeiro.id_conta == self.filtro_id_conta)
            if self.filtro_valor_min:
                query = query.where(
                    Financeiro.valor_sitio >= money_str_to_float(self.filtro_valor_min)
                )
            if self.filtro_valor_max:
                query = query.where(
                    Financeiro.valor_sitio <= money_str_to_float(self.filtro_valor_max)
                )
            query = query.order_by(Financeiro.data.asc(), Financeiro.id_financeiro.asc())
            rows = session.exec(query).all()
            nomes_conta = {c.id_conta: c.nome for c in session.exec(select(Conta)).all()}
            self.records = [
                FinanceiroRecord(
                    id=r.id_financeiro or 0,
                    data=r.data,
                    banco_origem=r.banco_origem,
                    conta=r.conta,
                    conta_nome=nomes_conta.get(r.id_conta, ""),
                    id_conta=r.id_conta or 0,
                    valor_extrato=r.valor_extrato,
                    valor_sitio=r.valor_sitio,
                    observacao=r.observacao,
                    modalidade=r.modalidade,
                    recebedor=r.recebedor,
                    ids_parcela=_parse_ids(r.ids_parcela),
                )
                for r in rows
            ]
            self._apply_fin_sort()

    def _sync_parcela_links(self, financeiro_id: int, ids_parcela: List[int], session):
        # Remove links antigos para este financeiro
        old_linked = session.exec(
            select(Parcela).where(Parcela.id_financeiro == financeiro_id)
        ).all()
        affected_notas: set = set()
        for p in old_linked:
            if p.id_parcela not in ids_parcela:
                p.id_financeiro = None
                session.add(p)
            affected_notas.add(p.id_nota)

        # Adiciona novos links
        for p_id in ids_parcela:
            p = session.get(Parcela, p_id)
            if p:
                p.id_financeiro = financeiro_id
                session.add(p)
                affected_notas.add(p.id_nota)

        # Atualiza ids_parcela no registro Financeiro
        fin = session.get(Financeiro, financeiro_id)
        if fin:
            fin.ids_parcela = list(ids_parcela)
            session.add(fin)

        # Recalcula quitado nas Notas afetadas
        for nota_id in affected_notas:
            nota = session.get(Nota, nota_id)
            if nota:
                parcelas = session.exec(
                    select(Parcela).where(Parcela.id_nota == nota_id)
                ).all()
                nota.quitado = bool(parcelas) and all(p.id_financeiro is not None for p in parcelas)
                session.add(nota)

    def open_new(self):
        self.editing_id = 0
        self.f_data = datetime.date.today().isoformat()
        self.f_id_conta = 0
        self.f_conta_display = ""
        self.f_valor_extrato = "0,00"
        self.f_valor_sitio = "0,00"
        self.f_observacao = ""
        self.f_modalidade = ""
        self.f_recebedor = ""
        self.f_ids_parcela = []
        self._load_contas()
        self._load_parcela_options()
        self.dialog_open = True

    def open_edit(self, rec: FinanceiroRecord):
        self.editing_id = rec.id
        self.f_data = rec.data
        self.f_id_conta = rec.id_conta
        self.f_conta_display = ""
        self._load_contas()
        for c in self.todas_contas:
            if c.id == rec.id_conta:
                self.f_conta_display = f"{c.nome} — {c.banco} — {c.numero_conta}"
                break
        self.f_valor_extrato = float_to_money_mask(rec.valor_extrato)
        self.f_valor_sitio = float_to_money_mask(rec.valor_sitio)
        self.f_observacao = rec.observacao
        self.f_modalidade = rec.modalidade
        self.f_recebedor = rec.recebedor
        self.f_ids_parcela = list(rec.ids_parcela)
        self._load_parcela_options(also_include_ids=list(rec.ids_parcela))
        self.dialog_open = True

    def close_dialog(self):
        self.dialog_open = False

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def set_f_data(self, v: str): self.f_data = v

    def set_f_conta_display(self, v: str):
        self.f_conta_display = v
        for c in self.todas_contas:
            if f"{c.nome} — {c.banco} — {c.numero_conta}" == v:
                self.f_id_conta = c.id
                return
        self.f_id_conta = 0

    def set_f_valor_extrato(self, v: str): self.f_valor_extrato = format_money_mask(v)
    def set_f_valor_sitio(self, v: str): self.f_valor_sitio = format_money_mask(v)
    def set_f_observacao(self, v: str): self.f_observacao = v
    def set_f_modalidade(self, v: str): self.f_modalidade = v
    def set_f_recebedor(self, v: str): self.f_recebedor = v

    def set_f_new_conta_open(self, v: bool):
        self.f_new_conta_open = v

    def open_new_conta_inline(self):
        self.nc_nome = ""
        self.nc_banco = ""
        self.nc_agencia = ""
        self.nc_numero_conta = ""
        self.nc_observacao = ""
        self.nc_error = ""
        self.f_new_conta_open = True

    def set_nc_nome(self, v: str): self.nc_nome = v
    def set_nc_banco(self, v: str): self.nc_banco = v
    def set_nc_agencia(self, v: str): self.nc_agencia = v
    def set_nc_numero_conta(self, v: str): self.nc_numero_conta = v
    def set_nc_observacao(self, v: str): self.nc_observacao = v

    def save_new_conta_inline(self):
        if not self.nc_nome.strip() or not self.nc_banco.strip():
            self.nc_error = "Nome e Banco são obrigatórios."
            return
        with rx.session() as session:
            c = Conta(
                nome=self.nc_nome.strip(),
                banco=self.nc_banco.strip(),
                agencia=self.nc_agencia.strip(),
                numero_conta=self.nc_numero_conta.strip(),
                observacao=self.nc_observacao.strip(),
            )
            session.add(c)
            session.commit()
            session.refresh(c)
            new_id = c.id_conta or 0
        self._load_contas()
        for c in self.todas_contas:
            if c.id == new_id:
                self.f_id_conta = c.id
                self.f_conta_display = f"{c.nome} — {c.banco} — {c.numero_conta}"
                break
        self.f_new_conta_open = False
        self.nc_error = ""

    def set_filtro_data_inicio(self, v: str): self.filtro_data_inicio = v
    def set_filtro_data_fim(self, v: str): self.filtro_data_fim = v
    def set_filtro_recebedor(self, v: str): self.filtro_recebedor = v
    def set_filtro_valor_min(self, v: str): self.filtro_valor_min = format_money_mask(v) if v else ""
    def set_filtro_valor_max(self, v: str): self.filtro_valor_max = format_money_mask(v) if v else ""

    def set_filtro_conta_display(self, v: str):
        self.filtro_conta_display = v
        if v == "Todas as contas":
            self.filtro_id_conta = 0
            return
        for c in self.todas_contas:
            if f"{c.nome} — {c.banco} — {c.numero_conta}" == v:
                self.filtro_id_conta = c.id
                return
        self.filtro_id_conta = 0

    def aplicar_filtros(self): self._load_records()

    def limpar_filtros(self):
        self.filtro_data_inicio = ""
        self.filtro_data_fim = ""
        self.filtro_recebedor = ""
        self.filtro_valor_min = ""
        self.filtro_valor_max = ""
        self.filtro_id_conta = 0
        self.filtro_conta_display = ""
        self._load_records()

    def toggle_parcela(self, p_id: int):
        if p_id in self.f_ids_parcela:
            self.f_ids_parcela = [x for x in self.f_ids_parcela if x != p_id]
        else:
            self.f_ids_parcela = [*self.f_ids_parcela, p_id]

    def set_import_dialog_open(self, v: bool):
        self.import_dialog_open = v
        if not v:
            self.import_step = "upload"
            self.import_transacoes = []
            self.import_error = ""

    def set_import_conta(self, v: str): self.import_conta = v
    def set_import_step(self, v: str): self.import_step = v

    def toggle_show_all(self):
        self.show_all = not self.show_all

    def set_fin_sort(self, col: str):
        if self.fin_sort_col == col:
            self.fin_sort_asc = not self.fin_sort_asc
        else:
            self.fin_sort_col = col
            self.fin_sort_asc = True
        self._apply_fin_sort()

    def _apply_fin_sort(self):
        col = self.fin_sort_col
        rev = not self.fin_sort_asc
        self.records = sorted(self.records, key=lambda r: getattr(r, col), reverse=rev)

    def open_import(self):
        self.import_step = "upload"
        self.import_transacoes = []
        self.import_error = ""
        self.import_conta = ""
        self.import_dialog_open = True

    async def handle_upload(self, files: list[rx.UploadFile]):
        if not files:
            return
        self.import_step = "loading"
        yield
        try:
            data = await files[0].read()
            conta, transacoes = parse_extrato_caixa(data)
            self.import_conta = conta
            self.import_transacoes = transacoes
            self.import_step = "preview"
        except Exception as e:
            self.import_error = str(e)
            self.import_step = "upload"

    def toggle_transacao(self, idx: int):
        for item in self.import_transacoes:
            if item.idx == idx:
                item.selecionado = not item.selecionado
        self.import_transacoes = list(self.import_transacoes)

    def toggle_todas(self):
        todas = all(t.selecionado for t in self.import_transacoes)
        for item in self.import_transacoes:
            item.selecionado = not todas
        self.import_transacoes = list(self.import_transacoes)

    @rx.var
    def todas_selecionadas(self) -> bool:
        return bool(self.import_transacoes) and all(
            t.selecionado for t in self.import_transacoes
        )

    def confirmar_importacao(self):
        with rx.session() as session:
            for t in self.import_transacoes:
                if t.selecionado:
                    session.add(Financeiro(
                        data=t.data,
                        banco_origem="Caixa Econômica Federal",
                        conta=self.import_conta,
                        valor_extrato=t.valor,
                        valor_sitio=t.valor,
                        observacao="",
                        modalidade=t.modalidade,
                        recebedor=t.recebedor,
                        ids_parcela=[],
                    ))
            session.commit()
        self.import_dialog_open = False
        self.import_transacoes = []
        self._load_records()

    def save(self):
        if not self.f_id_conta:
            return
        valor_extrato = money_str_to_float(self.f_valor_extrato)
        valor_sitio = money_str_to_float(self.f_valor_sitio)

        with rx.session() as session:
            conta = session.get(Conta, self.f_id_conta)
            banco_origem = conta.banco if conta else ""
            numero_conta = conta.numero_conta if conta else ""

            if self.editing_id:
                rec = session.get(Financeiro, self.editing_id)
                if rec:
                    rec.data = self.f_data
                    rec.id_conta = self.f_id_conta
                    rec.banco_origem = banco_origem
                    rec.conta = numero_conta
                    rec.valor_extrato = valor_extrato
                    rec.valor_sitio = valor_sitio
                    rec.observacao = self.f_observacao
                    rec.modalidade = self.f_modalidade
                    rec.recebedor = self.f_recebedor
                    session.add(rec)
                    session.commit()
                    self._sync_parcela_links(self.editing_id, list(self.f_ids_parcela), session)
                    session.commit()
            else:
                rec = Financeiro(
                    data=self.f_data,
                    id_conta=self.f_id_conta,
                    banco_origem=banco_origem,
                    conta=numero_conta,
                    valor_extrato=valor_extrato,
                    valor_sitio=valor_sitio,
                    observacao=self.f_observacao,
                    modalidade=self.f_modalidade,
                    recebedor=self.f_recebedor,
                    ids_parcela=[],
                )
                session.add(rec)
                session.commit()
                session.refresh(rec)
                if rec.id_financeiro:
                    self._sync_parcela_links(rec.id_financeiro, list(self.f_ids_parcela), session)
                    session.commit()

        self.dialog_open = False
        self._load_records()

    def delete(self, rec_id: int):
        with rx.session() as session:
            self._sync_parcela_links(rec_id, [], session)
            session.commit()
            rec = session.get(Financeiro, rec_id)
            if rec:
                session.delete(rec)
            session.commit()
        self._load_records()


# ── UI ─────────────────────────────────────────────────────────────────────────

def _sort_th_fin(label: str, col: str) -> rx.Component:
    return rx.table.column_header_cell(
        rx.hstack(
            rx.text(label, color="#334155"),
            rx.cond(
                FinanceiroState.fin_sort_col == col,
                rx.cond(
                    FinanceiroState.fin_sort_asc,
                    rx.icon("chevron-up", size=11, color="#3b82f6"),
                    rx.icon("chevron-down", size=11, color="#3b82f6"),
                ),
                rx.icon("chevrons-up-down", size=11, color="#cbd5e1"),
            ),
            spacing="1", align="center",
        ),
        cursor="pointer",
        on_click=FinanceiroState.set_fin_sort(col),
        _hover={"background": "#f1f5f9"},
        user_select="none",
    )


def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _financeiro_form() -> rx.Component:
    return rx.vstack(
        rx.grid(
            _form_field(
                "Data",
                rx.input(type="date", value=FinanceiroState.f_data,
                         on_change=FinanceiroState.set_f_data, width="100%"),
            ),
            rx.box(
                rx.text("Conta *", size="1", font_weight="500", color="#1e293b",
                        margin_bottom="4px"),
                rx.hstack(
                    rx.cond(
                        FinanceiroState.conta_display_opcoes.length() > 0,
                        rx.select(
                            FinanceiroState.conta_display_opcoes,
                            value=FinanceiroState.f_conta_display,
                            on_change=FinanceiroState.set_f_conta_display,
                            placeholder="Selecionar conta...",
                            width="100%",
                        ),
                        rx.input(
                            placeholder="Nenhuma conta cadastrada",
                            read_only=True, width="100%", color="#94a3b8",
                        ),
                    ),
                    rx.button(
                        rx.icon("plus", size=14), "Nova",
                        on_click=FinanceiroState.open_new_conta_inline,
                        variant="soft", color_scheme="green", size="2",
                        flex_shrink="0",
                    ),
                    spacing="2", width="100%",
                ),
                rx.dialog.root(
                    rx.dialog.content(
                        rx.dialog.title("Nova Conta"),
                        rx.cond(
                            FinanceiroState.nc_error != "",
                            rx.callout(FinanceiroState.nc_error, icon="triangle-alert",
                                       color_scheme="red", variant="soft", width="100%",
                                       margin_bottom="0.75em"),
                            rx.box(),
                        ),
                        rx.grid(
                            rx.box(
                                rx.text("Nome *", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(value=FinanceiroState.nc_nome,
                                         on_change=FinanceiroState.set_nc_nome,
                                         placeholder="Apelido da conta", width="100%"),
                                width="100%",
                            ),
                            rx.box(
                                rx.text("Banco *", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(value=FinanceiroState.nc_banco,
                                         on_change=FinanceiroState.set_nc_banco,
                                         placeholder="Ex: Caixa, Bradesco", width="100%"),
                                width="100%",
                            ),
                            columns="2", spacing="3", width="100%",
                        ),
                        rx.grid(
                            rx.box(
                                rx.text("Agência", size="1", color="#475569", margin_bottom="3px"),
                                rx.input(value=FinanceiroState.nc_agencia,
                                         on_change=FinanceiroState.set_nc_agencia,
                                         placeholder="0000", width="100%"),
                                width="100%",
                            ),
                            rx.box(
                                rx.text("Número da Conta", size="1", color="#475569",
                                        margin_bottom="3px"),
                                rx.input(value=FinanceiroState.nc_numero_conta,
                                         on_change=FinanceiroState.set_nc_numero_conta,
                                         placeholder="00000-0", width="100%"),
                                width="100%",
                            ),
                            columns="2", spacing="3", width="100%", margin_top="0.5em",
                        ),
                        rx.hstack(
                            rx.spacer(),
                            rx.button("Cancelar", variant="soft", color_scheme="gray",
                                      on_click=FinanceiroState.set_f_new_conta_open(False)),
                            rx.button("Salvar Conta", color_scheme="green",
                                      on_click=FinanceiroState.save_new_conta_inline),
                            spacing="2", margin_top="1em",
                        ),
                        max_width="520px",
                    ),
                    open=FinanceiroState.f_new_conta_open,
                    on_open_change=FinanceiroState.set_f_new_conta_open,
                ),
                width="100%",
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Valor da Transação no Extrato (R$)",
                rx.input(placeholder="0,00", value=FinanceiroState.f_valor_extrato,
                         on_change=FinanceiroState.set_f_valor_extrato, width="100%"),
            ),
            _form_field(
                "Valor Conta Sítio (R$)",
                rx.input(placeholder="0,00", value=FinanceiroState.f_valor_sitio,
                         on_change=FinanceiroState.set_f_valor_sitio, width="100%"),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Modalidade",
                rx.select(
                    ["Pix", "Pagamento", "Transferência", "Boleto", "Cartão"],
                    value=FinanceiroState.f_modalidade,
                    on_change=FinanceiroState.set_f_modalidade,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            _form_field(
                "Recebedor",
                rx.input(placeholder="Nome do recebedor", value=FinanceiroState.f_recebedor,
                         on_change=FinanceiroState.set_f_recebedor, width="100%"),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        _form_field(
            "Observação",
            rx.text_area(
                placeholder="Observações sobre este pagamento...",
                value=FinanceiroState.f_observacao,
                on_change=FinanceiroState.set_f_observacao,
                width="100%",
                rows="2",
            ),
        ),
        rx.cond(
            FinanceiroState.parcela_options.length() > 0,
            rx.box(
                rx.text("Vincular a Parcelas", size="1", font_weight="500",
                        color="#1e293b", margin_bottom="6px"),
                rx.vstack(
                    rx.foreach(
                        FinanceiroState.parcela_options,
                        lambda opt: rx.hstack(
                            rx.checkbox(
                                checked=FinanceiroState.f_ids_parcela.contains(opt.id),
                                on_change=lambda _: FinanceiroState.toggle_parcela(opt.id),
                            ),
                            rx.text(opt.label, size="1"),
                            spacing="2",
                            align="center",
                        ),
                    ),
                    spacing="1",
                    max_height="180px",
                    overflow_y="auto",
                    padding="0.5em",
                    border="1px solid #e2e8f0",
                    border_radius="6px",
                ),
                width="100%",
            ),
            rx.callout(
                "Não há parcelas pendentes para vincular.",
                icon="info",
                color_scheme="gray",
                variant="soft",
                size="1",
            ),
        ),
        spacing="3",
        width="100%",
    )


def _table_row(rec: FinanceiroRecord) -> rx.Component:
    _hidden = rx.cond(FinanceiroState.show_all, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(
            rx.text(rec.id.to_string(), size="1", color="#94a3b8"),
            display=_hidden,
        ),
        rx.table.cell(rx.text(rec.data, size="2", white_space="nowrap")),
        rx.table.cell(rx.text(rec.conta_nome, size="2", color="#475569")),
        rx.table.cell(rec.recebedor),
        rx.table.cell(rx.text(f"R$ {rec.valor_extrato:.2f}", size="2")),
        rx.table.cell(rx.text(f"R$ {rec.valor_sitio:.2f}", size="2", font_weight="500")),
        rx.table.cell(rx.badge(rec.modalidade, variant="soft", size="1")),
        rx.table.cell(rec.observacao),
        rx.table.cell(
            rx.text(rec.ids_parcela.length().to_string() + " parcela(s)", size="1", color="#475569")
        ),
        rx.table.cell(
            rx.text(rec.banco_origem, size="2", color="#475569"),
            display=_hidden,
        ),
        rx.table.cell(
            rx.text(rec.conta, size="2", color="#475569"),
            display=_hidden,
        ),
        rx.table.cell(
            rx.text(rec.ids_parcela.to_string(), size="1", color="#475569"),
            display=_hidden,
        ),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost",
                    color_scheme="blue",
                    size="1",
                    on_click=lambda: FinanceiroState.open_edit(rec),
                ),
                rx.icon_button(
                    rx.icon("trash-2", size=14),
                    variant="ghost",
                    color_scheme="red",
                    size="1",
                    on_click=lambda: FinanceiroState.delete(rec.id),
                ),
                spacing="1",
            )
        ),
    )


def _import_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.trigger(
            rx.button(
                rx.icon("file-up", size=16),
                "Importar Extrato PDF",
                on_click=FinanceiroState.open_import,
                color_scheme="violet",
                variant="soft",
            ),
        ),
        rx.dialog.content(
            rx.dialog.title("Importar Extrato Bancário"),
            rx.cond(
                FinanceiroState.import_step == "upload",
                rx.vstack(
                    rx.cond(
                        FinanceiroState.import_error != "",
                        rx.callout(FinanceiroState.import_error, icon="circle-alert",
                                   color="red", variant="soft", width="100%"),
                        rx.box(),
                    ),
                    rx.upload(
                        rx.vstack(
                            rx.icon("upload", size=36, color="#94a3b8"),
                            rx.text("Arraste o PDF ou clique para selecionar", size="3", color="#475569"),
                            rx.text("Caixa Econômica Federal — Extrato por período", size="1", color="#94a3b8"),
                            align="center",
                            spacing="2",
                            padding="2em",
                        ),
                        id="extrato_upload",
                        accept={"application/pdf": [".pdf"]},
                        max_files=1,
                        border="2px dashed #e2e8f0",
                        border_radius="8px",
                        width="100%",
                        cursor="pointer",
                        _hover={"border_color": "#94a3b8", "background": "#f8fafc"},
                    ),
                    rx.cond(
                        rx.selected_files("extrato_upload").length() > 0,
                        rx.hstack(
                            rx.icon("file-check", size=14, color="#16a34a"),
                            rx.text(
                                rx.selected_files("extrato_upload")[0],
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
                                  on_click=FinanceiroState.set_import_dialog_open(False)),
                        rx.button(
                            rx.icon("scan", size=14), "Processar PDF", color_scheme="violet",
                            on_click=FinanceiroState.handle_upload(
                                rx.upload_files(upload_id="extrato_upload")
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
                FinanceiroState.import_step == "loading",
                rx.vstack(
                    rx.spinner(size="3"),
                    rx.text("Processando o extrato com IA...", size="3", color="#475569"),
                    align="center",
                    padding="3em",
                    spacing="3",
                ),
            ),
            rx.cond(
                FinanceiroState.import_step == "preview",
                rx.vstack(
                    rx.hstack(
                        rx.vstack(
                            rx.text(
                                FinanceiroState.import_transacoes.length().to_string()
                                + " lançamentos encontrados",
                                size="2",
                                font_weight="500",
                                color="#1e293b",
                            ),
                            rx.box(
                                rx.text("Conta:", size="1", color="#64748b"),
                                rx.input(value=FinanceiroState.import_conta,
                                         on_change=FinanceiroState.set_import_conta,
                                         placeholder="Número da conta", size="1", width="180px"),
                                display="flex",
                                gap="0.5em",
                                align_items="center",
                            ),
                            spacing="1",
                        ),
                        rx.spacer(),
                        width="100%",
                        align="center",
                    ),
                    rx.box(
                        rx.table.root(
                            rx.table.header(
                                rx.table.row(
                                    rx.table.column_header_cell(
                                        rx.checkbox(
                                            checked=FinanceiroState.todas_selecionadas,
                                            on_change=lambda _: FinanceiroState.toggle_todas(),
                                        ),
                                        color="#334155",
                                    ),
                                    rx.table.column_header_cell("Data", color="#334155"),
                                    rx.table.column_header_cell("Tipo", color="#334155"),
                                    rx.table.column_header_cell("Recebedor", color="#334155"),
                                    rx.table.column_header_cell("Valor", color="#334155"),
                                    rx.table.column_header_cell("Modalidade", color="#334155"),
                                )
                            ),
                            rx.table.body(
                                rx.foreach(
                                    FinanceiroState.import_transacoes,
                                    lambda t: rx.table.row(
                                        rx.table.cell(
                                            rx.checkbox(checked=t.selecionado,
                                                        on_change=lambda _: FinanceiroState.toggle_transacao(t.idx))
                                        ),
                                        rx.table.cell(rx.text(t.data, size="1")),
                                        rx.table.cell(rx.text(t.historico, size="1", color="#475569")),
                                        rx.table.cell(rx.text(t.recebedor, size="1")),
                                        rx.table.cell(
                                            rx.text("R$ " + t.valor.to_string(), size="1", font_weight="500")
                                        ),
                                        rx.table.cell(rx.badge(t.modalidade, variant="soft", size="1")),
                                    ),
                                )
                            ),
                            width="100%",
                        ),
                        max_height="380px",
                        overflow_y="auto",
                        border="1px solid #e2e8f0",
                        border_radius="6px",
                        width="100%",
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button("Voltar", variant="soft", color_scheme="gray",
                                  on_click=FinanceiroState.set_import_step("upload")),
                        rx.button(rx.icon("download", size=14), "Importar Selecionados",
                                  color_scheme="green", on_click=FinanceiroState.confirmar_importacao),
                        spacing="2",
                        margin_top="0.75em",
                        width="100%",
                    ),
                    spacing="3",
                    width="100%",
                ),
            ),
            max_width="720px",
        ),
        open=FinanceiroState.import_dialog_open,
        on_open_change=FinanceiroState.set_import_dialog_open,
    )


def _filtros_panel() -> rx.Component:
    return rx.card(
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
                    rx.input(type="date", value=FinanceiroState.filtro_data_inicio,
                             on_change=FinanceiroState.set_filtro_data_inicio, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Data final", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(type="date", value=FinanceiroState.filtro_data_fim,
                             on_change=FinanceiroState.set_filtro_data_fim, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Recebedor", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(
                        placeholder="Buscar por nome...",
                        value=FinanceiroState.filtro_recebedor,
                        on_change=FinanceiroState.set_filtro_recebedor,
                        on_key_down=lambda k: rx.cond(
                            k == "Enter", FinanceiroState.aplicar_filtros(), rx.noop()
                        ),
                        width="100%",
                        size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor mínimo (R$)", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(placeholder="0,00", value=FinanceiroState.filtro_valor_min,
                             on_change=FinanceiroState.set_filtro_valor_min, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor máximo (R$)", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(placeholder="0,00", value=FinanceiroState.filtro_valor_max,
                             on_change=FinanceiroState.set_filtro_valor_max, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Conta", size="1", color="#475569", margin_bottom="3px"),
                    rx.select(
                        FinanceiroState.conta_filtro_opcoes,
                        value=FinanceiroState.filtro_conta_display,
                        on_change=FinanceiroState.set_filtro_conta_display,
                        placeholder="Todas as contas",
                        width="100%",
                        size="2",
                    ),
                    width="100%",
                ),
                rx.hstack(
                    rx.button(rx.icon("search", size=14), "Filtrar",
                              on_click=FinanceiroState.aplicar_filtros,
                              color_scheme="blue", size="2", width="100%"),
                    rx.button(rx.icon("x", size=14), "Limpar",
                              on_click=FinanceiroState.limpar_filtros,
                              variant="soft", color_scheme="gray", size="2", width="100%"),
                    spacing="2",
                    width="100%",
                    align_self="end",
                    padding_top="1.2em",
                ),
                columns="8",
                spacing="3",
                width="100%",
            ),
            spacing="3",
            width="100%",
        ),
        background="white",
        width="100%",
        padding="1em 1.25em",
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


def financeiro_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            rx.grid(
                _kpi_card("Valor Total (Sítio)", FinanceiroState.total_geral_fmt, "sigma", "#3b82f6"),
                _kpi_card("Total do Mês", FinanceiroState.total_mes_fmt, "calendar", "#16a34a"),
                _kpi_card("Total do Ano", FinanceiroState.total_ano_fmt, "trending-up", "#f59e0b"),
                columns="3",
                spacing="4",
                width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.cond(
                        FinanceiroState.show_all,
                        rx.icon("eye-off", size=14),
                        rx.icon("eye", size=14),
                    ),
                    rx.cond(FinanceiroState.show_all, "Visão Resumida", "Visão Completa"),
                    on_click=FinanceiroState.toggle_show_all,
                    variant="soft", color_scheme="gray", size="2",
                ),
                _import_dialog(),
                rx.dialog.root(
                    rx.dialog.trigger(
                        rx.button(
                            rx.icon("plus", size=16),
                            "Novo Pagamento",
                            on_click=FinanceiroState.open_new,
                            color_scheme="green",
                        ),
                    ),
                    rx.dialog.content(
                        rx.dialog.title("Registro Financeiro"),
                        _financeiro_form(),
                        rx.hstack(
                            rx.spacer(),
                            rx.button("Cancelar", variant="soft", color_scheme="gray",
                                      on_click=FinanceiroState.close_dialog),
                            rx.button("Salvar", on_click=FinanceiroState.save, color_scheme="green"),
                            spacing="2",
                            margin_top="1em",
                        ),
                        max_width="560px",
                    ),
                    open=FinanceiroState.dialog_open,
                    on_open_change=FinanceiroState.set_dialog_open,
                ),
                width="100%",
                margin_bottom="1em",
            ),
            _filtros_panel(),
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell(
                                "ID", color="#334155",
                                display=rx.cond(FinanceiroState.show_all, "table-cell", "none"),
                            ),
                            _sort_th_fin("Data", "data"),
                            rx.table.column_header_cell("Conta", color="#334155"),
                            _sort_th_fin("Recebedor", "recebedor"),
                            _sort_th_fin("Vl. Extrato", "valor_extrato"),
                            _sort_th_fin("Vl. Sítio", "valor_sitio"),
                            _sort_th_fin("Modalidade", "modalidade"),
                            rx.table.column_header_cell("Observação", color="#334155"),
                            rx.table.column_header_cell("Parcelas", color="#334155"),
                            rx.table.column_header_cell(
                                "Banco Origem", color="#334155",
                                display=rx.cond(FinanceiroState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(
                                "Nº Conta", color="#334155",
                                display=rx.cond(FinanceiroState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(
                                "IDs Parcela", color="#334155",
                                display=rx.cond(FinanceiroState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(""),
                        )
                    ),
                    rx.table.body(rx.foreach(FinanceiroState.records, _table_row)),
                    width="100%",
                ),
                width="100%",
                background="white",
                overflow_x="auto",
            ),
            spacing="3",
            width="100%",
        ),
        title="Financeiro",
    )
