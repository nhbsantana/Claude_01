import os

import bcrypt
from sqlalchemy import create_engine
from sqlmodel import SQLModel, Session, select
from dotenv import load_dotenv

load_dotenv()

DEFAULT_CLASSIFICACOES = {
    "natureza": ["Material", "Mão-de-obra"],
    "categoria": ["Manutenção", "Administração", "Operação", "Investimento"],
    "aplicacao": ["Geral", "Segurança", "Irrigação", "Maquinário", "Defensivos", "Adubo"],
    "origem_receita": ["Venda da Produção", "Aporte", "Financiamento"],
    "produto_producao": ["Boi", "Café arábica", "Café conilon (robusta)", "Milho", "Leite"],
    "unidade_producao": ["Arroba", "Cabeça", "Saca", "Kg", "Litro", "Peça"],
    "metodo_irrigacao": ["Gotejamento", "Micro-spray", "Pivô", "Canhão"],
}

# Chaves de rateio administrativas criadas no primeiro boot (custos indiretos, sem lavoura)
DEFAULT_CHAVES_ADMINISTRATIVAS = ["Galpão", "Casa", "Sítio"]

# Culturas criadas no primeiro boot: (nome, safras por ano, mês de início do ciclo, unidade)
DEFAULT_CULTURAS = [
    ("Café arábica", 1, 7, "Saca"),
    ("Café conilon (robusta)", 1, 7, "Saca"),
    ("Milho", 1, 9, "Saca"),
]


def _get_engine():
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        raise RuntimeError("Variável de ambiente DATABASE_URL não definida (string de conexão do Neon).")
    return create_engine(db_url)


def init_db() -> None:
    from gestao_rural.models import (  # noqa: F401
        Nota, Financeiro, Parcela, ClassificacaoOpcoes, Usuario, ItemNota, Fornecedor, Conta, Receita,
        Producao, Venda, LocalEstoque, Lavoura, Cultura, Safra, Lote, Transferencia, ChaveRateio,
    )
    engine = _get_engine()
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        _seed_classificacoes(session)
        _seed_culturas(session)
        _seed_chaves(session)
        _create_admin(session)
        session.commit()


def _seed_classificacoes(session: Session) -> None:
    """Insere os valores padrão de cada lista apenas se ela ainda não tiver nenhum valor.

    Assim, opções removidas pelo administrador não reaparecem a cada reinicialização,
    e listas novas (campos adicionados ao DEFAULT_CLASSIFICACOES) ainda recebem seus padrões.
    """
    from gestao_rural.models import ClassificacaoOpcoes
    for campo, valores in DEFAULT_CLASSIFICACOES.items():
        ja_existe = session.exec(
            select(ClassificacaoOpcoes).where(ClassificacaoOpcoes.campo == campo)
        ).first()
        if ja_existe:
            continue
        for valor in valores:
            session.add(ClassificacaoOpcoes(campo=campo, valor=valor))


def _seed_culturas(session: Session) -> None:
    """Cria as culturas padrão apenas se a tabela estiver vazia."""
    from gestao_rural.models import Cultura
    if session.exec(select(Cultura)).first():
        return
    for nome, safras_por_ano, mes_inicio, unidade in DEFAULT_CULTURAS:
        session.add(Cultura(nome=nome, safras_por_ano=safras_por_ano,
                            mes_inicio=mes_inicio, unidade=unidade))


def _seed_chaves(session: Session) -> None:
    """Cria as chaves administrativas padrão apenas se a tabela estiver vazia.

    Chaves de Produção dependem das lavouras cadastradas e são criadas na página Chaves de Rateio.
    """
    from gestao_rural.models import ChaveRateio
    if session.exec(select(ChaveRateio)).first():
        return
    for nome in DEFAULT_CHAVES_ADMINISTRATIVAS:
        session.add(ChaveRateio(nome=nome, tipo="Administrativo", rateio=[]))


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
