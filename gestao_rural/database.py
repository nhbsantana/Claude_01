import os

import bcrypt
from sqlalchemy import create_engine
from sqlmodel import SQLModel, Session, select
from dotenv import load_dotenv

load_dotenv()

DEFAULT_CLASSIFICACOES = {
    "classificacao_1": ["Material", "Mão-de-obra"],
    "classificacao_2": ["Manutenção", "Administração", "Operação", "Investimento"],
    "classificacao_3": ["Geral", "Segurança", "Irrigação", "Maquinário", "Defensivos", "Adubo"],
    "classificacao_4": ["Lavoura_1", "Lavouras_23", "Lavouras_123", "Galpão", "Casa", "Sítio"],
}


def _get_engine():
    db_url = os.environ.get("DATABASE_URL", "sqlite:///gestao_rural.db")
    return create_engine(db_url)


def init_db() -> None:
    from gestao_rural.models import (  # noqa: F401
        Nota, Financeiro, Parcela, ClassificacaoOpcoes, Usuario, ItemNota, Fornecedor, Conta,
    )
    engine = _get_engine()
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        _seed_classificacoes(session)
        _create_admin(session)
        session.commit()


def _seed_classificacoes(session: Session) -> None:
    from gestao_rural.models import ClassificacaoOpcoes
    for campo, valores in DEFAULT_CLASSIFICACOES.items():
        for valor in valores:
            exists = session.exec(
                select(ClassificacaoOpcoes).where(
                    ClassificacaoOpcoes.campo == campo,
                    ClassificacaoOpcoes.valor == valor,
                )
            ).first()
            if not exists:
                session.add(ClassificacaoOpcoes(campo=campo, valor=valor))


def _create_admin(session: Session) -> None:
    from gestao_rural.models import Usuario
    exists = session.exec(
        select(Usuario).where(Usuario.username == "admin")
    ).first()
    if not exists:
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        session.add(Usuario(
            username="admin",
            senha_hash=hash_password(admin_password),
            role="admin",
            ativo=True,
        ))


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
