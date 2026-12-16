"""Migração: lista "Local/Ativo" -> chaves de rateio (tabela chave_rateio).

Idempotente: pode ser executado mais de uma vez. Usa DATABASE_URL (Neon).

1. Cria a tabela chave_rateio e as colunas novas de item_nota (id_chave, rateio, id_safra, safra).
2. Cria uma chave Administrativa para cada valor de Local/Ativo existente (opções e itens).
3. Preenche item_nota.id_chave pelo nome.
4. Remove as opções "local_ativo" de classificacao_opcoes (agora geridas em /chaves).

Depois, na página Chaves de Rateio, transforme as chaves de lavoura (ex: "Lavouras_123") em
chaves de Produção e marque "aplicar aos itens já lançados".

Uso:  python scripts/migrar_chaves_rateio.py
"""

import os
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> None:
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        raise SystemExit("DATABASE_URL não definida.")

    from gestao_rural.models import ChaveRateio  # noqa: F401  (registra a tabela no metadata)
    from sqlmodel import SQLModel

    engine = create_engine(db_url)
    SQLModel.metadata.create_all(engine, tables=[ChaveRateio.__table__])

    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE item_nota "
            "ADD COLUMN IF NOT EXISTS id_chave integer, "
            "ADD COLUMN IF NOT EXISTS rateio json, "
            "ADD COLUMN IF NOT EXISTS id_safra integer, "
            "ADD COLUMN IF NOT EXISTS safra varchar NOT NULL DEFAULT ''"
        ))
        conn.execute(text("UPDATE item_nota SET rateio = '[]'::json WHERE rateio IS NULL"))

        nomes = {
            r[0].strip() for r in conn.execute(text(
                "SELECT valor FROM classificacao_opcoes WHERE campo = 'local_ativo' "
                "UNION SELECT local_ativo FROM item_nota WHERE local_ativo IS NOT NULL"
            )) if r[0] and r[0].strip()
        }
        existentes = {r[0] for r in conn.execute(text("SELECT nome FROM chave_rateio"))}
        criadas = sorted(nomes - existentes)
        for nome in criadas:
            conn.execute(text(
                "INSERT INTO chave_rateio (nome, tipo, rateio, ativa, observacao) "
                "VALUES (:nome, 'Administrativo', '[]'::json, true, '')"
            ), {"nome": nome})

        atualizados = conn.execute(text(
            "UPDATE item_nota i SET id_chave = c.id_chave "
            "FROM chave_rateio c "
            "WHERE i.id_chave IS NULL AND trim(i.local_ativo) = c.nome"
        )).rowcount

        removidas = conn.execute(text(
            "DELETE FROM classificacao_opcoes WHERE campo = 'local_ativo'"
        )).rowcount

    print(f"Chaves criadas: {len(criadas)} {criadas}")
    print(f"Itens vinculados a uma chave: {atualizados}")
    print(f"Opções 'local_ativo' removidas de classificacao_opcoes: {removidas}")


if __name__ == "__main__":
    main()
