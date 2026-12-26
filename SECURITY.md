# Segurança de Presença Clínica

Esta versão destina-se a uma demonstração isolada com registros fictícios.
Consulte a [avaliação de aceite](docs/aceite-seguranca.md) antes de integrar
um sensor, publicar o serviço ou avaliar uma instalação com dados reais.

## Relato reservado

Quando o repositório público oferecer **Security → Report a vulnerability**,
use esse canal. Até a ativação, entregue o relato diretamente ao responsável
pela instalação por um canal privado já confirmado. Evite issues públicas,
vídeos ou anexos com informações de pacientes.

Inclua versão ou commit, operação afetada, ambiente, efeito esperado e
observado, horário com fuso e identificador da requisição, se disponível.
Use registros sintéticos. Nunca envie a base, capturas de digital, dados
clínicos, fotos, senhas, QR, códigos de recuperação ou segredos de conexão.

## Tratamento de um achado

O mantenedor confirma recebimento, registra a versão e os responsáveis
e avalia alcance, exposição, impacto e controles existentes. A prioridade
aumenta se a falha afetar acesso administrativo, isolamento de pacientes,
validade da presença ou recuperação de dados.

| Prioridade | Exemplo de impacto | Prazo interno proposto a partir do relato |
| --- | --- | --- |
| Crítica | Exposição de dados sensíveis ou perda de controle administrativo | Conter imediatamente, decidir em até 24 h e corrigir em até 72 h |
| Alta | Falha de permissão ou comprometimento da trilha | Triagem em 1 dia útil e correção em até 7 dias |
| Média | Falha limitada com medida compensatória confiável | Triagem em 3 dias úteis e correção em até 30 dias |
| Baixa | Melhoria defensiva com efeito restrito | Triagem em 5 dias úteis e correção em até 90 dias |

Os mesmos prazos orientam dependências, imagens e conectores. Se faltar
correção do fornecedor, suspender o fluxo em risco ou registrar medida
compensatória, responsável e expiração da exceção. Não liberar uma versão
com falha crítica ou alta aberta que afete o uso pretendido.

Documentar a causa, atualizar o contrato, criar uma regressão que falha,
aplicar a mudança mínima e repetir os testes do fluxo e a suíte completa.
Conferir fonte e suporte no índice oficial do pacote, atualizar os dois locks
e os avisos de terceiros. Verificar alterações de hashes em revisão separada.
O hash detecta mudança de artefato depois da seleção. A origem inicial também
precisa ser avaliada. Conferir a imagem e o SDK separadamente.

Fechar só após confirmar a correção no ambiente afetado e registrar a
evidência, a versão e a data. Rever dependências semanalmente e o processo
ao menos uma vez ao ano e após incidente relevante.

## Incidente em uma instalação

1. Tratar como incidente imediato a suspeita de leitura fora da unidade,
   exposição de modelo, chave ou QR, corrupção da trilha ou confirmação de
   presença sem validação legítima. Acionar segurança, operação e privacidade
   por canal privado. Registrar coordenador, horário e sistemas afetados.
2. Conter. Suspender a captura, isolar o serviço afetado e revogar sessões
   quando pertinente. Preservar evidências sob acesso restrito. Não copiar
   dados de pacientes para o sistema de chamados nem destruir a única chave.
3. Rastrear pelo horário, identificador HTTP, operador e ação. Correlacionar
   com proxy, banco e terminais. Avaliar comunicações necessárias com os
   responsáveis institucionais, incluindo o contato alternativo.
4. Recuperar em ambiente isolado. Conferir integridade da trilha, MFA,
   autorizações, volumes cifrados e recibos antes de reabrir. Registrar
   impacto, tempo de recuperação, correções, responsáveis e reteste.

Antes de operar, a organização precisa indicar responsáveis e suplentes,
testar os dois canais, exercitar o procedimento, treinar cada função e
aprovar a política de fornecedores, retenção e descarte. Estas instruções
descrevem um processo proposto. A execução precisa de evidências próprias.

## Decisão e comunicação

| Classificação | Exemplo | Conduta inicial proposta |
| --- | --- | --- |
| Evento | Uma autenticação recusada sem outro indício | Registrar e revisar com os demais eventos da semana. |
| Desvio | Falha pontual de cópia com última cópia válida e sem indício de exposição | Avisar operação no mesmo turno, corrigir e repetir a cópia. Encaminhar à segurança em até um dia útil. |
| Incidente | Acesso indevido possível, falha de rastreabilidade ou perda de recuperação | Acionar o plantão imediatamente e exigir confirmação em até 15 minutos. Preservar evidências e iniciar contenção. |
| Emergência | Exposição em curso, fraude de presença ou interrupção que afete atendimento | Acionar simultaneamente coordenação, segurança, privacidade e operação assistencial. Interromper a função afetada e ativar contingência assistida. |

Em caso de dúvida sobre exposição, usar o fluxo de incidente. O operador deve
abrir ocorrência no canal privado institucional. Se estiver indisponível ou
sem confirmação no prazo, telefonar ao suplente usando a lista de contatos
mantida fora do serviço. Registrar horários, protocolo e quem assumiu. Antes
do início de operação, distribuir e testar os contatos pelos dois meios.

Segurança coordena a contenção e valida a correção. Operação recupera em
isolamento. Privacidade e o responsável institucional avaliam destinatários,
prazos aplicáveis e comunicações externas. O responsável assistencial aprova
a retomada com segurança. Registrar resultado e ações preventivas. Esses
tempos são metas internas propostas. Rever critérios anualmente e após
mudança relevante ou incidente.

## Acompanhamento das correções

Revisar os achados a cada mês e antes de liberar uma versão. Executar
`python -m scripts.review_findings CAMINHO_ABSOLUTO` com uma lista JSON
privada UTF-8, fora do projeto, de até 1 MiB. Usar referências internas de
1 a 80 letras ASCII, algarismos, ponto, hífen ou sublinhado. Exemplo fictício
de um caso já verificado.

```json
[{
  "id": "REV-01", "asset": "app", "owner": "equipe-qa", "severity": "high",
  "reported": "2025-02-03T09:00:00Z", "triaged": "2025-02-03T09:30:00Z",
  "fixed": "2025-02-04T10:00:00Z", "verified": "2025-02-05T12:00:00Z",
  "cause": "CAUSA-01", "version": "1.0.1", "evidence": "TESTE-01"
}]
```

Para um caso novo, informar a primeira linha e `reported`. Acrescentar os
instantes em ordem e com fuso. No encerramento, exigir causa, versão e
referência ao reteste. Os códigos `critical`, `high`, `medium` e `low` usam
3, 7, 30 e 90 dias corridos desde o relato. O relatório agrega tempos e
contagens. Uma correção tardia continua no histórico de atrasos. Código 1
impede liberação por caso crítico ou alto aberto ou por prazo vencido sem
encerramento. Código 2 significa entrada inválida. Só aceitar código 0 após
conferir se o registro é completo e se o reteste corresponde à instalação.
O script não recebe denúncias nem executa a publicação.
