import reflex as rx
from rxconfig import config  # noqa: F401

from gestao_rural.database import init_db
from gestao_rural.auth import AuthState
from gestao_rural.pages.login import login_page
from gestao_rural.pages.dashboard import dashboard_page, DashboardState
from gestao_rural.pages.contabil import contabil_page, ContabilState
from gestao_rural.pages.financeiro import financeiro_page, FinanceiroState
from gestao_rural.pages.configuracoes import configuracoes_page, ConfigState
from gestao_rural.pages.usuarios import usuarios_page, UsuariosState
from gestao_rural.pages.itens_nota import ItemNotaState  # noqa: F401 — registra estado

init_db()

app = rx.App(style={"color_scheme": "light"})

app.add_page(login_page, route="/login")
app.add_page(
    dashboard_page,
    route="/dashboard",
    on_load=DashboardState.load_stats,
)
app.add_page(
    contabil_page,
    route="/contabil",
    on_load=ContabilState.on_page_load,
)
app.add_page(
    financeiro_page,
    route="/financeiro",
    on_load=FinanceiroState.on_page_load,
)
app.add_page(
    configuracoes_page,
    route="/configuracoes",
    on_load=ConfigState.on_page_load,
)
app.add_page(
    usuarios_page,
    route="/usuarios",
    on_load=UsuariosState.on_page_load,
)
app.add_page(login_page, route="/")
