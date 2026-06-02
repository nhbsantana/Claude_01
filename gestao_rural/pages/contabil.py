from typing import List
from sqlmodel import select
from pydantic import BaseModel
import reflex as rx
from gestao_rural.auth import AuthState
from gestao_rural.models import Contabil, Financeiro, ClassificacaoOpcoes
from gestao_rural.components.layout import page_layout
from gestao_rural.pages.itens_nota import ItemNotaState, itens_nota_dialog
import datetime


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
    observacao: str = ""
    forma_pagamento: str = ""
    ids_financeiro: List[int] = []


class FinanceiroOption(BaseModel):
    id: int = 0
    label: str = ""


class ContabilState(AuthState):
    records: List[ContabilRecord] = []
    opcoes_1: List[str] = []
    opcoes_2: List[str] = []
    opcoes_3: List[str] = []
    opcoes_4: List[str] = []
    financeiro_options: List[FinanceiroOption] = []

    filtro_data_inicio: str = ""
    filtro_data_fim: str = ""
    filtro_fornecedor: str = ""
    filtro_valor_min: str = ""
    filtro_valor_max: str = ""

    total_geral: float = 0.0
    total_mes: float = 0.0
    total_ano: float = 0.0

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
    f_ids_financeiro: List[int] = []

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_opcoes()
        self._load_financeiro_options()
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

    def _load_financeiro_options(self):
        with rx.session() as session:
            fins = session.exec(select(Financeiro)).all()
            self.financeiro_options = [
                FinanceiroOption(
                    id=f.id_financeiro or 0,
                    label=f"#{f.id_financeiro} — {f.recebedor} R${f.valor_sitio:.2f}",
                )
                for f in fins
            ]

    def _load_records(self):
        import datetime
        hoje = datetime.date.today()
        mes_atual = hoje.strftime("%Y-%m")
        ano_atual = hoje.strftime("%Y")

        with rx.session() as session:
            all_rows = session.exec(select(Contabil)).all()
            self.total_geral = sum(r.valor for r in all_rows)
            self.total_mes = sum(r.valor for r in all_rows if r.data.startswith(mes_atual))
            self.total_ano = sum(r.valor for r in all_rows if r.data.startswith(ano_atual))

            query = select(Contabil)
            if self.filtro_data_inicio:
                query = query.where(Contabil.data >= self.filtro_data_inicio)
            if self.filtro_data_fim:
                query = query.where(Contabil.data <= self.filtro_data_fim)
            if self.filtro_fornecedor:
                query = query.where(
                    Contabil.fornecedor.ilike(f"%{self.filtro_fornecedor}%")
                )
            if self.filtro_valor_min:
                try:
                    query = query.where(
                        Contabil.valor >= float(self.filtro_valor_min.replace(",", "."))
                    )
                except ValueError:
                    pass
            if self.filtro_valor_max:
                try:
                    query = query.where(
                        Contabil.valor <= float(self.filtro_valor_max.replace(",", "."))
                    )
                except ValueError:
                    pass
            query = query.order_by(Contabil.data.desc())
            rows = session.exec(query).all()
            self.records = [
                ContabilRecord(
                    id=r.id_contabil or 0,
                    data=r.data,
                    num_nota=r.num_nota,
                    fornecedor=r.fornecedor,
                    valor=r.valor,
                    classificacao_1=r.classificacao_1,
                    classificacao_2=r.classificacao_2,
                    classificacao_3=r.classificacao_3,
                    classificacao_4=r.classificacao_4,
                    responsavel=r.responsavel,
                    reembolsado=r.reembolsado,
                    quitado=r.quitado,
                    observacao=r.observacao,
                    forma_pagamento=r.forma_pagamento,
                    ids_financeiro=r.ids_financeiro or [],
                )
                for r in rows
            ]

    def _recalculate_quitado(self, contabil_id: int, session):
        contabil = session.get(Contabil, contabil_id)
        if not contabil:
            return
        if not contabil.ids_financeiro:
            contabil.quitado = False
        else:
            fins = session.exec(
                select(Financeiro).where(
                    Financeiro.id_financeiro.in_(contabil.ids_financeiro)
                )
            ).all()
            contabil.quitado = sum(f.valor_sitio for f in fins) >= contabil.valor
        session.add(contabil)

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
        self.f_ids_financeiro = []
        self.dialog_open = True

    def open_edit(self, rec: ContabilRecord):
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
        self.f_ids_financeiro = list(rec.ids_financeiro)
        self.dialog_open = True

    def close_dialog(self):
        self.dialog_open = False

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def set_f_data(self, v: str):
        self.f_data = v

    def set_f_num_nota(self, v: str):
        self.f_num_nota = v

    def set_f_fornecedor(self, v: str):
        self.f_fornecedor = v

    def set_f_valor(self, v: str):
        self.f_valor = v

    def set_f_observacao(self, v: str):
        self.f_observacao = v

    def set_f_forma_pagamento(self, v: str):
        self.f_forma_pagamento = v

    def set_f_responsavel(self, v: str):
        self.f_responsavel = v

    def set_f_reembolsado(self, v: bool):
        self.f_reembolsado = v

    def set_f_classificacao_1(self, v: str):
        self.f_classificacao_1 = v

    def set_f_classificacao_2(self, v: str):
        self.f_classificacao_2 = v

    def set_f_classificacao_3(self, v: str):
        self.f_classificacao_3 = v

    def set_f_classificacao_4(self, v: str):
        self.f_classificacao_4 = v

    def toggle_financeiro(self, fin_id: int):
        if fin_id in self.f_ids_financeiro:
            self.f_ids_financeiro = [x for x in self.f_ids_financeiro if x != fin_id]
        else:
            self.f_ids_financeiro = [*self.f_ids_financeiro, fin_id]

    def save(self):
        try:
            valor = float(self.f_valor.replace(",", "."))
        except ValueError:
            return

        with rx.session() as session:
            if self.editing_id:
                rec = session.get(Contabil, self.editing_id)
                if rec:
                    rec.data = self.f_data
                    rec.num_nota = self.f_num_nota
                    rec.fornecedor = self.f_fornecedor
                    rec.valor = valor
                    rec.observacao = self.f_observacao
                    rec.forma_pagamento = self.f_forma_pagamento
                    rec.responsavel = self.f_responsavel
                    rec.reembolsado = self.f_reembolsado
                    rec.classificacao_1 = self.f_classificacao_1
                    rec.classificacao_2 = self.f_classificacao_2
                    rec.classificacao_3 = self.f_classificacao_3
                    rec.classificacao_4 = self.f_classificacao_4
                    rec.ids_financeiro = list(self.f_ids_financeiro)
                    session.add(rec)
                    session.commit()
                    self._recalculate_quitado(self.editing_id, session)
                    session.commit()
            else:
                rec = Contabil(
                    data=self.f_data,
                    num_nota=self.f_num_nota,
                    fornecedor=self.f_fornecedor,
                    valor=valor,
                    observacao=self.f_observacao,
                    forma_pagamento=self.f_forma_pagamento,
                    responsavel=self.f_responsavel,
                    reembolsado=self.f_reembolsado,
                    classificacao_1=self.f_classificacao_1,
                    classificacao_2=self.f_classificacao_2,
                    classificacao_3=self.f_classificacao_3,
                    classificacao_4=self.f_classificacao_4,
                    ids_financeiro=list(self.f_ids_financeiro),
                )
                session.add(rec)
                session.commit()
                session.refresh(rec)
                if rec.id_contabil:
                    self._recalculate_quitado(rec.id_contabil, session)
                    session.commit()

        self.dialog_open = False
        self._load_records()

    def delete(self, rec_id: int):
        with rx.session() as session:
            rec = session.get(Contabil, rec_id)
            if rec:
                session.delete(rec)
                session.commit()
        self._load_records()


def _bool_badge(value: bool, true_label: str, false_label: str) -> rx.Component:
    return rx.cond(
        value,
        rx.badge(true_label, color_scheme="green", variant="soft"),
        rx.badge(false_label, color_scheme="gray", variant="soft"),
    )


def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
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
                rx.input(
                    placeholder="Ex: Boleto, Pix, Cartão",
                    value=ContabilState.f_forma_pagamento,
                    on_change=ContabilState.set_f_forma_pagamento,
                    width="100%",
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
        rx.cond(
            ContabilState.financeiro_options.length() > 0,
            rx.box(
                rx.text("Vincular Pagamentos", size="1", font_weight="500", color="#1e293b", margin_bottom="6px"),
                rx.vstack(
                    rx.foreach(
                        ContabilState.financeiro_options,
                        lambda opt: rx.hstack(
                            rx.checkbox(
                                checked=ContabilState.f_ids_financeiro.contains(opt.id),
                                on_change=lambda _: ContabilState.toggle_financeiro(opt.id),
                            ),
                            rx.text(opt.label, size="1"),
                            spacing="2",
                            align="center",
                        ),
                    ),
                    spacing="1",
                    max_height="120px",
                    overflow_y="auto",
                    padding="0.5em",
                    border="1px solid #e2e8f0",
                    border_radius="6px",
                ),
                width="100%",
            ),
            rx.box(),
        ),
        spacing="3",
        width="100%",
    )


def _table_row(rec: ContabilRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rec.data, white_space="nowrap"),
        rx.table.cell(rec.num_nota),
        rx.table.cell(rec.fornecedor),
        rx.table.cell(
            rx.text(
                rx.cond(rec.valor > 0, f"R$ {rec.valor:.2f}", "—"),
                size="2",
            )
        ),
        rx.table.cell(rec.classificacao_1, white_space="nowrap"),
        rx.table.cell(rec.classificacao_2, white_space="nowrap"),
        rx.table.cell(rec.classificacao_3, white_space="nowrap"),
        rx.table.cell(rec.classificacao_4, white_space="nowrap"),
        rx.table.cell(_bool_badge(rec.reembolsado, "Sim", "Não")),
        rx.table.cell(_bool_badge(rec.quitado, "Quitado", "Pendente")),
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


def contabil_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            itens_nota_dialog(),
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
                            rx.button(
                                "Cancelar",
                                variant="soft",
                                color_scheme="gray",
                                on_click=ContabilState.close_dialog,
                            ),
                            rx.button(
                                "Salvar",
                                on_click=ContabilState.save,
                                color_scheme="blue",
                            ),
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
            # Painel de filtros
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
                            rx.input(
                                type="date",
                                value=ContabilState.filtro_data_inicio,
                                on_change=ContabilState.set_filtro_data_inicio,
                                width="100%",
                                size="2",
                            ),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Data final", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(
                                type="date",
                                value=ContabilState.filtro_data_fim,
                                on_change=ContabilState.set_filtro_data_fim,
                                width="100%",
                                size="2",
                            ),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Fornecedor", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(
                                placeholder="Buscar por nome...",
                                value=ContabilState.filtro_fornecedor,
                                on_change=ContabilState.set_filtro_fornecedor,
                                on_key_down=lambda k: rx.cond(
                                    k == "Enter",
                                    ContabilState.aplicar_filtros(),
                                    rx.noop(),
                                ),
                                width="100%",
                                size="2",
                            ),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Valor mínimo (R$)", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(
                                placeholder="0,00",
                                value=ContabilState.filtro_valor_min,
                                on_change=ContabilState.set_filtro_valor_min,
                                width="100%",
                                size="2",
                            ),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Valor máximo (R$)", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(
                                placeholder="0,00",
                                value=ContabilState.filtro_valor_max,
                                on_change=ContabilState.set_filtro_valor_max,
                                width="100%",
                                size="2",
                            ),
                            width="100%",
                        ),
                        rx.hstack(
                            rx.button(
                                rx.icon("search", size=14),
                                "Filtrar",
                                on_click=ContabilState.aplicar_filtros,
                                color_scheme="blue",
                                size="2",
                                width="100%",
                            ),
                            rx.button(
                                rx.icon("x", size=14),
                                "Limpar",
                                on_click=ContabilState.limpar_filtros,
                                variant="soft",
                                color_scheme="gray",
                                size="2",
                                width="100%",
                            ),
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
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell("Data", color="#334155"),
                            rx.table.column_header_cell("Nota", color="#334155"),
                            rx.table.column_header_cell("Fornecedor", color="#334155"),
                            rx.table.column_header_cell("Valor", color="#334155"),
                            rx.table.column_header_cell("Cl.1", color="#334155"),
                            rx.table.column_header_cell("Cl.2", color="#334155"),
                            rx.table.column_header_cell("Cl.3", color="#334155"),
                            rx.table.column_header_cell("Cl.4", color="#334155"),
                            rx.table.column_header_cell("Reemb.", color="#334155"),
                            rx.table.column_header_cell("Status", color="#334155"),
                            rx.table.column_header_cell(""),
                        )
                    ),
                    rx.table.body(
                        rx.foreach(ContabilState.records, _table_row),
                    ),
                    width="100%",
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
