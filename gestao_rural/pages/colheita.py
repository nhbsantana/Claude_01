"""Colheita: lotes de beneficiamento (café maduro -> bruto -> líquido -> proprietário).

O usuário informa o bruto, a retenção do secador (em sacas) e o % do proprietário (sugerido
pela média das lavouras do lote); líquido e produção do proprietário são calculados.
Quando o lote é concluído, a produção do proprietário entra no estoque no local do próprio
secador (estoque temporário) e segue para os armazéns por transferência (Estoque e Vendas).
"""

import datetime
from typing import Dict, List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.components.confirmar import botao_excluir
from gestao_rural.components.layout import page_layout
from gestao_rural.estoque_calc import carregar_movimentos, saldos_por_local, saldos_que_ficariam_negativos
from gestao_rural.lotes import calcular_resultado, fracoes_lote, lote_concluido, pct_proprietario_sugerido
from gestao_rural.models import Cultura, Lavoura, LocalEstoque, Lote, Producao, Safra

TIPO_SECADOR = "Secador"

TODAS_SAFRAS = "Todas as safras"


# ── Helpers ────────────────────────────────────────────────────────────────────

def _fmt_num(v: float, casas: int = 2) -> str:
    s = f"{v:,.{casas}f}"
    if casas:
        s = s.rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _parse_num(s: str) -> float:
    """"1.234,5" / "12,5" / "12.5" -> float; "" -> 0; inválido -> -1."""
    s = (s or "").strip()
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return -1.0


def _fmt_data(iso: str) -> str:
    try:
        return datetime.date.fromisoformat(iso).strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return iso or ""


def _num_str(v: float) -> str:
    return _fmt_num(v, 3) if v else ""


# ── Records ────────────────────────────────────────────────────────────────────

class LoteRecord(BaseModel):
    id: int = 0
    numero: str = ""
    prestador: str = ""
    cultura: str = ""
    safra: str = ""
    data_entrada_fmt: str = ""
    data_saida_fmt: str = ""
    sacos_fmt: str = ""
    lavouras_fmt: str = ""
    concluido: bool = False
    bruto_fmt: str = ""
    liquido_fmt: str = ""
    proprietario_fmt: str = ""
    retencao_fmt: str = ""
    meeiros_fmt: str = ""
    rendimento_fmt: str = ""
    pct_fmt: str = ""
    observacao: str = ""


class SafraOpcao(BaseModel):
    id: int = 0
    label: str = ""  # "Café arábica · 2025/26"
    id_cultura: int = 0


class ItemForm(BaseModel):
    id_lavoura: int = 0
    nome: str = ""
    area: float = 0.0
    area_fmt: str = ""
    pct: float = 100.0  # % do proprietário da lavoura
    pct_fmt: str = ""
    incluido: bool = False
    sacos: str = ""


class LocalOpcao(BaseModel):
    id: int = 0
    nome: str = ""


class ResumoLotes(BaseModel):
    lotes: int = 0
    em_secagem: int = 0
    sacos: str = "0"
    bruto: str = "0"
    liquido: str = "0"
    proprietario: str = "0"
    rendimento: str = "—"


# ── State ──────────────────────────────────────────────────────────────────────

class ColheitaState(AuthState):
    registros: List[LoteRecord] = []
    resumo: ResumoLotes = ResumoLotes()
    safras: List[SafraOpcao] = []
    secadores: List[LocalOpcao] = []
    filtro_safra: str = TODAS_SAFRAS
    page_error: str = ""

    dialog_open: bool = False
    editing_id: int = 0
    f_numero: str = ""
    f_secador: str = ""
    f_ns_open: bool = False  # cadastro rápido de secador dentro do formulário
    f_ns_nome: str = ""
    f_safra: str = ""
    f_data_entrada: str = ""
    f_sacos: str = ""
    f_itens: List[ItemForm] = []
    f_data_saida: str = ""
    f_bruto: str = ""
    f_retencao: str = ""
    f_pct: str = "100"
    f_pct_manual: bool = False  # usuário alterou o % sugerido pelas lavouras
    f_pct_sugerido: str = "100"
    f_pct_exato: float = 100.0  # valor sugerido sem arredondamento (usado se não for alterado)
    f_observacao: str = ""
    f_error: str = ""

    # ── Computed ──────────────────────────────────────────────────────────────

    @rx.var
    def safra_labels(self) -> List[str]:
        return [s.label for s in self.safras]

    @rx.var
    def filtro_opcoes(self) -> List[str]:
        return [TODAS_SAFRAS, *[s.label for s in self.safras]]

    @rx.var
    def secador_labels(self) -> List[str]:
        return [l.nome for l in self.secadores]

    @rx.var
    def f_resumo_resultado(self) -> str:
        """Texto auxiliar com os valores calculados a partir do bruto, retenção e %."""
        sacos, bruto = _parse_num(self.f_sacos), _parse_num(self.f_bruto)
        ret = _parse_num(self.f_retencao)
        pct = _parse_num(self.f_pct) if self.f_pct_manual else self.f_pct_exato
        if bruto <= 0 or ret < 0 or pct <= 0 or ret >= bruto:
            return ""
        r = calcular_resultado(bruto, ret, pct)
        partes = [
            f"Líquido: {_fmt_num(r['liquido'], 3)} sacas",
            f"Proprietário: {_fmt_num(r['proprietario'], 3)} sacas",
            f"Meeiros: {_fmt_num(r['meeiros'], 3)} sacas",
        ]
        if sacos > 0:
            partes.append(f"Rendimento: {_fmt_num(sacos / bruto)} sacos maduros por saca")
        return " · ".join(partes)

    @rx.var
    def f_soma_itens(self) -> str:
        soma = sum(max(_parse_num(i.sacos), 0) for i in self.f_itens if i.incluido)
        return _fmt_num(soma, 3) if soma else ""

    # ── Carregamento ──────────────────────────────────────────────────────────

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self.page_error = ""
        self._load_opcoes()
        self._load()

    def _load_opcoes(self):
        with rx.session() as session:
            safras = session.exec(select(Safra).order_by(Safra.cultura, Safra.inicio.desc())).all()
            secadores = session.exec(
                select(LocalEstoque).where(LocalEstoque.tipo == TIPO_SECADOR).order_by(LocalEstoque.nome)
            ).all()
        self.safras = [
            SafraOpcao(id=s.id_safra or 0, label=f"{s.cultura} · {s.nome}", id_cultura=s.id_cultura or 0)
            for s in safras
        ]
        self.secadores = [LocalOpcao(id=l.id_local or 0, nome=l.nome) for l in secadores]

    def _load(self):
        with rx.session() as session:
            lotes = session.exec(select(Lote).order_by(Lote.data_entrada.desc())).all()
            lavouras = {l.id_lavoura: l.nome for l in session.exec(select(Lavoura)).all()}
            safras = {s.id_safra: s for s in session.exec(select(Safra)).all()}
            locais = {l.id_local: l.nome for l in session.exec(select(LocalEstoque)).all()}

        registros: List[LoteRecord] = []
        tot = dict(sacos=0.0, sacos_concl=0.0, bruto=0.0, liquido=0.0, prop=0.0)
        em_secagem = 0
        for l in lotes:
            saf = safras.get(l.id_safra)
            label = f"{saf.cultura} · {saf.nome}" if saf else ""
            if self.filtro_safra != TODAS_SAFRAS and label != self.filtro_safra:
                continue
            concl = lote_concluido(l.data_saida, l.sacas_bruto)
            itens_fmt = []
            for it in l.itens or []:
                nome = lavouras.get(it.get("id_lavoura"), "?")
                sacos = float(it.get("sacos") or 0)
                itens_fmt.append(f"{nome} ({_fmt_num(sacos, 3)})" if sacos > 0 else nome)
            tot["sacos"] += l.sacos_maduros
            if concl:
                tot["sacos_concl"] += l.sacos_maduros
                tot["bruto"] += l.sacas_bruto
                tot["liquido"] += l.sacas_liquido
                tot["prop"] += l.sacas_proprietario
            else:
                em_secagem += 1
            registros.append(LoteRecord(
                id=l.id_lote or 0,
                numero=l.numero,
                prestador=locais.get(l.id_secador, l.prestador),
                cultura=saf.cultura if saf else "",
                safra=saf.nome if saf else "",
                data_entrada_fmt=_fmt_data(l.data_entrada),
                data_saida_fmt=_fmt_data(l.data_saida),
                sacos_fmt=_fmt_num(l.sacos_maduros, 3),
                lavouras_fmt=", ".join(itens_fmt),
                concluido=concl,
                bruto_fmt=_fmt_num(l.sacas_bruto, 3) if concl else "—",
                liquido_fmt=_fmt_num(l.sacas_liquido, 3) if concl else "—",
                proprietario_fmt=_fmt_num(l.sacas_proprietario, 3) if concl else "—",
                retencao_fmt=_fmt_num(l.sacas_retencao, 3) if concl else "—",
                meeiros_fmt=_fmt_num(l.sacas_liquido - l.sacas_proprietario, 3) if concl else "—",
                rendimento_fmt=_fmt_num(l.sacos_maduros / l.sacas_bruto) if concl else "—",
                pct_fmt=f"{_fmt_num(l.percentual_proprietario)}%" if concl else "",
                observacao=l.observacao,
            ))
        self.registros = registros
        self.resumo = ResumoLotes(
            lotes=len(registros),
            em_secagem=em_secagem,
            sacos=_fmt_num(tot["sacos"], 3),
            bruto=_fmt_num(tot["bruto"], 3),
            liquido=_fmt_num(tot["liquido"], 3),
            proprietario=_fmt_num(tot["prop"], 3),
            rendimento=_fmt_num(tot["sacos_concl"] / tot["bruto"]) if tot["bruto"] > 0 else "—",
        )

    def set_filtro_safra(self, v: str):
        self.filtro_safra = v
        self._load()

    # ── Formulário ────────────────────────────────────────────────────────────

    def _montar_itens(self, existentes: List[dict]):
        """Lista as lavouras da cultura da safra escolhida (ativas + as já presentes no lote)."""
        saf = next((s for s in self.safras if s.label == self.f_safra), None)
        if not saf:
            self.f_itens = []
            return
        atuais = {int(i["id_lavoura"]): float(i.get("sacos") or 0) for i in existentes}
        # % gravado no lote prevalece sobre o cadastro atual da lavoura (histórico)
        pcts = {int(i["id_lavoura"]): float(i["pct"]) for i in existentes if "pct" in i}
        with rx.session() as session:
            lavouras = session.exec(
                select(Lavoura).where(Lavoura.id_cultura == saf.id_cultura).order_by(Lavoura.nome)
            ).all()
        self.f_itens = [
            ItemForm(
                id_lavoura=l.id_lavoura or 0,
                nome=l.nome + ("" if l.ativa else " (inativa)"),
                area=l.area_ha,
                area_fmt=f"{_fmt_num(l.area_ha)} ha",
                pct=pcts.get(l.id_lavoura, l.percentual_proprietario),
                pct_fmt=f"{_fmt_num(pcts.get(l.id_lavoura, l.percentual_proprietario))}% propr.",
                incluido=(l.id_lavoura in atuais),
                sacos=_num_str(atuais.get(l.id_lavoura, 0.0)),
            )
            for l in lavouras
            if l.ativa or l.id_lavoura in atuais
        ]
        self._sugerir_pct()

    def _sugerir_pct(self):
        """% do proprietário sugerido: média das lavouras marcadas, ponderada pela fração."""
        itens = self._itens_atuais()
        fracoes = fracoes_lote(itens, max(_parse_num(self.f_sacos), 0.0),
                               {i.id_lavoura: i.area for i in self.f_itens})
        sugerido = pct_proprietario_sugerido(itens, fracoes)
        self.f_pct_exato = sugerido
        self.f_pct_sugerido = _fmt_num(sugerido)
        if not self.f_pct_manual:
            self.f_pct = self.f_pct_sugerido

    def _itens_atuais(self) -> List[dict]:
        return [
            {"id_lavoura": i.id_lavoura, "sacos": max(_parse_num(i.sacos), 0.0), "pct": i.pct}
            for i in self.f_itens if i.incluido
        ]

    def open_new(self):
        self._load_opcoes()
        self.editing_id = 0
        self.f_numero = ""
        self.f_secador = self.secadores[0].nome if len(self.secadores) == 1 else ""
        self.f_ns_open = False
        self.f_ns_nome = ""
        if self.filtro_safra != TODAS_SAFRAS:
            self.f_safra = self.filtro_safra
        else:
            self.f_safra = self.safras[0].label if self.safras else ""
        self.f_data_entrada = datetime.date.today().isoformat()
        self.f_sacos = ""
        self.f_data_saida = ""
        self.f_bruto = ""
        self.f_retencao = ""
        self.f_pct_manual = False
        self.f_observacao = ""
        self.f_error = ""
        self._montar_itens([])
        self.dialog_open = True

    def open_edit(self, rec_id: int):
        self._load_opcoes()
        with rx.session() as session:
            l = session.get(Lote, rec_id)
        if not l:
            return
        self.editing_id = rec_id
        self.f_numero = l.numero
        self.f_secador = next((x.nome for x in self.secadores if x.id == l.id_secador), "")
        self.f_ns_open = False
        self.f_ns_nome = ""
        self.f_safra = next((s.label for s in self.safras if s.id == l.id_safra), "")
        self.f_data_entrada = l.data_entrada
        self.f_sacos = _num_str(l.sacos_maduros)
        self.f_data_saida = l.data_saida
        self.f_bruto = _num_str(l.sacas_bruto)
        self.f_retencao = _num_str(l.sacas_retencao)
        self.f_observacao = l.observacao
        self.f_error = ""
        self.f_pct_manual = False
        self._montar_itens(l.itens or [])
        if lote_concluido(l.data_saida, l.sacas_bruto):
            pct = _fmt_num(l.percentual_proprietario)
            self.f_pct_manual = pct != self.f_pct_sugerido
            self.f_pct = pct
        self.dialog_open = True

    def set_dialog_open(self, v: bool): self.dialog_open = v
    def set_f_numero(self, v: str): self.f_numero = v
    def set_f_secador(self, v: str): self.f_secador = v
    def set_f_data_entrada(self, v: str): self.f_data_entrada = v
    def set_f_data_saida(self, v: str): self.f_data_saida = v
    def set_f_bruto(self, v: str): self.f_bruto = v
    def set_f_retencao(self, v: str): self.f_retencao = v
    def set_f_observacao(self, v: str): self.f_observacao = v
    def set_f_ns_nome(self, v: str): self.f_ns_nome = v

    def set_f_sacos(self, v: str):
        self.f_sacos = v
        self._sugerir_pct()

    def set_f_pct(self, v: str):
        self.f_pct = v
        self.f_pct_manual = v.strip() != self.f_pct_sugerido

    def usar_pct_sugerido(self):
        self.f_pct_manual = False
        self.f_pct = self.f_pct_sugerido

    def toggle_novo_secador(self):
        self.f_ns_open = not self.f_ns_open
        self.f_ns_nome = ""

    def salvar_novo_secador(self):
        nome = self.f_ns_nome.strip()
        if not nome:
            self.f_error = "Informe o nome do secador."
            return
        with rx.session() as session:
            if session.exec(select(LocalEstoque).where(LocalEstoque.nome == nome)).first():
                self.f_error = f'Já existe um local chamado "{nome}".'
                return
            session.add(LocalEstoque(nome=nome, tipo=TIPO_SECADOR))
            session.commit()
        self._load_opcoes()
        self.f_secador = nome
        self.f_ns_open = False
        self.f_ns_nome = ""
        self.f_error = ""

    def set_f_safra(self, v: str):
        self.f_safra = v
        self._montar_itens(self._itens_atuais())

    def _atualizar_item(self, idx: int, **campos):
        novos: List[ItemForm] = []
        for i, it in enumerate(self.f_itens):
            dados = it.model_dump()
            if i == idx:
                dados.update(campos)
            novos.append(ItemForm(**dados))
        self.f_itens = novos
        self._sugerir_pct()

    def toggle_item(self, idx: int, v: bool):
        self._atualizar_item(idx, incluido=v)

    def set_item_sacos(self, idx: int, v: str):
        self._atualizar_item(idx, sacos=v, incluido=True)

    # ── Gravação ──────────────────────────────────────────────────────────────

    def _validar(self) -> str:
        saf = next((s for s in self.safras if s.label == self.f_safra), None)
        if not saf:
            return "Selecione a safra (cadastre em Configurações > Culturas e Safras)."
        if not self.f_data_entrada:
            return "Informe a data de entrada no secador."
        sacos = _parse_num(self.f_sacos)
        if sacos <= 0:
            return "Informe o total de sacos maduros do lote (número maior que zero)."
        itens = [i for i in self.f_itens if i.incluido]
        if not itens:
            return "Marque ao menos uma lavoura de origem do lote."
        if any(_parse_num(i.sacos) < 0 for i in itens):
            return "Quantidade de sacos inválida em alguma lavoura."
        soma = sum(_parse_num(i.sacos) for i in itens)
        if soma > sacos + 1e-9:
            return (f"A soma dos sacos por lavoura ({_fmt_num(soma, 3)}) é maior que o total do "
                    f"lote ({_fmt_num(sacos, 3)}).")

        if not any(l.nome == self.f_secador for l in self.secadores):
            return "Selecione o secador (ou cadastre um novo no botão \"+\" ao lado)."

        bruto, ret = _parse_num(self.f_bruto), _parse_num(self.f_retencao)
        pct = _parse_num(self.f_pct)
        if bruto < 0 or ret < 0:
            return "Valor inválido no resultado do beneficiamento."
        resultado = bool(self.f_data_saida) or bruto > 0 or ret > 0
        if resultado:
            if not self.f_data_saida:
                return "Informe a data de saída (retorno do beneficiamento)."
            if self.f_data_saida < self.f_data_entrada:
                return "A data de saída não pode ser anterior à data de entrada."
            if bruto <= 0:
                return "Informe as sacas beneficiadas (bruto)."
            if ret >= bruto:
                return "A retenção do secador deve ser menor que o bruto."
            if pct <= 0 or pct > 100:
                return "O % do proprietário deve ser maior que 0 e no máximo 100."
        return ""

    def save(self):
        erro = self._validar()
        if erro:
            self.f_error = erro
            return
        saf = next(s for s in self.safras if s.label == self.f_safra)
        secador = next(l for l in self.secadores if l.nome == self.f_secador)
        bruto, ret = _parse_num(self.f_bruto), _parse_num(self.f_retencao)
        pct = round(_parse_num(self.f_pct) if self.f_pct_manual else self.f_pct_exato, 4)
        calc = calcular_resultado(bruto, ret, pct)
        liquido, prop = calc["liquido"], calc["proprietario"]
        concluido = lote_concluido(self.f_data_saida, bruto)

        with rx.session() as session:
            cultura = session.get(Cultura, saf.id_cultura)
            lote = session.get(Lote, self.editing_id) if self.editing_id else Lote()
            if not lote or not cultura:
                return
            entrada = session.get(Producao, lote.id_producao) if lote.id_producao else None

            # Entrada de estoque desejada após salvar (ou None)
            nova = None
            if concluido:
                nova = Producao(
                    id_producao=-1,
                    data=self.f_data_saida,
                    produto=cultura.nome,
                    unidade=cultura.unidade or "Saca",
                    quantidade=prop,
                    id_local=secador.id,
                )
            # Alterar/remover a entrada não pode deixar sem saldo o que já saiu do secador
            todas, vendas, transf = carregar_movimentos(session)
            producoes = [p for p in todas if not entrada or p.id_producao != entrada.id_producao]
            if nova:
                producoes.append(nova)
            negativos = saldos_que_ficariam_negativos(
                saldos_por_local(todas, vendas, transf), saldos_por_local(producoes, vendas, transf))
            for (_, produto, unidade), saldo in negativos:
                self.f_error = (
                    f"Não é possível salvar (nada foi alterado): o estoque de {produto} ficaria "
                    f"negativo ({_fmt_num(saldo, 3)} {unidade}), pois parte desta produção já foi "
                    "transferida ou vendida. Ajuste essas movimentações primeiro."
                )
                return

            lote.numero = self.f_numero.strip()
            lote.id_secador = secador.id
            lote.prestador = secador.nome
            lote.id_safra = saf.id
            lote.data_entrada = self.f_data_entrada
            lote.sacos_maduros = round(_parse_num(self.f_sacos), 3)
            lote.itens = self._itens_atuais()
            lote.data_saida = self.f_data_saida if concluido else ""
            lote.sacas_bruto = round(bruto, 3) if concluido else 0.0
            lote.sacas_retencao = round(ret, 3) if concluido else 0.0
            lote.sacas_liquido = liquido if concluido else 0.0
            lote.percentual_proprietario = pct if concluido else 100.0
            lote.sacas_proprietario = prop if concluido else 0.0
            lote.observacao = self.f_observacao.strip()
            session.add(lote)
            session.flush()  # garante lote.id_lote para vincular a entrada

            if nova:
                if not entrada:
                    entrada = Producao()
                entrada.data = nova.data
                entrada.produto = nova.produto
                entrada.unidade = nova.unidade
                entrada.quantidade = nova.quantidade
                entrada.id_local = nova.id_local
                entrada.local_estoque = secador.nome
                entrada.id_safra = saf.id
                entrada.id_lote = lote.id_lote
                entrada.observacao = f"Lote {lote.numero or lote.id_lote} ({saf.label})"
                session.add(entrada)
                session.flush()
                lote.id_producao = entrada.id_producao
            elif entrada:
                session.delete(entrada)
                lote.id_producao = None
            session.add(lote)
            session.commit()

        self.f_error = ""
        self.dialog_open = False
        self._load()

    def delete(self, rec_id: int):
        self.page_error = ""
        with rx.session() as session:
            lote = session.get(Lote, rec_id)
            if not lote:
                return
            entrada = session.get(Producao, lote.id_producao) if lote.id_producao else None
            if entrada:
                todas, vendas, transf = carregar_movimentos(session)
                producoes = [p for p in todas if p.id_producao != entrada.id_producao]
                if saldos_que_ficariam_negativos(saldos_por_local(todas, vendas, transf),
                                                 saldos_por_local(producoes, vendas, transf)):
                    self.page_error = (
                        "Lote não excluído (nada foi alterado): sua produção já foi transferida "
                        "ou vendida e o estoque do secador ficaria negativo. Ajuste essas "
                        "movimentações em Estoque e Vendas primeiro."
                    )
                    return
                session.delete(entrada)
            session.delete(lote)
            session.commit()
        self.page_error = ""
        self._load()


# ── UI ─────────────────────────────────────────────────────────────────────────

def _field(label: str, comp: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        comp, width="100%",
    )


def _secao(titulo: str, *children) -> rx.Component:
    return rx.vstack(
        rx.text(titulo, size="2", font_weight="700", color="#1e40af"),
        *children,
        spacing="2", width="100%",
        padding="0.75em", border="1px solid #e2e8f0", border_radius="8px",
    )


def _item_row(item: ItemForm, idx: int) -> rx.Component:
    S = ColheitaState
    return rx.hstack(
        rx.checkbox(checked=item.incluido, on_change=lambda v: S.toggle_item(idx, v)),
        rx.text(item.nome, size="2", flex="1"),
        rx.text(item.area_fmt, size="1", color="#94a3b8", width="70px"),
        rx.text(item.pct_fmt, size="1", color="#94a3b8", width="90px"),
        rx.input(placeholder="sacos (opcional)", value=item.sacos,
                 on_change=lambda v: S.set_item_sacos(idx, v), width="140px", size="1"),
        spacing="2", align="center", width="100%",
    )


def _form() -> rx.Component:
    S = ColheitaState
    return rx.vstack(
        rx.cond(S.f_error != "",
                rx.callout(S.f_error, icon="triangle-alert", color_scheme="red",
                           variant="soft", width="100%"),
                rx.box()),
        _secao(
            "1. Entrada no secador",
            rx.grid(
                _field("Safra *", rx.select(S.safra_labels, value=S.f_safra,
                                            on_change=S.set_f_safra, width="100%")),
                _field("Nº do lote", rx.input(placeholder="Ex: 12", value=S.f_numero,
                                              on_change=S.set_f_numero, width="100%")),
                _field("Secador *", rx.hstack(
                    rx.select(S.secador_labels, value=S.f_secador, on_change=S.set_f_secador,
                              placeholder="Selecionar...", width="100%"),
                    rx.icon_button(rx.icon("plus", size=14), variant="soft", color_scheme="green",
                                   on_click=S.toggle_novo_secador, title="Novo secador"),
                    spacing="1", width="100%",
                )),
                columns="3", spacing="3", width="100%",
            ),
            rx.cond(
                S.f_ns_open,
                rx.hstack(
                    rx.input(placeholder="Nome do novo secador (ex: Secador do Fulano, Secador próprio)",
                             value=S.f_ns_nome, on_change=S.set_f_ns_nome, width="100%", size="1"),
                    rx.button("Cadastrar", size="1", color_scheme="green",
                              on_click=S.salvar_novo_secador),
                    rx.button("Cancelar", size="1", variant="soft", color_scheme="gray",
                              on_click=S.toggle_novo_secador),
                    spacing="2", width="100%", align="center",
                ),
                rx.fragment(),
            ),
            rx.grid(
                _field("Data de entrada *", rx.input(type="date", value=S.f_data_entrada,
                                                     on_change=S.set_f_data_entrada, width="100%")),
                _field("Total de sacos maduros *", rx.input(placeholder="Ex: 65", value=S.f_sacos,
                                                            on_change=S.set_f_sacos, width="100%")),
                columns="2", spacing="3", width="100%",
            ),
        ),
        _secao(
            "2. Lavouras de origem",
            rx.text("Marque as lavouras do lote. Os sacos por lavoura são opcionais: o que não "
                    "for informado é dividido pela área.", size="1", color="#64748b"),
            rx.cond(
                S.f_itens.length() > 0,
                rx.vstack(rx.foreach(S.f_itens, _item_row), spacing="1", width="100%"),
                rx.text("Nenhuma lavoura ativa desta cultura.", size="2", color="#94a3b8"),
            ),
            rx.cond(S.f_soma_itens != "",
                    rx.text("Soma informada: ", S.f_soma_itens, " sacos", size="1", color="#64748b"),
                    rx.fragment()),
        ),
        _secao(
            "3. Resultado do beneficiamento (preencha quando o café retornar)",
            rx.grid(
                _field("Data de saída", rx.input(type="date", value=S.f_data_saida,
                                                 on_change=S.set_f_data_saida, width="100%")),
                _field("Sacas beneficiadas (bruto)", rx.input(placeholder="Ex: 13,5", value=S.f_bruto,
                                                              on_change=S.set_f_bruto, width="100%")),
                columns="2", spacing="3", width="100%",
            ),
            rx.grid(
                _field("Retenção do secador (sacas)",
                       rx.input(placeholder="0 se o secador for próprio", value=S.f_retencao,
                                on_change=S.set_f_retencao, width="100%")),
                _field("% do proprietário", rx.vstack(
                    rx.input(value=S.f_pct, on_change=S.set_f_pct, width="100%"),
                    rx.cond(
                        S.f_pct_manual,
                        rx.hstack(
                            rx.text("Sugerido pelas lavouras: ", S.f_pct_sugerido, "%",
                                    size="1", color="#d97706"),
                            rx.link("usar", size="1", on_click=S.usar_pct_sugerido, cursor="pointer"),
                            spacing="1",
                        ),
                        rx.text("Média das lavouras do lote (cadastro de Lavouras)",
                                size="1", color="#94a3b8"),
                    ),
                    spacing="1", width="100%",
                )),
                columns="2", spacing="3", width="100%",
            ),
            rx.cond(S.f_resumo_resultado != "",
                    rx.text(S.f_resumo_resultado, size="1", color="#16a34a", font_weight="500"),
                    rx.fragment()),
            rx.text("Ao salvar com o resultado preenchido, a produção do proprietário entra no "
                    "estoque no próprio secador. Depois, registre a retirada para o armazém em "
                    "Estoque e Vendas > Transferência.", size="1", color="#64748b"),
        ),
        _field("Observação", rx.input(value=S.f_observacao, on_change=S.set_f_observacao,
                                      width="100%")),
        spacing="3", width="100%",
    )


def _kpi(label: str, valor, sub=None) -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.text(label, size="1", color="#64748b"),
            rx.text(valor, size="5", font_weight="700", color="#1e293b"),
            sub if sub is not None else rx.fragment(),
            spacing="1",
        ),
        background="white", width="100%",
    )


def _row(r: LoteRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(r.numero, size="2", font_weight="500")),
        rx.table.cell(rx.badge(r.safra, variant="soft", color_scheme="green", size="1")),
        rx.table.cell(rx.text(r.data_entrada_fmt, size="2", white_space="nowrap")),
        rx.table.cell(rx.text(r.lavouras_fmt, size="2", color="#475569")),
        rx.table.cell(rx.text(r.sacos_fmt, size="2"), text_align="right"),
        rx.table.cell(rx.cond(
            r.concluido,
            rx.badge("Concluído", color_scheme="green", variant="soft", size="1"),
            rx.badge("Em secagem", color_scheme="amber", variant="soft", size="1"),
        )),
        rx.table.cell(rx.text(r.bruto_fmt, size="2"), text_align="right"),
        rx.table.cell(rx.text(r.retencao_fmt, size="2", color="#475569"), text_align="right"),
        rx.table.cell(rx.text(r.liquido_fmt, size="2"), text_align="right"),
        rx.table.cell(rx.text(r.meeiros_fmt, size="2", color="#475569"), text_align="right"),
        rx.table.cell(rx.vstack(
            rx.text(r.proprietario_fmt, size="2", font_weight="700", color="#16a34a"),
            rx.text(r.pct_fmt, size="1", color="#94a3b8"),
            spacing="0", align="end",
        ), text_align="right"),
        rx.table.cell(rx.text(r.rendimento_fmt, size="2", color="#475569"), text_align="right"),
        rx.table.cell(rx.text(r.prestador, size="2", color="#475569")),
        rx.table.cell(rx.hstack(
            rx.icon_button(rx.icon("pencil", size=14), variant="ghost", color_scheme="blue",
                           size="1", on_click=ColheitaState.open_edit(r.id)),
            botao_excluir(ColheitaState.delete(r.id), "Excluir lote", "Lote " + r.numero,
                          aviso="A entrada correspondente no estoque do secador também será removida."),
            spacing="1",
        )),
    )


def colheita_page() -> rx.Component:
    S = ColheitaState
    th = lambda t, right=False: rx.table.column_header_cell(  # noqa: E731
        t, color="#334155", text_align="right" if right else "left", white_space="nowrap")
    return page_layout(
        rx.vstack(
            rx.dialog.root(
                rx.dialog.content(
                    rx.dialog.title(rx.cond(S.editing_id > 0, "Editar Lote", "Novo Lote de Beneficiamento")),
                    _form(),
                    rx.hstack(
                        rx.spacer(),
                        rx.button("Cancelar", variant="soft", color_scheme="gray",
                                  on_click=S.set_dialog_open(False)),
                        rx.button("Salvar", color_scheme="green", on_click=S.save),
                        spacing="2", margin_top="1em",
                    ),
                    max_width="760px",
                ),
                open=S.dialog_open,
                on_open_change=S.set_dialog_open,
            ),
            rx.cond(S.page_error != "",
                    rx.callout(S.page_error, icon="triangle-alert", color_scheme="red",
                               variant="soft", width="100%"),
                    rx.box()),
            rx.hstack(
                rx.select(S.filtro_opcoes, value=S.filtro_safra, on_change=S.set_filtro_safra,
                          size="2"),
                rx.spacer(),
                rx.button(rx.icon("plus", size=16), "Novo Lote", on_click=S.open_new,
                          color_scheme="green"),
                width="100%", align="center",
            ),
            rx.grid(
                _kpi("Lotes", S.resumo.lotes.to_string(),
                     rx.cond(S.resumo.em_secagem > 0,
                             rx.text(S.resumo.em_secagem.to_string(), " em secagem",
                                     size="1", color="#d97706"),
                             rx.fragment())),
                _kpi("Sacos maduros", S.resumo.sacos),
                _kpi("Sacas brutas", S.resumo.bruto),
                _kpi("Sacas líquidas", S.resumo.liquido),
                _kpi("Produção do proprietário", S.resumo.proprietario),
                _kpi("Rendimento", S.resumo.rendimento,
                     rx.text("sacos maduros por saca", size="1", color="#94a3b8")),
                columns="6", spacing="3", width="100%",
            ),
            rx.card(
                rx.cond(
                    S.registros.length() > 0,
                    rx.table.root(
                        rx.table.header(rx.table.row(
                            th("Lote"), th("Safra"), th("Entrada"), th("Lavouras (sacos)"),
                            th("Sacos maduros", True), th("Status"), th("Bruto", True),
                            th("Retenção", True), th("Líquido", True), th("Meeiros", True),
                            th("Proprietário", True), th("Rendimento", True),
                            th("Secador"), th(""),
                        )),
                        rx.table.body(rx.foreach(S.registros, _row)),
                        width="100%",
                    ),
                    rx.text('Nenhum lote lançado. Use "Novo Lote" ao enviar café ao secador.',
                            size="2", color="#94a3b8", padding="1em"),
                ),
                width="100%", background="white", overflow_x="auto",
            ),
            spacing="3", width="100%",
        ),
        title="Colheita e Beneficiamento",
    )
