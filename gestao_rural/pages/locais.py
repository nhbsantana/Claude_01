from typing import List

from pydantic import BaseModel
from sqlmodel import select
import reflex as rx

from gestao_rural.auth import AuthState
from gestao_rural.models import LocalEstoque, Lote, Producao, Transferencia, Venda
from gestao_rural.components.layout import page_layout
from gestao_rural.components.confirmar import botao_excluir

TIPOS_LOCAL = ["Próprio", "Terceiro", "Secador"]  # Secador = estoque temporário pós-colheita


class LocalRecord(BaseModel):
    id: int = 0
    nome: str = ""
    tipo: str = ""
    empresa: str = ""
    cnpj: str = ""
    telefone: str = ""
    email: str = ""
    endereco: str = ""
    contatos: str = ""
    observacao: str = ""


class LocaisState(AuthState):
    registros: List[LocalRecord] = []
    dialog_open: bool = False
    editing_id: int = 0
    f_nome: str = ""
    f_tipo: str = "Próprio"
    f_empresa: str = ""
    f_cnpj: str = ""
    f_telefone: str = ""
    f_email: str = ""
    f_endereco: str = ""
    f_contatos: str = ""
    f_observacao: str = ""
    f_error: str = ""
    page_error: str = ""
    show_all: bool = False

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        self.page_error = ""
        self._load_registros()

    def _load_registros(self):
        with rx.session() as session:
            rows = session.exec(select(LocalEstoque).order_by(LocalEstoque.nome)).all()
            self.registros = [
                LocalRecord(
                    id=r.id_local or 0,
                    nome=r.nome,
                    tipo=r.tipo,
                    empresa=r.empresa,
                    cnpj=r.cnpj,
                    telefone=r.telefone,
                    email=r.email,
                    endereco=r.endereco,
                    contatos=r.contatos,
                    observacao=r.observacao,
                )
                for r in rows
            ]

    def open_new(self):
        self.editing_id = 0
        self.f_nome = ""
        self.f_tipo = "Próprio"
        self.f_empresa = ""
        self.f_cnpj = ""
        self.f_telefone = ""
        self.f_email = ""
        self.f_endereco = ""
        self.f_contatos = ""
        self.f_observacao = ""
        self.f_error = ""
        self.dialog_open = True

    def open_edit(self, rec: LocalRecord):
        self.editing_id = rec.id
        self.f_nome = rec.nome
        self.f_tipo = rec.tipo or "Próprio"
        self.f_empresa = rec.empresa
        self.f_cnpj = rec.cnpj
        self.f_telefone = rec.telefone
        self.f_email = rec.email
        self.f_endereco = rec.endereco
        self.f_contatos = rec.contatos
        self.f_observacao = rec.observacao
        self.f_error = ""
        self.dialog_open = True

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def save(self):
        nome = self.f_nome.strip()
        if not nome:
            self.f_error = "O nome do local é obrigatório."
            return
        with rx.session() as session:
            duplicado = session.exec(
                select(LocalEstoque).where(LocalEstoque.nome == nome, LocalEstoque.id_local != self.editing_id)
            ).first()
            if duplicado:
                self.f_error = f'Já existe um local chamado "{nome}".'
                return
            if self.editing_id:
                loc = session.get(LocalEstoque, self.editing_id)
                if not loc:
                    return
                nome_antigo = loc.nome
            else:
                loc = LocalEstoque()
                nome_antigo = ""
            loc.nome = nome
            loc.tipo = self.f_tipo
            loc.empresa = self.f_empresa.strip()
            loc.cnpj = self.f_cnpj.strip()
            loc.telefone = self.f_telefone.strip()
            loc.email = self.f_email.strip()
            loc.endereco = self.f_endereco.strip()
            loc.contatos = self.f_contatos.strip()
            loc.observacao = self.f_observacao.strip()
            session.add(loc)
            # Renomear o local atualiza o nome gravado nas movimentações vinculadas
            if self.editing_id and nome_antigo != nome:
                for model in (Producao, Venda):
                    for mov in session.exec(select(model).where(model.id_local == self.editing_id)).all():
                        mov.local_estoque = nome
                        session.add(mov)
                for t in session.exec(select(Transferencia).where(Transferencia.id_origem == self.editing_id)).all():
                    t.origem = nome
                    session.add(t)
                for t in session.exec(select(Transferencia).where(Transferencia.id_destino == self.editing_id)).all():
                    t.destino = nome
                    session.add(t)
                for l in session.exec(select(Lote).where(Lote.id_secador == self.editing_id)).all():
                    l.prestador = nome
                    session.add(l)
            session.commit()
        self.f_error = ""
        self.dialog_open = False
        self._load_registros()

    def delete(self, rec_id: int):
        with rx.session() as session:
            em_uso = (
                session.exec(select(Producao).where(Producao.id_local == rec_id)).first()
                or session.exec(select(Venda).where(Venda.id_local == rec_id)).first()
                or session.exec(select(Transferencia).where(
                    (Transferencia.id_origem == rec_id) | (Transferencia.id_destino == rec_id))).first()
                or session.exec(select(Lote).where(Lote.id_secador == rec_id)).first()
            )
            if em_uso:
                self.page_error = (
                    "Este local possui entradas, vendas, transferências ou lotes de colheita "
                    "vinculados e não pode ser excluído."
                )
                return
            loc = session.get(LocalEstoque, rec_id)
            if loc:
                session.delete(loc)
                session.commit()
        self.page_error = ""
        self._load_registros()

    def set_f_nome(self, v: str): self.f_nome = v
    def set_f_tipo(self, v: str): self.f_tipo = v
    def set_f_empresa(self, v: str): self.f_empresa = v
    def set_f_cnpj(self, v: str): self.f_cnpj = v
    def set_f_telefone(self, v: str): self.f_telefone = v
    def set_f_email(self, v: str): self.f_email = v
    def set_f_endereco(self, v: str): self.f_endereco = v
    def set_f_contatos(self, v: str): self.f_contatos = v
    def set_f_observacao(self, v: str): self.f_observacao = v

    def toggle_show_all(self):
        self.show_all = not self.show_all


def _form_field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#1e293b", margin_bottom="4px"),
        component,
        width="100%",
    )


def _local_form() -> rx.Component:
    S = LocaisState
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
                rx.input(placeholder="Ex: Armazém Cooxupé, Galpão 1",
                         value=S.f_nome, on_change=S.set_f_nome, width="100%"),
            ),
            _form_field(
                "Tipo",
                rx.select(TIPOS_LOCAL, value=S.f_tipo, on_change=S.set_f_tipo, width="100%"),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Empresa / Responsável",
                rx.input(placeholder="Ex: Cooxupé", value=S.f_empresa,
                         on_change=S.set_f_empresa, width="100%"),
            ),
            _form_field(
                "CNPJ",
                rx.input(placeholder="00.000.000/0000-00", value=S.f_cnpj,
                         on_change=S.set_f_cnpj, width="100%"),
            ),
            columns="2", spacing="3", width="100%",
        ),
        rx.grid(
            _form_field(
                "Telefone",
                rx.input(placeholder="(00) 0000-0000", value=S.f_telefone,
                         on_change=S.set_f_telefone, width="100%"),
            ),
            _form_field(
                "E-mail",
                rx.input(placeholder="contato@empresa.com.br", value=S.f_email,
                         on_change=S.set_f_email, width="100%"),
            ),
            columns="2", spacing="3", width="100%",
        ),
        _form_field(
            "Cidade / Endereço",
            rx.input(placeholder="Ex: Guaxupé - MG, Rod. BR-491 km 10", value=S.f_endereco,
                     on_change=S.set_f_endereco, width="100%"),
        ),
        _form_field(
            "Contatos",
            rx.text_area(
                placeholder="Nomes e telefones dos responsáveis pelas movimentações.\n"
                            "Ex: João (balança) - (35) 99999-0000",
                value=S.f_contatos, on_change=S.set_f_contatos, width="100%", rows="3",
            ),
        ),
        _form_field(
            "Observação",
            rx.input(placeholder="Observações...", value=S.f_observacao,
                     on_change=S.set_f_observacao, width="100%"),
        ),
        spacing="3", width="100%",
    )


def _table_row(rec: LocalRecord) -> rx.Component:
    _hidden = rx.cond(LocaisState.show_all, "table-cell", "none")
    return rx.table.row(
        rx.table.cell(rx.text(rec.id.to_string(), size="1", color="#94a3b8"), display=_hidden),
        rx.table.cell(rx.text(rec.nome, size="2", font_weight="500")),
        rx.table.cell(
            rx.badge(rec.tipo, variant="soft", size="1",
                     color_scheme=rx.match(rec.tipo, ("Próprio", "green"), ("Secador", "amber"), "blue"))
        ),
        rx.table.cell(rx.text(rec.empresa, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.endereco, size="2", color="#475569")),
        rx.table.cell(rx.text(rec.telefone, size="2", white_space="nowrap")),
        rx.table.cell(rx.text(rec.cnpj, size="2", white_space="nowrap"), display=_hidden),
        rx.table.cell(rx.text(rec.email, size="2"), display=_hidden),
        rx.table.cell(rx.text(rec.contatos, size="2", color="#475569", white_space="pre-line"),
                      display=_hidden),
        rx.table.cell(rx.text(rec.observacao, size="2", color="#475569"), display=_hidden),
        rx.table.cell(
            rx.hstack(
                rx.icon_button(
                    rx.icon("pencil", size=14),
                    variant="ghost", color_scheme="blue", size="1",
                    on_click=lambda: LocaisState.open_edit(rec),
                ),
                botao_excluir(lambda: LocaisState.delete(rec.id), "Excluir local de estoque", rec.nome),
                spacing="1",
            )
        ),
    )


def locais_page() -> rx.Component:
    S = LocaisState
    _hidden = rx.cond(S.show_all, "table-cell", "none")
    return page_layout(
        rx.vstack(
            rx.dialog.root(
                rx.dialog.content(
                    rx.dialog.title(rx.cond(S.editing_id > 0, "Editar Local", "Novo Local de Estoque")),
                    _local_form(),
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
            rx.hstack(
                rx.spacer(),
                rx.button(
                    rx.cond(S.show_all, rx.icon("eye-off", size=14), rx.icon("eye", size=14)),
                    rx.cond(S.show_all, "Visão Resumida", "Visão Completa"),
                    on_click=S.toggle_show_all,
                    variant="soft", color_scheme="gray", size="2",
                ),
                rx.button(rx.icon("plus", size=16), "Novo Local",
                          on_click=S.open_new, color_scheme="blue"),
                width="100%", margin_bottom="0.5em", spacing="2",
            ),
            rx.card(
                rx.table.root(
                    rx.table.header(
                        rx.table.row(
                            rx.table.column_header_cell("ID", color="#334155", display=_hidden),
                            rx.table.column_header_cell("Nome", color="#334155"),
                            rx.table.column_header_cell("Tipo", color="#334155"),
                            rx.table.column_header_cell("Empresa", color="#334155"),
                            rx.table.column_header_cell("Cidade / Endereço", color="#334155"),
                            rx.table.column_header_cell("Telefone", color="#334155"),
                            rx.table.column_header_cell("CNPJ", color="#334155", display=_hidden),
                            rx.table.column_header_cell("E-mail", color="#334155", display=_hidden),
                            rx.table.column_header_cell("Contatos", color="#334155", display=_hidden),
                            rx.table.column_header_cell("Observação", color="#334155", display=_hidden),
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
        title="Locais de Estoque",
    )
