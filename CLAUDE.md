# Projeto: Sistema de Gestão Financeira Rural

## Visão Geral
Sistema web de controle contábil e financeiro para propriedade rural. O foco é a distinção clara entre o registro contábil (competência) e o fluxo de caixa (pagamentos).

## Stack Técnica
- **Framework:** Reflex (Python)
- **Database:** PostgreSQL
- **Interface:** Reflex Business Analytics Dashboard Template
- **Hashing de Senhas:** `passlib` com bcrypt

## Estrutura de Dados

### 1. Tabela Contábil
- **Campos:** `id_contabil`, `data`, `num_nota`, `fornecedor`, `valor`, `observacao`, `forma_pagamento`, `responsavel`, `reembolsado` (bool), `quitado` (bool - calculado), `ids_financeiro` (JSON list).
- **Classificações (Dropdowns Configuráveis):**
  - `classificacao_1`: Material, Mão-de-obra.
  - `classificacao_2`: Manutenção, Administração, Operação, Investimento.
  - `classificacao_3`: Geral, Segurança, Irrigação, Maquinário, Defensivos, Adubo.
  - `classificacao_4`: Lavoura_1, Lavouras_23, Lavouras_123, Galpão, Casa, Sítio.
  - Os valores acima são os padrões inseridos na criação do banco. Novos valores podem ser adicionados/removidos pelo administrador na página de Configurações.

### 2. Tabela Financeiro
- **Campos:** `id_financeiro`, `banco_origem`, `conta`, `valor`, `modalidade` (pix/pagamento), `recebedor`, `ids_contabil` (JSON list).

### 3. Tabela ClassificacaoOpcoes
- **Campos:** `id`, `campo` (ex: "classificacao_1"), `valor` (ex: "Material").
- Usada para popular os dropdowns dinamicamente. Os valores padrão de cada classificação são inseridos no primeiro boot.

### 4. Tabela Usuarios
- **Campos:** `id`, `username`, `senha_hash`, `role` (admin/user), `ativo` (bool).
- O usuário administrador é criado no primeiro boot a partir da variável de ambiente `ADMIN_PASSWORD`. Nunca hardcodar senhas no código-fonte.

## Diretrizes de Implementação

### Relacionamentos
Não utilizar SQL Foreign Keys. Armazenar referências cruzadas como listas de IDs em campos JSON.

### Lógica de Fluxo de Caixa
O campo `quitado` na tabela Contábil deve ser atualizado via lógica de backend sempre que o banco for consultado ou atualizado, comparando a soma dos pagamentos relacionados no Financeiro com o valor do gasto (`valor` na tabela Contábil).

### Autenticação e Autorização
- Página de login obrigatória para acesso ao sistema (dados sensíveis).
- Senhas armazenadas apenas como hash bcrypt via `passlib`. Nunca armazenar senha em texto plano.
- O usuário administrador é criado automaticamente no primeiro boot se não existir, usando `ADMIN_PASSWORD` como variável de ambiente.
- Roles: `admin` (acesso total, gerencia usuários e configurações) e `user` (acesso operacional).
- Página de gerenciamento de usuários acessível apenas pelo `admin`.

### Página de Configurações (apenas admin)
- Gerenciar opções dos dropdowns de classificação (adicionar/remover valores).
- Gerenciar usuários (criar, ativar/desativar, redefinir senha).

### Dashboards
- **Contábil:** Focado em categorias e competência.
- **Financeiro:** Focado em saldo real e saídas por conta bancária.
- **Integração:** Visualizar o descasamento entre o montante total de gastos (Contábil) vs o montante efetivamente pago (Financeiro).
- Filtros e gráficos serão definidos iterativamente após a primeira versão funcional.

### Deploy / Hospedagem
- Alvo: nuvem (plataforma a definir — candidatos: Fly.io ou Railway, ambos com suporte a WebSockets necessário para Reflex).
- Prioridade: baixo custo, com nível razoável de segurança e disponibilidade.
- Credenciais sensíveis (ex: `ADMIN_PASSWORD`, string de conexão do PostgreSQL) gerenciadas exclusivamente via variáveis de ambiente, nunca no código-fonte.

### Banco de Dados (ambiente local e produção)
- **Provedor atual:** [Neon](https://neon.tech) — PostgreSQL serverless, região `sa-east-1` (São Paulo).
- A variável de ambiente `DATABASE_URL` aponta para o Neon mesmo em desenvolvimento local — não há banco SQLite local.
- Migrações de esquema são feitas via SQL direto (ex: `ALTER TABLE`) executado contra o Neon, pois o Reflex não gerencia renomeações de coluna automaticamente.
- O projeto **não usa Alembic**. Tabelas novas são criadas por `init_db()` no boot. O aviso do Reflex "Database is not initialized, run reflex db init first" é esperado e deve ser ignorado — **não rodar `reflex db init`** (ele recria `alembic/`, `alembic.ini` e grava a tabela `alembic_version` no Neon).

## Comportamento do Claude Code
- **Reflex Patterns:** Utilizar `rx.State` para gerenciar a lógica de atualização dos campos calculados (`quitado`).
- **UI:** Seguir estritamente o design do template *Business Analytics Dashboard*.
- **Código:** Código limpo, modular, com tipagem forte (Python `typing`).
- **Segurança:** Nunca expor senhas, tokens ou strings de conexão no código. Sempre usar variáveis de ambiente.
