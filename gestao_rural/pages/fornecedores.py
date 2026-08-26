from typing import List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import Fornecedor
from gestao_rural.components.layout import page_layout


class FornecedorRecord(BaseModel):
    id: int = 0
    nome: str = ""
    razao_social: str = ""
    cnpj_cpf: str = ""
    endereco: str = ""
    telefone: str = ""
    email: str = ""


class FornecedoresState(AuthState):
    registros: List[FornecedorRecord] = []
    dialog_open: bool = False
    editing_id: int = 0
    f_nome: str = ""
    f_razao_social: str = ""
    f_cnpj_cpf: str = ""
    f_endereco: str = ""
    f_telefone: str = ""
    f_email: str = ""
    f_error: str = ""
    show_all: bool = False

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_registros()

    def _load_registros(self):
        with rx.session() as session:
            rows = session.exec(select(Fornecedor).order_by(Fornecedor.nome)).all()
            self.registros = [
                FornecedorRecord(
                    id=r.id_fornecedor or 0,
                    nome=r.nome,
                    razao_social=r.razao_social,
                    cnpj_cpf=r.cnpj_cpf,
                    endereco=r.endereco,
                    telefone=r.telefone,
                    email=r.email,
                )
                for r in rows
            ]

    def open_new(self):
        self.editing_id = 0
        self.f_nome = ""
        self.f_razao_social = ""
        self.f_cnpj_cpf = ""
        self.f_endereco = ""
        self.f_telefone = ""
        self.f_email = ""
        self.f_error = ""
        self.dialog_open = True

    def open_edit(self, rec: FornecedorRecord):
        self.editing_id = rec.id
        self.f_nome = rec.nome
        self.f_razao_social = rec.razao_social
        self.f_cnpj_cpf = rec.cnpj_cpf
        self.f_endereco = rec.endereco
        self.f_telefone = rec.telefone
        self.f_email = rec.email
        self.f_error = ""
        self.dialog_open = True

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def save(self):
        if not self.f_nome.strip() or not self.f_cnpj_cpf.strip():
            self.f_error = "Nome e CNPJ/CPF são obrigatórios."
            return
        self.f_error = ""
        with rx.session() as session:
            if self.editing_id:
                f = session.get(Fornecedor, self.editing_id)
                if f:
                    f.nome = self.f_nome.strip()
                    f.razao_social = self.f_razao_social.strip()
                    f.cnpj_cpf = self.f_cnpj_cpf.strip()
                    f.endereco = self.f_endereco.strip()
                    f.telefone = self.f_telefone.strip()
                    f.email = self.f_email.strip()
                    session.add(f)
                    session.commit()
            else:
                session.add(Fornecedor(
                    nome=self.f_nome.strip(),
                    razao_social=self.f_razao_social.strip(),
                    cnpj_cpf=self.f_cnpj_cpf.strip(),
                    endereco=self.f_endereco.strip(),
                    telefone=self.f_telefone.strip(),
                    email=self.f_email.strip(),
                ))
                session.commit()
        self.dialog_open = False
        self._load_registros()

    def delete(self, rec_id: int):
        with rx.session() as session:
            f = session.get(Fornecedor, rec_id)
            if f:
                session.delete(f)
                session.commit()
        self._load_registros()

    def set_f_nome(self, v: str): self.f_nome = v
    def set_f_razao_social(self, v: str): self.f_razao_social = v
    def set_f_cnpj_cpf(self, v: str): self.f_cnpj_cpf = v
    def set_f_endereco(self, v: str): self.f_endereco = v
    def set_f_telefone(self, v: str): self.f_telefone = v
    def set_f_email(self, v: str): self.f_email = v

    def toggle_show_all(self):
        self.show_all = not self.show_all


def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _fornecedor_form() -> rx.Component:
    return rx.vstack(
        rx.cond(
            FornecedoresState.f_error != "",
            rx.callout(FornecedoresState.f_error, icon="triangle-alert",
                       color_scheme="red", variant="soft", width="100%"),
            rx.box(),
        ),
        rx.grid(
            _form_field(
                "Nome *",
                rx.input(
                    placeholder="Nome ou nome fantasia",
                    value=FornecedoresState.f_nome,
                    on_change=FornecedoresState.set_f_nome,
                    width="100%",
                ),
            ),
            _form_field(
                "Razão Social",
                rx.input(
                    placeholder="Razão social completa",
                    value=FornecedoresState.f_razao_social,
                    on_change=FornecedoresState.set_f_razao_social,
                    width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "CNPJ / CPF *",
                rx.input(
                    placeholder="00.000.000/0000-00",
                    value=FornecedoresState.f_cnpj_cpf,
                    on_change=FornecedoresState.set_f_cnpj_cpf,
                    width="100%",
                ),
            ),
            _form_field(
                "Telefone",
                rx.input(
                    placeholder="(00) 00000-0000",
                    value=FornecedoresState.f_telefone,
                    on_change=FornecedoresState.set_f_telefone,
                    width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        _form_field(
            "Endereço",
            rx.input(
                placeholder="Rua, número, cidade — UF",
                value=FornecedoresState.f_endereco,
                on_change=FornecedoresState.set_f_endereco,
                width="100%",
            ),
        ),
        _form_field(
            "E-mail",
            rx.input(
                placeholder="contato@empresa.com.br",
                value=FornecedoresState.f_email,
                on_change=FornecedoresState.set_f_email,
                width="100%",
            ),
        ),
        spacing="3", width="100%",
    )


def _table_row(rec: FornecedorRecord) -> rx.Component:
    _hidden = rx.cond(FornecedoresState.show_all, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(
            rx.text(rec.id.to_string(), size="1", color="#94a3b8"),
            display=_hidden,
        ),
        rx.table.cell(rx.text(rec.nome, size="2", font_weight="500")),
        rx.table.cell(rx.text(rec.razao_social, size="2", color="#475569")),
        rx.table.cell(
            rx.cond(
                rec.cnpj_cpf != "",
                rx.badge(rec.cnpj_cpf, variant="outline", size="1"),
                rx.text("—", size="1", color="#94a3b8"),
            )
        ),
        rx.table.cell(rx.text(rec.telefone, size="2")),
        rx.table.cell(rx.text(rec.email, size="2")),
        rx.table.cell(
            rx.text(rec.endereco, size="2", color="#475569"),
            display=_hidden,
        ),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost", color_scheme="blue", size="1",
                    on_click=lambda: FornecedoresState.open_edit(rec),
                ),
                rx.icon_button(
                    rx.icon("trash-2", size=14),
                    variant="ghost", color_scheme="red", size="1",
                    on_click=lambda: FornecedoresState.delete(rec.id),
                ),
                spacing="1",
            )
        ),
    )


def fornecedores_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            rx.dialog.root(
                rx.dialog.content(
                    rx.dialog.title(
                        rx.cond(
                            FornecedoresState.editing_id > 0,
                            "Editar Fornecedor",
                            "Novo Fornecedor",
                        )
                    ),
                    _fornecedor_form(),
                    rx.hstack(
                        rx.spacer(),
                        rx.button(
                            "Cancelar", variant="soft", color_scheme="gray",
                            on_click=FornecedoresState.set_dialog_open(False),
                        ),
                        rx.button(
                            "Salvar", color_scheme="blue",
                            on_click=FornecedoresState.save,
                        ),
                        spacing="2", margin_top="1em",
                    ),
                    max_width="580px",
                ),
                open=FornecedoresState.dialog_open,
                on_open_change=FornecedoresState.set_dialog_open,
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.cond(
                        FornecedoresState.show_all,
                        rx.icon("eye-off", size=14),
                        rx.icon("eye", size=14),
                    ),
                    rx.cond(FornecedoresState.show_all, "Visão Resumida", "Visão Completa"),
                    on_click=FornecedoresState.toggle_show_all,
                    variant="soft", color_scheme="gray", size="2",
                ),
                rx.button(
                    rx.icon("plus", size=16), "Novo Fornecedor",
                    on_click=FornecedoresState.open_new,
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
                                display=rx.cond(FornecedoresState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell("Nome", color="#334155"),
                            rx.table.column_header_cell("Razão Social", color="#334155"),
                            rx.table.column_header_cell("CNPJ / CPF", color="#334155"),
                            rx.table.column_header_cell("Telefone", color="#334155"),
                            rx.table.column_header_cell("E-mail", color="#334155"),
                            rx.table.column_header_cell(
                                "Endereço", color="#334155",
                                display=rx.cond(FornecedoresState.show_all, "table-cell", "none"),
                            ),
                            rx.table.column_header_cell(""),
                        )
                    ),
                    rx.table.body(
                        rx.foreach(FornecedoresState.registros, _table_row)
                    ),
                    width="100%",
                ),
                width="100%", background="white", overflow_x="auto",
            ),
            spacing="3", width="100%",
        ),
        title="Fornecedores",
    )
