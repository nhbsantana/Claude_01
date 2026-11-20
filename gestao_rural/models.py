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


class LocalEstoque(SQLModel, table=True):
    __tablename__ = "local_estoque"

    id_local: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    nome: str = ""
    tipo: str = "Próprio"  # "Próprio" | "Terceiro"
    empresa: str = ""
    cnpj: str = ""
    telefone: str = ""
    email: str = ""
    endereco: str = ""
    contatos: str = ""  # texto livre: nomes e telefones de quem faz as movimentações
    observacao: str = ""


class Producao(SQLModel, table=True):
    __tablename__ = "producao"

    id_producao: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    data: str = ""
    produto: str = ""
    quantidade: float = 0.0
    unidade: str = ""
    id_local: Optional[int] = Field(default=None)
    local_estoque: str = ""
    nota_fiscal: str = ""
    observacao: str = ""


class Venda(SQLModel, table=True):
    __tablename__ = "venda"

    id_venda: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    data: str = ""
    id_producao: Optional[int] = Field(default=None)  # legado: vendas antigas debitavam de uma produção
    id_local: Optional[int] = Field(default=None)
    local_estoque: str = ""
    produto: str = ""
    unidade: str = ""
    quantidade: float = 0.0
    cotacao: float = 0.0
    valor_bruto: float = 0.0
    frete: float = 0.0
    impostos: float = 0.0
    taxa_armazenagem: float = 0.0
    valor_liquido: float = 0.0
    conta_destino: str = ""
    id_conta_destino: Optional[int] = Field(default=None)
    id_receita: Optional[int] = Field(default=None)
    nota_fiscal: str = ""
    observacao: str = ""


class Receita(SQLModel, table=True):
    __tablename__ = "receita"

    id_receita: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    data: str = ""
    valor: float = 0.0
    origem: str = ""
    conta_destino: str = ""
    id_conta_destino: Optional[int] = Field(default=None)
    forma_recebimento: str = ""
    responsavel: str = ""
    observacao: str = ""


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
    natureza: str = ""
    categoria: str = ""
    aplicacao: str = ""
    local_ativo: str = ""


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
