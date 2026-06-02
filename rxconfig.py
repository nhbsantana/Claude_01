import os
from dotenv import load_dotenv
import reflex as rx

load_dotenv()

config = rx.Config(
    app_name="gestao_rural",
    db_url=os.environ.get("DATABASE_URL", "sqlite:///gestao_rural.db"),
    plugins=[
        rx.plugins.RadixThemesPlugin(
            theme=rx.theme(appearance="light", accent_color="blue", radius="medium")
        ),
        rx.plugins.TailwindV4Plugin(),
        rx.plugins.SitemapPlugin(),
    ],
)
