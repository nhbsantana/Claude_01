import re


def format_money_mask(raw: str) -> str:
    """Formata uma string digitada livremente como valor monetário 'XXX,XX'.

    Considera apenas os dígitos informados e os preenche da direita para a
    esquerda (os dois últimos dígitos sempre são os centavos), dispensando a
    digitação de vírgula ou ponto pelo usuário.
    """
    digits = re.sub(r"\D", "", raw or "").lstrip("0")
    if not digits:
        return "0,00"
    digits = digits.zfill(3)
    inteiro, centavos = digits[:-2], digits[-2:]
    inteiro = inteiro.lstrip("0") or "0"
    rev = inteiro[::-1]
    grupos = [rev[i:i + 3] for i in range(0, len(rev), 3)]
    inteiro_fmt = ".".join(grupos)[::-1]
    return f"{inteiro_fmt},{centavos}"


def money_str_to_float(value: str) -> float:
    """Converte uma string no formato 'XXX,XX' (com ou sem separador de milhar) para float."""
    if not value:
        return 0.0
    try:
        return float(value.replace(".", "").replace(",", "."))
    except ValueError:
        return 0.0


def float_to_money_mask(value: float) -> str:
    """Converte um float armazenado no banco para o formato de exibição/edição 'XXX,XX'."""
    cents = int(round((value or 0.0) * 100))
    return format_money_mask(str(cents))
