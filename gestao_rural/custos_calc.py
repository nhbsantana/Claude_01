"""Regras das chaves de rateio de custos.

Uma chave de Produção divide o custo de um item entre lavouras por percentuais manuais
(soma 100). Uma chave Administrativa não tem lavouras: o custo é indireto e fica fora do
custo de produção (entra só na análise de custo global).

Cada item de nota guarda um snapshot da divisão (`ItemNota.rateio`), para que alterar a
chave depois não mude lançamentos antigos sem o usuário pedir.
"""

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

TIPO_PRODUCAO = "Produção"
TIPO_ADMINISTRATIVO = "Administrativo"
TIPOS_CHAVE = [TIPO_PRODUCAO, TIPO_ADMINISTRATIVO]

_TOLERANCIA_PCT = 0.01


def normalizar_rateio(rateio: Optional[Iterable[dict]]) -> List[dict]:
    """Converte para [{"id_lavoura": int, "pct": float}], descartando linhas sem lavoura."""
    saida: List[dict] = []
    for r in rateio or []:
        try:
            id_lav = int(r.get("id_lavoura") or 0)
            pct = float(r.get("pct") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        if id_lav:
            saida.append({"id_lavoura": id_lav, "pct": round(pct, 4)})
    return saida


def validar_rateio(rateio: List[dict]) -> Optional[str]:
    """Mensagem de erro, ou None se o rateio de uma chave de Produção é válido."""
    if not rateio:
        return "Inclua ao menos uma lavoura."
    ids = [r["id_lavoura"] for r in rateio]
    if len(ids) != len(set(ids)):
        return "A mesma lavoura aparece mais de uma vez."
    if any(r["pct"] <= 0 for r in rateio):
        return "Todos os percentuais devem ser maiores que zero."
    soma = sum(r["pct"] for r in rateio)
    if abs(soma - 100.0) > _TOLERANCIA_PCT:
        return f"Os percentuais somam {soma:.2f}%. A soma deve ser 100%."
    return None


def distribuir_custo(valor: float, rateio: List[dict]) -> Dict[int, float]:
    """Divide `valor` entre as lavouras do rateio, em centavos.

    A diferença de arredondamento vai para a última lavoura, para que a soma bata com o valor.
    Rateio vazio (chave administrativa) -> {}.
    """
    rateio = normalizar_rateio(rateio)
    if not rateio:
        return {}
    soma_pct = sum(r["pct"] for r in rateio) or 1.0
    saida: Dict[int, float] = {}
    acumulado = 0.0
    for i, r in enumerate(rateio):
        if i == len(rateio) - 1:
            parte = round(valor - acumulado, 2)
        else:
            parte = round(valor * r["pct"] / soma_pct, 2)
            acumulado = round(acumulado + parte, 2)
        saida[r["id_lavoura"]] = round(saida.get(r["id_lavoura"], 0.0) + parte, 2)
    return saida


def pcts_pela_area(areas: Dict[int, float]) -> List[dict]:
    """Sugestão de rateio proporcional à área (2 casas), com ajuste para somar exatamente 100."""
    ids = [k for k in areas]
    if not ids:
        return []
    total = sum(max(a, 0.0) for a in areas.values())
    if total <= 0:
        pcts = [round(100.0 / len(ids), 2) for _ in ids]
    else:
        pcts = [round(100.0 * max(areas[k], 0.0) / total, 2) for k in ids]
    pcts[-1] = round(100.0 - sum(pcts[:-1]), 2)
    return [{"id_lavoura": k, "pct": p} for k, p in zip(ids, pcts)]


@dataclass
class ResumoCustos:
    """Custos agregados. Chaves de `producao`: (id_lavoura, id_safra ou 0, categoria)."""
    producao: Dict[Tuple[int, int, str], float] = field(default_factory=dict)
    administrativo: Dict[Tuple[str, str], float] = field(default_factory=dict)  # (chave, categoria)
    sem_chave: float = 0.0  # itens antigos ainda sem chave de rateio


def custo_por_lavoura_safra(itens: Iterable) -> ResumoCustos:
    """Agrega itens de nota (objetos com valor_total, rateio, id_safra, categoria, local_ativo)."""
    resumo = ResumoCustos()
    for it in itens:
        valor = float(getattr(it, "valor_total", 0.0) or 0.0)
        categoria = getattr(it, "categoria", "") or ""
        rateio = normalizar_rateio(getattr(it, "rateio", None))
        if rateio:
            id_safra = int(getattr(it, "id_safra", 0) or 0)
            for id_lav, parte in distribuir_custo(valor, rateio).items():
                k = (id_lav, id_safra, categoria)
                resumo.producao[k] = round(resumo.producao.get(k, 0.0) + parte, 2)
        elif getattr(it, "local_ativo", ""):
            k2 = (getattr(it, "local_ativo"), categoria)
            resumo.administrativo[k2] = round(resumo.administrativo.get(k2, 0.0) + valor, 2)
        else:
            resumo.sem_chave = round(resumo.sem_chave + valor, 2)
    return resumo
