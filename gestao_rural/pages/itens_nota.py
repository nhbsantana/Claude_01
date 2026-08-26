from typing import List
from sqlmodel import select
from pydantic import BaseModel
import reflex as rx
from gestao_rural.auth import AuthState
from gestao_rural.models import ItemNota
from gestao_rural.money_mask import format_money_mask, money_str_to_float, float_to_money_mask


UNIDADES = ["un", "pc", "kg", "g", "t", "L", "mL", "saco", "cx", "m", "m²", "m³", "hora"]


class ItemNotaRecord(BaseModel):
    id: int = 0
    produto: str = ""
    fornecedor: str = ""
    data: str = ""
    num_nota: str = ""
    quantidade: float = 0.0
    unidade: str = ""
    preco_unitario: float = 0.0
    valor_total: float = 0.0
    observacao: str = ""


class ItemNotaState(AuthState):
    itens: List[ItemNotaRecord] = []
    dialog_open: bool = False
    form_visible: bool = False

    nota_id: int = 0
    nota_label: str = ""

    editing_id: int = 0

    f_produto: str = ""
    f_fornecedor: str = ""
    f_data: str = ""
    f_num_nota: str = ""
    f_quantidade: str = "1"
    f_unidade: str = "un"
    f_preco_unitario: str = "0,00"
    f_observacao: str = ""

    @rx.var
    def f_valor_total_fmt(self) -> str:
        try:
            q = float(self.f_quantidade.replace(",", "."))
        except ValueError:
            q = 0.0
        p = money_str_to_float(self.f_preco_unitario)
        return f"R$ {q * p:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    @rx.var
    def total_itens_fmt(self) -> str:
        total = sum(i.valor_total for i in self.itens)
        return f"R$ {total:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def open_for_nota(self, nota_id: int, num_nota: str, fornecedor: str, data: str):
        self.nota_id = nota_id
        self.nota_label = f"Nota #{num_nota}  —  {fornecedor}  ({data})"
        self.form_visible = False
        self.editing_id = 0
        self.f_fornecedor = fornecedor
        self.f_data = data
        self.f_num_nota = num_nota
        self.f_produto = ""
        self.f_quantidade = "1"
        self.f_unidade = "un"
        self.f_preco_unitario = "0,00"
        self.f_observacao = ""
        self._load()
        self.dialog_open = True

    def _load(self):
        with rx.session() as session:
            rows = session.exec(
                select(ItemNota)
                .where(ItemNota.id_nota == self.nota_id)
                .order_by(ItemNota.produto)
            ).all()
            self.itens = [
                ItemNotaRecord(
                    id=r.id or 0,
                    produto=r.produto,
                    fornecedor=r.fornecedor,
                    data=r.data,
                    num_nota=r.num_nota,
                    quantidade=r.quantidade,
                    unidade=r.unidade,
                    preco_unitario=r.preco_unitario,
                    valor_total=r.valor_total,
                    observacao=r.observacao,
                )
                for r in rows
            ]

    def set_dialog_open(self, v: bool):
        self.dialog_open = v

    def show_add_form(self):
        self.editing_id = 0
        self.f_produto = ""
        self.f_quantidade = "1"
        self.f_unidade = "un"
        self.f_preco_unitario = "0,00"
        self.f_observacao = ""
        self.form_visible = True

    def show_edit_form(self, item: ItemNotaRecord):
        self.editing_id = item.id
        self.f_produto = item.produto
        self.f_fornecedor = item.fornecedor
        self.f_data = item.data
        self.f_num_nota = item.num_nota
        self.f_quantidade = str(item.quantidade)
        self.f_unidade = item.unidade
        self.f_preco_unitario = float_to_money_mask(item.preco_unitario)
        self.f_observacao = item.observacao
        self.form_visible = True

    def cancel_form(self):
        self.form_visible = False
        self.editing_id = 0

    def save(self):
        if not self.f_produto.strip():
            return
        try:
            qtd = float(self.f_quantidade.replace(",", "."))
        except ValueError:
            return
        preco = money_str_to_float(self.f_preco_unitario)
        total = round(qtd * preco, 2)

        with rx.session() as session:
            if self.editing_id:
                item = session.get(ItemNota, self.editing_id)
                if item:
                    item.produto = self.f_produto.strip()
                    item.fornecedor = self.f_fornecedor
                    item.data = self.f_data
                    item.num_nota = self.f_num_nota
                    item.quantidade = qtd
                    item.unidade = self.f_unidade
                    item.preco_unitario = preco
                    item.valor_total = total
                    item.observacao = self.f_observacao
                    session.add(item)
            else:
                session.add(ItemNota(
                    id_nota=self.nota_id,
                    produto=self.f_produto.strip(),
                    fornecedor=self.f_fornecedor,
                    data=self.f_data,
                    num_nota=self.f_num_nota,
                    quantidade=qtd,
                    unidade=self.f_unidade,
                    preco_unitario=preco,
                    valor_total=total,
                    observacao=self.f_observacao,
                ))
            session.commit()

        self.form_visible = False
        self.editing_id = 0
        self._load()

    def delete(self, item_id: int):
        with rx.session() as session:
            item = session.get(ItemNota, item_id)
            if item:
                session.delete(item)
                session.commit()
        self._load()

    def set_f_produto(self, v: str): self.f_produto = v
    def set_f_fornecedor(self, v: str): self.f_fornecedor = v
    def set_f_data(self, v: str): self.f_data = v
    def set_f_num_nota(self, v: str): self.f_num_nota = v
    def set_f_quantidade(self, v: str): self.f_quantidade = v
    def set_f_unidade(self, v: str): self.f_unidade = v
    def set_f_preco_unitario(self, v: str): self.f_preco_unitario = format_money_mask(v)
    def set_f_observacao(self, v: str): self.f_observacao = v


def _field(label: str, component: rx.Component) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", font_weight="500", color="#334155", margin_bottom="3px"),
        component,
        width="100%",
    )


def _item_form() -> rx.Component:
    return rx.box(
        rx.separator(width="100%", margin_y="0.75em"),
        rx.text(
            rx.cond(ItemNotaState.editing_id > 0, "Editar Produto", "Novo Produto"),
            size="2",
            font_weight="600",
            color="#1e293b",
            margin_bottom="0.75em",
        ),
        rx.grid(
            _field(
                "Produto *",
                rx.input(
                    placeholder="Nome do produto",
                    value=ItemNotaState.f_produto,
                    on_change=ItemNotaState.set_f_produto,
                    width="100%",
                ),
            ),
            _field(
                "Fornecedor",
                rx.input(
                    value=ItemNotaState.f_fornecedor,
                    on_change=ItemNotaState.set_f_fornecedor,
                    width="100%",
                ),
            ),
            columns="2",
            spacing="3",
            width="100%",
        ),
        rx.grid(
            _field(
                "Quantidade",
                rx.input(
                    placeholder="1",
                    value=ItemNotaState.f_quantidade,
                    on_change=ItemNotaState.set_f_quantidade,
                    width="100%",
                ),
            ),
            _field(
                "Unidade",
                rx.select(
                    UNIDADES,
                    value=ItemNotaState.f_unidade,
                    on_change=ItemNotaState.set_f_unidade,
                    width="100%",
                ),
            ),
            _field(
                "Preço Unitário (R$)",
                rx.input(
                    placeholder="0,00",
                    value=ItemNotaState.f_preco_unitario,
                    on_change=ItemNotaState.set_f_preco_unitario,
                    width="100%",
                ),
            ),
            _field(
                "Valor Total",
                rx.box(
                    rx.text(
                        ItemNotaState.f_valor_total_fmt,
                        size="3",
                        font_weight="700",
                        color="#1e293b",
                    ),
                    padding="0.4em 0.75em",
                    border="1px solid #e2e8f0",
                    border_radius="6px",
                    background="#f8fafc",
                ),
            ),
            columns="4",
            spacing="3",
            width="100%",
        ),
        _field(
            "Observação",
            rx.text_area(
                placeholder="Observações sobre o produto...",
                value=ItemNotaState.f_observacao,
                on_change=ItemNotaState.set_f_observacao,
                width="100%",
                rows="2",
            ),
        ),
        rx.hstack(
            rx.spacer(),
            rx.button(
                "Cancelar",
                variant="soft",
                color_scheme="gray",
                size="2",
                on_click=ItemNotaState.cancel_form,
            ),
            rx.button(
                "Salvar Produto",
                color_scheme="blue",
                size="2",
                on_click=ItemNotaState.save,
            ),
            spacing="2",
            margin_top="0.75em",
        ),
        width="100%",
    )


def _items_table() -> rx.Component:
    return rx.cond(
        ItemNotaState.itens.length() > 0,
        rx.box(
            rx.table.root(
                rx.table.header(
                    rx.table.row(
                        rx.table.column_header_cell("Produto", color="#334155"),
                        rx.table.column_header_cell("Qtd", color="#334155"),
                        rx.table.column_header_cell("Un", color="#334155"),
                        rx.table.column_header_cell("P. Unit.", color="#334155"),
                        rx.table.column_header_cell("Total", color="#334155"),
                        rx.table.column_header_cell("Observação", color="#334155"),
                        rx.table.column_header_cell("", color="#334155"),
                    )
                ),
                rx.table.body(
                    rx.foreach(
                        ItemNotaState.itens,
                        lambda item: rx.table.row(
                            rx.table.cell(
                                rx.text(item.produto, size="2", font_weight="500", color="#1e293b")
                            ),
                            rx.table.cell(rx.text(item.quantidade.to_string(), size="2")),
                            rx.table.cell(
                                rx.badge(item.unidade, variant="soft", size="1")
                            ),
                            rx.table.cell(
                                rx.text("R$ " + item.preco_unitario.to_string(), size="2")
                            ),
                            rx.table.cell(
                                rx.text("R$ " + item.valor_total.to_string(), size="2", font_weight="600")
                            ),
                            rx.table.cell(
                                rx.text(item.observacao, size="1", color="#64748b")
                            ),
                            rx.table.cell(
                                rx.hstack(
                                    rx.icon_button(
                                        rx.icon("pencil", size=13),
                                        variant="ghost",
                                        color_scheme="blue",
                                        size="1",
                                        on_click=lambda: ItemNotaState.show_edit_form(item),
                                    ),
                                    rx.icon_button(
                                        rx.icon("trash-2", size=13),
                                        variant="ghost",
                                        color_scheme="red",
                                        size="1",
                                        on_click=lambda: ItemNotaState.delete(item.id),
                                    ),
                                    spacing="1",
                                )
                            ),
                        ),
                    )
                ),
                width="100%",
            ),
            rx.hstack(
                rx.spacer(),
                rx.text("Total da nota:", size="2", color="#475569"),
                rx.text(
                    ItemNotaState.total_itens_fmt,
                    size="3",
                    font_weight="700",
                    color="#1e293b",
                ),
                padding_top="0.5em",
            ),
            width="100%",
        ),
        rx.box(
            rx.text(
                "Nenhum produto cadastrado para esta nota.",
                size="2",
                color="#94a3b8",
                text_align="center",
            ),
            padding="1.5em",
            width="100%",
        ),
    )


def itens_nota_dialog() -> rx.Component:
    return rx.dialog.root(
        rx.dialog.content(
            rx.hstack(
                rx.vstack(
                    rx.dialog.title(
                        rx.text("Produtos da Nota", size="4", font_weight="700"),
                    ),
                    rx.text(ItemNotaState.nota_label, size="2", color="#475569"),
                    spacing="0",
                    align="start",
                ),
                rx.spacer(),
                rx.cond(
                    ~ItemNotaState.form_visible,
                    rx.button(
                        rx.icon("plus", size=14),
                        "Adicionar Produto",
                        on_click=ItemNotaState.show_add_form,
                        color_scheme="blue",
                        size="2",
                    ),
                    rx.box(),
                ),
                width="100%",
                align="center",
                margin_bottom="1em",
            ),
            _items_table(),
            rx.cond(
                ItemNotaState.form_visible,
                _item_form(),
                rx.box(),
            ),
            rx.hstack(
                rx.spacer(),
                rx.button(
                    "Fechar",
                    variant="soft",
                    color_scheme="gray",
                    on_click=ItemNotaState.set_dialog_open(False),
                    margin_top="1em",
                ),
            ),
            max_width="800px",
            max_height="85vh",
            overflow_y="auto",
        ),
        open=ItemNotaState.dialog_open,
        on_open_change=ItemNotaState.set_dialog_open,
    )
