import asyncio
import os
from pathlib import Path
from typing import List

from pydantic import BaseModel
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.cotacoes import cotacao_para, FONTE_LABEL

ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"
LOGO_REL_PATH = "logo.png"
CARROSSEL_SUBDIR = "carrossel"

# (produto, unidade, ícone, cor)
PRODUTOS_HOME = [
    ("Boi", "Arroba", "beef", "#b45309"),
    ("Café arábica", "Saca", "coffee", "#7c3f00"),
    ("Café conilon (robusta)", "Saca", "coffee", "#92400e"),
    ("Milho", "Saca", "wheat", "#ca8a04"),
    ("Leite", "Litro", "milk", "#0ea5e9"),
]


class CotacaoCardRecord(BaseModel):
    produto: str = ""
    icon: str = ""
    color: str = ""
    valor_fmt: str = ""
    unidade: str = ""
    disponivel: bool = False


def _montar_cotacoes() -> List[CotacaoCardRecord]:
    """Busca as cotações (pode levar alguns segundos se a fonte estiver lenta/fora do ar)."""
    return [
        CotacaoCardRecord(
            produto=produto, icon=icon, color=color,
            valor_fmt=f"R$ {cot['valor_fmt']}" if cot else "Indisponível",
            unidade=cot["unidade"] if cot else "",
            disponivel=cot is not None,
        )
        for produto, unidade, icon, color in PRODUTOS_HOME
        for cot in [cotacao_para(produto, unidade)]
    ]


class HomeState(AuthState):
    fotos: List[str] = []
    foto_idx: int = 0
    logo_existe: bool = False
    cotacoes_home: List[CotacaoCardRecord] = []
    cotacoes_carregando: bool = False

    def on_page_load(self):
        logo_path = ASSETS_DIR / LOGO_REL_PATH
        self.logo_existe = logo_path.is_file()

        carrossel_dir = ASSETS_DIR / CARROSSEL_SUBDIR
        fotos = []
        if carrossel_dir.is_dir():
            for name in sorted(os.listdir(carrossel_dir)):
                if name.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                    fotos.append(f"/{CARROSSEL_SUBDIR}/{name}")
        self.fotos = fotos
        self.foto_idx = 0
        self.cotacoes_carregando = True
        # As cotações dependem de um site externo: carregam em segundo plano para não
        # atrasar a exibição da página (fotos, navbar etc.).
        return HomeState.carregar_cotacoes

    @rx.event(background=True)
    async def carregar_cotacoes(self):
        cards = await asyncio.to_thread(_montar_cotacoes)
        async with self:
            self.cotacoes_home = cards
            self.cotacoes_carregando = False

    def foto_anterior(self):
        if self.fotos:
            self.foto_idx = (self.foto_idx - 1) % len(self.fotos)

    def foto_proxima(self):
        if self.fotos:
            self.foto_idx = (self.foto_idx + 1) % len(self.fotos)

    def ir_para_foto(self, idx: int):
        self.foto_idx = idx

    def avancar_auto(self, _agora: str):
        """Chamado pelo temporizador do navegador (rx.moment) a cada 5 s, só enquanto a home está aberta."""
        self.foto_proxima()

    @rx.var
    def foto_atual(self) -> str:
        if self.fotos and 0 <= self.foto_idx < len(self.fotos):
            return self.fotos[self.foto_idx]
        return ""


# ── UI ──────────────────────────────────────────────────────────────────────────

def _navbar() -> rx.Component:
    return rx.box(
        rx.grid(
            rx.hstack(
                rx.cond(
                    AuthState.is_logged_in,
                    rx.menu.root(
                        rx.menu.trigger(
                            rx.icon_button(
                                rx.icon("ellipsis-vertical", size=18),
                                variant="ghost", color_scheme="gray", size="2",
                            ),
                        ),
                        rx.menu.content(
                            rx.menu.item("Ir para o Dashboard", on_click=rx.redirect("/dashboard")),
                            rx.menu.separator(),
                            rx.menu.item("Sair", on_click=AuthState.logout, color="red"),
                        ),
                    ),
                    rx.link(
                        rx.button("Login", variant="soft", color_scheme="green", size="2"),
                        href="/login",
                    ),
                ),
                align="center",
            ),
            rx.center(
                rx.text("Sistema de Gestão Rural", size="4", font_weight="700", color="#1e293b"),
            ),
            rx.box(),
            columns="3",
            align="center",
            width="100%",
            padding="0.85em 1.5em",
        ),
        background="white",
        border_bottom="1px solid #e2e8f0",
        position="sticky",
        top="0",
        z_index="10",
        width="100%",
    )


def _hero_section() -> rx.Component:
    return rx.box(
        rx.vstack(
            rx.cond(
                HomeState.logo_existe,
                rx.image(
                    src="/" + LOGO_REL_PATH,
                    width="140px", height="140px", border_radius="50%",
                    object_fit="cover", box_shadow="0 8px 24px rgba(0,0,0,0.2)",
                    border="4px solid white",
                ),
                rx.box(
                    rx.icon("leaf", size=56, color="white"),
                    width="140px", height="140px", border_radius="50%",
                    display="flex", align_items="center", justify_content="center",
                    background="rgba(255,255,255,0.15)",
                    border="4px solid rgba(255,255,255,0.4)",
                ),
            ),
            rx.heading(
                "Sistema de Gestão Rural", size="8", color="white",
                text_align="center", margin_top="0.6em",
            ),
            rx.text(
                "Gestão financeira e de produção para propriedades rurais",
                size="4", color="rgba(255,255,255,0.92)", text_align="center",
            ),
            spacing="3", align="center",
        ),
        background="linear-gradient(135deg, #16a34a 0%, #15803d 50%, #ca8a04 100%)",
        padding="4.5em 2em",
        width="100%",
    )


def _carrossel() -> rx.Component:
    return rx.box(
        rx.heading(
            "Nossa Propriedade", size="6", color="#1e293b",
            text_align="center", margin_bottom="1em",
        ),
        rx.cond(
            HomeState.fotos.length() > 0,
            rx.vstack(
                rx.box(
                    rx.image(
                        src=HomeState.foto_atual, width="100%", height="420px",
                        object_fit="cover", border_radius="12px",
                    ),
                    rx.icon_button(
                        rx.icon("chevron-left", size=20),
                        on_click=HomeState.foto_anterior,
                        variant="solid", color_scheme="gray", radius="full",
                        position="absolute", left="1em", top="50%",
                        style={"transform": "translateY(-50%)"},
                    ),
                    rx.icon_button(
                        rx.icon("chevron-right", size=20),
                        on_click=HomeState.foto_proxima,
                        variant="solid", color_scheme="gray", radius="full",
                        position="absolute", right="1em", top="50%",
                        style={"transform": "translateY(-50%)"},
                    ),
                    position="relative", width="100%",
                ),
                rx.hstack(
                    rx.foreach(
                        HomeState.fotos,
                        lambda _foto, idx: rx.box(
                            width="10px", height="10px", border_radius="50%",
                            background=rx.cond(idx == HomeState.foto_idx, "#16a34a", "#cbd5e1"),
                            cursor="pointer",
                            on_click=lambda: HomeState.ir_para_foto(idx),
                        ),
                    ),
                    spacing="2", justify="center", margin_top="0.75em",
                ),
                rx.moment(interval=5000, on_change=HomeState.avancar_auto, display="none"),
                width="100%", max_width="900px", margin="0 auto",
            ),
            rx.box(
                rx.vstack(
                    rx.icon("image", size=40, color="#94a3b8"),
                    rx.text(
                        "Adicione fotos em assets/carrossel/ para exibi-las aqui.",
                        size="2", color="#94a3b8", text_align="center",
                    ),
                    align="center", spacing="2",
                ),
                background="#f1f5f9", border_radius="12px", padding="3em",
                width="100%", max_width="900px", margin="0 auto",
            ),
        ),
        padding="3em 2em", width="100%",
    )


def _cotacao_card(item: CotacaoCardRecord) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.icon(item.icon, size=28, color=item.color),
            rx.text(item.produto, size="2", font_weight="600", color="#1e293b", text_align="center"),
            rx.cond(
                item.disponivel,
                rx.vstack(
                    rx.text(item.valor_fmt, size="4", font_weight="700", color="#16a34a"),
                    rx.text("/" + item.unidade, size="1", color="#94a3b8"),
                    spacing="0", align="center",
                ),
                rx.text("Indisponível", size="2", color="#94a3b8"),
            ),
            spacing="2", align="center",
        ),
        background="white", padding="1.5em 1em", width="100%",
    )


def _cotacoes_section() -> rx.Component:
    return rx.box(
        rx.heading(
            "Cotações do Dia", size="6", color="#1e293b",
            text_align="center", margin_bottom="0.25em",
        ),
        rx.text(
            f"Fonte: {FONTE_LABEL}", size="1", color="#94a3b8",
            text_align="center", margin_bottom="1.5em",
        ),
        rx.cond(
            HomeState.cotacoes_carregando,
            rx.center(
                rx.hstack(rx.spinner(size="2"), rx.text("Carregando cotações...", size="2", color="#94a3b8"),
                          spacing="2", align="center"),
                width="100%", padding="1.5em",
            ),
            rx.grid(
                rx.foreach(HomeState.cotacoes_home, _cotacao_card),
                columns="5", spacing="4", width="100%",
            ),
        ),
        padding="1em 2em 4em", max_width="1100px", margin="0 auto", width="100%",
    )


def home_page() -> rx.Component:
    return rx.box(
        _navbar(),
        _hero_section(),
        _carrossel(),
        _cotacoes_section(),
        width="100%",
        min_height="100vh",
        background="#f8fafc",
    )
