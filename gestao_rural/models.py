from typing import Optional, List
from sqlmodel import SQLModel, Field, Column
from sqlalchemy import JSON, Integer, UniqueConstraint


class Fornecedor(SQLModel, table=True):
    __tablename__ = "fornecedor"

    id_fornecedor: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    nome: str = ""
    razao_social: str = ""
    cnpj_cpf: str = ""
    endereco: str = ""
    telefone: str = ""
    email: str = ""


class Conta(SQLModel, table=True):
    __tablename__ = "conta"

    id_conta: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    nome: str = ""
    banco: str = ""
    agencia: str = ""
    numero_conta: str = ""
    observacao: str = ""


class Nota(SQLModel, table=True):
    __tablename__ = "nota"

    id_nota: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    data: str = ""
    num_nota: str = ""
    fornecedor: str = ""
    cnpj_cpf: str = ""
    id_fornecedor: Optional[int] = Field(default=None)
    valor_produtos: float = 0.0
    desconto: float = 0.0
    multa: float = 0.0
    juros: float = 0.0
    frete: float = 0.0
    valor_total: float = 0.0
    observacao: str = ""
    forma_pagamento: str = ""
    tipo_pagamento: str = "à vista"
    responsavel: str = ""
    intermediario: str = ""
    reembolsado: bool = False
    quitado: bool = False
    ids_parcela: List[int] = Field(default_factory=list, sa_column=Column(JSON))


class Financeiro(SQLModel, table=True):
    __tablename__ = "financeiro"

    id_financeiro: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    data: str = ""
    banco_origem: str = ""
    conta: str = ""
    id_conta: Optional[int] = Field(default=None)
    valor_extrato: float = 0.0
    valor_sitio: float = 0.0
    observacao: str = ""
    modalidade: str = ""
    recebedor: str = ""
    ids_parcela: List[int] = Field(default_factory=list, sa_column=Column(JSON))


class Parcela(SQLModel, table=True):
    __tablename__ = "parcela"

    id_parcela: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    id_nota: int = Field(default=0, sa_column=Column("id_nota", Integer))
    num_parcela: int = 1
    total_parcelas: int = 1
    data_vencimento: str = ""
    valor: float = 0.0
    id_financeiro: Optional[int] = Field(default=None)


class ItemNota(SQLModel, table=True):
    __tablename__ = "item_nota"

    id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    id_nota: int = Field(default=0, sa_column=Column("id_nota", Integer))
    data: str = ""
    num_nota: str = ""
    produto: str = ""
    fornecedor: str = ""
    quantidade: float = 0.0
    unidade: str = ""
    preco_unitario: float = 0.0
    valor_total: float = 0.0
    observacao: str = ""
    classificacao_1: str = ""
    classificacao_2: str = ""
    classificacao_3: str = ""
    classificacao_4: str = ""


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
