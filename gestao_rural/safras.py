"""Regras de safra: nomenclatura, geração de períodos e localização de safra por data.

Períodos são mensais ("AAAA-MM", inclusive nas duas pontas), no mesmo formato do campo
`data` da produção. Datas completas ("AAAA-MM-DD") também são aceitas onde indicado:
apenas o mês é considerado.
"""

from dataclasses import dataclass
from typing import List, Optional

from sqlmodel import Session, select

from gestao_rural.models import Safra

MESES = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]
_MESES_ABREV = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


@dataclass
class PeriodoSafra:
    nome: str
    inicio: str  # "AAAA-MM"
    fim: str  # "AAAA-MM"


def _add_meses(ano: int, mes: int, n: int) -> tuple:
    total = ano * 12 + (mes - 1) + n
    return total // 12, total % 12 + 1


def _ym(ano: int, mes: int) -> str:
    return f"{ano:04d}-{mes:02d}"


def nome_ano_agricola(ano_inicio: int, mes_inicio: int) -> str:
    """"2026" quando o ciclo coincide com o ano civil; "2025/26" quando cruza a virada do ano."""
    if mes_inicio == 1:
        return str(ano_inicio)
    return f"{ano_inicio}/{(ano_inicio + 1) % 100:02d}"


def gerar_periodos(ano_inicio: int, mes_inicio: int, safras_por_ano: int) -> List[PeriodoSafra]:
    """Divide o ano agrícola que começa em mes_inicio/ano_inicio em `safras_por_ano` períodos.

    Ex: café (1 safra, julho), ano 2025 -> [2025/26: 2025-07 a 2026-06]
        pimenta (3 safras, janeiro), ano 2026 -> 2026-1 (jan-abr), 2026-2 (mai-ago), 2026-3 (set-dez)
    Quando 12 não é divisível pelo número de safras, os períodos têm durações quase iguais.
    """
    n = max(1, safras_por_ano)
    base = nome_ano_agricola(ano_inicio, mes_inicio)
    periodos: List[PeriodoSafra] = []
    for i in range(n):
        desloc_ini = round(12 * i / n)
        desloc_fim = round(12 * (i + 1) / n) - 1
        a_ini, m_ini = _add_meses(ano_inicio, mes_inicio, desloc_ini)
        a_fim, m_fim = _add_meses(ano_inicio, mes_inicio, desloc_fim)
        nome = base if n == 1 else f"{base}-{i + 1}"
        periodos.append(PeriodoSafra(nome=nome, inicio=_ym(a_ini, m_ini), fim=_ym(a_fim, m_fim)))
    return periodos


def periodo_valido(inicio: str, fim: str) -> bool:
    """Ambos no formato AAAA-MM e início <= fim."""
    def ok(s: str) -> bool:
        return len(s) == 7 and s[4] == "-" and s[:4].isdigit() and s[5:].isdigit() and 1 <= int(s[5:]) <= 12
    return ok(inicio) and ok(fim) and inicio <= fim


def periodos_sobrepostos(ini_a: str, fim_a: str, ini_b: str, fim_b: str) -> bool:
    return ini_a <= fim_b and ini_b <= fim_a


def fmt_mes(ym: str) -> str:
    """"2025-07" -> "jul/2025"."""
    if len(ym) < 7:
        return ym
    try:
        return f"{_MESES_ABREV[int(ym[5:7]) - 1]}/{ym[:4]}"
    except (ValueError, IndexError):
        return ym


def safra_da_data(session: Session, id_cultura: int, data: str) -> Optional[Safra]:
    """Safra da cultura cujo período contém a data ("AAAA-MM" ou "AAAA-MM-DD")."""
    ym = (data or "")[:7]
    if not id_cultura or len(ym) != 7:
        return None
    return session.exec(
        select(Safra).where(Safra.id_cultura == id_cultura, Safra.inicio <= ym, Safra.fim >= ym)
    ).first()
