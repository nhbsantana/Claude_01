from sqlmodel import select
import reflex as rx
from gestao_rural.models import Usuario
from gestao_rural.database import verify_password


class AuthState(rx.State):
    username: str = ""
    role: str = ""
    is_logged_in: bool = False
    login_error: str = ""

    def login(self, form_data: dict) -> rx.event.EventSpec | None:
        username = form_data.get("username", "").strip()
        password = form_data.get("password", "")

        with rx.session() as session:
            user = session.exec(
                select(Usuario).where(
                    Usuario.username == username,
                    Usuario.ativo == True,  # noqa: E712
                )
            ).first()

        if user and verify_password(password, user.senha_hash):
            self.username = user.username
            self.role = user.role
            self.is_logged_in = True
            self.login_error = ""
            return rx.redirect("/dashboard")

        self.login_error = "Usuário ou senha incorretos."

    def logout(self) -> rx.event.EventSpec:
        self.username = ""
        self.role = ""
        self.is_logged_in = False
        return rx.redirect("/login")

    def require_auth(self) -> rx.event.EventSpec | None:
        if not self.is_logged_in:
            return rx.redirect("/login")

    def require_admin(self) -> rx.event.EventSpec | None:
        if not self.is_logged_in:
            return rx.redirect("/login")
        if self.role != "admin":
            return rx.redirect("/dashboard")
