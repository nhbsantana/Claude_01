"""Cotações de commodities agrícolas (CEPEA/ESALQ via Cultivee — dados CC BY-NC 4.0).

Fonte: https://cultivee.com.br/dados/cotacoes/ultimo.json
"""

import json
import threading
import time
import urllib.request
from typing import Optional

COTACOES_URL = "https://cultivee.com.br/dados/cotacoes/ultimo.json"
FONTE_LABEL = "CEPEA/ESALQ via Cultivee"

# Mapeia (produto, unidade) cadastrados no sistema -> "key" do item na Cultivee.
# Só produtos/unidades aqui recebem cotação automática; os demais ficam "sem cotação".
_COTACAO_MAP = {
    ("Boi", "Arroba"): "boi-gordo",
    ("Café arábica", "Saca"): "cafe-arabica",
    ("Café conilon (robusta)", "Saca"): "cafe-robusta",
    ("Milho", "Saca"): "milho",
    ("Leite", "Litro"): "leite",
    ("Soja", "Saca"): "soja",  # não faz parte do conjunto padrão, mas fica pronto caso seja adicionado
}

_CACHE_TTL_SEGUNDOS = 60 * 60  # 1 hora
# Após uma falha, espera este tempo antes de tentar de novo (evita travar cada página
# por vários segundos enquanto a fonte estiver fora do ar).
_RETRY_APOS_FALHA_SEGUNDOS = 10 * 60
_TIMEOUT_SEGUNDOS = 4
_cache: dict = {"itens": None, "timestamp": 0.0, "falha_em": 0.0}
_lock = threading.Lock()


_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


def _fetch_itens() -> Optional[dict]:
    try:
        req = urllib.request.Request(COTACOES_URL, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=_TIMEOUT_SEGUNDOS) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {item["key"]: item for item in data.get("itens", [])}
    except Exception:
        return None


def _get_itens() -> dict:
    """Retorna {key: item} das cotações, com cache de até 1h. Nunca lança exceção."""
    with _lock:
        agora = time.time()
        if _cache["itens"] is not None and (agora - _cache["timestamp"]) < _CACHE_TTL_SEGUNDOS:
            return _cache["itens"]
        if (agora - _cache["falha_em"]) < _RETRY_APOS_FALHA_SEGUNDOS:
            return _cache["itens"] or {}
        novos = _fetch_itens()
        if novos is not None:
            _cache["itens"] = novos
            _cache["timestamp"] = agora
            return novos
        _cache["falha_em"] = agora
        return _cache["itens"] or {}


def cotacao_para(produto: str, unidade: str) -> Optional[dict]:
    """Item de cotação (valor, valor_fmt, unidade, data_ref, ...) para produto/unidade, ou None."""
    key = _COTACAO_MAP.get((produto, unidade))
    if not key:
        return None
    return _get_itens().get(key)
