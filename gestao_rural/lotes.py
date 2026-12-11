"""Regras dos lotes de beneficiamento: composição por lavoura e distribuição dos resultados.

O total de sacos maduros e as sacas que retornam do secador (contados pelo prestador) são
os valores oficiais. A quantidade de sacos por lavoura serve apenas para dividir esses
totais entre as lavouras do lote:

- todas as lavouras com sacos informados -> proporção dos sacos;
- parte informada, parte não -> as informadas ficam com seus sacos e o restante do total é
  dividido entre as não informadas pela área;
- nenhuma informada -> proporção da área.
"""

from typing import Dict, List


def fracoes_lote(itens: List[dict], sacos_total: float, areas: Dict[int, float]) -> Dict[int, float]:
    """Fração (0 a 1) do lote atribuída a cada lavoura. As frações somam 1.

    itens: [{"id_lavoura": int, "sacos": float}]; sacos <= 0 significa "não sei".
    areas: área (ha) de cada lavoura, usada quando faltam os sacos.
    """
    ids = [int(i["id_lavoura"]) for i in itens if i.get("id_lavoura")]
    if not ids:
        return {}
    sacos = {int(i["id_lavoura"]): float(i.get("sacos") or 0) for i in itens if i.get("id_lavoura")}
    conhecidos = {k: v for k, v in sacos.items() if v > 0}
    desconhecidos = [k for k in ids if k not in conhecidos]

    pesos: Dict[int, float] = dict(conhecidos)
    if desconhecidos:
        restante = max(sacos_total - sum(conhecidos.values()), 0.0)
        if not conhecidos:
            restante = 1.0  # só importa a proporção
        area_desc = sum(max(areas.get(k, 0.0), 0.0) for k in desconhecidos)
        for k in desconhecidos:
            if area_desc > 0:
                pesos[k] = restante * max(areas.get(k, 0.0), 0.0) / area_desc
            else:
                pesos[k] = restante / len(desconhecidos)

    soma = sum(pesos.values())
    if soma <= 0:
        return {k: 1.0 / len(ids) for k in ids}
    return {k: v / soma for k, v in pesos.items()}


def lote_concluido(data_saida: str, sacas_bruto: float) -> bool:
    return bool(data_saida) and sacas_bruto > 0


def pct_proprietario_sugerido(itens: List[dict], fracoes: Dict[int, float]) -> float:
    """Média do % do proprietário das lavouras do lote, ponderada pela fração de cada uma."""
    if not fracoes:
        return 100.0
    pcts = {int(i["id_lavoura"]): float(i.get("pct", 100.0)) for i in itens if i.get("id_lavoura")}
    return sum(f * pcts.get(k, 100.0) for k, f in fracoes.items())


def calcular_resultado(bruto: float, retencao: float, pct: float) -> Dict[str, float]:
    """Líquido = bruto - retenção; proprietário = líquido x pct; meeiros = o restante."""
    liquido = round(bruto - retencao, 3)
    proprietario = round(liquido * pct / 100.0, 3)
    return {"liquido": liquido, "proprietario": proprietario,
            "meeiros": round(liquido - proprietario, 3)}


def distribuir_lote(lote, areas: Dict[int, float]) -> Dict[int, Dict[str, float]]:
    """Divide os números do lote entre as lavouras de origem.

    Sacos, bruto, retenção e líquido seguem a fração de cada lavoura. A parte do proprietário
    respeita o % de cada lavoura (gravado no item do lote) e é ajustada para que a soma
    bata com a produção do proprietário do lote.
    """
    itens = lote.itens or []
    fracoes = fracoes_lote(itens, lote.sacos_maduros, areas)
    concluido = lote_concluido(lote.data_saida, lote.sacas_bruto)
    pcts = {int(i["id_lavoura"]): float(i.get("pct", 100.0)) for i in itens if i.get("id_lavoura")}
    base = {k: lote.sacas_liquido * f * pcts.get(k, 100.0) / 100.0 for k, f in fracoes.items()}
    soma_base = sum(base.values())

    saida: Dict[int, Dict[str, float]] = {}
    for k, f in fracoes.items():
        d = {"sacos": lote.sacos_maduros * f, "bruto": 0.0, "retencao": 0.0, "liquido": 0.0,
             "proprietario": 0.0, "meeiros": 0.0, "concluido": 1.0 if concluido else 0.0}
        if concluido:
            d["bruto"] = lote.sacas_bruto * f
            d["retencao"] = lote.sacas_retencao * f
            d["liquido"] = lote.sacas_liquido * f
            if soma_base > 0:
                d["proprietario"] = lote.sacas_proprietario * base[k] / soma_base
            else:
                d["proprietario"] = lote.sacas_proprietario * f
            d["meeiros"] = d["liquido"] - d["proprietario"]
        saida[k] = d
    return saida
