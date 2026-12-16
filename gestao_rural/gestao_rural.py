import reflex as rx
from rxconfig import config  # noqa: F401

from gestao_rural.database import init_db
from gestao_rural.auth import AuthState
from gestao_rural.pages.login import login_page
from gestao_rural.pages.home import home_page, HomeState
from gestao_rural.pages.dashboard import dashboard_page, DashboardState
from gestao_rural.pages.notas import notas_page, NotasState
from gestao_rural.pages.financeiro import financeiro_page, FinanceiroState
from gestao_rural.pages.receitas import receitas_page, ReceitasState
from gestao_rural.pages.producao import producao_page, ProducaoState
from gestao_rural.pages.estoque import estoque_page, EstoqueState
from gestao_rural.pages.configuracoes import configuracoes_page, ConfigState
from gestao_rural.pages.usuarios import usuarios_page, UsuariosState
from gestao_rural.pages.fornecedores import fornecedores_page, FornecedoresState
from gestao_rural.pages.contas import contas_page, ContasState
from gestao_rural.pages.locais import locais_page, LocaisState
from gestao_rural.pages.lavouras import lavouras_page, LavourasState
from gestao_rural.pages.culturas import culturas_page, CulturasState
from gestao_rural.pages.chaves import chaves_page, ChavesState
from gestao_rural.pages.produtividade import produtividade_page, ProdutividadeState
from gestao_rural.pages.colheita import colheita_page, ColheitaState

init_db()

app = rx.App(style={"color_scheme": "light"})

app.add_page(login_page, route="/login")
app.add_page(
    dashboard_page,
    route="/dashboard",
    on_load=DashboardState.load_stats,
)
app.add_page(
    notas_page,
    route="/notas",
    on_load=NotasState.on_page_load,
)
app.add_page(
    financeiro_page,
    route="/financeiro",
    on_load=FinanceiroState.on_page_load,
)
app.add_page(
    receitas_page,
    route="/receitas",
    on_load=ReceitasState.on_page_load,
)
app.add_page(
    producao_page,
    route="/producao",
    on_load=ProducaoState.on_page_load,
)
app.add_page(
    estoque_page,
    route="/estoque",
    on_load=EstoqueState.on_page_load,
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
app.add_page(
    fornecedores_page,
    route="/fornecedores",
    on_load=FornecedoresState.on_page_load,
)
app.add_page(
    contas_page,
    route="/contas",
    on_load=ContasState.on_page_load,
)
app.add_page(
    locais_page,
    route="/locais",
    on_load=LocaisState.on_page_load,
)
app.add_page(
    lavouras_page,
    route="/lavouras",
    on_load=LavourasState.on_page_load,
)
app.add_page(
    culturas_page,
    route="/culturas",
    on_load=CulturasState.on_page_load,
)
app.add_page(
    chaves_page,
    route="/chaves",
    on_load=ChavesState.on_page_load,
)
app.add_page(
    produtividade_page,
    route="/produtividade",
    on_load=ProdutividadeState.on_page_load,
)
app.add_page(
    colheita_page,
    route="/colheita",
    on_load=ColheitaState.on_page_load,
)
app.add_page(home_page, route="/", on_load=HomeState.on_page_load)
