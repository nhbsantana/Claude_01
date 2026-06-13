from typing import List
import datetime
from sqlmodel import select
import plotly.graph_objects as go
import reflex as rx
from gestao_rural.auth import AuthState
from gestao_rural.models import Nota, Financeiro, ItemNota
from gestao_rural.components.layout import page_layout


MESES_OPTS = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]
_MESES_NUM = {n: f"{i:02d}" for i, n in enumerate(MESES_OPTS, 1)}

CHART_COLORS = [
    "#3b82f6", "#16a34a", "#f59e0b", "#ef4444",
    "#8b5cf6", "#06b6d4", "#f97316", "#ec4899",
]

_CLS_LABELS = ["Class. 1", "Class. 2", "Class. 3", "Class. 4"]


def _build_chart_data(rows: list, field: str) -> List[dict]:
    totals: dict[str, float] = {}
    for row in rows:
        key = getattr(row, field) or "Não informado"
        totals[key] = totals.get(key, 0.0) + row.valor_total
    total = sum(totals.values()) or 1.0
    return [
        {"name": k, "value": round(v, 2), "pct": round(v / total * 100, 1)}
        for k, v in sorted(totals.items(), key=lambda x: -x[1])
    ]


def _make_quitado_fig(pct_quitado: float, pct_a_quitar: float) -> go.Figure:
    """Gráfico de barras verticais: percentual quitado vs a quitar."""
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=["Quitado", "A Quitar"],
            y=[pct_quitado, pct_a_quitar],
            marker_color=["#16a34a", "#f59e0b"],
            text=[f"{pct_quitado:.1f}%", f"{pct_a_quitar:.1f}%"],
            textposition="outside",
            textfont=dict(size=12, color="#475569"),
            hovertemplate="%{x}: %{y:.1f}%<extra></extra>",
        )
    )
    fig.update_layout(
        autosize=True,
        margin=dict(t=40, b=20, l=30, r=30),
        paper_bgcolor="white",
        plot_bgcolor="white",
        yaxis=dict(
            range=[0, 115],
            ticksuffix="%",
            showgrid=True,
            gridcolor="rgba(0,0,0,0.06)",
            tickfont=dict(size=9, color="#94a3b8"),
        ),
        xaxis=dict(tickfont=dict(size=11, color="#475569")),
        showlegend=False,
        bargap=0.45,
    )
    return fig


def _make_bar_fig(data1: List[dict], data2: List[dict], data3: List[dict], data4: List[dict]) -> go.Figure:
    """Gráfico de barras horizontais 100% empilhadas, uma linha por classificação."""
    all_data = [data1, data2, data3, data4]
    max_cats = max((len(d) for d in all_data), default=0)

    fig = go.Figure()

    if max_cats == 0:
        fig.update_layout(height=200, paper_bgcolor="white")
        return fig

    # Uma trace por posição de categoria (0=maior, 1=2º maior, ...)
    for cat_pos in range(max_cats):
        x_vals, y_vals, text_vals, hover_vals = [], [], [], []

        for label, data in zip(_CLS_LABELS, all_data):
            if cat_pos < len(data):
                d = data[cat_pos]
                total = sum(x["value"] for x in data) or 1.0
                pct = d["value"] / total * 100
                x_vals.append(pct)
                y_vals.append(label)
                text_vals.append(f"{pct:.0f}%" if pct > 6 else "")
                hover_vals.append(f"<b>{d['name']}</b><br>R$ {d['value']:,.2f}<br>{pct:.1f}%")
            else:
                x_vals.append(0)
                y_vals.append(label)
                text_vals.append("")
                hover_vals.append("")

        fig.add_trace(
            go.Bar(
                x=x_vals,
                y=y_vals,
                orientation="h",
                marker_color=CHART_COLORS[cat_pos % len(CHART_COLORS)],
                text=text_vals,
                textposition="inside",
                textfont=dict(size=10, color="white"),
                hovertext=hover_vals,
                hoverinfo="text",
                showlegend=False,
            )
        )

    fig.update_layout(
        barmode="stack",
        height=220,
        margin=dict(t=10, b=30, l=90, r=20),
        paper_bgcolor="white",
        plot_bgcolor="white",
        xaxis=dict(
            range=[0, 100],
            ticksuffix="%",
            showgrid=True,
            gridcolor="rgba(0,0,0,0.06)",
            tickfont=dict(size=9, color="#94a3b8"),
        ),
        yaxis=dict(
            tickfont=dict(size=11, color="#475569"),
            categoryorder="array",
            categoryarray=list(reversed(_CLS_LABELS)),
        ),
        showlegend=False,
        bargap=0.35,
    )
    return fig


class DashboardState(AuthState):
    periodo: str = "Global"
    ano_selecionado: str = ""
    mes_selecionado: str = ""
    anos_disponiveis: List[str] = []

    total_contabil: float = 0.0
    total_pago: float = 0.0

    chart_class1: List[dict] = []
    chart_class2: List[dict] = []
    chart_class3: List[dict] = []
    chart_class4: List[dict] = []

    @rx.var
    def total_contabil_fmt(self) -> str:
        return f"R$ {self.total_contabil:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_pago_fmt(self) -> str:
        return f"R$ {self.total_pago:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_pendente_fmt(self) -> str:
        v = round(self.total_contabil - self.total_pago, 2)
        return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def periodo_label(self) -> str:
        if self.periodo == "Anual" and self.ano_selecionado:
            return self.ano_selecionado
        if self.periodo == "Mensal" and self.ano_selecionado and self.mes_selecionado:
            return f"{self.mes_selecionado}/{self.ano_selecionado}"
        return "Todo o período"

    @rx.var
    def pct_quitado(self) -> float:
        if self.total_contabil == 0:
            return 0.0
        return round(min(self.total_pago / self.total_contabil * 100, 100.0), 1)

    @rx.var
    def pct_a_quitar(self) -> float:
        if self.total_contabil == 0:
            return 0.0
        return round(max((self.total_contabil - self.total_pago) / self.total_contabil * 100, 0.0), 1)

    @rx.var
    def fig_quitado(self) -> go.Figure:
        return _make_quitado_fig(self.pct_quitado, self.pct_a_quitar)

    @rx.var
    def fig_bars(self) -> go.Figure:
        return _make_bar_fig(self.chart_class1, self.chart_class2, self.chart_class3, self.chart_class4)

    def load_stats(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        with rx.session() as session:
            rows = session.exec(select(Nota)).all()
            anos = sorted(
                set(r.data[:4] for r in rows if r.data and len(r.data) >= 4),
                reverse=True,
            )
        self.anos_disponiveis = anos
        if not self.ano_selecionado and anos:
            self.ano_selecionado = anos[0]
        if not self.mes_selecionado:
            self.mes_selecionado = MESES_OPTS[datetime.date.today().month - 1]
        self._compute()

    def _get_prefix(self) -> str:
        if self.periodo == "Anual" and self.ano_selecionado:
            return self.ano_selecionado
        if self.periodo == "Mensal" and self.ano_selecionado and self.mes_selecionado:
            m = _MESES_NUM.get(self.mes_selecionado, "")
            return f"{self.ano_selecionado}-{m}" if m else ""
        return ""

    def _compute(self):
        prefix = self._get_prefix()
        with rx.session() as session:
            n_all = session.exec(select(Nota)).all()
            f_all = session.exec(select(Financeiro)).all()
            i_all = session.exec(select(ItemNota)).all()

            n = [r for r in n_all if r.data.startswith(prefix)] if prefix else list(n_all)
            f = [r for r in f_all if r.data.startswith(prefix)] if prefix else list(f_all)
            i = [r for r in i_all if r.data.startswith(prefix)] if prefix else list(i_all)

            self.total_contabil = round(sum(r.valor_total for r in n), 2)
            self.total_pago = round(sum(r.valor_sitio for r in f), 2)

        self.chart_class1 = _build_chart_data(i, "classificacao_1")
        self.chart_class2 = _build_chart_data(i, "classificacao_2")
        self.chart_class3 = _build_chart_data(i, "classificacao_3")
        self.chart_class4 = _build_chart_data(i, "classificacao_4")

    def set_periodo(self, v: str):
        self.periodo = v
        self._compute()

    def set_ano_selecionado(self, v: str):
        self.ano_selecionado = v
        self._compute()

    def set_mes_selecionado(self, v: str):
        self.mes_selecionado = v
        self._compute()


# ── UI ──────────────────────────────────────────────────────────────────────


def _period_selector() -> rx.Component:
    return rx.card(
        rx.hstack(
            rx.icon("calendar-days", size=16, color="#475569"),
            rx.text("Período", size="2", color="#475569", font_weight="500"),
            rx.select(
                ["Global", "Anual", "Mensal"],
                value=DashboardState.periodo,
                on_change=DashboardState.set_periodo,
                size="2",
            ),
            rx.cond(
                DashboardState.periodo != "Global",
                rx.select(
                    DashboardState.anos_disponiveis,
                    value=DashboardState.ano_selecionado,
                    on_change=DashboardState.set_ano_selecionado,
                    placeholder="Ano...",
                    size="2",
                ),
                rx.box(),
            ),
            rx.cond(
                DashboardState.periodo == "Mensal",
                rx.select(
                    MESES_OPTS,
                    value=DashboardState.mes_selecionado,
                    on_change=DashboardState.set_mes_selecionado,
                    placeholder="Mês...",
                    size="2",
                ),
                rx.box(),
            ),
            rx.spacer(),
            rx.badge(
                DashboardState.periodo_label,
                variant="soft",
                color_scheme="blue",
                size="2",
            ),
            spacing="3",
            align="center",
            width="100%",
        ),
        background="white",
        padding="0.75em 1.25em",
        width="100%",
    )


def _kpi_card(title: str, value: rx.Var, icon: str, color: str) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text(title, size="2", color="#475569"),
                rx.spacer(),
                rx.icon(icon, size=20, color=color),
            ),
            rx.text(value, size="6", font_weight="bold", color="#1e293b"),
        ),
        padding="1.25em",
        width="100%",
        background="white",
    )


def _bar_chart_card() -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.text(
                "Gastos por Classificação",
                size="2",
                font_weight="600",
                color="#475569",
            ),
            rx.plotly(data=DashboardState.fig_bars, height="100%", width="100%", use_resize_observer=True),
            spacing="2",
            width="100%",
            height="100%",
        ),
        background="white",
        padding="1em",
        flex="1",
        height="100%"
    )


def _quitado_chart_card() -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.text(
                "Quitamento",
                size="2",
                font_weight="600",
                color="#475569",
            ),
            rx.plotly(data=DashboardState.fig_quitado, height=380, width="100%", use_resize_observer=True),
            spacing="2",
            width="100%",
            height="100%",
        ),
        background="white",
        padding="1em",
        min_width="500px",
        width="500px",
        height="100%",
    )


def dashboard_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            _period_selector(),
            rx.hstack(
                rx.hstack(
                    _bar_chart_card(),
                    _quitado_chart_card(),
                    spacing="4",
                    align="stretch",
                    flex="1",
                    height="338px"
                ),
                rx.vstack(
                    _kpi_card("Total Contábil", DashboardState.total_contabil_fmt, "file-text", "#3b82f6"),
                    _kpi_card("Total Pago", DashboardState.total_pago_fmt, "circle-check", "#16a34a"),
                    _kpi_card("A Quitar", DashboardState.total_pendente_fmt, "clock", "#f59e0b"),
                    spacing="4",
                    width="260px",
                    min_width="260px",
                ),
                spacing="4",
                align="stretch",
                width="100%",
            ),
            spacing="4",
            width="100%",
        ),
        title="Dashboard",
    )
