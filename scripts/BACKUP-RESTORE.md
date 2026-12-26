# Backup e recuperação em uma base nova

## Cópia coordenada recomendada

Priorize a recuperação de identidades, trilha, cadastros, presenças e recibos
no mesmo ponto de recuperação. Mantenha a aplicação isolada até validar o
conjunto completo. O responsável da instalação deve definir a perda máxima
aceitável e o tempo para retomada. Rever o plano anualmente e após mudanças.

1. Prepare o cliente PostgreSQL compatível, com `pg_dump` e `pg_restore`,
   Python 3.14 e as dependências fixadas. O processo de cópia recebe
   `PRESENCA_DATABASE_URL` com conexão, uso do esquema e leitura das tabelas
   e sequências. Restauração recebe só `PRESENCA_RESTORE_URL`, com outro
   certificado e permissão de criar objetos no banco de ensaio. Use
   `APP_ENV=production` e a política de transporte descrita abaixo.
2. Injete `APP_BACKUP_KEY` pelo cofre nas tarefas de cópia, verificação ou
   restauração. Gere 32 bytes aleatórios, codificados em 64 hexadecimais,
   independentes da chave da aplicação. Preserve versões antigas enquanto
   houver cópias correspondentes. Não injete `APP_SECRET_KEY` nem
   `APP_SECRET_KEY_FILE` nessas tarefas e nunca leve a chave de cópia ao web.
3. Reserve volumes privados cifrados e separados. A identidade de backup
   precisa ler os arquivos de recibo, criados com permissão restrita.
   Confira as permissões efetivas para **arquivos novos** e para o diretório.
   Use uma visão somente leitura com controle de acesso da instalação.
   Não abra acesso geral ao volume. A pasta de destino já deve existir,
   fora do projeto. Suspenda escritores externos, migrações e manutenção.
4. A partir da raiz do projeto, use caminhos absolutos sem links. Substitua
   `PACOTE` pelo diretório completo informado no resultado da cópia.
   Para restaurar, crie antes uma base vazia com outro nome e mantenha-a
   fora do alcance da aplicação. O diretório final de recibos deve ser
   novo. Seu diretório pai deve existir em volume cifrado, pois o processo
   usa um arquivo temporário privado com o dump decifrado.

```text
python -m scripts.recovery_set backup /srv/copias-presenca --volume /srv/presenca/exports
python -m scripts.recovery_set verify PACOTE
python -m scripts.recovery_set restore PACOTE --volume /srv/ensaio/recibos
```

O serviço coordena o acervo com as operações clínicas pelo bloqueio no
PostgreSQL. Exige um recibo por ID de presença de paciente ativo. Cifra o
fluxo do dump com AES-256-GCM. Os recibos mantêm a proteção da aplicação.
O manifesto autenticado contém metadados legíveis, inclusive o nome do
banco. Proteja o pacote inteiro e mantenha uma cópia isolada do servidor.
A validação offline verifica autenticidade, arquivos e conteúdo do conjunto.
A legibilidade clínica exige a etapa independente abaixo.

O comando `restore` autentica antes de chamar `pg_restore`. Importa em uma
transação sem herdar proprietários ou permissões. Depois invalida sessões,
aprovações pendentes, tokens de configuração e janelas de recuperação.
Se qualquer etapa falhar, mantenha o destino isolado, inclusive se a
importação já tiver terminado. Avise operação, preserve as áreas privadas
`.incompleto-` e `.recuperacao-` para investigação e recomece em um destino
novo. Nunca promova um pacote incompleto.

Em um processo separado, confira os papéis e reaplique a preparação e os
[privilégios de execução](grant_runtime.sql) conforme [DEPLOY](../DEPLOY.md).
Aponte a instância de ensaio ao volume recuperado e à base nova. Com a
chave da aplicação e o contexto originais, rode `python -m scripts.check_receipts`.
Exija código zero, contagens esperadas e todos os critérios de validação
ao final desta página. Registre o exercício ao menos trimestralmente e após
alterar a recuperação. Ver [rotina diária](../docs/runbook-operacao.md).

## Compatibilidade com o formato SQL anterior

O formato abaixo produz SQL em claro e não inclui o acervo. Restrinja-o
à migração ou recuperação de material legado em ambiente protegido. Não
misture os comandos dos dois formatos.

Os lançadores PowerShell e Bash usam [postgres_transfer.py](postgres_transfer.py)
com Python 3.14 e os clientes `pg_dump`, `createdb` e `psql`. Use versões
compatíveis com o servidor. O processo de backup precisa de uma conta dedicada
para leitura e da configuração de conexão fornecida pelo operador. Não
reaproveite a conta web para restaurar. O destino requer os papéis referidos
pelo dump, incluindo `presenca_web` quando a base já estiver preparada.

### Preparar o ambiente e o transporte

Injete `PRESENCA_DATABASE_URL` na tarefa de backup. Injete `PRESENCA_RESTORE_URL`
na tarefa de recuperação com o endereço de **outro banco**, vazio e dedicado
ao ensaio. Use o cofre da organização. Evite incluir senhas nos comandos,
agendadores e arquivos dos scripts. Os parâmetros opcionais de destino dos
lançadores são mantidos por compatibilidade. Uma URL fornecida diretamente
na linha de comando pode permanecer no histórico ou na lista de processos.

A URL deve indicar protocolo PostgreSQL, usuário, host e nome simples de
banco. Em produção, informe `sslmode=verify-full`, `sslcertmode=require`,
`gssencmode=disable` e os caminhos de `sslrootcert`, `sslcert` e `sslkey`.
`ssl_min_protocol_version` aceita TLSv1.2 ou TLSv1.3. Use uma identidade de
cliente dedicada para cada tarefa, sem senha no DSN. Em produção o cliente
recusa desafios de senha. Exija uma regra `hostssl` com método `cert` no
servidor e rejeite outras origens. O banco deve validar a correspondência da
identidade. Siga a [política de implantação](../DEPLOY.md). Valores com
caracteres reservados requerem codificação de URL. Fora do loopback ou
com `APP_ENV=production` use `sslmode=verify-full` e configure a confiança
do servidor. A versão atual recusa opções desconhecidas ou repetidas.
O programa não utiliza variáveis `PG*` herdadas para completar dados ausentes.

Use uma pasta privada e um volume cifrado. Em Windows, aplique ACL da conta da
tarefa antes da execução. Em POSIX o processo usa `umask 077`. O dump SQL
é sensível mesmo com os campos de pacientes cifrados. Verifique origem e
integridade antes de restaurar. Um dump contém instruções que o banco executa.

### Gerar e testar SQL legado

Use um dos dois pares de comandos após injetar as variáveis acima.
Os exemplos incluem a criação de um banco novo. Para um ensaio real de
recuperação, use o caminho da cópia protegida recuperada do armazenamento.

```powershell
$saida = .\scripts\backup_postgres.ps1
$pasta = $saida | Select-Object -First 1
.\scripts\restore_postgres.ps1 -BackupPath $pasta -CreateTarget
```

```bash
set -euo pipefail
resultado="$(./scripts/backup_postgres.sh)"
pasta="$(printf '%s\n' "$resultado" | head -n 1)"
./scripts/restore_postgres.sh --backup-path "$pasta" --create-target
```

Os scripts só publicam o nome `backup_postgresql.sql` quando o dump terminar.
Se a tarefa falhar, trate o `.partial` como material confidencial incompleto.
Com criação habilitada, a operação falha se o destino já existir. Sem criação,
a verificação recusa relações existentes fora dos esquemas do sistema. Essa
verificação não substitui a escolha de uma base nova e exclusiva. O `psql`
ignora arquivos de inicialização, interrompe em erro e usa uma transação para
o dump produzido. A criação do banco ocorre separadamente. Se houver falha,
não promova o destino.

## Validar antes de retomar a operação

1. Guardar no mesmo ciclo o dump e o volume de comprovantes (`exports/`).
   Usar uma custódia separada para `APP_SECRET_KEY` e material necessário à
   recuperação DPAPI, incluindo identidade, contexto e escopo. Não há
   restauração completa apenas com o dump.
2. Comparar contagens com o inventário do instante da cópia. Executar esta
   consulta de leitura em uma sessão autorizada no banco restaurado.

```sql
SELECT (SELECT count(*) FROM users) AS contas,
       (SELECT count(*) FROM patients) AS pacientes,
       (SELECT count(*) FROM attendance_records) AS presencas,
       (SELECT count(*) FROM audit_logs) AS eventos;
```

3. Isolar o ambiente de validação. Usar a conta limitada e a chave correta.
   Conferir `AuditService.verify_chain()` no processo novo e comparar a
   última referência da trilha com a cópia independente. Conferir permissões,
   uma autenticação com MFA, busca e leitura de comprovante sem exportar
   dados para o relatório. Invalidar sessões recuperadas antes de reabrir.
4. Registrar versão, data, responsável, tempos, perda máxima observada e
   decisão de aceite. Descartar cópias de ensaio conforme a política.
   O [relatório local](../docs/revisao-cis-v8.md) registra o exercício
   sintético desta revisão.
