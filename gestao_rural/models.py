from typing import Optional, List
from sqlmodel import SQLModel, Field, Column
from sqlalchemy import JSON, Integer, UniqueConstraint


class Contabil(SQLModel, table=True):
    __tablename__ = "contabil"

    id_contabil: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    data: str = ""
    num_nota: str = ""
    fornecedor: str = ""
    valor: float = 0.0
    observacao: str = ""
    forma_pagamento: str = ""
    responsavel: str = ""
    reembolsado: bool = False
    quitado: bool = False
    classificacao_1: str = ""
    classificacao_2: str = ""
    classificacao_3: str = ""
    classificacao_4: str = ""
    ids_financeiro: List[int] = Field(default_factory=list, sa_column=Column(JSON))


class Financeiro(SQLModel, table=True):
    __tablename__ = "financeiro"

    id_financeiro: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    data: str = ""
    banco_origem: str = ""
    conta: str = ""
    valor_extrato: float = 0.0
    valor_sitio: float = 0.0
    observacao: str = ""
    modalidade: str = ""
    recebedor: str = ""
    ids_contabil: List[int] = Field(default_factory=list, sa_column=Column(JSON))


class ItemNota(SQLModel, table=True):
    __tablename__ = "item_nota"

    id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    id_contabil: int = 0
    data: str = ""
    num_nota: str = ""
    produto: str = ""
    fornecedor: str = ""
    quantidade: float = 0.0
    unidade: str = ""
    preco_unitario: float = 0.0
    valor_total: float = 0.0
    observacao: str = ""


class ClassificacaoOpcoes(SQLModel, table=True):
    __tablename__ = "classificacao_opcoes"

    id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    campo: str = ""
    valor: str = ""


class Usuario(SQLModel, table=True):
    __tablename__ = "usuarios"
    __table_args__ = (UniqueConstraint("username"),)

    id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    username: str = ""
    senha_hash: str = ""
    role: str = "user"
    ativo: bool = True
