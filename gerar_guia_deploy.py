from fpdf import FPDF, XPos, YPos


class PDF(FPDF):

    def footer(self):
        self.set_y(-15)
        self.set_font('Helvetica', 'I', 8)
        self.set_text_color(128, 128, 128)
        self.cell(0, 10, f'Pagina {self.page_no()}', align='C')
        self.set_text_color(0, 0, 0)

    def h1(self, texto):
        self.set_font('Helvetica', 'B', 18)
        self.set_fill_color(25, 70, 140)
        self.set_text_color(255, 255, 255)
        self.cell(0, 14, texto, fill=True, align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)

    def h2(self, texto):
        self.ln(4)
        self.set_font('Helvetica', 'B', 12)
        self.set_fill_color(25, 70, 140)
        self.set_text_color(255, 255, 255)
        self.cell(0, 9, texto, fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)
        self.ln(2)

    def h3(self, texto):
        self.ln(2)
        self.set_font('Helvetica', 'B', 10)
        self.set_text_color(25, 70, 140)
        self.cell(0, 7, texto, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)
        self.ln(1)

    def p(self, texto):
        self.set_font('Helvetica', '', 10)
        self.set_x(self.l_margin)
        self.multi_cell(0, 6, texto, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)

    def li(self, texto):
        self.set_font('Helvetica', '', 10)
        self.set_x(self.l_margin)
        self.multi_cell(0, 6, f'  - {texto}', new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def code(self, linhas):
        self.set_font('Courier', '', 8)
        self.set_fill_color(245, 245, 245)
        self.set_draw_color(200, 200, 200)
        lm = self.l_margin
        w = self.epw
        lh = 5
        pad = 3
        total_h = len(linhas) * lh + pad * 2
        if self.get_y() + total_h > self.page_break_trigger:
            self.add_page()
        y0 = self.get_y()
        self.rect(lm, y0, w, total_h, 'DF')
        for i, linha in enumerate(linhas):
            self.set_xy(lm + pad, y0 + pad + i * lh)
            self.cell(w - pad * 2, lh, linha)
        self.set_y(y0 + total_h + 3)
        self.set_x(lm)
        self.set_draw_color(0, 0, 0)

    def tabela(self, headers, rows, widths):
        self.set_font('Helvetica', 'B', 9)
        self.set_fill_color(25, 70, 140)
        self.set_text_color(255, 255, 255)
        for i, h in enumerate(headers):
            self.cell(widths[i], 7, h, border=1, fill=True, align='C')
        self.ln()
        self.set_text_color(0, 0, 0)
        for j, row in enumerate(rows):
            if j % 2 == 0:
                self.set_fill_color(240, 245, 255)
            else:
                self.set_fill_color(255, 255, 255)
            self.set_font('Helvetica', '', 9)
            for i, c in enumerate(row):
                self.cell(widths[i], 6, c, border=1, fill=True)
            self.ln()
        self.ln(3)

    def atencao(self, texto):
        self.set_font('Helvetica', 'B', 9)
        self.set_fill_color(255, 243, 205)
        self.set_draw_color(200, 150, 0)
        self.set_text_color(133, 100, 0)
        self.set_x(self.l_margin)
        self.multi_cell(0, 6, f'ATENCAO: {texto}', border=1, fill=True,
                        new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)
        self.set_draw_color(0, 0, 0)
        self.ln(3)



# ──────────────────────────────────────────────────────────────────────────────
# CRIAR PDF
# ──────────────────────────────────────────────────────────────────────────────
pdf = PDF()
pdf.set_margins(20, 20, 20)
pdf.set_auto_page_break(auto=True, margin=20)
pdf.add_page()

# ── TITULO ────────────────────────────────────────────────────────────────────
pdf.ln(10)
pdf.h1('Guia de Deploy - Oracle Cloud Always Free')
pdf.ln(3)
pdf.set_font('Helvetica', 'I', 11)
pdf.set_text_color(60, 60, 60)
pdf.cell(0, 7, 'Sistema de Gestao Financeira Rural  |  Reflex 0.9 + Neon PostgreSQL',
         align='C', new_x=XPos.LMARGIN, new_y=YPos.NEXT)
pdf.set_text_color(0, 0, 0)
pdf.ln(8)

pdf.set_draw_color(25, 70, 140)
pdf.set_line_width(0.5)
pdf.line(20, pdf.get_y(), 190, pdf.get_y())
pdf.set_line_width(0.2)
pdf.set_draw_color(0, 0, 0)
pdf.ln(8)

pdf.p(
    'Este guia descreve o processo completo para hospedar o Sistema de Gestao Financeira Rural '
    'no Oracle Cloud Always Free: uma VM Ubuntu ARM Ampere A1, o banco Neon PostgreSQL ja usado '
    'no desenvolvimento, nginx como proxy reverso com suporte a WebSocket e SSL gratuito via '
    'Lets Encrypt.'
)

pdf.atencao(
    'Em modo producao (reflex run --env prod) o Reflex 0.9 serve frontend E backend na MESMA '
    'porta (3000). Nao existe mais a separacao 3000 (frontend) / 8000 (backend) do modo dev. '
    'O nginx deve encaminhar TUDO para a porta 3000.'
)

# ── PRE-REQUISITOS ─────────────────────────────────────────────────────────────
pdf.h2('Pre-Requisitos')
pdf.li('Conta no Oracle Cloud (cartao de credito exigido para verificacao)')
pdf.li('Dominio proprio - necessario para HTTPS (o teste inicial pode ser feito pelo IP)')
pdf.li('Repositorio: https://github.com/nhbsantana/Claude_01.git')
pdf.li('Valores das variaveis: DATABASE_URL (Neon), ADMIN_PASSWORD, ANTHROPIC_API_KEY')
pdf.li('Windows 10/11 com OpenSSH (ja incluso - comando ssh no PowerShell)')
pdf.ln(2)

pdf.h3('Conta Always Free x Pay As You Go')
pdf.p(
    'Contas no plano "Always Free" (totalmente gratuito) costumam receber "Out of capacity" ao '
    'criar a VM ARM A1, porque disputam uma reserva limitada de maquinas. Se isso acontecer '
    'repetidamente, faca o upgrade da conta para "Pay As You Go" (Billing & Cost Management > '
    'Upgrade and Manage Payment). Na pratica, foi isso que permitiu criar a instancia deste '
    'projeto.'
)
pdf.li('Os recursos Always Free continuam gratuitos apos o upgrade (A1 ate 4 OCPUs / 24 GB RAM, '
       'ate 200 GB de disco no total).')
pdf.li('So ha cobranca pelo que ultrapassar esses limites - com a configuracao deste guia, o '
       'custo esperado e zero ou minimo.')
pdf.li('A Oracle pode fazer uma pre-autorizacao temporaria no cartao durante o upgrade.')
pdf.li('Recomendado: criar um alerta de orcamento (Billing > Budgets) de, por exemplo, US$ 1, '
       'para ser avisado por e-mail de qualquer cobranca inesperada.')
pdf.ln(2)

# ── PARTE 1 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 1 - VM no Oracle Cloud')

pdf.h3('1.1  Criar a VM (Compute > Instancias > Criar instancia)')
pdf.li('Nome: gestao-rural')
pdf.li('Imagem: Canonical Ubuntu 24.04 (o padrao da Oracle e Oracle Linux - TROCAR)')
pdf.li('Shape: VM.Standard.A1.Flex (Ampere ARM) - 2 OCPUs / 8 GB (limite gratis: 4 / 24 GB)')
pdf.li('Rede: sub-rede PUBLICA com "Atribuir endereco IPv4 publico" marcado')
pdf.li('Chaves SSH: ver a explicacao abaixo (Opcao A ou Opcao B)')
pdf.li('Volume de inicializacao: padrao (~47 GB)')
pdf.ln(2)
pdf.p(
    'Se aparecer "Out of capacity" para o A1, tente outro Availability Domain, repita mais '
    'tarde ou faca o upgrade para Pay As You Go (ver Pre-Requisitos).'
)
pdf.p(
    'Se a VM ja foi criada com Oracle Linux (usuario opc, comandos dnf/firewalld), os comandos '
    'deste guia NAO servem como estao. Confira com: cat /etc/os-release'
)

pdf.h3('1.2  Entendendo as chaves SSH')
pdf.p(
    'A Oracle nao usa senha para entrar na VM: o acesso e feito com um PAR de chaves. A chave '
    'PUBLICA fica gravada dentro da VM (funciona como uma fechadura). A chave PRIVADA fica so '
    'no seu computador (e a chave que abre essa fechadura). Quem tiver a chave privada entra '
    'na VM - por isso ela nunca deve ser compartilhada nem enviada a ninguem.'
)
pdf.p('Na tela de criacao da instancia, secao "Add SSH keys", ha duas formas de fazer isso:')
pdf.tabela(
    ['', 'Opcao A - Chave do Windows', 'Opcao B - Chave da Oracle'],
    [
        ['Quem gera o par', 'Voce, no seu PC (ssh-keygen)', 'A Oracle, no navegador'],
        ['Na tela da Oracle', 'Colar a chave publica', '"Generate a key pair for me"'],
        ['Chave privada', '~/.ssh/id_ed25519 ou id_rsa', 'Arquivo ssh-key-*.key baixado'],
        ['Se perder a privada', 'Sem acesso a VM', 'Sem acesso a VM'],
        ['Vantagem', 'Reaproveita a chave do PC', 'Nao exige nada previo'],
    ],
    [34, 68, 68]
)
pdf.atencao(
    'Nas duas opcoes, a chave publica e cadastrada na VM SOMENTE na criacao. Na Opcao B, o '
    'download da chave privada so e oferecido nesse momento - a Oracle nao guarda copia.'
)

pdf.h3('1.3  Liberar portas 80 e 443 na Security List (firewall da VCN)')
pdf.atencao(
    'A Oracle tem DUAS camadas de firewall: a Security List (nuvem) e o iptables da propria '
    'VM. As duas precisam ser liberadas. A porta 22 (SSH) ja vem liberada por padrao.'
)
pdf.li('Networking > Redes Virtuais na Nuvem > sua VCN > Security Lists > Default Security List')
pdf.li('Adicionar Regras de Entrada (sem estado desmarcado):')
pdf.ln(2)
pdf.tabela(
    ['CIDR de Origem', 'Protocolo IP', 'Porta de Destino'],
    [
        ['0.0.0.0/0', 'TCP', '80  (HTTP)'],
        ['0.0.0.0/0', 'TCP', '443  (HTTPS)'],
    ],
    [70, 50, 50]
)

# ── PARTE 2 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 2 - Conectar via SSH a partir do Windows')
pdf.p(
    'O IP publico aparece em Compute > Instancias > sua instancia > Acesso a instancia. Siga '
    'a Opcao (A ou B) escolhida na criacao da VM. Todos os comandos desta parte sao no '
    'PowerShell do Windows.'
)

# ---- Opcao A
pdf.h3('2.A  Opcao A - Usando a chave do Windows')
pdf.p(
    'Passo 1 - Verificar se voce ja tem um par de chaves. Os arquivos aparecem em pares: o '
    '".pub" e a chave publica, o arquivo de mesmo nome SEM extensao e a privada.'
)
pdf.code(['dir $env:USERPROFILE\\.ssh'])
pdf.p(
    'Passo 2 - Se nao existir nenhum id_ed25519 / id_rsa, gere um par. O ssh-keygen pergunta '
    'onde salvar (Enter aceita o padrao) e uma "passphrase" - uma senha que protege a chave '
    'privada. E opcional, mas recomendada; se definir, guarde-a.'
)
pdf.code(['ssh-keygen -t ed25519'])
pdf.p(
    'Passo 3 - Exibir a chave publica e copiar a linha inteira (comeca com ssh-ed25519 ou '
    'ssh-rsa) para o campo "Paste public keys" da Oracle, na criacao da instancia:'
)
pdf.code(['type $env:USERPROFILE\\.ssh\\id_ed25519.pub'])
pdf.p(
    'Passo 4 - Conectar. Chaves com nome padrao (id_ed25519, id_rsa) sao usadas '
    'automaticamente, sem precisar do -i:'
)
pdf.code(['ssh ubuntu@<IP_DA_VM>'])
pdf.p(
    'Se a chave tiver passphrase, o SSH pede "Enter passphrase for key". Nada aparece na tela '
    'enquanto voce digita - e normal. Esse pedido so surge depois que o servidor aceitou a '
    'chave, entao ele e sinal de que esta tudo certo.'
)
pdf.p(
    'Passo 5 (opcional) - Evitar digitar a passphrase a cada conexao com o ssh-agent do '
    'Windows. Abra o PowerShell COMO ADMINISTRADOR e rode, um por vez:'
)
pdf.code(['Get-Service ssh-agent | Set-Service -StartupType Automatic'])
pdf.code(['Start-Service ssh-agent'])
pdf.p('Depois, em um PowerShell comum (pede a passphrase uma unica vez):')
pdf.code(['ssh-add $env:USERPROFILE\\.ssh\\id_ed25519'])

# ---- Opcao B
pdf.h3('2.B  Opcao B - Usando a chave gerada pela Oracle')
pdf.p(
    'Passo 1 - Na criacao da instancia, marque "Generate a key pair for me" e clique em '
    '"Save private key". O navegador baixa um arquivo ssh-key-AAAA-MM-DD.key para Downloads.'
)
pdf.p('Passo 2 - Mover o .key para a pasta .ssh com um nome simples:')
pdf.code(['mkdir $env:USERPROFILE\\.ssh -Force'])
pdf.code(['move $env:USERPROFILE\\Downloads\\ssh-key-*.key $env:USERPROFILE\\.ssh\\oci_gestao.key'])
pdf.p(
    'Passo 3 - Restringir as permissoes. O OpenSSH recusa chaves que outros usuarios do '
    'Windows podem ler ("UNPROTECTED PRIVATE KEY FILE"). O primeiro comando remove as '
    'permissoes herdadas; o segundo da leitura somente ao seu usuario:'
)
pdf.code(['icacls $env:USERPROFILE\\.ssh\\oci_gestao.key /inheritance:r'])
pdf.code(['icacls $env:USERPROFILE\\.ssh\\oci_gestao.key /grant:r "$($env:USERNAME):(R)"'])
pdf.p('Passo 4 - Conectar, indicando a chave com -i (o nome nao e padrao):')
pdf.code(['ssh -i $env:USERPROFILE\\.ssh\\oci_gestao.key ubuntu@<IP_DA_VM>'])

# ---- Comum
pdf.h3('2.C  Primeira conexao e atalho (ambas as opcoes)')
pdf.p(
    'Na primeira conexao o SSH pergunta "Are you sure you want to continue connecting?". '
    'Digite yes (por extenso). Ele grava a identidade do servidor e nao pergunta de novo. '
    'Conectado, aparece o prompt ubuntu@gestao-rural:~$. Para sair: exit.'
)
pdf.p(
    'Atalho opcional: crie o arquivo C:\\Users\\<voce>\\.ssh\\config (sem extensao). Em '
    'IdentityFile use ~/.ssh/id_ed25519 (Opcao A) ou ~/.ssh/oci_gestao.key (Opcao B):'
)
pdf.code([
    'Host gestao',
    '    HostName <IP_DA_VM>',
    '    User ubuntu',
    '    IdentityFile ~/.ssh/id_ed25519',
])
pdf.p('A partir dai basta: ssh gestao')

# ── PARTE 3 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 3 - Configuracao Inicial do Servidor')
pdf.p(
    'Todos os comandos desta parte sao executados DENTRO da VM (na sessao SSH). O prefixo '
    'sudo executa o comando como administrador; o Ubuntu da Oracle nao pede senha para isso.'
)

pdf.h3('3.1  Atualizar o sistema')
pdf.p(
    'Ao entrar pela primeira vez, a VM costuma avisar "X updates can be applied" e "System '
    'restart required". Primeiro, atualize a lista de pacotes disponiveis:'
)
pdf.code(['sudo apt update'])
pdf.p(
    'Em seguida, instale as atualizacoes (o -y responde "sim" automaticamente). Pode levar '
    'alguns minutos. Se surgir uma tela roxa/azul perguntando sobre servicos a reiniciar ou '
    'sobre manter um arquivo de configuracao, pressione Enter para aceitar o padrao:'
)
pdf.code(['sudo apt upgrade -y'])

pdf.h3('3.2  Ajustar o fuso horario')
pdf.p(
    'A VM vem em UTC (3 horas a frente de Brasilia). O sistema calcula vencimentos e totais '
    'do mes pela data do servidor, entao o fuso precisa ser o de Sao Paulo:'
)
pdf.code(['sudo timedatectl set-timezone America/Sao_Paulo'])

pdf.h3('3.3  Reiniciar a VM')
pdf.p(
    'Necessario para aplicar atualizacoes do kernel. A conexao SSH cai - e normal. Aguarde '
    'cerca de 1 minuto e reconecte (Parte 2):'
)
pdf.code(['sudo reboot'])
pdf.p('Ja reconectado, confira o horario. Deve aparecer com -03:')
pdf.code(['date'])

pdf.h3('3.4  Criar swap de 2 GB')
pdf.p(
    'Swap e uma area do disco usada como memoria extra quando a RAM acaba. Ela evita que a '
    'compilacao do frontend (etapa que mais consome memoria) seja interrompida. Os quatro '
    'comandos abaixo devem ser executados juntos, em sequencia: criam o arquivo de 2 GB, '
    'restringem o acesso ao root, ativam o swap e o registram no /etc/fstab para que '
    'continue ativo apos reinicializacoes.'
)
pdf.code([
    'sudo fallocate -l 2G /swapfile',
    'sudo chmod 600 /swapfile',
    'sudo mkswap /swapfile && sudo swapon /swapfile',
    "echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab",
])
pdf.p('Para conferir - a linha Swap deve mostrar cerca de 2.0Gi de total:')
pdf.code(['free -h'])

pdf.h3('3.5  Liberar as portas 80 e 443 no iptables da VM')
pdf.p(
    'Esta e a segunda camada de firewall (a primeira e a Security List, passo 1.3). A imagem '
    'Ubuntu da Oracle termina a lista de regras (chain INPUT) com uma regra REJECT, que '
    'bloqueia tudo o que nao foi liberado antes dela. As regras sao lidas de cima para baixo, '
    'entao as novas regras precisam entrar ACIMA do REJECT.'
)
pdf.p('Passo 1 - Listar as regras atuais com o numero de cada linha:')
pdf.code(['sudo iptables -L INPUT -n --line-numbers'])
pdf.p('Resultado tipico (a posicao do REJECT pode variar entre imagens):')
pdf.code([
    'num  target  prot opt source     destination',
    '1    ACCEPT  0    --  0.0.0.0/0  0.0.0.0/0  state RELATED,ESTABLISHED',
    '2    ACCEPT  1    --  0.0.0.0/0  0.0.0.0/0',
    '3    ACCEPT  0    --  0.0.0.0/0  0.0.0.0/0',
    '4    ACCEPT  6    --  0.0.0.0/0  0.0.0.0/0  state NEW tcp dpt:22',
    '5    REJECT  0    --  0.0.0.0/0  0.0.0.0/0  reject-with icmp-host-prohibited',
])
pdf.p(
    'A linha 3 ("ACCEPT tudo") parece aberta demais, mas se refere apenas a interface interna '
    '(loopback) - a listagem simples so nao mostra esse detalhe.'
)
pdf.atencao(
    'Anote o NUMERO da linha do REJECT (no exemplo, 5) e use-o no lugar de <N> nos comandos '
    'abaixo. Usar um numero maior colocaria as regras DEPOIS do REJECT e elas nao teriam efeito.'
)
pdf.p('Passo 2 - Inserir a regra da porta 80 (HTTP) na posicao do REJECT, empurrando-o para baixo:')
pdf.code(['sudo iptables -I INPUT <N> -m state --state NEW -p tcp --dport 80 -j ACCEPT'])
pdf.p('Passo 3 - Inserir a regra da porta 443 (HTTPS), tambem na posicao <N>:')
pdf.code(['sudo iptables -I INPUT <N> -m state --state NEW -p tcp --dport 443 -j ACCEPT'])
pdf.p('Passo 4 - Gravar as regras, para que sobrevivam a reinicializacoes:')
pdf.code(['sudo netfilter-persistent save'])
pdf.p('Passo 5 - Conferir: as portas 443 e 80 devem aparecer ACIMA do REJECT:')
pdf.code(['sudo iptables -L INPUT -n --line-numbers'])
pdf.code([
    '4    ACCEPT  ...  tcp dpt:22',
    '5    ACCEPT  ...  tcp dpt:443',
    '6    ACCEPT  ...  tcp dpt:80',
    '7    REJECT  ...  reject-with icmp-host-prohibited',
])

pdf.h3('3.6  Instalar as dependencias do sistema')
pdf.p('O que cada pacote faz:')
pdf.li('python3-venv / python3-pip: ambiente virtual e instalador de pacotes Python')
pdf.li('git: baixar o codigo do repositorio')
pdf.li('unzip / curl: exigidos pelo Reflex para baixar o bun (runtime JS do frontend)')
pdf.li('nginx: servidor web que recebe os acessos externos e repassa para a aplicacao')
pdf.li('certbot / python3-certbot-nginx: emissao e renovacao do certificado HTTPS gratuito')
pdf.ln(2)
pdf.p('Comando unico (a barra invertida no fim da linha apenas continua o comando na proxima):')
pdf.code([
    'sudo apt install -y python3-venv python3-pip git unzip curl \\',
    '                    nginx certbot python3-certbot-nginx',
])

# ── PARTE 4 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 4 - Deploy da Aplicacao')

pdf.h3('4.1  Clonar o repositorio')
pdf.code([
    'cd /home/ubuntu',
    'git clone https://github.com/nhbsantana/Claude_01.git gestao_rural',
    'cd gestao_rural',
])

pdf.h3('4.2  Ambiente virtual e dependencias Python')
pdf.code([
    'python3 -m venv .venv',
    'source .venv/bin/activate',
    'pip install --upgrade pip',
    'pip install -r requirements.txt',
])

pdf.h3('4.3  Variaveis de ambiente')
pdf.p('Arquivo fora do repositorio, legivel apenas pelo root (o systemd le como root):')
pdf.code(['sudo nano /etc/gestao_rural.env'])
pdf.p('Conteudo (valores entre aspas SIMPLES - a URL do Neon contem "&"):')
pdf.code([
    "DATABASE_URL='postgresql://usuario:senha@ep-xxx.sa-east-1.aws.neon.tech/neondb?sslmode=require'",
    "ADMIN_PASSWORD='sua_senha_forte_aqui'",
    "ANTHROPIC_API_KEY='sk-ant-api03-...'",
    "REFLEX_API_URL='http://<IP_DA_VM>'",
])
pdf.code(['sudo chmod 600 /etc/gestao_rural.env'])
pdf.p(
    'REFLEX_API_URL e o endereco publico que o navegador usa para abrir o WebSocket. O Reflex '
    'le automaticamente qualquer variavel REFLEX_<CAMPO>, entao NAO e preciso editar o '
    'rxconfig.py. Comecamos pelo IP (teste) e trocamos para https://dominio na Parte 7.'
)

pdf.h3('4.4  Schema do banco de dados')
pdf.p(
    'O projeto nao usa Alembic. init_db() roda em todo boot da aplicacao e cria tabelas novas. '
    'O banco Neon e o mesmo do desenvolvimento, entao no primeiro deploy o schema ja existe. '
    'Renomear/remover colunas exige SQL manual no Neon (Console Neon > SQL Editor) ANTES de '
    'reiniciar o servico com o codigo novo.'
)

pdf.h3('4.5  Teste manual')
pdf.code([
    'set -a; source <(sudo cat /etc/gestao_rural.env); set +a',
    'reflex run --env prod --backend-host 127.0.0.1',
])
pdf.p(
    'A primeira execucao baixa o bun e compila o frontend - leva alguns minutos. Quando '
    'aparecer "App running", abra OUTRA sessao SSH e teste:'
)
pdf.code(['curl -I http://127.0.0.1:3000    # esperado: HTTP/1.1 200 OK'])
pdf.p('Funcionando, volte a primeira sessao, pressione Ctrl+C e siga para a Parte 5.')

# ── PARTE 5 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 5 - Servico systemd (Auto-Start e Auto-Restart)')
pdf.code(['sudo nano /etc/systemd/system/gestao_rural.service'])
pdf.code([
    '[Unit]',
    'Description=Gestao Rural - Reflex App',
    'Wants=network-online.target',
    'After=network-online.target',
    '',
    '[Service]',
    'Type=simple',
    'User=ubuntu',
    'WorkingDirectory=/home/ubuntu/gestao_rural',
    'EnvironmentFile=/etc/gestao_rural.env',
    '# Limpa a pasta temporaria do Vite que pode sobrar de uma queda',
    'ExecStartPre=/bin/rm -rf /home/ubuntu/gestao_rural/.web/node_modules/.vite-temp',
    'ExecStart=/home/ubuntu/gestao_rural/.venv/bin/reflex run --env prod --backend-host 127.0.0.1',
    'Restart=always',
    'RestartSec=5',
    'TimeoutStopSec=20',
    '',
    '[Install]',
    'WantedBy=multi-user.target',
])
pdf.code([
    'sudo systemctl daemon-reload',
    'sudo systemctl enable --now gestao_rural',
    'sudo journalctl -u gestao_rural -f     # acompanhar ate "App running" (Ctrl+C sai)',
])
pdf.p(
    '--backend-host 127.0.0.1 faz a aplicacao escutar apenas localmente: o unico acesso '
    'externo e pelo nginx.'
)
pdf.p(
    'ExecStartPre roda antes de cada inicio (inclusive os reinicios automaticos do '
    'Restart=always) e remove a pasta temporaria do Vite. Se ela sobrar de uma execucao '
    'interrompida, a compilacao do frontend pode falhar com "EEXIST ... .vite-temp". Assim o '
    'servico se recupera sozinho, sem intervencao manual.'
)

# ── PARTE 6 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 6 - Nginx (Proxy Reverso + WebSocket)')
pdf.code(['sudo nano /etc/nginx/sites-available/gestao_rural'])
pdf.p('Conteudo (server_name _ aceita acesso pelo IP; o dominio entra na Parte 7):')
pdf.code([
    'map $http_upgrade $connection_upgrade {',
    '    default upgrade;',
    "    ''      close;",
    '}',
    '',
    'server {',
    '    listen 80;',
    '    server_name _;',
    '    client_max_body_size 20M;   # upload de notas fiscais e extratos',
    '',
    '    location / {',
    '        proxy_pass          http://127.0.0.1:3000;',
    '        proxy_http_version  1.1;',
    '        proxy_set_header    Upgrade $http_upgrade;',
    '        proxy_set_header    Connection $connection_upgrade;',
    '        proxy_set_header    Host $host;',
    '        proxy_set_header    X-Real-IP $remote_addr;',
    '        proxy_set_header    X-Forwarded-For $proxy_add_x_forwarded_for;',
    '        proxy_set_header    X-Forwarded-Proto $scheme;',
    '        proxy_read_timeout  86400;',
    '    }',
    '}',
])
pdf.code([
    'sudo rm /etc/nginx/sites-enabled/default',
    'sudo ln -s /etc/nginx/sites-available/gestao_rural /etc/nginx/sites-enabled/',
    'sudo nginx -t && sudo systemctl reload nginx',
])
pdf.p('Teste no navegador: http://<IP_DA_VM> deve abrir a pagina inicial do sistema.')
pdf.atencao(
    'Pelo IP a conexao NAO e criptografada. Use apenas para confirmar que a pagina abre; '
    'evite fazer login com a senha de admin antes de ativar o HTTPS.'
)

# ── PARTE 7 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 7 - Dominio e HTTPS')

pdf.h3('7.1  Apontar o dominio para a VM')
pdf.p('No painel do registrador (ex: Registro.br), crie um registro DNS:')
pdf.code([
    'Tipo:   A',
    'Nome:   @  (ou um subdominio, ex: gestao)',
    'Valor:  <IP_DA_VM>',
])
pdf.p('Confirme a propagacao no PowerShell antes de seguir:  nslookup SEU_DOMINIO.com.br')

pdf.h3('7.2  Colocar o dominio no nginx')
pdf.p('Em /etc/nginx/sites-available/gestao_rural troque "server_name _;" por:')
pdf.code([
    'server_name SEU_DOMINIO.com.br;',
])
pdf.code(['sudo nginx -t && sudo systemctl reload nginx'])

pdf.h3('7.3  Emitir o certificado Lets Encrypt')
pdf.code(['sudo certbot --nginx -d SEU_DOMINIO.com.br'])
pdf.p(
    'O certbot adiciona o bloco HTTPS ao nginx e redireciona HTTP para HTTPS. A renovacao e '
    'automatica (certbot.timer).'
)

pdf.h3('7.4  Apontar o Reflex para o endereco HTTPS')
pdf.code(['sudo nano /etc/gestao_rural.env'])
pdf.code(["REFLEX_API_URL='https://SEU_DOMINIO.com.br'"])
pdf.code(['sudo systemctl restart gestao_rural'])
pdf.p(
    'Sem este passo a pagina abre, mas fica sem resposta (o navegador tenta o WebSocket no '
    'endereco antigo). Aguarde o rebuild (journalctl) e acesse https://SEU_DOMINIO.com.br.'
)

# ── PARTE 8 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 8 - Fluxo de Atualizacao (Uso Diario)')
pdf.code([
    '# 1. Conectar na VM',
    'ssh gestao',
    '',
    '# 2. Atualizar o codigo',
    'cd /home/ubuntu/gestao_rural',
    'git pull',
    '',
    '# 3. Se o requirements.txt mudou',
    'source .venv/bin/activate && pip install -r requirements.txt',
    '',
    '# 4. Se o codigo novo renomeou/removeu coluna: rodar o SQL no Neon AGORA',
    '',
    '# 5. Reiniciar (init_db() aplica tabelas novas; o frontend e recompilado)',
    'sudo systemctl restart gestao_rural',
    'sudo journalctl -u gestao_rural -f',
])

# ── PARTE 9 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 9 - Logs e Diagnostico')
pdf.code([
    'sudo journalctl -u gestao_rural -f        # logs da aplicacao',
    'sudo journalctl -u gestao_rural -n 200    # ultimas 200 linhas',
    'sudo tail -f /var/log/nginx/error.log     # erros do nginx',
    'sudo systemctl status gestao_rural nginx',
    'free -h && df -h                          # memoria e disco',
])
pdf.tabela(
    ['Sintoma', 'Causa provavel'],
    [
        ['SSH: Permission denied (publickey)', 'Usuario errado (ubuntu x opc) ou chave errada'],
        ['SSH: UNPROTECTED PRIVATE KEY', 'Permissoes do .key - refazer o passo 2.B'],
        ['SSH: Connection timed out', 'VM sem IP publico ou regra da porta 22 removida'],
        ['Site nao abre pelo IP', 'Security List ou iptables sem a porta 80 (1.3 / 3.5)'],
        ['502 Bad Gateway', 'App ainda compilando ou caiu - ver journalctl'],
        ['EEXIST ... .vite-temp', 'Conferir ExecStartPre no servico (Parte 5)'],
        ['Pagina abre mas nao responde', 'REFLEX_API_URL incorreta (passo 7.4)'],
        ['Erro DATABASE_URL nao definida', '/etc/gestao_rural.env ausente ou com erro'],
    ],
    [75, 95]
)

# ── RESUMO ─────────────────────────────────────────────────────────────────────
pdf.h2('Resumo - Quando e Necessaria Intervencao Manual')
pdf.tabela(
    ['Situacao', 'Automatico?', 'Acao necessaria'],
    [
        ['App crasha', 'SIM (systemd)', 'Ver journalctl se repetir'],
        ['VM reinicia (Oracle)', 'SIM (systemd)', 'Nenhuma'],
        ['SSL expira (90 dias)', 'SIM (certbot)', 'Nenhuma'],
        ['Novo deploy de codigo', 'NAO', 'git pull + systemctl restart'],
        ['Nova dep. requirements.txt', 'NAO', 'pip install -r requirements.txt'],
        ['Tabela/campo novo no banco', 'SIM (init_db)', 'Nenhuma - aplicado no restart'],
        ['Coluna renomeada/removida', 'NAO', 'Rodar SQL manual no Neon'],
        ['Disco cheio de logs', 'NAO', 'journalctl --vacuum-time=30d'],
    ],
    [60, 36, 74]
)

# ── CUSTO FINAL ────────────────────────────────────────────────────────────────
pdf.h2('Custo Final Estimado')
pdf.tabela(
    ['Item', 'Custo Mensal', 'Custo Anual'],
    [
        ['VM Oracle ARM A1 (2 OCPUs, 8GB RAM)', 'Gratuito', 'Gratuito'],
        ['Banco Neon PostgreSQL (tier gratuito)', 'Gratuito', 'Gratuito'],
        ['SSL Lets Encrypt', 'Gratuito', 'Gratuito'],
        ['Dominio .com.br', '~R$ 4', '~R$ 40'],
        ['TOTAL', '~R$ 4', '~R$ 40'],
    ],
    [90, 40, 40]
)

# ── SALVAR ─────────────────────────────────────────────────────────────────────
output_path = 'D:/Profissional/Projetos Python/Claude_01/Guia_Deploy_Oracle_Cloud.pdf'
pdf.output(output_path)
print(f'PDF gerado com sucesso: {output_path}')
