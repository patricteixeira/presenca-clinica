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
Os números que identificam as marcações na ficha derivam do modelo biométrico.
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
