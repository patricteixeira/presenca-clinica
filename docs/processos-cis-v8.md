# Operação segura do Presença Clínica

Este documento cobre a aplicação. Para usar em uma organização, atribua nomes a cada função e registre a revisão, a instalação e as exceções em local reservado. O [relatório das 48 salvaguardas](revisao-cis-v8.md) distingue o que foi demonstrado do que depende da implantação.

## Arquitetura e identidades

```mermaid
flowchart LR
  T["Terminal gerenciado"] -->|HTTPS e certificado| G["Terminador autenticado"]
  M["Monitor autorizado"] -->|HTTPS e certificado| G
  G -->|Socket privado ou WSGI autenticado| W["Serviço web"]
  I["Gestor de identidades"] -->|Publicação protegida| P["Concessões e postura"]
  P -->|Somente leitura| W
  W -->|mTLS e papel web| D[("PostgreSQL")]
  W -->|Acesso restrito| R[("Comprovantes cifrados")]
  W -.->|JSON sem corpo| L["Coletor externo"]
  A["Preparação em manutenção"] -->|mTLS| D
  D -->|pg_dump por mTLS| B["Tarefa de cópia"]
  R -->|Somente leitura| B
  B -->|Conjunto autenticado| V[("Destino isolado")]
  V -->|Recuperação| E["Ambiente de ensaio separado"]
  S["Leitor e agente futuros"] -.->|Canal pendente de homologação| W
```

O diagrama é lógico. As linhas tracejadas dependem de integração. Em produção, bloquear o acesso direto ao processo web e ao banco pelos terminais. Restringir o socket ao terminador, permitir só o destino de banco aprovado e não expor o volume de comprovantes pela rede web. Administrar por canal autenticado e separado, com acesso individual. Para tolerar perda do banco, retirar a instância sem prontidão de rotação e confirmar consistência antes de retomar. Alta disponibilidade depende da instalação. Na demonstração, o Compose publica a aplicação em loopback. O banco permanece na rede interna do Compose. Use dados fictícios.

| Sistema de identidade | Autenticação e autorização | Responsável funcional |
| --- | --- | --- |
| Aplicação e administração | Senha, MFA, sessão, papel, unidade e reautenticação. A política de concessões só restringe permissões. | Gestão de acessos |
| Arquivo de concessões | Publicador independente com acesso de escrita. Processo web e preparação só leem. | Gestão de acessos e gestor da área |
| Terminador, terminais e monitor | Certificados, lista de monitores e relatório de postura administrativa. A CA controla validade e revogação. | Infraestrutura e gestão de dispositivos |
| Banco | Identidades por certificado e papéis separados para preparação, web, leitura de cópia e recuperação. | Administração de banco |
| Sistema operacional, agendador e volumes | Usuários de serviço sem uso interativo e permissões específicas por diretório. | Operação |
| Cofre, coletor e suporte | Identidades individuais e técnicas, sem compartilhamento da conta web. São integrações externas. | Segurança da instalação |
| Leitor e agente | O simulador não autentica profissionais. Inventariar fabricante, identidade do agente e canal antes de habilitar. | Integração de dispositivos |

Revisar identidades técnicas e humanas pelo menos a cada trimestre, o diagrama e os sistemas de identidade anualmente e após mudança relevante. Guardar endereços, equipamentos, operadores e nomes de fornecedores em inventário privado. A organização deve conciliar concessões com admissões, mudanças de função e desligamentos. Alterar o arquivo de maneira atômica. Para desligamento, retirar a concessão, desativar a conta e conferir revogação. Nunca reciclar o login de uma pessoa para outra.

## Inventários e conferência de autorização

`python -m scripts.review_inventory` compara as versões Python com `requirements.lock`. O comando identifica versão, pacote e plataforma. A inspeção é limitada ao conjunto do lock. Atestar DLLs, drivers, bibliotecas transitivas, imagem e SO no ambiente de destino. Não é uma busca pela rede.

`python -m scripts.review_inventory --file CAMINHO_ABSOLUTO` aceita JSON UTF-8 até 4 MiB fora do projeto. As três listas precisam estar preenchidas. Um código de saída 0 indica ausência de divergência nas regras verificadas, 1 indica pendências e 2 indica entrada ou dependência inválida. Datas usam AAAA-MM-DD em UTC. Forneça as datas reais, sem renová-las apenas para passar na verificação.

| Lista | Dados por item |
| --- | --- |
| `assets` | `id` único, `hostname`, `address`, `hardware`, `owner`, `department`, `authorized` booleano e `reviewed`. Conferir em menos de 180 dias. |
| `software` | `asset` referenciando um ID, `title`, `vendor`, `version`, `installed`, `purpose`, `authorized`, `reviewed` e `supported_until`. Rever em menos de 30 dias. Para fim de suporte vencido, exigir `exception`, `mitigation`, `accepted_by` e `exception_until` futuro. |
| `services` | `asset`, `account`, `department`, `purpose`, `authorized` e `reviewed`. Rever em menos de 90 dias. |

`python -m scripts.review_inventory --accounts` concilia usuários ativos do PostgreSQL com a política externa. Informa apenas quantidades. Uma concessão vigente sem conta ativa pode representar admissão pendente. Verificar a origem antes de criar contas. Uma conta sem autorização válida deve ser investigada e desativada. A reconciliação não executa alterações. As ferramentas não detectam uma máquina omitida por quem enviou a lista.

## Dados, custódia e descarte

| Classe e finalidade | Local e acesso | Custódia, prazo e encerramento |
| --- | --- | --- |
| Identificadores, foto e informações clínicas para cadastro | Campos protegidos no PostgreSQL. Recepção por unidade e acessos autorizados. | Responsável assistencial. Aplicar prazo aprovado e suspensão de descarte quando exigida. Anonimizar sob autorização. |
| Modelo biométrico de demonstração e dados de verificação | Campo protegido do cadastro. Somente serviço de verificação. Sem imagem real de digital. | Responsável pelo tratamento. Limpar com o cadastro e conferir SDK e sensor separadamente. |
| Presenças e recibos | Registro histórico e `exports` cifrado. Abertura do recibo exige nova autenticação. | Responsável assistencial. Limpar observações e vínculo no fluxo de anonimização. Comprovar descarte das cópias. |
| Credenciais, MFA, políticas de pessoal e postura | Banco, arquivo externo ou cofre. Conta web recebe apenas a parte necessária. | Gestão de acessos. Revogar ao desligar, limpar acessos temporários e revisar histórico. |
| Eventos de acesso, alteração e descarte | Trilha encadeada e JSON de produção. Administrador ou auditor no escopo autorizado. | Segurança. Preservar cadeia, restringir consulta externa e aplicar política de registros. |
| Cópia, arquivo temporário de restauração, impressões | Volume protegido, ambiente isolado e guarda física. A cópia não inclui as chaves. | Operação e privacidade. Definir retenção, descarte documentado e acesso separado, incluindo falhas de recuperação. |

As classes acima compõem o inventário do produto. A instalação deve acrescentar destinos físicos, cópias, operadores externos e responsáveis nominais. Rever anualmente ou por mudança. A [revisão agregada](dados-e-privacidade.md) recebe prazos aprovados. Não há prazo clínico assumido pelo software. Não remover isoladamente linhas da trilha, nem usar a simples exclusão de arquivo como prova de expurgo de mídia.

## Matriz de rotinas

| Frequência mínima do processo local | Quem e o que verificar | Evidência a conservar |
| --- | --- | --- |
| Por mudança ou versão | Engenharia revisa limites HTTP, permissões, arquitetura, dependências e testes. Operação confere origem e diferenças do perfil. | Versão, revisão, exceção com validade e resultado de regressão. |
| A cada dia | Operação confere a cópia, o sinal de execução do agendador e a disponibilidade dos serviços. | Resultado e duração, sem dados de pacientes. Falha ou ausência de execução exige investigação. |
| A cada semana | Segurança verifica trilha, recusas, elevações de privilégio, leituras incomuns, capacidade e entrega ao coletor. | Registro de revisão, contagem por classe e referência privada de investigação. |
| A cada mês | Engenharia verifica fim de suporte, atualizações, riscos conhecidos e prazos em aberto. | Histórico de achados, versão aplicada e revalidação em cada ambiente. |
| A cada trimestre | Operação restaura amostra em isolamento. Gestão reconcilia identidades e respectivas aprovações. | Evidências de recuperação, reconciliação e revogação. |
| A cada semestre | Infraestrutura revisa ativos, bibliotecas autorizadas e scripts administrativos. | Inventário aprovado e lista de desvios corrigidos. |
| Anual e após mudanças ou incidentes relevantes | Revisar segurança do desenvolvimento, serviços, dados, rede, logs, recuperação e plano de resposta. | Ata com funções responsáveis, treinamento, alterações e próxima revisão. |

Aplicar à trilha e ao coletor a referência de pelo menos 90 dias de guarda e revisão semanal do [CIS 8](https://cas8.docs.cisecurity.org/en/latest/source/Controls8/). O prazo máximo e a destinação final requerem aprovação. Alertar imediatamente sobre alteração da cadeia, falha de coleta ou perda de auditoria. Logs HTTP devem usar o modelo de rota e o identificador da requisição. No proxy, impedir gravação de URL bruta, conteúdo, credenciais e cabeçalhos de identidade. O produto não controla o destino de stdout na instalação.

## Desenvolvimento e resposta

Antes de cada entrega, a equipe deve revisar documentação, autenticação, segregação por unidade, tratamento de erros e bibliotecas. Escrever a especificação, reproduzir a falha com dados sintéticos, corrigir e confirmar a regressão e a suíte. Para alterações em MFA, criptografia, dados de pacientes ou controles administrativos, registrar revisão independente antes da liberação. Capacitar novos contribuidores nesses quatro temas antes de autorizar mudanças sensíveis e repetir a capacitação ao menos anualmente. Registrar quem participou e o que demonstrou.

Seguir [SECURITY.md](../SECURITY.md) para comunicação, prazos, contenção e decisão de retorno. Em avaliação independente, exigir escopo e autorização formal. Para cada apontamento recebido, registrar resultado esperado e efetivo, risco, responsável, controle modificado, versão, evidência de reteste e cobertura de detecção. Repetir a verificação após cada avaliação antes de fechar o caso. A suíte local não substitui essa evidência externa.
