from sqlmodel import select, func
import reflex as rx
from gestao_rural.auth import AuthState
from gestao_rural.models import Contabil, Financeiro
from gestao_rural.components.layout import page_layout


class DashboardState(AuthState):
    total_contabil: float = 0.0
    total_pago: float = 0.0
    count_pendente: int = 0
    count_total: int = 0

    def load_stats(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        with rx.session() as session:
            registros = session.exec(select(Contabil)).all()
            self.count_total = len(registros)
            self.total_contabil = sum(r.valor for r in registros)
            self.count_pendente = sum(1 for r in registros if not r.quitado)

            pagamentos = session.exec(select(Financeiro)).all()
            self.total_pago = sum(p.valor_sitio for p in pagamentos)

    @rx.var
    def total_pendente(self) -> float:
        return round(self.total_contabil - self.total_pago, 2)

    @rx.var
    def total_contabil_fmt(self) -> str:
        return f"R$ {self.total_contabil:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_pago_fmt(self) -> str:
        return f"R$ {self.total_pago:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_pendente_fmt(self) -> str:
        v = self.total_pendente
        return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _stat_card(title: str, value: rx.Var, icon: str, color: str) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text(title, size="2", color="#475569"),
                rx.spacer(),
                rx.icon(icon, size=18, color=color),
            ),
            rx.text(value, size="7", font_weight="bold", color="#1e293b"),
        ),
        padding="1.25em",
        width="100%",
        background="white",
    )


def dashboard_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            rx.grid(
                _stat_card("Total Registrado", DashboardState.total_contabil_fmt, "file-text", "#3b82f6"),
                _stat_card("Total Pago", DashboardState.total_pago_fmt, "circle-check", "#16a34a"),
                _stat_card("A Pagar", DashboardState.total_pendente_fmt, "clock", "#f59e0b"),
                _stat_card(
                    "Pendentes",
                    DashboardState.count_pendente.to_string(),
                    "circle-alert",
                    "#ef4444",
                ),
                columns="4",
                spacing="4",
                width="100%",
            ),
            rx.card(
                rx.vstack(
                    rx.icon("chart-bar", size=48, color="#cbd5e1"),
                    rx.heading("Gráficos em desenvolvimento", size="4", color="#475569"),
                    rx.text(
                        "Filtros e visualizações serão adicionados após a primeira versão funcional.",
                        size="2",
                        color="#64748b",
                        text_align="center",
                    ),
                    align="center",
                    padding="3em",
                    spacing="3",
                ),
                width="100%",
                margin_top="1em",
                background="white",
            ),
            spacing="4",
            width="100%",
        ),
        title="Dashboard",
    )
