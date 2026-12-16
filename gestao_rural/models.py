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
    tipo: str = "Próprio"  # "Próprio" | "Terceiro" | "Secador" (estoque temporário pós-colheita)
    empresa: str = ""
    cnpj: str = ""
    telefone: str = ""
    email: str = ""
    endereco: str = ""
    contatos: str = ""  # texto livre: nomes e telefones de quem faz as movimentações
    observacao: str = ""


class Cultura(SQLModel, table=True):
    __tablename__ = "cultura"

    id_cultura: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    nome: str = ""
    safras_por_ano: int = 1
    mes_inicio: int = 1  # mês (1-12) em que começa o ciclo da primeira safra do ano agrícola
    unidade: str = ""  # unidade padrão de produção (opções de "unidade_producao")
    observacao: str = ""


class Safra(SQLModel, table=True):
    __tablename__ = "safra"

    id_safra: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    id_cultura: Optional[int] = Field(default=None)
    cultura: str = ""  # nome da cultura (cópia para exibição; atualizado ao renomear)
    nome: str = ""  # ex: "2026", "2025/26", "2026-2", "2025/26-1"
    inicio: str = ""  # "AAAA-MM" (inclusive)
    fim: str = ""  # "AAAA-MM" (inclusive)
    observacao: str = ""


class Lavoura(SQLModel, table=True):
    __tablename__ = "lavoura"

    id_lavoura: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    nome: str = ""
    id_cultura: Optional[int] = Field(default=None)
    cultura: str = ""  # nome da cultura (cópia para exibição; atualizado ao renomear)
    area_ha: float = 0.0
    num_plantas: int = 0
    metodo_irrigacao: str = ""  # opções em ClassificacaoOpcoes, campo "metodo_irrigacao"
    ano_plantio: str = ""
    # Parte da produção que fica com o proprietário (100 = sem meeiro)
    percentual_proprietario: float = 100.0
    ativa: bool = True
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
    id_safra: Optional[int] = Field(default=None)  # preenchida nas entradas geradas por lote
    id_lote: Optional[int] = Field(default=None)  # entrada gerada automaticamente por um lote


class Lote(SQLModel, table=True):
    """Lote de beneficiamento: café maduro enviado ao secador e o resultado que retorna.

    Quando o lote é concluído, a produção do proprietário entra no estoque (Producao, vinculada
    por `id_producao`) no local do próprio secador (`id_secador`, LocalEstoque do tipo
    "Secador"). Dali o café segue para os armazéns por meio de transferências.
    """
    __tablename__ = "lote"

    id_lote: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    numero: str = ""  # identificação do lote no prestador
    id_secador: Optional[int] = Field(default=None)  # LocalEstoque (tipo "Secador")
    prestador: str = ""  # nome do secador (cópia para exibição; atualizado ao renomear)
    id_safra: Optional[int] = Field(default=None)
    data_entrada: str = ""  # AAAA-MM-DD
    sacos_maduros: float = 0.0  # total contado na entrada (valor oficial)
    # Composição: [{"id_lavoura": int, "sacos": float, "pct": float}]
    #   sacos = 0 quando não se sabe a divisão; pct = % do proprietário da lavoura no lançamento
    itens: List[dict] = Field(default_factory=list, sa_column=Column(JSON))
    data_saida: str = ""  # AAAA-MM-DD; vazio enquanto em secagem
    sacas_bruto: float = 0.0
    sacas_retencao: float = 0.0  # sacas cobradas pelo secador
    sacas_liquido: float = 0.0  # bruto - retenção (calculado)
    percentual_proprietario: float = 100.0  # % do líquido que fica com o proprietário
    sacas_proprietario: float = 0.0  # líquido x percentual (calculado; vai para o estoque)
    id_producao: Optional[int] = Field(default=None)
    observacao: str = ""


class Transferencia(SQLModel, table=True):
    """Movimentação de estoque entre dois locais (ex: do secador para o armazém)."""
    __tablename__ = "transferencia"

    id_transferencia: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    data: str = ""  # AAAA-MM-DD
    produto: str = ""
    unidade: str = ""
    quantidade: float = 0.0
    id_origem: Optional[int] = Field(default=None)
    origem: str = ""  # nome do local (cópia para exibição)
    id_destino: Optional[int] = Field(default=None)
    destino: str = ""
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
    local_ativo: str = ""  # nome da chave de rateio (cópia para exibição e filtros)
    id_chave: Optional[int] = Field(default=None)  # ChaveRateio
    # Snapshot da divisão no lançamento: [{"id_lavoura": int, "pct": float}]; vazio = administrativo
    rateio: List[dict] = Field(default_factory=list, sa_column=Column(JSON))
    id_safra: Optional[int] = Field(default=None)  # obrigatória quando a chave é de Produção
    safra: str = ""  # nome da safra (cópia para exibição)


class ChaveRateio(SQLModel, table=True):
    """Destino de um custo: lavouras com % (Produção) ou local administrativo (sem lavouras).

    Custos de Produção entram no custo de produção das lavouras; custos Administrativos
    (Galpão, Casa, Sítio...) entram apenas na análise de custo global (indireto).
    """
    __tablename__ = "chave_rateio"

    id_chave: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, primary_key=True, autoincrement=True),
    )
    nome: str = ""
    tipo: str = "Administrativo"  # "Produção" | "Administrativo"
    # [{"id_lavoura": int, "pct": float}] — soma 100; todas as lavouras da mesma cultura
    rateio: List[dict] = Field(default_factory=list, sa_column=Column(JSON))
    ativa: bool = True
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
