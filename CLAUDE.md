# Projeto: Sistema de Gestão Financeira Rural

## Visão Geral
Sistema web de controle contábil e financeiro para propriedade rural. O foco é a distinção clara entre o registro contábil (competência) e o fluxo de caixa (pagamentos).

## Stack Técnica
- **Framework:** Reflex (Python)
- **Database:** PostgreSQL
- **Interface:** Reflex Business Analytics Dashboard Template
- **Hashing de Senhas:** `passlib` com bcrypt

## Estrutura de Dados

> Esta seção registra a especificação inicial. O esquema atual está em `gestao_rural/models.py`: o lado contábil virou `Nota` + `Parcela` + `ItemNota`, o financeiro referencia parcelas (`ids_parcela`), e foram criados `Fornecedor`, `Conta`, `Receita`, além dos modelos de produção e estoque descritos mais abaixo.

### 1. Tabela Contábil
- **Campos:** `id_contabil`, `data`, `num_nota`, `fornecedor`, `valor`, `observacao`, `forma_pagamento`, `responsavel`, `reembolsado` (bool), `quitado` (bool - calculado), `ids_financeiro` (JSON list).
- **Classificações (Dropdowns Configuráveis):**
  - `classificacao_1`: Material, Mão-de-obra.
  - `classificacao_2`: Manutenção, Administração, Operação, Investimento.
  - `classificacao_3`: Geral, Segurança, Irrigação, Maquinário, Defensivos, Adubo.
  - `classificacao_4` (`local_ativo`): substituída pelas **chaves de rateio** (ver "Custos por lavoura e safra").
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

### Produção, Colheita e Estoque
Modelos em `gestao_rural/models.py`; regras de cálculo isoladas em `lotes.py` e `estoque_calc.py`.

- **Cadastros base:** `Cultura` (ciclo: `safras_por_ano`, `mes_inicio`, unidade padrão), `Safra` (`inicio`/`fim` em "AAAA-MM", ligada à cultura), `Lavoura` (área, nº de plantas, cultura, `percentual_proprietario` — % da produção que fica com o proprietário, o restante é dos meeiros).
- **Locais de estoque (`LocalEstoque`):** tipos `Próprio`, `Terceiro` e `Secador`. O secador é o estoque temporário pós-colheita.
- **Colheita por lotes (`Lote`, página `/colheita`):**
  - Cada lote vai a um secador (`id_secador`) e lista em `itens` as lavouras de origem (`{"id_lavoura", "sacos", "pct"}`; o `pct` é um snapshot do % da lavoura).
  - Na saída o usuário informa as sacas bruto, a **retenção do secador em sacas** e o **% do proprietário** (sugerido pela média ponderada dos itens, editável).
  - O sistema calcula `sacas_liquido = bruto − retenção` e `sacas_proprietario = líquido × % / 100`.
  - Ao concluir, o lote gera automaticamente uma entrada `Producao` (`id_lote`, `id_safra`) no secador. Essa entrada só pode ser editada ou excluída pela página Colheita.
- **Produtividade por lavoura:** `lotes.distribuir_lote` rateia o lote entre as lavouras pela proporção de sacos (ou pela área, quando faltam os sacos), respeitando o % de cada lavoura.
- **Estoque (página `/estoque`, "Estoque e Vendas"):**
  - O saldo é **derivado**, nunca armazenado: entradas (`Producao`) + `Transferencia` (origem → destino) − `Venda`, por (local, produto, unidade).
  - **Safra por FIFO:** transferências e vendas retiram sempre da safra mais antiga (ordem por `Safra.inicio`; "sem safra" conta como a mais antiga). O produtor nunca informa a safra na venda.
  - Ordem dos eventos no mesmo dia: produção → transferência → venda.
  - Filtros globais da página: Local (inclui secadores), Cultura/Produto e Safra.
  - **Venda adiantada:** só a venda pode deixar o saldo negativo (com aviso). O déficit é coberto pela próxima entrada no local, e a venda passa a ser atribuída à safra que a cobriu.
  - Excluir ou reduzir entradas, lotes ou transferências é bloqueado se algum saldo ficar (mais) negativo.
- **Página Produção (`/producao`):** análise com seleção de safras (ou todo o histórico) e visões por lote, por lavoura e por safra.
- **Exclusões:** sempre com diálogo de confirmação (`components/confirmar.py`). Exclusões de cadastros referenciados (local com lotes ou transferências, lavoura em lotes) são bloqueadas.

### Custos por lavoura e safra (chaves de rateio)
Modelo `ChaveRateio`; regras puras em `custos_calc.py`; página `/chaves` (admin).

- Cada item de nota (`ItemNota`) tem uma **chave de rateio** obrigatória: `id_chave` + `local_ativo` (cópia do nome, usada nos filtros do dashboard).
- **Chave de Produção:** lavouras da **mesma cultura** com **% manual** (soma 100). O botão "Sugerir pela área" só preenche os campos. O item exige **safra** (`id_safra`/`safra`), sempre informada pelo usuário e nunca deduzida da data. As opções são as safras da cultura da chave.
- **Chave Administrativa** (Galpão, Casa, Sítio): sem lavoura e sem safra. É custo indireto: entra na análise de custo global, não no custo de produção.
- O item guarda um **snapshot** do rateio (`ItemNota.rateio`). Alterar a chave só muda os itens antigos se o usuário marcar "aplicar aos itens já lançados".
- Classificação de custo (Investimento/Operação/Manutenção/Administração) continua em `categoria`.
- A exclusão de uma chave em uso fica bloqueada (o usuário pode inativá-la). O mesmo vale para a exclusão de uma lavoura usada em chaves ou em itens.
- Migração aplicada por `scripts/migrar_chaves_rateio.py`, que é idempotente.
- **Próximas etapas:** página de análise de custos (por lavoura/safra/categoria, com custos indiretos opcionais) e análise de retorno sobre investimento. `custos_calc.custo_por_lavoura_safra` já agrega os dados.

### Deploy / Hospedagem
- Alvo: VM Ampere (ARM, Ubuntu 24.04) na Oracle Cloud Free Tier, seguindo `Guia_Deploy_Oracle_Cloud.pdf` (gerado por `gerar_guia_deploy.py`). A Parte 3 do guia já foi concluída; o deploy (Parte 4 em diante) está pendente.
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
