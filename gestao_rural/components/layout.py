import reflex as rx
from gestao_rural.auth import AuthState


def _nav_item(label: str, href: str, icon: str) -> rx.Component:
    return rx.link(
        rx.hstack(
            rx.icon(icon, size=16),
            rx.text(label, size="2"),
            spacing="2",
            align="center",
            padding="0.5em 0.75em",
            border_radius="6px",
            width="100%",
            _hover={"background": "rgba(255,255,255,0.15)"},
            cursor="pointer",
        ),
        href=href,
        text_decoration="none",
        color="white",
        width="100%",
    )


def sidebar() -> rx.Component:
    return rx.box(
        rx.vstack(
            # Logo
            rx.hstack(
                rx.icon("leaf", size=22, color="white"),
                rx.text("Gestão Rural", font_weight="bold", size="4", color="white"),
                spacing="2",
                padding_bottom="0.75em",
            ),
            rx.separator(color="rgba(255,255,255,0.2)", width="100%"),
            # Navegação principal
            _nav_item("Dashboard", "/dashboard", "layout-dashboard"),
            _nav_item("Notas Fiscais", "/notas", "file-text"),
            _nav_item("Pagamentos", "/financeiro", "credit-card"),
            _nav_item("Receitas", "/receitas", "banknote"),
            _nav_item("Colheita", "/colheita", "tractor"),
            _nav_item("Produção", "/producao", "wheat"),
            _nav_item("Estoque e Vendas", "/estoque", "warehouse"),
            _nav_item("Produtividade", "/produtividade", "chart-column"),
            rx.spacer(),
            rx.separator(color="rgba(255,255,255,0.2)", width="100%"),
            # Área admin
            rx.cond(
                AuthState.role == "admin",
                rx.vstack(
                    rx.text(
                        "CONFIGURAÇÕES", size="1", font_weight="700",
                        color="rgba(255,255,255,0.5)", letter_spacing="0.05em",
                        padding="0.5em 0.75em 0.25em",
                    ),
                    _nav_item("Lavouras", "/lavouras", "sprout"),
                    _nav_item("Culturas e Safras", "/culturas", "calendar-range"),
                    _nav_item("Chaves de Rateio", "/chaves", "split"),
                    _nav_item("Fornecedores", "/fornecedores", "building-2"),
                    _nav_item("Contas", "/contas", "landmark"),
                    _nav_item("Locais de Estoque", "/locais", "warehouse"),
                    _nav_item("Usuários", "/usuarios", "users"),
                    _nav_item("Configurações", "/configuracoes", "settings"),
                    spacing="1",
                    width="100%",
                ),
                rx.box(),
            ),
            # Usuário logado
            rx.hstack(
                rx.icon("user", size=14, color="rgba(255,255,255,0.7)"),
                rx.text(AuthState.username, size="1", color="rgba(255,255,255,0.7)"),
                spacing="2",
                padding="0.25em 0.75em",
            ),
            # Botão logout destacado
            rx.button(
                rx.hstack(
                    rx.icon("log-out", size=15),
                    rx.text("Sair", size="2"),
                    spacing="2",
                    align="center",
                ),
                on_click=AuthState.logout,
                width="100%",
                variant="solid",
                color_scheme="red",
                size="2",
            ),
            spacing="2",
            align="start",
            width="100%",
            height="100%",
        ),
        width="210px",
        min_width="210px",
        padding="1.25em 0.75em",
        background="#1e293b",
        position="sticky",
        top="0",
        height="100vh",
        overflow_y="auto",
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
