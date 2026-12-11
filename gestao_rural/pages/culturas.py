from datetime import date
from typing import List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import ClassificacaoOpcoes, Cultura, Lavoura, Lote, Producao, Safra
from gestao_rural.components.layout import page_layout
from gestao_rural.components.confirmar import botao_excluir
from gestao_rural.safras import (
    MESES, fmt_mes, gerar_periodos, periodo_valido, periodos_sobrepostos,
)

TODAS = "Todas as culturas"


class CulturaRecord(BaseModel):
    id: int = 0
    nome: str = ""
    safras_por_ano: int = 1
    mes_inicio: int = 1
    mes_inicio_nome: str = ""
    unidade: str = ""
    observacao: str = ""
    num_lavouras: int = 0
    num_safras: int = 0


class SafraRecord(BaseModel):
    id: int = 0
    id_cultura: int = 0
    cultura: str = ""
    nome: str = ""
    inicio: str = ""
    fim: str = ""
    inicio_fmt: str = ""
    fim_fmt: str = ""
    meses: int = 0
    observacao: str = ""


def _meses_entre(inicio: str, fim: str) -> int:
    try:
        return (int(fim[:4]) - int(inicio[:4])) * 12 + int(fim[5:7]) - int(inicio[5:7]) + 1
    except (ValueError, IndexError):
        return 0


def _ano_agricola_atual(mes_inicio: int) -> int:
    hoje = date.today()
    return hoje.year if hoje.month >= mes_inicio else hoje.year - 1


def _safra_em_uso(session, id_safra: int) -> bool:
    return bool(
        session.exec(select(Lote).where(Lote.id_safra == id_safra)).first()
        or session.exec(select(Producao).where(Producao.id_safra == id_safra)).first()
    )


def _motivo_conflito(nome: str, inicio: str, fim: str, existentes) -> str:
    """Explica por que uma safra não pode ser criada, ou "" se não há conflito."""
    for e in existentes:
        if e.nome == nome:
            return f'A safra "{nome}" já existe.'
    for e in existentes:
        if periodos_sobrepostos(inicio, fim, e.inicio, e.fim):
            return (
                f'A safra "{nome}" ({fmt_mes(inicio)} a {fmt_mes(fim)}) se sobrepõe à safra '
                f'"{e.nome}" ({fmt_mes(e.inicio)} a {fmt_mes(e.fim)}). '
                f'Ajuste as datas de "{e.nome}" se necessário.'
            )
    return ""


class CulturasState(AuthState):
    culturas: List[CulturaRecord] = []
    safras: List[SafraRecord] = []
    opcoes_unidade: List[str] = []
    filtro_cultura: str = TODAS
    page_error: str = ""
    page_info: str = ""

    # ── Formulário de cultura
    c_dialog_open: bool = False
    c_editing_id: int = 0
    c_nome: str = ""
    c_safras_por_ano: str = "1"
    c_mes_inicio: str = MESES[0]
    c_unidade: str = ""
    c_observacao: str = ""
    c_error: str = ""

    # ── Formulário de safra (edição ou inclusão manual)
    s_dialog_open: bool = False
    s_editing_id: int = 0
    s_cultura: str = ""
    s_nome: str = ""
    s_inicio: str = ""
    s_fim: str = ""
    s_observacao: str = ""
    s_error: str = ""

    # ── Geração automática
    g_dialog_open: bool = False
    g_cultura: str = ""
    g_ano: str = ""
    g_error: str = ""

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
            culturas = session.exec(select(Cultura).order_by(Cultura.nome)).all()
            safras = session.exec(select(Safra)).all()
            lavouras = session.exec(select(Lavoura)).all()
            unidades = session.exec(
                select(ClassificacaoOpcoes).where(ClassificacaoOpcoes.campo == "unidade_producao")
            ).all()
        self.opcoes_unidade = sorted(u.valor for u in unidades)

        self.culturas = [
            CulturaRecord(
                id=c.id_cultura or 0,
                nome=c.nome,
                safras_por_ano=c.safras_por_ano,
                mes_inicio=c.mes_inicio,
                mes_inicio_nome=MESES[c.mes_inicio - 1] if 1 <= c.mes_inicio <= 12 else "",
                unidade=c.unidade,
                observacao=c.observacao,
                num_lavouras=sum(1 for l in lavouras if l.id_cultura == c.id_cultura),
                num_safras=sum(1 for s in safras if s.id_cultura == c.id_cultura),
            )
            for c in culturas
        ]

        filtradas = [
            s for s in safras if self.filtro_cultura == TODAS or s.cultura == self.filtro_cultura
        ]
        filtradas.sort(key=lambda s: s.inicio, reverse=True)
        filtradas.sort(key=lambda s: s.cultura)
        self.safras = [
            SafraRecord(
                id=s.id_safra or 0,
                id_cultura=s.id_cultura or 0,
                cultura=s.cultura,
                nome=s.nome,
                inicio=s.inicio,
                fim=s.fim,
                inicio_fmt=fmt_mes(s.inicio),
                fim_fmt=fmt_mes(s.fim),
                meses=_meses_entre(s.inicio, s.fim),
                observacao=s.observacao,
            )
            for s in filtradas
        ]

    @rx.var
    def nomes_culturas(self) -> List[str]:
        return [c.nome for c in self.culturas]

    @rx.var
    def filtro_opcoes(self) -> List[str]:
        return [TODAS, *[c.nome for c in self.culturas]]

    def _cultura_por_nome(self, nome: str):
        return next((c for c in self.culturas if c.nome == nome), None)

    def set_filtro_cultura(self, v: str):
        self.filtro_cultura = v
        self._load()

    # ══ Cultura ════════════════════════════════════════════════════════════════

    def c_open_new(self):
        self.c_editing_id = 0
        self.c_nome = ""
        self.c_safras_por_ano = "1"
        self.c_mes_inicio = MESES[0]
        self.c_unidade = self.opcoes_unidade[0] if self.opcoes_unidade else ""
        self.c_observacao = ""
        self.c_error = ""
        self.c_dialog_open = True

    def c_open_edit(self, rec: CulturaRecord):
        self.c_editing_id = rec.id
        self.c_nome = rec.nome
        self.c_safras_por_ano = str(rec.safras_por_ano)
        self.c_mes_inicio = rec.mes_inicio_nome or MESES[0]
        self.c_unidade = rec.unidade
        self.c_observacao = rec.observacao
        self.c_error = ""
        self.c_dialog_open = True

    def c_save(self):
        nome = self.c_nome.strip()
        if not nome:
            self.c_error = "O nome da cultura é obrigatório."
            return
        n = self.c_safras_por_ano.strip()
        if not n.isdigit() or not 1 <= int(n) <= 12:
            self.c_error = "Safras por ano deve ser um número entre 1 e 12."
            return
        mes = MESES.index(self.c_mes_inicio) + 1 if self.c_mes_inicio in MESES else 1

        with rx.session() as session:
            duplicado = session.exec(
                select(Cultura).where(Cultura.nome == nome, Cultura.id_cultura != self.c_editing_id)
            ).first()
            if duplicado:
                self.c_error = f'Já existe uma cultura chamada "{nome}".'
                return
            if self.c_editing_id:
                cult = session.get(Cultura, self.c_editing_id)
                if not cult:
                    return
                nome_antigo = cult.nome
            else:
                cult = Cultura()
                nome_antigo = ""
            cult.nome = nome
            cult.safras_por_ano = int(n)
            cult.mes_inicio = mes
            cult.unidade = self.c_unidade
            cult.observacao = self.c_observacao.strip()
            session.add(cult)
            # Renomear a cultura atualiza o nome gravado nas lavouras e safras vinculadas
            if self.c_editing_id and nome_antigo != nome:
                for model in (Lavoura, Safra):
                    for reg in session.exec(select(model).where(model.id_cultura == self.c_editing_id)).all():
                        reg.cultura = nome
                        session.add(reg)
                if self.filtro_cultura == nome_antigo:
                    self.filtro_cultura = nome
            session.commit()
        self.c_error = ""
        self.c_dialog_open = False
        self._load()

    def c_delete(self, rec_id: int):
        with rx.session() as session:
            em_uso = (
                session.exec(select(Lavoura).where(Lavoura.id_cultura == rec_id)).first()
                or session.exec(select(Safra).where(Safra.id_cultura == rec_id)).first()
            )
            if em_uso:
                self.page_error = (
                    "Esta cultura possui lavouras ou safras vinculadas e não pode ser excluída."
                )
                self.page_info = ""
                return
            cult = session.get(Cultura, rec_id)
            if cult:
                session.delete(cult)
                session.commit()
        self.page_error = ""
        self._load()

    def set_c_dialog_open(self, v: bool): self.c_dialog_open = v
    def set_c_nome(self, v: str): self.c_nome = v
    def set_c_safras_por_ano(self, v: str): self.c_safras_por_ano = v
    def set_c_mes_inicio(self, v: str): self.c_mes_inicio = v
    def set_c_unidade(self, v: str): self.c_unidade = v
    def set_c_observacao(self, v: str): self.c_observacao = v

    # ══ Safra (edição / inclusão manual) ═══════════════════════════════════════

    def s_open_new(self):
        self.s_editing_id = 0
        self.s_cultura = (
            self.filtro_cultura if self.filtro_cultura != TODAS
            else (self.culturas[0].nome if self.culturas else "")
        )
        self.s_nome = ""
        self.s_inicio = ""
        self.s_fim = ""
        self.s_observacao = ""
        self.s_error = ""
        self.s_dialog_open = True

    def s_open_edit(self, rec: SafraRecord):
        self.s_editing_id = rec.id
        self.s_cultura = rec.cultura
        self.s_nome = rec.nome
        self.s_inicio = rec.inicio
        self.s_fim = rec.fim
        self.s_observacao = rec.observacao
        self.s_error = ""
        self.s_dialog_open = True

    def s_save(self):
        cult = self._cultura_por_nome(self.s_cultura)
        if not cult:
            self.s_error = "Selecione a cultura."
            return
        nome = self.s_nome.strip()
        if not nome:
            self.s_error = "O nome da safra é obrigatório (ex: 2025/26)."
            return
        if not periodo_valido(self.s_inicio, self.s_fim):
            self.s_error = "Informe o mês de início e o mês de fim (o fim não pode ser antes do início)."
            return

        with rx.session() as session:
            outras = session.exec(
                select(Safra).where(Safra.id_cultura == cult.id, Safra.id_safra != self.s_editing_id)
            ).all()
            for o in outras:
                if o.nome == nome:
                    self.s_error = f'A cultura {cult.nome} já tem uma safra "{nome}".'
                    return
                if periodos_sobrepostos(self.s_inicio, self.s_fim, o.inicio, o.fim):
                    self.s_error = (
                        f'O período se sobrepõe à safra "{o.nome}" '
                        f"({fmt_mes(o.inicio)} a {fmt_mes(o.fim)})."
                    )
                    return
            if self.s_editing_id:
                saf = session.get(Safra, self.s_editing_id)
                if not saf:
                    return
                if saf.id_cultura != cult.id and _safra_em_uso(session, self.s_editing_id):
                    self.s_error = (
                        "Esta safra já tem lotes ou produções lançados e a cultura não pode ser alterada."
                    )
                    return
            else:
                saf = Safra()
            saf.id_cultura = cult.id
            saf.cultura = cult.nome
            saf.nome = nome
            saf.inicio = self.s_inicio
            saf.fim = self.s_fim
            saf.observacao = self.s_observacao.strip()
            session.add(saf)
            session.commit()
        self.s_error = ""
        self.s_dialog_open = False
        self._load()

    def s_delete(self, rec_id: int):
        # TODO etapa 3: bloquear também quando houver custos vinculados à safra.
        with rx.session() as session:
            if _safra_em_uso(session, rec_id):
                self.page_error = (
                    "Esta safra possui lotes ou produções lançados e não pode ser excluída."
                )
                self.page_info = ""
                return
            saf = session.get(Safra, rec_id)
            if saf:
                session.delete(saf)
                session.commit()
        self.page_error = ""
        self._load()

    def set_s_dialog_open(self, v: bool): self.s_dialog_open = v
    def set_s_cultura(self, v: str): self.s_cultura = v
    def set_s_nome(self, v: str): self.s_nome = v
    def set_s_inicio(self, v: str): self.s_inicio = v
    def set_s_fim(self, v: str): self.s_fim = v
    def set_s_observacao(self, v: str): self.s_observacao = v

    # ══ Geração automática ═════════════════════════════════════════════════════

    def g_open(self):
        nome = (
            self.filtro_cultura if self.filtro_cultura != TODAS
            else (self.culturas[0].nome if self.culturas else "")
        )
        self._g_set_cultura(nome)
        self.g_error = ""
        self.g_dialog_open = True

    def _g_set_cultura(self, nome: str):
        self.g_cultura = nome
        cult = self._cultura_por_nome(nome)
        self.g_ano = str(_ano_agricola_atual(cult.mes_inicio)) if cult else str(date.today().year)

    def set_g_cultura(self, v: str):
        self._g_set_cultura(v)

    def set_g_ano(self, v: str): self.g_ano = v
    def set_g_dialog_open(self, v: bool): self.g_dialog_open = v

    @rx.var
    def g_preview(self) -> List[str]:
        cult = next((c for c in self.culturas if c.nome == self.g_cultura), None)
        ano = self.g_ano.strip()
        if not cult or not (ano.isdigit() and len(ano) == 4):
            return []
        return [
            f"{p.nome}: {fmt_mes(p.inicio)} a {fmt_mes(p.fim)}"
            for p in gerar_periodos(int(ano), cult.mes_inicio, cult.safras_por_ano)
        ]

    def g_gerar(self):
        cult = self._cultura_por_nome(self.g_cultura)
        if not cult:
            self.g_error = "Selecione a cultura."
            return
        ano = self.g_ano.strip()
        if not (ano.isdigit() and len(ano) == 4):
            self.g_error = "Informe o ano de início do ciclo com 4 dígitos (ex: 2025)."
            return

        criadas: List[str] = []
        ignoradas: List[str] = []
        with rx.session() as session:
            existentes = session.exec(select(Safra).where(Safra.id_cultura == cult.id)).all()
            for p in gerar_periodos(int(ano), cult.mes_inicio, cult.safras_por_ano):
                motivo = _motivo_conflito(p.nome, p.inicio, p.fim, existentes)
                if motivo:
                    ignoradas.append(motivo)
                    continue
                nova = Safra(id_cultura=cult.id, cultura=cult.nome, nome=p.nome,
                             inicio=p.inicio, fim=p.fim)
                session.add(nova)
                existentes.append(nova)
                criadas.append(p.nome)
            session.commit()

        if not criadas:
            self.g_error = "Nenhuma safra criada. " + " ".join(ignoradas)
            return
        msg = f"{cult.nome}: safra(s) criada(s): {', '.join(criadas)}."
        if ignoradas:
            msg += " Não criada(s): " + " ".join(ignoradas)
        self.page_info = msg
        self.page_error = ""
        self.g_error = ""
        self.g_dialog_open = False
        self.filtro_cultura = cult.nome
        self._load()


# ── UI ─────────────────────────────────────────────────────────────────────────

def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _erro(msg: rx.Var) -> rx.Component:
    return rx.cond(
        msg != "",
        rx.callout(msg, icon="triangle-alert", color_scheme="red", variant="soft", width="100%"),
        rx.box(),
    )


def _botoes(on_cancel, on_ok, label_ok: str = "Salvar") -> rx.Component:
    return rx.hstack(
        rx.spacer(),
        rx.button("Cancelar", variant="soft", color_scheme="gray", on_click=on_cancel),
        rx.button(label_ok, color_scheme="blue", on_click=on_ok),
        spacing="2", margin_top="1em",
    )


def _acoes(on_edit, on_delete, titulo_exclusao: str, item) -> rx.Component:
    return rx.hstack(
        rx.icon_button(rx.icon("pencil", size=14), variant="ghost", color_scheme="blue",
                       size="1", on_click=on_edit),
        botao_excluir(on_delete, titulo_exclusao, item),
        spacing="1",
    )


def _cultura_dialog() -> rx.Component:
    S = CulturasState
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title(rx.cond(S.c_editing_id > 0, "Editar Cultura", "Nova Cultura")),
            rx.vstack(
                _erro(S.c_error),
                _form_field("Nome *", rx.input(placeholder="Ex: Pimenta-do-reino", value=S.c_nome,
                                               on_change=S.set_c_nome, width="100%")),
                rx.grid(
                    _form_field("Safras por ano *",
                                rx.input(placeholder="1", value=S.c_safras_por_ano,
                                         on_change=S.set_c_safras_por_ano, width="100%")),
                    _form_field("Início do ciclo *",
                                rx.select(MESES, value=S.c_mes_inicio,
                                          on_change=S.set_c_mes_inicio, width="100%")),
                    _form_field("Unidade de produção",
                                rx.select(S.opcoes_unidade, value=S.c_unidade,
                                          on_change=S.set_c_unidade, width="100%")),
                    columns="3", spacing="3", width="100%",
                ),
                rx.text(
                    "Início do ciclo: mês em que começa a primeira safra do ano agrícola "
                    "(ex: café pós-colheita = Julho). Se for Janeiro, as safras recebem o nome do "
                    "ano (2026); caso contrário, o formato do mercado (2025/26). Alterar estes "
                    "valores não modifica as safras já criadas.",
                    size="1", color="#64748b",
                ),
                _form_field("Observação", rx.input(value=S.c_observacao,
                                                   on_change=S.set_c_observacao, width="100%")),
                spacing="3", width="100%",
            ),
            _botoes(S.set_c_dialog_open(False), S.c_save),
            max_width="620px",
        ),
        open=S.c_dialog_open,
        on_open_change=S.set_c_dialog_open,
    )


def _safra_dialog() -> rx.Component:
    S = CulturasState
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title(rx.cond(S.s_editing_id > 0, "Editar Safra", "Nova Safra (manual)")),
            rx.vstack(
                _erro(S.s_error),
                rx.grid(
                    _form_field("Cultura *", rx.select(S.nomes_culturas, value=S.s_cultura,
                                                       on_change=S.set_s_cultura, width="100%")),
                    _form_field("Nome *", rx.input(placeholder="Ex: 2025/26 ou 2026-1",
                                                   value=S.s_nome, on_change=S.set_s_nome,
                                                   width="100%")),
                    columns="2", spacing="3", width="100%",
                ),
                rx.grid(
                    _form_field("Mês de início *", rx.input(type="month", value=S.s_inicio,
                                                            on_change=S.set_s_inicio, width="100%")),
                    _form_field("Mês de fim *", rx.input(type="month", value=S.s_fim,
                                                         on_change=S.set_s_fim, width="100%")),
                    columns="2", spacing="3", width="100%",
                ),
                _form_field("Observação", rx.input(value=S.s_observacao,
                                                   on_change=S.set_s_observacao, width="100%")),
                spacing="3", width="100%",
            ),
            _botoes(S.set_s_dialog_open(False), S.s_save),
            max_width="560px",
        ),
        open=S.s_dialog_open,
        on_open_change=S.set_s_dialog_open,
    )


def _gerar_dialog() -> rx.Component:
    S = CulturasState
    return rx.dialog.root(
        rx.dialog.content(
            rx.dialog.title("Gerar Safras"),
            rx.vstack(
                _erro(S.g_error),
                rx.grid(
                    _form_field("Cultura", rx.select(S.nomes_culturas, value=S.g_cultura,
                                                     on_change=S.set_g_cultura, width="100%")),
                    _form_field("Ano de início do ciclo", rx.input(placeholder="Ex: 2025",
                                                                   value=S.g_ano,
                                                                   on_change=S.set_g_ano,
                                                                   max_length=4, width="100%")),
                    columns="2", spacing="3", width="100%",
                ),
                rx.box(
                    rx.text("Safras que serão criadas:", size="1", font_weight="500",
                            color="#1e293b", margin_bottom="4px"),
                    rx.cond(
                        S.g_preview.length() > 0,
                        rx.vstack(
                            rx.foreach(S.g_preview, lambda t: rx.text(t, size="2")),
                            spacing="1",
                        ),
                        rx.text("Selecione a cultura e informe o ano.", size="2", color="#94a3b8"),
                    ),
                    padding="0.75em", border_radius="6px", background="#f1f5f9", width="100%",
                ),
                rx.text("As datas podem ser ajustadas depois, editando cada safra.",
                        size="1", color="#64748b"),
                spacing="3", width="100%",
            ),
            _botoes(S.set_g_dialog_open(False), S.g_gerar, "Gerar"),
            max_width="520px",
        ),
        open=S.g_dialog_open,
        on_open_change=S.set_g_dialog_open,
    )


def _cultura_row(rec: CulturaRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(rec.nome, size="2", font_weight="500")),
        rx.table.cell(rx.text(rec.safras_por_ano.to_string(), size="2"), text_align="center"),
        rx.table.cell(rx.text(rec.mes_inicio_nome, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.unidade, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.num_lavouras.to_string(), size="2"), text_align="center"),
        rx.table.cell(rx.text(rec.num_safras.to_string(), size="2"), text_align="center"),
        rx.table.cell(rx.text(rec.observacao, size="2", color="#475569")),
        rx.table.cell(_acoes(lambda: CulturasState.c_open_edit(rec),
                             lambda: CulturasState.c_delete(rec.id),
                             "Excluir cultura", rec.nome)),
    )


def _safra_row(rec: SafraRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(rec.cultura, size="2", color="#475569")),
        rx.table.cell(rx.badge(rec.nome, variant="soft", size="2", color_scheme="green")),
        rx.table.cell(rx.text(rec.inicio_fmt, size="2", white_space="nowrap")),
        rx.table.cell(rx.text(rec.fim_fmt, size="2", white_space="nowrap")),
        rx.table.cell(rx.text(rec.meses.to_string(), size="2"), text_align="center"),
        rx.table.cell(rx.text(rec.observacao, size="2", color="#475569")),
        rx.table.cell(_acoes(lambda: CulturasState.s_open_edit(rec),
                             lambda: CulturasState.s_delete(rec.id),
                             "Excluir safra", rec.cultura + " — safra " + rec.nome)),
    )


def _header(*titulos) -> rx.Component:
    return rx.table.header(
        rx.table.row(*[rx.table.column_header_cell(t, color="#334155") for t in titulos])
    )


def culturas_page() -> rx.Component:
    S = CulturasState
    return page_layout(
        rx.vstack(
            _cultura_dialog(),
            _safra_dialog(),
            _gerar_dialog(),
            _erro(S.page_error),
            rx.cond(
                S.page_info != "",
                rx.callout(S.page_info, icon="circle-check", color_scheme="green",
                           variant="soft", width="100%"),
                rx.box(),
            ),
            # ── Culturas
            rx.hstack(
                rx.heading("Culturas", size="4", color="#1e293b"),
                rx.spacer(),
                rx.button(rx.icon("plus", size=16), "Nova Cultura",
                          on_click=S.c_open_new, color_scheme="blue"),
                width="100%", align="center",
            ),
            rx.card(
                rx.table.root(
                    _header("Nome", "Safras/ano", "Início do ciclo", "Unidade",
                            "Lavouras", "Safras", "Observação", ""),
                    rx.table.body(rx.foreach(S.culturas, _cultura_row)),
                    width="100%",
                ),
                width="100%", background="white", overflow_x="auto",
            ),
            # ── Safras
            rx.hstack(
                rx.heading("Safras", size="4", color="#1e293b"),
                rx.spacer(),
                rx.select(S.filtro_opcoes, value=S.filtro_cultura,
                          on_change=S.set_filtro_cultura, size="2"),
                rx.button(rx.icon("plus", size=14), "Safra manual", on_click=S.s_open_new,
                          variant="soft", color_scheme="gray", size="2"),
                rx.button(rx.icon("wand-sparkles", size=16), "Gerar Safras",
                          on_click=S.g_open, color_scheme="blue"),
                width="100%", align="center", spacing="2", margin_top="1em",
            ),
            rx.card(
                rx.cond(
                    S.safras.length() > 0,
                    rx.table.root(
                        _header("Cultura", "Safra", "Início", "Fim", "Meses", "Observação", ""),
                        rx.table.body(rx.foreach(S.safras, _safra_row)),
                        width="100%",
                    ),
                    rx.text('Nenhuma safra cadastrada. Use "Gerar Safras" para criar a partir '
                            "das regras da cultura.", size="2", color="#94a3b8", padding="1em"),
                ),
                width="100%", background="white", overflow_x="auto",
            ),
            spacing="3", width="100%",
        ),
        title="Culturas e Safras",
    )
