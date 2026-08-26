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
pdf.cell(0, 7, 'Sistema de Gestao Financeira Rural  |  Reflex + PostgreSQL',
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
    'no Oracle Cloud Always Free. Utilizamos uma VM ARM Ampere A1 (2 OCPUs, 8GB RAM), o banco '
    'de dados Neon PostgreSQL ja configurado no projeto, nginx como proxy reverso com suporte a '
    'WebSocket, e SSL gratuito via Lets Encrypt.'
)

pdf.atencao(
    'O projeto ja utiliza banco Neon PostgreSQL. Nao e necessario instalar PostgreSQL na VM, '
    'o que simplifica significativamente o setup inicial.'
)

# ── PRE-REQUISITOS ─────────────────────────────────────────────────────────────
pdf.h2('Pre-Requisitos')
pdf.li('Conta no Oracle Cloud (requer cartao de credito para verificacao - nao gera cobranças)')
pdf.li('Dominio proprio (ex: gestaofarma.com.br) - necessario para HTTPS - custo aprox. R$50/ano')
pdf.li('Repositorio git acessivel (GitHub, GitLab, etc.)')
pdf.li('Variaveis de ambiente disponiveis: DATABASE_URL (Neon), ADMIN_PASSWORD, ANTHROPIC_API_KEY')
pdf.ln(2)

# ── PARTE 1 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 1 - Conta e VM no Oracle Cloud')

pdf.h3('1.1  Criar conta Oracle Cloud')
pdf.li('Acesse cloud.oracle.com e clique em "Start for free"')
pdf.li('Preencha os dados pessoais e informe o cartao de credito (verificacao, sem cobranças)')
pdf.li('Apos aprovacao (minutos a horas), acesse o Console Oracle')
pdf.ln(2)

pdf.h3('1.2  Criar a VM ARM Ampere A1 (Always Free)')
pdf.li('No Console: Compute > Instances > Create Instance')
pdf.li('Name: gestao-rural')
pdf.li('Image: Ubuntu 22.04 LTS (Canonical)')
pdf.li('Shape: VM.Standard.A1.Flex  (OBRIGATORIO para ser gratuito)')
pdf.li('OCPUs: 2  |  Memory: 8GB  (dentro do limite de 4 OCPUs / 24GB gratis)')
pdf.li('Add SSH Keys: fazer upload da chave publica (~/.ssh/id_rsa.pub)')
pdf.li('Boot Volume: 50GB (padrao)')
pdf.li('Clicar em Create e aguardar a VM ficar com status Running')
pdf.ln(2)

pdf.h3('1.3  Abrir portas no firewall Oracle (DOIS niveis)')
pdf.atencao(
    'A Oracle tem DUAS camadas de firewall independentes. Ambas precisam ser configuradas '
    'ou as portas 80 e 443 nao serao acessiveis externamente mesmo apos configurar o Ubuntu.'
)

pdf.p('Camada 1 - Security List (nivel VCN):')
pdf.li('Networking > Virtual Cloud Networks > sua VCN > Security Lists')
pdf.li('Clique na Security List padrao > Add Ingress Rules')
pdf.li('Adicione as duas regras abaixo:')
pdf.ln(2)

pdf.tabela(
    ['Source CIDR', 'Protocol', 'Destination Port'],
    [
        ['0.0.0.0/0', 'TCP', '80  (HTTP)'],
        ['0.0.0.0/0', 'TCP', '443  (HTTPS)'],
    ],
    [70, 50, 50]
)

pdf.p('Camada 2 - Firewall do Ubuntu (iptables): sera configurada na Parte 2, via SSH.')

# ── PARTE 2 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 2 - Configuracao Inicial do Servidor')
pdf.p('O IP publico da VM aparece na pagina de detalhes da instancia no Console Oracle.')
pdf.code(['ssh ubuntu@<IP_DA_VM>'])

pdf.h3('2.1  Atualizar o sistema')
pdf.code(['sudo apt update && sudo apt upgrade -y'])

pdf.h3('2.2  Abrir portas no firewall do Ubuntu (iptables)')
pdf.code([
    'sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT',
    'sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT',
    'sudo netfilter-persistent save',
])

pdf.h3('2.3  Instalar dependencias do sistema')
pdf.code([
    'sudo apt install -y python3 python3-pip python3-venv git \\',
    '                    nginx certbot python3-certbot-nginx',
])

pdf.h3('2.4  Instalar dependencias do pdfplumber (leitura de notas fiscais)')
pdf.code(['sudo apt install -y libpoppler-cpp-dev'])

# ── PARTE 3 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 3 - Deploy da Aplicacao')

pdf.h3('3.1  Clonar o repositorio')
pdf.code([
    'cd /home/ubuntu',
    'git clone https://github.com/SEU_USUARIO/SEU_REPO.git gestao_rural',
    'cd gestao_rural',
])

pdf.h3('3.2  Criar ambiente virtual e instalar dependencias Python')
pdf.code([
    'python3 -m venv .venv',
    'source .venv/bin/activate',
    'pip install -r requirements.txt',
])

pdf.h3('3.3  Configurar variaveis de ambiente')
pdf.p('Crie um arquivo de configuracao seguro fora do repositorio git:')
pdf.code(['sudo nano /etc/gestao_rural.env'])

pdf.p('Conteudo do arquivo (substitua pelos valores reais):')
pdf.code([
    'DATABASE_URL=postgresql://usuario:senha@host.neon.tech/gestao_rural?sslmode=require',
    'ADMIN_PASSWORD=sua_senha_forte_aqui',
    'ANTHROPIC_API_KEY=sk-ant-api03-...',
])

pdf.p('Restrinja o acesso ao arquivo (somente root pode ler):')
pdf.code(['sudo chmod 600 /etc/gestao_rural.env'])

pdf.h3('3.4  Executar migracoes do banco de dados')
pdf.code([
    'source .venv/bin/activate',
    'export $(sudo cat /etc/gestao_rural.env | xargs)',
    'alembic upgrade head',
])

pdf.h3('3.5  Teste manual da aplicacao')
pdf.code([
    'source .venv/bin/activate',
    'export $(sudo cat /etc/gestao_rural.env | xargs)',
    'reflex run --env prod',
])
pdf.p('Se a aplicacao subir sem erros, pressione Ctrl+C e prossiga para a Parte 4.')

# ── PARTE 4 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 4 - Servico systemd (Auto-Start e Auto-Restart)')
pdf.p(
    'O systemd garante que a aplicacao suba automaticamente apos reinicializacoes da VM '
    'e se reinicie sozinha em caso de falha, sem necessidade de intervencao manual.'
)

pdf.code(['sudo nano /etc/systemd/system/gestao_rural.service'])

pdf.p('Conteudo completo do arquivo:')
pdf.code([
    '[Unit]',
    'Description=Gestao Rural - Reflex App',
    'After=network.target',
    'Wants=network-online.target',
    '',
    '[Service]',
    'Type=simple',
    'User=ubuntu',
    'WorkingDirectory=/home/ubuntu/gestao_rural',
    'EnvironmentFile=/etc/gestao_rural.env',
    'ExecStart=/home/ubuntu/gestao_rural/.venv/bin/reflex run --env prod',
    'Restart=always',
    'RestartSec=5',
    'StandardOutput=journal',
    'StandardError=journal',
    '',
    '[Install]',
    'WantedBy=multi-user.target',
])

pdf.p('Ativar e iniciar o servico:')
pdf.code([
    'sudo systemctl daemon-reload',
    'sudo systemctl enable gestao_rural',
    'sudo systemctl start gestao_rural',
])

pdf.p('Verificar se esta rodando corretamente:')
pdf.code(['sudo systemctl status gestao_rural'])

# ── PARTE 5 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 5 - Nginx (Proxy Reverso + WebSocket)')
pdf.p(
    'O Reflex utiliza duas portas internas: 3000 (frontend Next.js) e 8000 (backend Python). '
    'O nginx recebe as requisicoes publicas na porta 443 (HTTPS) e as distribui corretamente, '
    'incluindo as conexoes WebSocket sem as quais o Reflex nao funciona.'
)

pdf.code(['sudo nano /etc/nginx/sites-available/gestao_rural'])

pdf.p('Conteudo completo (substitua SEU_DOMINIO.com.br pelo dominio real):')
pdf.code([
    'server {',
    '    listen 80;',
    '    server_name SEU_DOMINIO.com.br;',
    '',
    '    # Frontend - Next.js',
    '    location / {',
    '        proxy_pass          http://127.0.0.1:3000;',
    '        proxy_set_header    Host $host;',
    '        proxy_set_header    X-Real-IP $remote_addr;',
    '        proxy_set_header    X-Forwarded-For $proxy_add_x_forwarded_for;',
    '        proxy_set_header    X-Forwarded-Proto $scheme;',
    '    }',
    '',
    '    # Backend WebSocket - essencial para o Reflex funcionar',
    '    location /_event {',
    '        proxy_pass          http://127.0.0.1:8000/_event;',
    '        proxy_http_version  1.1;',
    '        proxy_set_header    Upgrade $http_upgrade;',
    '        proxy_set_header    Connection "upgrade";',
    '        proxy_set_header    Host $host;',
    '        proxy_read_timeout  86400;',
    '    }',
    '',
    '    # Upload de arquivos (notas fiscais e extratos)',
    '    location /_upload {',
    '        proxy_pass          http://127.0.0.1:8000/_upload;',
    '        proxy_set_header    Host $host;',
    '        client_max_body_size 20M;',
    '    }',
    '}',
])

pdf.p('Ativar a configuracao e recarregar o nginx:')
pdf.code([
    'sudo ln -s /etc/nginx/sites-available/gestao_rural /etc/nginx/sites-enabled/',
    'sudo nginx -t',
    'sudo systemctl reload nginx',
])

# ── PARTE 6 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 6 - DNS e SSL/HTTPS')

pdf.h3('6.1  Apontar o dominio para a VM')
pdf.p('No painel do seu registrador de dominio, crie um registro DNS do tipo A:')
pdf.code([
    'Tipo:   A',
    'Nome:   @  (ou www)',
    'Valor:  <IP_PUBLICO_DA_VM>',
    'TTL:    3600',
])
pdf.p('Aguarde a propagacao do DNS antes do proximo passo (entre 5 minutos e 2 horas).')

pdf.h3('6.2  Emitir certificado SSL gratuito via Lets Encrypt')
pdf.code(['sudo certbot --nginx -d SEU_DOMINIO.com.br'])
pdf.p(
    'O certbot modifica automaticamente o arquivo nginx para usar HTTPS e redirecionar '
    'todo o trafego HTTP para HTTPS. O certificado e renovado automaticamente a cada 90 dias.'
)
pdf.p('Verificar que a renovacao automatica esta ativa:')
pdf.code(['sudo systemctl status certbot.timer'])

# ── PARTE 7 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 7 - Configurar URL da API no Reflex')
pdf.p(
    'O Reflex precisa conhecer o endereco publico do servidor para que as conexoes WebSocket '
    'do navegador apontem corretamente para o backend. Edite o arquivo rxconfig.py '
    'no ambiente de desenvolvimento local:'
)

pdf.code([
    'config = rx.Config(',
    '    app_name="gestao_rural",',
    '    db_url=os.environ.get("DATABASE_URL", "sqlite:///gestao_rural.db"),',
    '    api_url="https://SEU_DOMINIO.com.br",  # <- adicionar esta linha',
    '    plugins=[',
    '        rx.plugins.RadixThemesPlugin(...),',
    '        rx.plugins.SitemapPlugin(),',
    '    ],',
    ')',
])

pdf.p('Faca commit desta mudanca, push para o repositorio, e depois atualize a VM (ver Parte 8).')

# ── PARTE 8 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 8 - Fluxo de Atualizacao (Uso Diario)')
pdf.p(
    'Cada vez que quiser publicar uma nova versao do codigo, execute os seguintes '
    'comandos na VM via SSH. O processo leva menos de 1 minuto.'
)

pdf.code([
    '# 1. Conectar na VM',
    'ssh ubuntu@<IP_DA_VM>',
    '',
    '# 2. Atualizar o codigo',
    'cd /home/ubuntu/gestao_rural',
    'git pull',
    '',
    '# 3. Ativar ambiente virtual',
    'source .venv/bin/activate',
    '',
    '# 4. Se houver novas dependencias no requirements.txt',
    'pip install -r requirements.txt',
    '',
    '# 5. Se houver novas migracoes de banco de dados',
    'export $(sudo cat /etc/gestao_rural.env | xargs)',
    'alembic upgrade head',
    '',
    '# 6. Reiniciar a aplicacao',
    'sudo systemctl restart gestao_rural',
])

# ── PARTE 9 ────────────────────────────────────────────────────────────────────
pdf.h2('Parte 9 - Logs e Monitoramento')

pdf.p('Acompanhar logs em tempo real:')
pdf.code([
    '# Logs da aplicacao Reflex',
    'sudo journalctl -u gestao_rural -f',
    '',
    '# Logs de erro do nginx',
    'sudo tail -f /var/log/nginx/error.log',
    '',
    '# Logs de acesso do nginx',
    'sudo tail -f /var/log/nginx/access.log',
])

pdf.p('Verificar status dos servicos:')
pdf.code([
    'sudo systemctl status gestao_rural',
    'sudo systemctl status nginx',
])

pdf.p('Liberar espaco em disco limpando logs antigos (manutencao anual):')
pdf.code(['sudo journalctl --vacuum-time=30d'])

# ── RESUMO ─────────────────────────────────────────────────────────────────────
pdf.h2('Resumo - Quando e Necessaria Intervencao Manual')
pdf.tabela(
    ['Situacao', 'Automatico?', 'Acao necessaria'],
    [
        ['App crasha', 'SIM (systemd)', 'journalctl -u gestao_rural'],
        ['VM reinicia (Oracle)', 'SIM (systemd)', 'Nenhuma'],
        ['SSL expira (90 dias)', 'SIM (certbot)', 'sudo certbot renew'],
        ['Novo deploy de codigo', 'NAO', 'git pull + systemctl restart'],
        ['Nova dep. requirements.txt', 'NAO', 'pip install -r requirements.txt'],
        ['Migracao de banco', 'NAO', 'alembic upgrade head'],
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
        ['Dominio .com.br', '~R$ 4', '~R$ 50'],
        ['TOTAL', '~R$ 4', '~R$ 50'],
    ],
    [90, 40, 40]
)

# ── SALVAR ─────────────────────────────────────────────────────────────────────
output_path = 'D:/Profissional/Projetos Python/Claude_01/Guia_Deploy_Oracle_Cloud.pdf'
pdf.output(output_path)
print(f'PDF gerado com sucesso: {output_path}')
