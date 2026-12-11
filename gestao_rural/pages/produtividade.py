"""Produtividade por lavoura e safra, calculada a partir dos lotes de beneficiamento.

Cada lote é dividido entre as suas lavouras de origem (gestao_rural.lotes.fracoes_lote).
Sacos maduros contam desde a entrada no secador; bruto, líquido e proprietário só depois
que o lote é concluído.
"""

from typing import Dict, List, Tuple

import plotly.graph_objects as go
from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.components.layout import page_layout
from gestao_rural.lotes import distribuir_lote, lote_concluido
from gestao_rural.models import Lavoura, Lote, Safra
from gestao_rural.pages.dashboard import CHART_COLORS

TODAS_CULTURAS = "Todas as culturas"
TODAS_SAFRAS = "Todas as safras"

# Indicador do gráfico -> (campo do registro, rótulo do eixo)
INDICADORES = {
    "Sacas brutas por hectare": ("bruto_ha", "sacas brutas/ha"),
    "Sacos maduros por hectare": ("maduro_ha", "sacos maduros/ha"),
    "Sacas líquidas por hectare": ("liquido_ha", "sacas líquidas/ha"),
    "Produção do proprietário por hectare": ("prop_ha", "sacas do proprietário/ha"),
}


def _fmt_num(v: float, casas: int = 2) -> str:
    s = f"{v:,.{casas}f}"
    if casas:
        s = s.rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_ou_traco(v: float, casas: int = 2) -> str:
    return _fmt_num(v, casas) if v else "—"


class ProdutividadeRecord(BaseModel):
    lavoura: str = ""
    cultura: str = ""
    safra: str = ""
    safra_inicio: str = ""
    area_fmt: str = ""
    maduro_fmt: str = ""
    maduro_ha_fmt: str = ""
    bruto_fmt: str = ""
    bruto_ha_fmt: str = ""
    bruto_mil_fmt: str = ""
    liquido_ha_fmt: str = ""
    prop_fmt: str = ""
    prop_ha_fmt: str = ""
    rendimento_fmt: str = ""


class ResumoRecord(BaseModel):
    titulo: str = ""
    bruto_ha_fmt: str = ""
    linhas: List[str] = []


def _make_fig(rows: List[dict], campo: str, eixo: str) -> go.Figure:
    """Barras agrupadas por lavoura, uma cor por safra."""
    fig = go.Figure()
    rows = [r for r in rows if r.get(campo)]
    if not rows:
        fig.update_layout(height=340, paper_bgcolor="white",
                          annotations=[dict(text="Sem dados para o indicador no filtro selecionado",
                                            showarrow=False, font=dict(color="#94a3b8"))],
                          xaxis=dict(visible=False), yaxis=dict(visible=False))
        return fig
    safras = sorted({(r["safra_inicio"], r["safra"]) for r in rows})
    for i, (_, safra) in enumerate(safras):
        pts = [r for r in rows if r["safra"] == safra]
        fig.add_trace(go.Bar(
            name=safra,
            x=[r["lavoura"] for r in pts],
            y=[r[campo] for r in pts],
            customdata=[[r["area_fmt"]] for r in pts],
            marker_color=CHART_COLORS[i % len(CHART_COLORS)],
            hovertemplate=("<b>%{x}</b> · " + safra + "<br>%{y:,.2f} " + eixo +
                           "<br>Área: %{customdata[0]} ha<extra></extra>"),
        ))
    fig.update_layout(
        barmode="group", height=340,
        margin=dict(t=10, b=40, l=50, r=10),
        paper_bgcolor="white", plot_bgcolor="white",
        yaxis=dict(title=eixo, gridcolor="#e2e8f0"),
        legend=dict(orientation="h", y=1.08, font=dict(size=11)),
        separators=",.",
    )
    return fig


class ProdutividadeState(AuthState):
    registros: List[ProdutividadeRecord] = []
    resumo: List[ResumoRecord] = []
    grafico: List[dict] = []
    opcoes_cultura: List[str] = []
    opcoes_safra: List[str] = []
    opcoes_indicador: List[str] = list(INDICADORES)
    filtro_cultura: str = TODAS_CULTURAS
    filtro_safra: str = TODAS_SAFRAS
    indicador: str = "Sacas brutas por hectare"
    em_secagem: int = 0

    @rx.var
    def fig(self) -> go.Figure:
        campo, eixo = INDICADORES.get(self.indicador, ("bruto_ha", "sacas brutas/ha"))
        return _make_fig(self.grafico, campo, eixo)

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load()

    def set_filtro_cultura(self, v: str):
        self.filtro_cultura = v
        self.filtro_safra = TODAS_SAFRAS
        self._load()

    def set_filtro_safra(self, v: str):
        self.filtro_safra = v
        self._load()

    def set_indicador(self, v: str):
        self.indicador = v

    def _load(self):
        with rx.session() as session:
            lotes = session.exec(select(Lote)).all()
            lavouras = {l.id_lavoura: l for l in session.exec(select(Lavoura)).all()}
            safras = {s.id_safra: s for s in session.exec(select(Safra)).all()}
        areas = {k: l.area_ha for k, l in lavouras.items()}
        lotes = [l for l in lotes if l.id_safra in safras]

        # Opções de filtro (somente culturas/safras com lotes)
        self.opcoes_cultura = [TODAS_CULTURAS, *sorted({safras[l.id_safra].cultura for l in lotes})]
        if self.filtro_cultura not in self.opcoes_cultura:
            self.filtro_cultura = TODAS_CULTURAS
        safras_cult = sorted(
            {(safras[l.id_safra].inicio, safras[l.id_safra].nome) for l in lotes
             if self.filtro_cultura in (TODAS_CULTURAS, safras[l.id_safra].cultura)},
            reverse=True,
        )
        self.opcoes_safra = [TODAS_SAFRAS, *dict.fromkeys(n for _, n in safras_cult)]
        if self.filtro_safra not in self.opcoes_safra:
            self.filtro_safra = TODAS_SAFRAS

        # Acumula por (lavoura, safra)
        acc: Dict[Tuple[int, int], Dict[str, float]] = {}
        self.em_secagem = 0
        for lote in lotes:
            saf = safras[lote.id_safra]
            if self.filtro_cultura != TODAS_CULTURAS and saf.cultura != self.filtro_cultura:
                continue
            if self.filtro_safra != TODAS_SAFRAS and saf.nome != self.filtro_safra:
                continue
            concl = lote_concluido(lote.data_saida, lote.sacas_bruto)
            if not concl:
                self.em_secagem += 1
            for id_lav, d in distribuir_lote(lote, areas).items():
                if id_lav not in lavouras:
                    continue
                a = acc.setdefault((id_lav, saf.id_safra),
                                   dict(maduro=0.0, maduro_concl=0.0, bruto=0.0, liquido=0.0, prop=0.0))
                a["maduro"] += d["sacos"]
                if concl:
                    a["maduro_concl"] += d["sacos"]
                    a["bruto"] += d["bruto"]
                    a["liquido"] += d["liquido"]
                    a["prop"] += d["proprietario"]

        registros: List[ProdutividadeRecord] = []
        grafico: List[dict] = []
        # Resumo por cultura·safra: totais e área (cada lavoura contada uma vez)
        agreg: Dict[Tuple[str, str, str], Dict] = {}
        for (id_lav, id_saf), a in acc.items():
            lav, saf = lavouras[id_lav], safras[id_saf]
            area = lav.area_ha if lav.area_ha > 0 else 0.0
            por_ha = (lambda v: v / area if area else 0.0)  # noqa: E731
            rend = a["maduro_concl"] / a["bruto"] if a["bruto"] > 0 else 0.0
            registros.append(ProdutividadeRecord(
                lavoura=lav.nome, cultura=lav.cultura, safra=saf.nome, safra_inicio=saf.inicio,
                area_fmt=_fmt_num(lav.area_ha),
                maduro_fmt=_fmt_num(a["maduro"], 1),
                maduro_ha_fmt=_fmt_ou_traco(por_ha(a["maduro"])),
                bruto_fmt=_fmt_ou_traco(a["bruto"]),
                bruto_ha_fmt=_fmt_ou_traco(por_ha(a["bruto"])),
                bruto_mil_fmt=_fmt_ou_traco(a["bruto"] / lav.num_plantas * 1000
                                            if lav.num_plantas else 0.0, 3),
                liquido_ha_fmt=_fmt_ou_traco(por_ha(a["liquido"])),
                prop_fmt=_fmt_ou_traco(a["prop"]),
                prop_ha_fmt=_fmt_ou_traco(por_ha(a["prop"])),
                rendimento_fmt=_fmt_ou_traco(rend),
            ))
            grafico.append(dict(
                lavoura=lav.nome, safra=saf.nome, safra_inicio=saf.inicio,
                area_fmt=_fmt_num(lav.area_ha),
                maduro_ha=round(por_ha(a["maduro"]), 3), bruto_ha=round(por_ha(a["bruto"]), 3),
                liquido_ha=round(por_ha(a["liquido"]), 3), prop_ha=round(por_ha(a["prop"]), 3),
            ))
            g = agreg.setdefault((saf.inicio, saf.cultura, saf.nome),
                                 dict(maduro=0.0, maduro_concl=0.0, bruto=0.0, liquido=0.0,
                                      prop=0.0, areas={}))
            for k in ("maduro", "maduro_concl", "bruto", "liquido", "prop"):
                g[k] += a[k]
            g["areas"][id_lav] = area

        registros.sort(key=lambda r: (r.cultura, r.lavoura))
        registros.sort(key=lambda r: r.safra_inicio, reverse=True)
        self.registros = registros
        self.grafico = sorted(grafico, key=lambda g: g["lavoura"])

        resumo: List[ResumoRecord] = []
        for (_, cultura, safra), g in sorted(agreg.items(), reverse=True)[:4]:
            area = sum(g["areas"].values())
            linhas = [
                f"Área: {_fmt_num(area)} ha",
                f"Sacos maduros: {_fmt_num(g['maduro'], 1)}",
                f"Bruto: {_fmt_num(g['bruto'])} · Líquido: {_fmt_num(g['liquido'])} sacas",
                f"Proprietário: {_fmt_num(g['prop'])} sacas"
                + (f" ({_fmt_num(g['prop'] / area)}/ha)" if area and g["prop"] else ""),
            ]
            if g["bruto"] > 0:
                linhas.append(f"Rendimento: {_fmt_num(g['maduro_concl'] / g['bruto'])} sacos/saca")
            resumo.append(ResumoRecord(
                titulo=f"{cultura} · {safra}",
                bruto_ha_fmt=(f"{_fmt_num(g['bruto'] / area)} sacas brutas/ha"
                              if area and g["bruto"] else "aguardando beneficiamento"),
                linhas=linhas,
            ))
        self.resumo = resumo


# ── UI ─────────────────────────────────────────────────────────────────────────

def _resumo_card(r: ResumoRecord) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.text(r.titulo, size="1", color="#64748b", font_weight="500"),
            rx.text(r.bruto_ha_fmt, size="4", font_weight="700", color="#16a34a"),
            rx.foreach(r.linhas, lambda t: rx.text(t, size="1", color="#475569")),
            spacing="1",
        ),
        background="white", width="100%",
    )


def _row(r: ProdutividadeRecord) -> rx.Component:
    def num(v, **kw):
        return rx.table.cell(rx.text(v, size="2", white_space="nowrap", **kw), text_align="right")
    return rx.table.row(
        rx.table.cell(rx.badge(r.safra, variant="soft", color_scheme="green", size="1")),
        rx.table.cell(rx.text(r.lavoura, size="2", font_weight="500")),
        rx.table.cell(rx.text(r.cultura, size="2", color="#475569")),
        num(r.area_fmt),
        num(r.maduro_fmt),
        num(r.maduro_ha_fmt, color="#475569"),
        num(r.bruto_fmt),
        num(r.bruto_ha_fmt, font_weight="700", color="#16a34a"),
        num(r.bruto_mil_fmt, color="#475569"),
        num(r.liquido_ha_fmt, color="#475569"),
        num(r.prop_fmt),
        num(r.prop_ha_fmt, color="#475569"),
        num(r.rendimento_fmt, color="#475569"),
    )


def produtividade_page() -> rx.Component:
    S = ProdutividadeState
    th = lambda t, right=True: rx.table.column_header_cell(  # noqa: E731
        t, color="#334155", text_align="right" if right else "left", white_space="nowrap")
    return page_layout(
        rx.vstack(
            rx.hstack(
                rx.select(S.opcoes_cultura, value=S.filtro_cultura,
                          on_change=S.set_filtro_cultura, size="2"),
                rx.select(S.opcoes_safra, value=S.filtro_safra,
                          on_change=S.set_filtro_safra, size="2"),
                spacing="2", width="100%",
            ),
            rx.cond(
                S.em_secagem > 0,
                rx.callout(
                    S.em_secagem.to_string() + " lote(s) ainda em secagem: entram nos sacos "
                    "maduros, mas ainda não no bruto, líquido e proprietário.",
                    icon="info", color_scheme="amber", variant="soft", width="100%",
                ),
                rx.box(),
            ),
            rx.grid(rx.foreach(S.resumo, _resumo_card), columns="4", spacing="3", width="100%"),
            rx.card(
                rx.vstack(
                    rx.hstack(
                        rx.text("Produtividade por lavoura", size="2", font_weight="600",
                                color="#475569"),
                        rx.spacer(),
                        rx.select(S.opcoes_indicador, value=S.indicador,
                                  on_change=S.set_indicador, size="1"),
                        width="100%", align="center",
                    ),
                    rx.plotly(data=S.fig, height="100%", width="100%", use_resize_observer=True),
                    spacing="2", width="100%", height="100%",
                ),
                background="white", padding="1em", width="100%", height="420px",
            ),
            rx.card(
                rx.cond(
                    S.registros.length() > 0,
                    rx.table.root(
                        rx.table.header(rx.table.row(
                            th("Safra", False), th("Lavoura", False), th("Cultura", False),
                            th("Área (ha)"), th("Sacos maduros"), th("Maduros/ha"),
                            th("Sacas brutas"), th("Brutas/ha"), th("Brutas/1.000 pl."),
                            th("Líquidas/ha"), th("Proprietário"), th("Propr./ha"),
                            th("Rendimento"),
                        )),
                        rx.table.body(rx.foreach(S.registros, _row)),
                        width="100%",
                    ),
                    rx.text("Nenhum lote encontrado. Lance os lotes na página Colheita.",
                            size="2", color="#94a3b8", padding="1em"),
                ),
                width="100%", background="white", overflow_x="auto",
            ),
            rx.text(
                "Cada lote é dividido entre suas lavouras pelos sacos informados (ou pela área, "
                "quando não informados). Rendimento = sacos maduros por saca bruta. Os cálculos "
                "usam a área e o número de plantas atuais de cada lavoura.",
                size="1", color="#94a3b8",
            ),
            spacing="3", width="100%",
        ),
        title="Produtividade",
    )
