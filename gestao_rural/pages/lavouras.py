from typing import List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import ChaveRateio, ClassificacaoOpcoes, Cultura, ItemNota, Lavoura, Lote
from gestao_rural.components.layout import page_layout
from gestao_rural.components.confirmar import botao_excluir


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


def _parse_inteiro(s: str) -> int:
    """Converte "12.500" ou "12500" em int. Retorna -1 se inválido."""
    s = (s or "").strip().replace(".", "").replace(" ", "")
    if not s:
        return 0
    return int(s) if s.isdigit() else -1


def _lavoura_em_lote(session, id_lavoura: int) -> bool:
    return any(
        any(item.get("id_lavoura") == id_lavoura for item in (lote.itens or []))
        for lote in session.exec(select(Lote)).all()
    )


def _lavoura_em_custos(session, id_lavoura: int) -> bool:
    """Lavoura usada em alguma chave de rateio ou no snapshot de rateio de itens de notas."""
    def _contem(rateio) -> bool:
        return any(r.get("id_lavoura") == id_lavoura for r in (rateio or []))
    if any(_contem(c.rateio) for c in session.exec(select(ChaveRateio)).all()):
        return True
    return any(_contem(r) for r in session.exec(select(ItemNota.rateio)).all())


class LavouraRecord(BaseModel):
    id: int = 0
    nome: str = ""
    cultura: str = ""
    area_ha: float = 0.0
    area_fmt: str = ""
    num_plantas: int = 0
    plantas_fmt: str = ""
    densidade_fmt: str = ""  # plantas por hectare
    metodo_irrigacao: str = ""
    ano_plantio: str = ""
    percentual: float = 100.0
    percentual_fmt: str = ""
    ativa: bool = True
    observacao: str = ""


# ── State ──────────────────────────────────────────────────────────────────────

class LavourasState(AuthState):
    registros: List[LavouraRecord] = []
    opcoes_cultura: List[str] = []
    opcoes_irrigacao: List[str] = []
    mostrar_inativas: bool = False

    total_area_fmt: str = "0"
    total_plantas_fmt: str = "0"
    total_lavouras: int = 0

    dialog_open: bool = False
    editing_id: int = 0
    f_nome: str = ""
    f_cultura: str = ""
    f_area: str = ""
    f_plantas: str = ""
    f_irrigacao: str = ""
    f_ano: str = ""
    f_pct: str = "100"
    f_ativa: bool = True
    f_observacao: str = ""
    f_error: str = ""
    page_error: str = ""

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        if self.role != "admin":
            return rx.redirect("/dashboard")
        self.page_error = ""
        self._load_opcoes()
        self._load_registros()

    def _load_opcoes(self):
        with rx.session() as session:
            culturas = session.exec(select(Cultura).order_by(Cultura.nome)).all()
            irrigacao = session.exec(
                select(ClassificacaoOpcoes).where(ClassificacaoOpcoes.campo == "metodo_irrigacao")
            ).all()
        self.opcoes_cultura = [c.nome for c in culturas]
        self.opcoes_irrigacao = sorted(o.valor for o in irrigacao)

    def _load_registros(self):
        with rx.session() as session:
            query = select(Lavoura).order_by(Lavoura.nome)
            if not self.mostrar_inativas:
                query = query.where(Lavoura.ativa == True)  # noqa: E712
            rows = session.exec(query).all()

        registros: List[LavouraRecord] = []
        for r in rows:
            densidade = r.num_plantas / r.area_ha if r.area_ha > 0 and r.num_plantas > 0 else 0.0
            registros.append(LavouraRecord(
                id=r.id_lavoura or 0,
                nome=r.nome,
                cultura=r.cultura,
                area_ha=r.area_ha,
                area_fmt=_fmt_num(r.area_ha),
                num_plantas=r.num_plantas,
                plantas_fmt=_fmt_num(r.num_plantas, 0) if r.num_plantas else "—",
                densidade_fmt=_fmt_num(densidade, 0) if densidade else "—",
                metodo_irrigacao=r.metodo_irrigacao,
                ano_plantio=r.ano_plantio,
                percentual=r.percentual_proprietario,
                percentual_fmt=f"{_fmt_num(r.percentual_proprietario)}%",
                ativa=r.ativa,
                observacao=r.observacao,
            ))
        self.registros = registros

        # Totais consideram apenas lavouras ativas, mesmo com as inativas visíveis
        ativas = [r for r in registros if r.ativa]
        self.total_lavouras = len(ativas)
        self.total_area_fmt = _fmt_num(sum(r.area_ha for r in ativas))
        self.total_plantas_fmt = _fmt_num(sum(r.num_plantas for r in ativas), 0)

    def toggle_mostrar_inativas(self):
        self.mostrar_inativas = not self.mostrar_inativas
        self._load_registros()

    def open_new(self):
        self.editing_id = 0
        self.f_nome = ""
        self.f_cultura = self.opcoes_cultura[0] if self.opcoes_cultura else ""
        self.f_area = ""
        self.f_plantas = ""
        self.f_irrigacao = self.opcoes_irrigacao[0] if self.opcoes_irrigacao else ""
        self.f_ano = ""
        self.f_pct = "100"
        self.f_ativa = True
        self.f_observacao = ""
        self.f_error = ""
        self.dialog_open = True

    def open_edit(self, rec: LavouraRecord):
        self.editing_id = rec.id
        self.f_nome = rec.nome
        self.f_cultura = rec.cultura
        self.f_area = _fmt_num(rec.area_ha)
        self.f_plantas = _fmt_num(rec.num_plantas, 0) if rec.num_plantas else ""
        self.f_irrigacao = rec.metodo_irrigacao
        self.f_ano = rec.ano_plantio
        self.f_pct = _fmt_num(rec.percentual)
        self.f_ativa = rec.ativa
        self.f_observacao = rec.observacao
        self.f_error = ""
        self.dialog_open = True

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def save(self):
        nome = self.f_nome.strip()
        if not nome:
            self.f_error = "O nome da lavoura é obrigatório."
            return
        if not self.f_cultura:
            self.f_error = "Selecione a cultura."
            return
        area = _parse_decimal(self.f_area)
        if area <= 0:
            self.f_error = "Informe a área em hectares (número maior que zero, ex: 12,5)."
            return
        plantas = _parse_inteiro(self.f_plantas)
        if plantas < 0:
            self.f_error = "Número de plantas inválido (use apenas números, ex: 25000)."
            return
        if not self.f_irrigacao:
            self.f_error = "Selecione o método de irrigação."
            return
        ano = self.f_ano.strip()
        if ano and not (ano.isdigit() and len(ano) == 4):
            self.f_error = "Ano de plantio inválido (use 4 dígitos, ex: 2018)."
            return
        pct = _parse_decimal(self.f_pct) if self.f_pct.strip() else 100.0
        if pct <= 0 or pct > 100:
            self.f_error = "O % do proprietário deve ser maior que 0 e no máximo 100 (sem meeiro = 100)."
            return

        with rx.session() as session:
            duplicado = session.exec(
                select(Lavoura).where(Lavoura.nome == nome, Lavoura.id_lavoura != self.editing_id)
            ).first()
            if duplicado:
                self.f_error = f'Já existe uma lavoura chamada "{nome}".'
                return
            cultura = session.exec(select(Cultura).where(Cultura.nome == self.f_cultura)).first()
            if not cultura:
                self.f_error = "Cultura não encontrada. Recarregue a página."
                return
            if self.editing_id:
                lav = session.get(Lavoura, self.editing_id)
                if not lav:
                    return
                # Os lotes guardam safras da cultura atual: trocar a cultura os deixaria inconsistentes
                if lav.id_cultura != cultura.id_cultura and _lavoura_em_lote(session, self.editing_id):
                    self.f_error = (
                        "Esta lavoura já está em lotes de colheita e a cultura não pode ser alterada. "
                        "Se houve troca de cultura, inative esta lavoura e cadastre uma nova."
                    )
                    return
            else:
                lav = Lavoura()
            lav.nome = nome
            lav.id_cultura = cultura.id_cultura
            lav.cultura = cultura.nome
            lav.area_ha = round(area, 4)
            lav.num_plantas = plantas
            lav.metodo_irrigacao = self.f_irrigacao
            lav.ano_plantio = ano
            lav.percentual_proprietario = round(pct, 2)
            lav.ativa = self.f_ativa
            lav.observacao = self.f_observacao.strip()
            session.add(lav)
            session.commit()

        self.f_error = ""
        self.dialog_open = False
        self._load_registros()

    def delete(self, rec_id: int):
        with rx.session() as session:
            if _lavoura_em_lote(session, rec_id):
                self.page_error = (
                    "Esta lavoura faz parte de lotes de colheita e não pode ser excluída. "
                    "Para retirá-la da lista, edite e desmarque \"Lavoura ativa\"."
                )
                return
            if _lavoura_em_custos(session, rec_id):
                self.page_error = (
                    "Esta lavoura está em chaves de rateio ou em custos já lançados e não pode "
                    "ser excluída. Para retirá-la da lista, edite e desmarque \"Lavoura ativa\"."
                )
                return
            lav = session.get(Lavoura, rec_id)
            if lav:
                session.delete(lav)
                session.commit()
        self.page_error = ""
        self._load_registros()

    def set_f_nome(self, v: str): self.f_nome = v
    def set_f_cultura(self, v: str): self.f_cultura = v
    def set_f_area(self, v: str): self.f_area = v
    def set_f_plantas(self, v: str): self.f_plantas = v
    def set_f_irrigacao(self, v: str): self.f_irrigacao = v
    def set_f_ano(self, v: str): self.f_ano = v
    def set_f_pct(self, v: str): self.f_pct = v
    def set_f_ativa(self, v: bool): self.f_ativa = v
    def set_f_observacao(self, v: str): self.f_observacao = v


# ── UI ─────────────────────────────────────────────────────────────────────────

def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _lavoura_form() -> rx.Component:
    S = LavourasState
    return rx.vstack(
        rx.cond(
            S.f_error != "",
            rx.callout(S.f_error, icon="triangle-alert",
                       color_scheme="red", variant="soft", width="100%"),
            rx.box(),
        ),
        rx.grid(
            _form_field(
                "Nome *",
                rx.input(placeholder="Ex: Lavoura 1, Talhão Baixada",
                         value=S.f_nome, on_change=S.set_f_nome, width="100%"),
            ),
            _form_field(
                "Cultura *",
                rx.select(S.opcoes_cultura, value=S.f_cultura,
                          on_change=S.set_f_cultura, width="100%"),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Área (ha) *",
                rx.input(placeholder="Ex: 12,5", value=S.f_area,
                         on_change=S.set_f_area, width="100%"),
            ),
            _form_field(
                "Número de plantas",
                rx.input(placeholder="Ex: 25000", value=S.f_plantas,
                         on_change=S.set_f_plantas, width="100%"),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Método de irrigação *",
                rx.select(S.opcoes_irrigacao, value=S.f_irrigacao,
                          on_change=S.set_f_irrigacao, width="100%"),
            ),
            _form_field(
                "Ano de plantio",
                rx.input(placeholder="Ex: 2018", value=S.f_ano,
                         on_change=S.set_f_ano, width="100%", max_length=4),
            ),
            columns="2", spacing="3", width="100%",
        ),
        _form_field(
            "% da produção do proprietário",
            rx.vstack(
                rx.input(placeholder="100", value=S.f_pct, on_change=S.set_f_pct, width="100%"),
                rx.text("100 = sem meeiro. Ex: 50 se a produção é dividida meio a meio. "
                        "Usado para sugerir a divisão nos lotes de colheita (lotes já lançados "
                        "não mudam).", size="1", color="#94a3b8"),
                spacing="1", width="100%",
            ),
        ),
        _form_field(
            "Observação",
            rx.input(placeholder="Ex: variedade, espaçamento, histórico de renovação...",
                     value=S.f_observacao, on_change=S.set_f_observacao, width="100%"),
        ),
        rx.hstack(
            rx.switch(checked=S.f_ativa, on_change=S.set_f_ativa),
            rx.text("Lavoura ativa", size="2"),
            rx.text("(inativas não aparecem nos totais)", size="1", color="#94a3b8"),
            spacing="2", align="center",
        ),
        spacing="3", width="100%",
    )


def _kpi(label: str, valor: rx.Var, sufixo: str, icon: str) -> rx.Component:
    return rx.card(
        rx.hstack(
            rx.icon(icon, size=20, color="#2563eb"),
            rx.vstack(
                rx.text(label, size="1", color="#64748b"),
                rx.hstack(
                    rx.text(valor, size="5", font_weight="700", color="#1e293b"),
                    rx.text(sufixo, size="2", color="#64748b"),
                    spacing="1", align="baseline",
                ),
                spacing="0",
            ),
            spacing="3", align="center",
        ),
        background="white", width="100%",
    )


def _table_row(rec: LavouraRecord) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(rec.nome, size="2", font_weight="500")),
        rx.table.cell(rx.text(rec.cultura, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.area_fmt, size="2", white_space="nowrap"), text_align="right"),
        rx.table.cell(rx.text(rec.plantas_fmt, size="2", white_space="nowrap"), text_align="right"),
        rx.table.cell(rx.text(rec.densidade_fmt, size="2", white_space="nowrap", color="#475569"),
                      text_align="right"),
        rx.table.cell(rx.badge(rec.metodo_irrigacao, variant="soft", size="1", color_scheme="blue")),
        rx.table.cell(rx.text(rec.ano_plantio, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.percentual_fmt, size="2", color="#475569"), text_align="right"),
        rx.table.cell(
            rx.badge(rx.cond(rec.ativa, "Ativa", "Inativa"), variant="soft", size="1",
                     color_scheme=rx.cond(rec.ativa, "green", "gray"))
        ),
        rx.table.cell(rx.text(rec.observacao, size="2", color="#475569")),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost", color_scheme="blue", size="1",
                    on_click=lambda: LavourasState.open_edit(rec),
                ),
                botao_excluir(lambda: LavourasState.delete(rec.id), "Excluir lavoura", rec.nome),
                spacing="1",
            )
        ),
    )


def lavouras_page() -> rx.Component:
    S = LavourasState
    return page_layout(
        rx.vstack(
            rx.dialog.root(
                rx.dialog.content(
                    rx.dialog.title(rx.cond(S.editing_id > 0, "Editar Lavoura", "Nova Lavoura")),
                    _lavoura_form(),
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
            rx.cond(
                S.page_error != "",
                rx.callout(S.page_error, icon="triangle-alert",
                           color_scheme="red", variant="soft", width="100%"),
                rx.box(),
            ),
            rx.grid(
                _kpi("Lavouras ativas", S.total_lavouras.to_string(), "", "sprout"),
                _kpi("Área total", S.total_area_fmt, "ha", "map"),
                _kpi("Total de plantas", S.total_plantas_fmt, "", "trees"),
                columns="3", spacing="3", width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.cond(S.mostrar_inativas, rx.icon("eye-off", size=14), rx.icon("eye", size=14)),
                    rx.cond(S.mostrar_inativas, "Ocultar inativas", "Mostrar inativas"),
                    on_click=S.toggle_mostrar_inativas,
                    variant="soft", color_scheme="gray", size="2",
                ),
                rx.button(rx.icon("plus", size=16), "Nova Lavoura",
                          on_click=S.open_new, color_scheme="blue"),
                width="100%", margin_bottom="0.5em", spacing="2",
            ),
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell("Nome", color="#334155"),
                            rx.table.column_header_cell("Cultura", color="#334155"),
                            rx.table.column_header_cell("Área (ha)", color="#334155", text_align="right"),
                            rx.table.column_header_cell("Plantas", color="#334155", text_align="right"),
                            rx.table.column_header_cell("Plantas/ha", color="#334155", text_align="right"),
                            rx.table.column_header_cell("Irrigação", color="#334155"),
                            rx.table.column_header_cell("Plantio", color="#334155"),
                            rx.table.column_header_cell("% Propr.", color="#334155", text_align="right"),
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
        title="Lavouras",
    )
