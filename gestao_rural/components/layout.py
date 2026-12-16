from typing import List, NamedTuple, Optional

import reflex as rx

from gestao_rural.auth import AuthState


class NavItem(NamedTuple):
    label: str
    href: str
    icon: str


class NavGrupo(NamedTuple):
    nome: Optional[str]  # None = itens soltos, sem título
    itens: List[NavItem]
    admin: bool = False


NAVEGACAO: List[NavGrupo] = [
    NavGrupo(None, [NavItem("Dashboard", "/dashboard", "layout-dashboard")]),
    NavGrupo("Gerenciamento de Custos", [
        NavItem("Notas Fiscais", "/notas", "file-text"),
        NavItem("Pagamentos", "/financeiro", "credit-card"),
        NavItem("Receitas", "/receitas", "banknote"),
    ]),
    NavGrupo("Gerenciamento da Produção", [
        NavItem("Colheita", "/colheita", "tractor"),
        NavItem("Produção", "/producao", "wheat"),
        NavItem("Produtividade", "/produtividade", "chart-column"),
        NavItem("Estoque e Vendas", "/estoque", "warehouse"),
    ]),
    NavGrupo("Cadastros", [
        NavItem("Lavouras", "/lavouras", "sprout"),
        NavItem("Culturas e Safras", "/culturas", "calendar-range"),
        NavItem("Chaves de Rateio", "/chaves", "split"),
        NavItem("Fornecedores", "/fornecedores", "building-2"),
        NavItem("Contas", "/contas", "landmark"),
        NavItem("Locais de Estoque", "/locais", "map-pin"),
    ], admin=True),
    NavGrupo("Sistema", [
        NavItem("Usuários", "/usuarios", "users"),
        NavItem("Configurações", "/configuracoes", "settings"),
    ], admin=True),
]

_GRUPO_DA_ROTA = {
    item.href: grupo.nome
    for grupo in NAVEGACAO if grupo.nome
    for item in grupo.itens
}

LARGURA_ABERTA = "220px"
LARGURA_RECOLHIDA = "64px"
COR_FUNDO = "#1e293b"
COR_TEXTO_SUAVE = "rgba(255,255,255,0.5)"
COR_ATIVO = "rgba(255,255,255,0.18)"
COR_HOVER = "rgba(255,255,255,0.10)"


class NavState(rx.State):
    """Estado da barra lateral, lembrado no navegador (localStorage)."""

    # Nomes dos grupos fechados, no formato "|Financeiro|Cadastros|".
    grupos_fechados: str = rx.LocalStorage("", name="nav_grupos_fechados")
    # "1" = lateral recolhida (só ícones).
    lateral_recolhida: str = rx.LocalStorage("0", name="nav_lateral_recolhida")

    @rx.var
    def rota_atual(self) -> str:
        path = self.router.url.path or "/"
        return path.rstrip("/") or "/"

    @rx.var
    def recolhida(self) -> bool:
        return self.lateral_recolhida == "1"

    @rx.event
    def toggle_grupo(self, nome: str):
        marca = f"|{nome}|"
        if marca in self.grupos_fechados:
            self.grupos_fechados = self.grupos_fechados.replace(marca, "|")
            if self.grupos_fechados == "|":
                self.grupos_fechados = ""
        else:
            base = self.grupos_fechados or "|"
            self.grupos_fechados = f"{base}{nome}|"

    @rx.event
    def toggle_lateral(self):
        self.lateral_recolhida = "0" if self.lateral_recolhida == "1" else "1"

    @rx.event
    def abrir_grupo_ativo(self):
        """Ao entrar numa página, garante que o grupo dela esteja aberto."""
        nome = _GRUPO_DA_ROTA.get(self.rota_atual)
        if nome and f"|{nome}|" in self.grupos_fechados:
            self.toggle_grupo(nome)


def _nav_item(item: NavItem) -> rx.Component:
    ativo = NavState.rota_atual == item.href
    link = rx.link(
        rx.hstack(
            rx.icon(item.icon, size=17, flex_shrink="0"),
            rx.cond(
                NavState.recolhida,
                rx.fragment(),
                rx.text(item.label, size="2", white_space="nowrap"),
            ),
            spacing="2",
            align="center",
            justify=rx.cond(NavState.recolhida, "center", "start"),
            padding="0.5em 0.75em",
            border_radius="6px",
            width="100%",
            background=rx.cond(ativo, COR_ATIVO, "transparent"),
            font_weight=rx.cond(ativo, "600", "400"),
            box_shadow=rx.cond(ativo, "inset 3px 0 0 #4ade80", "none"),
            _hover={"background": rx.cond(ativo, COR_ATIVO, COR_HOVER)},
            cursor="pointer",
        ),
        href=item.href,
        text_decoration="none",
        color="white",
        width="100%",
    )
    # A dica com o nome só aparece quando a lateral está recolhida.
    return rx.cond(
        NavState.recolhida,
        rx.tooltip(link, content=item.label, side="right"),
        link,
    )


def _titulo_grupo(nome: str) -> rx.Component:
    aberto = ~NavState.grupos_fechados.contains(f"|{nome}|")
    return rx.hstack(
        rx.text(
            nome.upper(), size="1", font_weight="700",
            color=COR_TEXTO_SUAVE, letter_spacing="0.05em",
        ),
        rx.spacer(),
        rx.icon(
            rx.cond(aberto, "chevron-down", "chevron-right"),
            size=14, color=COR_TEXTO_SUAVE,
        ),
        width="100%",
        align="center",
        padding="0.75em 0.75em 0.25em",
        cursor="pointer",
        on_click=NavState.toggle_grupo(nome),
        _hover={"& p": {"color": "white"}},
    )


def _grupo(grupo: NavGrupo) -> rx.Component:
    itens = rx.vstack(
        *[_nav_item(i) for i in grupo.itens],
        spacing="1",
        width="100%",
    )
    if grupo.nome is None:
        conteudo = itens
    else:
        aberto = ~NavState.grupos_fechados.contains(f"|{grupo.nome}|")
        conteudo = rx.cond(
            NavState.recolhida,
            # Recolhida: todos os ícones visíveis, grupos separados por linha.
            rx.vstack(
                rx.separator(color="rgba(255,255,255,0.15)", width="100%",
                             margin_y="0.25em"),
                itens,
                spacing="1",
                width="100%",
            ),
            rx.vstack(
                _titulo_grupo(grupo.nome),
                rx.cond(aberto, itens, rx.fragment()),
                spacing="1",
                width="100%",
            ),
        )
    if grupo.admin:
        return rx.cond(AuthState.role == "admin", conteudo, rx.fragment())
    return conteudo


def _botao_recolher() -> rx.Component:
    return rx.icon_button(
        rx.icon(
            rx.cond(NavState.recolhida, "panel-left-open", "panel-left-close"),
            size=18,
        ),
        on_click=NavState.toggle_lateral,
        variant="ghost",
        color="rgba(255,255,255,0.7)",
        size="2",
        title=rx.cond(NavState.recolhida, "Expandir menu", "Recolher menu"),
        cursor="pointer",
        _hover={"background": COR_HOVER, "color": "white"},
    )


def sidebar() -> rx.Component:
    return rx.box(
        rx.vstack(
            # Logo + botão de recolher
            rx.cond(
                NavState.recolhida,
                rx.vstack(
                    rx.icon("leaf", size=22, color="white"),
                    _botao_recolher(),
                    align="center",
                    spacing="2",
                    width="100%",
                    padding_bottom="0.5em",
                ),
                rx.hstack(
                    rx.icon("leaf", size=22, color="white"),
                    rx.text("Gestão Rural", font_weight="bold", size="4",
                            color="white", white_space="nowrap"),
                    rx.spacer(),
                    _botao_recolher(),
                    spacing="2",
                    align="center",
                    width="100%",
                    padding_bottom="0.5em",
                ),
            ),
            rx.separator(color="rgba(255,255,255,0.2)", width="100%"),
            # Navegação
            rx.vstack(
                *[_grupo(g) for g in NAVEGACAO],
                spacing="1",
                width="100%",
                padding_top="0.5em",
            ),
            rx.spacer(),
            rx.separator(color="rgba(255,255,255,0.2)", width="100%"),
            # Usuário logado
            rx.cond(
                NavState.recolhida,
                rx.fragment(),
                rx.hstack(
                    rx.icon("user", size=14, color="rgba(255,255,255,0.7)"),
                    rx.text(AuthState.username, size="1",
                            color="rgba(255,255,255,0.7)"),
                    spacing="2",
                    padding="0.25em 0.75em",
                ),
            ),
            # Botão sair
            rx.button(
                rx.hstack(
                    rx.icon("log-out", size=15),
                    rx.cond(NavState.recolhida, rx.fragment(),
                            rx.text("Sair", size="2")),
                    spacing="2",
                    align="center",
                ),
                on_click=AuthState.logout,
                width="100%",
                variant="solid",
                color_scheme="red",
                size="2",
                title="Sair",
            ),
            spacing="2",
            align="start",
            width="100%",
            min_height="100%",
        ),
        width=rx.cond(NavState.recolhida, LARGURA_RECOLHIDA, LARGURA_ABERTA),
        min_width=rx.cond(NavState.recolhida, LARGURA_RECOLHIDA, LARGURA_ABERTA),
        padding=rx.cond(NavState.recolhida, "1.25em 0.5em", "1.25em 0.75em"),
        background=COR_FUNDO,
        position="sticky",
        top="0",
        height="100vh",
        overflow_y="auto",
        overflow_x="hidden",
        transition="width 0.2s ease, min-width 0.2s ease",
        on_mount=NavState.abrir_grupo_ativo,
    )


def page_layout(content: rx.Component, title: str = "") -> rx.Component:
    return rx.hstack(
        sidebar(),
        rx.box(
            rx.box(
                rx.heading(title, size="6", color="#0f172a") if title else rx.fragment(),
                padding_bottom="1.5em" if title else "0",
            ),
            content,
            flex="1",
            padding="2em",
            background="#f8fafc",
            min_height="100vh",
            overflow_y="auto",
        ),
        spacing="0",
        width="100%",
        align="start",
    )
