from typing import List
from sqlmodel import select
from pydantic import BaseModel
import reflex as rx
from gestao_rural.auth import AuthState
from gestao_rural.models import Usuario
from gestao_rural.database import hash_password
from gestao_rural.components.layout import page_layout


class UsuarioItem(BaseModel):
    id: int = 0
    username: str = ""
    role: str = ""
    ativo: bool = True


class UsuariosState(AuthState):
    records: List[UsuarioItem] = []

    # Dialogo novo usuário
    novo_dialog_open: bool = False
    novo_username: str = ""
    novo_password: str = ""
    novo_role: str = "user"

    # Dialogo trocar senha
    senha_dialog_open: bool = False
    senha_user_id: int = 0
    senha_user_label: str = ""
    nova_senha: str = ""
    confirmar_senha: str = ""

    error_msg: str = ""

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        if self.role != "admin":
            return rx.redirect("/dashboard")
        self._load()

    def _load(self):
        with rx.session() as session:
            rows = session.exec(select(Usuario).order_by(Usuario.username)).all()
            self.records = [
                UsuarioItem(id=r.id or 0, username=r.username, role=r.role, ativo=r.ativo)
                for r in rows
            ]

    # --- Novo usuário ---
    def open_novo(self):
        self.novo_username = ""
        self.novo_password = ""
        self.novo_role = "user"
        self.error_msg = ""
        self.novo_dialog_open = True

    def set_novo_dialog_open(self, v: bool):
        self.novo_dialog_open = v

    def set_novo_username(self, v: str):
        self.novo_username = v

    def set_novo_password(self, v: str):
        self.novo_password = v

    def set_novo_role(self, v: str):
        self.novo_role = v

    def salvar_novo(self):
        self.error_msg = ""
        if not self.novo_username.strip() or not self.novo_password.strip():
            self.error_msg = "Preencha usuário e senha."
            return
        with rx.session() as session:
            if session.exec(select(Usuario).where(Usuario.username == self.novo_username.strip())).first():
                self.error_msg = "Nome de usuário já existe."
                return
            session.add(Usuario(
                username=self.novo_username.strip(),
                senha_hash=hash_password(self.novo_password),
                role=self.novo_role,
                ativo=True,
            ))
            session.commit()
        self.novo_dialog_open = False
        self._load()

    # --- Trocar senha ---
    def open_senha(self, item: UsuarioItem):
        self.senha_user_id = item.id
        self.senha_user_label = item.username
        self.nova_senha = ""
        self.confirmar_senha = ""
        self.error_msg = ""
        self.senha_dialog_open = True

    def set_senha_dialog_open(self, v: bool):
        self.senha_dialog_open = v

    def set_nova_senha(self, v: str):
        self.nova_senha = v

    def set_confirmar_senha(self, v: str):
        self.confirmar_senha = v

    def salvar_senha(self):
        self.error_msg = ""
        if not self.nova_senha:
            self.error_msg = "Informe a nova senha."
            return
        if self.nova_senha != self.confirmar_senha:
            self.error_msg = "As senhas não coincidem."
            return
        with rx.session() as session:
            user = session.get(Usuario, self.senha_user_id)
            if user:
                user.senha_hash = hash_password(self.nova_senha)
                session.add(user)
                session.commit()
        self.senha_dialog_open = False
        self._load()

    # --- Toggle ativo ---
    def toggle_ativo(self, user_id: int):
        with rx.session() as session:
            user = session.get(Usuario, user_id)
            if user and user.username != "admin":
                user.ativo = not user.ativo
                session.add(user)
                session.commit()
        self._load()

    # --- Excluir ---
    def excluir(self, user_id: int):
        with rx.session() as session:
            user = session.get(Usuario, user_id)
            if user and user.username != "admin":
                session.delete(user)
                session.commit()
        self._load()


def _novo_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.trigger(
            rx.button(
                rx.icon("user-plus", size=16),
                "Novo Usuário",
                on_click=UsuariosState.open_novo,
                color_scheme="blue",
            ),
        ),
        rx.dialog.content(
            rx.dialog.title("Novo Usuário"),
            rx.vstack(
                rx.cond(
                    UsuariosState.error_msg != "",
                    rx.callout(UsuariosState.error_msg, icon="circle-alert", color="red", variant="soft"),
                    rx.box(),
                ),
                rx.box(
                    rx.text("Usuário", size="2", font_weight="500", margin_bottom="4px"),
                    rx.input(
                        value=UsuariosState.novo_username,
                        on_change=UsuariosState.set_novo_username,
                        placeholder="Nome de usuário",
                        width="100%",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Senha", size="2", font_weight="500", margin_bottom="4px"),
                    rx.input(
                        type="password",
                        value=UsuariosState.novo_password,
                        on_change=UsuariosState.set_novo_password,
                        placeholder="Senha",
                        width="100%",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Perfil", size="2", font_weight="500", margin_bottom="4px"),
                    rx.select(
                        ["user", "admin"],
                        value=UsuariosState.novo_role,
                        on_change=UsuariosState.set_novo_role,
                        width="100%",
                    ),
                    width="100%",
                ),
                rx.hstack(
                    rx.spacer(),
                    rx.button("Cancelar", variant="soft", color_scheme="gray",
                              on_click=UsuariosState.set_novo_dialog_open(False)),
                    rx.button("Criar", color_scheme="blue", on_click=UsuariosState.salvar_novo),
                    spacing="2",
                    margin_top="1em",
                ),
                spacing="3",
                width="100%",
            ),
            max_width="400px",
        ),
        open=UsuariosState.novo_dialog_open,
        on_open_change=UsuariosState.set_novo_dialog_open,
    )


def _senha_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title(
                rx.hstack(
                    rx.text("Trocar senha —"),
                    rx.text(UsuariosState.senha_user_label, font_weight="bold"),
                    spacing="1",
                )
            ),
            rx.vstack(
                rx.cond(
                    UsuariosState.error_msg != "",
                    rx.callout(UsuariosState.error_msg, icon="circle-alert", color="red", variant="soft"),
                    rx.box(),
                ),
                rx.box(
                    rx.text("Nova Senha", size="2", font_weight="500", margin_bottom="4px"),
                    rx.input(
                        type="password",
                        value=UsuariosState.nova_senha,
                        on_change=UsuariosState.set_nova_senha,
                        placeholder="Nova senha",
                        width="100%",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Confirmar Senha", size="2", font_weight="500", margin_bottom="4px"),
                    rx.input(
                        type="password",
                        value=UsuariosState.confirmar_senha,
                        on_change=UsuariosState.set_confirmar_senha,
                        placeholder="Confirme a nova senha",
                        width="100%",
                    ),
                    width="100%",
                ),
                rx.hstack(
                    rx.spacer(),
                    rx.button("Cancelar", variant="soft", color_scheme="gray",
                              on_click=UsuariosState.set_senha_dialog_open(False)),
                    rx.button("Salvar", color_scheme="blue", on_click=UsuariosState.salvar_senha),
                    spacing="2",
                    margin_top="1em",
                ),
                spacing="3",
                width="100%",
            ),
            max_width="400px",
        ),
        open=UsuariosState.senha_dialog_open,
        on_open_change=UsuariosState.set_senha_dialog_open,
    )


def _table_row(u: UsuarioItem) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(u.username, size="2", font_weight="500", color="#1e293b")),
        rx.table.cell(
            rx.badge(
                u.role,
                color_scheme=rx.cond(u.role == "admin", "purple", "blue"),
                variant="soft",
            )
        ),
        rx.table.cell(
            rx.badge(
                rx.cond(u.ativo, "Ativo", "Inativo"),
                color_scheme=rx.cond(u.ativo, "green", "red"),
                variant="soft",
            )
        ),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("key-round", size=14),
                    variant="ghost",
                    color_scheme="blue",
                    size="1",
                    title="Trocar senha",
                    on_click=lambda: UsuariosState.open_senha(u),
                ),
                rx.icon_button(
                    rx.icon(
                        rx.cond(u.ativo, "toggle-right", "toggle-left"),
                        size=14,
                    ),
                    variant="ghost",
                    color_scheme=rx.cond(u.ativo, "orange", "green"),
                    size="1",
                    title=rx.cond(u.ativo, "Desativar", "Ativar"),
                    on_click=lambda: UsuariosState.toggle_ativo(u.id),
                    disabled=u.username == "admin",
                ),
                rx.icon_button(
                    rx.icon("trash-2", size=14),
                    variant="ghost",
                    color_scheme="red",
                    size="1",
                    title="Excluir",
                    on_click=lambda: UsuariosState.excluir(u.id),
                    disabled=u.username == "admin",
                ),
                spacing="1",
            )
        ),
    )


def usuarios_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            _senha_dialog(),
            rx.hstack(
                rx.spacer(),
                _novo_dialog(),
                width="100%",
                margin_bottom="1em",
            ),
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell("Usuário", color="#334155"),
                            rx.table.column_header_cell("Perfil", color="#334155"),
                            rx.table.column_header_cell("Status", color="#334155"),
                            rx.table.column_header_cell("Ações", color="#334155"),
                        )
                    ),
                    rx.table.body(
                        rx.foreach(UsuariosState.records, _table_row),
                    ),
                    width="100%",
                ),
                background="white",
                width="100%",
            ),
            spacing="0",
            width="100%",
        ),
        title="Usuários",
    )
