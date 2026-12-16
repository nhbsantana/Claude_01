from typing import Callable, List
import datetime

from pydantic import BaseModel
from sqlmodel import select
import plotly.graph_objects as go
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import (
    Nota, Financeiro, ItemNota, Parcela, Conta, ClassificacaoOpcoes, ChaveRateio,
)
from gestao_rural.components.layout import page_layout
from gestao_rural.money_mask import format_money_mask, money_str_to_float
from gestao_rural.pages.notas import (
    _compute_status, _bool_badge, _status_badge, FORMAS_PAGAMENTO, CAMPOS_CLASSIFICACAO,
)


CHART_COLORS = [
    "#3b82f6", "#16a34a", "#f59e0b", "#ef4444",
    "#8b5cf6", "#06b6d4", "#f97316", "#ec4899",
]

_MESES_ABBR = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]


# ── Helpers ────────────────────────────────────────────────────────────────────

def _fmt(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _toggle_list(lst: List[str], valor: str, checked: bool) -> List[str]:
    if checked:
        return lst if valor in lst else [*lst, valor]
    return [v for v in lst if v != valor]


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


def _next_month(d: datetime.date) -> datetime.date:
    if d.month == 12:
        return datetime.date(d.year + 1, 1, 1)
    return datetime.date(d.year, d.month + 1, 1)


def _month_range_labels(start: datetime.date, end: datetime.date) -> List[str]:
    labels = []
    cur = datetime.date(start.year, start.month, 1)
    end_m = datetime.date(end.year, end.month, 1)
    guard = 0
    while cur <= end_m and guard < 240:
        labels.append(cur.strftime("%Y-%m"))
        cur = _next_month(cur)
        guard += 1
    return labels or [start.strftime("%Y-%m")]


def _fmt_month_label(key: str) -> str:
    y, m = key.split("-")
    return f"{_MESES_ABBR[int(m) - 1]}/{y[2:]}"


def _make_pie_fig(data: List[dict]) -> go.Figure:
    fig = go.Figure()
    if not data:
        fig.update_layout(height=260, paper_bgcolor="white")
        return fig
    fig.add_trace(
        go.Pie(
            labels=[d["name"] for d in data],
            values=[d["value"] for d in data],
            marker=dict(colors=CHART_COLORS),
            textinfo="percent",
            textfont=dict(size=10),
            hovertemplate="<b>%{label}</b><br>R$ %{value:,.2f}<br>%{percent}<extra></extra>",
        )
    )
    fig.update_layout(
        height=260,
        margin=dict(t=10, b=10, l=10, r=10),
        paper_bgcolor="white",
        legend=dict(font=dict(size=10), orientation="v"),
        showlegend=True,
    )
    return fig


def _make_quitado_valores_fig(quitado: float, nao_quitado: float, vencido: float) -> go.Figure:
    vals = [quitado, nao_quitado, vencido]
    fig = go.Figure(
        go.Bar(
            x=["Quitado", "Não Quitado", "Vencido"],
            y=vals,
            marker_color=["#16a34a", "#f59e0b", "#ef4444"],
            text=[_fmt(v) for v in vals],
            textposition="outside",
            textfont=dict(size=11, color="#475569"),
            hovertemplate="%{x}: %{text}<extra></extra>",
        )
    )
    fig.update_layout(
        autosize=True,
        height=340,
        margin=dict(t=40, b=20, l=50, r=30),
        paper_bgcolor="white",
        plot_bgcolor="white",
        yaxis=dict(showgrid=True, gridcolor="rgba(0,0,0,0.06)", tickfont=dict(size=9, color="#94a3b8")),
        xaxis=dict(tickfont=dict(size=11, color="#475569")),
        showlegend=False,
        bargap=0.45,
    )
    return fig


def _make_fluxo_fig(labels: List[str], values: List[float]) -> go.Figure:
    fig = go.Figure(
        go.Bar(
            x=labels,
            y=values,
            marker_color="#3b82f6",
            text=[_fmt(v) for v in values],
            textposition="outside",
            textfont=dict(size=10, color="#475569"),
            hovertemplate="%{x}: %{text}<extra></extra>",
        )
    )
    fig.update_layout(
        autosize=True,
        height=380,
        margin=dict(t=30, b=40, l=50, r=20),
        paper_bgcolor="white",
        plot_bgcolor="white",
        yaxis=dict(showgrid=True, gridcolor="rgba(0,0,0,0.06)", tickfont=dict(size=9, color="#94a3b8")),
        xaxis=dict(tickfont=dict(size=10, color="#475569")),
        showlegend=False,
        bargap=0.3,
    )
    return fig


# ── Pydantic models ────────────────────────────────────────────────────────────

class OpcaoMarcada(BaseModel):
    valor: str = ""
    marcado: bool = False


class NotaTabelaRecord(BaseModel):
    id: int = 0
    data: str = ""
    num_nota: str = ""
    fornecedor: str = ""
    valor_total: float = 0.0
    forma_pagamento: str = ""
    status: str = ""
    reembolsado: bool = False


class FinanceiroTabelaRecord(BaseModel):
    id: int = 0
    data: str = ""
    conta: str = ""
    recebedor: str = ""
    valor_sitio: float = 0.0
    modalidade: str = ""


# ── State ──────────────────────────────────────────────────────────────────────

class DashboardState(AuthState):
    # Cabeçalho (global, não filtrado)
    qtd_sem_pagamento: int = 0
    valor_sem_pagamento: float = 0.0
    qtd_vencidas: int = 0
    valor_vencidas: float = 0.0

    # Opções para os filtros
    fornecedor_opcoes: List[str] = []
    opcoes_natureza: List[str] = []
    opcoes_categoria: List[str] = []
    opcoes_aplicacao: List[str] = []
    opcoes_local_ativo: List[str] = []
    contas_opcoes: List[str] = []

    # Filtros — aba Contábil
    c_data_inicio: str = ""
    c_data_fim: str = ""
    c_num_nota: str = ""
    c_responsavel: str = ""
    c_valor_min: str = ""
    c_valor_max: str = ""
    c_fornecedores: List[str] = []
    c_formas: List[str] = []
    c_tipos: List[str] = []
    c_status: List[str] = []
    c_reembolsado: List[str] = []
    c_natureza: List[str] = []
    c_categoria: List[str] = []
    c_aplicacao: List[str] = []
    c_local_ativo: List[str] = []

    # Dados — aba Contábil
    chart_natureza: List[dict] = []
    chart_categoria: List[dict] = []
    chart_aplicacao: List[dict] = []
    chart_local_ativo: List[dict] = []
    quitado_valor: float = 0.0
    nao_quitado_valor: float = 0.0
    vencido_valor: float = 0.0
    notas_tabela: List[NotaTabelaRecord] = []

    # Filtros — aba Fluxo de Caixa
    f_data_inicio: str = ""
    f_data_fim: str = ""
    f_recebedor: str = ""
    f_valor_min: str = ""
    f_valor_max: str = ""
    f_contas: List[str] = []

    # Dados — aba Fluxo de Caixa
    fluxo_modo: str = "Mensal"
    fluxo_labels: List[str] = []
    fluxo_values: List[float] = []
    financeiro_tabela: List[FinanceiroTabelaRecord] = []

    # ── Vars formatadas / computadas ────────────────────────────────────────

    @rx.var
    def valor_sem_pagamento_fmt(self) -> str:
        return _fmt(self.valor_sem_pagamento)

    @rx.var
    def valor_vencidas_fmt(self) -> str:
        return _fmt(self.valor_vencidas)

    @rx.var
    def fornecedor_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [OpcaoMarcada(valor=v, marcado=v in self.c_fornecedores) for v in self.fornecedor_opcoes]

    @rx.var
    def formas_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [OpcaoMarcada(valor=v, marcado=v in self.c_formas) for v in FORMAS_PAGAMENTO]

    @rx.var
    def tipos_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [
            OpcaoMarcada(valor=v, marcado=v in self.c_tipos)
            for v in ["à vista", "à prazo", "parcelado"]
        ]

    @rx.var
    def status_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [
            OpcaoMarcada(valor=v, marcado=v in self.c_status)
            for v in ["quitado", "vencido", "em dia"]
        ]

    @rx.var
    def reembolsado_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [OpcaoMarcada(valor=v, marcado=v in self.c_reembolsado) for v in ["Sim", "Não"]]

    @rx.var
    def natureza_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [OpcaoMarcada(valor=v, marcado=v in self.c_natureza) for v in self.opcoes_natureza]

    @rx.var
    def categoria_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [OpcaoMarcada(valor=v, marcado=v in self.c_categoria) for v in self.opcoes_categoria]

    @rx.var
    def aplicacao_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [OpcaoMarcada(valor=v, marcado=v in self.c_aplicacao) for v in self.opcoes_aplicacao]

    @rx.var
    def local_ativo_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [OpcaoMarcada(valor=v, marcado=v in self.c_local_ativo) for v in self.opcoes_local_ativo]

    @rx.var
    def contas_opcoes_marcadas(self) -> List[OpcaoMarcada]:
        return [OpcaoMarcada(valor=v, marcado=v in self.f_contas) for v in self.contas_opcoes]

    @rx.var
    def fig_natureza(self) -> go.Figure:
        return _make_pie_fig(self.chart_natureza)

    @rx.var
    def fig_categoria(self) -> go.Figure:
        return _make_pie_fig(self.chart_categoria)

    @rx.var
    def fig_aplicacao(self) -> go.Figure:
        return _make_pie_fig(self.chart_aplicacao)

    @rx.var
    def fig_local_ativo(self) -> go.Figure:
        return _make_pie_fig(self.chart_local_ativo)

    @rx.var
    def fig_quitado_valores(self) -> go.Figure:
        return _make_quitado_valores_fig(self.quitado_valor, self.nao_quitado_valor, self.vencido_valor)

    @rx.var
    def fig_fluxo(self) -> go.Figure:
        return _make_fluxo_fig(self.fluxo_labels, self.fluxo_values)

    # ── Carregamento ─────────────────────────────────────────────────────────

    def load_stats(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_header_stats()
        self._load_opcoes_contabil()
        self._load_contas()
        self._compute_contabil()
        self._compute_fluxo()

    def _load_header_stats(self):
        hoje = datetime.date.today().isoformat()
        with rx.session() as session:
            parcelas = session.exec(select(Parcela)).all()
        sem_pgto = [p for p in parcelas if p.id_financeiro is None]
        self.qtd_sem_pagamento = len(sem_pgto)
        self.valor_sem_pagamento = round(sum(p.valor for p in sem_pgto), 2)
        vencidas = [p for p in sem_pgto if p.data_vencimento and p.data_vencimento < hoje]
        self.qtd_vencidas = len(vencidas)
        self.valor_vencidas = round(sum(p.valor for p in vencidas), 2)

    def _load_opcoes_contabil(self):
        with rx.session() as session:
            nomes = session.exec(select(Nota.fornecedor).distinct()).all()
            self.fornecedor_opcoes = sorted(set(n for n in nomes if n))
            for campo in CAMPOS_CLASSIFICACAO:
                opcoes = session.exec(
                    select(ClassificacaoOpcoes).where(ClassificacaoOpcoes.campo == campo)
                ).all()
                setattr(self, f"opcoes_{campo}", [o.valor for o in opcoes])
            # Local/Ativo = chaves de rateio (inclui inativas, para filtrar lançamentos antigos)
            self.opcoes_local_ativo = [
                c.nome for c in session.exec(select(ChaveRateio).order_by(ChaveRateio.nome)).all()
            ]

    def _load_contas(self):
        with rx.session() as session:
            rows = session.exec(select(Conta).order_by(Conta.nome)).all()
        self.contas_opcoes = [c.nome for c in rows]

    # ── Aba Contábil ─────────────────────────────────────────────────────────

    def _compute_contabil(self):
        hoje = datetime.date.today().isoformat()
        with rx.session() as session:
            query = select(Nota)
            if self.c_data_inicio:
                query = query.where(Nota.data >= self.c_data_inicio)
            if self.c_data_fim:
                query = query.where(Nota.data <= self.c_data_fim)
            if self.c_num_nota:
                query = query.where(Nota.num_nota.ilike(f"%{self.c_num_nota}%"))
            if self.c_responsavel:
                query = query.where(Nota.responsavel.ilike(f"%{self.c_responsavel}%"))
            if self.c_fornecedores:
                query = query.where(Nota.fornecedor.in_(self.c_fornecedores))
            if self.c_valor_min:
                query = query.where(Nota.valor_total >= money_str_to_float(self.c_valor_min))
            if self.c_valor_max:
                query = query.where(Nota.valor_total <= money_str_to_float(self.c_valor_max))
            if self.c_formas:
                query = query.where(Nota.forma_pagamento.in_(self.c_formas))
            if self.c_tipos:
                query = query.where(Nota.tipo_pagamento.in_(self.c_tipos))
            if self.c_reembolsado:
                bools = [v == "Sim" for v in self.c_reembolsado]
                query = query.where(Nota.reembolsado.in_(bools))
            notas = session.exec(query).all()

            nota_ids = [n.id_nota for n in notas]
            parcelas_all = (
                session.exec(select(Parcela).where(Parcela.id_nota.in_(nota_ids))).all()
                if nota_ids else []
            )

            parcelas_por_nota: dict[int, list] = {}
            for p in parcelas_all:
                parcelas_por_nota.setdefault(p.id_nota, []).append(p)

            if self.c_status:
                notas = [
                    n for n in notas
                    if _compute_status(parcelas_por_nota.get(n.id_nota, []), hoje) in self.c_status
                ]
                nota_ids = [n.id_nota for n in notas]
                parcelas_all = [p for p in parcelas_all if p.id_nota in nota_ids]

            itens: list = []
            if nota_ids:
                item_query = select(ItemNota).where(ItemNota.id_nota.in_(nota_ids))
                if self.c_natureza:
                    item_query = item_query.where(ItemNota.natureza.in_(self.c_natureza))
                if self.c_categoria:
                    item_query = item_query.where(ItemNota.categoria.in_(self.c_categoria))
                if self.c_aplicacao:
                    item_query = item_query.where(ItemNota.aplicacao.in_(self.c_aplicacao))
                if self.c_local_ativo:
                    item_query = item_query.where(ItemNota.local_ativo.in_(self.c_local_ativo))
                itens = session.exec(item_query).all()

        self.chart_natureza = _build_chart_data(itens, "natureza")
        self.chart_categoria = _build_chart_data(itens, "categoria")
        self.chart_aplicacao = _build_chart_data(itens, "aplicacao")
        self.chart_local_ativo = _build_chart_data(itens, "local_ativo")

        quitado = sum(p.valor for p in parcelas_all if p.id_financeiro is not None)
        vencido = sum(
            p.valor for p in parcelas_all
            if p.id_financeiro is None and p.data_vencimento and p.data_vencimento < hoje
        )
        nao_quitado = sum(
            p.valor for p in parcelas_all
            if p.id_financeiro is None and not (p.data_vencimento and p.data_vencimento < hoje)
        )
        self.quitado_valor = round(quitado, 2)
        self.vencido_valor = round(vencido, 2)
        self.nao_quitado_valor = round(nao_quitado, 2)

        notas_ordenadas = sorted(notas, key=lambda n: n.data, reverse=True)
        self.notas_tabela = [
            NotaTabelaRecord(
                id=n.id_nota or 0,
                data=n.data,
                num_nota=n.num_nota,
                fornecedor=n.fornecedor,
                valor_total=n.valor_total,
                forma_pagamento=n.forma_pagamento,
                status=_compute_status(parcelas_por_nota.get(n.id_nota, []), hoje),
                reembolsado=n.reembolsado,
            )
            for n in notas_ordenadas
        ]

    def set_c_data_inicio(self, v: str): self.c_data_inicio = v
    def set_c_data_fim(self, v: str): self.c_data_fim = v
    def set_c_num_nota(self, v: str): self.c_num_nota = v
    def set_c_responsavel(self, v: str): self.c_responsavel = v
    def set_c_valor_min(self, v: str): self.c_valor_min = format_money_mask(v) if v else ""
    def set_c_valor_max(self, v: str): self.c_valor_max = format_money_mask(v) if v else ""

    def toggle_c_fornecedor(self, valor: str, checked: bool):
        self.c_fornecedores = _toggle_list(self.c_fornecedores, valor, checked)

    def toggle_c_forma(self, valor: str, checked: bool):
        self.c_formas = _toggle_list(self.c_formas, valor, checked)

    def toggle_c_tipo(self, valor: str, checked: bool):
        self.c_tipos = _toggle_list(self.c_tipos, valor, checked)

    def toggle_c_status(self, valor: str, checked: bool):
        self.c_status = _toggle_list(self.c_status, valor, checked)

    def toggle_c_reembolsado(self, valor: str, checked: bool):
        self.c_reembolsado = _toggle_list(self.c_reembolsado, valor, checked)

    def toggle_c_natureza(self, valor: str, checked: bool):
        self.c_natureza = _toggle_list(self.c_natureza, valor, checked)

    def toggle_c_categoria(self, valor: str, checked: bool):
        self.c_categoria = _toggle_list(self.c_categoria, valor, checked)

    def toggle_c_aplicacao(self, valor: str, checked: bool):
        self.c_aplicacao = _toggle_list(self.c_aplicacao, valor, checked)

    def toggle_c_local_ativo(self, valor: str, checked: bool):
        self.c_local_ativo = _toggle_list(self.c_local_ativo, valor, checked)

    def aplicar_filtros_contabil(self):
        self._compute_contabil()

    def limpar_filtros_contabil(self):
        self.c_data_inicio = ""
        self.c_data_fim = ""
        self.c_num_nota = ""
        self.c_responsavel = ""
        self.c_valor_min = ""
        self.c_valor_max = ""
        self.c_fornecedores = []
        self.c_formas = []
        self.c_tipos = []
        self.c_status = []
        self.c_reembolsado = []
        self.c_natureza = []
        self.c_categoria = []
        self.c_aplicacao = []
        self.c_local_ativo = []
        self._compute_contabil()

    # ── Aba Fluxo de Caixa ───────────────────────────────────────────────────

    def _compute_fluxo(self):
        with rx.session() as session:
            query = select(Financeiro)
            if self.f_data_inicio:
                query = query.where(Financeiro.data >= self.f_data_inicio)
            if self.f_data_fim:
                query = query.where(Financeiro.data <= self.f_data_fim)
            if self.f_recebedor:
                query = query.where(Financeiro.recebedor.ilike(f"%{self.f_recebedor}%"))
            if self.f_valor_min:
                query = query.where(Financeiro.valor_sitio >= money_str_to_float(self.f_valor_min))
            if self.f_valor_max:
                query = query.where(Financeiro.valor_sitio <= money_str_to_float(self.f_valor_max))
            if self.f_contas:
                contas_rows = session.exec(select(Conta).where(Conta.nome.in_(self.f_contas))).all()
                ids = [c.id_conta for c in contas_rows]
                query = query.where(Financeiro.id_conta.in_(ids))
            rows = session.exec(query).all()

        hoje = datetime.date.today()
        tem_periodo = bool(self.f_data_inicio or self.f_data_fim)

        if self.fluxo_modo == "Anual":
            totals: dict[str, float] = {}
            for r in rows:
                if r.data and len(r.data) >= 4:
                    ano = r.data[:4]
                    totals[ano] = totals.get(ano, 0.0) + r.valor_sitio
            labels = sorted(totals.keys()) or [str(hoje.year)]
            self.fluxo_labels = labels
            self.fluxo_values = [round(totals.get(l, 0.0), 2) for l in labels]
        else:
            if tem_periodo:
                datas = [r.data for r in rows if r.data]
                start_str = self.f_data_inicio or (min(datas) if datas else hoje.isoformat())
                end_str = self.f_data_fim or (max(datas) if datas else hoje.isoformat())
                start = datetime.date.fromisoformat(start_str[:10])
                end = datetime.date.fromisoformat(end_str[:10])
            else:
                start = datetime.date(hoje.year, 1, 1)
                end = datetime.date(hoje.year, 12, 1)

            keys = _month_range_labels(start, end)
            totals = {k: 0.0 for k in keys}
            for r in rows:
                key = r.data[:7] if r.data else ""
                if key in totals:
                    totals[key] += r.valor_sitio
            self.fluxo_labels = [_fmt_month_label(k) for k in keys]
            self.fluxo_values = [round(totals[k], 2) for k in keys]

        rows_ordenadas = sorted(rows, key=lambda r: r.data, reverse=True)
        self.financeiro_tabela = [
            FinanceiroTabelaRecord(
                id=r.id_financeiro or 0,
                data=r.data,
                conta=r.conta,
                recebedor=r.recebedor,
                valor_sitio=r.valor_sitio,
                modalidade=r.modalidade,
            )
            for r in rows_ordenadas
        ]

    def set_f_data_inicio(self, v: str): self.f_data_inicio = v
    def set_f_data_fim(self, v: str): self.f_data_fim = v
    def set_f_recebedor(self, v: str): self.f_recebedor = v
    def set_f_valor_min(self, v: str): self.f_valor_min = format_money_mask(v) if v else ""
    def set_f_valor_max(self, v: str): self.f_valor_max = format_money_mask(v) if v else ""

    def toggle_f_conta(self, valor: str, checked: bool):
        self.f_contas = _toggle_list(self.f_contas, valor, checked)

    def set_fluxo_modo(self, modo: str):
        self.fluxo_modo = modo
        self._compute_fluxo()

    def aplicar_filtros_fluxo(self):
        self._compute_fluxo()

    def limpar_filtros_fluxo(self):
        self.f_data_inicio = ""
        self.f_data_fim = ""
        self.f_recebedor = ""
        self.f_valor_min = ""
        self.f_valor_max = ""
        self.f_contas = []
        self._compute_fluxo()


# ── UI ──────────────────────────────────────────────────────────────────────

_lbl = {"size": "1", "color": "#475569", "margin_bottom": "3px"}


def _alert_card(title: str, qtd: rx.Var, valor_fmt: rx.Var, icon: str, color: str) -> rx.Component:
    return rx.card(
        rx.hstack(
            rx.icon(icon, size=28, color=color),
            rx.vstack(
                rx.text(title, size="2", color="#475569"),
                rx.hstack(
                    rx.text(qtd, size="6", font_weight="700", color="#1e293b"),
                    rx.text("parcela(s)", size="1", color="#94a3b8"),
                    spacing="1", align="baseline",
                ),
                rx.text(valor_fmt, size="3", font_weight="500", color=color),
                spacing="1", align="start",
            ),
            spacing="4", align="center",
        ),
        background="white", padding="1.25em", width="100%",
    )


def _header_row() -> rx.Component:
    return rx.grid(
        _alert_card(
            "Parcelas sem pagamento lançado",
            DashboardState.qtd_sem_pagamento,
            DashboardState.valor_sem_pagamento_fmt,
            "circle-alert", "#f59e0b",
        ),
        _alert_card(
            "Parcelas Vencidas",
            DashboardState.qtd_vencidas,
            DashboardState.valor_vencidas_fmt,
            "circle-x", "#ef4444",
        ),
        columns="2", spacing="4", width="100%",
    )


def _multi_select(
    label: str,
    opcoes: rx.Var,
    count: rx.Var,
    on_toggle: Callable[[str, bool], object],
    placeholder: str = "Todos",
) -> rx.Component:
    return rx.box(
        rx.text(label, **_lbl),
        rx.popover.root(
            rx.popover.trigger(
                rx.button(
                    rx.hstack(
                        rx.text(
                            rx.cond(count > 0, count.to_string() + " selecionado(s)", placeholder),
                            size="2", color="#1e293b",
                        ),
                        rx.spacer(),
                        rx.icon("chevron-down", size=14),
                        width="100%", align="center",
                    ),
                    variant="surface", color_scheme="gray", width="100%", size="2",
                ),
            ),
            rx.popover.content(
                rx.vstack(
                    rx.foreach(
                        opcoes,
                        lambda o: rx.checkbox(
                            o.valor,
                            checked=o.marcado,
                            on_change=lambda checked: on_toggle(o.valor, checked),
                            size="2",
                        ),
                    ),
                    spacing="2", max_height="220px", overflow_y="auto", padding="0.25em",
                ),
                width="220px",
            ),
        ),
        width="100%",
    )


def _filtros_contabil() -> rx.Component:
    S = DashboardState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Filtros", size="2", font_weight="600", color="#1e293b"),
                spacing="2", align="center",
            ),
            rx.grid(
                rx.box(
                    rx.text("Data inicial", **_lbl),
                    rx.input(type="date", value=S.c_data_inicio, on_change=S.set_c_data_inicio, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Data final", **_lbl),
                    rx.input(type="date", value=S.c_data_fim, on_change=S.set_c_data_fim, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Nº Nota", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=S.c_num_nota, on_change=S.set_c_num_nota,
                        on_key_down=lambda k: rx.cond(k == "Enter", S.aplicar_filtros_contabil(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                _multi_select("Fornecedor", S.fornecedor_opcoes_marcadas, S.c_fornecedores.length(), S.toggle_c_fornecedor),
                rx.box(
                    rx.text("Responsável", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=S.c_responsavel, on_change=S.set_c_responsavel,
                        on_key_down=lambda k: rx.cond(k == "Enter", S.aplicar_filtros_contabil(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                _multi_select("Forma de Pagamento", S.formas_opcoes_marcadas, S.c_formas.length(), S.toggle_c_forma),
                _multi_select("Tipo de Pagamento", S.tipos_opcoes_marcadas, S.c_tipos.length(), S.toggle_c_tipo),
                _multi_select("Status", S.status_opcoes_marcadas, S.c_status.length(), S.toggle_c_status),
                _multi_select("Reembolsado", S.reembolsado_opcoes_marcadas, S.c_reembolsado.length(), S.toggle_c_reembolsado),
                rx.box(
                    rx.text("Valor mínimo (R$)", **_lbl),
                    rx.input(placeholder="0,00", value=S.c_valor_min, on_change=S.set_c_valor_min, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor máximo (R$)", **_lbl),
                    rx.input(placeholder="0,00", value=S.c_valor_max, on_change=S.set_c_valor_max, width="100%", size="2"),
                    width="100%",
                ),
                columns="11", spacing="2", width="100%",
            ),
            rx.grid(
                _multi_select("Natureza", S.natureza_opcoes_marcadas, S.c_natureza.length(), S.toggle_c_natureza),
                _multi_select("Categoria", S.categoria_opcoes_marcadas, S.c_categoria.length(), S.toggle_c_categoria),
                _multi_select("Aplicação", S.aplicacao_opcoes_marcadas, S.c_aplicacao.length(), S.toggle_c_aplicacao),
                _multi_select("Chave de Rateio", S.local_ativo_opcoes_marcadas, S.c_local_ativo.length(), S.toggle_c_local_ativo),
                columns="4", spacing="2", width="100%",
            ),
            rx.hstack(
                rx.button(
                    rx.icon("search", size=14), "Filtrar",
                    on_click=S.aplicar_filtros_contabil, color_scheme="blue", size="2",
                ),
                rx.button(
                    rx.icon("x", size=14), "Limpar Filtros",
                    on_click=S.limpar_filtros_contabil, variant="soft", color_scheme="gray", size="2",
                ),
                spacing="2", width="100%",
            ),
            spacing="3", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
    )


def _filtros_fluxo() -> rx.Component:
    S = DashboardState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Filtros", size="2", font_weight="600", color="#1e293b"),
                spacing="2", align="center",
            ),
            rx.grid(
                rx.box(
                    rx.text("Data inicial", **_lbl),
                    rx.input(type="date", value=S.f_data_inicio, on_change=S.set_f_data_inicio, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Data final", **_lbl),
                    rx.input(type="date", value=S.f_data_fim, on_change=S.set_f_data_fim, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Recebedor", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=S.f_recebedor, on_change=S.set_f_recebedor,
                        on_key_down=lambda k: rx.cond(k == "Enter", S.aplicar_filtros_fluxo(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor mínimo (R$)", **_lbl),
                    rx.input(placeholder="0,00", value=S.f_valor_min, on_change=S.set_f_valor_min, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor máximo (R$)", **_lbl),
                    rx.input(placeholder="0,00", value=S.f_valor_max, on_change=S.set_f_valor_max, width="100%", size="2"),
                    width="100%",
                ),
                _multi_select("Conta", S.contas_opcoes_marcadas, S.f_contas.length(), S.toggle_f_conta),
                columns="6", spacing="3", width="100%",
            ),
            rx.hstack(
                rx.button(
                    rx.icon("search", size=14), "Filtrar",
                    on_click=S.aplicar_filtros_fluxo, color_scheme="blue", size="2",
                ),
                rx.button(
                    rx.icon("x", size=14), "Limpar Filtros",
                    on_click=S.limpar_filtros_fluxo, variant="soft", color_scheme="gray", size="2",
                ),
                spacing="2", width="100%",
            ),
            spacing="3", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
    )


def _pie_card(title: str, fig: rx.Var) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.text(title, size="2", font_weight="600", color="#475569"),
            rx.plotly(data=fig, height="100%", width="100%", use_resize_observer=True),
            spacing="2", width="100%", height="100%",
        ),
        background="white", padding="1em", width="100%", height="320px",
    )


def _nota_tabela_row(rec: NotaTabelaRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(rec.data, size="2", white_space="nowrap")),
        rx.table.cell(rx.text(rec.num_nota, size="2", white_space="nowrap")),
        rx.table.cell(rx.text(rec.fornecedor, size="2")),
        rx.table.cell(rx.text(f"R$ {rec.valor_total:.2f}", size="2", font_weight="500")),
        rx.table.cell(rx.text(rec.forma_pagamento, size="2", white_space="nowrap")),
        rx.table.cell(_status_badge(rec.status)),
        rx.table.cell(_bool_badge(rec.reembolsado, "Sim", "Não")),
    )


def _notas_tabela_card() -> rx.Component:
    S = DashboardState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text("Notas Filtradas", size="3", font_weight="600", color="#1e293b"),
                rx.badge(S.notas_tabela.length().to_string() + " nota(s)", variant="soft", color_scheme="blue"),
                spacing="2", align="center",
            ),
            rx.table.root(
                rx.table.header(
                    rx.table.row(
                        rx.table.column_header_cell("Data", color="#334155"),
                        rx.table.column_header_cell("Nº Nota", color="#334155"),
                        rx.table.column_header_cell("Fornecedor", color="#334155"),
                        rx.table.column_header_cell("Valor Total", color="#334155"),
                        rx.table.column_header_cell("Forma de Pagamento", color="#334155"),
                        rx.table.column_header_cell("Status", color="#334155"),
                        rx.table.column_header_cell("Reembolsado", color="#334155"),
                    )
                ),
                rx.table.body(rx.foreach(S.notas_tabela, _nota_tabela_row)),
                variant="surface", width="100%",
            ),
            spacing="3", width="100%", max_height="480px", overflow_y="auto",
        ),
        background="white", padding="1em 1.25em", width="100%",
    )


def _financeiro_tabela_row(rec: FinanceiroTabelaRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(rec.data, size="2", white_space="nowrap")),
        rx.table.cell(rx.text(rec.conta, size="2")),
        rx.table.cell(rx.text(rec.recebedor, size="2")),
        rx.table.cell(rx.text(f"R$ {rec.valor_sitio:.2f}", size="2", font_weight="500")),
        rx.table.cell(rx.badge(rec.modalidade, variant="soft", size="1")),
    )


def _financeiro_tabela_card() -> rx.Component:
    S = DashboardState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text("Pagamentos Filtrados", size="3", font_weight="600", color="#1e293b"),
                rx.badge(S.financeiro_tabela.length().to_string() + " pagamento(s)", variant="soft", color_scheme="blue"),
                spacing="2", align="center",
            ),
            rx.table.root(
                rx.table.header(
                    rx.table.row(
                        rx.table.column_header_cell("Data", color="#334155"),
                        rx.table.column_header_cell("Conta", color="#334155"),
                        rx.table.column_header_cell("Recebedor", color="#334155"),
                        rx.table.column_header_cell("Valor (Sítio)", color="#334155"),
                        rx.table.column_header_cell("Modalidade", color="#334155"),
                    )
                ),
                rx.table.body(rx.foreach(S.financeiro_tabela, _financeiro_tabela_row)),
                variant="surface", width="100%",
            ),
            spacing="3", width="100%", max_height="480px", overflow_y="auto",
        ),
        background="white", padding="1em 1.25em", width="100%",
    )


def _contabil_tab() -> rx.Component:
    S = DashboardState
    return rx.vstack(
        _filtros_contabil(),
        rx.text("Gastos por Classificação", size="3", font_weight="600", color="#1e293b"),
        rx.grid(
            _pie_card("Natureza", S.fig_natureza),
            _pie_card("Categoria", S.fig_categoria),
            _pie_card("Aplicação", S.fig_aplicacao),
            _pie_card("Chave de Rateio", S.fig_local_ativo),
            columns="2", spacing="4", width="100%",
        ),
        rx.card(
            rx.vstack(
                rx.text("Quitamento", size="2", font_weight="600", color="#475569"),
                rx.plotly(data=S.fig_quitado_valores, height="100%", width="100%", use_resize_observer=True),
                spacing="2", width="100%", height="100%",
            ),
            background="white", padding="1em", width="100%", height="380px",
        ),
        _notas_tabela_card(),
        spacing="4", width="100%",
    )


def _modo_toggle() -> rx.Component:
    S = DashboardState
    return rx.hstack(
        rx.button(
            "Mensal", size="2",
            variant=rx.cond(S.fluxo_modo == "Mensal", "solid", "soft"),
            color_scheme="blue",
            on_click=lambda: S.set_fluxo_modo("Mensal"),
        ),
        rx.button(
            "Anual", size="2",
            variant=rx.cond(S.fluxo_modo == "Anual", "solid", "soft"),
            color_scheme="blue",
            on_click=lambda: S.set_fluxo_modo("Anual"),
        ),
        spacing="2",
    )


def _fluxo_tab() -> rx.Component:
    S = DashboardState
    return rx.vstack(
        _filtros_fluxo(),
        rx.hstack(
            rx.text("Total de Pagamentos por Período", size="3", font_weight="600", color="#1e293b"),
            rx.spacer(),
            _modo_toggle(),
            width="100%", align="center",
        ),
        rx.card(
            rx.plotly(data=S.fig_fluxo, height="100%", width="100%", use_resize_observer=True),
            background="white", padding="1em", width="100%", height="420px",
        ),
        _financeiro_tabela_card(),
        spacing="4", width="100%",
    )


def dashboard_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            _header_row(),
            rx.tabs.root(
                rx.tabs.list(
                    rx.tabs.trigger(
                        rx.hstack(rx.icon("file-text", size=14), rx.text("Contábil"), spacing="1"),
                        value="contabil",
                    ),
                    rx.tabs.trigger(
                        rx.hstack(rx.icon("credit-card", size=14), rx.text("Fluxo de Caixa"), spacing="1"),
                        value="fluxo",
                    ),
                ),
                rx.tabs.content(_contabil_tab(), value="contabil", padding_top="1em"),
                rx.tabs.content(_fluxo_tab(), value="fluxo", padding_top="1em"),
                default_value="contabil",
                width="100%",
            ),
            spacing="4", width="100%",
        ),
        title="Dashboard",
    )
