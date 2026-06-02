import reflex as rx
from gestao_rural.auth import AuthState


def login_page() -> rx.Component:
    return rx.center(
        rx.card(
            rx.vstack(
                rx.vstack(
                    rx.icon("leaf", size=40, color="#16a34a"),
                    rx.heading("Gestão Rural", size="7"),
                    rx.text(
                        "Sistema de Gestão Financeira",
                        size="2",
                        color="#64748b",
                    ),
                    align="center",
                    spacing="2",
                    margin_bottom="1.5em",
                ),
                rx.form(
                    rx.vstack(
                        rx.box(
                            rx.text("Usuário", size="2", font_weight="500", margin_bottom="4px"),
                            rx.input(
                                name="username",
                                placeholder="Digite seu usuário",
                                width="100%",
                                required=True,
                            ),
                            width="100%",
                        ),
                        rx.box(
                            rx.text("Senha", size="2", font_weight="500", margin_bottom="4px"),
                            rx.input(
                                name="password",
                                type="password",
                                placeholder="Digite sua senha",
                                width="100%",
                                required=True,
                            ),
                            width="100%",
                        ),
                        rx.cond(
                            AuthState.login_error != "",
                            rx.callout(
                                AuthState.login_error,
                                icon="circle-alert",
                                color="red",
                                variant="soft",
                                width="100%",
                            ),
                            rx.box(),
                        ),
                        rx.button(
                            "Entrar",
                            type="submit",
                            width="100%",
                            size="3",
                            color_scheme="blue",
                        ),
                        spacing="4",
                        width="100%",
                    ),
                    on_submit=AuthState.login,
                    width="100%",
                ),
                width="340px",
                spacing="0",
                padding="0.5em",
            ),
            size="3",
        ),
        height="100vh",
        background="#f1f5f9",
    )
