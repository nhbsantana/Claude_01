"""Botão de exclusão com janela de confirmação.

O componente é autocontido: a janela abre e fecha no navegador, sem variáveis de estado,
então pode ser usado diretamente dentro de rx.foreach (uma janela por linha da tabela).
"""

from typing import Any, Optional, Union

import reflex as rx


def _pergunta(item: Union[rx.Var, str]) -> rx.Component:
    if isinstance(item, str):
        if not item:
            return rx.text("Confirma a exclusão deste registro?", size="2")
        return rx.text("Confirma a exclusão de ", rx.text.strong(item), "?", size="2")
    return rx.cond(
        item != "",
        rx.text("Confirma a exclusão de ", rx.text.strong(item), "?", size="2"),
        rx.text("Confirma a exclusão deste registro?", size="2"),
    )


def botao_excluir(
    on_confirm: Any,
    titulo: str,
    item: Union[rx.Var, str] = "",
    aviso: str = "Esta ação não pode ser desfeita.",
    icon: str = "trash-2",
    icon_size: int = 14,
    disabled: Optional[Union[rx.Var, bool]] = None,
    label_confirmar: str = "Excluir",
) -> rx.Component:
    """Ícone de lixeira que pede confirmação antes de executar `on_confirm`.

    titulo: ex. "Excluir lavoura"
    item:   identificação do registro exibida em destaque, ex. rec.nome
    """
    botao_kwargs = dict(variant="ghost", color_scheme="red", size="1", title=titulo)
    if disabled is not None:
        botao_kwargs["disabled"] = disabled

    return rx.alert_dialog.root(
        rx.alert_dialog.trigger(
            rx.icon_button(rx.icon(icon, size=icon_size), **botao_kwargs),
        ),
        rx.alert_dialog.content(
            rx.alert_dialog.title(titulo),
            rx.alert_dialog.description(
                rx.vstack(
                    _pergunta(item),
                    rx.text(aviso, size="2", color="#94a3b8"),
                    spacing="2",
                ),
            ),
            rx.hstack(
                rx.spacer(),
                rx.alert_dialog.cancel(
                    rx.button("Cancelar", variant="soft", color_scheme="gray"),
                ),
                rx.alert_dialog.action(
                    rx.button(rx.icon("trash-2", size=14), label_confirmar,
                              color_scheme="red", on_click=on_confirm),
                ),
                spacing="2", margin_top="1em",
            ),
            max_width="440px",
        ),
    )


def botao_aviso(
    titulo: str,
    mensagem: Union[rx.Var, str],
    icon: str = "pencil",
    color_scheme: str = "blue",
    icon_size: int = 14,
) -> rx.Component:
    """Ícone que abre uma janela apenas informativa (botão "Entendi").

    Usado no lugar de editar/excluir quando a alteração precisa ser feita em outra página.
    """
    return rx.alert_dialog.root(
        rx.alert_dialog.trigger(
            rx.icon_button(rx.icon(icon, size=icon_size), variant="ghost",
                           color_scheme=color_scheme, size="1", title=titulo),
        ),
        rx.alert_dialog.content(
            rx.alert_dialog.title(rx.hstack(rx.icon("info", size=18, color="#2563eb"),
                                            rx.text(titulo), spacing="2", align="center")),
            rx.alert_dialog.description(rx.text(mensagem, size="2")),
            rx.hstack(
                rx.spacer(),
                rx.alert_dialog.action(rx.button("Entendi", color_scheme="blue")),
                margin_top="1em",
            ),
            max_width="440px",
        ),
    )
