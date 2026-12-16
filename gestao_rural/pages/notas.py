import csv
import datetime
import io
import json
from typing import Dict, List, Optional

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import (
    Nota, Parcela, ClassificacaoOpcoes, ItemNota, Financeiro, Fornecedor,
    ChaveRateio, Lavoura, Safra,
)
from gestao_rural.custos_calc import TIPO_PRODUCAO, distribuir_custo, normalizar_rateio
from gestao_rural.nota_parser import ItemNotaImport, parse_nota_fiscal
from gestao_rural.components.layout import page_layout
from gestao_rural.components.confirmar import botao_excluir
from gestao_rural.money_mask import format_money_mask, money_str_to_float, float_to_money_mask


UNIDADES = ["un", "pc", "kg", "g", "t", "L", "mL", "saco", "cx", "m", "m²", "m³", "hora"]

FORMAS_PAGAMENTO = ["Pix", "Dinheiro", "Cartão de Crédito", "Boleto", "Transferência"]

# Listas de ClassificacaoOpcoes. O "Local/Ativo" (local_ativo) vem das chaves de rateio.
CAMPOS_CLASSIFICACAO = ["natureza", "categoria", "aplicacao"]

PENDENCIAS_ITEM = ["Sem chave de rateio", "Sem safra"]


# ── Helpers ────────────────────────────────────────────────────────────────────

def _parse_ids(val) -> list:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return []
    return []


def _add_months(base: datetime.date, months: int) -> datetime.date:
    total = base.month - 1 + months
    year = base.year + total // 12
    month = total % 12 + 1
    day = min(base.day, 28)
    return datetime.date(year, month, day)


def _compute_status(parcelas: list, hoje: str) -> str:
    if not parcelas:
        return "em dia"
    if all(p.id_financeiro is not None for p in parcelas):
        return "quitado"
    if any(
        p.id_financeiro is None and p.data_vencimento and p.data_vencimento < hoje
        for p in parcelas
    ):
        return "vencido"
    return "pendente"


def _fmt(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ── Pydantic models ────────────────────────────────────────────────────────────

class FornecedorOpcao(BaseModel):
    id: int = 0
    nome: str = ""
    cnpj_cpf: str = ""


class NotaRecord(BaseModel):
    id: int = 0
    data: str = ""
    num_nota: str = ""
    fornecedor: str = ""
    id_fornecedor: int = 0
    valor_produtos: float = 0.0
    desconto: float = 0.0
    multa: float = 0.0
    juros: float = 0.0
    frete: float = 0.0
    valor_total: float = 0.0
    forma_pagamento: str = ""
    tipo_pagamento: str = "à vista"
    responsavel: str = ""
    intermediario: str = ""
    reembolsado: bool = False
    quitado: bool = False
    status: str = "em dia"
    observacao: str = ""
    ids_parcela: List[int] = []
    num_itens: int = 0


class ParcelaRecord(BaseModel):
    id: int = 0
    num_parcela: int = 1
    total_parcelas: int = 1
    data_vencimento: str = ""
    valor: float = 0.0
    pago: bool = False
    vencido: bool = False


class ParcelaFormData(BaseModel):
    num: int = 1
    valor: str = "0,00"
    data_vencimento: str = ""


class ItemFormData(BaseModel):
    local_idx: int = 0
    db_id: int = 0
    produto: str = ""
    quantidade: str = "1"
    unidade: str = "un"
    preco_unitario: str = "0,00"
    valor_total: float = 0.0
    observacao: str = ""
    natureza: str = ""
    categoria: str = ""
    aplicacao: str = ""
    local_ativo: str = ""  # nome da chave de rateio
    safra: str = ""
    # Snapshot do rateio gravado no banco (JSON); "" = calcular pela chave atual ao salvar
    rateio_json: str = ""


class ItemNotaDisplayRecord(BaseModel):
    id: int = 0
    id_nota: int = 0
    num_nota: str = ""
    data: str = ""
    fornecedor: str = ""
    produto: str = ""
    quantidade: float = 0.0
    unidade: str = ""
    preco_unitario: float = 0.0
    valor_total: float = 0.0
    natureza: str = ""
    categoria: str = ""
    aplicacao: str = ""
    local_ativo: str = ""
    safra: str = ""
    observacao: str = ""


# ── State ──────────────────────────────────────────────────────────────────────

class NotasState(AuthState):
    # Dados exibidos nas abas
    notas: List[NotaRecord] = []
    todos_itens: List[ItemNotaDisplayRecord] = []

    # Opções de classificação
    opcoes_natureza: List[str] = []
    opcoes_categoria: List[str] = []
    opcoes_aplicacao: List[str] = []
    opcoes_local_ativo: List[str] = []  # chaves de rateio ativas

    # Chaves de rateio (por nome; inclui inativas, para itens antigos)
    chaves_tipo: Dict[str, str] = {}
    chaves_rateio_json: Dict[str, str] = {}
    safras_por_chave: Dict[str, List[str]] = {}  # safras da cultura da chave (Produção)
    lavoura_nomes: Dict[str, str] = {}  # str(id_lavoura) -> nome

    # KPIs
    total_geral: float = 0.0
    total_mes: float = 0.0
    total_ano: float = 0.0

    # Alternância de visão
    show_all_notas: bool = False
    show_all_itens: bool = False

    # Filtros — aba Notas
    filtro_data_inicio: str = ""
    filtro_data_fim: str = ""
    filtro_num_nota: str = ""
    filtro_fornecedor: str = ""
    filtro_responsavel: str = ""
    filtro_valor_min: str = ""
    filtro_valor_max: str = ""
    filtro_forma_pagamento: str = ""
    filtro_tipo_pagamento: str = ""
    filtro_status: str = ""
    filtro_reembolsado: str = ""

    # Filtros — aba Itens
    filtro_item_data_inicio: str = ""
    filtro_item_data_fim: str = ""
    filtro_item_num_nota: str = ""
    filtro_item_fornecedor: str = ""
    filtro_item_produto: str = ""
    filtro_item_valor_min: str = ""
    filtro_item_valor_max: str = ""
    filtro_item_natureza: str = ""
    filtro_item_categoria: str = ""
    filtro_item_aplicacao: str = ""
    filtro_item_local_ativo: str = ""
    filtro_item_safra: str = ""
    filtro_item_pendencia: str = ""

    # Dialog principal
    dialog_open: bool = False
    editing_id: int = 0
    editing_parcelas: List[ParcelaRecord] = []

    # Lista mestra de fornecedores (carregada no page load)
    todos_fornecedores: List[FornecedorOpcao] = []

    # Confirmação de exclusão
    delete_confirm_id: int = 0
    delete_confirm_open: bool = False

    # Form — cabeçalho da Nota
    f_data: str = ""
    f_num_nota: str = ""
    f_id_fornecedor: int = 0
    f_fornecedor_display: str = ""
    f_observacao: str = ""
    f_forma_pagamento: str = ""
    f_responsavel: str = ""
    f_intermediario: str = ""
    f_reembolsado: bool = False
    f_natureza: str = ""
    f_categoria: str = ""
    f_aplicacao: str = ""
    f_local_ativo: str = ""
    f_safra: str = ""
    f_tipo_pagamento: str = "à vista"
    f_data_vencimento: str = ""
    f_num_parcelas: int = 2
    f_data_primeira_parcela: str = ""
    f_parcelas: List[ParcelaFormData] = []
    parcela_erro_open: bool = False
    parcela_erro_titulo: str = "Divergência nas Parcelas"
    parcela_erro_msg: str = ""
    # Ajustes de valor
    f_desconto: str = "0,00"
    f_multa: str = "0,00"
    f_juros: str = "0,00"
    f_frete: str = "0,00"
    # Dialog inline de novo fornecedor (dentro do form da nota)
    f_new_forn_open: bool = False
    nf_error: str = ""

    # Form — lista de itens
    f_itens: List[ItemFormData] = []
    f_next_local_idx: int = 1

    # Sub-form do item (buffer de edição inline)
    f_item_visible: bool = False
    f_item_local_idx: int = -1   # -1 = novo
    f_item_db_id: int = 0
    f_item_produto: str = ""
    f_item_quantidade: str = "1"
    f_item_unidade: str = "un"
    f_item_preco_unitario: str = "0,00"
    f_item_observacao: str = ""
    f_item_natureza: str = ""
    f_item_categoria: str = ""
    f_item_aplicacao: str = ""
    f_item_local_ativo: str = ""
    f_item_safra: str = ""
    f_item_rateio_json: str = ""
    f_item_chave_original: str = ""  # chave do item ao abrir a edição (preserva o snapshot)
    f_item_error: str = ""

    # Importação de nota fiscal via IA
    nota_import_dialog_open: bool = False
    nota_import_step: str = "upload"
    nota_import_processando: bool = False
    nota_import_error: str = ""
    nota_import_items: List[ItemNotaImport] = []
    # Dados do fornecedor identificado na nota
    nota_import_cnpj: str = ""
    nota_import_razao_social: str = ""
    nota_import_endereco: str = ""
    nota_import_telefone: str = ""
    nota_import_email: str = ""
    nota_import_id_fornecedor: int = 0
    nota_import_fornecedor_nome: str = ""
    # Opções de fornecedor para dropdown (quando CNPJ não encontrado)
    fornecedor_opcoes: List[FornecedorOpcao] = []
    nf_selected_nome: str = ""
    # Formulário de novo fornecedor
    nf_nome: str = ""
    nf_razao_social: str = ""
    nf_cnpj_cpf: str = ""
    nf_endereco: str = ""
    nf_telefone: str = ""
    nf_email: str = ""
    nota_h_data: str = ""
    nota_h_num_nota: str = ""
    nota_h_fornecedor: str = ""
    nota_h_valor: str = "0,00"
    nota_h_desconto: str = "0,00"
    nota_h_multa: str = "0,00"
    nota_h_juros: str = "0,00"
    nota_h_frete: str = "0,00"
    nota_h_forma_pagamento: str = ""
    nota_h_observacao: str = ""
    nota_h_tipo_pagamento: str = "à vista"
    nota_h_data_vencimento: str = ""
    nota_h_num_parcelas: int = 2
    nota_h_data_primeira_parcela: str = ""
    nota_h_natureza: str = ""
    nota_h_categoria: str = ""
    nota_h_aplicacao: str = ""
    nota_h_local_ativo: str = ""
    nota_edit_idx: int = -1
    nota_edit_produto: str = ""
    nota_edit_quantidade: str = "1"
    nota_edit_unidade: str = "un"
    nota_edit_preco_unitario: str = "0,00"
    nota_edit_observacao: str = ""
    nota_edit_natureza: str = ""
    nota_edit_categoria: str = ""
    nota_edit_aplicacao: str = ""
    nota_edit_local_ativo: str = ""

    notas_sort_col: str = "data"
    notas_sort_asc: bool = False
    itens_sort_col: str = "data"
    itens_sort_asc: bool = False

    # ── Vars calculadas ────────────────────────────────────────────────────────

    @rx.var
    def fornecedor_display_opcoes(self) -> List[str]:
        return [f"{f.nome} — {f.cnpj_cpf}" for f in self.todos_fornecedores]

    @rx.var
    def fornecedor_nomes(self) -> List[str]:
        return [f"{f.nome} — {f.cnpj_cpf}" for f in self.todos_fornecedores]

    @rx.var
    def total_geral_fmt(self) -> str:
        return _fmt(self.total_geral)

    @rx.var
    def total_mes_fmt(self) -> str:
        return _fmt(self.total_mes)

    @rx.var
    def total_ano_fmt(self) -> str:
        return _fmt(self.total_ano)

    @rx.var
    def f_valor_produtos(self) -> float:
        return round(sum(item.valor_total for item in self.f_itens), 2)

    @rx.var
    def f_valor_produtos_fmt(self) -> str:
        return _fmt(self.f_valor_produtos)

    @rx.var
    def f_valor_total(self) -> float:
        d = money_str_to_float(self.f_desconto)
        m = money_str_to_float(self.f_multa)
        j = money_str_to_float(self.f_juros)
        fr = money_str_to_float(self.f_frete)
        return round(self.f_valor_produtos - d + m + j + fr, 2)

    @rx.var
    def f_valor_total_fmt(self) -> str:
        return _fmt(self.f_valor_total)

    @rx.var
    def f_parcelas_soma(self) -> float:
        total = sum(money_str_to_float(p.valor) for p in self.f_parcelas)
        return round(total, 2)

    @rx.var
    def f_parcelas_soma_fmt(self) -> str:
        return _fmt(self.f_parcelas_soma)

    @rx.var
    def f_parcelas_diferenca(self) -> float:
        return round(self.f_valor_total - self.f_parcelas_soma, 2)

    @rx.var
    def f_parcelas_diferenca_fmt(self) -> str:
        return _fmt(self.f_parcelas_diferenca)

    @rx.var
    def f_item_valor_total_fmt(self) -> str:
        try:
            q = float(self.f_item_quantidade.replace(",", "."))
        except ValueError:
            return "R$ 0,00"
        p = money_str_to_float(self.f_item_preco_unitario)
        return _fmt(q * p)

    # Chave de rateio / safra
    @rx.var
    def f_chave_producao(self) -> bool:
        return self.chaves_tipo.get(self.f_local_ativo, "") == TIPO_PRODUCAO

    @rx.var
    def f_safra_opcoes(self) -> List[str]:
        return self.safras_por_chave.get(self.f_local_ativo, [])

    @rx.var
    def f_item_chave_producao(self) -> bool:
        return self.chaves_tipo.get(self.f_item_local_ativo, "") == TIPO_PRODUCAO

    @rx.var
    def f_item_safra_opcoes(self) -> List[str]:
        return self.safras_por_chave.get(self.f_item_local_ativo, [])

    @rx.var
    def f_item_preview(self) -> str:
        """Divisão do valor do item entre as lavouras, ex: "Lavoura 1: R$ 300,00 · ..."."""
        rateio = self._rateio_para(self.f_item_local_ativo, self.f_item_chave_original,
                                   self.f_item_rateio_json)
        if not rateio:
            return ""
        try:
            q = float(self.f_item_quantidade.replace(",", "."))
        except ValueError:
            q = 0.0
        valor = round(q * money_str_to_float(self.f_item_preco_unitario), 2)
        partes = distribuir_custo(valor, rateio)
        return " · ".join(
            f"{self.lavoura_nomes.get(str(k), '?')}: {_fmt(v)}" for k, v in partes.items()
        )

    def _rateio_para(self, chave: str, chave_original: str, snapshot_json: str) -> List[dict]:
        """Snapshot gravado no item se a chave não mudou (e ele não está vazio); senão, a chave atual."""
        if chave and chave == chave_original and snapshot_json:
            snap = normalizar_rateio(_parse_ids(snapshot_json))
            if snap:
                return snap
        return normalizar_rateio(_parse_ids(self.chaves_rateio_json.get(chave, "[]")))

    # ── Carregamento ───────────────────────────────────────────────────────────

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self._load_opcoes()
        self._load_fornecedores()
        self._load_records()
        self._load_todos_itens()

    def _load_fornecedores(self):
        with rx.session() as session:
            rows = session.exec(select(Fornecedor).order_by(Fornecedor.nome)).all()
            self.todos_fornecedores = [
                FornecedorOpcao(id=f.id_fornecedor or 0, nome=f.nome, cnpj_cpf=f.cnpj_cpf)
                for f in rows
            ]
            self.fornecedor_opcoes = list(self.todos_fornecedores)

    def _load_opcoes(self):
        with rx.session() as session:
            for campo in CAMPOS_CLASSIFICACAO:
                opcoes = session.exec(
                    select(ClassificacaoOpcoes).where(ClassificacaoOpcoes.campo == campo)
                ).all()
                setattr(self, f"opcoes_{campo}", [o.valor for o in opcoes])

            chaves = session.exec(select(ChaveRateio).order_by(ChaveRateio.nome)).all()
            lavouras = session.exec(select(Lavoura)).all()
            safras = session.exec(select(Safra).order_by(Safra.inicio.desc())).all()

        cultura_lav = {lav.id_lavoura: lav.id_cultura for lav in lavouras}
        safras_cultura: Dict[int, List[str]] = {}
        for s in safras:
            safras_cultura.setdefault(s.id_cultura or 0, []).append(s.nome)

        self.lavoura_nomes = {str(lav.id_lavoura): lav.nome for lav in lavouras}
        self.opcoes_local_ativo = [c.nome for c in chaves if c.ativa]
        self.chaves_tipo = {c.nome: c.tipo for c in chaves}
        self.chaves_rateio_json = {c.nome: json.dumps(normalizar_rateio(c.rateio)) for c in chaves}
        safras_por_chave: Dict[str, List[str]] = {}
        for c in chaves:
            rateio = normalizar_rateio(c.rateio)
            if c.tipo == TIPO_PRODUCAO and rateio:
                id_cultura = cultura_lav.get(rateio[0]["id_lavoura"]) or 0
                safras_por_chave[c.nome] = safras_cultura.get(id_cultura, [])
        self.safras_por_chave = safras_por_chave

    def _erro_classificacao(self, chave: str, safra: str) -> str:
        """Mensagem de erro da chave/safra de um item ("" se ok)."""
        if not chave:
            return "Informe a chave de rateio."
        if chave not in self.chaves_tipo:
            return f'A chave de rateio "{chave}" não existe mais.'
        if self.chaves_tipo[chave] == TIPO_PRODUCAO:
            opcoes = self.safras_por_chave.get(chave, [])
            if not opcoes:
                return (f'A chave "{chave}" não tem safras cadastradas para a sua cultura '
                        "(ou ainda não tem lavouras). Ajuste em Culturas e Safras / Chaves de Rateio.")
            if not safra:
                return f'Informe a safra (chave de Produção "{chave}").'
            if safra not in opcoes:
                return f'A safra "{safra}" não pertence à cultura da chave "{chave}".'
        return ""

    def _resolver_classificacao(self, session, fi: ItemFormData) -> dict:
        """Campos de chave/safra a gravar no ItemNota (usa os padrões da nota quando vazios)."""
        chave_nome = fi.local_ativo or self.f_local_ativo
        safra_nome = fi.safra or self.f_safra
        chave = session.exec(select(ChaveRateio).where(ChaveRateio.nome == chave_nome)).first()
        if not chave:
            return {"local_ativo": chave_nome, "id_chave": None, "rateio": [],
                    "id_safra": None, "safra": ""}
        chave_original = fi.local_ativo if fi.rateio_json else ""
        rateio = self._rateio_para(chave_nome, chave_original, fi.rateio_json)
        if chave.tipo != TIPO_PRODUCAO and not (chave_original and rateio):
            rateio = []
        id_safra, safra_gravada = None, ""
        if rateio and safra_nome:
            lav = session.get(Lavoura, rateio[0]["id_lavoura"])
            if lav:
                s = session.exec(
                    select(Safra).where(Safra.nome == safra_nome, Safra.id_cultura == lav.id_cultura)
                ).first()
                if s:
                    id_safra, safra_gravada = s.id_safra, s.nome
        return {"local_ativo": chave.nome, "id_chave": chave.id_chave, "rateio": rateio,
                "id_safra": id_safra, "safra": safra_gravada}

    def _load_records(self):
        hoje = datetime.date.today()
        mes_atual = hoje.strftime("%Y-%m")
        ano_atual = hoje.strftime("%Y")
        hoje_str = hoje.isoformat()

        with rx.session() as session:
            all_rows = session.exec(select(Nota)).all()
            self.total_geral = round(sum(r.valor_total for r in all_rows), 2)
            self.total_mes = round(
                sum(r.valor_total for r in all_rows if r.data.startswith(mes_atual)), 2
            )
            self.total_ano = round(
                sum(r.valor_total for r in all_rows if r.data.startswith(ano_atual)), 2
            )

            query = select(Nota)
            if self.filtro_data_inicio:
                query = query.where(Nota.data >= self.filtro_data_inicio)
            if self.filtro_data_fim:
                query = query.where(Nota.data <= self.filtro_data_fim)
            if self.filtro_num_nota:
                query = query.where(Nota.num_nota.ilike(f"%{self.filtro_num_nota}%"))
            if self.filtro_fornecedor:
                query = query.where(Nota.fornecedor.ilike(f"%{self.filtro_fornecedor}%"))
            if self.filtro_responsavel:
                query = query.where(Nota.responsavel.ilike(f"%{self.filtro_responsavel}%"))
            if self.filtro_valor_min:
                query = query.where(
                    Nota.valor_total >= money_str_to_float(self.filtro_valor_min)
                )
            if self.filtro_valor_max:
                query = query.where(
                    Nota.valor_total <= money_str_to_float(self.filtro_valor_max)
                )
            if self.filtro_forma_pagamento:
                query = query.where(Nota.forma_pagamento == self.filtro_forma_pagamento)
            if self.filtro_tipo_pagamento:
                query = query.where(Nota.tipo_pagamento == self.filtro_tipo_pagamento)
            if self.filtro_reembolsado == "Sim":
                query = query.where(Nota.reembolsado == True)
            elif self.filtro_reembolsado == "Não":
                query = query.where(Nota.reembolsado == False)
            query = query.order_by(Nota.data.desc())
            rows = session.exec(query).all()

            nota_ids = [r.id_nota for r in rows if r.id_nota]
            parcelas_map: dict = {}
            if nota_ids:
                for p in session.exec(
                    select(Parcela).where(Parcela.id_nota.in_(nota_ids))
                ).all():
                    parcelas_map.setdefault(p.id_nota, []).append(p)

            # Conta itens por nota
            itens_count: dict = {}
            if nota_ids:
                for item in session.exec(
                    select(ItemNota).where(ItemNota.id_nota.in_(nota_ids))
                ).all():
                    itens_count[item.id_nota] = itens_count.get(item.id_nota, 0) + 1

            self.notas = [
                NotaRecord(
                    id=r.id_nota or 0,
                    data=r.data,
                    num_nota=r.num_nota,
                    fornecedor=r.fornecedor,
                    id_fornecedor=r.id_fornecedor or 0,
                    valor_produtos=r.valor_produtos,
                    desconto=r.desconto,
                    multa=r.multa,
                    juros=r.juros,
                    frete=r.frete,
                    valor_total=r.valor_total,
                    forma_pagamento=r.forma_pagamento,
                    tipo_pagamento=r.tipo_pagamento,
                    responsavel=r.responsavel,
                    intermediario=r.intermediario,
                    reembolsado=r.reembolsado,
                    quitado=r.quitado,
                    status=_compute_status(parcelas_map.get(r.id_nota, []), hoje_str),
                    observacao=r.observacao,
                    ids_parcela=_parse_ids(r.ids_parcela),
                    num_itens=itens_count.get(r.id_nota, 0),
                )
                for r in rows
            ]
            self._apply_notas_sort()
            if self.filtro_status:
                self.notas = [r for r in self.notas if r.status == self.filtro_status]

    def _load_todos_itens(self):
        with rx.session() as session:
            query = select(ItemNota)
            if self.filtro_item_data_inicio:
                query = query.where(ItemNota.data >= self.filtro_item_data_inicio)
            if self.filtro_item_data_fim:
                query = query.where(ItemNota.data <= self.filtro_item_data_fim)
            if self.filtro_item_num_nota:
                query = query.where(ItemNota.num_nota.ilike(f"%{self.filtro_item_num_nota}%"))
            if self.filtro_item_fornecedor:
                query = query.where(ItemNota.fornecedor.ilike(f"%{self.filtro_item_fornecedor}%"))
            if self.filtro_item_produto:
                query = query.where(ItemNota.produto.ilike(f"%{self.filtro_item_produto}%"))
            if self.filtro_item_valor_min:
                query = query.where(
                    ItemNota.valor_total >= money_str_to_float(self.filtro_item_valor_min)
                )
            if self.filtro_item_valor_max:
                query = query.where(
                    ItemNota.valor_total <= money_str_to_float(self.filtro_item_valor_max)
                )
            if self.filtro_item_natureza:
                query = query.where(ItemNota.natureza == self.filtro_item_natureza)
            if self.filtro_item_categoria:
                query = query.where(ItemNota.categoria == self.filtro_item_categoria)
            if self.filtro_item_aplicacao:
                query = query.where(ItemNota.aplicacao == self.filtro_item_aplicacao)
            if self.filtro_item_local_ativo:
                query = query.where(ItemNota.local_ativo == self.filtro_item_local_ativo)
            if self.filtro_item_safra.strip():
                query = query.where(ItemNota.safra.ilike(f"%{self.filtro_item_safra.strip()}%"))
            query = query.order_by(ItemNota.data.desc(), ItemNota.id)
            rows = session.exec(query).all()
            if self.filtro_item_pendencia == "Sem chave de rateio":
                rows = [r for r in rows if not r.id_chave]
            elif self.filtro_item_pendencia == "Sem safra":
                # Produção = chave de Produção hoje ou rateio gravado no item
                rows = [
                    r for r in rows if not r.id_safra and (
                        normalizar_rateio(r.rateio)
                        or self.chaves_tipo.get(r.local_ativo, "") == TIPO_PRODUCAO
                    )
                ]
            self.todos_itens = [
                ItemNotaDisplayRecord(
                    id=r.id or 0,
                    id_nota=r.id_nota,
                    num_nota=r.num_nota,
                    data=r.data,
                    fornecedor=r.fornecedor,
                    produto=r.produto,
                    quantidade=r.quantidade,
                    unidade=r.unidade,
                    preco_unitario=r.preco_unitario,
                    valor_total=r.valor_total,
                    natureza=r.natureza,
                    categoria=r.categoria,
                    aplicacao=r.aplicacao,
                    local_ativo=r.local_ativo,
                    safra=r.safra or "",
                    observacao=r.observacao,
                )
                for r in rows
            ]
            self._apply_itens_sort()

    def _recalculate_quitado(self, nota_id: int, session):
        nota = session.get(Nota, nota_id)
        if not nota:
            return
        parcelas = session.exec(
            select(Parcela).where(Parcela.id_nota == nota_id)
        ).all()
        nota.quitado = bool(parcelas) and all(p.id_financeiro is not None for p in parcelas)
        session.add(nota)

    def _build_parcelas(self, nota_id: int, valor: float) -> list:
        if self.f_tipo_pagamento == "à vista":
            return [Parcela(
                id_nota=nota_id,
                num_parcela=1,
                total_parcelas=1,
                data_vencimento=self.f_data,
                valor=valor,
            )]
        elif self.f_tipo_pagamento == "à prazo":
            return [Parcela(
                id_nota=nota_id,
                num_parcela=1,
                total_parcelas=1,
                data_vencimento=self.f_data_vencimento or self.f_data,
                valor=valor,
            )]
        elif self.f_tipo_pagamento == "parcelado":
            n = len(self.f_parcelas)
            return [
                Parcela(
                    id_nota=nota_id,
                    num_parcela=p.num,
                    total_parcelas=n,
                    data_vencimento=p.data_vencimento,
                    valor=money_str_to_float(p.valor),
                )
                for p in self.f_parcelas
            ]
        return []

    def _gerar_parcelas_form(self):
        n = max(1, min(12, self.f_num_parcelas))
        valor_total = self.f_valor_total
        try:
            base = datetime.date.fromisoformat(self.f_data_primeira_parcela or self.f_data)
        except ValueError:
            base = datetime.date.today()
        valor_parcela = round(valor_total / n, 2)
        parcelas = []
        soma_parcial = 0.0
        for i in range(n):
            if i == n - 1:
                valor = round(valor_total - soma_parcial, 2)
            else:
                valor = valor_parcela
                soma_parcial = round(soma_parcial + valor, 2)
            parcelas.append(ParcelaFormData(
                num=i + 1,
                valor=float_to_money_mask(valor),
                data_vencimento=_add_months(base, i).isoformat(),
            ))
        self.f_parcelas = parcelas

    # ── Filtros ────────────────────────────────────────────────────────────────

    def toggle_show_all_notas(self):
        self.show_all_notas = not self.show_all_notas

    def toggle_show_all_itens(self):
        self.show_all_itens = not self.show_all_itens

    def set_filtro_data_inicio(self, v: str): self.filtro_data_inicio = v
    def set_filtro_data_fim(self, v: str): self.filtro_data_fim = v
    def set_filtro_num_nota(self, v: str): self.filtro_num_nota = v
    def set_filtro_fornecedor(self, v: str): self.filtro_fornecedor = v
    def set_filtro_responsavel(self, v: str): self.filtro_responsavel = v
    def set_filtro_valor_min(self, v: str): self.filtro_valor_min = format_money_mask(v) if v else ""
    def set_filtro_valor_max(self, v: str): self.filtro_valor_max = format_money_mask(v) if v else ""
    def set_filtro_forma_pagamento(self, v: str): self.filtro_forma_pagamento = v
    def set_filtro_tipo_pagamento(self, v: str): self.filtro_tipo_pagamento = v
    def set_filtro_status(self, v: str): self.filtro_status = v
    def set_filtro_reembolsado(self, v: str): self.filtro_reembolsado = v

    def aplicar_filtros(self): self._load_records()

    def limpar_filtros(self):
        self.filtro_data_inicio = ""
        self.filtro_data_fim = ""
        self.filtro_num_nota = ""
        self.filtro_fornecedor = ""
        self.filtro_responsavel = ""
        self.filtro_valor_min = ""
        self.filtro_valor_max = ""
        self.filtro_forma_pagamento = ""
        self.filtro_tipo_pagamento = ""
        self.filtro_status = ""
        self.filtro_reembolsado = ""
        self._load_records()

    def set_filtro_item_data_inicio(self, v: str): self.filtro_item_data_inicio = v
    def set_filtro_item_data_fim(self, v: str): self.filtro_item_data_fim = v
    def set_filtro_item_num_nota(self, v: str): self.filtro_item_num_nota = v
    def set_filtro_item_fornecedor(self, v: str): self.filtro_item_fornecedor = v
    def set_filtro_item_produto(self, v: str): self.filtro_item_produto = v
    def set_filtro_item_valor_min(self, v: str): self.filtro_item_valor_min = format_money_mask(v) if v else ""
    def set_filtro_item_valor_max(self, v: str): self.filtro_item_valor_max = format_money_mask(v) if v else ""
    def set_filtro_item_natureza(self, v: str): self.filtro_item_natureza = v
    def set_filtro_item_categoria(self, v: str): self.filtro_item_categoria = v
    def set_filtro_item_aplicacao(self, v: str): self.filtro_item_aplicacao = v
    def set_filtro_item_local_ativo(self, v: str): self.filtro_item_local_ativo = v
    def set_filtro_item_safra(self, v: str): self.filtro_item_safra = v
    def set_filtro_item_pendencia(self, v: str): self.filtro_item_pendencia = v

    def aplicar_filtros_itens(self): self._load_todos_itens()

    def limpar_filtros_itens(self):
        self.filtro_item_data_inicio = ""
        self.filtro_item_data_fim = ""
        self.filtro_item_num_nota = ""
        self.filtro_item_fornecedor = ""
        self.filtro_item_produto = ""
        self.filtro_item_valor_min = ""
        self.filtro_item_valor_max = ""
        self.filtro_item_natureza = ""
        self.filtro_item_categoria = ""
        self.filtro_item_aplicacao = ""
        self.filtro_item_local_ativo = ""
        self.filtro_item_safra = ""
        self.filtro_item_pendencia = ""
        self._load_todos_itens()

    def download_notas_csv(self):
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "ID", "Data", "Nº Nota", "Fornecedor", "Valor Produtos", "Desconto",
            "Multa", "Juros", "Frete", "Valor Total", "Forma Pagamento",
            "Tipo Pagamento", "Responsável", "Intermediário", "Reembolsado",
            "Quitado", "Status", "Observação",
        ])
        for r in self.notas:
            writer.writerow([
                r.id, r.data, r.num_nota, r.fornecedor, r.valor_produtos,
                r.desconto, r.multa, r.juros, r.frete, r.valor_total,
                r.forma_pagamento, r.tipo_pagamento, r.responsavel,
                r.intermediario, "Sim" if r.reembolsado else "Não",
                "Sim" if r.quitado else "Não", r.status, r.observacao,
            ])
        return rx.download(data=buf.getvalue().encode("utf-8-sig"), filename="notas.csv")

    def download_itens_csv(self):
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "ID", "ID Nota", "Nº Nota", "Data", "Fornecedor", "Produto",
            "Quantidade", "Unidade", "Preço Unitário", "Valor Total",
            "Natureza", "Categoria", "Aplicação",
            "Chave de Rateio", "Safra", "Observação",
        ])
        for r in self.todos_itens:
            writer.writerow([
                r.id, r.id_nota, r.num_nota, r.data, r.fornecedor, r.produto,
                r.quantidade, r.unidade, r.preco_unitario, r.valor_total,
                r.natureza, r.categoria, r.aplicacao,
                r.local_ativo, r.safra, r.observacao,
            ])
        return rx.download(data=buf.getvalue().encode("utf-8-sig"), filename="itens.csv")

    # ── Dialog principal ───────────────────────────────────────────────────────

    def open_new(self):
        self.editing_id = 0
        self.editing_parcelas = []
        self.f_data = datetime.date.today().isoformat()
        self.f_num_nota = ""
        self.f_id_fornecedor = 0
        self.f_fornecedor_display = ""
        self.f_observacao = ""
        self.f_forma_pagamento = ""
        self.f_responsavel = ""
        self.f_intermediario = ""
        self.f_reembolsado = False
        self.f_natureza = ""
        self.f_categoria = ""
        self.f_aplicacao = ""
        self.f_local_ativo = ""
        self.f_safra = ""
        self.f_tipo_pagamento = "à vista"
        self.f_data_vencimento = ""
        self.f_num_parcelas = 2
        self.f_data_primeira_parcela = ""
        self.f_parcelas = []
        self.f_desconto = "0,00"
        self.f_multa = "0,00"
        self.f_juros = "0,00"
        self.f_frete = "0,00"
        self.f_itens = []
        self.f_next_local_idx = 1
        self.f_item_visible = False
        self.f_item_local_idx = -1
        self.dialog_open = True

    def open_edit(self, rec: NotaRecord):
        hoje_str = datetime.date.today().isoformat()
        self.editing_id = rec.id
        self.f_data = rec.data
        self.f_num_nota = rec.num_nota
        self.f_id_fornecedor = rec.id_fornecedor
        self.f_fornecedor_display = ""
        for f in self.todos_fornecedores:
            if f.id == rec.id_fornecedor:
                self.f_fornecedor_display = f"{f.nome} — {f.cnpj_cpf}"
                break
        self.f_observacao = rec.observacao
        self.f_desconto = float_to_money_mask(rec.desconto)
        self.f_multa = float_to_money_mask(rec.multa)
        self.f_juros = float_to_money_mask(rec.juros)
        self.f_frete = float_to_money_mask(rec.frete)
        self.f_forma_pagamento = rec.forma_pagamento
        self.f_responsavel = rec.responsavel
        self.f_intermediario = rec.intermediario
        self.f_reembolsado = rec.reembolsado
        self.f_natureza = ""
        self.f_categoria = ""
        self.f_aplicacao = ""
        self.f_local_ativo = ""
        self.f_safra = ""
        self.f_tipo_pagamento = rec.tipo_pagamento
        self.f_data_vencimento = ""
        self.f_num_parcelas = 2
        self.f_data_primeira_parcela = ""
        self.f_parcelas = []
        self.f_item_visible = False
        self.f_item_local_idx = -1

        with rx.session() as session:
            parcelas = session.exec(
                select(Parcela)
                .where(Parcela.id_nota == rec.id)
                .order_by(Parcela.num_parcela)
            ).all()
            self.editing_parcelas = [
                ParcelaRecord(
                    id=p.id_parcela or 0,
                    num_parcela=p.num_parcela,
                    total_parcelas=p.total_parcelas,
                    data_vencimento=p.data_vencimento,
                    valor=p.valor,
                    pago=p.id_financeiro is not None,
                    vencido=(
                        p.id_financeiro is None
                        and bool(p.data_vencimento)
                        and p.data_vencimento < hoje_str
                    ),
                )
                for p in parcelas
            ]

            itens = session.exec(
                select(ItemNota)
                .where(ItemNota.id_nota == rec.id)
                .order_by(ItemNota.produto)
            ).all()
            local_items = []
            for i, r in enumerate(itens):
                local_items.append(ItemFormData(
                    local_idx=i + 1,
                    db_id=r.id or 0,
                    produto=r.produto,
                    quantidade=str(r.quantidade),
                    unidade=r.unidade,
                    preco_unitario=float_to_money_mask(r.preco_unitario),
                    valor_total=r.valor_total,
                    observacao=r.observacao,
                    natureza=r.natureza,
                    categoria=r.categoria,
                    aplicacao=r.aplicacao,
                    local_ativo=r.local_ativo,
                    safra=r.safra or "",
                    rateio_json=json.dumps(normalizar_rateio(r.rateio)),
                ))
            self.f_itens = local_items
            self.f_next_local_idx = len(itens) + 1

        self.dialog_open = True

    def close_dialog(self):
        self.dialog_open = False

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    # ── Setters do form da Nota ────────────────────────────────────────────────

    def set_f_data(self, v: str): self.f_data = v
    def set_f_num_nota(self, v: str): self.f_num_nota = v
    def set_f_observacao(self, v: str): self.f_observacao = v
    def set_f_forma_pagamento(self, v: str): self.f_forma_pagamento = v
    def set_f_responsavel(self, v: str): self.f_responsavel = v
    def set_f_reembolsado(self, v: bool): self.f_reembolsado = v
    def set_f_natureza(self, v: str): self.f_natureza = v
    def set_f_categoria(self, v: str): self.f_categoria = v
    def set_f_aplicacao(self, v: str): self.f_aplicacao = v
    def set_f_local_ativo(self, v: str):
        self.f_local_ativo = v
        if self.f_safra not in self.safras_por_chave.get(v, []):
            self.f_safra = ""

    def set_f_safra(self, v: str): self.f_safra = v

    def set_f_tipo_pagamento(self, v: str):
        self.f_tipo_pagamento = v
        if v == "parcelado":
            self._gerar_parcelas_form()
        else:
            self.f_parcelas = []

    def set_f_data_vencimento(self, v: str): self.f_data_vencimento = v

    def set_f_data_primeira_parcela(self, v: str):
        self.f_data_primeira_parcela = v
        if self.f_tipo_pagamento == "parcelado":
            self._gerar_parcelas_form()

    def set_f_num_parcelas(self, v: str):
        try:
            n = int(v)
        except ValueError:
            return
        self.f_num_parcelas = max(1, min(12, n))
        if self.f_tipo_pagamento == "parcelado":
            self._gerar_parcelas_form()

    def set_f_parcela_valor(self, num: int, v: str):
        parcelas = list(self.f_parcelas)
        for i, p in enumerate(parcelas):
            if p.num == num:
                parcelas[i] = ParcelaFormData(
                    num=p.num, valor=format_money_mask(v), data_vencimento=p.data_vencimento
                )
                break
        self.f_parcelas = parcelas

    def set_f_parcela_data(self, num: int, v: str):
        parcelas = list(self.f_parcelas)
        for i, p in enumerate(parcelas):
            if p.num == num:
                parcelas[i] = ParcelaFormData(num=p.num, valor=p.valor, data_vencimento=v)
                break
        self.f_parcelas = parcelas

    def set_parcela_erro_open(self, v: bool):
        self.parcela_erro_open = v

    # ── Gestão de itens inline ─────────────────────────────────────────────────

    def show_item_form(self):
        self.f_item_local_idx = -1
        self.f_item_db_id = 0
        self.f_item_produto = ""
        self.f_item_quantidade = "1"
        self.f_item_unidade = "un"
        self.f_item_preco_unitario = "0,00"
        self.f_item_observacao = ""
        self.f_item_natureza = self.f_natureza
        self.f_item_categoria = self.f_categoria
        self.f_item_aplicacao = self.f_aplicacao
        self.f_item_local_ativo = self.f_local_ativo
        self.f_item_safra = self.f_safra
        self.f_item_rateio_json = ""
        self.f_item_chave_original = ""
        self.f_item_error = ""
        self.f_item_visible = True

    def edit_item(self, local_idx: int):
        for item in self.f_itens:
            if item.local_idx == local_idx:
                self.f_item_local_idx = local_idx
                self.f_item_db_id = item.db_id
                self.f_item_produto = item.produto
                self.f_item_quantidade = item.quantidade
                self.f_item_unidade = item.unidade
                self.f_item_preco_unitario = item.preco_unitario
                self.f_item_observacao = item.observacao
                self.f_item_natureza = item.natureza or self.f_natureza
                self.f_item_categoria = item.categoria or self.f_categoria
                self.f_item_aplicacao = item.aplicacao or self.f_aplicacao
                self.f_item_local_ativo = item.local_ativo or self.f_local_ativo
                self.f_item_safra = item.safra or (self.f_safra if not item.local_ativo else "")
                self.f_item_rateio_json = item.rateio_json
                self.f_item_chave_original = item.local_ativo
                self.f_item_error = ""
                self.f_item_visible = True
                break

    def cancel_item_form(self):
        self.f_item_visible = False
        self.f_item_local_idx = -1

    def add_or_update_item(self):
        if not self.f_item_produto.strip():
            self.f_item_error = "Informe o produto."
            return
        try:
            qtd = float(self.f_item_quantidade.replace(",", "."))
        except ValueError:
            self.f_item_error = "Quantidade inválida."
            return
        producao = self.chaves_tipo.get(self.f_item_local_ativo, "") == TIPO_PRODUCAO
        safra = self.f_item_safra if producao else ""
        erro = self._erro_classificacao(self.f_item_local_ativo, safra)
        if erro:
            self.f_item_error = erro
            return
        self.f_item_error = ""
        # Mesma chave de antes: mantém o rateio gravado no item; chave trocada: usa a atual
        rateio_json = (self.f_item_rateio_json
                       if self.f_item_local_ativo == self.f_item_chave_original else "")
        preco = money_str_to_float(self.f_item_preco_unitario)
        total = round(qtd * preco, 2)

        if self.f_item_local_idx == -1:
            novo = ItemFormData(
                local_idx=self.f_next_local_idx,
                db_id=self.f_item_db_id,
                produto=self.f_item_produto.strip(),
                quantidade=self.f_item_quantidade,
                unidade=self.f_item_unidade,
                preco_unitario=self.f_item_preco_unitario,
                valor_total=total,
                observacao=self.f_item_observacao,
                natureza=self.f_item_natureza,
                categoria=self.f_item_categoria,
                aplicacao=self.f_item_aplicacao,
                local_ativo=self.f_item_local_ativo,
                safra=safra,
                rateio_json=rateio_json,
            )
            self.f_itens = [*self.f_itens, novo]
            self.f_next_local_idx += 1
        else:
            items = list(self.f_itens)
            for i, item in enumerate(items):
                if item.local_idx == self.f_item_local_idx:
                    items[i] = ItemFormData(
                        local_idx=item.local_idx,
                        db_id=item.db_id,
                        produto=self.f_item_produto.strip(),
                        quantidade=self.f_item_quantidade,
                        unidade=self.f_item_unidade,
                        preco_unitario=self.f_item_preco_unitario,
                        valor_total=total,
                        observacao=self.f_item_observacao,
                        natureza=self.f_item_natureza,
                        categoria=self.f_item_categoria,
                        aplicacao=self.f_item_aplicacao,
                        local_ativo=self.f_item_local_ativo,
                        safra=safra,
                        rateio_json=rateio_json,
                    )
                    break
            self.f_itens = items

        self.f_item_visible = False
        self.f_item_local_idx = -1

    def remove_item(self, local_idx: int):
        self.f_itens = [item for item in self.f_itens if item.local_idx != local_idx]

    def set_f_item_produto(self, v: str): self.f_item_produto = v
    def set_f_item_quantidade(self, v: str): self.f_item_quantidade = v
    def set_f_item_unidade(self, v: str): self.f_item_unidade = v
    def set_f_item_preco_unitario(self, v: str): self.f_item_preco_unitario = format_money_mask(v)
    def set_f_item_observacao(self, v: str): self.f_item_observacao = v
    def set_f_item_natureza(self, v: str): self.f_item_natureza = v
    def set_f_item_categoria(self, v: str): self.f_item_categoria = v
    def set_f_item_aplicacao(self, v: str): self.f_item_aplicacao = v
    def set_f_item_local_ativo(self, v: str):
        self.f_item_local_ativo = v
        if self.f_item_safra not in self.safras_por_chave.get(v, []):
            self.f_item_safra = ""

    def set_f_item_safra(self, v: str): self.f_item_safra = v

    # ── Salvar / Deletar ───────────────────────────────────────────────────────

    def save(self):
        if not self.f_id_fornecedor:
            return

        # Toda nota precisa de chave de rateio em cada item (e safra nas chaves de Produção)
        for fi in self.f_itens:
            chave = fi.local_ativo or self.f_local_ativo
            producao = self.chaves_tipo.get(chave, "") == TIPO_PRODUCAO
            erro = self._erro_classificacao(chave, (fi.safra or self.f_safra) if producao else "")
            if erro:
                self.parcela_erro_titulo = "Classificação incompleta"
                self.parcela_erro_msg = (
                    f'Item "{fi.produto}": {erro} Edite o item ou preencha a chave/safra padrão da nota.'
                )
                self.parcela_erro_open = True
                return

        if (
            not self.editing_id
            and self.f_tipo_pagamento == "parcelado"
            and abs(self.f_parcelas_diferenca) > 0.01
        ):
            diff = self.f_parcelas_diferenca
            if diff > 0:
                detalhe = f"Faltam {_fmt(abs(diff))} para completar o valor total."
            else:
                detalhe = f"As parcelas somam {_fmt(abs(diff))} a mais que o valor total."
            self.parcela_erro_titulo = "Divergência nas Parcelas"
            self.parcela_erro_msg = (
                f"A soma das parcelas ({self.f_parcelas_soma_fmt}) é diferente do valor "
                f"total da nota ({self.f_valor_total_fmt}). {detalhe}"
            )
            self.parcela_erro_open = True
            return

        valor_total = self.f_valor_total
        valor_produtos = self.f_valor_produtos
        data_nota = self.f_data or datetime.date.today().isoformat()
        desconto = money_str_to_float(self.f_desconto)
        multa = money_str_to_float(self.f_multa)
        juros = money_str_to_float(self.f_juros)
        frete = money_str_to_float(self.f_frete)

        with rx.session() as session:
            forn = session.get(Fornecedor, self.f_id_fornecedor)
            fornecedor_nome = forn.nome if forn else ""
            fornecedor_cnpj = forn.cnpj_cpf if forn else ""

            if self.editing_id:
                nota = session.get(Nota, self.editing_id)
                if nota:
                    nota.data = data_nota
                    nota.num_nota = self.f_num_nota
                    nota.fornecedor = fornecedor_nome
                    nota.cnpj_cpf = fornecedor_cnpj
                    nota.id_fornecedor = self.f_id_fornecedor
                    nota.valor_produtos = valor_produtos
                    nota.desconto = desconto
                    nota.multa = multa
                    nota.juros = juros
                    nota.frete = frete
                    nota.valor_total = valor_total
                    nota.observacao = self.f_observacao
                    nota.forma_pagamento = self.f_forma_pagamento
                    nota.tipo_pagamento = self.f_tipo_pagamento
                    nota.responsavel = self.f_responsavel
                    nota.intermediario = self.f_intermediario
                    nota.reembolsado = self.f_reembolsado
                    session.add(nota)
                    session.commit()

                    # Recria itens
                    for old in session.exec(
                        select(ItemNota).where(ItemNota.id_nota == self.editing_id)
                    ).all():
                        session.delete(old)
                    session.commit()

                    for fi in self.f_itens:
                        session.add(self._make_item_nota(session, fi, self.editing_id, data_nota, fornecedor_nome))
                    session.commit()
                    self._recalculate_quitado(self.editing_id, session)
                    session.commit()
            else:
                nota = Nota(
                    data=data_nota,
                    num_nota=self.f_num_nota,
                    fornecedor=fornecedor_nome,
                    cnpj_cpf=fornecedor_cnpj,
                    id_fornecedor=self.f_id_fornecedor,
                    valor_produtos=valor_produtos,
                    desconto=desconto,
                    multa=multa,
                    juros=juros,
                    frete=frete,
                    valor_total=valor_total,
                    observacao=self.f_observacao,
                    forma_pagamento=self.f_forma_pagamento,
                    tipo_pagamento=self.f_tipo_pagamento,
                    responsavel=self.f_responsavel,
                    intermediario=self.f_intermediario,
                    reembolsado=self.f_reembolsado,
                    ids_parcela=[],
                )
                session.add(nota)
                session.commit()
                session.refresh(nota)
                nota_id = nota.id_nota or 0

                for fi in self.f_itens:
                    session.add(self._make_item_nota(session, fi, nota_id, data_nota, fornecedor_nome))

                parcelas = self._build_parcelas(nota_id, valor_total)
                for p in parcelas:
                    session.add(p)
                session.commit()
                for p in parcelas:
                    session.refresh(p)

                nota.ids_parcela = [p.id_parcela for p in parcelas if p.id_parcela]
                session.add(nota)
                session.commit()
                self._recalculate_quitado(nota_id, session)
                session.commit()

        self.dialog_open = False
        self._load_records()
        self._load_todos_itens()

    def _make_item_nota(self, session, fi: ItemFormData, nota_id: int, data_nota: str,
                        fornecedor_nome: str = "") -> ItemNota:
        try:
            qtd = float(fi.quantidade.replace(",", "."))
        except ValueError:
            qtd = 0.0
        preco = money_str_to_float(fi.preco_unitario)
        return ItemNota(
            id_nota=nota_id,
            data=data_nota,
            num_nota=self.f_num_nota,
            produto=fi.produto,
            fornecedor=fornecedor_nome,
            quantidade=qtd,
            unidade=fi.unidade,
            preco_unitario=preco,
            valor_total=fi.valor_total,
            observacao=fi.observacao,
            natureza=fi.natureza or self.f_natureza,
            categoria=fi.categoria or self.f_categoria,
            aplicacao=fi.aplicacao or self.f_aplicacao,
            **self._resolver_classificacao(session, fi),
        )

    def delete(self, nota_id: int):
        with rx.session() as session:
            for item in session.exec(
                select(ItemNota).where(ItemNota.id_nota == nota_id)
            ).all():
                session.delete(item)
            for p in session.exec(
                select(Parcela).where(Parcela.id_nota == nota_id)
            ).all():
                if p.id_financeiro:
                    fin = session.get(Financeiro, p.id_financeiro)
                    if fin:
                        fin.ids_parcela = [
                            x for x in _parse_ids(fin.ids_parcela) if x != p.id_parcela
                        ]
                        session.add(fin)
                session.delete(p)
            nota = session.get(Nota, nota_id)
            if nota:
                session.delete(nota)
            session.commit()
        self._load_records()
        self._load_todos_itens()

    # ── Importação de nota fiscal via IA ───────────────────────────────────────

    def _reset_nota_import(self):
        self.nota_import_step = "upload"
        self.nota_import_processando = False
        self.nota_import_error = ""
        self.nota_import_items = []
        self.nota_h_data = ""
        self.nota_h_num_nota = ""
        self.nota_h_fornecedor = ""
        self.nota_h_valor = "0,00"
        self.nota_h_desconto = "0,00"
        self.nota_h_multa = "0,00"
        self.nota_h_juros = "0,00"
        self.nota_h_frete = "0,00"
        self.nota_h_forma_pagamento = ""
        self.nota_h_observacao = ""
        self.nota_h_tipo_pagamento = "à vista"
        self.nota_h_data_vencimento = ""
        self.nota_h_num_parcelas = 2
        self.nota_h_data_primeira_parcela = ""
        self.nota_h_natureza = ""
        self.nota_h_categoria = ""
        self.nota_h_aplicacao = ""
        self.nota_h_local_ativo = ""
        self.nota_edit_idx = -1
        self.nota_edit_natureza = ""
        self.nota_edit_categoria = ""
        self.nota_edit_aplicacao = ""
        self.nota_edit_local_ativo = ""
        self.nota_import_cnpj = ""
        self.nota_import_razao_social = ""
        self.nota_import_endereco = ""
        self.nota_import_telefone = ""
        self.nota_import_email = ""
        self.nota_import_id_fornecedor = 0
        self.nota_import_fornecedor_nome = ""
        self.fornecedor_opcoes = []
        self.nf_selected_nome = ""
        self.nf_nome = ""
        self.nf_razao_social = ""
        self.nf_cnpj_cpf = ""
        self.nf_endereco = ""
        self.nf_telefone = ""
        self.nf_email = ""

    def open_nota_import(self):
        self._reset_nota_import()
        self.nota_import_dialog_open = True

    def set_nota_import_dialog_open(self, v: bool):
        self.nota_import_dialog_open = v
        if not v:
            self._reset_nota_import()

    def set_nota_import_step(self, v: str):
        self.nota_import_step = v

    async def handle_nota_upload(self, files: list[rx.UploadFile]):
        if not files:
            return
        self.nota_import_processando = True
        self.nota_import_step = "loading"
        yield
        try:
            data = await files[0].read()
            result = parse_nota_fiscal(data)
            self.nota_h_data = result.data
            self.nota_h_num_nota = result.num_nota
            self.nota_h_fornecedor = result.fornecedor
            self.nota_h_valor = float_to_money_mask(result.valor_produtos)
            self.nota_h_desconto = float_to_money_mask(result.desconto)
            self.nota_h_multa = float_to_money_mask(result.multa)
            self.nota_h_juros = float_to_money_mask(result.juros)
            self.nota_h_frete = float_to_money_mask(result.frete)
            self.nota_h_forma_pagamento = result.forma_pagamento
            self.nota_h_observacao = result.observacao
            self.nota_import_items = result.itens
            self.nota_import_cnpj = result.cnpj_cpf
            self.nota_import_razao_social = result.razao_social
            self.nota_import_endereco = result.endereco
            self.nota_import_telefone = result.telefone
            self.nota_import_email = result.email
            self._check_fornecedor_pos_parse()
        except Exception as e:
            self.nota_import_error = str(e)
            self.nota_import_step = "upload"
        finally:
            self.nota_import_processando = False

    def _check_fornecedor_pos_parse(self):
        if self.nota_import_cnpj:
            with rx.session() as session:
                found = session.exec(
                    select(Fornecedor).where(Fornecedor.cnpj_cpf == self.nota_import_cnpj)
                ).first()
            if found:
                self.nota_import_id_fornecedor = found.id_fornecedor or 0
                self.nota_import_fornecedor_nome = found.nome
                self.ir_para_formulario_nota()
            else:
                self.nf_nome = self.nota_h_fornecedor
                self.nf_razao_social = self.nota_import_razao_social
                self.nf_cnpj_cpf = self.nota_import_cnpj
                self.nf_endereco = self.nota_import_endereco
                self.nf_telefone = self.nota_import_telefone
                self.nf_email = self.nota_import_email
                self.nota_import_step = "fornecedor_novo"
        else:
            self._load_fornecedores()
            self.nf_selected_nome = ""
            self.nf_error = ""
            self.nota_import_id_fornecedor = 0
            self.nota_import_step = "fornecedor_selecionar"

    def salvar_novo_fornecedor(self):
        if not self.nf_nome.strip() or not self.nf_cnpj_cpf.strip():
            self.nf_error = "Nome e CNPJ/CPF são obrigatórios."
            return
        self.nf_error = ""
        with rx.session() as session:
            f = Fornecedor(
                nome=self.nf_nome.strip(),
                razao_social=self.nf_razao_social.strip(),
                cnpj_cpf=self.nf_cnpj_cpf.strip(),
                endereco=self.nf_endereco.strip(),
                telefone=self.nf_telefone.strip(),
                email=self.nf_email.strip(),
            )
            session.add(f)
            session.commit()
            session.refresh(f)
            self.nota_import_id_fornecedor = f.id_fornecedor or 0
            self.nota_import_fornecedor_nome = f.nome
        self.ir_para_formulario_nota()

    def confirmar_fornecedor_selecionar(self):
        if not self.nota_import_id_fornecedor:
            self.nf_error = "Selecione um fornecedor para continuar."
            return
        self.nf_error = ""
        self.ir_para_formulario_nota()

    def ir_cadastrar_fornecedor_novo(self):
        self.nf_nome = ""
        self.nf_razao_social = ""
        self.nf_cnpj_cpf = ""
        self.nf_endereco = ""
        self.nf_telefone = ""
        self.nf_email = ""
        self.nf_error = ""
        self.nota_import_step = "fornecedor_novo"

    def ir_selecionar_fornecedor(self):
        self.nf_selected_nome = ""
        self.nf_error = ""
        self.nota_import_id_fornecedor = 0
        self.nota_import_step = "fornecedor_selecionar"

    def set_nf_selected_nome(self, v: str):
        self.nf_selected_nome = v
        self.nf_error = ""
        for f in self.todos_fornecedores:
            if f"{f.nome} — {f.cnpj_cpf}" == v:
                self.nota_import_id_fornecedor = f.id
                self.nota_import_fornecedor_nome = f.nome
                return
        self.nota_import_id_fornecedor = 0
        self.nota_import_fornecedor_nome = ""

    def set_nf_nome(self, v: str): self.nf_nome = v
    def set_nf_razao_social(self, v: str): self.nf_razao_social = v
    def set_nf_cnpj_cpf(self, v: str): self.nf_cnpj_cpf = v
    def set_nf_endereco(self, v: str): self.nf_endereco = v
    def set_nf_telefone(self, v: str): self.nf_telefone = v
    def set_nf_email(self, v: str): self.nf_email = v

    def toggle_nota_item(self, idx: int):
        for item in self.nota_import_items:
            if item.idx == idx:
                item.selecionado = not item.selecionado
        self.nota_import_items = list(self.nota_import_items)

    def start_edit_nota_item(self, idx: int):
        for item in self.nota_import_items:
            if item.idx == idx:
                self.nota_edit_idx = idx
                self.nota_edit_produto = item.produto
                self.nota_edit_quantidade = str(item.quantidade)
                self.nota_edit_unidade = item.unidade
                self.nota_edit_preco_unitario = float_to_money_mask(item.preco_unitario)
                self.nota_edit_observacao = item.observacao
                self.nota_edit_natureza = item.natureza or self.nota_h_natureza
                self.nota_edit_categoria = item.categoria or self.nota_h_categoria
                self.nota_edit_aplicacao = item.aplicacao or self.nota_h_aplicacao
                self.nota_edit_local_ativo = item.local_ativo or self.nota_h_local_ativo
                break

    def cancel_edit_nota_item(self):
        self.nota_edit_idx = -1

    def save_edit_nota_item(self):
        try:
            qtd = float(self.nota_edit_quantidade.replace(",", "."))
        except ValueError:
            return
        preco = money_str_to_float(self.nota_edit_preco_unitario)
        total = round(qtd * preco, 2)
        for item in self.nota_import_items:
            if item.idx == self.nota_edit_idx:
                item.produto = self.nota_edit_produto.strip()
                item.quantidade = qtd
                item.unidade = self.nota_edit_unidade
                item.preco_unitario = preco
                item.valor_total = total
                item.observacao = self.nota_edit_observacao
                item.natureza = self.nota_edit_natureza
                item.categoria = self.nota_edit_categoria
                item.aplicacao = self.nota_edit_aplicacao
                item.local_ativo = self.nota_edit_local_ativo
                break
        self.nota_import_items = list(self.nota_import_items)
        self.nota_edit_idx = -1

    def confirmar_nota_import(self):
        if not self.nota_import_id_fornecedor:
            return

        data_nota = self.nota_h_data or datetime.date.today().isoformat()
        selected = [
            item for item in self.nota_import_items
            if item.selecionado and item.produto.strip()
        ]
        if selected:
            valor_produtos = round(sum(item.valor_total for item in selected), 2)
        else:
            valor_produtos = money_str_to_float(self.nota_h_valor)
        desconto = money_str_to_float(self.nota_h_desconto)
        multa = money_str_to_float(self.nota_h_multa)
        juros = money_str_to_float(self.nota_h_juros)
        frete = money_str_to_float(self.nota_h_frete)
        valor_total = round(valor_produtos - desconto + multa + juros + frete, 2)

        with rx.session() as session:
            forn = session.get(Fornecedor, self.nota_import_id_fornecedor)
            fornecedor_nome = forn.nome if forn else ""
            fornecedor_cnpj = forn.cnpj_cpf if forn else ""

            nota = Nota(
                data=data_nota,
                num_nota=self.nota_h_num_nota,
                fornecedor=fornecedor_nome,
                cnpj_cpf=fornecedor_cnpj,
                id_fornecedor=self.nota_import_id_fornecedor,
                valor_produtos=valor_produtos,
                desconto=desconto,
                multa=multa,
                juros=juros,
                frete=frete,
                valor_total=valor_total,
                observacao=self.nota_h_observacao,
                forma_pagamento=self.nota_h_forma_pagamento,
                tipo_pagamento=self.nota_h_tipo_pagamento,
                responsavel="",
                reembolsado=False,
                ids_parcela=[],
            )
            session.add(nota)
            session.commit()
            session.refresh(nota)
            nota_id = nota.id_nota or 0

            # Parcelas de acordo com o tipo de pagamento
            if self.nota_h_tipo_pagamento == "à prazo":
                venc = self.nota_h_data_vencimento or data_nota
                parcelas_list = [Parcela(id_nota=nota_id, num_parcela=1, total_parcelas=1,
                                         data_vencimento=venc, valor=valor_total)]
            elif self.nota_h_tipo_pagamento == "parcelado":
                n = max(2, self.nota_h_num_parcelas)
                val_p = round(valor_total / n, 2)
                try:
                    base = datetime.date.fromisoformat(
                        self.nota_h_data_primeira_parcela or data_nota
                    )
                except ValueError:
                    base = datetime.date.today()
                parcelas_list = [
                    Parcela(id_nota=nota_id, num_parcela=i + 1, total_parcelas=n,
                            data_vencimento=_add_months(base, i).isoformat(), valor=val_p)
                    for i in range(n)
                ]
            else:  # à vista
                parcelas_list = [Parcela(id_nota=nota_id, num_parcela=1, total_parcelas=1,
                                          data_vencimento=data_nota, valor=valor_total)]

            for p in parcelas_list:
                session.add(p)
            session.commit()
            for p in parcelas_list:
                session.refresh(p)
            nota.ids_parcela = [p.id_parcela for p in parcelas_list if p.id_parcela]
            session.add(nota)

            for item in selected:
                session.add(ItemNota(
                    id_nota=nota_id,
                    data=data_nota,
                    num_nota=self.nota_h_num_nota,
                    produto=item.produto,
                    fornecedor=fornecedor_nome,
                    quantidade=item.quantidade,
                    unidade=item.unidade,
                    preco_unitario=item.preco_unitario,
                    valor_total=item.valor_total,
                    observacao=item.observacao,
                    natureza=item.natureza or self.nota_h_natureza,
                    categoria=item.categoria or self.nota_h_categoria,
                    aplicacao=item.aplicacao or self.nota_h_aplicacao,
                    local_ativo=item.local_ativo or self.nota_h_local_ativo,
                ))
            session.commit()

        self.nota_import_dialog_open = False
        self.nota_import_items = []
        self._load_records()
        self._load_todos_itens()

    def set_f_fornecedor_display(self, v: str):
        self.f_fornecedor_display = v
        for f in self.todos_fornecedores:
            if f"{f.nome} — {f.cnpj_cpf}" == v:
                self.f_id_fornecedor = f.id
                return
        self.f_id_fornecedor = 0

    def set_f_new_forn_open(self, v: bool):
        self.f_new_forn_open = v

    def open_new_forn_inline(self):
        self.nf_nome = ""
        self.nf_razao_social = ""
        self.nf_cnpj_cpf = ""
        self.nf_endereco = ""
        self.nf_telefone = ""
        self.nf_email = ""
        self.nf_error = ""
        self.f_new_forn_open = True

    def save_new_forn_inline(self):
        if not self.nf_nome.strip() or not self.nf_cnpj_cpf.strip():
            self.nf_error = "Nome e CNPJ/CPF são obrigatórios."
            return
        with rx.session() as session:
            f = Fornecedor(
                nome=self.nf_nome.strip(),
                razao_social=self.nf_razao_social.strip(),
                cnpj_cpf=self.nf_cnpj_cpf.strip(),
                endereco=self.nf_endereco.strip(),
                telefone=self.nf_telefone.strip(),
                email=self.nf_email.strip(),
            )
            session.add(f)
            session.commit()
            session.refresh(f)
            new_id = f.id_fornecedor or 0
        self._load_fornecedores()
        for fo in self.todos_fornecedores:
            if fo.id == new_id:
                self.f_id_fornecedor = fo.id
                self.f_fornecedor_display = f"{fo.nome} — {fo.cnpj_cpf}"
                break
        self.f_new_forn_open = False
        self.nf_error = ""

    def set_f_intermediario(self, v: str): self.f_intermediario = v
    def set_f_desconto(self, v: str): self.f_desconto = format_money_mask(v)
    def set_f_multa(self, v: str): self.f_multa = format_money_mask(v)
    def set_f_juros(self, v: str): self.f_juros = format_money_mask(v)
    def set_f_frete(self, v: str): self.f_frete = format_money_mask(v)

    # ── Confirmação de exclusão ────────────────────────────────────────────────

    def request_delete(self, nota_id: int):
        self.delete_confirm_id = nota_id
        self.delete_confirm_open = True

    def confirm_delete(self):
        if self.delete_confirm_id:
            self.delete(self.delete_confirm_id)
        self.delete_confirm_id = 0
        self.delete_confirm_open = False

    def cancel_delete(self):
        self.delete_confirm_id = 0
        self.delete_confirm_open = False

    def set_delete_confirm_open(self, v: bool):
        self.delete_confirm_open = v
        if not v:
            self.delete_confirm_id = 0

    # ── Transição importação → formulário ─────────────────────────────────────

    def ir_para_formulario_nota(self):
        """Transfere dados capturados na importação para o formulário padrão."""
        self._load_fornecedores()

        self.editing_id = 0
        self.editing_parcelas = []
        self.f_item_visible = False
        self.f_item_local_idx = -1

        self.f_data = self.nota_h_data or datetime.date.today().isoformat()
        self.f_num_nota = self.nota_h_num_nota
        self.f_id_fornecedor = self.nota_import_id_fornecedor
        self.f_fornecedor_display = ""
        for f in self.todos_fornecedores:
            if f.id == self.nota_import_id_fornecedor:
                self.f_fornecedor_display = f"{f.nome} — {f.cnpj_cpf}"
                break

        self.f_desconto = self.nota_h_desconto or "0,00"
        self.f_multa = self.nota_h_multa or "0,00"
        self.f_juros = self.nota_h_juros or "0,00"
        self.f_frete = self.nota_h_frete or "0,00"
        self.f_forma_pagamento = self.nota_h_forma_pagamento
        self.f_observacao = self.nota_h_observacao
        self.f_tipo_pagamento = self.nota_h_tipo_pagamento or "à vista"
        self.f_data_vencimento = self.nota_h_data_vencimento
        self.f_num_parcelas = self.nota_h_num_parcelas
        self.f_data_primeira_parcela = self.nota_h_data_primeira_parcela
        self.f_natureza = self.nota_h_natureza
        self.f_categoria = self.nota_h_categoria
        self.f_aplicacao = self.nota_h_aplicacao
        self.f_local_ativo = self.nota_h_local_ativo
        self.f_safra = ""
        self.f_responsavel = ""
        self.f_intermediario = ""
        self.f_reembolsado = False

        f_items = []
        for i, item in enumerate(self.nota_import_items):
            if not item.produto.strip():
                continue
            f_items.append(ItemFormData(
                local_idx=i + 1,
                db_id=0,
                produto=item.produto,
                quantidade=str(item.quantidade),
                unidade=item.unidade,
                preco_unitario=float_to_money_mask(item.preco_unitario),
                valor_total=item.valor_total,
                observacao=item.observacao,
                natureza=item.natureza or self.nota_h_natureza,
                categoria=item.categoria or self.nota_h_categoria,
                aplicacao=item.aplicacao or self.nota_h_aplicacao,
                local_ativo=item.local_ativo or self.nota_h_local_ativo,
            ))

        if not f_items:
            total = money_str_to_float(self.nota_h_valor)
            if total > 0:
                f_items.append(ItemFormData(
                    local_idx=1, db_id=0,
                    produto="Item importado", quantidade="1", unidade="un",
                    preco_unitario=float_to_money_mask(total), valor_total=total,
                ))

        self.f_itens = f_items
        self.f_next_local_idx = len(f_items) + 1

        self.nota_import_dialog_open = False
        self._reset_nota_import()
        self.dialog_open = True

    def set_nota_h_data(self, v: str): self.nota_h_data = v
    def set_nota_h_num_nota(self, v: str): self.nota_h_num_nota = v
    def set_nota_h_fornecedor(self, v: str): self.nota_h_fornecedor = v
    def set_nota_h_valor(self, v: str): self.nota_h_valor = format_money_mask(v)
    def set_nota_h_desconto(self, v: str): self.nota_h_desconto = format_money_mask(v)
    def set_nota_h_multa(self, v: str): self.nota_h_multa = format_money_mask(v)
    def set_nota_h_juros(self, v: str): self.nota_h_juros = format_money_mask(v)
    def set_nota_h_frete(self, v: str): self.nota_h_frete = format_money_mask(v)
    def set_nota_h_forma_pagamento(self, v: str): self.nota_h_forma_pagamento = v
    def set_nota_h_observacao(self, v: str): self.nota_h_observacao = v
    def set_nota_edit_produto(self, v: str): self.nota_edit_produto = v
    def set_nota_edit_quantidade(self, v: str): self.nota_edit_quantidade = v
    def set_nota_edit_unidade(self, v: str): self.nota_edit_unidade = v
    def set_nota_edit_preco_unitario(self, v: str): self.nota_edit_preco_unitario = format_money_mask(v)
    def set_nota_edit_observacao(self, v: str): self.nota_edit_observacao = v
    def set_nota_edit_natureza(self, v: str): self.nota_edit_natureza = v
    def set_nota_edit_categoria(self, v: str): self.nota_edit_categoria = v
    def set_nota_edit_aplicacao(self, v: str): self.nota_edit_aplicacao = v
    def set_nota_edit_local_ativo(self, v: str): self.nota_edit_local_ativo = v
    def set_nota_h_tipo_pagamento(self, v: str): self.nota_h_tipo_pagamento = v
    def set_nota_h_data_vencimento(self, v: str): self.nota_h_data_vencimento = v
    def set_nota_h_data_primeira_parcela(self, v: str): self.nota_h_data_primeira_parcela = v
    def set_nota_h_natureza(self, v: str): self.nota_h_natureza = v
    def set_nota_h_categoria(self, v: str): self.nota_h_categoria = v
    def set_nota_h_aplicacao(self, v: str): self.nota_h_aplicacao = v
    def set_nota_h_local_ativo(self, v: str): self.nota_h_local_ativo = v

    def set_nota_h_num_parcelas(self, v: str):
        try:
            self.nota_h_num_parcelas = max(2, int(v))
        except ValueError:
            pass

    def set_notas_sort(self, col: str):
        if self.notas_sort_col == col:
            self.notas_sort_asc = not self.notas_sort_asc
        else:
            self.notas_sort_col = col
            self.notas_sort_asc = True
        self._apply_notas_sort()

    def _apply_notas_sort(self):
        col = self.notas_sort_col
        rev = not self.notas_sort_asc
        self.notas = sorted(self.notas, key=lambda r: getattr(r, col), reverse=rev)

    def set_itens_sort(self, col: str):
        if self.itens_sort_col == col:
            self.itens_sort_asc = not self.itens_sort_asc
        else:
            self.itens_sort_col = col
            self.itens_sort_asc = True
        self._apply_itens_sort()

    def _apply_itens_sort(self):
        col = self.itens_sort_col
        rev = not self.itens_sort_asc
        self.todos_itens = sorted(self.todos_itens, key=lambda r: getattr(r, col), reverse=rev)


# ── UI helpers ─────────────────────────────────────────────────────────────────

def _sort_th_notas(label: str, col: str) -> rx.Component:
    return rx.table.column_header_cell(
        rx.hstack(
            rx.text(label, color="#334155"),
            rx.cond(
                NotasState.notas_sort_col == col,
                rx.cond(
                    NotasState.notas_sort_asc,
                    rx.icon("chevron-up", size=11, color="#3b82f6"),
                    rx.icon("chevron-down", size=11, color="#3b82f6"),
                ),
                rx.icon("chevrons-up-down", size=11, color="#cbd5e1"),
            ),
            spacing="1", align="center",
        ),
        cursor="pointer",
        on_click=NotasState.set_notas_sort(col),
        _hover={"background": "#f1f5f9"},
        user_select="none",
    )


def _sort_th_itens(label: str, col: str) -> rx.Component:
    return rx.table.column_header_cell(
        rx.hstack(
            rx.text(label, color="#334155"),
            rx.cond(
                NotasState.itens_sort_col == col,
                rx.cond(
                    NotasState.itens_sort_asc,
                    rx.icon("chevron-up", size=11, color="#3b82f6"),
                    rx.icon("chevron-down", size=11, color="#3b82f6"),
                ),
                rx.icon("chevrons-up-down", size=11, color="#cbd5e1"),
            ),
            spacing="1", align="center",
        ),
        cursor="pointer",
        on_click=NotasState.set_itens_sort(col),
        _hover={"background": "#f1f5f9"},
        user_select="none",
    )


def _bool_badge(value: bool, true_label: str, false_label: str) -> rx.Component:
    return rx.cond(
        value,
        rx.badge(true_label, color_scheme="green", variant="soft"),
        rx.badge(false_label, color_scheme="gray", variant="soft"),
    )


def _status_badge(status: rx.Var) -> rx.Component:
    return rx.match(
        status,
        ("quitado", rx.badge("Quitado", color_scheme="green", variant="soft")),
        ("vencido", rx.badge("Vencido!", color_scheme="red", variant="soft")),
        rx.badge("Em dia", color_scheme="amber", variant="soft"),
    )


def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _kpi_card(title: str, value: rx.Var, icon: str, color: str) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.text(title, size="2", color="#475569"),
                rx.spacer(),
                rx.icon(icon, size=16, color=color),
            ),
            rx.text(value, size="6", font_weight="700", color="#1e293b"),
        ),
        background="white",
        padding="1.25em",
        width="100%",
    )


def _parcela_row(p: ParcelaRecord) -> rx.Component:
    return rx.hstack(
        rx.text(
            "Parc. " + p.num_parcela.to_string() + "/" + p.total_parcelas.to_string(),
            size="1", width="70px",
        ),
        rx.text(p.data_vencimento, size="1", color="#475569", width="90px"),
        rx.text("R$ " + p.valor.to_string(), size="1", font_weight="500", width="90px"),
        rx.cond(
            p.pago,
            rx.badge("Pago", color_scheme="green", size="1", variant="soft"),
            rx.cond(
                p.vencido,
                rx.badge("Vencido", color_scheme="red", size="1", variant="soft"),
                rx.badge("Em dia", color_scheme="amber", size="1", variant="soft"),
            ),
        ),
        spacing="2", align="center", width="100%",
    )


def _parcela_form_row(p: ParcelaFormData) -> rx.Component:
    return rx.hstack(
        rx.text("Parcela " + p.num.to_string(), size="1", width="70px", color="#475569"),
        rx.input(
            placeholder="0,00", value=p.valor,
            on_change=lambda v: NotasState.set_f_parcela_valor(p.num, v),
            width="140px", size="2",
        ),
        rx.input(
            type="date", value=p.data_vencimento,
            on_change=lambda v: NotasState.set_f_parcela_data(p.num, v),
            width="160px", size="2",
        ),
        spacing="2", align="center", width="100%",
    )


# ── Sub-form de item ───────────────────────────────────────────────────────────

def _item_subform() -> rx.Component:
    return rx.box(
        rx.separator(width="100%", margin_y="0.5em"),
        rx.text(
            rx.cond(NotasState.f_item_local_idx >= 0, "Editar Produto", "Novo Produto"),
            size="2", font_weight="600", color="#1e293b", margin_bottom="0.5em",
        ),
        rx.grid(
            _form_field(
                "Produto *",
                rx.input(
                    placeholder="Nome do produto",
                    value=NotasState.f_item_produto,
                    on_change=NotasState.set_f_item_produto,
                    width="100%", size="2",
                ),
            ),
            _form_field(
                "Quantidade",
                rx.input(
                    placeholder="1",
                    value=NotasState.f_item_quantidade,
                    on_change=NotasState.set_f_item_quantidade,
                    width="100%", size="2",
                ),
            ),
            _form_field(
                "Unidade",
                rx.select(
                    UNIDADES,
                    value=NotasState.f_item_unidade,
                    on_change=NotasState.set_f_item_unidade,
                    width="100%", size="2",
                ),
            ),
            _form_field(
                "Preço Unitário (R$)",
                rx.input(
                    placeholder="0,00",
                    value=NotasState.f_item_preco_unitario,
                    on_change=NotasState.set_f_item_preco_unitario,
                    width="100%", size="2",
                ),
            ),
            columns="4", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Natureza",
                rx.select(
                    NotasState.opcoes_natureza,
                    value=NotasState.f_item_natureza,
                    on_change=NotasState.set_f_item_natureza,
                    placeholder="Selecionar...", width="100%", size="2",
                ),
            ),
            _form_field(
                "Categoria",
                rx.select(
                    NotasState.opcoes_categoria,
                    value=NotasState.f_item_categoria,
                    on_change=NotasState.set_f_item_categoria,
                    placeholder="Selecionar...", width="100%", size="2",
                ),
            ),
            _form_field(
                "Aplicação",
                rx.select(
                    NotasState.opcoes_aplicacao,
                    value=NotasState.f_item_aplicacao,
                    on_change=NotasState.set_f_item_aplicacao,
                    placeholder="Selecionar...", width="100%", size="2",
                ),
            ),
            columns="3", spacing="3", width="100%", margin_top="0.5em",
        ),
        rx.grid(
            _form_field(
                "Chave de rateio *",
                rx.select(
                    NotasState.opcoes_local_ativo,
                    value=NotasState.f_item_local_ativo,
                    on_change=NotasState.set_f_item_local_ativo,
                    placeholder="Onde o custo é aplicado...", width="100%", size="2",
                ),
            ),
            rx.cond(
                NotasState.f_item_chave_producao,
                _form_field(
                    "Safra *",
                    rx.select(
                        NotasState.f_item_safra_opcoes,
                        value=NotasState.f_item_safra,
                        on_change=NotasState.set_f_item_safra,
                        placeholder="Selecionar safra...", width="100%", size="2",
                    ),
                ),
                rx.box(
                    rx.text(
                        rx.cond(
                            NotasState.f_item_local_ativo != "",
                            "Custo administrativo (indireto): sem lavoura e sem safra.",
                            "",
                        ),
                        size="1", color="#94a3b8",
                    ),
                    align_self="end", padding_bottom="6px",
                ),
            ),
            columns="2", spacing="3", width="100%", margin_top="0.5em",
        ),
        rx.cond(
            NotasState.f_item_preview != "",
            rx.text("Divisão: " + NotasState.f_item_preview, size="1", color="#475569",
                    margin_top="4px"),
            rx.box(),
        ),
        _form_field(
            "Observação",
            rx.input(
                placeholder="Observações...",
                value=NotasState.f_item_observacao,
                on_change=NotasState.set_f_item_observacao,
                width="100%", size="2",
            ),
        ),
        rx.cond(
            NotasState.f_item_error != "",
            rx.callout(NotasState.f_item_error, icon="triangle-alert", color_scheme="red",
                       variant="soft", size="1", width="100%", margin_top="0.5em"),
            rx.box(),
        ),
        rx.hstack(
            rx.text(
                "Total: " + NotasState.f_item_valor_total_fmt,
                size="2", font_weight="700", color="#1e293b",
            ),
            rx.spacer(),
            rx.button(
                "Cancelar", variant="soft", color_scheme="gray", size="2",
                on_click=NotasState.cancel_item_form,
            ),
            rx.button(
                rx.cond(
                    NotasState.f_item_local_idx >= 0,
                    "Atualizar Produto",
                    "Adicionar Produto",
                ),
                color_scheme="blue", size="2",
                on_click=NotasState.add_or_update_item,
            ),
            spacing="2", margin_top="0.5em", align="center",
        ),
        width="100%",
    )


def _items_table_in_dialog() -> rx.Component:
    return rx.cond(
        NotasState.f_itens.length() > 0,
        rx.box(
            rx.table.root(
                rx.table.header(
                    rx.table.row(
                        rx.table.column_header_cell("Produto", color="#334155"),
                        rx.table.column_header_cell("Qtd", color="#334155"),
                        rx.table.column_header_cell("Un", color="#334155"),
                        rx.table.column_header_cell("P. Unit.", color="#334155"),
                        rx.table.column_header_cell("Total", color="#334155"),
                        rx.table.column_header_cell("Natureza", color="#334155"),
                        rx.table.column_header_cell("Chave / Safra", color="#334155"),
                        rx.table.column_header_cell("", color="#334155"),
                    )
                ),
                rx.table.body(
                    rx.foreach(
                        NotasState.f_itens,
                        lambda item: rx.table.row(
                            rx.table.cell(rx.text(item.produto, size="1", font_weight="500")),
                            rx.table.cell(rx.text(item.quantidade, size="1")),
                            rx.table.cell(rx.badge(item.unidade, variant="soft", size="1")),
                            rx.table.cell(rx.text("R$ " + item.preco_unitario, size="1")),
                            rx.table.cell(
                                rx.text(
                                    "R$ " + item.valor_total.to_string(),
                                    size="1", font_weight="600",
                                )
                            ),
                            rx.table.cell(rx.text(item.natureza, size="1", color="#64748b")),
                            rx.table.cell(
                                rx.text(
                                    item.local_ativo,
                                    rx.cond(item.safra != "", " · " + item.safra, ""),
                                    size="1", color="#64748b",
                                )
                            ),
                            rx.table.cell(
                                rx.hstack(
                                    rx.icon_button(
                                        rx.icon("pencil", size=12),
                                        variant="ghost", color_scheme="blue", size="1",
                                        on_click=lambda: NotasState.edit_item(item.local_idx),
                                    ),
                                    botao_excluir(
                                        lambda: NotasState.remove_item(item.local_idx),
                                        "Remover item da nota", item.produto,
                                        aviso="O item só é removido definitivamente ao salvar a nota.",
                                        icon_size=12, label_confirmar="Remover",
                                    ),
                                    spacing="1",
                                )
                            ),
                        ),
                    )
                ),
                width="100%",
            ),
            max_height="180px",
            overflow_y="auto",
            border="1px solid #e2e8f0",
            border_radius="6px",
            width="100%",
        ),
        rx.box(
            rx.text(
                "Nenhum produto adicionado.",
                size="2", color="#94a3b8", text_align="center",
            ),
            padding="1em",
            width="100%",
        ),
    )


# ── Form principal da Nota ─────────────────────────────────────────────────────

def _nota_form() -> rx.Component:
    return rx.vstack(
        # Cabeçalho
        rx.grid(
            _form_field(
                "Data",
                rx.input(
                    type="date", value=NotasState.f_data,
                    on_change=NotasState.set_f_data, width="100%",
                ),
            ),
            _form_field(
                "Nº Nota",
                rx.input(
                    placeholder="Número da nota", value=NotasState.f_num_nota,
                    on_change=NotasState.set_f_num_nota, width="100%",
                ),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.box(
            rx.text("Fornecedor *", size="1", font_weight="500", color="#1e293b",
                    margin_bottom="4px"),
            rx.hstack(
                rx.cond(
                    NotasState.fornecedor_display_opcoes.length() > 0,
                    rx.select(
                        NotasState.fornecedor_display_opcoes,
                        value=NotasState.f_fornecedor_display,
                        on_change=NotasState.set_f_fornecedor_display,
                        placeholder="Selecionar fornecedor...",
                        width="100%",
                    ),
                    rx.input(
                        placeholder="Nenhum fornecedor cadastrado",
                        read_only=True, width="100%", color="#94a3b8",
                    ),
                ),
                rx.button(
                    rx.icon("user-plus", size=14), "Novo",
                    on_click=NotasState.open_new_forn_inline,
                    variant="soft", color_scheme="blue", size="2",
                    flex_shrink="0",
                ),
                spacing="2", width="100%",
            ),
            rx.dialog.root(
                rx.dialog.content(
                    rx.dialog.title("Novo Fornecedor"),
                    rx.cond(
                        NotasState.nf_error != "",
                        rx.callout(NotasState.nf_error, icon="triangle-alert",
                                   color_scheme="red", variant="soft", width="100%",
                                   margin_bottom="0.75em"),
                        rx.box(),
                    ),
                    rx.grid(
                        rx.box(
                            rx.text("Nome *", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(value=NotasState.nf_nome, on_change=NotasState.set_nf_nome,
                                     placeholder="Nome ou nome fantasia", width="100%"),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Razão Social", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(value=NotasState.nf_razao_social,
                                     on_change=NotasState.set_nf_razao_social,
                                     placeholder="Razão social completa", width="100%"),
                            width="100%",
                        ),
                        columns="2", spacing="3", width="100%",
                    ),
                    rx.grid(
                        rx.box(
                            rx.text("CNPJ / CPF *", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(value=NotasState.nf_cnpj_cpf,
                                     on_change=NotasState.set_nf_cnpj_cpf,
                                     placeholder="00.000.000/0000-00", width="100%"),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Telefone", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(value=NotasState.nf_telefone,
                                     on_change=NotasState.set_nf_telefone,
                                     placeholder="(00) 00000-0000", width="100%"),
                            width="100%",
                        ),
                        columns="2", spacing="3", width="100%", margin_top="0.5em",
                    ),
                    rx.box(
                        rx.text("E-mail", size="1", color="#475569", margin_bottom="3px"),
                        rx.input(value=NotasState.nf_email, on_change=NotasState.set_nf_email,
                                 placeholder="contato@empresa.com.br", width="100%"),
                        width="100%", margin_top="0.5em",
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button("Cancelar", variant="soft", color_scheme="gray",
                                  on_click=NotasState.set_f_new_forn_open(False)),
                        rx.button("Salvar Fornecedor", color_scheme="blue",
                                  on_click=NotasState.save_new_forn_inline),
                        spacing="2", margin_top="1em",
                    ),
                    max_width="520px",
                ),
                open=NotasState.f_new_forn_open,
                on_open_change=NotasState.set_f_new_forn_open,
            ),
            width="100%",
        ),
        # Classificações padrão (aplicadas aos itens abaixo)
        rx.separator(width="100%"),
        rx.text("Classificações Padrão (aplicadas a todos os itens)", size="1",
                font_weight="600", color="#475569"),
        rx.grid(
            _form_field(
                "Natureza",
                rx.select(
                    NotasState.opcoes_natureza, value=NotasState.f_natureza,
                    on_change=NotasState.set_f_natureza,
                    placeholder="Selecionar...", width="100%",
                ),
            ),
            _form_field(
                "Categoria",
                rx.select(
                    NotasState.opcoes_categoria, value=NotasState.f_categoria,
                    on_change=NotasState.set_f_categoria,
                    placeholder="Selecionar...", width="100%",
                ),
            ),
            _form_field(
                "Aplicação",
                rx.select(
                    NotasState.opcoes_aplicacao, value=NotasState.f_aplicacao,
                    on_change=NotasState.set_f_aplicacao,
                    placeholder="Selecionar...", width="100%",
                ),
            ),
            _form_field(
                "Chave de rateio",
                rx.select(
                    NotasState.opcoes_local_ativo, value=NotasState.f_local_ativo,
                    on_change=NotasState.set_f_local_ativo,
                    placeholder="Selecionar...", width="100%",
                ),
            ),
            rx.cond(
                NotasState.f_chave_producao,
                _form_field(
                    "Safra",
                    rx.select(
                        NotasState.f_safra_opcoes, value=NotasState.f_safra,
                        on_change=NotasState.set_f_safra,
                        placeholder="Selecionar...", width="100%",
                    ),
                ),
                rx.box(),
            ),
            columns="2", spacing="3", width="100%",
        ),
        # Itens
        rx.separator(width="100%"),
        rx.hstack(
            rx.text("Produtos / Itens", size="2", font_weight="600", color="#1e293b"),
            rx.spacer(),
            rx.cond(
                ~NotasState.f_item_visible,
                rx.button(
                    rx.icon("plus", size=13), "Adicionar Produto",
                    on_click=NotasState.show_item_form,
                    color_scheme="blue", variant="soft", size="1",
                ),
                rx.box(),
            ),
            width="100%", align="center",
        ),
        _items_table_in_dialog(),
        rx.cond(
            NotasState.f_item_visible,
            _item_subform(),
            rx.box(),
        ),
        # Total da nota
        rx.box(
            rx.text("Total da Nota", size="2", font_weight="600",
                    color="#1e293b", margin_bottom="0.5em"),
            rx.grid(
                rx.box(
                    rx.text("Valor dos Produtos", size="1", color="#475569", margin_bottom="3px"),
                    rx.text(NotasState.f_valor_produtos_fmt, size="2",
                            font_weight="600", color="#334155"),
                    width="100%",
                ),
                rx.box(
                    rx.text("(-) Desconto", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(placeholder="0,00", value=NotasState.f_desconto,
                             on_change=NotasState.set_f_desconto, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("(+) Multa", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(placeholder="0,00", value=NotasState.f_multa,
                             on_change=NotasState.set_f_multa, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("(+) Juros", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(placeholder="0,00", value=NotasState.f_juros,
                             on_change=NotasState.set_f_juros, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("(+) Frete", size="1", color="#475569", margin_bottom="3px"),
                    rx.input(placeholder="0,00", value=NotasState.f_frete,
                             on_change=NotasState.set_f_frete, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor Total", size="1", color="#475569", margin_bottom="3px"),
                    rx.text(NotasState.f_valor_total_fmt, size="4",
                            font_weight="700", color="#1e293b"),
                    width="100%",
                ),
                columns="6", spacing="3", width="100%", align="end",
            ),
            padding="0.75em",
            background="#f8fafc", border="1px solid #e2e8f0",
            border_radius="6px", width="100%",
        ),
        # Pagamento
        rx.separator(width="100%"),
        rx.text("Pagamento", size="2", font_weight="600", color="#1e293b"),
        rx.grid(
            _form_field(
                "Forma de Pagamento",
                rx.select(
                    FORMAS_PAGAMENTO,
                    value=NotasState.f_forma_pagamento,
                    on_change=NotasState.set_f_forma_pagamento,
                    placeholder="Selecionar...", width="100%",
                ),
            ),
            _form_field(
                "Responsável",
                rx.input(
                    placeholder="Nome do responsável", value=NotasState.f_responsavel,
                    on_change=NotasState.set_f_responsavel, width="100%",
                ),
            ),
            _form_field(
                "Observação",
                rx.input(
                    placeholder="Observações...", value=NotasState.f_observacao,
                    on_change=NotasState.set_f_observacao, width="100%",
                ),
            ),
            columns="3", spacing="3", width="100%",
        ),
        rx.hstack(
            rx.checkbox(
                "Reembolsado",
                checked=NotasState.f_reembolsado,
                on_change=NotasState.set_f_reembolsado,
            ),
        ),
        rx.cond(
            NotasState.f_reembolsado,
            _form_field(
                "Intermediário",
                rx.input(
                    placeholder="Nome de quem receberá o reembolso",
                    value=NotasState.f_intermediario,
                    on_change=NotasState.set_f_intermediario,
                    width="100%",
                ),
            ),
            rx.box(),
        ),
        _form_field(
            "Tipo de Pagamento",
            rx.select(
                ["à vista", "à prazo", "parcelado"],
                value=NotasState.f_tipo_pagamento,
                on_change=NotasState.set_f_tipo_pagamento,
                width="100%",
            ),
        ),
        rx.cond(
            NotasState.f_tipo_pagamento == "à prazo",
            _form_field(
                "Data de Vencimento",
                rx.input(
                    type="date", value=NotasState.f_data_vencimento,
                    on_change=NotasState.set_f_data_vencimento, width="100%",
                ),
            ),
            rx.box(),
        ),
        rx.cond(
            NotasState.f_tipo_pagamento == "parcelado",
            rx.cond(
                NotasState.editing_id == 0,
                rx.vstack(
                    rx.grid(
                        _form_field(
                            "Nº de Parcelas",
                            rx.select(
                                [str(i) for i in range(1, 13)],
                                value=NotasState.f_num_parcelas.to_string(),
                                on_change=NotasState.set_f_num_parcelas, width="100%",
                            ),
                        ),
                        _form_field(
                            "Data da 1ª Parcela",
                            rx.input(
                                type="date", value=NotasState.f_data_primeira_parcela,
                                on_change=NotasState.set_f_data_primeira_parcela, width="100%",
                            ),
                        ),
                        columns="2", spacing="3", width="100%",
                    ),
                    rx.box(
                        rx.hstack(
                            rx.text("Valores e vencimentos das parcelas", size="1",
                                    font_weight="600", color="#1e293b"),
                            rx.spacer(),
                            rx.text(
                                "Soma: " + NotasState.f_parcelas_soma_fmt
                                + "  •  Diferença: " + NotasState.f_parcelas_diferenca_fmt,
                                size="1", font_weight="600",
                                color=rx.cond(
                                    NotasState.f_parcelas_diferenca == 0, "#16a34a", "#dc2626"
                                ),
                            ),
                            width="100%", align="center",
                        ),
                        rx.vstack(
                            rx.foreach(NotasState.f_parcelas, _parcela_form_row),
                            spacing="2", padding="0.5em", margin_top="0.4em",
                            border="1px solid #e2e8f0", border_radius="6px",
                            max_height="220px", overflow_y="auto", width="100%",
                        ),
                        width="100%", margin_top="0.5em",
                    ),
                    spacing="2", width="100%",
                ),
                rx.box(),
            ),
            rx.box(),
        ),
        # Parcelas existentes (modo edição)
        rx.cond(
            NotasState.editing_id > 0,
            rx.box(
                rx.text("Parcelas cadastradas", size="1", font_weight="500",
                        color="#1e293b", margin_bottom="6px"),
                rx.cond(
                    NotasState.editing_parcelas.length() > 0,
                    rx.vstack(
                        rx.foreach(NotasState.editing_parcelas, _parcela_row),
                        spacing="1", padding="0.5em",
                        border="1px solid #e2e8f0", border_radius="6px",
                        max_height="120px", overflow_y="auto",
                    ),
                    rx.text("Nenhuma parcela encontrada.", size="1", color="#94a3b8"),
                ),
                width="100%",
            ),
            rx.box(),
        ),
        spacing="3", width="100%",
    )


# ── Tabela de Notas ────────────────────────────────────────────────────────────

def _nota_table_row(rec: NotaRecord) -> rx.Component:
    _hidden = rx.cond(NotasState.show_all_notas, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(
            rx.text(rec.id.to_string(), size="1", color="#94a3b8"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(rec.data, white_space="nowrap"),
        rx.table.cell(rec.num_nota, white_space="nowrap"),
        rx.table.cell(rec.fornecedor, white_space="nowrap"),
        rx.table.cell(
            rx.text(f"R$ {rec.valor_total:.2f}", size="2", font_weight="500"),
            white_space="nowrap",
        ),
        rx.table.cell(rx.text(rec.num_itens.to_string(), size="2", color="#64748b"), white_space="nowrap"),
        rx.table.cell(rec.forma_pagamento, white_space="nowrap"),
        rx.table.cell(_bool_badge(rec.reembolsado, "Sim", "Não"), white_space="nowrap"),
        rx.table.cell(rx.badge(rec.tipo_pagamento, variant="outline", size="1"), white_space="nowrap"),
        rx.table.cell(_status_badge(rec.status), white_space="nowrap"),
        rx.table.cell(
            rx.text(f"R$ {rec.valor_produtos:.2f}", size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(f"R$ {rec.desconto:.2f}", size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(f"R$ {rec.multa:.2f}", size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(f"R$ {rec.juros:.2f}", size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(f"R$ {rec.frete:.2f}", size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(rec.responsavel, size="2", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(rec.intermediario, size="2", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            _bool_badge(rec.quitado, "Sim", "Não"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(rec.observacao, size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.text(rec.ids_parcela.to_string(), size="1", color="#475569"),
            display=_hidden, white_space="nowrap",
        ),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost", color_scheme="blue", size="1",
                    on_click=lambda: NotasState.open_edit(rec),
                ),
                rx.icon_button(
                    rx.icon("trash-2", size=14),
                    variant="ghost", color_scheme="red", size="1",
                    on_click=lambda: NotasState.request_delete(rec.id),
                ),
                spacing="1",
            )
        ),
    )


def _notas_tab() -> rx.Component:
    return rx.vstack(
        _filtros_notas(),
        rx.hstack(
            rx.spacer(),
            rx.button(
                rx.cond(
                    NotasState.show_all_notas,
                    rx.icon("eye-off", size=14),
                    rx.icon("eye", size=14),
                ),
                rx.cond(NotasState.show_all_notas, "Visão Resumida", "Visão Completa"),
                on_click=NotasState.toggle_show_all_notas,
                variant="soft", color_scheme="gray", size="2",
            ),
            width="100%",
        ),
        rx.card(
            rx.table.root(
                rx.table.header(
                    rx.table.row(
                        rx.table.column_header_cell(
                            "ID", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        _sort_th_notas("Data", "data"),
                        _sort_th_notas("Nota", "num_nota"),
                        _sort_th_notas("Fornecedor", "fornecedor"),
                        _sort_th_notas("Total", "valor_total"),
                        _sort_th_notas("Itens", "num_itens"),
                        rx.table.column_header_cell("Forma Pgto.", color="#334155"),
                        rx.table.column_header_cell("Reemb.", color="#334155"),
                        rx.table.column_header_cell("Tipo Pgto.", color="#334155"),
                        _sort_th_notas("Status", "status"),
                        rx.table.column_header_cell(
                            "Vl. Produtos", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "Desconto", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "Multa", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "Juros", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "Frete", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "Responsável", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "Intermediário", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "Quitado", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "Observação", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "IDs Parcela", color="#334155",
                            display=rx.cond(NotasState.show_all_notas, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(""),
                    )
                ),
                rx.table.body(rx.foreach(NotasState.notas, _nota_table_row)),
                min_width="100%",
            ),
            width="100%", background="white", overflow_x="auto",
        ),
        spacing="3", width="100%",
    )


# ── Tabela de Itens ────────────────────────────────────────────────────────────

def _item_table_row(item: ItemNotaDisplayRecord) -> rx.Component:
    _hidden = rx.cond(NotasState.show_all_itens, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(
            rx.text(item.id.to_string(), size="1", color="#94a3b8"),
            display=_hidden,
        ),
        rx.table.cell(
            rx.text(item.id_nota.to_string(), size="1", color="#94a3b8"),
            display=_hidden,
        ),
        rx.table.cell(rx.text(item.data, size="1", white_space="nowrap")),
        rx.table.cell(rx.text(item.num_nota, size="1")),
        rx.table.cell(rx.text(item.fornecedor, size="1")),
        rx.table.cell(rx.text(item.produto, size="1", font_weight="500")),
        rx.table.cell(rx.text(item.quantidade.to_string(), size="1")),
        rx.table.cell(rx.badge(item.unidade, variant="soft", size="1")),
        rx.table.cell(rx.text("R$ " + item.preco_unitario.to_string(), size="1")),
        rx.table.cell(
            rx.text("R$ " + item.valor_total.to_string(), size="1", font_weight="600")
        ),
        rx.table.cell(rx.text(item.natureza, size="1")),
        rx.table.cell(rx.text(item.categoria, size="1")),
        rx.table.cell(rx.text(item.aplicacao, size="1")),
        rx.table.cell(rx.text(item.local_ativo, size="1")),
        rx.table.cell(rx.text(item.safra, size="1")),
        rx.table.cell(
            rx.text(item.observacao, size="1", color="#475569"),
            display=_hidden,
        ),
    )


def _itens_tab() -> rx.Component:
    return rx.vstack(
        _filtros_itens(),
        rx.hstack(
            rx.spacer(),
            rx.button(
                rx.cond(
                    NotasState.show_all_itens,
                    rx.icon("eye-off", size=14),
                    rx.icon("eye", size=14),
                ),
                rx.cond(NotasState.show_all_itens, "Visão Resumida", "Visão Completa"),
                on_click=NotasState.toggle_show_all_itens,
                variant="soft", color_scheme="gray", size="2",
            ),
            width="100%",
        ),
        rx.card(
            rx.table.root(
                rx.table.header(
                    rx.table.row(
                        rx.table.column_header_cell(
                            "ID", color="#334155",
                            display=rx.cond(NotasState.show_all_itens, "table-cell", "none"),
                        ),
                        rx.table.column_header_cell(
                            "ID Nota", color="#334155",
                            display=rx.cond(NotasState.show_all_itens, "table-cell", "none"),
                        ),
                        _sort_th_itens("Data", "data"),
                        _sort_th_itens("Nota", "num_nota"),
                        _sort_th_itens("Fornecedor", "fornecedor"),
                        _sort_th_itens("Produto", "produto"),
                        _sort_th_itens("Qtd", "quantidade"),
                        rx.table.column_header_cell("Un", color="#334155"),
                        _sort_th_itens("P. Unit.", "preco_unitario"),
                        _sort_th_itens("Total", "valor_total"),
                        rx.table.column_header_cell("Natureza", color="#334155"),
                        rx.table.column_header_cell("Categoria", color="#334155"),
                        rx.table.column_header_cell("Aplicação", color="#334155"),
                        rx.table.column_header_cell("Chave de Rateio", color="#334155"),
                        _sort_th_itens("Safra", "safra"),
                        rx.table.column_header_cell(
                            "Observação", color="#334155",
                            display=rx.cond(NotasState.show_all_itens, "table-cell", "none"),
                        ),
                    )
                ),
                rx.table.body(rx.foreach(NotasState.todos_itens, _item_table_row)),
                width="100%",
            ),
            width="100%", background="white", overflow_x="auto",
        ),
        spacing="3", width="100%",
    )


# ── Dialog de importação ───────────────────────────────────────────────────────

def _nota_import_item_row(item: ItemNotaImport) -> rx.Component:
    return rx.table.row(
        rx.table.cell(
            rx.checkbox(
                checked=item.selecionado,
                on_change=lambda _: NotasState.toggle_nota_item(item.idx),
            )
        ),
        rx.table.cell(rx.text(item.produto, size="1", font_weight="500")),
        rx.table.cell(rx.text(item.quantidade.to_string(), size="1")),
        rx.table.cell(rx.badge(item.unidade, variant="soft", size="1")),
        rx.table.cell(rx.text("R$ " + item.preco_unitario.to_string(), size="1")),
        rx.table.cell(
            rx.text("R$ " + item.valor_total.to_string(), size="1", font_weight="600")
        ),
        rx.table.cell(
            rx.icon_button(
                rx.icon("pencil", size=12), variant="ghost", color_scheme="blue", size="1",
                on_click=lambda: NotasState.start_edit_nota_item(item.idx),
            )
        ),
    )


def _nota_import_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title("Importar Nota Fiscal"),
            rx.cond(
                NotasState.nota_import_step == "upload",
                rx.vstack(
                    rx.cond(
                        NotasState.nota_import_error != "",
                        rx.callout(
                            NotasState.nota_import_error,
                            icon="circle-alert", color="red", variant="soft", width="100%",
                        ),
                        rx.box(),
                    ),
                    rx.upload(
                        rx.vstack(
                            rx.icon("upload", size=36, color="#94a3b8"),
                            rx.text("Arraste o arquivo ou clique para selecionar",
                                    size="3", color="#475569"),
                            rx.text("PDF, JPG ou PNG — DANFE, NFS-e, cupom fiscal",
                                    size="1", color="#94a3b8"),
                            align="center", spacing="2", padding="2em",
                        ),
                        id="nota_upload",
                        accept={
                            "application/pdf": [".pdf"],
                            "image/jpeg": [".jpg", ".jpeg"],
                            "image/png": [".png"],
                        },
                        max_files=1,
                        border="2px dashed #e2e8f0", border_radius="8px",
                        width="100%", cursor="pointer",
                        _hover={"border_color": "#94a3b8", "background": "#f8fafc"},
                    ),
                    rx.cond(
                        rx.selected_files("nota_upload").length() > 0,
                        rx.hstack(
                            rx.icon("file-check", size=14, color="#16a34a"),
                            rx.text(
                                rx.selected_files("nota_upload")[0],
                                size="2", color="#1e293b", font_weight="500",
                            ),
                            spacing="2", align="center",
                            padding="0.5em 0.75em",
                            background="#f0fdf4",
                            border="1px solid #86efac",
                            border_radius="6px",
                            width="100%",
                        ),
                        rx.box(),
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button(
                            "Cancelar", variant="soft", color_scheme="gray",
                            on_click=NotasState.set_nota_import_dialog_open(False),
                            disabled=NotasState.nota_import_processando,
                        ),
                        rx.button(
                            rx.cond(
                                NotasState.nota_import_processando,
                                rx.hstack(
                                    rx.spinner(size="1"),
                                    rx.text("Processando..."),
                                    spacing="2", align="center",
                                ),
                                rx.hstack(
                                    rx.icon("scan", size=14),
                                    rx.text("Processar"),
                                    spacing="1", align="center",
                                ),
                            ),
                            color_scheme="violet",
                            disabled=NotasState.nota_import_processando,
                            on_click=NotasState.handle_nota_upload(
                                rx.upload_files(upload_id="nota_upload")
                            ),
                        ),
                        spacing="2", margin_top="1em", width="100%",
                    ),
                    spacing="3", width="100%",
                ),
            ),
            rx.cond(
                NotasState.nota_import_step == "loading",
                rx.vstack(
                    rx.spinner(size="3", color="#7c3aed"),
                    rx.text(
                        "Lendo a nota fiscal com Inteligência Artificial...",
                        size="3", font_weight="600", color="#1e293b",
                    ),
                    rx.text(
                        "Isso pode levar alguns segundos. Por favor, aguarde.",
                        size="2", color="#64748b",
                    ),
                    align="center", padding="3em", spacing="3",
                ),
            ),
            rx.cond(
                NotasState.nota_import_step == "fornecedor_novo",
                rx.vstack(
                    rx.callout(
                        "CNPJ/CPF " + NotasState.nota_import_cnpj + " não está cadastrado. Preencha os dados abaixo para cadastrar, ou selecione um fornecedor já existente.",
                        icon="user-plus", color_scheme="amber", variant="soft", width="100%",
                    ),
                    rx.cond(
                        NotasState.nf_error != "",
                        rx.callout(NotasState.nf_error, icon="triangle-alert",
                                   color_scheme="red", variant="soft", width="100%"),
                        rx.box(),
                    ),
                    rx.grid(
                        rx.box(
                            rx.text("Nome *", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(value=NotasState.nf_nome, on_change=NotasState.set_nf_nome,
                                     placeholder="Nome ou nome fantasia", width="100%", size="2"),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Razão Social", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(value=NotasState.nf_razao_social, on_change=NotasState.set_nf_razao_social,
                                     placeholder="Razão social completa", width="100%", size="2"),
                            width="100%",
                        ),
                        columns="2", spacing="3", width="100%",
                    ),
                    rx.grid(
                        rx.box(
                            rx.text("CNPJ / CPF *", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(value=NotasState.nf_cnpj_cpf, on_change=NotasState.set_nf_cnpj_cpf,
                                     width="100%", size="2"),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Telefone", size="1", color="#475569", margin_bottom="3px"),
                            rx.input(value=NotasState.nf_telefone, on_change=NotasState.set_nf_telefone,
                                     placeholder="(00) 00000-0000", width="100%", size="2"),
                            width="100%",
                        ),
                        columns="2", spacing="3", width="100%",
                    ),
                    rx.box(
                        rx.text("Endereço", size="1", color="#475569", margin_bottom="3px"),
                        rx.input(value=NotasState.nf_endereco, on_change=NotasState.set_nf_endereco,
                                 placeholder="Rua, número, cidade — UF", width="100%", size="2"),
                        width="100%",
                    ),
                    rx.box(
                        rx.text("E-mail", size="1", color="#475569", margin_bottom="3px"),
                        rx.input(value=NotasState.nf_email, on_change=NotasState.set_nf_email,
                                 placeholder="contato@empresa.com.br", width="100%", size="2"),
                        width="100%",
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button(
                            rx.icon("users", size=14), "Selecionar Existente",
                            variant="soft", color_scheme="gray",
                            on_click=NotasState.ir_selecionar_fornecedor,
                        ),
                        rx.button(
                            rx.icon("user-check", size=14), "Cadastrar e Continuar",
                            color_scheme="blue", on_click=NotasState.salvar_novo_fornecedor,
                        ),
                        spacing="2", margin_top="0.75em", width="100%",
                    ),
                    spacing="3", width="100%",
                ),
            ),
            rx.cond(
                NotasState.nota_import_step == "fornecedor_selecionar",
                rx.vstack(
                    rx.callout(
                        "CNPJ/CPF não identificado na nota. Selecione o fornecedor cadastrado ou cadastre um novo.",
                        icon="search", color_scheme="blue", variant="soft", width="100%",
                    ),
                    rx.cond(
                        NotasState.nf_error != "",
                        rx.callout(NotasState.nf_error, icon="triangle-alert",
                                   color_scheme="red", variant="soft", width="100%"),
                        rx.box(),
                    ),
                    rx.box(
                        rx.text("Fornecedor *", size="1", color="#475569", margin_bottom="3px"),
                        rx.cond(
                            NotasState.todos_fornecedores.length() > 0,
                            rx.select(
                                NotasState.fornecedor_nomes,
                                value=NotasState.nf_selected_nome,
                                on_change=NotasState.set_nf_selected_nome,
                                placeholder="Selecionar fornecedor...",
                                width="100%", size="2",
                            ),
                            rx.callout(
                                "Nenhum fornecedor cadastrado.",
                                icon="info", color_scheme="gray", variant="soft", size="1",
                            ),
                        ),
                        width="100%",
                    ),
                    rx.hstack(
                        rx.spacer(),
                        rx.button(
                            rx.icon("user-plus", size=14), "Cadastrar Novo",
                            variant="soft", color_scheme="blue",
                            on_click=NotasState.ir_cadastrar_fornecedor_novo,
                        ),
                        rx.button(
                            "Continuar", color_scheme="blue",
                            on_click=NotasState.confirmar_fornecedor_selecionar,
                        ),
                        spacing="2", margin_top="0.75em", width="100%",
                    ),
                    spacing="3", width="100%",
                ),
            ),
            rx.cond(
                NotasState.nota_import_step == "preview",
                rx.vstack(
                    rx.spinner(size="3"),
                    rx.text("Abrindo formulário...", size="3", color="#475569"),
                    align="center", padding="3em", spacing="3",
                ),
            ),
            max_width="680px", max_height="88vh", overflow_y="auto",
        ),
        open=NotasState.nota_import_dialog_open,
        on_open_change=NotasState.set_nota_import_dialog_open,
    )


# ── Filtros ────────────────────────────────────────────────────────────────────

def _filtros_notas() -> rx.Component:
    _lbl = {"size": "1", "color": "#475569", "margin_bottom": "3px"}
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Filtros", size="2", font_weight="600", color="#1e293b"),
                spacing="2", align="center",
            ),
            rx.grid(
                rx.box(
                    rx.text("Data inicial", **_lbl),
                    rx.input(type="date", value=NotasState.filtro_data_inicio,
                             on_change=NotasState.set_filtro_data_inicio, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Data final", **_lbl),
                    rx.input(type="date", value=NotasState.filtro_data_fim,
                             on_change=NotasState.set_filtro_data_fim, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Nº Nota", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=NotasState.filtro_num_nota,
                        on_change=NotasState.set_filtro_num_nota,
                        on_key_down=lambda k: rx.cond(k == "Enter", NotasState.aplicar_filtros(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Fornecedor", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=NotasState.filtro_fornecedor,
                        on_change=NotasState.set_filtro_fornecedor,
                        on_key_down=lambda k: rx.cond(k == "Enter", NotasState.aplicar_filtros(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Responsável", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=NotasState.filtro_responsavel,
                        on_change=NotasState.set_filtro_responsavel,
                        on_key_down=lambda k: rx.cond(k == "Enter", NotasState.aplicar_filtros(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Forma de Pagamento", **_lbl),
                    rx.select(
                        FORMAS_PAGAMENTO,
                        value=NotasState.filtro_forma_pagamento,
                        on_change=NotasState.set_filtro_forma_pagamento,
                        width="100%", size="2", placeholder="Todas",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Tipo de Pagamento", **_lbl),
                    rx.select(
                        ["à vista", "à prazo", "parcelado"],
                        value=NotasState.filtro_tipo_pagamento,
                        on_change=NotasState.set_filtro_tipo_pagamento,
                        width="100%", size="2", placeholder="Todos",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Status", **_lbl),
                    rx.select(
                        ["quitado", "vencido", "em dia"],
                        value=NotasState.filtro_status,
                        on_change=NotasState.set_filtro_status,
                        width="100%", size="2", placeholder="Todos",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Reembolsado", **_lbl),
                    rx.select(
                        ["Sim", "Não"],
                        value=NotasState.filtro_reembolsado,
                        on_change=NotasState.set_filtro_reembolsado,
                        width="100%", size="2", placeholder="Todos",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor mínimo (R$)", **_lbl),
                    rx.input(placeholder="0,00", value=NotasState.filtro_valor_min,
                             on_change=NotasState.set_filtro_valor_min, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor máximo (R$)", **_lbl),
                    rx.input(placeholder="0,00", value=NotasState.filtro_valor_max,
                             on_change=NotasState.set_filtro_valor_max, width="100%", size="2"),
                    width="100%",
                ),
                columns="11", spacing="1", width="100%",
            ),
            rx.hstack(
                rx.button(
                    rx.icon("search", size=14), "Filtrar",
                    on_click=NotasState.aplicar_filtros,
                    color_scheme="blue", size="2",
                ),
                rx.button(
                    rx.icon("x", size=14), "Limpar Filtros",
                    on_click=NotasState.limpar_filtros,
                    variant="soft", color_scheme="gray", size="2",
                ),
                rx.spacer(),
                rx.button(
                    rx.icon("download", size=14), "Baixar CSV",
                    on_click=NotasState.download_notas_csv,
                    variant="soft", color_scheme="green", size="2",
                ),
                spacing="2", width="100%",
            ),
            spacing="3", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
    )


def _filtros_itens() -> rx.Component:
    _lbl = {"size": "1", "color": "#475569", "margin_bottom": "3px"}
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("filter", size=15, color="#475569"),
                rx.text("Filtros", size="2", font_weight="600", color="#1e293b"),
                spacing="2", align="center",
            ),
            rx.grid(
                rx.box(
                    rx.text("Data inicial", **_lbl),
                    rx.input(type="date", value=NotasState.filtro_item_data_inicio,
                             on_change=NotasState.set_filtro_item_data_inicio, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Data final", **_lbl),
                    rx.input(type="date", value=NotasState.filtro_item_data_fim,
                             on_change=NotasState.set_filtro_item_data_fim, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Nº Nota", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=NotasState.filtro_item_num_nota,
                        on_change=NotasState.set_filtro_item_num_nota,
                        on_key_down=lambda k: rx.cond(k == "Enter", NotasState.aplicar_filtros_itens(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Fornecedor", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=NotasState.filtro_item_fornecedor,
                        on_change=NotasState.set_filtro_item_fornecedor,
                        on_key_down=lambda k: rx.cond(k == "Enter", NotasState.aplicar_filtros_itens(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Produto", **_lbl),
                    rx.input(
                        placeholder="Buscar...", value=NotasState.filtro_item_produto,
                        on_change=NotasState.set_filtro_item_produto,
                        on_key_down=lambda k: rx.cond(k == "Enter", NotasState.aplicar_filtros_itens(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Natureza", **_lbl),
                    rx.select(
                        NotasState.opcoes_natureza,
                        value=NotasState.filtro_item_natureza,
                        on_change=NotasState.set_filtro_item_natureza,
                        width="100%", size="2", placeholder="Todas",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Categoria", **_lbl),
                    rx.select(
                        NotasState.opcoes_categoria,
                        value=NotasState.filtro_item_categoria,
                        on_change=NotasState.set_filtro_item_categoria,
                        width="100%", size="2", placeholder="Todas",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Aplicação", **_lbl),
                    rx.select(
                        NotasState.opcoes_aplicacao,
                        value=NotasState.filtro_item_aplicacao,
                        on_change=NotasState.set_filtro_item_aplicacao,
                        width="100%", size="2", placeholder="Todas",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Chave de rateio", **_lbl),
                    rx.select(
                        NotasState.opcoes_local_ativo,
                        value=NotasState.filtro_item_local_ativo,
                        on_change=NotasState.set_filtro_item_local_ativo,
                        width="100%", size="2", placeholder="Todas",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Safra", **_lbl),
                    rx.input(
                        placeholder="Ex: 2025/26", value=NotasState.filtro_item_safra,
                        on_change=NotasState.set_filtro_item_safra,
                        on_key_down=lambda k: rx.cond(k == "Enter", NotasState.aplicar_filtros_itens(), rx.noop()),
                        width="100%", size="2",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Pendência", **_lbl),
                    rx.select(
                        PENDENCIAS_ITEM,
                        value=NotasState.filtro_item_pendencia,
                        on_change=NotasState.set_filtro_item_pendencia,
                        width="100%", size="2", placeholder="Todas",
                    ),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor mínimo (R$)", **_lbl),
                    rx.input(placeholder="0,00", value=NotasState.filtro_item_valor_min,
                             on_change=NotasState.set_filtro_item_valor_min, width="100%", size="2"),
                    width="100%",
                ),
                rx.box(
                    rx.text("Valor máximo (R$)", **_lbl),
                    rx.input(placeholder="0,00", value=NotasState.filtro_item_valor_max,
                             on_change=NotasState.set_filtro_item_valor_max, width="100%", size="2"),
                    width="100%",
                ),
                columns="7", spacing="2", width="100%",
            ),
            rx.hstack(
                rx.button(
                    rx.icon("search", size=14), "Filtrar",
                    on_click=NotasState.aplicar_filtros_itens,
                    color_scheme="blue", size="2",
                ),
                rx.button(
                    rx.icon("x", size=14), "Limpar Filtros",
                    on_click=NotasState.limpar_filtros_itens,
                    variant="soft", color_scheme="gray", size="2",
                ),
                rx.spacer(),
                rx.button(
                    rx.icon("download", size=14), "Baixar CSV",
                    on_click=NotasState.download_itens_csv,
                    variant="soft", color_scheme="green", size="2",
                ),
                spacing="2", width="100%",
            ),
            spacing="3", width="100%",
        ),
        background="white", width="100%", padding="1em 1.25em",
    )


# ── Página ─────────────────────────────────────────────────────────────────────

def _delete_confirm_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title("Confirmar Exclusão"),
            rx.text(
                "Tem certeza que deseja excluir esta nota fiscal? "
                "Todos os itens e parcelas vinculados também serão removidos. "
                "Esta ação não pode ser desfeita.",
                size="2", color="#475569",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    "Cancelar", variant="soft", color_scheme="gray",
                    on_click=NotasState.cancel_delete,
                ),
                rx.button(
                    rx.icon("trash-2", size=14), "Excluir",
                    color_scheme="red",
                    on_click=NotasState.confirm_delete,
                ),
                spacing="2", margin_top="1.25em",
            ),
            max_width="420px",
        ),
        open=NotasState.delete_confirm_open,
        on_open_change=NotasState.set_delete_confirm_open,
    )


def _parcela_erro_dialog() -> rx.Component:
    return rx.alert_dialog.root(
        rx.alert_dialog.content(
            rx.alert_dialog.title(NotasState.parcela_erro_titulo),
            rx.alert_dialog.description(NotasState.parcela_erro_msg),
            rx.hstack(
                rx.spacer(),
                rx.alert_dialog.action(
                    rx.button("Entendi", color_scheme="red",
                              on_click=NotasState.set_parcela_erro_open(False)),
                ),
                margin_top="1.25em",
            ),
            max_width="440px",
        ),
        open=NotasState.parcela_erro_open,
        on_open_change=NotasState.set_parcela_erro_open,
    )


def notas_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            _nota_import_dialog(),
            _delete_confirm_dialog(),
            _parcela_erro_dialog(),
            rx.grid(
                _kpi_card("Valor Total", NotasState.total_geral_fmt, "sigma", "#3b82f6"),
                _kpi_card("Total do Mês", NotasState.total_mes_fmt, "calendar", "#16a34a"),
                _kpi_card("Total do Ano", NotasState.total_ano_fmt, "trending-up", "#f59e0b"),
                columns="3", spacing="4", width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.icon("scan-text", size=16),
                    "Importar Nota Fiscal",
                    on_click=NotasState.open_nota_import,
                    color_scheme="violet", variant="soft",
                ),
                rx.dialog.root(
                    rx.dialog.trigger(
                        rx.button(
                            rx.icon("plus", size=16),
                            "Nova Nota",
                            on_click=NotasState.open_new,
                            color_scheme="blue",
                        ),
                    ),
                    rx.dialog.content(
                        rx.dialog.title("Nota Fiscal"),
                        _nota_form(),
                        rx.hstack(
                            rx.spacer(),
                            rx.button("Cancelar", variant="soft", color_scheme="gray",
                                      on_click=NotasState.close_dialog),
                            rx.button("Salvar", on_click=NotasState.save, color_scheme="blue"),
                            spacing="2", margin_top="1em",
                        ),
                        max_width="780px",
                        max_height="90vh",
                        overflow_y="auto",
                    ),
                    open=NotasState.dialog_open,
                    on_open_change=NotasState.set_dialog_open,
                ),
                spacing="2", width="100%", margin_bottom="0.5em",
            ),
            rx.tabs.root(
                rx.tabs.list(
                    rx.tabs.trigger(
                        rx.hstack(
                            rx.icon("file-text", size=14),
                            rx.text("Notas"),
                            spacing="1",
                        ),
                        value="notas",
                    ),
                    rx.tabs.trigger(
                        rx.hstack(
                            rx.icon("package", size=14),
                            rx.text("Itens"),
                            spacing="1",
                        ),
                        value="itens",
                    ),
                ),
                rx.tabs.content(_notas_tab(), value="notas", padding_top="1em"),
                rx.tabs.content(_itens_tab(), value="itens", padding_top="1em"),
                default_value="notas",
                width="100%",
            ),
            spacing="3", width="100%",
        ),
        title="Notas Fiscais",
    )
