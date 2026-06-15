"""Parser para notas fiscais (PDF e imagens) via Claude Vision API."""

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

# Regex para CNPJ (14 dígitos: XX.XXX.XXX/XXXX-XX) e CPF (11 dígitos: XXX.XXX.XXX-XX)
_CNPJ_RE = re.compile(r'\b\d{2}[\.\s]?\d{3}[\.\s]?\d{3}[/\s]?\d{4}[-\s]?\d{2}\b')
_CPF_RE = re.compile(r'\b\d{3}[\.\s]?\d{3}[\.\s]?\d{3}[-\s]?\d{2}\b')


def _extract_cnpj_from_text(text: str) -> str:
    """Extrai CNPJ ou CPF do texto bruto via regex (fallback ao parser AI)."""
    match = _CNPJ_RE.search(text)
    if match:
        return match.group().strip()
    match = _CPF_RE.search(text)
    if match:
        return match.group().strip()
    return ""


class ItemNotaImport(BaseModel):
    model_config = ConfigDict(frozen=False)

    idx: int = 0
    selecionado: bool = True
    produto: str = ""
    quantidade: float = 1.0
    unidade: str = "un"
    preco_unitario: float = 0.0
    valor_total: float = 0.0
    observacao: str = ""
    classificacao_1: str = ""
    classificacao_2: str = ""
    classificacao_3: str = ""
    classificacao_4: str = ""


class NotaImportData(BaseModel):
    model_config = ConfigDict(frozen=False)

    data: str = ""
    num_nota: str = ""
    fornecedor: str = ""
    razao_social: str = ""
    cnpj_cpf: str = ""
    endereco: str = ""
    telefone: str = ""
    email: str = ""
    valor_produtos: float = 0.0
    desconto: float = 0.0
    multa: float = 0.0
    juros: float = 0.0
    frete: float = 0.0
    valor_total: float = 0.0
    forma_pagamento: str = ""
    observacao: str = ""
    itens: list[ItemNotaImport] = []


_PROMPT = """Analise este documento fiscal (pode ser DANFE, NF-e, NFS-e, cupom fiscal, nota de produtor, recibo ou qualquer documento de compra/venda).

Retorne um objeto JSON com os seguintes campos:

- "cnpj_cpf": CNPJ ou CPF do EMITENTE/VENDEDOR. OBRIGATÓRIO: procure por rótulos como "CNPJ:", "CNPJ/MF:", "CNPJ/CPF:", "C.N.P.J." ou números no formato XX.XXX.XXX/XXXX-XX (CNPJ, 14 dígitos) ou XXX.XXX.XXX-XX (CPF, 11 dígitos). Retorne o número EXATAMENTE como aparece no documento (com pontos, barras e hífens), ou string vazia SOMENTE se o número realmente não existir no documento.
- "razao_social": razão social completa do emitente conforme consta no documento (string, vazio se não encontrar)
- "fornecedor": nome fantasia ou nome comercial do emitente/vendedor (string)
- "endereco": endereço completo do emitente (logradouro, número, bairro, cidade, UF) conforme consta no documento, ou string vazia se não encontrar
- "telefone": telefone ou fax do emitente conforme consta no documento, ou string vazia se não encontrar
- "email": e-mail do emitente conforme consta no documento, ou string vazia se não encontrar
- "data": data de emissão no formato "YYYY-MM-DD" (string vazia se não encontrar)
- "num_nota": número da nota ou documento (string, vazio se não encontrar)
- "valor_produtos": valor bruto dos produtos/serviços antes de descontos e acréscimos (número decimal). Se o documento não destacar esse valor separadamente, use o mesmo valor do total.
- "desconto": valor total de desconto concedido no documento (número decimal, 0 se não houver ou não mencionado)
- "multa": valor de multa ou penalidade mencionado (número decimal, 0 se não houver)
- "juros": valor de juros mencionado (número decimal, 0 se não houver)
- "frete": valor de frete, transporte ou entrega (número decimal, 0 se não houver)
- "valor_total": valor total final do documento, após aplicar descontos e acréscimos (número decimal)
- "forma_pagamento": forma de pagamento se mencionada (ex: "Pix", "Boleto", "À vista") ou string vazia
- "observacao": informações adicionais relevantes ou string vazia
- "itens": lista de produtos ou serviços, cada um com:
  - "produto": nome ou descrição do item
  - "quantidade": quantidade numérica decimal (use 1 se não especificado)
  - "unidade": unidade de medida (ex: "un", "kg", "L", "saco", "cx", "m²") — use "un" se não especificado
  - "preco_unitario": preço unitário decimal
  - "valor_total": valor total do item decimal
  - "observacao": observação do item ou string vazia

Regras:
- Se for nota de serviço com item único, crie um único item representando o serviço.
- Se não conseguir distinguir itens, crie um único item com o valor total da nota.
- Campos numéricos devem ser números decimais (ex: 1810.41), não strings.

Retorne SOMENTE o JSON válido, sem markdown, sem texto adicional."""


def _pdf_page_to_base64(page) -> str:
    img = page.to_image(resolution=150)
    buf = io.BytesIO()
    img.original.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _detect_media_type(data: bytes) -> str:
    if data[:4] == b"%PDF":
        return "application/pdf"
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return "image/jpeg"


def _call_vision(client: anthropic.Anthropic, img_b64: str, media_type: str) -> dict:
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
                        "media_type": media_type,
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
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def _merge_pages(pages: list[dict]) -> dict:
    """Combina resultados de múltiplas páginas em um único resultado."""
    merged: dict = {
        "data": "",
        "num_nota": "",
        "fornecedor": "",
        "razao_social": "",
        "cnpj_cpf": "",
        "endereco": "",
        "telefone": "",
        "email": "",
        "valor_produtos": 0.0,
        "desconto": 0.0,
        "multa": 0.0,
        "juros": 0.0,
        "frete": 0.0,
        "valor_total": 0.0,
        "forma_pagamento": "",
        "observacao": "",
        "itens": [],
    }
    _float_fields = ("valor_produtos", "desconto", "multa", "juros", "frete", "valor_total")
    for r in pages:
        if not merged["data"] and r.get("data"):
            merged["data"] = r["data"]
        if not merged["num_nota"] and r.get("num_nota"):
            merged["num_nota"] = str(r["num_nota"])
        if not merged["fornecedor"] and r.get("fornecedor"):
            merged["fornecedor"] = r["fornecedor"]
        if not merged["razao_social"] and r.get("razao_social"):
            merged["razao_social"] = r["razao_social"]
        if not merged["cnpj_cpf"] and r.get("cnpj_cpf"):
            merged["cnpj_cpf"] = r["cnpj_cpf"]
        if not merged["endereco"] and r.get("endereco"):
            merged["endereco"] = r["endereco"]
        if not merged["telefone"] and r.get("telefone"):
            merged["telefone"] = r["telefone"]
        if not merged["email"] and r.get("email"):
            merged["email"] = r["email"]
        for field in _float_fields:
            if not merged[field] and r.get(field):
                try:
                    merged[field] = float(r[field])
                except (TypeError, ValueError):
                    pass
        if not merged["forma_pagamento"] and r.get("forma_pagamento"):
            merged["forma_pagamento"] = r["forma_pagamento"]
        if r.get("itens"):
            merged["itens"].extend(r["itens"])
    return merged


def parse_nota_fiscal(file_bytes: bytes) -> NotaImportData:
    """
    Extrai dados de uma nota fiscal (PDF ou imagem) via Claude Vision API.
    Retorna NotaImportData com cabeçalho e lista de itens.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise ValueError(
            "ANTHROPIC_API_KEY não está configurada no arquivo .env. "
            "Adicione sua chave da API Anthropic."
        )

    client = anthropic.Anthropic(api_key=api_key)
    media_type = _detect_media_type(file_bytes)
    page_results: list[dict] = []
    pdf_raw_text = ""

    if media_type == "application/pdf":
        raw_text_parts: list[str] = []
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for page in pdf.pages:
                raw_text_parts.append(page.extract_text() or "")
                img_b64 = _pdf_page_to_base64(page)
                result = _call_vision(client, img_b64, "image/png")
                if result:
                    page_results.append(result)
        pdf_raw_text = "\n".join(raw_text_parts)
    else:
        img_b64 = base64.b64encode(file_bytes).decode()
        result = _call_vision(client, img_b64, media_type)
        if result:
            page_results.append(result)

    if not page_results:
        raise ValueError("Não foi possível extrair dados do arquivo. Verifique se o arquivo é legível.")

    merged = _merge_pages(page_results)

    # Fallback: se o AI não retornou CNPJ/CPF, tenta extração via regex no texto bruto do PDF
    if not merged["cnpj_cpf"] and pdf_raw_text:
        merged["cnpj_cpf"] = _extract_cnpj_from_text(pdf_raw_text)

    itens: list[ItemNotaImport] = []
    for idx, raw_item in enumerate(merged.get("itens", [])):
        if not isinstance(raw_item, dict):
            continue
        try:
            qtd = float(raw_item.get("quantidade", 1) or 1)
            preco = float(raw_item.get("preco_unitario", 0) or 0)
            total = float(raw_item.get("valor_total", 0) or round(qtd * preco, 2))
        except (TypeError, ValueError):
            continue
        itens.append(ItemNotaImport(
            idx=idx,
            selecionado=True,
            produto=str(raw_item.get("produto", "")).strip(),
            quantidade=qtd,
            unidade=str(raw_item.get("unidade", "un") or "un").strip(),
            preco_unitario=preco,
            valor_total=round(total, 2),
            observacao=str(raw_item.get("observacao", "") or "").strip(),
        ))

    try:
        valor_total = float(merged.get("valor_total", 0) or 0)
    except (TypeError, ValueError):
        valor_total = 0.0

    def _f(key: str) -> float:
        try:
            return round(float(merged.get(key, 0) or 0), 2)
        except (TypeError, ValueError):
            return 0.0

    valor_produtos = _f("valor_produtos")
    desconto = _f("desconto")
    multa = _f("multa")
    juros = _f("juros")
    frete = _f("frete")
    valor_total = _f("valor_total")

    # Se o AI não extraiu valor_produtos separado, deriva do total
    if not valor_produtos and valor_total:
        valor_produtos = round(valor_total + desconto - multa - juros - frete, 2)

    return NotaImportData(
        data=str(merged.get("data", "") or ""),
        num_nota=str(merged.get("num_nota", "") or ""),
        fornecedor=str(merged.get("fornecedor", "") or ""),
        razao_social=str(merged.get("razao_social", "") or ""),
        cnpj_cpf=str(merged.get("cnpj_cpf", "") or ""),
        endereco=str(merged.get("endereco", "") or ""),
        telefone=str(merged.get("telefone", "") or ""),
        email=str(merged.get("email", "") or ""),
        valor_produtos=valor_produtos,
        desconto=desconto,
        multa=multa,
        juros=juros,
        frete=frete,
        valor_total=valor_total,
        forma_pagamento=str(merged.get("forma_pagamento", "") or ""),
        observacao=str(merged.get("observacao", "") or ""),
        itens=itens,
    )
