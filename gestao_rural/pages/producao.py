"""Produção: análise do que foi colhido, a partir dos lotes de beneficiamento.

Três visões dos mesmos números (sacos maduros -> bruto -> retenção -> líquido -> meeiros ->
proprietário): por lote, por lavoura (lote rateado entre as lavouras de origem) e por safra.
Onde o café está guardado e as vendas ficam na página Estoque e Vendas.
"""

import datetime
from typing import Dict, List, Tuple

import plotly.graph_objects as go
from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.components.layout import page_layout
from gestao_rural.lotes import distribuir_lote, lote_concluido
from gestao_rural.models import Lavoura, LocalEstoque, Lote, Safra

VISOES = ["Por lote", "Por lavoura", "Por safra"]
CAMPOS = ("sacos", "bruto", "retencao", "liquido", "meeiros", "proprietario")


def _fmt_num(v: float, casas: int = 2) -> str:
    s = f"{v:,.{casas}f}"
    if casas:
        s = s.rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_ou_traco(v: float, casas: int = 2) -> str:
    return _fmt_num(v, casas) if abs(v) > 1e-9 else "—"


def _fmt_data(iso: str) -> str:
    try:
        return datetime.date.fromisoformat(iso).strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return ""


def _zeros() -> Dict[str, float]:
    return {c: 0.0 for c in CAMPOS} | {"sacos_concl": 0.0}


class SafraCheck(BaseModel):
    id: int = 0
    label: str = ""  # "Café arábica · 2025/26"
    marcada: bool = True


class LinhaRecord(BaseModel):
    titulo: str = ""
    detalhe: str = ""
    safra: str = ""
    status: str = ""  # "Concluído" | "Em secagem" | "2 em secagem" | ""
    em_secagem: bool = False
    sacos_fmt: str = ""
    bruto_fmt: str = ""
    retencao_fmt: str = ""
    liquido_fmt: str = ""
    meeiros_fmt: str = ""
    proprietario_fmt: str = ""
    rendimento_fmt: str = ""
    participacao_fmt: str = ""  # % do bruto total da seleção


class TotaisRecord(BaseModel):
    lotes: int = 0
    em_secagem: int = 0
    sacos: str = "0"
    bruto: str = "0"
    retencao: str = "0"
    liquido: str = "0"
    meeiros: str = "0"
    proprietario: str = "0"
    rendimento: str = "—"


def _make_fig(pontos: List[dict]) -> go.Figure:
    """Barras empilhadas: o bruto de cada linha decomposto em proprietário, meeiros e retenção."""
    fig = go.Figure()
    pontos = [p for p in pontos if p["bruto"] > 0]
    if not pontos:
        fig.update_layout(height=320, paper_bgcolor="white",
                          annotations=[dict(text="Nenhum lote concluído na seleção",
                                            showarrow=False, font=dict(color="#94a3b8"))],
                          xaxis=dict(visible=False), yaxis=dict(visible=False))
        return fig
    x = [p["x"] for p in pontos]
    for campo, nome, cor in (("proprietario", "Proprietário", "#16a34a"),
                             ("meeiros", "Meeiros", "#f59e0b"),
                             ("retencao", "Retenção do secador", "#94a3b8")):
        fig.add_trace(go.Bar(
            name=nome, x=x, y=[round(p[campo], 3) for p in pontos], marker_color=cor,
            hovertemplate="<b>%{x}</b><br>" + nome + ": %{y:,.2f} sacas<extra></extra>",
        ))
    fig.update_layout(
        barmode="stack", height=320,
        margin=dict(t=10, b=60, l=50, r=10),
        paper_bgcolor="white", plot_bgcolor="white",
        yaxis=dict(title="sacas (bruto)", gridcolor="#e2e8f0"),
        xaxis=dict(type="category"),
        legend=dict(orientation="h", y=1.1, font=dict(size=11)),
        separators=",.",
    )
    return fig


class ProducaoState(AuthState):
    safras: List[SafraCheck] = []
    visao: str = "Por lote"
    linhas: List[LinhaRecord] = []
    totais: TotaisRecord = TotaisRecord()
    grafico: List[dict] = []

    @rx.var
    def todas_marcadas(self) -> bool:
        return bool(self.safras) and all(s.marcada for s in self.safras)

    @rx.var
    def fig(self) -> go.Figure:
        return _make_fig(self.grafico)

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_safras()
        self._load()

    def _load_safras(self):
        """Safras que têm lotes, da mais recente para a mais antiga (mantém as marcações)."""
        with rx.session() as session:
            ids_com_lote = {l.id_safra for l in session.exec(select(Lote)).all()}
            safras = session.exec(select(Safra).order_by(Safra.inicio.desc(), Safra.cultura)).all()
        anteriores = {s.id: s.marcada for s in self.safras}
        self.safras = [
            SafraCheck(id=s.id_safra or 0, label=f"{s.cultura} · {s.nome}",
                       marcada=anteriores.get(s.id_safra, True))
            for s in safras if s.id_safra in ids_com_lote
        ]

    def toggle_safra(self, idx: int, v: bool):
        self.safras = [
            SafraCheck(id=s.id, label=s.label, marcada=(v if i == idx else s.marcada))
            for i, s in enumerate(self.safras)
        ]
        self._load()

    def toggle_todas(self, v: bool):
        self.safras = [SafraCheck(id=s.id, label=s.label, marcada=v) for s in self.safras]
        self._load()

    def set_visao(self, v: str | list[str]):
        if isinstance(v, list):
            v = v[0] if v else ""
        self.visao = v if v in VISOES else "Por lote"
        self._load()

    def _load(self):
        marcadas = {s.id for s in self.safras if s.marcada}
        with rx.session() as session:
            lotes = [l for l in session.exec(select(Lote)).all() if l.id_safra in marcadas]
            lavouras = {l.id_lavoura: l for l in session.exec(select(Lavoura)).all()}
            safras = {s.id_safra: s for s in session.exec(select(Safra)).all()}
            secadores = {l.id_local: l.nome for l in session.exec(select(LocalEstoque)).all()}
        areas = {k: l.area_ha for k, l in lavouras.items()}
        lotes.sort(key=lambda l: (l.data_entrada, l.id_lote or 0), reverse=True)

        # Totais gerais da seleção
        tot = _zeros()
        em_secagem = 0
        for l in lotes:
            tot["sacos"] += l.sacos_maduros
            if lote_concluido(l.data_saida, l.sacas_bruto):
                tot["sacos_concl"] += l.sacos_maduros
                tot["bruto"] += l.sacas_bruto
                tot["retencao"] += l.sacas_retencao
                tot["liquido"] += l.sacas_liquido
                tot["proprietario"] += l.sacas_proprietario
            else:
                em_secagem += 1
        tot["meeiros"] = tot["liquido"] - tot["proprietario"]
        self.totais = TotaisRecord(
            lotes=len(lotes), em_secagem=em_secagem,
            sacos=_fmt_num(tot["sacos"], 1), bruto=_fmt_num(tot["bruto"]),
            retencao=_fmt_num(tot["retencao"]), liquido=_fmt_num(tot["liquido"]),
            meeiros=_fmt_num(tot["meeiros"]), proprietario=_fmt_num(tot["proprietario"]),
            rendimento=_fmt_num(tot["sacos_concl"] / tot["bruto"]) if tot["bruto"] > 0 else "—",
        )
        bruto_total = tot["bruto"]

        def safra_label(id_safra) -> str:
            s = safras.get(id_safra)
            return s.nome if s else ""

        def linha(titulo: str, detalhe: str, safra: str, a: Dict[str, float], status: str,
                  em_sec: bool) -> LinhaRecord:
            return LinhaRecord(
                titulo=titulo, detalhe=detalhe, safra=safra, status=status, em_secagem=em_sec,
                sacos_fmt=_fmt_num(a["sacos"], 1),
                bruto_fmt=_fmt_ou_traco(a["bruto"]),
                retencao_fmt=_fmt_ou_traco(a["retencao"]),
                liquido_fmt=_fmt_ou_traco(a["liquido"]),
                meeiros_fmt=_fmt_ou_traco(a["meeiros"]),
                proprietario_fmt=_fmt_ou_traco(a["proprietario"]),
                rendimento_fmt=(_fmt_num(a["sacos_concl"] / a["bruto"]) if a["bruto"] > 0 else "—"),
                participacao_fmt=(f"{_fmt_num(a['bruto'] / bruto_total * 100, 1)}%"
                                  if bruto_total > 0 and a["bruto"] > 0 else "—"),
            )

        def status_grupo(n_secagem: int) -> str:
            return f"{n_secagem} em secagem" if n_secagem else ""

        linhas: List[LinhaRecord] = []
        grafico: List[dict] = []

        if self.visao == "Por lote":
            for l in lotes:
                concl = lote_concluido(l.data_saida, l.sacas_bruto)
                a = _zeros()
                a["sacos"] = l.sacos_maduros
                if concl:
                    a.update(sacos_concl=l.sacos_maduros, bruto=l.sacas_bruto,
                             retencao=l.sacas_retencao, liquido=l.sacas_liquido,
                             proprietario=l.sacas_proprietario,
                             meeiros=l.sacas_liquido - l.sacas_proprietario)
                nomes = [lavouras[int(i["id_lavoura"])].nome for i in (l.itens or [])
                         if int(i.get("id_lavoura") or 0) in lavouras]
                titulo = f"Lote {l.numero or l.id_lote}"
                datas = _fmt_data(l.data_entrada) + (f" → {_fmt_data(l.data_saida)}" if concl else "")
                detalhe = " · ".join(x for x in (secadores.get(l.id_secador, l.prestador), datas,
                                                  ", ".join(nomes)) if x)
                safra = safra_label(l.id_safra)
                linhas.append(linha(titulo, detalhe, safra, a,
                                    "Concluído" if concl else "Em secagem", not concl))
                grafico.append(dict(x=f"{titulo} ({safra})", **a))
            grafico.reverse()  # cronológico no gráfico

        elif self.visao == "Por lavoura":
            acc: Dict[Tuple[int, int], Dict[str, float]] = {}
            secagem: Dict[Tuple[int, int], int] = {}
            for l in lotes:
                concl = lote_concluido(l.data_saida, l.sacas_bruto)
                for id_lav, d in distribuir_lote(l, areas).items():
                    if id_lav not in lavouras:
                        continue
                    k = (id_lav, l.id_safra)
                    a = acc.setdefault(k, _zeros())
                    for c in CAMPOS:
                        a[c] += d[c]
                    if concl:
                        a["sacos_concl"] += d["sacos"]
                    else:
                        secagem[k] = secagem.get(k, 0) + 1
            ordem = sorted(acc, key=lambda k: ((safras[k[1]].inicio if k[1] in safras else ""),
                                               lavouras[k[0]].nome))
            for k in reversed(ordem):
                lav = lavouras[k[0]]
                detalhe = f"{lav.cultura} · {_fmt_num(lav.area_ha)} ha · {_fmt_num(lav.percentual_proprietario)}% propr."
                linhas.append(linha(lav.nome, detalhe, safra_label(k[1]), acc[k],
                                    status_grupo(secagem.get(k, 0)), bool(secagem.get(k))))
            for k in ordem:
                grafico.append(dict(x=f"{lavouras[k[0]].nome} ({safra_label(k[1])})", **acc[k]))

        else:  # Por safra
            acc_s: Dict[int, Dict[str, float]] = {}
            n_lotes: Dict[int, int] = {}
            secagem_s: Dict[int, int] = {}
            for l in lotes:
                a = acc_s.setdefault(l.id_safra, _zeros())
                n_lotes[l.id_safra] = n_lotes.get(l.id_safra, 0) + 1
                a["sacos"] += l.sacos_maduros
                if lote_concluido(l.data_saida, l.sacas_bruto):
                    a["sacos_concl"] += l.sacos_maduros
                    a["bruto"] += l.sacas_bruto
                    a["retencao"] += l.sacas_retencao
                    a["liquido"] += l.sacas_liquido
                    a["proprietario"] += l.sacas_proprietario
                    a["meeiros"] += l.sacas_liquido - l.sacas_proprietario
                else:
                    secagem_s[l.id_safra] = secagem_s.get(l.id_safra, 0) + 1
            ordem_s = sorted(acc_s, key=lambda i: safras[i].inicio if i in safras else "")
            for i in reversed(ordem_s):
                s = safras.get(i)
                detalhe = f"{s.cultura if s else ''} · {n_lotes[i]} lote(s)"
                linhas.append(linha(s.nome if s else "?", detalhe, "", acc_s[i],
                                    status_grupo(secagem_s.get(i, 0)), bool(secagem_s.get(i))))
            for i in ordem_s:
                s = safras.get(i)
                grafico.append(dict(x=f"{s.cultura} {s.nome}" if s else "?", **acc_s[i]))

        self.linhas = linhas
        self.grafico = grafico


# ── UI ─────────────────────────────────────────────────────────────────────────

def _kpi(label: str, valor, cor: str = "#1e293b", sub=None) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.text(label, size="1", color="#64748b"),
            rx.text(valor, size="5", font_weight="700", color=cor),
            sub if sub is not None else rx.fragment(),
            spacing="1",
        ),
        background="white", width="100%",
    )


def _safra_check(s: SafraCheck, idx: int) -> rx.Component:
    return rx.checkbox(s.label, checked=s.marcada,
                       on_change=lambda v: ProducaoState.toggle_safra(idx, v), size="2")


def _filtros() -> rx.Component:
    S = ProducaoState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Safras", size="2", font_weight="600", color="#1e293b"),
                rx.spacer(),
                rx.segmented_control.root(
                    rx.foreach(VISOES, lambda v: rx.segmented_control.item(v, value=v)),
                    value=S.visao, on_change=S.set_visao, size="2",
                ),
                width="100%", align="center",
            ),
            rx.cond(
                S.safras.length() > 0,
                rx.flex(
                    rx.checkbox("Todo o histórico", checked=S.todas_marcadas,
                                on_change=S.toggle_todas, size="2", font_weight="600"),
                    rx.separator(orientation="vertical", size="1"),
                    rx.foreach(S.safras, _safra_check),
                    wrap="wrap", spacing="4", align="center",
                ),
                rx.text("Nenhum lote lançado ainda. Os lotes são lançados na página Colheita.",
                        size="2", color="#94a3b8"),
            ),
            spacing="3", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
    )


def _row(r: LinhaRecord) -> rx.Component:
    def num(v, **kw):
        return rx.table.cell(rx.text(v, size="2", white_space="nowrap", **kw), text_align="right")
    return rx.table.row(
        rx.table.cell(rx.vstack(
            rx.text(r.titulo, size="2", font_weight="600"),
            rx.text(r.detalhe, size="1", color="#64748b"),
            spacing="0",
        )),
        rx.table.cell(rx.cond(r.safra != "",
                              rx.badge(r.safra, variant="soft", color_scheme="green", size="1"),
                              rx.fragment())),
        rx.table.cell(rx.cond(
            r.status != "",
            rx.badge(r.status, variant="soft", size="1",
                     color_scheme=rx.cond(r.em_secagem, "amber", "green")),
            rx.fragment(),
        )),
        num(r.sacos_fmt),
        num(r.bruto_fmt, font_weight="600"),
        num(r.retencao_fmt, color="#64748b"),
        num(r.liquido_fmt),
        num(r.meeiros_fmt, color="#d97706"),
        num(r.proprietario_fmt, font_weight="700", color="#16a34a"),
        num(r.rendimento_fmt, color="#475569"),
        num(r.participacao_fmt, color="#475569"),
    )


def producao_page() -> rx.Component:
    S = ProducaoState
    th = lambda t, right=True: rx.table.column_header_cell(  # noqa: E731
        t, color="#334155", text_align="right" if right else "left", white_space="nowrap")
    return page_layout(
        rx.vstack(
            _filtros(),
            rx.grid(
                _kpi("Lotes", S.totais.lotes.to_string(), sub=rx.cond(
                    S.totais.em_secagem > 0,
                    rx.text(S.totais.em_secagem.to_string(), " em secagem", size="1", color="#d97706"),
                    rx.fragment())),
                _kpi("Sacos maduros", S.totais.sacos),
                _kpi("Sacas brutas", S.totais.bruto),
                _kpi("Retenção secador", S.totais.retencao, "#64748b"),
                _kpi("Sacas líquidas", S.totais.liquido),
                _kpi("Meeiros", S.totais.meeiros, "#d97706"),
                _kpi("Proprietário", S.totais.proprietario, "#16a34a"),
                _kpi("Rendimento", S.totais.rendimento,
                     sub=rx.text("sacos maduros por saca", size="1", color="#94a3b8")),
                columns="8", spacing="3", width="100%",
            ),
            rx.card(
                rx.vstack(
                    rx.text("Destino do café beneficiado (bruto)", size="2", font_weight="600",
                            color="#475569"),
                    rx.plotly(data=S.fig, height="100%", width="100%", use_resize_observer=True),
                    spacing="2", width="100%", height="100%",
                ),
                background="white", padding="1em", width="100%", height="390px",
            ),
            rx.card(
                rx.cond(
                    S.linhas.length() > 0,
                    rx.table.root(
                        rx.table.header(rx.table.row(
                            th(rx.match(S.visao, ("Por lavoura", "Lavoura"), ("Por safra", "Safra"),
                                        "Lote"), False),
                            th(rx.cond(S.visao == "Por safra", "", "Safra"), False),
                            th("Status", False),
                            th("Sacos maduros"), th("Bruto"), th("Retenção"), th("Líquido"),
                            th("Meeiros"), th("Proprietário"), th("Rendimento"), th("% do bruto"),
                        )),
                        rx.table.body(rx.foreach(S.linhas, _row)),
                        width="100%",
                    ),
                    rx.text("Nenhum lote nas safras selecionadas.", size="2", color="#94a3b8",
                            padding="1em"),
                ),
                width="100%", background="white", overflow_x="auto",
            ),
            rx.text(
                "Valores em sacas. Na visão por lavoura, cada lote é dividido entre as suas "
                "lavouras pelos sacos informados (ou pela área, quando não informados); a parte do "
                "proprietário respeita o % de cada lavoura. Lotes em secagem entram só nos sacos "
                "maduros. Rendimento = sacos maduros por saca beneficiada. Para ver onde o café "
                "está guardado, use Estoque e Vendas.",
                size="1", color="#94a3b8",
            ),
            spacing="3", width="100%",
        ),
        title="Produção",
    )
