"""Parser para extratos da Caixa Econômica Federal (PDF baseado em imagem)."""

import io
import os
import re
import json
import base64
from pydantic import BaseModel, ConfigDict
import pdfplumber
import anthropic
from dotenv import load_dotenv
load_dotenv()


class TransacaoImport(BaseModel):
    model_config = ConfigDict(frozen=False)

    idx: int = 0
    selecionado: bool = True
    data: str = ""
    historico: str = ""
    recebedor: str = ""
    valor: float = 0.0
    modalidade: str = ""


_PROMPT = """Analise este extrato bancário da Caixa Econômica Federal.

Retorne um objeto JSON com:
- "conta": número da conta (campo "Conta" no cabeçalho — somente se aparecer nesta página, senão "")
- "transacoes": lista com todos os lançamentos de SAÍDA (débitos, coluna Valor com sufixo D)

Para cada transação em "transacoes":
- "data": "YYYY-MM-DD"
- "historico": tipo do lançamento em maiúsculas (ex: "PIX ENVIADO", "PAG BOLETO IBC")
- "recebedor": nome do favorecido (string vazia se não houver)
- "valor": número decimal (ex: 1810.41)
- "modalidade": "Pix", "Boleto", "Pagamento" ou "Transferência"

IGNORE completamente: SALDO DIA, SALDO ANTERIOR, PIX RECEBIDO, CREDITO SALARIO,
CREDITO PAGTO BENEF INSS, SAUDE CAIXA, ADIANTAMENTO RESGATE, APLICACAO FDO,
CREDITO TRANSF AGENCIA, DEP DINHEIRO, CREDITO PAGTO BENEF INSS.

Retorne SOMENTE o JSON válido, sem markdown, sem texto adicional.
Exemplo: {"conta":"7371","transacoes":[{"data":"2026-05-29","historico":"PIX ENVIADO","recebedor":"Joao Silva","valor":100.00,"modalidade":"Pix"}]}"""


def _page_to_base64(page) -> str:
    img = page.to_image(resolution=150)
    buf = io.BytesIO()
    img.original.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def parse_extrato_caixa(pdf_bytes: bytes) -> tuple[str, list[TransacaoImport]]:
    """
    Extrai débitos de um extrato da Caixa via Claude Vision API.
    Retorna (número_conta, lista_de_transações).
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise ValueError(
            "ANTHROPIC_API_KEY não está configurada no arquivo .env. "
            "Adicione sua chave da API Anthropic."
        )

    client = anthropic.Anthropic(api_key=api_key)
    conta = ""
    all_transacoes: list[TransacaoImport] = []
    idx = 0

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            img_b64 = _page_to_base64(page)

            response = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=4096,
                messages=[{
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": img_b64,
                            },
                        },
                        {"type": "text", "text": _PROMPT},
                    ],
                }],
            )

            raw = response.content[0].text.strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()

            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                continue

            if not conta and parsed.get("conta"):
                conta = str(parsed["conta"])

            for item in parsed.get("transacoes", []):
                if not isinstance(item, dict):
                    continue
                valor = float(item.get("valor", 0))
                if valor <= 0:
                    continue
                historico = str(item.get("historico", "")).strip()
                recebedor = str(item.get("recebedor", "")).strip()
                modalidade = str(item.get("modalidade", "Pagamento")).strip()

                all_transacoes.append(TransacaoImport(
                    idx=idx,
                    selecionado=True,
                    data=str(item.get("data", "")),
                    historico=historico,
                    recebedor=recebedor or historico,
                    valor=valor,
                    modalidade=modalidade,
                ))
                idx += 1

    # Filtragem pós-processamento: remove créditos que o modelo possa ter incluído
    _EXCLUIR = ["RECEBIDO", "CREDITO", "DEPOSITO", "RESGATE", "SALARIO"]
    all_transacoes = [
        t for t in all_transacoes
        if not any(kw in t.historico.upper() for kw in _EXCLUIR)
    ]

    return conta, all_transacoes
