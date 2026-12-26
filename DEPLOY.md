# Guia de Implantação — Presença Clínica (Linux + Docker)

O Compose incluído inicia uma **demonstração local com dados sintéticos**.
O servidor Flask usa Waitress, PostgreSQL e cifra de software no Linux.
Para avaliar uma instalação conectada, comece pelos [limites do aceite](docs/aceite-seguranca.md).
A amostra de texto está bloqueada em produção.

## 1. Preparar uma demonstração nova

Use Docker com Compose v2, Linux x86-64 e um **volume vazio dedicado**.
Copie `.env.example` para `.env` em pasta privada. No Linux, use `umask 077`
antes da cópia. Guarde cada segredo em local privado. Evite mostrar o terminal
ao gravar a demonstração.

| Variável local | Uso |
| --- | --- |
| `APP_SECRET_KEY` | Gerar 32 bytes aleatórios em hexadecimal e preservar em cofre separado dos dados. |
| `POSTGRES_PASSWORD` | Gerar outro valor hexadecimal para o proprietário do banco local. |
| `APP_DB_PASSWORD` | Gerar valor hexadecimal diferente para a conta `presenca_web`. O Compose monta o DSN de cada processo. |
| `APP_ADMIN_USERNAME` e `APP_ADMIN_PASSWORD` | Credenciais inéditas do primeiro administrador no serviço `prepare`. Depois da configuração inicial, retirar os dois valores e recriar esse serviço. |
| `APP_PUBLISH_PORT` | Porta em loopback, por padrão 8000. |

Use valores hexadecimais independentes nas duas senhas do PostgreSQL para
evitar caracteres de controle de URL. O arquivo de exemplo documenta também
variáveis de execução nativa. Só as explicitamente enumeradas no Compose
entram nos serviços. O Compose fixa `development` e não carrega o arquivo
inteiro no processo web. Não use esse ambiente para dados reais.

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/readyz
```

O banco cria a conta web pelo script de inicialização do volume. `prepare`
executa migrações e permissões, cria o primeiro usuário se necessário e sai
com código zero. `app` então valida privilégios, chave, usuários e trilha sem
executar DDL. Acesse `http://127.0.0.1:8000/login`, cadastre o TOTP, guarde
os códigos de uso único e altere a senha em **Minha conta**. O setup web fica
desativado. Quem administra o Docker pode ler o ambiente dos contêineres.

**Volume anterior**. A inicialização do PostgreSQL não repete o script em
volumes existentes. Faça backup e ensaie em uma cópia antes de atualizar.
Provisione a conta de execução com a equipe de banco e confirme a senha no
cofre. Alterar apenas `.env` não altera a senha já persistida. Preserve chaves
e volumes. Não apague o banco para resolver uma falha de inicialização.

## 2. Separação de privilégios

O laboratório nativo simples do README usa uma base descartável, com
preparação automática. Para testar separação, use uma base dedicada, crie
uma conta `presenca_web` sem privilégios administrativos, sem participação
em outros papéis e sem propriedade do banco, tabelas ou esquema.

1. Em processo isolado, forneça `PRESENCA_DATABASE_URL` do proprietário
   dedicado, chave, contexto de cifra e credenciais iniciais somente se a
   base estiver vazia. Execute `python -m scripts.prepare_database`.
   [Permissões](scripts/grant_runtime.sql) revogam criação pública no esquema
   e concedem leitura e inserção na trilha, sem alteração nem remoção.
   O processo confia no código e no conector instalados. Revise ambos.
2. Encerre o preparador. Inicie um processo novo com o DSN da conta limitada
   apontando à mesma base, a mesma chave e os mesmos parâmetros de proteção.
   Use `APP_SCHEMA_PREPARED=true` para testar o fluxo fora de produção.
   Não repasse `POSTGRES_PASSWORD`, `APP_ADMIN_PASSWORD` ou `APP_TEST_DATABASE_URL`.
3. Em produção essa separação é automática. A checagem verifica privilégios
   críticos e a impressão da chave. O DBA ainda deve revisar permissões
   efetivas, propriedade de objetos e políticas de conexão. O script de
   concessões não corrige todos os privilégios de um papel antigo.

### Atualização para os controles L3

Faça uma cópia recuperável e prepare o esquema antes de trocar a aplicação.
O preparador adiciona as colunas de contexto, avisos e recuperação, bem como
as tabelas `pending_approvals` e `photo_usage` e suas concessões. Não há
necessidade de apagar a base. As sessões antigas exigirão novo login.

Defina `APP_APPROVER_IDS` no processo web de produção com os IDs dos
administradores independentes autorizados, separados por vírgula. Uma lista
inválida ou com menos de dois IDs distintos impede a remoção de paciente
e o reset de MFA. O titular do fator não pode votar no próprio caso. Planeje
ao menos três elegíveis para cobrir a perda do fator de um deles. A configuração
pertence à operação de infraestrutura, fora do alcance dos administradores web.
O Compose padrão é de demonstração. Não use essa exceção em ambiente clínico.

Agende a [revisão de retenção](docs/dados-e-privacidade.md) com a conta
limitada e proteja o resultado como informação interna. Verifique os
[limites e requisitos de infraestrutura](docs/aceite-l3.md) antes de homologar.

## 3. Condições adicionais para uma implantação conectada

- Manter `APP_ENV=production`. Usar DSNs separados com host, usuário dedicado,
  `sslmode=verify-full`, `sslcertmode=require`, `sslrootcert`, `sslcert`,
  `sslkey` e `gssencmode=disable`. Exigir TLS 1.2 ou posterior. Usar libpq
  compatível com essas opções. O laboratório usou a versão 18.3.
  Exigir `hostssl` com autenticação `cert` e mapeamento da identidade no
  servidor, sem acesso alternativo por senha. As conexões de produção e
  ferramentas de transferência recusam desafio de senha (`require_auth=none`)
  porque a identidade é apresentada no TLS. A configuração do cliente
  sozinha não comprova que o servidor valida essa identidade. Consulte as
  [opções do libpq](https://www.postgresql.org/docs/current/libpq-connect.html).
  Usar credenciais rotativas protegidas pelo cofre. Não colocar segredo
  na linha de comando, no Git ou na imagem.
- Injetar `APP_SECRET_KEY` de alta entropia, `APP_ENCRYPT_DATA_AT_REST=true`
  e `APP_ALLOW_PLAINTEXT_AT_REST=false`. A chave deve ter 32 bytes aleatórios
  codificados em 64 hexadecimais. É possível entregar a chave por
  `APP_SECRET_KEY_FILE` em vez do valor direto. Exigir caminho absoluto fora
  do projeto, arquivo regular privado, sem links, pertencente ao serviço,
  modo 0400 ou 0600 em POSIX e ACL equivalente no Windows. Nunca altere
  uma chave de acervo existente para satisfazer o novo formato. Planeje
  recifragem e continuidade da trilha em uma cópia validada antes da troca.
  Escolher `APP_ENCRYPTION_BACKEND`
  compatível com o acervo. DPAPI depende da identidade Windows. O envelope
  de software v1 só pode ser lido fora de produção. Migrar e testar antes.
- Fornecer `APP_PASSWORD_DENYLIST` aos dois processos. É o caminho para
  arquivo ASCII protegido, um SHA-256 hexadecimal de senha UTF-8 por linha.
  Incluir ao menos as 3.000 senhas comuns mais frequentes compatíveis com
  a política e também uma base de senhas comprometidas. Registrar fonte,
  versão, hash do conjunto e revisão. Consulte o formato na seção seguinte.
- Exigir `APP_REQUIRE_HTTPS=true`, `APP_FORCE_COOKIE_SECURE=true`,
  `APP_SETUP_ENABLED=false` e origem canônica HTTPS. Os logs HTTP de produção
  são obrigatórios. Restringir as sondas à rede de monitoramento.
  Definir `APP_MONITOR_CERT_IDS` com as impressões SHA-256 de certificados
  de monitoramento validados pelo mesmo conector privado, em hexadecimal
  separadas por vírgulas. Sem correspondência a aplicação responde 404.
  Nunca encaminhar os cabeçalhos privados fornecidos pelo solicitante.
- Exigir `APP_ALLOW_MOCK_BIOMETRICS=false` e `APP_BIOMETRIC_PROVIDER`
  homologado. Integrar o transporte autenticado de captura antes de uso real.
  Não basta selecionar uma classe. Os formulários de produção recusam texto
  de simulação. Planejar três contas administrativas individuais como
  contingência para perda de fatores e inatividade prolongada.
- Antes do corte, concluir a [matriz de aceite](docs/aceite-seguranca.md),
  verificar proteção dos volumes e habilitar controle de acesso ao host.

### Concessões e instalação do perfil de produção

Publique `APP_ACCESS_POLICY_FILE` como caminho absoluto de um JSON privado,
externo ao projeto, sem link, UTF-8 de até 1 MiB. A gestão de identidades
publica o arquivo de modo atômico. O serviço web e a preparação só precisam
de leitura. Inclua administradores antes de criar a primeira conta. Exemplo
fictício deliberadamente vencido.

```json
{
  "gestor.exemplo": {
    "name": "Pessoa de Teste", "department": "Operação",
    "role": "admin", "unit_id": null, "ticket": "AC-01",
    "approved_by": "gestao.exemplo", "start": "2025-01-01",
    "stop": "2025-02-01", "reviewed": "2025-01-01"
  }
}
```

Use login canônico de 4 a 64 caracteres ASCII minúsculos, dígitos, ponto,
hífen ou sublinhado. Preencha exatamente os campos mostrados. Nome, setor,
pedido e aprovador têm 1 a 120 caracteres. Use a identificação de outro
aprovador. A instalação deve comprovar que a aprovação é autêntica. A data
inicial é inclusiva e a final é exclusiva em UTC. A última revisão deve ter
menos de 90 dias. Use `admin`, `recepcao` ou `auditoria` e o ID inteiro
positivo da unidade correspondente. Apenas `admin` admite `null`.
Mantenha a autorização idêntica à conta local. A retirada da concessão
impede seu uso na próxima verificação. Também desative a conta local no
desligamento. Teste `python -m scripts.review_inventory --accounts` antes do
corte e a cada mudança. A demonstração local dispensa esse arquivo.

Aplique `APP_TERMINAL_PROFILE=desktop` com `SESSION_IDLE_MINUTES` de 1 a 15,
ou `mobile` com 1 a 2. O perfil é da instalação inteira. Em ambiente misto
escolha o limite mais restrito. Configure também o bloqueio do sistema
operacional. Instale as versões do lock e execute `python -m scripts.review_inventory`.
Para o leitor, publique `APP_BIOMETRIC_PROVIDER_SHA256` a partir da entrega
aprovada de um único módulo Python, como `leitor_autorizado:LeitorExemplo`.
Proteja o caminho de importação contra gravação. Homologue separadamente o
SDK, o agente e a captura. Veja [operação e identidades](docs/processos-cis-v8.md).

### Atualização e fontes de bloqueio

Reaplique `python -m scripts.prepare_database` com a conta de preparação em
janela de manutenção antes de iniciar o serviço atualizado. O gatilho de
auditoria passa a executar com função restrita do proprietário. A conta web
perde o direito de alterar a revisão e de excluir presenças. A atualização
de presenças passa a aceitar apenas `notes` e `exported_file`. O servidor
recusa permissões anteriores excessivas. Execute a [conferência de
comprovantes](docs/dados-e-privacidade.md) com o volume montado e confira as
quantidades contra a cópia de segurança.

Aponte `APP_PASSWORD_DENYLIST` para um caminho absoluto fora do código,
por exemplo `/run/policies/common.sha256`. Distribua o pacote validado por
canal autenticado, somente para leitura do serviço. Não copie essas listas
para o projeto, imagem ou Git.

| Arquivo | Conteúdo exigido |
| --- | --- |
| `common.sha256` | As 3.000 ou mais senhas distintas mais frequentes compatíveis com a política de comprimento, somente seus resumos. |
| `common.sha256.breached` | Conjunto não vazio de resumos da fonte de comprometimentos aprovada. |
| `common.sha256.json` | Objeto UTF-8 com `issued` em data UTC AAAA-MM-DD, `min_length` igual a 12, `max_length` igual a 128 e dois objetos chamados `common` e `breached`. Cada objeto contém `source` com referência e versão da fonte e `sha256` em hexadecimal minúsculo sobre os bytes exatos do respectivo arquivo. |

Cada lista aceita até 64 MiB e o manifesto até 8 KiB. Gere os resumos
sobre o UTF-8 original sem normalizar a senha. A idade máxima de 90 dias é
uma escolha operacional desta aplicação. Substitua o pacote e reinicie os
processos antes do vencimento. Após o prazo, a instância recusa novas
senhas. Os hashes detectam divergências em relação ao manifesto. A
autenticidade exige distribuição confiável e controle de escrita externo.

## 4. HTTPS, cliente autenticado e postura do terminal

A demonstração local conserva o Waitress em loopback. Em produção, configure
`APP_DEVICE_POLICY_FILE` com o caminho absoluto do relatório de postura, fora
da raiz web. Somente o gestor de dispositivos deve poder substituir o arquivo.
Publique por troca atômica. Use uma entrada por certificado, com o SHA-256 dos
bytes DER como chave hexadecimal minúscula e o seguinte formato de valor.

```json
{"user_id":17,"checked_at":1700000000,"managed":true,"encrypted":true,"patched":true}
```

O instante de exemplo é vencido de propósito. `checked_at` registra a hora real
da avaliação em segundos Unix. Atualize a cada avaliação, com intervalo inferior
a cinco minutos. Não renove o horário sem verificar o terminal. O arquivo completo
aceita até 64 KiB. O certificado precisa estar associado ao ID do titular. A
aplicação nega acesso administrativo quando o relatório está ausente, revogado,
vencido ou malformado. A troca do certificado invalida a sessão.

### Entrada local em Unix

Para o servidor de linha de comando em produção, defina `APP_GATEWAY_SOCKET`,
por exemplo `/run/presenca/web.sock`. A pasta deve ser do usuário do processo,
com modo 0750, grupo dedicado compartilhado apenas com o terminador e sem
escrita pelo grupo. O socket usa modo 0660. O diretório não pode incluir outros
processos capazes de se passar pelo terminador. Use `APP_TRUST_PROXY_HEADERS=false`.
Os três cabeçalhos privados a seguir são aceitos somente pelo adaptador do
socket. O terminador substitui todos eles, certifica o cliente e remove
cabeçalhos de encaminhamento que vierem da rede.

Trecho para adaptar e validar na implantação, conforme a documentação de
[certificados do nginx](https://nginx.org/en/docs/http/ngx_http_ssl_module.html)
e do [encaminhamento por socket Unix](https://nginx.org/en/docs/http/ngx_http_proxy_module.html).

```nginx
server {
    listen 443 ssl;
    server_name presenca.example.test;
    ssl_certificate /etc/nginx/tls/presenca.crt;
    ssl_certificate_key /etc/nginx/tls/presenca.key;
    ssl_client_certificate /etc/nginx/tls/terminais-ca.crt;
    ssl_crl /etc/nginx/tls/terminais.crl;
    ssl_verify_client on;
    ssl_protocols TLSv1.2 TLSv1.3;
    location / {
        proxy_pass http://unix:/run/presenca/web.sock:/;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For "";
        proxy_set_header X-Forwarded-Proto "";
        proxy_set_header X-PC-Client-IP $remote_addr;
        proxy_set_header X-PC-Client-Verify $ssl_client_verify;
        proxy_set_header X-PC-Client-Cert $ssl_client_escaped_cert;
    }
}
```

### Conector WSGI nativo

Em Windows ou em outra plataforma sem essa topologia, mantenha TLS no
servidor confiável e exponha `application = create_wsgi_application()` com
a fábrica de `app.web`. Ela executa a validação e a inicialização comuns.
O conector deve validar cadeia, uso de cliente e revogação. Ele fornece
`SSL_CLIENT_VERIFY` com valor `SUCCESS` e `SSL_CLIENT_CERT` com o PEM em
variáveis WSGI internas, `wsgi.url_scheme=https` e `REMOTE_ADDR` real. Não
mapear campos enviados pelo navegador para essas variáveis. A política não
aceita uma declaração de dispositivo vinda do cliente HTTP. Bloquear acesso
direto ao processo, proteger o arquivo de postura e excluir conteúdo pessoal
e certificados dos logs.

### Identidade do PostgreSQL

O cliente verifica nome e CA. No banco, configurar `ssl=on`, CA de clientes,
certificado do servidor e política de revogação. Use uma regra `hostssl` com
`cert` ou `scram-sha-256 clientcert=verify-full` vinculada ao usuário
correto. Bloquear rotas alternativas que não validem os dois lados.
`sslcertmode=require` sozinho não garante que o servidor valide a identidade.
A [documentação do libpq](https://www.postgresql.org/docs/18/libpq-connect.html)
e a [autenticação por certificado](https://www.postgresql.org/docs/18/auth-cert.html)
explicam essa separação. Validar na rede de destino com certificados
de teste válidos e de titular divergente. Cada conta usa material próprio.
O relógio PostgreSQL é a referência de TOTP em produção. Sincronizar os dois
servidores, alertar antes de cinco segundos de desvio e testar o bloqueio com 503.

## 5. Backup e restauração

Use o [procedimento de recuperação](scripts/BACKUP-RESTORE.md) para gerar
um conjunto com dump cifrado e recibos autenticados. As tarefas de cópia e
restauração usam identidades próprias. Nunca entregue `APP_BACKUP_KEY` ou
`PRESENCA_RESTORE_URL` ao serviço web. Guarde separadamente as versões da
chave de cópia, `APP_SECRET_KEY` e os contextos de proteção, inclusive DPAPI
quando aplicável. O formato SQL legado não inclui o volume `exports/`.
Valide uma restauração em destino isolado antes de autorizar a operação.

---

## 6. Tradeoffs e limitações conhecidas

- **O rate limiter é em memória** (as sessões ficam no PostgreSQL e sobrevivem
  a restart). Consequências:
  - Reiniciar o container `app` zera os contadores de rate limit — as sessões
    de login continuam válidas.
  - **Não escala horizontalmente:** com múltiplas instâncias, o rate limit por
    origem/sessão não é compartilhado entre elas. **Rode UMA única instância de
    `app`** (não use `docker compose up --scale app=N`) ou adote um store
    externo (ex.: Redis) antes de escalar. O lockout de login persiste em banco
    e continua valendo mesmo com réplicas.
- **Biometria simulada por padrão** (`MockBiometricProvider`). Em
  `APP_ENV=production` a aplicação recusa subir com o simulador ou com
  `APP_ALLOW_MOCK_BIOMETRICS=true`. A homologação exige um canal de captura
  próprio. Consulte [o contrato de integração](docs/integracao-biometrica.md).
- **Segundo fator (MFA/TOTP) obrigatório** no login para todos os papéis. No primeiro
  acesso o usuário cadastra o TOTP (QR + códigos de backup); logins seguintes exigem o
  código. Em produção dois administradores designados confirmam a revogação em
  `/users/reset-mfa` após conferência da identidade. O próprio titular define sua senha.
- **HTTPS depende do proxy** (Waitress não termina TLS).

---

## 7. Checklist de produção

- [ ] `APP_ENV=production`.
- [ ] `APP_SECRET_KEY` forte (32+ bytes), guardada em cofre, **não** versionada.
- [ ] `APP_ENCRYPT_DATA_AT_REST=true` (default) — em Linux o envelope de software
      AES-256-GCM cifra os campos do banco; confirme nos dados um prefixo
      `enc:v2:sw:` após o primeiro cadastro.
- [ ] HTTPS na entrada, `APP_REQUIRE_HTTPS=true` e `APP_PUBLIC_BASE_URL` com a origem canônica.
- [ ] Socket local fechado ou conector WSGI nativo autenticado. Sem porta HTTP do servidor web.
- [ ] Política do terminal atualizada e somente leitura. Teste com certificado revogado e postura vencida.
- [ ] PostgreSQL recusa identidade de cliente incorreta e conexões sem TLS, inclusive nas contas de cópia.
- [ ] Relógios da aplicação e banco sincronizados com serviço confiável. Monitorar divergência e falha da fonte.
- [ ] Pool de pelo menos 10 conexões por processo e capacidade da base conferida para todas as instâncias.
- [ ] `/setup` desligado após criar o admin (`APP_SETUP_ENABLED` removido/`false`);
      `APP_ADMIN_PASSWORD` removida do `.env` após o bootstrap.
- [ ] Cópia coordenada de banco e recibos com `scripts.recovery_set`, agendamento,
      alerta e restauração testados. Chaves separadas em cofre.
- [ ] Concessões reconciliadas com `scripts.review_inventory --accounts`.
      Perfil de inatividade e bloqueio do terminal verificados.
- [ ] Versões do lock e SHA-256 do adaptador conferidos com a entrega aprovada.
- [ ] Conta/usuário dedicado para a aplicação (o container já roda como não-root).
- [ ] Testar `/readyz` e `/health` com e sem certificado do monitor. Em produção
      a sonda exige identidade autorizada. O `HEALTHCHECK` em HTTP simples
      do Compose atende somente à demonstração local.
- [ ] Logs de acesso de produção encaminhados ao coletor separado.
- [ ] Antes de promover um restore, validar a cadeia de auditoria
      (`AuditService.verify_chain()`).
