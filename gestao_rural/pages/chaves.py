"""Chaves de rateio: para onde vai o custo de cada item de nota.

- Produção: lista de lavouras (mesma cultura) com % manual que soma 100.
- Administrativo: sem lavouras (Galpão, Casa, Sítio...). Custo indireto.
"""

from typing import Dict, List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import ChaveRateio, ItemNota, Lavoura, Safra
from gestao_rural.components.layout import page_layout
from gestao_rural.components.confirmar import botao_excluir
from gestao_rural.custos_calc import (
    TIPO_ADMINISTRATIVO, TIPO_PRODUCAO, TIPOS_CHAVE,
    normalizar_rateio, pcts_pela_area, validar_rateio,
)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _fmt_num(v: float, casas: int = 2) -> str:
    """Número no formato brasileiro, sem zeros à direita (1.234,5)."""
    s = f"{v:,.{casas}f}"
    if casas:
        s = s.rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _parse_decimal(s: str) -> float:
    """Converte "1.234,56", "12,5" ou "12.5" em float. Retorna -1.0 se inválido."""
    s = (s or "").strip()
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return -1.0


def resumo_rateio(rateio: List[dict], nomes: Dict[int, str]) -> str:
    """"Lavoura 1 (40%) · Lavoura 2 (60%)"."""
    return " · ".join(
        f"{nomes.get(r['id_lavoura'], '?')} ({_fmt_num(r['pct'])}%)"
        for r in normalizar_rateio(rateio)
    )


class ChaveRecord(BaseModel):
    id: int = 0
    nome: str = ""
    tipo: str = ""
    cultura: str = ""
    resumo: str = ""
    n_itens: int = 0
    ativa: bool = True
    observacao: str = ""


class LinhaRateio(BaseModel):
    idx: int = 0
    lavoura: str = ""  # nome da lavoura
    pct: str = ""


# ── State ──────────────────────────────────────────────────────────────────────

class ChavesState(AuthState):
    registros: List[ChaveRecord] = []
    opcoes_lavoura: List[str] = []
    mostrar_inativas: bool = False

    dialog_open: bool = False
    editing_id: int = 0
    f_nome: str = ""
    f_tipo: str = TIPO_PRODUCAO
    f_linhas: List[LinhaRateio] = []
    f_ativa: bool = True
    f_observacao: str = ""
    f_n_itens: int = 0  # itens já lançados com a chave em edição
    f_aplicar_itens: bool = False
    f_error: str = ""
    page_error: str = ""
    page_info: str = ""

    @rx.var
    def f_total_pct(self) -> float:
        total = 0.0
        for linha in self.f_linhas:
            v = _parse_decimal(linha.pct)
            if v > 0:
                total += v
        return round(total, 2)

    @rx.var
    def f_total_pct_fmt(self) -> str:
        return f"{_fmt_num(self.f_total_pct)}%"

    @rx.var
    def f_total_ok(self) -> bool:
        return abs(self.f_total_pct - 100.0) <= 0.01

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        if self.role != "admin":
            return rx.redirect("/dashboard")
        self.page_error = ""
        self.page_info = ""
        self._load()

    def _load(self):
        with rx.session() as session:
            lavouras = session.exec(select(Lavoura).order_by(Lavoura.nome)).all()
            query = select(ChaveRateio).order_by(ChaveRateio.tipo.desc(), ChaveRateio.nome)
            if not self.mostrar_inativas:
                query = query.where(ChaveRateio.ativa == True)  # noqa: E712
            chaves = session.exec(query).all()
            contagem: Dict[int, int] = {}
            for id_chave in session.exec(select(ItemNota.id_chave)).all():
                if id_chave:
                    contagem[id_chave] = contagem.get(id_chave, 0) + 1

        nomes = {lav.id_lavoura: lav.nome for lav in lavouras if lav.id_lavoura}
        culturas = {lav.id_lavoura: lav.cultura for lav in lavouras if lav.id_lavoura}
        self.opcoes_lavoura = [lav.nome for lav in lavouras if lav.ativa]

        registros: List[ChaveRecord] = []
        for c in chaves:
            rateio = normalizar_rateio(c.rateio)
            cultura = culturas.get(rateio[0]["id_lavoura"], "") if rateio else ""
            registros.append(ChaveRecord(
                id=c.id_chave or 0,
                nome=c.nome,
                tipo=c.tipo,
                cultura=cultura,
                resumo=resumo_rateio(rateio, nomes) if c.tipo == TIPO_PRODUCAO
                else "Custo indireto (sem lavoura)",
                n_itens=contagem.get(c.id_chave or 0, 0),
                ativa=c.ativa,
                observacao=c.observacao,
            ))
        self.registros = registros

    def toggle_mostrar_inativas(self):
        self.mostrar_inativas = not self.mostrar_inativas
        self._load()

    # ── Diálogo ────────────────────────────────────────────────────────────────

    def open_new(self):
        self.editing_id = 0
        self.f_nome = ""
        self.f_tipo = TIPO_PRODUCAO
        self.f_linhas = [LinhaRateio(idx=0)]
        self.f_ativa = True
        self.f_observacao = ""
        self.f_n_itens = 0
        self.f_aplicar_itens = False
        self.f_error = ""
        self.dialog_open = True

    def open_edit(self, rec: ChaveRecord):
        with rx.session() as session:
            chave = session.get(ChaveRateio, rec.id)
            if not chave:
                return
            nomes = {lav.id_lavoura: lav.nome for lav in session.exec(select(Lavoura)).all()}
            rateio = normalizar_rateio(chave.rateio)
            self.f_nome = chave.nome
            self.f_tipo = chave.tipo
            self.f_ativa = chave.ativa
            self.f_observacao = chave.observacao
        self.editing_id = rec.id
        self.f_linhas = [
            LinhaRateio(idx=i, lavoura=nomes.get(r["id_lavoura"], ""), pct=_fmt_num(r["pct"]))
            for i, r in enumerate(rateio)
        ] or [LinhaRateio(idx=0)]
        self.f_n_itens = rec.n_itens
        # Chave ainda sem divisão (ex: migrada da lista antiga): os itens só ganham rateio se aplicado
        self.f_aplicar_itens = rec.n_itens > 0 and not rateio
        self.f_error = ""
        self.dialog_open = True

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def add_linha(self):
        prox = max((linha.idx for linha in self.f_linhas), default=-1) + 1
        self.f_linhas = [*self.f_linhas, LinhaRateio(idx=prox)]

    def remove_linha(self, idx: int):
        self.f_linhas = [linha for linha in self.f_linhas if linha.idx != idx]

    def set_linha_lavoura(self, idx: int, v: str):
        self.f_linhas = [
            LinhaRateio(idx=linha.idx, lavoura=v, pct=linha.pct) if linha.idx == idx else linha
            for linha in self.f_linhas
        ]

    def set_linha_pct(self, idx: int, v: str):
        self.f_linhas = [
            LinhaRateio(idx=linha.idx, lavoura=linha.lavoura, pct=v) if linha.idx == idx else linha
            for linha in self.f_linhas
        ]

    def sugerir_pela_area(self):
        nomes = [linha.lavoura for linha in self.f_linhas if linha.lavoura]
        if not nomes:
            self.f_error = "Escolha as lavouras antes de sugerir os percentuais."
            return
        with rx.session() as session:
            lavs = session.exec(select(Lavoura).where(Lavoura.nome.in_(nomes))).all()
        area_por_nome = {lav.nome: lav.area_ha for lav in lavs}
        ordem = list(dict.fromkeys(nomes))  # sem repetições, na ordem da tela
        sugestao = pcts_pela_area({i: area_por_nome.get(n, 0.0) for i, n in enumerate(ordem)})
        pct_por_nome = {ordem[s["id_lavoura"]]: s["pct"] for s in sugestao}
        self.f_linhas = [
            LinhaRateio(idx=linha.idx, lavoura=linha.lavoura,
                        pct=_fmt_num(pct_por_nome.get(linha.lavoura, 0.0)) if linha.lavoura else linha.pct)
            for linha in self.f_linhas
        ]
        self.f_error = ""

    def save(self):
        nome = self.f_nome.strip()
        if not nome:
            self.f_error = "O nome da chave é obrigatório."
            return
        if self.f_tipo not in TIPOS_CHAVE:
            self.f_error = "Selecione o tipo da chave."
            return

        with rx.session() as session:
            duplicada = session.exec(
                select(ChaveRateio).where(ChaveRateio.nome == nome,
                                          ChaveRateio.id_chave != self.editing_id)
            ).first()
            if duplicada:
                self.f_error = f'Já existe uma chave chamada "{nome}".'
                return

            rateio: List[dict] = []
            id_cultura = None
            if self.f_tipo == TIPO_PRODUCAO:
                lav_por_nome = {lav.nome: lav for lav in session.exec(select(Lavoura)).all()}
                for linha in self.f_linhas:
                    if not linha.lavoura and not linha.pct.strip():
                        continue  # linha em branco
                    lav = lav_por_nome.get(linha.lavoura)
                    if not lav:
                        self.f_error = "Escolha a lavoura em todas as linhas preenchidas."
                        return
                    pct = _parse_decimal(linha.pct)
                    if pct < 0:
                        self.f_error = f'Percentual inválido para "{lav.nome}".'
                        return
                    rateio.append({"id_lavoura": lav.id_lavoura, "pct": round(pct, 4)})
                erro = validar_rateio(rateio)
                if erro:
                    self.f_error = erro
                    return
                culturas = {lav_por_nome[n].id_cultura for n in
                            (linha.lavoura for linha in self.f_linhas if linha.lavoura)}
                if len(culturas) > 1:
                    self.f_error = (
                        "Todas as lavouras de uma chave devem ser da mesma cultura, para que a "
                        "safra do custo fique definida. Para custos comuns a culturas diferentes, "
                        "use uma chave Administrativa ou divida o item em dois."
                    )
                    return
                id_cultura = next(iter(culturas))

            if self.editing_id:
                chave = session.get(ChaveRateio, self.editing_id)
                if not chave:
                    return
            else:
                chave = ChaveRateio()
            chave.nome = nome
            chave.tipo = self.f_tipo
            chave.rateio = rateio
            chave.ativa = self.f_ativa
            chave.observacao = self.f_observacao.strip()
            session.add(chave)
            session.commit()
            session.refresh(chave)

            n_aplicados = 0
            if chave.id_chave:
                itens = session.exec(select(ItemNota).where(ItemNota.id_chave == chave.id_chave)).all()
                culturas_safra = {s.id_safra: s.id_cultura for s in session.exec(select(Safra)).all()}
                for it in itens:
                    mudou = it.local_ativo != nome
                    it.local_ativo = nome  # cópia do nome (renomeação)
                    if self.f_aplicar_itens:
                        it.rateio = list(rateio)
                        # Safra de outra cultura (ou chave administrativa) deixa de valer
                        if not rateio or (it.id_safra and culturas_safra.get(it.id_safra) != id_cultura):
                            it.id_safra = None
                            it.safra = ""
                        n_aplicados += 1
                        mudou = True
                    if mudou:
                        session.add(it)
                session.commit()

        self.page_info = (
            f'Chave "{nome}" salva. Divisão aplicada a {n_aplicados} item(ns) já lançado(s).'
            if n_aplicados else f'Chave "{nome}" salva.'
        )
        self.page_error = ""
        self.f_error = ""
        self.dialog_open = False
        self._load()

    def delete(self, rec_id: int):
        with rx.session() as session:
            em_uso = session.exec(select(ItemNota).where(ItemNota.id_chave == rec_id)).first()
            if em_uso:
                self.page_error = (
                    "Esta chave já foi usada em itens de notas e não pode ser excluída. "
                    "Para retirá-la das opções, edite e desmarque \"Chave ativa\"."
                )
                self.page_info = ""
                return
            chave = session.get(ChaveRateio, rec_id)
            if chave:
                session.delete(chave)
                session.commit()
        self.page_error = ""
        self.page_info = ""
        self._load()

    def set_f_nome(self, v: str): self.f_nome = v
    def set_f_tipo(self, v: str): self.f_tipo = v
    def set_f_ativa(self, v: bool): self.f_ativa = v
    def set_f_observacao(self, v: str): self.f_observacao = v
    def set_f_aplicar_itens(self, v: bool): self.f_aplicar_itens = v


# ── UI ─────────────────────────────────────────────────────────────────────────

def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _linha_form(linha: LinhaRateio) -> rx.Component:
    S = ChavesState
    return rx.hstack(
        # Lavoura ocupa metade da janela; o percentual vem logo à frente
        rx.box(
            rx.select(S.opcoes_lavoura, value=linha.lavoura, placeholder="Selecionar lavoura...",
                      on_change=lambda v: S.set_linha_lavoura(linha.idx, v), width="100%"),
            width="50%", flex_shrink="0",
        ),
        rx.input(placeholder="Ex: 40", value=linha.pct,
                 on_change=lambda v: S.set_linha_pct(linha.idx, v),
                 width="110px", flex_shrink="0", text_align="right"),
        rx.text("%", size="2", color="#64748b"),
        rx.icon_button(rx.icon("x", size=12), variant="ghost", color_scheme="red", size="1",
                       on_click=S.remove_linha(linha.idx), title="Remover lavoura"),
        spacing="2", align="center", width="100%",
    )


def _chave_form() -> rx.Component:
    S = ChavesState
    return rx.vstack(
        rx.cond(
            S.f_error != "",
            rx.callout(S.f_error, icon="triangle-alert", color_scheme="red",
                       variant="soft", width="100%"),
            rx.box(),
        ),
        rx.grid(
            _form_field("Nome *", rx.input(placeholder="Ex: Lavouras 1/2/3, Galpão",
                                           value=S.f_nome, on_change=S.set_f_nome, width="100%")),
            _form_field("Tipo *", rx.select(TIPOS_CHAVE, value=S.f_tipo,
                                            on_change=S.set_f_tipo, width="100%")),
            columns="2", spacing="3", width="100%",
        ),
        rx.cond(
            S.f_tipo == TIPO_PRODUCAO,
            rx.vstack(
                rx.text("Divisão entre as lavouras (mesma cultura; soma 100%)",
                        size="1", font_weight="500", color="#1e293b"),
                rx.hstack(
                    rx.text("Lavoura", size="1", color="#64748b", width="50%", flex_shrink="0"),
                    rx.text("Percentual", size="1", color="#64748b"),
                    spacing="2", width="100%",
                ),
                rx.foreach(S.f_linhas, _linha_form),
                rx.hstack(
                    rx.button(rx.icon("plus", size=13), "Lavoura", on_click=S.add_linha,
                              variant="soft", color_scheme="blue", size="1"),
                    rx.button(rx.icon("ruler", size=13), "Sugerir pela área",
                              on_click=S.sugerir_pela_area,
                              variant="soft", color_scheme="gray", size="1"),
                    rx.spacer(),
                    rx.text("Total: ", size="2", color="#475569"),
                    rx.text(S.f_total_pct_fmt, size="2", font_weight="700",
                            color=rx.cond(S.f_total_ok, "#16a34a", "#dc2626")),
                    spacing="2", align="center", width="100%",
                ),
                spacing="2", width="100%",
            ),
            rx.callout(
                "Chave administrativa: o custo não é dividido entre lavouras. Entra na análise "
                "de custo global (indireto), mas não no custo de produção.",
                icon="info", color_scheme="blue", variant="soft", width="100%",
            ),
        ),
        _form_field("Observação", rx.input(value=S.f_observacao, on_change=S.set_f_observacao,
                                           width="100%")),
        rx.hstack(
            rx.switch(checked=S.f_ativa, on_change=S.set_f_ativa),
            rx.text("Chave ativa", size="2"),
            rx.text("(inativas não aparecem no lançamento de notas)", size="1", color="#94a3b8"),
            spacing="2", align="center",
        ),
        rx.cond(
            S.f_n_itens > 0,
            rx.box(
                rx.hstack(
                    rx.checkbox(checked=S.f_aplicar_itens, on_change=S.set_f_aplicar_itens),
                    rx.text("Aplicar esta divisão aos ", S.f_n_itens.to_string(),
                            " item(ns) já lançado(s) com esta chave", size="2"),
                    spacing="2", align="center",
                ),
                rx.text("Desmarcado, os itens antigos mantêm a divisão do momento em que foram "
                        "lançados. Se a cultura mudar, a safra desses itens é apagada e precisa "
                        "ser informada de novo.", size="1", color="#94a3b8", margin_top="4px"),
                padding="0.6em 0.75em", background="#f8fafc",
                border="1px solid #e2e8f0", border_radius="6px", width="100%",
            ),
            rx.box(),
        ),
        spacing="3", width="100%",
    )


def _table_row(rec: ChaveRecord) -> rx.Component:
    S = ChavesState
    return rx.table.row(
        rx.table.cell(rx.text(rec.nome, size="2", font_weight="500")),
        rx.table.cell(rx.badge(rec.tipo, variant="soft", size="1",
                               color_scheme=rx.cond(rec.tipo == TIPO_PRODUCAO, "green", "amber"))),
        rx.table.cell(rx.text(rec.cultura, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.resumo, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.n_itens.to_string(), size="2"), text_align="right"),
        rx.table.cell(rx.badge(rx.cond(rec.ativa, "Ativa", "Inativa"), variant="soft", size="1",
                               color_scheme=rx.cond(rec.ativa, "green", "gray"))),
        rx.table.cell(rx.text(rec.observacao, size="2", color="#475569")),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(rx.icon("pencil", size=14), variant="ghost", color_scheme="blue",
                               size="1", on_click=lambda: S.open_edit(rec)),
                botao_excluir(lambda: S.delete(rec.id), "Excluir chave de rateio", rec.nome),
                spacing="1",
            )
        ),
    )


def chaves_page() -> rx.Component:
    S = ChavesState
    return page_layout(
        rx.vstack(
            rx.dialog.root(
                rx.dialog.content(
                    rx.dialog.title(rx.cond(S.editing_id > 0, "Editar Chave de Rateio",
                                            "Nova Chave de Rateio")),
                    _chave_form(),
                    rx.hstack(
                        rx.spacer(),
                        rx.button("Cancelar", variant="soft", color_scheme="gray",
                                  on_click=S.set_dialog_open(False)),
                        rx.button("Salvar", color_scheme="blue", on_click=S.save),
                        spacing="2", margin_top="1em",
                    ),
                    max_width="620px",
                ),
                open=S.dialog_open,
                on_open_change=S.set_dialog_open,
            ),
            rx.callout(
                "A chave de rateio indica onde o custo de cada item de nota é aplicado. "
                "Chaves de Produção dividem o custo entre lavouras pelos percentuais definidos; "
                "chaves Administrativas guardam custos indiretos (galpão, casa, sítio).",
                icon="info", color_scheme="gray", variant="soft", width="100%",
            ),
            rx.cond(
                S.page_error != "",
                rx.callout(S.page_error, icon="triangle-alert", color_scheme="red",
                           variant="soft", width="100%"),
                rx.box(),
            ),
            rx.cond(
                S.page_info != "",
                rx.callout(S.page_info, icon="circle-check", color_scheme="green",
                           variant="soft", width="100%"),
                rx.box(),
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.cond(S.mostrar_inativas, rx.icon("eye-off", size=14), rx.icon("eye", size=14)),
                    rx.cond(S.mostrar_inativas, "Ocultar inativas", "Mostrar inativas"),
                    on_click=S.toggle_mostrar_inativas,
                    variant="soft", color_scheme="gray", size="2",
                ),
                rx.button(rx.icon("plus", size=16), "Nova Chave",
                          on_click=S.open_new, color_scheme="blue"),
                width="100%", spacing="2",
            ),
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell("Nome", color="#334155"),
                            rx.table.column_header_cell("Tipo", color="#334155"),
                            rx.table.column_header_cell("Cultura", color="#334155"),
                            rx.table.column_header_cell("Divisão", color="#334155"),
                            rx.table.column_header_cell("Itens", color="#334155", text_align="right"),
                            rx.table.column_header_cell("Status", color="#334155"),
                            rx.table.column_header_cell("Observação", color="#334155"),
                            rx.table.column_header_cell(""),
                        )
                    ),
                    rx.table.body(rx.foreach(S.registros, _table_row)),
                    width="100%",
                ),
                width="100%", background="white", overflow_x="auto",
            ),
            spacing="3", width="100%",
        ),
        title="Chaves de Rateio",
    )
