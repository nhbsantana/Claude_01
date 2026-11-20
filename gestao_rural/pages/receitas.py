import datetime
from typing import List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import Receita, Conta, ClassificacaoOpcoes
from gestao_rural.components.layout import page_layout
from gestao_rural.money_mask import format_money_mask, money_str_to_float, float_to_money_mask
from gestao_rural.pages.notas import FORMAS_PAGAMENTO


def _fmt(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ── Pydantic models ────────────────────────────────────────────────────────────

class ReceitaRecord(BaseModel):
    id: int = 0
    data: str = ""
    valor: float = 0.0
    origem: str = ""
    conta_destino: str = ""
    id_conta_destino: int = 0
    forma_recebimento: str = ""
    responsavel: str = ""
    observacao: str = ""


class ContaOpcao(BaseModel):
    id: int = 0
    nome: str = ""
    banco: str = ""
    numero_conta: str = ""


# ── State ──────────────────────────────────────────────────────────────────────

class ReceitasState(AuthState):
    records: List[ReceitaRecord] = []
    todas_contas: List[ContaOpcao] = []
    opcoes_origem: List[str] = []

    dialog_open: bool = False
    editing_id: int = 0

    f_data: str = ""
    f_valor: str = "0,00"
    f_origem: str = ""
    f_id_conta_destino: int = 0
    f_conta_display: str = ""
    f_forma_recebimento: str = ""
    f_responsavel: str = ""
    f_observacao: str = ""

    # Dialog inline de nova conta (dentro do form da receita)
    f_new_conta_open: bool = False
    nc_nome: str = ""
    nc_banco: str = ""
    nc_agencia: str = ""
    nc_numero_conta: str = ""
    nc_observacao: str = ""
    nc_error: str = ""

    filtro_data_inicio: str = ""
    filtro_data_fim: str = ""
    filtro_origem: str = ""
    filtro_responsavel: str = ""
    filtro_valor_min: str = ""
    filtro_valor_max: str = ""
    filtro_id_conta: int = 0
    filtro_conta_display: str = ""

    total_geral: float = 0.0
    total_mes: float = 0.0
    total_ano: float = 0.0

    rec_sort_col: str = "data"
    rec_sort_asc: bool = False
    show_all: bool = False

    @rx.var
    def conta_display_opcoes(self) -> List[str]:
        return [f"{c.nome} — {c.banco} — {c.numero_conta}" for c in self.todas_contas]

    @rx.var
    def conta_filtro_opcoes(self) -> List[str]:
        return ["Todas as contas", *self.conta_display_opcoes]

    @rx.var
    def total_geral_fmt(self) -> str:
        return _fmt(self.total_geral)

    @rx.var
    def total_mes_fmt(self) -> str:
        return _fmt(self.total_mes)

    @rx.var
    def total_ano_fmt(self) -> str:
        return _fmt(self.total_ano)

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_contas()
        self._load_opcoes_origem()
        self._load_records()

    def _load_contas(self):
        with rx.session() as session:
            rows = session.exec(select(Conta).order_by(Conta.nome)).all()
            self.todas_contas = [
                ContaOpcao(id=c.id_conta or 0, nome=c.nome, banco=c.banco, numero_conta=c.numero_conta)
                for c in rows
            ]

    def _load_opcoes_origem(self):
        with rx.session() as session:
            opcoes = session.exec(
                select(ClassificacaoOpcoes).where(ClassificacaoOpcoes.campo == "origem_receita")
            ).all()
        self.opcoes_origem = [o.valor for o in opcoes]

    def _load_records(self):
        hoje = datetime.date.today()
        mes_atual = hoje.strftime("%Y-%m")
        ano_atual = hoje.strftime("%Y")

        with rx.session() as session:
            all_rows = session.exec(select(Receita)).all()
            self.total_geral = round(sum(r.valor for r in all_rows), 2)
            self.total_mes = round(sum(r.valor for r in all_rows if r.data.startswith(mes_atual)), 2)
            self.total_ano = round(sum(r.valor for r in all_rows if r.data.startswith(ano_atual)), 2)

            query = select(Receita)
            if self.filtro_data_inicio:
                query = query.where(Receita.data >= self.filtro_data_inicio)
            if self.filtro_data_fim:
                query = query.where(Receita.data <= self.filtro_data_fim)
            if self.filtro_origem:
                query = query.where(Receita.origem == self.filtro_origem)
            if self.filtro_responsavel:
                query = query.where(Receita.responsavel.ilike(f"%{self.filtro_responsavel}%"))
            if self.filtro_id_conta:
                query = query.where(Receita.id_conta_destino == self.filtro_id_conta)
            if self.filtro_valor_min:
                query = query.where(Receita.valor >= money_str_to_float(self.filtro_valor_min))
            if self.filtro_valor_max:
                query = query.where(Receita.valor <= money_str_to_float(self.filtro_valor_max))
            query = query.order_by(Receita.data.asc(), Receita.id_receita.asc())
            rows = session.exec(query).all()
            self.records = [
                ReceitaRecord(
                    id=r.id_receita or 0,
                    data=r.data,
                    valor=r.valor,
                    origem=r.origem,
                    conta_destino=r.conta_destino,
                    id_conta_destino=r.id_conta_destino or 0,
                    forma_recebimento=r.forma_recebimento,
                    responsavel=r.responsavel,
                    observacao=r.observacao,
                )
                for r in rows
            ]
            self._apply_sort()

    def set_rec_sort(self, col: str):
        if self.rec_sort_col == col:
            self.rec_sort_asc = not self.rec_sort_asc
        else:
            self.rec_sort_col = col
            self.rec_sort_asc = True
        self._apply_sort()

    def _apply_sort(self):
        col = self.rec_sort_col
        rev = not self.rec_sort_asc
        self.records = sorted(self.records, key=lambda r: getattr(r, col), reverse=rev)

    def open_new(self):
        self.editing_id = 0
        self.f_data = datetime.date.today().isoformat()
        self.f_valor = "0,00"
        self.f_origem = ""
        self.f_id_conta_destino = 0
        self.f_conta_display = ""
        self.f_forma_recebimento = ""
        self.f_responsavel = ""
        self.f_observacao = ""
        self._load_contas()
        self._load_opcoes_origem()
        self.dialog_open = True

    def open_edit(self, rec: ReceitaRecord):
        self.editing_id = rec.id
        self.f_data = rec.data
        self.f_valor = float_to_money_mask(rec.valor)
        self.f_origem = rec.origem
        self.f_id_conta_destino = rec.id_conta_destino
        self.f_conta_display = ""
        self._load_contas()
        for c in self.todas_contas:
            if c.id == rec.id_conta_destino:
                self.f_conta_display = f"{c.nome} — {c.banco} — {c.numero_conta}"
                break
        self.f_forma_recebimento = rec.forma_recebimento
        self.f_responsavel = rec.responsavel
        self.f_observacao = rec.observacao
        self.dialog_open = True

    def close_dialog(self):
        self.dialog_open = False

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def set_f_data(self, v: str): self.f_data = v
    def set_f_valor(self, v: str): self.f_valor = format_money_mask(v)
    def set_f_origem(self, v: str): self.f_origem = v
    def set_f_forma_recebimento(self, v: str): self.f_forma_recebimento = v
    def set_f_responsavel(self, v: str): self.f_responsavel = v
    def set_f_observacao(self, v: str): self.f_observacao = v

    def set_f_conta_display(self, v: str):
        self.f_conta_display = v
        for c in self.todas_contas:
            if f"{c.nome} — {c.banco} — {c.numero_conta}" == v:
                self.f_id_conta_destino = c.id
                return
        self.f_id_conta_destino = 0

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
                self.f_id_conta_destino = c.id
                self.f_conta_display = f"{c.nome} — {c.banco} — {c.numero_conta}"
                break
        self.f_new_conta_open = False
        self.nc_error = ""

    def set_filtro_data_inicio(self, v: str): self.filtro_data_inicio = v
    def set_filtro_data_fim(self, v: str): self.filtro_data_fim = v
    def set_filtro_origem(self, v: str): self.filtro_origem = v
    def set_filtro_responsavel(self, v: str): self.filtro_responsavel = v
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
        self.filtro_origem = ""
        self.filtro_responsavel = ""
        self.filtro_valor_min = ""
        self.filtro_valor_max = ""
        self.filtro_id_conta = 0
        self.filtro_conta_display = ""
        self._load_records()

    def toggle_show_all(self):
        self.show_all = not self.show_all

    def save(self):
        if not self.f_id_conta_destino:
            return
        valor = money_str_to_float(self.f_valor)
        with rx.session() as session:
            conta = session.get(Conta, self.f_id_conta_destino)
            conta_nome = conta.nome if conta else ""
            if self.editing_id:
                rec = session.get(Receita, self.editing_id)
                if rec:
                    rec.data = self.f_data
                    rec.valor = valor
                    rec.origem = self.f_origem
                    rec.id_conta_destino = self.f_id_conta_destino
                    rec.conta_destino = conta_nome
                    rec.forma_recebimento = self.f_forma_recebimento
                    rec.responsavel = self.f_responsavel
                    rec.observacao = self.f_observacao
                    session.add(rec)
                    session.commit()
            else:
                rec = Receita(
                    data=self.f_data,
                    valor=valor,
                    origem=self.f_origem,
                    id_conta_destino=self.f_id_conta_destino,
                    conta_destino=conta_nome,
                    forma_recebimento=self.f_forma_recebimento,
                    responsavel=self.f_responsavel,
                    observacao=self.f_observacao,
                )
                session.add(rec)
                session.commit()
        self.dialog_open = False
        self._load_records()

    def delete(self, rec_id: int):
        with rx.session() as session:
            rec = session.get(Receita, rec_id)
            if rec:
                session.delete(rec)
            session.commit()
        self._load_records()


# ── UI ──────────────────────────────────────────────────────────────────────────

def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _nova_conta_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title("Nova Conta"),
            rx.cond(
                ReceitasState.nc_error != "",
                rx.callout(ReceitasState.nc_error, icon="triangle-alert",
                           color_scheme="red", variant="soft", width="100%", margin_bottom="0.75em"),
                rx.box(),
            ),
            rx.grid(
                rx.box(
                    rx.text("Nome *", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(value=ReceitasState.nc_nome, on_change=ReceitasState.set_nc_nome,
                             placeholder="Apelido da conta", width="100%"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Banco *", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(value=ReceitasState.nc_banco, on_change=ReceitasState.set_nc_banco,
                             placeholder="Ex: Caixa, Bradesco", width="100%"),
                    width="100%",
                ),
                columns="2", spacing="3", width="100%",
            ),
            rx.grid(
                rx.box(
                    rx.text("Agência", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(value=ReceitasState.nc_agencia, on_change=ReceitasState.set_nc_agencia,
                             placeholder="0000", width="100%"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Número da Conta", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(value=ReceitasState.nc_numero_conta, on_change=ReceitasState.set_nc_numero_conta,
                             placeholder="00000-0", width="100%"),
                    width="100%",
                ),
                columns="2", spacing="3", width="100%", margin_top="0.5em",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button("Cancelar", variant="soft", color_scheme="gray",
                          on_click=ReceitasState.set_f_new_conta_open(False)),
                rx.button("Salvar Conta", color_scheme="green", on_click=ReceitasState.save_new_conta_inline),
                spacing="2", margin_top="1em",
            ),
            max_width="520px",
        ),
        open=ReceitasState.f_new_conta_open,
        on_open_change=ReceitasState.set_f_new_conta_open,
    )


def _receita_form() -> rx.Component:
    return rx.vstack(
        rx.grid(
            _form_field(
                "Data",
                rx.input(type="date", value=ReceitasState.f_data,
                         on_change=ReceitasState.set_f_data, width="100%"),
            ),
            _form_field(
                "Valor (R$)",
                rx.input(placeholder="0,00", value=ReceitasState.f_valor,
                         on_change=ReceitasState.set_f_valor, width="100%"),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Origem",
                rx.select(
                    ReceitasState.opcoes_origem,
                    value=ReceitasState.f_origem,
                    on_change=ReceitasState.set_f_origem,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            _form_field(
                "Forma de Recebimento",
                rx.select(
                    FORMAS_PAGAMENTO,
                    value=ReceitasState.f_forma_recebimento,
                    on_change=ReceitasState.set_f_forma_recebimento,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.box(
            rx.text("Conta de Destino *", size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
            rx.hstack(
                rx.cond(
                    ReceitasState.conta_display_opcoes.length() > 0,
                    rx.select(
                        ReceitasState.conta_display_opcoes,
                        value=ReceitasState.f_conta_display,
                        on_change=ReceitasState.set_f_conta_display,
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
                    on_click=ReceitasState.open_new_conta_inline,
                    variant="soft", color_scheme="green", size="2",
                    flex_shrink="0",
                ),
                spacing="2", width="100%",
            ),
            _nova_conta_dialog(),
            width="100%",
        ),
        _form_field(
            "Responsável",
            rx.input(placeholder="Quem lançou/recebeu", value=ReceitasState.f_responsavel,
                     on_change=ReceitasState.set_f_responsavel, width="100%"),
        ),
        _form_field(
            "Observação",
            rx.text_area(
                placeholder="Observações sobre esta receita...",
                value=ReceitasState.f_observacao,
                on_change=ReceitasState.set_f_observacao,
                width="100%",
                rows="2",
            ),
        ),
        spacing="3",
        width="100%",
    )


def _sort_th(label: str, col: str) -> rx.Component:
    return rx.table.column_header_cell(
        rx.hstack(
            rx.text(label, color="#334155"),
            rx.cond(
                ReceitasState.rec_sort_col == col,
                rx.cond(
                    ReceitasState.rec_sort_asc,
                    rx.icon("chevron-up", size=11, color="#3b82f6"),
                    rx.icon("chevron-down", size=11, color="#3b82f6"),
                ),
                rx.icon("chevrons-up-down", size=11, color="#cbd5e1"),
            ),
            spacing="1", align="center",
        ),
        cursor="pointer",
        on_click=ReceitasState.set_rec_sort(col),
        _hover={"background": "#f1f5f9"},
        user_select="none",
    )


def _table_row(rec: ReceitaRecord) -> rx.Component:
    _hidden = rx.cond(ReceitasState.show_all, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(rx.text(rec.id.to_string(), size="1", color="#94a3b8"), display=_hidden),
        rx.table.cell(rx.text(rec.data, size="2", white_space="nowrap")),
        rx.table.cell(rx.badge(rec.origem, variant="soft", color_scheme="green", size="1")),
        rx.table.cell(rx.text(f"R$ {rec.valor:.2f}", size="2", font_weight="500")),
        rx.table.cell(rx.text(rec.conta_destino, size="2", color="#475569")),
        rx.table.cell(rx.badge(rec.forma_recebimento, variant="soft", size="1")),
        rx.table.cell(rx.text(rec.responsavel, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.observacao, size="2", color="#475569"), display=_hidden),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost", color_scheme="blue", size="1",
                    on_click=lambda: ReceitasState.open_edit(rec),
                ),
                rx.icon_button(
                    rx.icon("trash-2", size=14),
                    variant="ghost", color_scheme="red", size="1",
                    on_click=lambda: ReceitasState.delete(rec.id),
                ),
                spacing="1",
            )
        ),
    )


def _filtros_panel() -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Filtros", size="2", font_weight="600", color="#1e293b"),
                spacing="2", align="center",
            ),
            rx.grid(
                rx.box(
                    rx.text("Data inicial", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(type="date", value=ReceitasState.filtro_data_inicio,
                             on_change=ReceitasState.set_filtro_data_inicio, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Data final", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(type="date", value=ReceitasState.filtro_data_fim,
                             on_change=ReceitasState.set_filtro_data_fim, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Origem", size="1", color="#475569", margin_bottom="3px"),
                    rx.select(
                        ReceitasState.opcoes_origem,
                        value=ReceitasState.filtro_origem,
                        on_change=ReceitasState.set_filtro_origem,
                        placeholder="Todas", width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Responsável", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(
                        placeholder="Buscar por nome...",
                        value=ReceitasState.filtro_responsavel,
                        on_change=ReceitasState.set_filtro_responsavel,
                        on_key_down=lambda k: rx.cond(
                            k == "Enter", ReceitasState.aplicar_filtros(), rx.noop()
                        ),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor mínimo (R$)", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(placeholder="0,00", value=ReceitasState.filtro_valor_min,
                             on_change=ReceitasState.set_filtro_valor_min, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor máximo (R$)", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(placeholder="0,00", value=ReceitasState.filtro_valor_max,
                             on_change=ReceitasState.set_filtro_valor_max, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Conta", size="1", color="#475569", margin_bottom="3px"),
                    rx.select(
                        ReceitasState.conta_filtro_opcoes,
                        value=ReceitasState.filtro_conta_display,
                        on_change=ReceitasState.set_filtro_conta_display,
                        placeholder="Todas as contas", width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.hstack(
                    rx.button(rx.icon("search", size=14), "Filtrar",
                              on_click=ReceitasState.aplicar_filtros,
                              color_scheme="blue", size="2", width="100%"),
                    rx.button(rx.icon("x", size=14), "Limpar",
                              on_click=ReceitasState.limpar_filtros,
                              variant="soft", color_scheme="gray", size="2", width="100%"),
                    spacing="2", width="100%", align_self="end", padding_top="1.2em",
                ),
                columns="7", spacing="3", width="100%",
            ),
            spacing="3", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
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


def receitas_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            rx.grid(
                _kpi_card("Total de Receitas", ReceitasState.total_geral_fmt, "sigma", "#16a34a"),
                _kpi_card("Total do Mês", ReceitasState.total_mes_fmt, "calendar", "#3b82f6"),
                _kpi_card("Total do Ano", ReceitasState.total_ano_fmt, "trending-up", "#f59e0b"),
                columns="3", spacing="4", width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.cond(ReceitasState.show_all, rx.icon("eye-off", size=14), rx.icon("eye", size=14)),
                    rx.cond(ReceitasState.show_all, "Visão Resumida", "Visão Completa"),
                    on_click=ReceitasState.toggle_show_all,
                    variant="soft", color_scheme="gray", size="2",
                ),
                rx.dialog.root(
                    rx.dialog.trigger(
                        rx.button(
                            rx.icon("plus", size=16),
                            "Nova Receita",
                            on_click=ReceitasState.open_new,
                            color_scheme="green",
                        ),
                    ),
                    rx.dialog.content(
                        rx.dialog.title("Receita"),
                        _receita_form(),
                        rx.hstack(
                            rx.spacer(),
                            rx.button("Cancelar", variant="soft", color_scheme="gray",
                                      on_click=ReceitasState.close_dialog),
                            rx.button("Salvar", on_click=ReceitasState.save, color_scheme="green"),
                            spacing="2",
                            margin_top="1em",
                        ),
                        max_width="560px",
                    ),
                    open=ReceitasState.dialog_open,
                    on_open_change=ReceitasState.set_dialog_open,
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
                                display=rx.cond(ReceitasState.show_all, "table-cell", "none"),
                            ),
                            _sort_th("Data", "data"),
                            rx.table.column_header_cell("Origem", color="#334155"),
                            _sort_th("Valor", "valor"),
                            rx.table.column_header_cell("Conta Destino", color="#334155"),
                            rx.table.column_header_cell("Forma de Recebimento", color="#334155"),
                            rx.table.column_header_cell("Responsável", color="#334155"),
                            rx.table.column_header_cell(
                                "Observação", color="#334155",
                                display=rx.cond(ReceitasState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(""),
                        )
                    ),
                    rx.table.body(rx.foreach(ReceitasState.records, _table_row)),
                    width="100%",
                ),
                width="100%",
                background="white",
                overflow_x="auto",
            ),
            spacing="3",
            width="100%",
        ),
        title="Receitas",
    )
