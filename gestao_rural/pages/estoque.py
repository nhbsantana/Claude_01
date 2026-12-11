"""Estoque e Vendas: saldos por local, entradas manuais, transferências entre locais e vendas.

As entradas geradas pelos lotes de beneficiamento (página Colheita) chegam no local do
secador; as transferências levam o café para os armazéns.
"""

import datetime
from typing import Dict, List, Tuple

import plotly.graph_objects as go
from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import (
    Producao, Venda, Conta, Receita, ClassificacaoOpcoes, Cultura, LocalEstoque, Lote, Safra,
    Transferencia,
)
from gestao_rural.estoque_calc import (
    ChaveEstoque, carregar_movimentos, composicao_por_safra, eventos_ordenados, saldos_por_local,
    saldos_que_ficariam_negativos,
)
from gestao_rural.components.layout import page_layout
from gestao_rural.components.confirmar import botao_aviso, botao_excluir
from gestao_rural.money_mask import format_money_mask, money_str_to_float, float_to_money_mask
from gestao_rural.cotacoes import cotacao_para, FONTE_LABEL
from gestao_rural.pages.dashboard import CHART_COLORS


def _fmt(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_qtd(v: float) -> str:
    """Quantidade com até 3 casas decimais, no formato brasileiro (1.234,5)."""
    s = f"{v:,.3f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_data_mov(data: str) -> str:
    """"2026-07-15" -> "15/07/2026"; "2026-07" -> "07/2026"."""
    try:
        if len(data or "") == 10:
            return datetime.date.fromisoformat(data).strftime("%d/%m/%Y")
        if len(data or "") == 7:
            return f"{data[5:7]}/{data[:4]}"
    except ValueError:
        pass
    return data or ""


def _safe_float(s: str) -> float:
    try:
        return float((s or "0").replace(",", "."))
    except ValueError:
        return 0.0


# ── Pydantic models ────────────────────────────────────────────────────────────

class MovimentoRecord(BaseModel):
    """Linha do extrato: uma entrada de produção ou uma venda."""
    tipo: str = ""  # "producao" | "venda" | "transferencia"
    id: int = 0
    seq: int = 0  # posição na ordem cronológica (desempate e ordenação por data)
    data: str = ""
    data_ord: str = ""  # YYYY-MM-DD; produção (mensal) conta como dia 01
    produto: str = ""
    unidade: str = ""
    quantidade: float = 0.0  # positiva na produção, negativa na venda
    quantidade_fmt: str = ""
    saldo_apos: float = 0.0  # saldo do produto/unidade (todos os locais) após esta movimentação
    saldo_apos_fmt: str = ""
    saldo_local: float = 0.0  # saldo do produto/unidade no local após esta movimentação
    saldo_local_fmt: str = ""
    valor_liquido: float = 0.0
    valor_liquido_fmt: str = ""
    conta_destino: str = ""
    id_conta: int = 0
    id_local: int = 0
    local_estoque: str = ""
    nota_fiscal: str = ""
    observacao: str = ""
    lote: str = ""  # "Lote 12" quando a entrada foi gerada por um lote de beneficiamento
    saldo_local_neg: bool = False
    safras_fmt: str = ""  # safras de origem da movimentação (cálculo automático)


class ResumoProdutoRecord(BaseModel):
    produto: str = ""
    unidade: str = ""
    quantidade_fmt: str = ""
    cotacao_fmt: str = ""
    valor_fmt: str = ""
    tem_cotacao: bool = False
    locais_fmt: str = ""  # quebra do saldo por local, ex: "Armazém: 100 · Galpão: 30"


class LocalOpcao(BaseModel):
    id: int = 0
    nome: str = ""
    tipo: str = ""


class EstoqueOpcao(BaseModel):
    """Saldo disponível de um produto/unidade em um local (opção do formulário de venda)."""
    id_local: int = 0
    local_nome: str = ""
    produto: str = ""
    unidade: str = ""
    saldo: float = 0.0
    saldo_fmt: str = ""
    safras_fmt: str = ""


class ComposicaoRecord(BaseModel):
    """Linha do quadro "Composição do estoque" (visões Total / Por safra / Por local)."""
    titulo: str = ""
    detalhe: str = ""
    quantidade_fmt: str = ""
    participacao_fmt: str = ""
    composicao_fmt: str = ""


VISOES_ESTOQUE = ["Total", "Por safra", "Por local"]
TODOS_LOCAIS = "Todos os locais"
TODOS_PRODUTOS = "Todos os produtos"
TODAS_SAFRAS = "Todas as safras"
SEM_SAFRA = "Sem safra"


class ContaOpcao(BaseModel):
    id: int = 0
    nome: str = ""
    banco: str = ""
    numero_conta: str = ""


SEM_LOCAL = "Sem local"

def _estoque_label(e: EstoqueOpcao) -> str:
    return f"{e.local_nome} — {e.produto} — saldo {_fmt_qtd(e.saldo)} {e.unidade}"


def _make_saldo_fig(pontos: List[dict]) -> go.Figure:
    """Gráfico em degraus do saldo de cada produto/unidade ao longo do tempo."""
    fig = go.Figure()
    series: Dict[str, List[dict]] = {}
    for p in pontos:
        series.setdefault(p["serie"], []).append(p)
    for i, (nome, pts) in enumerate(series.items()):
        fig.add_trace(go.Scatter(
            x=[p["x"] for p in pts],
            y=[p["y"] for p in pts],
            customdata=[p["texto"] for p in pts],
            name=nome,
            mode="lines+markers",
            line=dict(shape="hv", width=2, color=CHART_COLORS[i % len(CHART_COLORS)]),
            marker=dict(size=6),
            hovertemplate="<b>%{fullData.name}</b><br>%{x|%d/%m/%Y}<br>%{customdata}<extra></extra>",
        ))
    fig.update_layout(
        autosize=True,
        height=320,
        margin=dict(t=20, b=40, l=50, r=20),
        paper_bgcolor="white",
        plot_bgcolor="white",
        yaxis=dict(showgrid=True, gridcolor="rgba(0,0,0,0.06)", tickfont=dict(size=9, color="#94a3b8"),
                   rangemode="tozero"),
        xaxis=dict(type="date", tickfont=dict(size=10, color="#475569")),
        legend=dict(font=dict(size=10), orientation="h", y=-0.2),
        hovermode="closest",
    )
    return fig


TIPO_OPCOES = ["Todos", "Entrada", "Transferência", "Venda"]


# ── State ──────────────────────────────────────────────────────────────────────

class EstoqueState(AuthState):
    # ── Extrato (produções + vendas) ─────────────────────────────────────────
    movimentos: List[MovimentoRecord] = []
    grafico_pontos: List[dict] = []
    opcoes_produto: List[str] = []
    opcoes_unidade: List[str] = []

    dialog_open: bool = False
    editing_id: int = 0

    f_data: str = ""
    f_produto: str = ""
    f_quantidade: str = "1"
    f_unidade: str = ""
    f_id_local: int = 0
    f_local_display: str = ""
    f_nota_fiscal: str = ""
    f_observacao: str = ""
    f_error: str = ""
    page_error: str = ""

    locais: List[LocalOpcao] = []

    # Dialog inline de novo local (dentro do form da produção)
    nl_open: bool = False
    nl_nome: str = ""
    nl_tipo: str = "Próprio"
    nl_error: str = ""

    filtro_data_inicio: str = ""
    filtro_data_fim: str = ""
    filtro_produto: str = ""
    filtro_tipo: str = "Todos"
    filtro_id_conta: int = 0
    filtro_conta_display: str = ""
    filtro_nota_fiscal: str = ""
    filtro_id_local: int = 0
    filtro_local_display: str = "Todos os locais"

    resumo_estoque: List[ResumoProdutoRecord] = []
    visao_estoque: str = "Total"
    filtro_safra: str = "Todas as safras"
    opcoes_produto_filtro: List[str] = []
    opcoes_safra_filtro: List[str] = []
    composicao: List[ComposicaoRecord] = []
    opcoes_safra_manual: List[str] = []  # "Café arábica · 2025/26"
    f_safra: str = ""
    valor_total_estoque_fmt: str = ""

    mov_sort_col: str = "data"
    mov_sort_asc: bool = False
    show_all: bool = False

    # ── Transferência ────────────────────────────────────────────────────────
    t_dialog_open: bool = False
    editing_transf_id: int = 0
    t_estoque_display: str = ""
    t_id_origem: int = 0
    t_produto: str = ""
    t_unidade: str = ""
    t_destino_display: str = ""
    t_data: str = ""
    t_quantidade: str = ""
    t_observacao: str = ""
    t_error: str = ""
    aguardando: List[EstoqueOpcao] = []  # saldos parados em secadores

    # ── Venda ────────────────────────────────────────────────────────────────
    todas_contas: List[ContaOpcao] = []
    estoque_disponivel: List[EstoqueOpcao] = []

    venda_dialog_open: bool = False
    editing_venda_id: int = 0

    v_estoque_display: str = ""
    v_id_local: int = 0
    v_produto: str = ""
    v_unidade: str = ""
    v_error: str = ""
    v_data: str = ""
    v_quantidade: str = "0"
    v_cotacao: str = "0,00"
    v_frete: str = "0,00"
    v_impostos: str = "0,00"
    v_taxa_armazenagem: str = "0,00"
    v_id_conta_destino: int = 0
    v_conta_display: str = ""
    v_nota_fiscal: str = ""
    v_observacao: str = ""

    # Dialog inline de nova conta (dentro do form da venda)
    v_new_conta_open: bool = False
    nc_nome: str = ""
    nc_banco: str = ""
    nc_agencia: str = ""
    nc_numero_conta: str = ""
    nc_observacao: str = ""
    nc_error: str = ""

    # ── Vars computadas ──────────────────────────────────────────────────────

    @rx.var
    def conta_display_opcoes(self) -> List[str]:
        return [f"{c.nome} — {c.banco} — {c.numero_conta}" for c in self.todas_contas]

    @rx.var
    def conta_filtro_opcoes(self) -> List[str]:
        return ["Todas as contas", *self.conta_display_opcoes]

    @rx.var
    def estoque_display_opcoes(self) -> List[str]:
        return [_estoque_label(e) for e in self.estoque_disponivel]

    @rx.var
    def local_display_opcoes(self) -> List[str]:
        return [loc.nome for loc in self.locais]

    @rx.var
    def filtro_produto_display(self) -> str:
        return self.filtro_produto or TODOS_PRODUTOS

    @rx.var
    def local_filtro_opcoes(self) -> List[str]:
        return ["Todos os locais", *self.local_display_opcoes]

    @rx.var
    def v_aviso_saldo(self) -> str:
        op = next((e for e in self.estoque_disponivel
                   if (e.id_local, e.produto, e.unidade) == (self.v_id_local, self.v_produto, self.v_unidade)),
                  None)
        if not op:
            return ""
        qtd = _safe_float(self.v_quantidade)
        if qtd <= op.saldo + 1e-9:
            return ""
        return (f"Venda maior que o saldo do local ({_fmt_qtd(op.saldo)} {op.unidade}). Ela será "
                f"registrada como venda adiantada: o saldo de {op.local_nome} ficará negativo "
                f"({_fmt_qtd(op.saldo - qtd)} {op.unidade}) até a entrada do café.")

    @rx.var
    def v_valor_bruto(self) -> float:
        return round(_safe_float(self.v_quantidade) * money_str_to_float(self.v_cotacao), 2)

    @rx.var
    def v_valor_liquido(self) -> float:
        custos = (
            money_str_to_float(self.v_frete)
            + money_str_to_float(self.v_impostos)
            + money_str_to_float(self.v_taxa_armazenagem)
        )
        return round(self.v_valor_bruto - custos, 2)

    @rx.var
    def v_valor_bruto_fmt(self) -> str:
        return _fmt(self.v_valor_bruto)

    @rx.var
    def v_valor_liquido_fmt(self) -> str:
        return _fmt(self.v_valor_liquido)

    @rx.var
    def fig_saldo(self) -> go.Figure:
        return _make_saldo_fig(self.grafico_pontos)

    # ── Carregamento ─────────────────────────────────────────────────────────

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self.page_error = ""
        self._load_opcoes()
        self._load_contas()
        self._load_locais()
        self._load_movimentos()

    def _load_opcoes(self):
        with rx.session() as session:
            produtos = session.exec(
                select(ClassificacaoOpcoes).where(ClassificacaoOpcoes.campo == "produto_producao")
            ).all()
            self.opcoes_produto = [o.valor for o in produtos]
            unidades = session.exec(
                select(ClassificacaoOpcoes).where(ClassificacaoOpcoes.campo == "unidade_producao")
            ).all()
            self.opcoes_unidade = [o.valor for o in unidades]

    def _load_contas(self):
        with rx.session() as session:
            rows = session.exec(select(Conta).order_by(Conta.nome)).all()
        self.todas_contas = [
            ContaOpcao(id=c.id_conta or 0, nome=c.nome, banco=c.banco, numero_conta=c.numero_conta)
            for c in rows
        ]

    def _load_locais(self):
        with rx.session() as session:
            rows = session.exec(select(LocalEstoque).order_by(LocalEstoque.nome)).all()
        self.locais = [LocalOpcao(id=r.id_local or 0, nome=r.nome, tipo=r.tipo) for r in rows]

    def _nomes_locais(self) -> Dict[int, str]:
        nomes = {loc.id: loc.nome for loc in self.locais}
        nomes[0] = SEM_LOCAL
        return nomes

    def _load_estoque_disponivel(self, ignorar_venda_id: int = 0, ignorar_transferencia_id: int = 0,
                                 para_venda: bool = False):
        """Opções de origem: um item por (local, produto, unidade).

        Transferência: só o que tem saldo > 0. Venda: todos os locais com cada produto já
        produzido, mesmo sem saldo, pois a venda pode ser adiantada (saldo fica negativo até
        o café chegar).
        """
        with rx.session() as session:
            producoes, vendas, transf = carregar_movimentos(session)
        saldos = saldos_por_local(producoes, vendas, transf, ignorar_venda_id=ignorar_venda_id,
                                  ignorar_transferencia_id=ignorar_transferencia_id)
        nomes = self._nomes_locais()
        chaves = {k for k, q in saldos.items() if q > 0}
        if para_venda:
            produtos = {(p.produto, p.unidade) for p in producoes}
            chaves |= {(loc.id, prod, un) for loc in self.locais for prod, un in produtos}
            chaves |= {k for k in saldos if k[0]}
        opcoes = [
            EstoqueOpcao(id_local=id_local, local_nome=nomes.get(id_local, SEM_LOCAL),
                         produto=produto, unidade=unidade, saldo=saldos.get((id_local, produto, unidade), 0.0))
            for (id_local, produto, unidade) in chaves
        ]
        self.estoque_disponivel = sorted(opcoes, key=lambda e: (e.local_nome, e.produto, e.unidade))

    def _filtro_safra_id(self, safras: Dict[int, Safra]):
        """None = todas as safras; 0 = sem safra; id da safra selecionada."""
        if self.filtro_safra in ("", TODAS_SAFRAS):
            return None
        if self.filtro_safra == SEM_SAFRA:
            return 0
        for sid, sf in safras.items():
            if self.filtro_safra in (sf.nome, f"{sf.cultura} · {sf.nome}"):
                return sid
        return None

    def _montar_opcoes_filtro(self, producoes, safras: Dict[int, Safra]):
        produtos = sorted({p.produto for p in producoes if p.produto})
        self.opcoes_produto_filtro = [TODOS_PRODUTOS, *produtos]
        if self.filtro_produto and self.filtro_produto not in produtos:
            self.filtro_produto = ""
        usadas = {p.id_safra or 0 for p in producoes
                  if not self.filtro_produto or p.produto == self.filtro_produto}
        ids = sorted((i for i in usadas if i in safras), key=lambda i: safras[i].inicio, reverse=True)
        if self.filtro_produto:
            labels = [safras[i].nome for i in ids]
        else:
            labels = [f"{safras[i].cultura} · {safras[i].nome}" for i in ids]
        if 0 in usadas:
            labels.append(SEM_SAFRA)
        self.opcoes_safra_filtro = [TODAS_SAFRAS, *dict.fromkeys(labels)]
        if self.filtro_safra not in self.opcoes_safra_filtro:
            # Ao trocar o produto, mantém a mesma safra se ela existir no novo formato do rótulo
            nome = self.filtro_safra.split(" · ")[-1]
            self.filtro_safra = next((l for l in self.opcoes_safra_filtro
                                      if l.split(" · ")[-1] == nome), TODAS_SAFRAS)

    def _load_movimentos(self):
        """Monta o extrato cronológico, os saldos, o gráfico e os quadros da página.

        Os filtros do topo (local, produto, safra) definem o "escopo": cada movimentação conta
        apenas a parte que pertence a ele (a safra de cada parte vem do cálculo automático,
        em que a safra mais antiga sai primeiro). Os saldos são sempre calculados sobre o
        histórico completo e só depois os filtros de período/tipo/conta/nota são aplicados.
        """
        with rx.session() as session:
            producoes, vendas, transferencias = carregar_movimentos(session)
            numeros_lote = {l.id_lote: l.numero for l in session.exec(select(Lote)).all()}
            safras = {s.id_safra: s for s in session.exec(select(Safra)).all()}
        nomes = self._nomes_locais()
        self._montar_opcoes_filtro(producoes, safras)
        comp, alocacoes = composicao_por_safra(
            producoes, vendas, transferencias, {k: v.inicio for k, v in safras.items()})

        fl = self.filtro_id_local
        fs = self._filtro_safra_id(safras)
        fp = self.filtro_produto

        saldos: Dict[Tuple[str, str], float] = {}  # saldo no escopo por produto/unidade
        saldos_local: Dict[ChaveEstoque, float] = {}
        todos: List[MovimentoRecord] = []
        for seq, (data_ord, _, rec_id, tipo, r) in enumerate(
                eventos_ordenados(producoes, vendas, transferencias)):
            if fp and r.produto != fp:
                continue
            partes = [(sid, q) for sid, q in alocacoes.get((tipo, rec_id), [])
                      if fs is None or sid == fs]
            q = round(sum(x for _, x in partes), 3)
            if q <= 1e-9:
                continue
            if tipo == "producao":
                deltas = {r.id_local or 0: q}
            elif tipo == "venda":
                deltas = {r.id_local or 0: -q}
            else:
                deltas = {r.id_origem or 0: -q, r.id_destino or 0: q}
            if fl and fl not in deltas:
                continue
            key = (r.produto, r.unidade)
            for l, dq in deltas.items():
                kl = (l, r.produto, r.unidade)
                saldos_local[kl] = round(saldos_local.get(kl, 0.0) + dq, 3)
            mov = deltas[fl] if fl else sum(deltas.values())
            saldos[key] = round(saldos.get(key, 0.0) + mov, 3)

            valor_liquido, valor_liquido_fmt, conta, id_conta, lote = 0.0, "", "", 0, ""
            if tipo == "transferencia":
                o, d = r.id_origem or 0, r.id_destino or 0
                ko, kd = (o, r.produto, r.unidade), (d, r.produto, r.unidade)
                id_local = d
                local_fmt = f"{nomes.get(o, r.origem or SEM_LOCAL)} → {nomes.get(d, r.destino or SEM_LOCAL)}"
                if fl:
                    qtd_fmt = f"{'+' if mov > 0 else '−'}{_fmt_qtd(q)} {r.unidade}"
                else:
                    qtd_fmt = f"⇄ {_fmt_qtd(q)} {r.unidade}"
                saldo_local = saldos_local[kd]
                saldo_local_fmt = (f"{nomes.get(o, SEM_LOCAL)}: {_fmt_qtd(saldos_local[ko])} · "
                                   f"{nomes.get(d, SEM_LOCAL)}: {_fmt_qtd(saldos_local[kd])}")
                saldo_local_neg = saldos_local[ko] < 0 or saldos_local[kd] < 0
            else:
                id_local = r.id_local or 0
                if tipo == "producao":
                    if r.id_lote:
                        lote = f"Lote {numeros_lote.get(r.id_lote) or r.id_lote}"
                else:
                    valor = r.valor_liquido * (q / r.quantidade if r.quantidade else 1)
                    valor_liquido = round(valor, 2)
                    valor_liquido_fmt = _fmt(valor_liquido)
                    conta = r.conta_destino
                    id_conta = r.id_conta_destino or 0
                qtd_fmt = f"{'+' if mov >= 0 else '−'}{_fmt_qtd(q)} {r.unidade}"
                local_fmt = nomes.get(id_local, r.local_estoque or SEM_LOCAL)
                saldo_local = saldos_local[(id_local, r.produto, r.unidade)]
                saldo_local_fmt = f"{_fmt_qtd(saldo_local)} {r.unidade}"
                saldo_local_neg = saldo_local < 0
            todos.append(MovimentoRecord(
                tipo=tipo,
                id=rec_id,
                seq=seq,
                data=_fmt_data_mov(r.data),
                data_ord=data_ord,
                produto=r.produto,
                unidade=r.unidade,
                quantidade=mov,
                quantidade_fmt=qtd_fmt,
                saldo_apos=saldos[key],
                saldo_apos_fmt=f"{_fmt_qtd(saldos[key])} {r.unidade}",
                saldo_local=saldo_local,
                saldo_local_fmt=saldo_local_fmt,
                saldo_local_neg=saldo_local_neg,
                valor_liquido=valor_liquido,
                valor_liquido_fmt=valor_liquido_fmt,
                conta_destino=conta,
                id_conta=id_conta,
                id_local=id_local,
                local_estoque=local_fmt,
                nota_fiscal=getattr(r, "nota_fiscal", "") or "",
                observacao=r.observacao,
                lote=lote,
                safras_fmt=self._fmt_alocacao(partes, safras),
            ))

        def no_periodo(m: MovimentoRecord) -> bool:
            mes = m.data_ord[:7]
            if self.filtro_data_inicio and mes < self.filtro_data_inicio:
                return False
            return not (self.filtro_data_fim and mes > self.filtro_data_fim)

        visiveis = [m for m in todos if no_periodo(m)]

        # Gráfico: evolução do saldo no escopo (transferências só contam com um local escolhido)
        self.grafico_pontos = [
            {
                "serie": f"{m.produto} ({m.unidade})",
                "x": m.data_ord,
                "y": m.saldo_apos,
                "texto": f"{m.quantidade_fmt} → saldo {m.saldo_apos_fmt}",
            }
            for m in visiveis if fl or m.tipo != "transferencia"
        ]

        tipo_filtro = {"Entrada": "producao", "Transferência": "transferencia", "Venda": "venda"}
        if self.filtro_tipo in tipo_filtro:
            visiveis = [m for m in visiveis if m.tipo == tipo_filtro[self.filtro_tipo]]
        nf = self.filtro_nota_fiscal.strip().lower()
        if nf:
            visiveis = [m for m in visiveis if nf in m.nota_fiscal.lower()]
        if self.filtro_id_conta:
            visiveis = [m for m in visiveis if m.tipo == "venda" and m.id_conta == self.filtro_id_conta]

        self.movimentos = visiveis
        self._apply_sort()

        # Saldos finais no escopo, por (local, produto, unidade) e safra
        escopo: Dict[ChaveEstoque, Dict[int, float]] = {}
        for k, pilha in comp.items():
            if (fl and k[0] != fl) or (fp and k[1] != fp):
                continue
            pl = {sid: q for sid, q in pilha.items() if fs is None or sid == fs}
            if pl:
                escopo[k] = pl
        self._load_resumo_estoque(escopo, safras)

    @staticmethod
    def _nome_safra(sid: int, safras: Dict[int, Safra]) -> str:
        return safras[sid].nome if sid in safras else SEM_SAFRA

    @staticmethod
    def _ordenar_safras(ids, safras: Dict[int, Safra]) -> list:
        return sorted(ids, key=lambda i: (safras[i].inicio if i in safras else "", i))

    def _fmt_alocacao(self, alocacao, safras: Dict[int, Safra]) -> str:
        """"Safra 2024/25" ou "2024/25: 3 · 2025/26: 2" (omitido se não houver safra alguma)."""
        partes: Dict[int, float] = {}
        for sid, q in alocacao:
            partes[sid] = partes.get(sid, 0.0) + q
        if not partes or set(partes) == {0}:
            return ""
        ids = self._ordenar_safras(partes, safras)
        if len(ids) == 1:
            return f"Safra {self._nome_safra(ids[0], safras)}"
        return " · ".join(f"{self._nome_safra(i, safras)}: {_fmt_qtd(partes[i])}" for i in ids)

    def _fmt_safras_saldo(self, pilha: Dict[int, float], safras: Dict[int, Safra]) -> str:
        ids = self._ordenar_safras([i for i, q in pilha.items() if q > 0], safras)
        return " · ".join(f"{self._nome_safra(i, safras)}: {_fmt_qtd(pilha[i])}" for i in ids)

    def set_visao_estoque(self, v: str | list[str]):
        if isinstance(v, list):
            v = v[0] if v else ""
        self.visao_estoque = v if v in VISOES_ESTOQUE else "Total"
        self._load_movimentos()

    def _load_resumo_estoque(self, comp: Dict[ChaveEstoque, Dict[int, float]],
                             safras: Dict[int, Safra]):
        nomes = self._nomes_locais()
        saldos = {k: round(sum(p.values()), 3) for k, p in comp.items()}
        por_produto: Dict[Tuple[str, str], float] = {}
        por_local: Dict[Tuple[str, str], List[Tuple[str, float]]] = {}
        for (id_local, produto, unidade), saldo in saldos.items():
            if saldo == 0:
                continue
            key = (produto, unidade)
            por_produto[key] = por_produto.get(key, 0.0) + saldo
            por_local.setdefault(key, []).append((nomes.get(id_local, SEM_LOCAL), saldo))

        secadores = {l.id for l in self.locais if l.tipo == "Secador"}
        self.aguardando = sorted(
            (EstoqueOpcao(id_local=k[0], local_nome=nomes.get(k[0], SEM_LOCAL), produto=k[1],
                          unidade=k[2], saldo=q, saldo_fmt=f"{_fmt_qtd(q)} {k[2]}",
                          safras_fmt=self._fmt_safras_saldo(comp.get(k, {}), safras))
             for k, q in saldos.items()
             if k[0] in secadores and q > 0),
            key=lambda e: (e.local_nome, e.produto),
        )

        resumo = []
        valor_total = 0.0
        for (produto, unidade), qtd in sorted(por_produto.items()):
            qtd = round(qtd, 3)
            if qtd <= 0:
                continue
            locais_fmt = " · ".join(f"{nome}: {_fmt_qtd(q)}" for nome, q in sorted(por_local[(produto, unidade)]))
            cot = cotacao_para(produto, unidade)
            if cot:
                valor = qtd * cot["valor"]
                valor_total += valor
                resumo.append(ResumoProdutoRecord(
                    produto=produto, unidade=unidade,
                    quantidade_fmt=f"{_fmt_qtd(qtd)} {unidade}",
                    cotacao_fmt=f"R$ {cot['valor_fmt']}",
                    valor_fmt=_fmt(valor),
                    tem_cotacao=True,
                    locais_fmt=locais_fmt,
                ))
            else:
                resumo.append(ResumoProdutoRecord(
                    produto=produto, unidade=unidade,
                    quantidade_fmt=f"{_fmt_qtd(qtd)} {unidade}",
                    cotacao_fmt="Sem cotação",
                    valor_fmt="—",
                    tem_cotacao=False,
                    locais_fmt=locais_fmt,
                ))
        self.resumo_estoque = resumo
        self.valor_total_estoque_fmt = _fmt(valor_total)
        self._montar_composicao(comp, nomes, safras)

    def _montar_composicao(self, comp: Dict[ChaveEstoque, Dict[int, float]],
                           nomes: Dict[int, str], safras: Dict[int, Safra]):
        """Quadro de composição: total por produto, por safra ou por local."""
        positivos = {k: {s: q for s, q in pilha.items() if q > 0} for k, pilha in comp.items()}
        positivos = {k: v for k, v in positivos.items() if v}
        total_prod: Dict[Tuple[str, str], float] = {}
        for (_, produto, unidade), pilha in positivos.items():
            total_prod[(produto, unidade)] = total_prod.get((produto, unidade), 0.0) + sum(pilha.values())

        def pct(q: float, produto: str, unidade: str) -> str:
            t = total_prod.get((produto, unidade), 0.0)
            return f"{_fmt_qtd(round(q / t * 100, 1))}%" if t > 0 else "—"

        linhas: List[ComposicaoRecord] = []
        if self.visao_estoque == "Por safra":
            acc: Dict[Tuple[str, str, int], Dict[int, float]] = {}
            for (id_local, produto, unidade), pilha in positivos.items():
                for sid, q in pilha.items():
                    por_local = acc.setdefault((produto, unidade, sid), {})
                    por_local[id_local] = por_local.get(id_local, 0.0) + q
            ordem = sorted(acc, key=lambda k: (k[0], k[1], safras[k[2]].inicio if k[2] in safras else ""))
            for produto, unidade, sid in ordem:
                por_local = acc[(produto, unidade, sid)]
                q = sum(por_local.values())
                linhas.append(ComposicaoRecord(
                    titulo=f"Safra {self._nome_safra(sid, safras)}" if sid else SEM_SAFRA,
                    detalhe=produto,
                    quantidade_fmt=f"{_fmt_qtd(q)} {unidade}",
                    participacao_fmt=pct(q, produto, unidade),
                    composicao_fmt=" · ".join(f"{nomes.get(l, SEM_LOCAL)}: {_fmt_qtd(v)}"
                                              for l, v in sorted(por_local.items(),
                                                                 key=lambda x: nomes.get(x[0], ""))),
                ))
        elif self.visao_estoque == "Por local":
            for (id_local, produto, unidade) in sorted(positivos, key=lambda k: (nomes.get(k[0], ""), k[1])):
                pilha = positivos[(id_local, produto, unidade)]
                q = sum(pilha.values())
                tipo = next((l.tipo for l in self.locais if l.id == id_local), "")
                linhas.append(ComposicaoRecord(
                    titulo=nomes.get(id_local, SEM_LOCAL),
                    detalhe=produto + (" · aguardando retirada" if tipo == "Secador" else ""),
                    quantidade_fmt=f"{_fmt_qtd(q)} {unidade}",
                    participacao_fmt=pct(q, produto, unidade),
                    composicao_fmt=self._fmt_safras_saldo(pilha, safras),
                ))
        else:  # Total
            for (produto, unidade), q in sorted(total_prod.items()):
                pilha: Dict[int, float] = {}
                for (_, p, u), pl in positivos.items():
                    if (p, u) == (produto, unidade):
                        for sid, v in pl.items():
                            pilha[sid] = pilha.get(sid, 0.0) + v
                ids = self._ordenar_safras(pilha, safras)
                com_safra = [i for i in ids if i in safras]
                if len(com_safra) > 1:
                    detalhe = (f"Estoque das safras {safras[com_safra[0]].nome} a "
                               f"{safras[com_safra[-1]].nome}")
                elif com_safra:
                    detalhe = f"Tudo da safra {safras[com_safra[0]].nome}"
                else:
                    detalhe = "Sem safra identificada"
                linhas.append(ComposicaoRecord(
                    titulo=produto, detalhe=detalhe,
                    quantidade_fmt=f"{_fmt_qtd(q)} {unidade}",
                    participacao_fmt="100%",
                    composicao_fmt=self._fmt_safras_saldo(pilha, safras),
                ))
        self.composicao = linhas

    def _saldo_negativo_sem(self, ignorar_producao_id: int = 0, nova: Producao = None,
                            ignorar_transferencia_id: int = 0,
                            nova_transf: Transferencia = None) -> str:
        """Verifica se remover/alterar uma entrada ou transferência deixaria algum local com
        saldo negativo. Retorna a mensagem de erro, ou "" se estiver tudo certo.
        """
        with rx.session() as session:
            producoes, vendas, transf = carregar_movimentos(session)
        antes = saldos_por_local(producoes, vendas, transf)
        if nova is not None:
            producoes.append(nova)
        if nova_transf is not None:
            transf.append(nova_transf)
        depois = saldos_por_local(producoes, vendas, transf, ignorar_producao_id=ignorar_producao_id,
                                  ignorar_transferencia_id=ignorar_transferencia_id)
        nomes = self._nomes_locais()
        for (id_local, produto, unidade), saldo in saldos_que_ficariam_negativos(antes, depois):
            return (
                f"Operação não realizada (nada foi alterado): o saldo de {produto} em "
                f"{nomes.get(id_local, SEM_LOCAL)} ficaria negativo ({_fmt_qtd(saldo)} {unidade}), "
                "pois já há vendas ou transferências registradas a partir dele. "
                "Ajuste essas movimentações primeiro."
            )
        return ""

    def set_mov_sort(self, col: str):
        if self.mov_sort_col == col:
            self.mov_sort_asc = not self.mov_sort_asc
        else:
            self.mov_sort_col = col
            self.mov_sort_asc = True
        self._apply_sort()

    def _apply_sort(self):
        col = self.mov_sort_col
        rev = not self.mov_sort_asc
        if col == "data":
            key = lambda m: m.seq  # noqa: E731 - ordem cronológica real
        else:
            key = lambda m: (getattr(m, col), m.seq)  # noqa: E731
        self.movimentos = sorted(self.movimentos, key=key, reverse=rev)

    def _load_safras_manual(self):
        """Safras oferecidas na entrada manual: as da cultura com o nome do produto (ou todas)."""
        with rx.session() as session:
            safras = session.exec(select(Safra).order_by(Safra.inicio.desc())).all()
        da_cultura = [x for x in safras if x.cultura == self.f_produto]
        self.opcoes_safra_manual = [SEM_SAFRA, *[f"{x.cultura} · {x.nome}" for x in (da_cultura or safras)]]
        if self.f_safra not in self.opcoes_safra_manual:
            self.f_safra = SEM_SAFRA

    def _id_safra_manual(self) -> int:
        if self.f_safra == SEM_SAFRA:
            return 0
        with rx.session() as session:
            for x in session.exec(select(Safra)).all():
                if f"{x.cultura} · {x.nome}" == self.f_safra:
                    return x.id_safra or 0
        return 0

    def set_f_safra(self, v: str): self.f_safra = v

    def open_new(self):
        self.editing_id = 0
        self.f_safra = SEM_SAFRA
        self.f_data = datetime.date.today().strftime("%Y-%m")
        self.f_produto = ""
        self.f_quantidade = "1"
        self.f_unidade = ""
        self.f_id_local = 0
        self.f_local_display = ""
        self.f_nota_fiscal = ""
        self.f_observacao = ""
        self.f_error = ""
        self._load_opcoes()
        self._load_locais()
        self._load_safras_manual()
        self.dialog_open = True

    def open_edit(self, rec_id: int):
        with rx.session() as session:
            rec = session.get(Producao, rec_id)
        if not rec:
            return
        if rec.id_lote:
            self.page_error = (
                "Esta entrada foi gerada por um lote de beneficiamento. "
                "Para alterá-la, edite o lote na página Colheita. Para levar o café a outro "
                "local, use Transferência."
            )
            return
        self.editing_id = rec_id
        self.f_data = rec.data
        self.f_produto = rec.produto
        self.f_quantidade = str(rec.quantidade).replace(".", ",")
        self.f_unidade = rec.unidade
        self.f_nota_fiscal = rec.nota_fiscal or ""
        self.f_observacao = rec.observacao
        self.f_error = ""
        self._load_opcoes()
        self._load_locais()
        self.f_id_local = rec.id_local or 0
        self.f_local_display = next((loc.nome for loc in self.locais if loc.id == self.f_id_local), "")
        with rx.session() as session:
            saf = session.get(Safra, rec.id_safra) if rec.id_safra else None
        self.f_safra = f"{saf.cultura} · {saf.nome}" if saf else SEM_SAFRA
        self._load_safras_manual()
        self.dialog_open = True

    def open_edit_movimento(self, tipo: str, rec_id: int):
        self.page_error = ""
        if tipo == "producao":
            self.open_edit(rec_id)
        elif tipo == "transferencia":
            self.open_edit_transf(rec_id)
        else:
            self.open_edit_venda(rec_id)

    def delete_movimento(self, tipo: str, rec_id: int):
        self.page_error = ""
        if tipo == "producao":
            self.delete(rec_id)
        elif tipo == "transferencia":
            self.delete_transf(rec_id)
        else:
            self.delete_venda(rec_id)

    # ── Transferência ────────────────────────────────────────────────────────

    def _abrir_transf(self, ignorar_id: int = 0):
        self._load_locais()
        self._load_estoque_disponivel(ignorar_transferencia_id=ignorar_id)

    def open_new_transf_vazia(self):
        self.open_new_transf(0)

    def open_new_transf(self, origem_id: int = 0):
        self.editing_transf_id = 0
        self._abrir_transf()
        self.t_estoque_display = ""
        self.t_id_origem, self.t_produto, self.t_unidade = 0, "", ""
        if origem_id:
            # Atalho do card "Aguardando retirada": já seleciona o secador
            op = next((e for e in self.estoque_disponivel if e.id_local == origem_id), None)
            if op:
                self.set_t_estoque_display(_estoque_label(op))
                self.t_quantidade = _fmt_qtd(op.saldo)
        else:
            self.t_quantidade = ""
        self.t_destino_display = ""
        self.t_data = datetime.date.today().isoformat()
        self.t_observacao = ""
        self.t_error = ""
        self.t_dialog_open = True

    def open_edit_transf(self, rec_id: int):
        with rx.session() as session:
            t = session.get(Transferencia, rec_id)
        if not t:
            return
        self.editing_transf_id = rec_id
        self._abrir_transf(ignorar_id=rec_id)
        self.t_id_origem, self.t_produto, self.t_unidade = t.id_origem or 0, t.produto, t.unidade
        self.t_estoque_display = next(
            (_estoque_label(e) for e in self.estoque_disponivel
             if (e.id_local, e.produto, e.unidade) == (self.t_id_origem, t.produto, t.unidade)),
            "",
        )
        self.t_destino_display = next((l.nome for l in self.locais if l.id == t.id_destino), "")
        self.t_data = t.data
        self.t_quantidade = _fmt_qtd(t.quantidade)
        self.t_observacao = t.observacao
        self.t_error = ""
        self.t_dialog_open = True

    def set_t_dialog_open(self, v: bool): self.t_dialog_open = v
    def set_t_destino_display(self, v: str): self.t_destino_display = v
    def set_t_data(self, v: str): self.t_data = v
    def set_t_quantidade(self, v: str): self.t_quantidade = v
    def set_t_observacao(self, v: str): self.t_observacao = v

    def set_t_estoque_display(self, v: str):
        self.t_estoque_display = v
        for e in self.estoque_disponivel:
            if _estoque_label(e) == v:
                self.t_id_origem, self.t_produto, self.t_unidade = e.id_local, e.produto, e.unidade
                return
        self.t_id_origem, self.t_produto, self.t_unidade = 0, "", ""

    def transferir_tudo(self):
        op = next((e for e in self.estoque_disponivel
                   if (e.id_local, e.produto, e.unidade) == (self.t_id_origem, self.t_produto, self.t_unidade)),
                  None)
        if op:
            self.t_quantidade = _fmt_qtd(op.saldo)

    def save_transf(self):
        if not self.t_produto:
            self.t_error = "Selecione o local de origem e o produto."
            return
        destino = next((l for l in self.locais if l.nome == self.t_destino_display), None)
        if not destino:
            self.t_error = "Selecione o local de destino."
            return
        if destino.id == self.t_id_origem:
            self.t_error = "O destino deve ser diferente da origem."
            return
        if not self.t_data:
            self.t_error = "Informe a data da transferência."
            return
        quantidade = _safe_float(self.t_quantidade.replace(".", "") if "," in self.t_quantidade
                                 else self.t_quantidade)
        if quantidade <= 0:
            self.t_error = "Informe uma quantidade maior que zero."
            return
        op = next((e for e in self.estoque_disponivel
                   if (e.id_local, e.produto, e.unidade) == (self.t_id_origem, self.t_produto, self.t_unidade)),
                  None)
        disponivel = op.saldo if op else 0.0
        nomes = self._nomes_locais()
        if quantidade > disponivel + 1e-9:
            self.t_error = (f"Saldo insuficiente em {nomes.get(self.t_id_origem, SEM_LOCAL)}: disponível "
                            f"{_fmt_qtd(disponivel)} {self.t_unidade} de {self.t_produto}.")
            return
        nova = Transferencia(
            id_transferencia=-1, data=self.t_data, produto=self.t_produto, unidade=self.t_unidade,
            quantidade=round(quantidade, 3), id_origem=self.t_id_origem, id_destino=destino.id,
        )
        if self.editing_transf_id:
            # Mudar o destino/quantidade não pode deixar sem saldo o que já saiu do destino antigo
            erro = self._saldo_negativo_sem(ignorar_transferencia_id=self.editing_transf_id,
                                            nova_transf=nova)
            if erro:
                self.t_error = erro
                return
        with rx.session() as session:
            t = session.get(Transferencia, self.editing_transf_id) if self.editing_transf_id else Transferencia()
            if not t:
                return
            t.data = self.t_data
            t.produto = self.t_produto
            t.unidade = self.t_unidade
            t.quantidade = round(quantidade, 3)
            t.id_origem = self.t_id_origem
            t.origem = nomes.get(self.t_id_origem, "")
            t.id_destino = destino.id
            t.destino = destino.nome
            t.observacao = self.t_observacao.strip()
            session.add(t)
            session.commit()
        self.t_error = ""
        self.t_dialog_open = False
        self._load_movimentos()

    def delete_transf(self, rec_id: int):
        erro = self._saldo_negativo_sem(ignorar_transferencia_id=rec_id)
        if erro:
            self.page_error = erro
            return
        with rx.session() as session:
            t = session.get(Transferencia, rec_id)
            if t:
                session.delete(t)
                session.commit()
        self.page_error = ""
        self._load_movimentos()

    def close_dialog(self):
        self.dialog_open = False

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def set_f_data(self, v: str): self.f_data = v
    def set_f_produto(self, v: str):
        self.f_produto = v
        self._load_safras_manual()
    def set_f_quantidade(self, v: str): self.f_quantidade = v
    def set_f_unidade(self, v: str): self.f_unidade = v
    def set_f_local_display(self, v: str):
        self.f_local_display = v
        self.f_id_local = next((loc.id for loc in self.locais if loc.nome == v), 0)

    def set_nl_open(self, v: bool): self.nl_open = v
    def set_nl_nome(self, v: str): self.nl_nome = v
    def set_nl_tipo(self, v: str): self.nl_tipo = v

    def open_new_local_inline(self):
        self.nl_nome = ""
        self.nl_tipo = "Próprio"
        self.nl_error = ""
        self.nl_open = True

    def save_new_local_inline(self):
        nome = self.nl_nome.strip()
        if not nome:
            self.nl_error = "O nome do local é obrigatório."
            return
        with rx.session() as session:
            if session.exec(select(LocalEstoque).where(LocalEstoque.nome == nome)).first():
                self.nl_error = f'Já existe um local chamado "{nome}".'
                return
            loc = LocalEstoque(nome=nome, tipo=self.nl_tipo)
            session.add(loc)
            session.commit()
            session.refresh(loc)
            new_id = loc.id_local or 0
        self._load_locais()
        self.f_id_local = new_id
        self.f_local_display = nome
        self.nl_open = False
        self.nl_error = ""
    def set_f_nota_fiscal(self, v: str): self.f_nota_fiscal = v
    def set_f_observacao(self, v: str): self.f_observacao = v

    def set_filtro_data_inicio(self, v: str): self.filtro_data_inicio = v
    def set_filtro_data_fim(self, v: str): self.filtro_data_fim = v
    def set_filtro_produto(self, v: str):
        self.filtro_produto = "" if v == TODOS_PRODUTOS else v
        self._load_movimentos()

    def set_filtro_safra(self, v: str):
        self.filtro_safra = v
        self._load_movimentos()
    def set_filtro_tipo(self, v: str): self.filtro_tipo = v
    def set_filtro_nota_fiscal(self, v: str): self.filtro_nota_fiscal = v

    def set_filtro_local_display(self, v: str):
        self.filtro_local_display = v
        self.filtro_id_local = next((loc.id for loc in self.locais if loc.nome == v), 0)
        self._load_movimentos()

    def set_filtro_conta_display(self, v: str):
        self.filtro_conta_display = v
        self.filtro_id_conta = 0
        for c in self.todas_contas:
            if f"{c.nome} — {c.banco} — {c.numero_conta}" == v:
                self.filtro_id_conta = c.id
                return

    def aplicar_filtros(self): self._load_movimentos()

    def limpar_filtros(self):
        self.filtro_data_inicio = ""
        self.filtro_data_fim = ""
        self.filtro_tipo = "Todos"
        self.filtro_id_conta = 0
        self.filtro_conta_display = ""
        self.filtro_nota_fiscal = ""
        self._load_movimentos()

    def toggle_show_all(self):
        self.show_all = not self.show_all

    def save(self):
        if not self.f_data or not self.f_produto or not self.f_unidade:
            self.f_error = "Preencha Mês/Ano, Produto e Unidade."
            return
        if not self.f_id_local:
            self.f_error = "Selecione o Local de Estoque (ou cadastre um novo em \"Novo\")."
            return
        quantidade = _safe_float(self.f_quantidade)
        if quantidade <= 0:
            self.f_error = "Informe uma quantidade maior que zero."
            return
        local_nome = next((loc.nome for loc in self.locais if loc.id == self.f_id_local), "")

        if self.editing_id:
            # Alterar quantidade/local/produto não pode deixar vendas já feitas sem saldo
            erro = self._saldo_negativo_sem(self.editing_id, Producao(
                id_producao=-1, produto=self.f_produto, unidade=self.f_unidade,
                quantidade=quantidade, id_local=self.f_id_local,
            ))
            if erro:
                self.f_error = erro
                return

        with rx.session() as session:
            rec = session.get(Producao, self.editing_id) if self.editing_id else Producao()
            if not rec:
                return
            rec.data = self.f_data
            rec.produto = self.f_produto
            rec.quantidade = quantidade
            rec.unidade = self.f_unidade
            rec.id_local = self.f_id_local
            rec.local_estoque = local_nome
            rec.nota_fiscal = self.f_nota_fiscal.strip()
            rec.observacao = self.f_observacao
            rec.id_safra = self._id_safra_manual() or None
            session.add(rec)
            session.commit()
        self.f_error = ""
        self.dialog_open = False
        self._load_movimentos()

    def delete(self, rec_id: int):
        with rx.session() as session:
            rec = session.get(Producao, rec_id)
        if rec and rec.id_lote:
            self.page_error = (
                "Esta entrada foi gerada por um lote de beneficiamento. "
                "Para removê-la, edite ou exclua o lote na página Colheita."
            )
            return
        erro = self._saldo_negativo_sem(rec_id)
        if erro:
            self.page_error = erro
            return
        with rx.session() as session:
            rec = session.get(Producao, rec_id)
            if rec:
                session.delete(rec)
            session.commit()
        self.page_error = ""
        self._load_movimentos()

    def fechar_page_error(self):
        self.page_error = ""

    # ── Venda ────────────────────────────────────────────────────────────────

    def open_new_venda(self):
        self.editing_venda_id = 0
        self.v_estoque_display = ""
        self.v_id_local = 0
        self.v_produto = ""
        self.v_unidade = ""
        self.v_error = ""
        self.v_data = datetime.date.today().isoformat()
        self.v_quantidade = "0"
        self.v_cotacao = "0,00"
        self.v_frete = "0,00"
        self.v_impostos = "0,00"
        self.v_taxa_armazenagem = "0,00"
        self.v_id_conta_destino = 0
        self.v_conta_display = ""
        self.v_nota_fiscal = ""
        self.v_observacao = ""
        self._load_contas()
        self._load_locais()
        self._load_estoque_disponivel(para_venda=True)
        self.venda_dialog_open = True

    def open_edit_venda(self, venda_id: int):
        with rx.session() as session:
            rec = session.get(Venda, venda_id)
        if not rec:
            return
        id_conta = rec.id_conta_destino or 0
        self.editing_venda_id = venda_id
        self.v_data = rec.data
        self.v_quantidade = str(rec.quantidade).replace(".", ",")
        self.v_cotacao = float_to_money_mask(rec.cotacao)
        self.v_frete = float_to_money_mask(rec.frete)
        self.v_impostos = float_to_money_mask(rec.impostos)
        self.v_taxa_armazenagem = float_to_money_mask(rec.taxa_armazenagem)
        self.v_id_conta_destino = id_conta
        self.v_conta_display = ""
        self.v_nota_fiscal = rec.nota_fiscal or ""
        self.v_observacao = rec.observacao
        self._load_contas()
        for c in self.todas_contas:
            if c.id == id_conta:
                self.v_conta_display = f"{c.nome} — {c.banco} — {c.numero_conta}"
                break
        self._load_locais()
        self._load_estoque_disponivel(ignorar_venda_id=venda_id, para_venda=True)
        self.v_id_local = rec.id_local or 0
        self.v_produto = rec.produto
        self.v_unidade = rec.unidade
        self.v_estoque_display = next(
            (_estoque_label(e) for e in self.estoque_disponivel
             if (e.id_local, e.produto, e.unidade) == (self.v_id_local, rec.produto, rec.unidade)),
            "",
        )
        self.v_error = ""
        self.venda_dialog_open = True

    def close_venda_dialog(self):
        self.venda_dialog_open = False

    def set_venda_dialog_open(self, v: bool):
        self.venda_dialog_open = v

    def set_v_estoque_display(self, v: str):
        self.v_estoque_display = v
        for e in self.estoque_disponivel:
            if _estoque_label(e) == v:
                self.v_id_local, self.v_produto, self.v_unidade = e.id_local, e.produto, e.unidade
                return
        self.v_id_local, self.v_produto, self.v_unidade = 0, "", ""

    def set_v_data(self, v: str): self.v_data = v
    def set_v_quantidade(self, v: str): self.v_quantidade = v
    def set_v_cotacao(self, v: str): self.v_cotacao = format_money_mask(v)
    def set_v_frete(self, v: str): self.v_frete = format_money_mask(v)
    def set_v_impostos(self, v: str): self.v_impostos = format_money_mask(v)
    def set_v_taxa_armazenagem(self, v: str): self.v_taxa_armazenagem = format_money_mask(v)
    def set_v_nota_fiscal(self, v: str): self.v_nota_fiscal = v
    def set_v_observacao(self, v: str): self.v_observacao = v

    def set_v_conta_display(self, v: str):
        self.v_conta_display = v
        for c in self.todas_contas:
            if f"{c.nome} — {c.banco} — {c.numero_conta}" == v:
                self.v_id_conta_destino = c.id
                return
        self.v_id_conta_destino = 0

    def set_v_new_conta_open(self, v: bool):
        self.v_new_conta_open = v

    def open_new_conta_inline(self):
        self.nc_nome = ""
        self.nc_banco = ""
        self.nc_agencia = ""
        self.nc_numero_conta = ""
        self.nc_observacao = ""
        self.nc_error = ""
        self.v_new_conta_open = True

    def set_nc_nome(self, v: str): self.nc_nome = v
    def set_nc_banco(self, v: str): self.nc_banco = v
    def set_nc_agencia(self, v: str): self.nc_agencia = v
    def set_nc_numero_conta(self, v: str): self.nc_numero_conta = v
    def set_nc_observacao(self, v: str): self.nc_observacao = v

    def save_new_conta_inline(self):
        if not self.nc_nome.strip() or not self.nc_banco.strip():
            self.nc_error = "Nome e Banco são obrigatórios."
            return
        with rx.session() as session:
            c = Conta(
                nome=self.nc_nome.strip(),
                banco=self.nc_banco.strip(),
                agencia=self.nc_agencia.strip(),
                numero_conta=self.nc_numero_conta.strip(),
                observacao=self.nc_observacao.strip(),
            )
            session.add(c)
            session.commit()
            session.refresh(c)
            new_id = c.id_conta or 0
        self._load_contas()
        for c in self.todas_contas:
            if c.id == new_id:
                self.v_id_conta_destino = c.id
                self.v_conta_display = f"{c.nome} — {c.banco} — {c.numero_conta}"
                break
        self.v_new_conta_open = False
        self.nc_error = ""

    def save_venda(self):
        if not self.v_produto:
            self.v_error = "Selecione o Local / Produto de onde sai a venda."
            return
        if not self.v_data or not self.v_id_conta_destino:
            self.v_error = "Preencha a Data da Venda e a Conta de Destino."
            return
        quantidade = _safe_float(self.v_quantidade)
        if quantidade <= 0:
            self.v_error = "Informe uma quantidade vendida maior que zero."
            return

        # Saldo atual do local (sem contar a própria venda, se for edição)
        with rx.session() as session:
            producoes, vendas, transf = carregar_movimentos(session)
        saldos = saldos_por_local(producoes, vendas, transf, ignorar_venda_id=self.editing_venda_id)
        disponivel = saldos.get((self.v_id_local, self.v_produto, self.v_unidade), 0.0)
        local_nome = self._nomes_locais().get(self.v_id_local, SEM_LOCAL)
        # Venda maior que o saldo é permitida (venda adiantada): o local fica negativo até
        # a chegada do café, e o aviso aparece no formulário (v_aviso_saldo).
        local_estoque = "" if self.v_id_local == 0 else local_nome
        cotacao = money_str_to_float(self.v_cotacao)
        frete = money_str_to_float(self.v_frete)
        impostos = money_str_to_float(self.v_impostos)
        taxa = money_str_to_float(self.v_taxa_armazenagem)
        valor_bruto = round(quantidade * cotacao, 2)
        valor_liquido = round(valor_bruto - frete - impostos - taxa, 2)

        with rx.session() as session:
            conta = session.get(Conta, self.v_id_conta_destino)
            conta_nome = conta.nome if conta else ""
            produto = self.v_produto
            unidade = self.v_unidade

            if self.editing_venda_id:
                venda = session.get(Venda, self.editing_venda_id)
                if not venda:
                    return
                venda.data = self.v_data
                venda.id_local = self.v_id_local or None
                venda.local_estoque = local_estoque
                venda.produto = produto
                venda.unidade = unidade
                venda.quantidade = quantidade
                venda.cotacao = cotacao
                venda.valor_bruto = valor_bruto
                venda.frete = frete
                venda.impostos = impostos
                venda.taxa_armazenagem = taxa
                venda.valor_liquido = valor_liquido
                venda.id_conta_destino = self.v_id_conta_destino
                venda.conta_destino = conta_nome
                venda.nota_fiscal = self.v_nota_fiscal.strip()
                venda.observacao = self.v_observacao
                session.add(venda)
                session.commit()

                if venda.id_receita:
                    receita = session.get(Receita, venda.id_receita)
                    if receita:
                        receita.data = self.v_data
                        receita.valor = valor_liquido
                        receita.id_conta_destino = self.v_id_conta_destino
                        receita.conta_destino = conta_nome
                        session.add(receita)
                        session.commit()
            else:
                receita = Receita(
                    data=self.v_data,
                    valor=valor_liquido,
                    origem="Venda da Produção",
                    id_conta_destino=self.v_id_conta_destino,
                    conta_destino=conta_nome,
                    forma_recebimento="",
                    responsavel="",
                    observacao=f"Gerado automaticamente pela venda de {produto} ({local_nome})",
                )
                session.add(receita)
                session.commit()
                session.refresh(receita)

                venda = Venda(
                    data=self.v_data,
                    id_local=self.v_id_local or None,
                    local_estoque=local_estoque,
                    produto=produto,
                    unidade=unidade,
                    quantidade=quantidade,
                    cotacao=cotacao,
                    valor_bruto=valor_bruto,
                    frete=frete,
                    impostos=impostos,
                    taxa_armazenagem=taxa,
                    valor_liquido=valor_liquido,
                    id_conta_destino=self.v_id_conta_destino,
                    conta_destino=conta_nome,
                    id_receita=receita.id_receita,
                    nota_fiscal=self.v_nota_fiscal.strip(),
                    observacao=self.v_observacao,
                )
                session.add(venda)
                session.commit()

        self.v_error = ""
        self.venda_dialog_open = False
        self._load_movimentos()

    def delete_venda(self, venda_id: int):
        with rx.session() as session:
            venda = session.get(Venda, venda_id)
            if not venda:
                return
            if venda.id_receita:
                receita = session.get(Receita, venda.id_receita)
                if receita:
                    session.delete(receita)
            session.delete(venda)
            session.commit()
        self.page_error = ""
        self._load_movimentos()


# ── UI ──────────────────────────────────────────────────────────────────────────

def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _novo_local_dialog() -> rx.Component:
    S = EstoqueState
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title("Novo Local de Estoque"),
            rx.cond(
                S.nl_error != "",
                rx.callout(S.nl_error, icon="triangle-alert",
                           color_scheme="red", variant="soft", width="100%", margin_bottom="0.75em"),
                rx.box(),
            ),
            rx.grid(
                _form_field(
                    "Nome *",
                    rx.input(value=S.nl_nome, on_change=S.set_nl_nome,
                             placeholder="Ex: Armazém Cooxupé", width="100%"),
                ),
                _form_field(
                    "Tipo",
                    rx.select(["Próprio", "Terceiro"], value=S.nl_tipo, on_change=S.set_nl_tipo, width="100%"),
                ),
                columns="2", spacing="3", width="100%",
            ),
            rx.text("Os demais dados (CNPJ, contatos etc.) podem ser completados em Locais de Estoque.",
                    size="1", color="#94a3b8", margin_top="0.5em"),
            rx.hstack(
                rx.spacer(),
                rx.button("Cancelar", variant="soft", color_scheme="gray", on_click=S.set_nl_open(False)),
                rx.button("Salvar Local", color_scheme="green", on_click=S.save_new_local_inline),
                spacing="2", margin_top="1em",
            ),
            max_width="520px",
        ),
        open=S.nl_open,
        on_open_change=S.set_nl_open,
    )


def _producao_form() -> rx.Component:
    S = EstoqueState
    return rx.vstack(
        rx.cond(
            S.f_error != "",
            rx.callout(S.f_error, icon="triangle-alert", color_scheme="red", variant="soft", width="100%"),
            rx.box(),
        ),
        rx.grid(
            _form_field(
                "Mês/Ano",
                rx.input(type="month", value=EstoqueState.f_data,
                         on_change=EstoqueState.set_f_data, width="100%"),
            ),
            _form_field(
                "Produto",
                rx.select(
                    EstoqueState.opcoes_produto,
                    value=EstoqueState.f_produto,
                    on_change=EstoqueState.set_f_produto,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Quantidade",
                rx.input(placeholder="0", value=EstoqueState.f_quantidade,
                         on_change=EstoqueState.set_f_quantidade, width="100%"),
            ),
            _form_field(
                "Unidade",
                rx.select(
                    EstoqueState.opcoes_unidade,
                    value=EstoqueState.f_unidade,
                    on_change=EstoqueState.set_f_unidade,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.box(
            rx.text("Local de Estoque *", size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
            rx.hstack(
                rx.cond(
                    S.local_display_opcoes.length() > 0,
                    rx.select(
                        S.local_display_opcoes,
                        value=S.f_local_display,
                        on_change=S.set_f_local_display,
                        placeholder="Selecionar local...",
                        width="100%",
                    ),
                    rx.input(placeholder="Nenhum local cadastrado", read_only=True, width="100%", color="#94a3b8"),
                ),
                rx.button(
                    rx.icon("plus", size=14), "Novo",
                    on_click=S.open_new_local_inline,
                    variant="soft", color_scheme="green", size="2", flex_shrink="0",
                ),
                spacing="2", width="100%",
            ),
            _novo_local_dialog(),
            width="100%",
        ),
        rx.grid(
            _form_field(
                "Safra (opcional)",
                rx.select(S.opcoes_safra_manual, value=S.f_safra, on_change=S.set_f_safra,
                          width="100%"),
            ),
            _form_field(
                "Nota Fiscal (opcional)",
                rx.input(placeholder="Nº da nota", value=S.f_nota_fiscal,
                         on_change=S.set_f_nota_fiscal, width="100%"),
            ),
            columns="2", spacing="3", width="100%",
        ),
        _form_field(
            "Observação",
            rx.text_area(
                placeholder="Observações sobre esta entrada...",
                value=EstoqueState.f_observacao,
                on_change=EstoqueState.set_f_observacao,
                width="100%",
                rows="2",
            ),
        ),
        spacing="3",
        width="100%",
    )


def _sort_th(label: str, col: str) -> rx.Component:
    return rx.table.column_header_cell(
        rx.hstack(
            rx.text(label, color="#334155"),
            rx.cond(
                EstoqueState.mov_sort_col == col,
                rx.cond(
                    EstoqueState.mov_sort_asc,
                    rx.icon("chevron-up", size=11, color="#3b82f6"),
                    rx.icon("chevron-down", size=11, color="#3b82f6"),
                ),
                rx.icon("chevrons-up-down", size=11, color="#cbd5e1"),
            ),
            spacing="1", align="center",
        ),
        cursor="pointer",
        on_click=EstoqueState.set_mov_sort(col),
        _hover={"background": "#f1f5f9"},
        user_select="none",
    )


def _movimento_row(rec: MovimentoRecord) -> rx.Component:
    _hidden = rx.cond(EstoqueState.show_all, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(rx.text(rec.id.to_string(), size="1", color="#94a3b8"), display=_hidden),
        rx.table.cell(rx.text(rec.data, size="2", white_space="nowrap")),
        rx.table.cell(
            rx.match(
                rec.tipo,
                ("producao", rx.badge(rx.icon("arrow-down-to-line", size=12), "Entrada",
                                      variant="soft", color_scheme="green", size="1")),
                ("transferencia", rx.badge(rx.icon("arrow-left-right", size=12), "Transferência",
                                           variant="soft", color_scheme="blue", size="1")),
                rx.badge(rx.icon("arrow-up-from-line", size=12), "Venda",
                         variant="soft", color_scheme="red", size="1"),
            )
        ),
        rx.table.cell(
            rx.hstack(
                rx.badge(rec.produto, variant="soft", color_scheme="amber", size="1"),
                rx.cond(rec.lote != "",
                        rx.badge(rec.lote, variant="outline", color_scheme="green", size="1"),
                        rx.fragment()),
                spacing="1",
            )
        ),
        rx.table.cell(
            rx.cond(
                rec.nota_fiscal != "",
                rx.text(rec.nota_fiscal, size="2", color="#475569", white_space="nowrap"),
                rx.text("—", size="1", color="#cbd5e1"),
            )
        ),
        rx.table.cell(
            rx.vstack(
                rx.text(rec.quantidade_fmt, size="2", font_weight="500", white_space="nowrap",
                        color=rx.match(rec.tipo, ("producao", "#16a34a"), ("transferencia", "#2563eb"),
                                       "#dc2626")),
                rx.cond(rec.safras_fmt != "",
                        rx.text(rec.safras_fmt, size="1", color="#94a3b8", white_space="nowrap"),
                        rx.fragment()),
                spacing="0",
            )
        ),
        rx.table.cell(
            rx.text(rec.saldo_apos_fmt, size="2", font_weight="700", white_space="nowrap",
                    color=rx.cond(rec.saldo_apos < 0, "#dc2626", "#1e293b"))
        ),
        rx.table.cell(
            rx.cond(
                rec.valor_liquido_fmt != "",
                rx.text(rec.valor_liquido_fmt, size="2", font_weight="600", color="#16a34a",
                        white_space="nowrap"),
                rx.text("—", size="1", color="#cbd5e1"),
            )
        ),
        rx.table.cell(rx.text(rec.local_estoque, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.conta_destino, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.observacao, size="2", color="#475569"), display=_hidden),
        rx.table.cell(
            rx.cond(
                rec.lote != "",
                # Entrada gerada por lote: alterações só pela página Colheita
                rx.hstack(
                    botao_aviso(
                        "Entrada gerada por lote",
                        "Esta entrada foi gerada pelo " + rec.lote + " e é atualizada "
                        "automaticamente. Para alterar a quantidade ou a data, edite o lote na "
                        "página Colheita. Para levar o café a outro local, use Transferência.",
                    ),
                    botao_aviso(
                        "Entrada gerada por lote",
                        "Esta entrada foi gerada pelo " + rec.lote + ". Para removê-la, exclua "
                        "o lote na página Colheita (a entrada é excluída junto).",
                        icon="trash-2", color_scheme="red",
                    ),
                    spacing="1",
                ),
                rx.hstack(
                    rx.icon_button(
                        rx.icon("pencil", size=14),
                        variant="ghost", color_scheme="blue", size="1",
                        on_click=EstoqueState.open_edit_movimento(rec.tipo, rec.id),
                    ),
                    botao_excluir(
                        EstoqueState.delete_movimento(rec.tipo, rec.id),
                        "Excluir movimentação",
                        rec.produto + " (" + rec.quantidade_fmt + ")",
                    ),
                    spacing="1",
                ),
            )
        ),
    )


def _filtros_panel() -> rx.Component:
    S = EstoqueState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Filtros do extrato", size="2", font_weight="600", color="#1e293b"),
                spacing="2", align="center",
            ),
            rx.grid(
                rx.box(
                    rx.text("Mês inicial", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(type="month", value=S.filtro_data_inicio,
                             on_change=S.set_filtro_data_inicio, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Mês final", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(type="month", value=S.filtro_data_fim,
                             on_change=S.set_filtro_data_fim, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Tipo", size="1", color="#475569", margin_bottom="3px"),
                    rx.select(
                        TIPO_OPCOES,
                        value=S.filtro_tipo,
                        on_change=S.set_filtro_tipo,
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Conta (vendas)", size="1", color="#475569", margin_bottom="3px"),
                    rx.select(
                        S.conta_filtro_opcoes, value=S.filtro_conta_display,
                        on_change=S.set_filtro_conta_display, placeholder="Todas as contas",
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Nota Fiscal", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(
                        placeholder="Nº da nota...",
                        value=S.filtro_nota_fiscal,
                        on_change=S.set_filtro_nota_fiscal,
                        on_key_down=lambda k: rx.cond(k == "Enter", S.aplicar_filtros(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.hstack(
                    rx.button(rx.icon("search", size=14), "Filtrar",
                              on_click=S.aplicar_filtros,
                              color_scheme="blue", size="2", width="100%"),
                    rx.button(rx.icon("x", size=14), "Limpar",
                              on_click=S.limpar_filtros,
                              variant="soft", color_scheme="gray", size="2", width="100%"),
                    spacing="2", width="100%", align_self="end", padding_top="1.2em",
                ),
                columns="3", spacing="3", width="100%",
            ),
            spacing="3", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
    )


def _visao_select(label: str, opcoes, valor, on_change, icon: str) -> rx.Component:
    return rx.box(
        rx.hstack(rx.icon(icon, size=13, color="#475569"),
                  rx.text(label, size="1", color="#475569"), spacing="1", align="center",
                  margin_bottom="3px"),
        rx.select(opcoes, value=valor, on_change=on_change, width="100%", size="2"),
        width="100%",
    )


def _barra_visao() -> rx.Component:
    """Filtros do topo: definem o escopo da página inteira (saldos, gráfico, extrato)."""
    S = EstoqueState
    return rx.card(
        rx.grid(
            _visao_select("Local", S.local_filtro_opcoes, S.filtro_local_display,
                          S.set_filtro_local_display, "warehouse"),
            _visao_select("Cultura / Produto", S.opcoes_produto_filtro, S.filtro_produto_display,
                          S.set_filtro_produto, "wheat"),
            _visao_select("Safra", S.opcoes_safra_filtro, S.filtro_safra,
                          S.set_filtro_safra, "calendar-range"),
            columns="3", spacing="3", width="100%",
        ),
        background="white", width="100%", padding="0.9em 1.25em",
    )


def _resumo_card(title: str, icon: str, color: str, linhas: rx.Component) -> rx.Component:
    S = EstoqueState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text(title, size="2", color="#475569"),
                rx.spacer(),
                rx.icon(icon, size=16, color=color),
            ),
            rx.cond(
                S.resumo_estoque.length() > 0,
                rx.vstack(linhas, spacing="1", width="100%", align="start"),
                rx.text("Sem estoque disponível", size="2", color="#94a3b8"),
            ),
            spacing="2", width="100%", align="start",
        ),
        background="white", padding="1.25em", width="100%", min_height="130px",
    )


def _resumo_row() -> rx.Component:
    S = EstoqueState
    return rx.vstack(
        rx.grid(
            _resumo_card(
                "Estoque Disponível", "package", "#3b82f6",
                rx.foreach(
                    S.resumo_estoque,
                    lambda r: rx.vstack(
                        rx.text(r.produto + " — " + r.quantidade_fmt, size="2", font_weight="600", color="#1e293b"),
                        rx.text(r.locais_fmt, size="1", color="#64748b"),
                        spacing="0", align="start",
                    ),
                ),
            ),
            _resumo_card(
                "Cotação (CEPEA/ESALQ)", "line-chart", "#8b5cf6",
                rx.foreach(
                    S.resumo_estoque,
                    lambda r: rx.text(
                        r.produto + ": " + r.cotacao_fmt, size="2", font_weight="600",
                        color=rx.cond(r.tem_cotacao, "#1e293b", "#94a3b8"),
                    ),
                ),
            ),
            _resumo_card(
                "Valor por Produto", "circle-dollar-sign", "#16a34a",
                rx.foreach(
                    S.resumo_estoque,
                    lambda r: rx.text(r.produto + ": " + r.valor_fmt, size="2", font_weight="600", color="#1e293b"),
                ),
            ),
            rx.card(
                rx.vstack(
                    rx.hstack(
                        rx.text("Valor Total em Estoque", size="2", color="#475569"),
                        rx.spacer(),
                        rx.icon("wallet", size=16, color="#f59e0b"),
                    ),
                    rx.text(S.valor_total_estoque_fmt, size="6", font_weight="700", color="#1e293b"),
                    spacing="2", width="100%", align="start",
                ),
                background="white", padding="1.25em", width="100%", min_height="130px",
            ),
            columns="4", spacing="4", width="100%",
        ),
        rx.text(
            f"Fonte: {FONTE_LABEL} — cotações diárias, sujeitas a defasagem. "
            "Produtos sem cotação disponível (ex: fora das commodities negociadas, ou unidade diferente da usada na cotação oficial) aparecem sem valor estimado.",
            size="1", color="#94a3b8",
        ),
        spacing="2", width="100%",
    )


# ── Formulário de venda ────────────────────────────────────────────────────────

def _nova_conta_dialog() -> rx.Component:
    S = EstoqueState
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title("Nova Conta"),
            rx.cond(
                S.nc_error != "",
                rx.callout(S.nc_error, icon="triangle-alert",
                           color_scheme="red", variant="soft", width="100%", margin_bottom="0.75em"),
                rx.box(),
            ),
            rx.grid(
                rx.box(
                    rx.text("Nome *", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(value=S.nc_nome, on_change=S.set_nc_nome,
                             placeholder="Apelido da conta", width="100%"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Banco *", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(value=S.nc_banco, on_change=S.set_nc_banco,
                             placeholder="Ex: Caixa, Bradesco", width="100%"),
                    width="100%",
                ),
                columns="2", spacing="3", width="100%",
            ),
            rx.grid(
                rx.box(
                    rx.text("Agência", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(value=S.nc_agencia, on_change=S.set_nc_agencia,
                             placeholder="0000", width="100%"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Número da Conta", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(value=S.nc_numero_conta, on_change=S.set_nc_numero_conta,
                             placeholder="00000-0", width="100%"),
                    width="100%",
                ),
                columns="2", spacing="3", width="100%", margin_top="0.5em",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button("Cancelar", variant="soft", color_scheme="gray",
                          on_click=S.set_v_new_conta_open(False)),
                rx.button("Salvar Conta", color_scheme="green", on_click=S.save_new_conta_inline),
                spacing="2", margin_top="1em",
            ),
            max_width="520px",
        ),
        open=S.v_new_conta_open,
        on_open_change=S.set_v_new_conta_open,
    )


def _venda_form() -> rx.Component:
    S = EstoqueState
    return rx.vstack(
        rx.cond(
            S.v_error != "",
            rx.callout(S.v_error, icon="triangle-alert", color_scheme="red", variant="soft", width="100%"),
            rx.box(),
        ),
        rx.box(
            rx.text("Local / Produto *", size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
            rx.cond(
                S.estoque_display_opcoes.length() > 0,
                rx.select(
                    S.estoque_display_opcoes,
                    value=S.v_estoque_display,
                    on_change=S.set_v_estoque_display,
                    placeholder="Selecionar local e produto...",
                    width="100%",
                ),
                rx.callout(
                    "Nenhum local ou produto cadastrado.",
                    icon="info", color_scheme="gray", variant="soft", size="1",
                ),
            ),
            width="100%",
        ),
        rx.cond(S.v_aviso_saldo != "",
                rx.callout(S.v_aviso_saldo, icon="info", color_scheme="amber", variant="soft",
                           size="1", width="100%"),
                rx.fragment()),
        rx.grid(
            _form_field(
                "Data da Venda",
                rx.input(type="date", value=S.v_data, on_change=S.set_v_data, width="100%"),
            ),
            _form_field(
                "Quantidade Vendida",
                rx.input(placeholder="0", value=S.v_quantidade, on_change=S.set_v_quantidade, width="100%"),
            ),
            _form_field(
                "Nota Fiscal (opcional)",
                rx.input(placeholder="Nº da nota", value=S.v_nota_fiscal,
                         on_change=S.set_v_nota_fiscal, width="100%"),
            ),
            columns="3", spacing="3", width="100%",
        ),
        _form_field(
            "Cotação de Venda (R$ por unidade)",
            rx.input(placeholder="0,00", value=S.v_cotacao, on_change=S.set_v_cotacao, width="100%"),
        ),
        rx.grid(
            _form_field(
                "Frete (R$)",
                rx.input(placeholder="0,00", value=S.v_frete, on_change=S.set_v_frete, width="100%"),
            ),
            _form_field(
                "Impostos (R$)",
                rx.input(placeholder="0,00", value=S.v_impostos, on_change=S.set_v_impostos, width="100%"),
            ),
            _form_field(
                "Taxa de Armazenagem (R$)",
                rx.input(placeholder="0,00", value=S.v_taxa_armazenagem,
                         on_change=S.set_v_taxa_armazenagem, width="100%"),
            ),
            columns="3", spacing="3", width="100%",
        ),
        rx.box(
            rx.text("Conta de Destino *", size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
            rx.hstack(
                rx.cond(
                    S.conta_display_opcoes.length() > 0,
                    rx.select(
                        S.conta_display_opcoes,
                        value=S.v_conta_display,
                        on_change=S.set_v_conta_display,
                        placeholder="Selecionar conta...",
                        width="100%",
                    ),
                    rx.input(placeholder="Nenhuma conta cadastrada", read_only=True, width="100%", color="#94a3b8"),
                ),
                rx.button(
                    rx.icon("plus", size=14), "Nova",
                    on_click=S.open_new_conta_inline,
                    variant="soft", color_scheme="green", size="2", flex_shrink="0",
                ),
                spacing="2", width="100%",
            ),
            _nova_conta_dialog(),
            width="100%",
        ),
        _form_field(
            "Observação",
            rx.text_area(
                placeholder="Observações sobre esta venda...",
                value=S.v_observacao, on_change=S.set_v_observacao, width="100%", rows="2",
            ),
        ),
        rx.card(
            rx.hstack(
                rx.vstack(
                    rx.text("Valor Bruto", size="1", color="#64748b"),
                    rx.text(S.v_valor_bruto_fmt, size="3", font_weight="600"),
                    spacing="0",
                ),
                rx.spacer(),
                rx.vstack(
                    rx.text("Valor Líquido (a receber)", size="1", color="#64748b"),
                    rx.text(S.v_valor_liquido_fmt, size="4", font_weight="700", color="#16a34a"),
                    spacing="0", align="end",
                ),
                width="100%", align="center",
            ),
            background="#f8fafc", padding="0.75em 1em", width="100%",
        ),
        spacing="3", width="100%",
    )


def _grafico_saldo_card() -> rx.Component:
    S = EstoqueState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text("Evolução do Saldo em Estoque", size="3", font_weight="600", color="#1e293b"),
                rx.spacer(),
                rx.icon("chart-line", size=16, color="#3b82f6"),
                width="100%", align="center",
            ),
            rx.cond(
                S.grafico_pontos.length() > 0,
                rx.plotly(data=S.fig_saldo, height="100%", width="100%", use_resize_observer=True),
                rx.center(
                    rx.text("Nenhuma movimentação no período.", size="2", color="#94a3b8"),
                    height="100%", width="100%",
                ),
            ),
            spacing="2", width="100%", height="100%",
        ),
        background="white", padding="1em", width="100%", height="380px",
    )


def _producao_dialog() -> rx.Component:
    S = EstoqueState
    return rx.dialog.root(
        rx.dialog.trigger(
            rx.button(rx.icon("plus", size=16), "Entrada Manual",
                      on_click=S.open_new, color_scheme="amber", variant="soft"),
        ),
        rx.dialog.content(
            rx.dialog.title("Entrada Manual no Estoque"),
            rx.text("Use para produtos que não passam por lote de beneficiamento (ex: milho, "
                    "café comprado, saldo inicial). O café colhido entra pela página Colheita.",
                    size="1", color="#64748b", margin_bottom="0.75em"),
            _producao_form(),
            rx.hstack(
                rx.spacer(),
                rx.button("Cancelar", variant="soft", color_scheme="gray", on_click=S.close_dialog),
                rx.button("Salvar", on_click=S.save, color_scheme="green"),
                spacing="2",
                margin_top="1em",
            ),
            max_width="560px",
        ),
        open=S.dialog_open,
        on_open_change=S.set_dialog_open,
    )


def _venda_dialog() -> rx.Component:
    S = EstoqueState
    return rx.dialog.root(
        rx.dialog.trigger(
            rx.button(rx.icon("plus", size=16), "Nova Venda",
                      on_click=S.open_new_venda, color_scheme="green"),
        ),
        rx.dialog.content(
            rx.dialog.title("Venda da Produção"),
            _venda_form(),
            rx.hstack(
                rx.spacer(),
                rx.button("Cancelar", variant="soft", color_scheme="gray", on_click=S.close_venda_dialog),
                rx.button("Salvar", on_click=S.save_venda, color_scheme="green"),
                spacing="2",
                margin_top="1em",
            ),
            max_width="560px",
        ),
        open=S.venda_dialog_open,
        on_open_change=S.set_venda_dialog_open,
    )


def _transf_dialog() -> rx.Component:
    S = EstoqueState
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title(rx.cond(S.editing_transf_id > 0, "Editar Transferência",
                                    "Transferência entre Locais")),
            rx.vstack(
                rx.cond(S.t_error != "",
                        rx.callout(S.t_error, icon="triangle-alert", color_scheme="red",
                                   variant="soft", width="100%"),
                        rx.box()),
                _form_field(
                    "Origem / Produto *",
                    rx.cond(
                        S.estoque_display_opcoes.length() > 0,
                        rx.select(S.estoque_display_opcoes, value=S.t_estoque_display,
                                  on_change=S.set_t_estoque_display,
                                  placeholder="Selecionar local de origem e produto...", width="100%"),
                        rx.callout("Nenhum local com saldo disponível.", icon="info",
                                   color_scheme="gray", variant="soft", size="1"),
                    ),
                ),
                _form_field(
                    "Destino *",
                    rx.select(S.local_display_opcoes, value=S.t_destino_display,
                              on_change=S.set_t_destino_display,
                              placeholder="Selecionar local de destino...", width="100%"),
                ),
                rx.grid(
                    _form_field("Data *", rx.input(type="date", value=S.t_data,
                                                   on_change=S.set_t_data, width="100%")),
                    _form_field("Quantidade *", rx.hstack(
                        rx.input(placeholder="0", value=S.t_quantidade,
                                 on_change=S.set_t_quantidade, width="100%"),
                        rx.button("Tudo", size="1", variant="soft", color_scheme="gray",
                                  on_click=S.transferir_tudo),
                        spacing="1", width="100%", align="center",
                    )),
                    columns="2", spacing="3", width="100%",
                ),
                _form_field("Observação", rx.input(placeholder="Ex: caminhão, romaneio...",
                                                   value=S.t_observacao,
                                                   on_change=S.set_t_observacao, width="100%")),
                spacing="3", width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button("Cancelar", variant="soft", color_scheme="gray",
                          on_click=S.set_t_dialog_open(False)),
                rx.button("Salvar", color_scheme="blue", on_click=S.save_transf),
                spacing="2", margin_top="1em",
            ),
            max_width="560px",
        ),
        open=S.t_dialog_open,
        on_open_change=S.set_t_dialog_open,
    )


def _composicao_row(r: ComposicaoRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.vstack(
            rx.text(r.titulo, size="2", font_weight="600"),
            rx.text(r.detalhe, size="1", color="#64748b"),
            spacing="0",
        )),
        rx.table.cell(rx.text(r.quantidade_fmt, size="2", font_weight="700", white_space="nowrap"),
                      text_align="right"),
        rx.table.cell(rx.text(r.participacao_fmt, size="2", color="#475569"), text_align="right"),
        rx.table.cell(rx.text(r.composicao_fmt, size="2", color="#475569")),
    )


def _composicao_card() -> rx.Component:
    S = EstoqueState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text("Composição do Estoque", size="3", font_weight="600", color="#1e293b"),
                rx.spacer(),
                rx.segmented_control.root(
                    rx.foreach(VISOES_ESTOQUE, lambda v: rx.segmented_control.item(v, value=v)),
                    value=S.visao_estoque, on_change=S.set_visao_estoque, size="1",
                ),
                width="100%", align="center",
            ),
            rx.cond(
                S.composicao.length() > 0,
                rx.table.root(
                    rx.table.header(rx.table.row(
                        rx.table.column_header_cell(
                            rx.match(S.visao_estoque, ("Por safra", "Safra"), ("Por local", "Local"),
                                     "Produto"), color="#334155"),
                        rx.table.column_header_cell("Saldo", color="#334155", text_align="right"),
                        rx.table.column_header_cell("% do produto", color="#334155", text_align="right"),
                        rx.table.column_header_cell(
                            rx.cond(S.visao_estoque == "Por safra", "Onde está", "Safras"),
                            color="#334155"),
                    )),
                    rx.table.body(rx.foreach(S.composicao, _composicao_row)),
                    width="100%", size="1",
                ),
                rx.text("Sem estoque disponível.", size="2", color="#94a3b8"),
            ),
            rx.text("A safra é atribuída automaticamente: cada entrada leva a safra do lote, e "
                    "transferências e vendas retiram sempre da safra mais antiga do local.",
                    size="1", color="#94a3b8"),
            spacing="2", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
    )


def _aguardando_card() -> rx.Component:
    S = EstoqueState
    return rx.cond(
        S.aguardando.length() > 0,
        rx.callout(
            rx.vstack(
                rx.text("Aguardando retirada nos secadores", font_weight="600"),
                rx.foreach(
                    S.aguardando,
                    lambda e: rx.hstack(
                        rx.text(e.local_nome + " — " + e.produto + ": " + e.saldo_fmt, size="2"),
                        rx.cond(e.safras_fmt != "",
                                rx.text("(" + e.safras_fmt + ")", size="1", color="#92400e"),
                                rx.fragment()),
                        rx.button(rx.icon("arrow-left-right", size=12), "Transferir", size="1",
                                  variant="soft", color_scheme="blue",
                                  on_click=S.open_new_transf(e.id_local)),
                        spacing="3", align="center",
                    ),
                ),
                spacing="1", align="start",
            ),
            icon="package-open", color_scheme="amber", variant="soft", width="100%",
        ),
        rx.fragment(),
    )


def _extrato_card() -> rx.Component:
    S = EstoqueState
    _hidden = rx.cond(S.show_all, "table-cell", "none")
    return rx.card(
        rx.table.root(
            rx.table.header(
                rx.table.row(
                    rx.table.column_header_cell("ID", color="#334155", display=_hidden),
                    _sort_th("Data", "data"),
                    _sort_th("Tipo", "tipo"),
                    _sort_th("Produto", "produto"),
                    _sort_th("Nota Fiscal", "nota_fiscal"),
                    _sort_th("Movimento", "quantidade"),
                    _sort_th("Saldo Após", "saldo_apos"),
                    _sort_th("Valor Líquido", "valor_liquido"),
                    _sort_th("Local de Estoque", "local_estoque"),
                    _sort_th("Conta Destino", "conta_destino"),
                    rx.table.column_header_cell("Observação", color="#334155", display=_hidden),
                    rx.table.column_header_cell(""),
                )
            ),
            rx.table.body(rx.foreach(S.movimentos, _movimento_row)),
            width="100%",
        ),
        rx.cond(
            S.movimentos.length() == 0,
            rx.center(rx.text("Nenhuma movimentação encontrada.", size="2", color="#94a3b8"), padding="1.5em"),
            rx.fragment(),
        ),
        width="100%",
        background="white",
        overflow_x="auto",
    )


def estoque_page() -> rx.Component:
    S = EstoqueState
    return page_layout(
        rx.vstack(
            _barra_visao(),
            _resumo_row(),
            rx.hstack(
                rx.text("Movimentações de Estoque", size="4", font_weight="600", color="#1e293b"),
                rx.spacer(),
                rx.button(
                    rx.cond(S.show_all, rx.icon("eye-off", size=14), rx.icon("eye", size=14)),
                    rx.cond(S.show_all, "Visão Resumida", "Visão Completa"),
                    on_click=S.toggle_show_all,
                    variant="soft", color_scheme="gray", size="2",
                ),
                _producao_dialog(),
                rx.button(rx.icon("arrow-left-right", size=16), "Transferência",
                          on_click=S.open_new_transf_vazia, color_scheme="blue"),
                _venda_dialog(),
                width="100%", align="center", margin_top="0.5em",
            ),
            rx.cond(
                S.page_error != "",
                rx.callout(
                    rx.hstack(
                        rx.text(S.page_error),
                        rx.spacer(),
                        rx.icon_button(rx.icon("x", size=14), variant="ghost", color_scheme="red",
                                       size="1", on_click=S.fechar_page_error),
                        width="100%", align="center",
                    ),
                    icon="triangle-alert", color_scheme="red", variant="soft", width="100%",
                ),
                rx.box(),
            ),
            _aguardando_card(),
            _composicao_card(),
            _transf_dialog(),
            _filtros_panel(),
            _grafico_saldo_card(),
            _extrato_card(),
            rx.text(
                "\"Saldo Após\" é o saldo do produto no que está selecionado no topo (local, "
                "cultura e safra), considerando todo o histórico (mesmo fora do período "
                "filtrado); o saldo de cada local está no quadro Composição do Estoque. Saldo "
                "negativo indica venda adiantada, ainda sem a entrada do café. Com uma safra "
                "selecionada, cada movimentação mostra só a parte daquela safra. Transferências "
                "não mudam o saldo total, só o dos locais. "
                "Entradas manuais são registradas por mês e entram no extrato no dia 01 do mês.",
                size="1", color="#94a3b8",
            ),
            spacing="3",
            width="100%",
        ),
        title="Estoque e Vendas",
    )
