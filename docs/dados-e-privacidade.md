# Dados e privacidade

## Demonstrações

Use uma instalação isolada e dados sintéticos. Para gravar a tela, confira o
que aparece nos campos, na câmera, nos comprovantes, na ficha impressa e nos
arquivos baixados. Mantenha senhas, QR de ativação, códigos de recuperação
e endereços de conexão fora do enquadramento.

## Dados tratados pelo sistema

| Origem | O que pode ser armazenado | Onde conferir |
| --- | --- | --- |
| Cadastro | Nome, documento, prontuário, nascimento, contato, endereço parcial, dados do tratamento, foto e modelo biométrico | `app/services/patient_repository.py` |
| Registro de frequência | Identificador do paciente, data, hora, tipo de registro, método de confirmação e observações | `app/services/attendance_repository.py` |
| Comprovante | Identificadores do cadastro e informações do atendimento | `app/services/attendance_receipts.py` e `exports/` |
| Conta | Nome de usuário, perfil, unidade, autenticação e sessões | `app/services/auth_service.py` |
| Auditoria | Usuário, ação, identificador da entidade, horário, rota, origem protegida e metadados filtrados | `app/services/audit_service.py` |

O provedor de demonstração trabalha com texto. O modelo armazenado contém o
resultado da derivação da amostra, um valor aleatório e parâmetros do algoritmo.
Para um conector físico, revise separadamente o que o equipamento, o driver e
o conector coletam, armazenam e transmitem.

A ficha impressa exibe informações do paciente e a unidade do cadastro atual.
Os números impressos correspondem aos registros de entrada e saída no banco.
Identificam eventos e não constituem assinatura digital. A aplicação não
deriva mais nenhum número impresso do modelo biométrico. Fichas já impressas
e arquivos antigos precisam de tratamento próprio.
O simulador não certifica a identidade de uma pessoa.

## Retenção e distribuição

A remoção lógica retira o paciente do cadastro ativo, limpa identificadores
diretos, foto, modelo biométrico e comprovantes. Presenças e eventos de
auditoria permanecem. Cópias de segurança e impressões têm ciclo de vida
próprio. Avalie o risco de reidentificação dos registros preservados.

Mantenha bancos, cópias de segurança, comprovantes, segredos, arquivos de
ambiente e relatórios locais fora do repositório. Antes de operar com dados
reais, avalie os requisitos de privacidade, acesso, retenção, integração e
resposta a incidentes da instalação.


## Conferência de comprovantes

Com a escrita suspensa, volume montado, chave correta e conta de leitura,
execute `python -m scripts.check_receipts`. O comando só emite as contagens de
comprovantes verificados (`verified`), ausentes (`missing`), ilegíveis ou com
vínculo incorreto (`unreadable`), em remoção (`pending`) e arquivos sem
referência (`orphan`). Registros anonimizados sem vínculo são esperados.
O código de saída 0 indica ausência de divergência detectada, 1 indica
pendência e 2 indica erro na conferência. Uma base vazia exige conciliação
com o inventário esperado.

Após falha no COMMIT, não repita a presença nem descarte arquivo
automaticamente. Verifique a linha, o evento e o comprovante com a equipe
autorizada. Um arquivo `.pending-delete` exige conferir a situação do paciente
antes de restaurar ou concluir o descarte. Preserve a cópia protegida,
reconcilie o volume com uma cópia consistente do banco e repita a conferência.
Comprovante antigo sem o número do registro na quarta linha exige validação e
migração autorizada antes da consulta web.

## Revisão programável da retenção

Em ambiente preparado, execute `python -m scripts.review_retention --days N` com a conta restrita. Substitua N por um número inteiro de 1 a 36.500 dias aprovado para a análise. A consulta devolve o marco UTC e quatro contagens. Cadastros ativos entram quando a criação, a última edição e todas as presenças antecedem o corte. Registros de presença, referências a comprovantes e eventos de auditoria são contados separadamente. A contagem de comprovantes considera referências do banco, sem abrir arquivos. O comando não identifica pessoas, não apaga dados clínicos e não interpreta inatividade como autorização para anonimizar.

Os parâmetros opcionais `--receipts-days` e `--events-days` separam os prazos de análise dos comprovantes e da auditoria. Sem eles as duas classes usam o prazo da consulta. O resultado acrescenta `cortes_utc` ao receber pelo menos um prazo específico. Agende a tarefa em conta de serviço restrita, com parâmetros aprovados e alerta em saída diferente de zero. Um exemplo puramente sintético para testar em laboratório é `python -m scripts.review_retention --days 180 --receipts-days 90 --events-days 365`. Esses números não estabelecem prazos clínicos.

A opção `--cleanup-expired` permite ao agendador diário limpar sessões vencidas, desafios de configuração expirados, contadores fora da janela, votos vencidos, autorizações de recuperação expiradas, uso diário anterior e avisos com mais de sete dias. Esses prazos são internos. `--days` só afeta a contagem. A opção não apaga contas, eventos de auditoria, recibos nem pacientes. Use o segredo e o contexto de execução normais do serviço e mantenha o resultado em área restrita.

O responsável pelos dados define prazos específicos para prontuário, foto, modelo biométrico, presença, comprovantes, auditoria e cada tipo de cópia. O operador revisa impedimentos à exclusão antes de pedir a anonimização com dupla aprovação. A equipe de infraestrutura precisa reaplicar remoções ao recuperar uma cópia anterior e testar o descarte nos volumes de backup.
