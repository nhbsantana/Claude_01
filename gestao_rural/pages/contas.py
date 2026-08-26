from typing import List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import Conta
from gestao_rural.components.layout import page_layout


class ContaRecord(BaseModel):
    id: int = 0
    nome: str = ""
    banco: str = ""
    agencia: str = ""
    numero_conta: str = ""
    observacao: str = ""


class ContasState(AuthState):
    registros: List[ContaRecord] = []
    dialog_open: bool = False
    editing_id: int = 0
    f_nome: str = ""
    f_banco: str = ""
    f_agencia: str = ""
    f_numero_conta: str = ""
    f_observacao: str = ""
    f_error: str = ""
    show_all: bool = False

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_registros()

    def _load_registros(self):
        with rx.session() as session:
            rows = session.exec(select(Conta).order_by(Conta.nome)).all()
            self.registros = [
                ContaRecord(
                    id=r.id_conta or 0,
                    nome=r.nome,
                    banco=r.banco,
                    agencia=r.agencia,
                    numero_conta=r.numero_conta,
                    observacao=r.observacao,
                )
                for r in rows
            ]

    def open_new(self):
        self.editing_id = 0
        self.f_nome = ""
        self.f_banco = ""
        self.f_agencia = ""
        self.f_numero_conta = ""
        self.f_observacao = ""
        self.f_error = ""
        self.dialog_open = True

    def open_edit(self, rec: ContaRecord):
        self.editing_id = rec.id
        self.f_nome = rec.nome
        self.f_banco = rec.banco
        self.f_agencia = rec.agencia
        self.f_numero_conta = rec.numero_conta
        self.f_observacao = rec.observacao
        self.f_error = ""
        self.dialog_open = True

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def save(self):
        if not self.f_nome.strip() or not self.f_banco.strip():
            self.f_error = "Nome e Banco são obrigatórios."
            return
        self.f_error = ""
        with rx.session() as session:
            if self.editing_id:
                c = session.get(Conta, self.editing_id)
                if c:
                    c.nome = self.f_nome.strip()
                    c.banco = self.f_banco.strip()
                    c.agencia = self.f_agencia.strip()
                    c.numero_conta = self.f_numero_conta.strip()
                    c.observacao = self.f_observacao.strip()
                    session.add(c)
                    session.commit()
            else:
                session.add(Conta(
                    nome=self.f_nome.strip(),
                    banco=self.f_banco.strip(),
                    agencia=self.f_agencia.strip(),
                    numero_conta=self.f_numero_conta.strip(),
                    observacao=self.f_observacao.strip(),
                ))
                session.commit()
        self.dialog_open = False
        self._load_registros()

    def delete(self, rec_id: int):
        with rx.session() as session:
            c = session.get(Conta, rec_id)
            if c:
                session.delete(c)
                session.commit()
        self._load_registros()

    def set_f_nome(self, v: str): self.f_nome = v
    def set_f_banco(self, v: str): self.f_banco = v
    def set_f_agencia(self, v: str): self.f_agencia = v
    def set_f_numero_conta(self, v: str): self.f_numero_conta = v
    def set_f_observacao(self, v: str): self.f_observacao = v

    def toggle_show_all(self):
        self.show_all = not self.show_all


def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _conta_form() -> rx.Component:
    return rx.vstack(
        rx.cond(
            ContasState.f_error != "",
            rx.callout(ContasState.f_error, icon="triangle-alert",
                       color_scheme="red", variant="soft", width="100%"),
            rx.box(),
        ),
        rx.grid(
            _form_field(
                "Nome *",
                rx.input(
                    placeholder="Apelido da conta (ex: Caixa - Conta Corrente)",
                    value=ContasState.f_nome,
                    on_change=ContasState.set_f_nome,
                    width="100%",
                ),
            ),
            _form_field(
                "Banco *",
                rx.input(
                    placeholder="Ex: Caixa, Bradesco",
                    value=ContasState.f_banco,
                    on_change=ContasState.set_f_banco,
                    width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Agência",
                rx.input(
                    placeholder="0000",
                    value=ContasState.f_agencia,
                    on_change=ContasState.set_f_agencia,
                    width="100%",
                ),
            ),
            _form_field(
                "Número da Conta",
                rx.input(
                    placeholder="00000-0",
                    value=ContasState.f_numero_conta,
                    on_change=ContasState.set_f_numero_conta,
                    width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        _form_field(
            "Observação",
            rx.input(
                placeholder="Observações...",
                value=ContasState.f_observacao,
                on_change=ContasState.set_f_observacao,
                width="100%",
            ),
        ),
        spacing="3", width="100%",
    )


def _table_row(rec: ContaRecord) -> rx.Component:
    _hidden = rx.cond(ContasState.show_all, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(
            rx.text(rec.id.to_string(), size="1", color="#94a3b8"),
            display=_hidden,
        ),
        rx.table.cell(rx.text(rec.nome, size="2", font_weight="500")),
        rx.table.cell(rx.text(rec.banco, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.agencia, size="2")),
        rx.table.cell(rx.text(rec.numero_conta, size="2")),
        rx.table.cell(
            rx.text(rec.observacao, size="2", color="#475569"),
            display=_hidden,
        ),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost", color_scheme="blue", size="1",
                    on_click=lambda: ContasState.open_edit(rec),
                ),
                rx.icon_button(
                    rx.icon("trash-2", size=14),
                    variant="ghost", color_scheme="red", size="1",
                    on_click=lambda: ContasState.delete(rec.id),
                ),
                spacing="1",
            )
        ),
    )


def contas_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            rx.dialog.root(
                rx.dialog.content(
                    rx.dialog.title(
                        rx.cond(
                            ContasState.editing_id > 0,
                            "Editar Conta",
                            "Nova Conta",
                        )
                    ),
                    _conta_form(),
                    rx.hstack(
                        rx.spacer(),
                        rx.button(
                            "Cancelar", variant="soft", color_scheme="gray",
                            on_click=ContasState.set_dialog_open(False),
                        ),
                        rx.button(
                            "Salvar", color_scheme="blue",
                            on_click=ContasState.save,
                        ),
                        spacing="2", margin_top="1em",
                    ),
                    max_width="580px",
                ),
                open=ContasState.dialog_open,
                on_open_change=ContasState.set_dialog_open,
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.cond(
                        ContasState.show_all,
                        rx.icon("eye-off", size=14),
                        rx.icon("eye", size=14),
                    ),
                    rx.cond(ContasState.show_all, "Visão Resumida", "Visão Completa"),
                    on_click=ContasState.toggle_show_all,
                    variant="soft", color_scheme="gray", size="2",
                ),
                rx.button(
                    rx.icon("plus", size=16), "Nova Conta",
                    on_click=ContasState.open_new,
                    color_scheme="blue",
                ),
                width="100%", margin_bottom="0.5em", spacing="2",
            ),
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell(
                                "ID", color="#334155",
                                display=rx.cond(ContasState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell("Nome", color="#334155"),
                            rx.table.column_header_cell("Banco", color="#334155"),
                            rx.table.column_header_cell("Agência", color="#334155"),
                            rx.table.column_header_cell("Conta", color="#334155"),
                            rx.table.column_header_cell(
                                "Observação", color="#334155",
                                display=rx.cond(ContasState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(""),
                        )
                    ),
                    rx.table.body(
                        rx.foreach(ContasState.registros, _table_row)
                    ),
                    width="100%",
                ),
                width="100%", background="white", overflow_x="auto",
            ),
            spacing="3", width="100%",
        ),
        title="Contas",
    )
