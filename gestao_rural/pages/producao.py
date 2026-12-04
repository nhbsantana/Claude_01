import datetime
from typing import Dict, List, Tuple

import plotly.graph_objects as go
from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import Producao, Venda, Conta, Receita, ClassificacaoOpcoes, LocalEstoque
from gestao_rural.components.layout import page_layout
from gestao_rural.components.confirmar import botao_excluir
from gestao_rural.money_mask import format_money_mask, money_str_to_float, float_to_money_mask
from gestao_rural.cotacoes import cotacao_para, FONTE_LABEL
from gestao_rural.pages.dashboard import CHART_COLORS


def _fmt(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_qtd(v: float) -> str:
    """Quantidade com até 3 casas decimais, no formato brasileiro (1.234,5)."""
    s = f"{v:,.3f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _safe_float(s: str) -> float:
    try:
        return float((s or "0").replace(",", "."))
    except ValueError:
        return 0.0


# ── Pydantic models ────────────────────────────────────────────────────────────

class MovimentoRecord(BaseModel):
    """Linha do extrato: uma entrada de produção ou uma venda."""
    tipo: str = ""  # "producao" | "venda"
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


class EstoqueOpcao(BaseModel):
    """Saldo disponível de um produto/unidade em um local (opção do formulário de venda)."""
    id_local: int = 0
    local_nome: str = ""
    produto: str = ""
    unidade: str = ""
    saldo: float = 0.0


class ContaOpcao(BaseModel):
    id: int = 0
    nome: str = ""
    banco: str = ""
    numero_conta: str = ""


SEM_LOCAL = "Sem local"

ChaveEstoque = Tuple[int, str, str]  # (id_local, produto, unidade)


def _estoque_label(e: EstoqueOpcao) -> str:
    return f"{e.local_nome} — {e.produto} — saldo {_fmt_qtd(e.saldo)} {e.unidade}"


def _saldos_por_local(
    producoes: List[Producao],
    vendas: List[Venda],
    ignorar_producao_id: int = 0,
    ignorar_venda_id: int = 0,
) -> Dict[ChaveEstoque, float]:
    """Saldo atual por (local, produto, unidade): produções menos vendas.

    `ignorar_*` exclui um registro do cálculo (usado ao editar, para devolver ao saldo
    a quantidade do próprio registro).
    """
    saldos: Dict[ChaveEstoque, float] = {}
    for p in producoes:
        if ignorar_producao_id and p.id_producao == ignorar_producao_id:
            continue
        k = (p.id_local or 0, p.produto, p.unidade)
        saldos[k] = saldos.get(k, 0.0) + p.quantidade
    for v in vendas:
        if ignorar_venda_id and v.id_venda == ignorar_venda_id:
            continue
        k = (v.id_local or 0, v.produto, v.unidade)
        saldos[k] = saldos.get(k, 0.0) - v.quantidade
    return {k: round(q, 3) for k, q in saldos.items()}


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


TIPO_OPCOES = ["Todos", "Produção", "Venda"]


# ── State ──────────────────────────────────────────────────────────────────────

class ProducaoState(AuthState):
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
    filtro_local_display: str = ""

    resumo_estoque: List[ResumoProdutoRecord] = []
    valor_total_estoque_fmt: str = ""

    mov_sort_col: str = "data"
    mov_sort_asc: bool = False
    show_all: bool = False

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
    def local_filtro_opcoes(self) -> List[str]:
        return ["Todos os locais", *self.local_display_opcoes]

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
        self.locais = [LocalOpcao(id=r.id_local or 0, nome=r.nome) for r in rows]

    def _nomes_locais(self) -> Dict[int, str]:
        nomes = {loc.id: loc.nome for loc in self.locais}
        nomes[0] = SEM_LOCAL
        return nomes

    def _load_estoque_disponivel(self, ignorar_venda_id: int = 0):
        """Opções do formulário de venda: um item por (local, produto, unidade) com saldo > 0."""
        with rx.session() as session:
            producoes = session.exec(select(Producao)).all()
            vendas = session.exec(select(Venda)).all()
        saldos = _saldos_por_local(producoes, vendas, ignorar_venda_id=ignorar_venda_id)
        nomes = self._nomes_locais()
        opcoes = [
            EstoqueOpcao(id_local=id_local, local_nome=nomes.get(id_local, SEM_LOCAL),
                         produto=produto, unidade=unidade, saldo=saldo)
            for (id_local, produto, unidade), saldo in saldos.items()
            if saldo > 0
        ]
        self.estoque_disponivel = sorted(opcoes, key=lambda e: (e.local_nome, e.produto, e.unidade))

    def _load_movimentos(self):
        """Monta o extrato cronológico de produções e vendas com o saldo após cada movimentação.

        Os saldos (por produto e por produto no local) são sempre calculados sobre o histórico
        completo e só depois os filtros são aplicados, para que o saldo exibido continue correto.
        """
        with rx.session() as session:
            producoes = session.exec(select(Producao)).all()
            vendas = session.exec(select(Venda)).all()
        nomes = self._nomes_locais()

        # (data_ord, prioridade, id, tipo, registro) — no mesmo dia a produção entra antes da venda
        eventos = [((p.data or "")[:7] + "-01", 0, p.id_producao or 0, "producao", p) for p in producoes]
        eventos += [(v.data or "", 1, v.id_venda or 0, "venda", v) for v in vendas]
        eventos.sort(key=lambda e: (e[0], e[1], e[2]))

        saldos: dict = {}
        saldos_local: dict = {}
        todos: List[MovimentoRecord] = []
        for seq, (data_ord, _, rec_id, tipo, r) in enumerate(eventos):
            id_local = r.id_local or 0
            if tipo == "producao":
                qtd = r.quantidade
                valor_liquido = 0.0
                valor_liquido_fmt = ""
                conta = ""
                id_conta = 0
            else:
                qtd = -r.quantidade
                valor_liquido = r.valor_liquido
                valor_liquido_fmt = _fmt(r.valor_liquido)
                conta = r.conta_destino
                id_conta = r.id_conta_destino or 0
            key = (r.produto, r.unidade)
            key_local = (id_local, r.produto, r.unidade)
            saldos[key] = round(saldos.get(key, 0.0) + qtd, 3)
            saldos_local[key_local] = round(saldos_local.get(key_local, 0.0) + qtd, 3)
            sinal = "+" if qtd >= 0 else "−"
            todos.append(MovimentoRecord(
                tipo=tipo,
                id=rec_id,
                seq=seq,
                data=r.data,
                data_ord=data_ord,
                produto=r.produto,
                unidade=r.unidade,
                quantidade=qtd,
                quantidade_fmt=f"{sinal}{_fmt_qtd(abs(qtd))} {r.unidade}",
                saldo_apos=saldos[key],
                saldo_apos_fmt=f"{_fmt_qtd(saldos[key])} {r.unidade}",
                saldo_local=saldos_local[key_local],
                saldo_local_fmt=f"{_fmt_qtd(saldos_local[key_local])} {r.unidade}",
                valor_liquido=valor_liquido,
                valor_liquido_fmt=valor_liquido_fmt,
                conta_destino=conta,
                id_conta=id_conta,
                id_local=id_local,
                local_estoque=nomes.get(id_local, r.local_estoque or SEM_LOCAL),
                nota_fiscal=r.nota_fiscal or "",
                observacao=r.observacao,
            ))

        def no_periodo(m: MovimentoRecord) -> bool:
            mes = m.data_ord[:7]
            if self.filtro_data_inicio and mes < self.filtro_data_inicio:
                return False
            if self.filtro_data_fim and mes > self.filtro_data_fim:
                return False
            return not self.filtro_produto or m.produto == self.filtro_produto

        visiveis = [m for m in todos if no_periodo(m)]

        # Gráfico: evolução do saldo no período/produto filtrados (ignora os demais filtros)
        self.grafico_pontos = [
            {
                "serie": f"{m.produto} ({m.unidade})",
                "x": m.data_ord,
                "y": m.saldo_apos,
                "texto": f"{m.quantidade_fmt} → saldo {m.saldo_apos_fmt}",
            }
            for m in visiveis
        ]

        if self.filtro_tipo == "Produção":
            visiveis = [m for m in visiveis if m.tipo == "producao"]
        elif self.filtro_tipo == "Venda":
            visiveis = [m for m in visiveis if m.tipo == "venda"]
        if self.filtro_id_local:
            visiveis = [m for m in visiveis if m.id_local == self.filtro_id_local]
        nf = self.filtro_nota_fiscal.strip().lower()
        if nf:
            visiveis = [m for m in visiveis if nf in m.nota_fiscal.lower()]
        if self.filtro_id_conta:
            visiveis = [m for m in visiveis if m.tipo == "venda" and m.id_conta == self.filtro_id_conta]

        self.movimentos = visiveis
        self._apply_sort()
        self._load_resumo_estoque(producoes, vendas)

    def _load_resumo_estoque(self, producoes: List[Producao], vendas: List[Venda]):
        nomes = self._nomes_locais()
        por_produto: Dict[Tuple[str, str], float] = {}
        por_local: Dict[Tuple[str, str], List[Tuple[str, float]]] = {}
        for (id_local, produto, unidade), saldo in _saldos_por_local(producoes, vendas).items():
            if saldo == 0:
                continue
            key = (produto, unidade)
            por_produto[key] = por_produto.get(key, 0.0) + saldo
            por_local.setdefault(key, []).append((nomes.get(id_local, SEM_LOCAL), saldo))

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

    def _saldo_negativo_sem(self, ignorar_producao_id: int, nova: Producao = None) -> str:
        """Verifica se remover/alterar uma produção deixaria algum local com saldo negativo.

        Retorna a mensagem de erro, ou "" se estiver tudo certo.
        """
        with rx.session() as session:
            producoes = list(session.exec(select(Producao)).all())
            vendas = session.exec(select(Venda)).all()
        if nova is not None:
            producoes.append(nova)
        saldos = _saldos_por_local(producoes, vendas, ignorar_producao_id=ignorar_producao_id)
        nomes = self._nomes_locais()
        for (id_local, produto, unidade), saldo in saldos.items():
            if saldo < 0:
                return (
                    f"Operação não permitida: o saldo de {produto} em {nomes.get(id_local, SEM_LOCAL)} "
                    f"ficaria negativo ({_fmt_qtd(saldo)} {unidade}), pois já há vendas registradas."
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

    def open_new(self):
        self.editing_id = 0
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
        self.dialog_open = True

    def open_edit(self, rec_id: int):
        with rx.session() as session:
            rec = session.get(Producao, rec_id)
        if not rec:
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
        self.dialog_open = True

    def open_edit_movimento(self, tipo: str, rec_id: int):
        if tipo == "producao":
            self.open_edit(rec_id)
        else:
            self.open_edit_venda(rec_id)

    def delete_movimento(self, tipo: str, rec_id: int):
        if tipo == "producao":
            self.delete(rec_id)
        else:
            self.delete_venda(rec_id)

    def close_dialog(self):
        self.dialog_open = False

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def set_f_data(self, v: str): self.f_data = v
    def set_f_produto(self, v: str): self.f_produto = v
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
    def set_filtro_produto(self, v: str): self.filtro_produto = v
    def set_filtro_tipo(self, v: str): self.filtro_tipo = v
    def set_filtro_nota_fiscal(self, v: str): self.filtro_nota_fiscal = v

    def set_filtro_local_display(self, v: str):
        self.filtro_local_display = v
        self.filtro_id_local = next((loc.id for loc in self.locais if loc.nome == v), 0)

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
        self.filtro_produto = ""
        self.filtro_tipo = "Todos"
        self.filtro_id_conta = 0
        self.filtro_conta_display = ""
        self.filtro_nota_fiscal = ""
        self.filtro_id_local = 0
        self.filtro_local_display = ""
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
            session.add(rec)
            session.commit()
        self.f_error = ""
        self.dialog_open = False
        self._load_movimentos()

    def delete(self, rec_id: int):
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
        self._load_estoque_disponivel()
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
        self._load_estoque_disponivel(ignorar_venda_id=venda_id)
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
            producoes = session.exec(select(Producao)).all()
            vendas = session.exec(select(Venda)).all()
        saldos = _saldos_por_local(producoes, vendas, ignorar_venda_id=self.editing_venda_id)
        disponivel = saldos.get((self.v_id_local, self.v_produto, self.v_unidade), 0.0)
        local_nome = self._nomes_locais().get(self.v_id_local, SEM_LOCAL)
        if quantidade > disponivel + 1e-9:
            self.v_error = (
                f"Saldo insuficiente em {local_nome}: disponível {_fmt_qtd(disponivel)} {self.v_unidade} "
                f"de {self.v_produto}."
            )
            return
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
        self._load_movimentos()


# ── UI ──────────────────────────────────────────────────────────────────────────

def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _novo_local_dialog() -> rx.Component:
    S = ProducaoState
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
    S = ProducaoState
    return rx.vstack(
        rx.cond(
            S.f_error != "",
            rx.callout(S.f_error, icon="triangle-alert", color_scheme="red", variant="soft", width="100%"),
            rx.box(),
        ),
        rx.grid(
            _form_field(
                "Mês/Ano",
                rx.input(type="month", value=ProducaoState.f_data,
                         on_change=ProducaoState.set_f_data, width="100%"),
            ),
            _form_field(
                "Produto",
                rx.select(
                    ProducaoState.opcoes_produto,
                    value=ProducaoState.f_produto,
                    on_change=ProducaoState.set_f_produto,
                    placeholder="Selecionar...",
                    width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Quantidade",
                rx.input(placeholder="0", value=ProducaoState.f_quantidade,
                         on_change=ProducaoState.set_f_quantidade, width="100%"),
            ),
            _form_field(
                "Unidade",
                rx.select(
                    ProducaoState.opcoes_unidade,
                    value=ProducaoState.f_unidade,
                    on_change=ProducaoState.set_f_unidade,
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
        _form_field(
            "Nota Fiscal (opcional)",
            rx.input(placeholder="Nº da nota", value=S.f_nota_fiscal,
                     on_change=S.set_f_nota_fiscal, width="100%"),
        ),
        _form_field(
            "Observação",
            rx.text_area(
                placeholder="Observações sobre esta produção...",
                value=ProducaoState.f_observacao,
                on_change=ProducaoState.set_f_observacao,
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
                ProducaoState.mov_sort_col == col,
                rx.cond(
                    ProducaoState.mov_sort_asc,
                    rx.icon("chevron-up", size=11, color="#3b82f6"),
                    rx.icon("chevron-down", size=11, color="#3b82f6"),
                ),
                rx.icon("chevrons-up-down", size=11, color="#cbd5e1"),
            ),
            spacing="1", align="center",
        ),
        cursor="pointer",
        on_click=ProducaoState.set_mov_sort(col),
        _hover={"background": "#f1f5f9"},
        user_select="none",
    )


def _movimento_row(rec: MovimentoRecord) -> rx.Component:
    _hidden = rx.cond(ProducaoState.show_all, "table-cell", "none")
    is_prod = rec.tipo == "producao"
    return rx.table.row(
        rx.table.cell(rx.text(rec.id.to_string(), size="1", color="#94a3b8"), display=_hidden),
        rx.table.cell(rx.text(rec.data, size="2", white_space="nowrap")),
        rx.table.cell(
            rx.cond(
                is_prod,
                rx.badge(rx.icon("arrow-down-to-line", size=12), "Produção",
                         variant="soft", color_scheme="green", size="1"),
                rx.badge(rx.icon("arrow-up-from-line", size=12), "Venda",
                         variant="soft", color_scheme="red", size="1"),
            )
        ),
        rx.table.cell(rx.badge(rec.produto, variant="soft", color_scheme="amber", size="1")),
        rx.table.cell(
            rx.cond(
                rec.nota_fiscal != "",
                rx.text(rec.nota_fiscal, size="2", color="#475569", white_space="nowrap"),
                rx.text("—", size="1", color="#cbd5e1"),
            )
        ),
        rx.table.cell(
            rx.text(rec.quantidade_fmt, size="2", font_weight="500", white_space="nowrap",
                    color=rx.cond(is_prod, "#16a34a", "#dc2626"))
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
        rx.table.cell(
            rx.text(rec.saldo_local_fmt, size="2", font_weight="600", white_space="nowrap",
                    color=rx.cond(rec.saldo_local < 0, "#dc2626", "#475569"))
        ),
        rx.table.cell(rx.text(rec.conta_destino, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.observacao, size="2", color="#475569"), display=_hidden),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost", color_scheme="blue", size="1",
                    on_click=ProducaoState.open_edit_movimento(rec.tipo, rec.id),
                ),
                botao_excluir(
                    ProducaoState.delete_movimento(rec.tipo, rec.id),
                    "Excluir movimentação",
                    rec.produto + " (" + rec.quantidade_fmt + " " + rec.unidade + ")",
                ),
                spacing="1",
            )
        ),
    )


def _filtros_panel() -> rx.Component:
    S = ProducaoState
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Filtros", size="2", font_weight="600", color="#1e293b"),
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
                    rx.text("Produto", size="1", color="#475569", margin_bottom="3px"),
                    rx.select(
                        S.opcoes_produto,
                        value=S.filtro_produto,
                        on_change=S.set_filtro_produto,
                        placeholder="Todos", width="100%", size="2",
                    ),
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
                    rx.text("Local", size="1", color="#475569", margin_bottom="3px"),
                    rx.select(
                        S.local_filtro_opcoes, value=S.filtro_local_display,
                        on_change=S.set_filtro_local_display, placeholder="Todos os locais",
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
                columns="4", spacing="3", width="100%",
            ),
            spacing="3", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
    )


def _resumo_card(title: str, icon: str, color: str, linhas: rx.Component) -> rx.Component:
    S = ProducaoState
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
    S = ProducaoState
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
    S = ProducaoState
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
    S = ProducaoState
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
                    "Nenhum local com saldo disponível.",
                    icon="info", color_scheme="gray", variant="soft", size="1",
                ),
            ),
            width="100%",
        ),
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
    S = ProducaoState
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
    S = ProducaoState
    return rx.dialog.root(
        rx.dialog.trigger(
            rx.button(rx.icon("plus", size=16), "Nova Produção",
                      on_click=S.open_new, color_scheme="amber"),
        ),
        rx.dialog.content(
            rx.dialog.title("Controle de Produção"),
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
    S = ProducaoState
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


def _extrato_card() -> rx.Component:
    S = ProducaoState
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
                    _sort_th("Saldo no Local", "saldo_local"),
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


def producao_page() -> rx.Component:
    S = ProducaoState
    return page_layout(
        rx.vstack(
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
            _filtros_panel(),
            _grafico_saldo_card(),
            _extrato_card(),
            rx.text(
                "\"Saldo Após\" é o saldo do produto somando todos os locais; \"Saldo no Local\" é o "
                "saldo do produto naquele local. Ambos consideram todo o histórico (mesmo fora do "
                "período filtrado). Produções são registradas por mês e entram no extrato no dia 01 do mês.",
                size="1", color="#94a3b8",
            ),
            spacing="3",
            width="100%",
        ),
        title="Controle de Produção",
    )
