"""Saldos de estoque por (local, produto, unidade).

Saldo = entradas de produção - vendas - transferências de saída + transferências de entrada.
"""

from typing import Dict, Iterable, List, Tuple

from sqlmodel import select

from gestao_rural.models import Producao, Transferencia, Venda

ChaveEstoque = Tuple[int, str, str]  # (id_local, produto, unidade)


def saldos_por_local(
    producoes: Iterable[Producao],
    vendas: Iterable[Venda],
    transferencias: Iterable[Transferencia] = (),
    ignorar_producao_id: int = 0,
    ignorar_venda_id: int = 0,
    ignorar_transferencia_id: int = 0,
) -> Dict[ChaveEstoque, float]:
    """`ignorar_*` exclui um registro do cálculo (usado ao editar, para devolver ao saldo
    a quantidade do próprio registro)."""
    saldos: Dict[ChaveEstoque, float] = {}

    def soma(k: ChaveEstoque, q: float):
        saldos[k] = saldos.get(k, 0.0) + q

    for p in producoes:
        if not (ignorar_producao_id and p.id_producao == ignorar_producao_id):
            soma((p.id_local or 0, p.produto, p.unidade), p.quantidade)
    for v in vendas:
        if not (ignorar_venda_id and v.id_venda == ignorar_venda_id):
            soma((v.id_local or 0, v.produto, v.unidade), -v.quantidade)
    for t in transferencias:
        if not (ignorar_transferencia_id and t.id_transferencia == ignorar_transferencia_id):
            soma((t.id_origem or 0, t.produto, t.unidade), -t.quantidade)
            soma((t.id_destino or 0, t.produto, t.unidade), t.quantidade)
    return {k: round(q, 3) for k, q in saldos.items()}


def saldos_que_ficariam_negativos(
    antes: Dict[ChaveEstoque, float], depois: Dict[ChaveEstoque, float],
) -> List[Tuple[ChaveEstoque, float]]:
    """Saldos que a operação deixaria negativos (ou mais negativos do que já estavam).

    Saldos que já estavam negativos e não pioram não bloqueiam a operação, para que um
    problema antigo em outro produto/local não impeça mexer no restante do estoque.
    """
    return [(k, v) for k, v in depois.items() if v < 0 and v < antes.get(k, 0.0) - 1e-9]


def carregar_movimentos(session) -> Tuple[List[Producao], List[Venda], List[Transferencia]]:
    return (
        list(session.exec(select(Producao)).all()),
        list(session.exec(select(Venda)).all()),
        list(session.exec(select(Transferencia)).all()),
    )


# ── Composição por safra (automática: a safra mais antiga sai primeiro) ─────────────

Alocacao = List[Tuple[int, float]]  # [(id_safra, quantidade)]; id_safra 0 = sem safra


def data_ordem_producao(data: str) -> str:
    """Entradas manuais são mensais (AAAA-MM) e contam como dia 01; as de lote têm o dia."""
    return data if len(data or "") == 10 else (data or "")[:7] + "-01"


def eventos_ordenados(producoes, vendas, transferencias) -> list:
    """[(data_ord, prioridade, id, tipo, registro)] em ordem cronológica.

    No mesmo dia: entrada -> transferência -> venda.
    """
    eventos = [(data_ordem_producao(p.data), 0, p.id_producao or 0, "producao", p) for p in producoes]
    eventos += [(t.data or "", 1, t.id_transferencia or 0, "transferencia", t) for t in transferencias]
    eventos += [(v.data or "", 2, v.id_venda or 0, "venda", v) for v in vendas]
    eventos.sort(key=lambda e: (e[0], e[1], e[2]))
    return eventos


def composicao_por_safra(
    producoes, vendas, transferencias, inicio_safra: Dict[int, str],
) -> Tuple[Dict[ChaveEstoque, Dict[int, float]], Dict[Tuple[str, int], Alocacao]]:
    """Distribui o saldo de cada (local, produto, unidade) entre as safras de origem.

    Cada entrada leva a safra (id_safra) como "carimbo". Transferências e vendas retiram
    sempre da safra mais antiga disponível no local (ordem por início da safra; entradas sem
    safra contam como as mais antigas). Na transferência, as safras retiradas da origem
    chegam ao destino.

    Retorna (saldo por chave e safra, safras usadas por movimentação[(tipo, id)]).
    """
    def ordem(id_safra: int) -> str:
        return inicio_safra.get(id_safra, "") if id_safra else ""

    pilhas: Dict[ChaveEstoque, Dict[int, float]] = {}
    alocacoes: Dict[Tuple[str, int], Alocacao] = {}
    # Saídas sem saldo (venda adiantada): [evento, quantidade ainda não coberta]
    deficits: Dict[ChaveEstoque, List[list]] = {}

    def depositar(chave: ChaveEstoque, sid: int, qtd: float):
        """Café que chega cobre primeiro um eventual déficit (saída registrada antes da
        entrada, com data anterior), para o saldo por safra bater com o saldo do local."""
        pilha = pilhas.setdefault(chave, {})
        pendentes = deficits.get(chave, [])
        while qtd > 1e-9 and pendentes and pilha.get(0, 0.0) < -1e-9:
            evento, falta = pendentes[0]
            cobre = min(qtd, falta, -pilha[0])
            pilha[0] += cobre
            qtd -= cobre
            pendentes[0][1] -= cobre
            if pendentes[0][1] <= 1e-9:
                pendentes.pop(0)
            # A saída adiantada passa a ser atribuída à safra do café que a cobriu
            aloc = alocacoes.get(evento, [])
            for i, (s0, q0) in enumerate(aloc):
                if s0 == 0 and q0 > 1e-9:
                    tira = min(q0, cobre)
                    aloc[i] = (0, q0 - tira)
                    aloc.append((sid, tira))
                    break
            alocacoes[evento] = [(a, b) for a, b in aloc if b > 1e-9]
        if qtd > 1e-9:
            pilha[sid] = pilha.get(sid, 0.0) + qtd

    def retirar(chave: ChaveEstoque, qtd: float, evento: Tuple[str, int]) -> Alocacao:
        pilha = pilhas.setdefault(chave, {})
        usado: Alocacao = []
        for sid in sorted((s for s, q in pilha.items() if q > 1e-9), key=lambda s: (ordem(s), s)):
            if qtd <= 1e-9:
                break
            q = min(pilha[sid], qtd)
            pilha[sid] -= q
            qtd -= q
            usado.append((sid, q))
        if qtd > 1e-9:  # saldo insuficiente (venda adiantada): fica negativo até o café chegar
            pilha[0] = pilha.get(0, 0.0) - qtd
            usado.append((0, qtd))
            deficits.setdefault(chave, []).append([evento, qtd])
        return usado

    for _, _, rec_id, tipo, r in eventos_ordenados(producoes, vendas, transferencias):
        if tipo == "producao":
            sid = r.id_safra or 0
            depositar((r.id_local or 0, r.produto, r.unidade), sid, r.quantidade)
            alocacoes[(tipo, rec_id)] = [(sid, r.quantidade)]
        elif tipo == "venda":
            alocacoes[(tipo, rec_id)] = retirar((r.id_local or 0, r.produto, r.unidade), r.quantidade,
                                                (tipo, rec_id))
        else:
            usado = retirar((r.id_origem or 0, r.produto, r.unidade), r.quantidade, (tipo, rec_id))
            alocacoes[(tipo, rec_id)] = usado
            for sid, q in usado:
                depositar((r.id_destino or 0, r.produto, r.unidade), sid, q)

    saldos = {
        k: {s: round(q, 3) for s, q in pilha.items() if abs(q) > 1e-9}
        for k, pilha in pilhas.items()
    }
    return {k: v for k, v in saldos.items() if v}, alocacoes
