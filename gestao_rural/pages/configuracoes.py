from typing import List
from sqlmodel import select
from pydantic import BaseModel
import reflex as rx
from gestao_rural.auth import AuthState
from gestao_rural.models import ClassificacaoOpcoes
from gestao_rural.components.layout import page_layout
from gestao_rural.components.confirmar import botao_excluir


CAMPOS_LABEL = {
    "natureza": "Natureza",
    "categoria": "Categoria",
    "aplicacao": "Aplicação",
    "local_ativo": "Local/Ativo",
    "origem_receita": "Origem da Receita",
    "produto_producao": "Produto (Produção)",
    "unidade_producao": "Unidade (Produção)",
    "metodo_irrigacao": "Método de Irrigação",
}


class OpcaoItem(BaseModel):
    id: int = 0
    campo: str = ""
    valor: str = ""


class ConfigState(AuthState):
    opcoes: List[OpcaoItem] = []
    campo_selecionado: str = "natureza"
    novo_valor: str = ""
    error_msg: str = ""

    def on_page_load(self):
        if not self.is_logged_in:
            return rx.redirect("/login")
        if self.role != "admin":
            return rx.redirect("/dashboard")
        self._load()

    def _load(self):
        with rx.session() as session:
            rows = session.exec(
                select(ClassificacaoOpcoes).order_by(
                    ClassificacaoOpcoes.campo, ClassificacaoOpcoes.valor
                )
            ).all()
            self.opcoes = [
                OpcaoItem(id=r.id or 0, campo=r.campo, valor=r.valor)
                for r in rows
            ]

    def set_campo_selecionado(self, v: str):
        self.campo_selecionado = v

    def set_novo_valor(self, v: str):
        self.novo_valor = v

    def adicionar(self):
        self.error_msg = ""
        if not self.novo_valor.strip():
            self.error_msg = "Informe o valor da opção."
            return
        with rx.session() as session:
            exists = session.exec(
                select(ClassificacaoOpcoes).where(
                    ClassificacaoOpcoes.campo == self.campo_selecionado,
                    ClassificacaoOpcoes.valor == self.novo_valor.strip(),
                )
            ).first()
            if exists:
                self.error_msg = "Opção já existe nesta classificação."
                return
            session.add(ClassificacaoOpcoes(
                campo=self.campo_selecionado,
                valor=self.novo_valor.strip(),
            ))
            session.commit()
        self.novo_valor = ""
        self._load()

    def remover(self, opcao_id: int):
        self.error_msg = ""
        with rx.session() as session:
            row = session.get(ClassificacaoOpcoes, opcao_id)
            if not row:
                return
            # Cada lista precisa manter ao menos uma opção: os formulários dependem dela, e
            # uma lista vazia receberia de volta os valores padrão na próxima reinicialização.
            restantes = session.exec(
                select(ClassificacaoOpcoes).where(
                    ClassificacaoOpcoes.campo == row.campo,
                    ClassificacaoOpcoes.id != opcao_id,
                )
            ).first()
            if not restantes:
                self.error_msg = (
                    f'"{row.valor}" é a última opção de {_campo_label(row.campo)}. '
                    "Adicione outra opção antes de removê-la."
                )
                return
            session.delete(row)
            session.commit()
        self._load()


def _campo_label(campo: str) -> str:
    return CAMPOS_LABEL.get(campo, campo)


def configuracoes_page() -> rx.Component:
    return page_layout(
        rx.vstack(
            rx.card(
                rx.vstack(
                    rx.text(
                        "Gerencie as opções disponíveis nos dropdowns de classificação dos registros contábeis.",
                        size="2",
                        color="#475569",
                    ),
                    rx.separator(width="100%"),
                    # Formulário de adição
                    rx.hstack(
                        rx.select(
                            list(CAMPOS_LABEL.keys()),
                            value=ConfigState.campo_selecionado,
                            on_change=ConfigState.set_campo_selecionado,
                            width="200px",
                        ),
                        rx.input(
                            placeholder="Nova opção...",
                            value=ConfigState.novo_valor,
                            on_change=ConfigState.set_novo_valor,
                            on_key_down=lambda key: rx.cond(
                                key == "Enter",
                                ConfigState.adicionar(),
                                rx.noop(),
                            ),
                            flex="1",
                        ),
                        rx.button(
                            rx.icon("plus", size=14),
                            "Adicionar",
                            on_click=ConfigState.adicionar,
                            color_scheme="blue",
                            size="2",
                        ),
                        width="100%",
                        spacing="2",
                    ),
                    rx.cond(
                        ConfigState.error_msg != "",
                        rx.callout(
                            ConfigState.error_msg,
                            icon="circle-alert",
                            color="red",
                            variant="soft",
                        ),
                        rx.box(),
                    ),
                    rx.separator(width="100%"),
                    # Lista de opções agrupadas por campo
                    rx.foreach(
                        list(CAMPOS_LABEL.keys()),
                        lambda campo: rx.vstack(
                            rx.text(
                                campo,
                                size="1",
                                font_weight="700",
                                color="#64748b",
                                text_transform="uppercase",
                                letter_spacing="0.05em",
                            ),
                            rx.foreach(
                                ConfigState.opcoes,
                                lambda o: rx.cond(
                                    o.campo == campo,
                                    rx.hstack(
                                        rx.text(o.valor, size="2", color="#1e293b", flex="1"),
                                        botao_excluir(
                                            lambda: ConfigState.remover(o.id),
                                            "Remover opção", o.valor,
                                            aviso="Lançamentos já feitos com esta opção não são alterados.",
                                            icon="x", icon_size=12, label_confirmar="Remover",
                                        ),
                                        width="100%",
                                        align="center",
                                        padding="0.15em 0.5em",
                                        border_radius="4px",
                                        _hover={"background": "#f1f5f9"},
                                    ),
                                    rx.box(),
                                ),
                            ),
                            spacing="1",
                            width="100%",
                            padding_bottom="0.75em",
                        ),
                    ),
                    spacing="3",
                    width="100%",
                ),
                background="white",
                width="100%",
                padding="1.5em",
            ),
            spacing="0",
            width="100%",
        ),
        title="Classificações",
    )
