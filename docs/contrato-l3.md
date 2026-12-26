# Contrato de segurança para a revisão ASVS 5.0.0 L3

O domínio é o registro de presença por paciente e unidade. O serviço decide se uma presença pode ser registrada. A camada HTTP autentica o operador e valida o pedido. O banco arbitra usos únicos e concorrência. A biometria do paciente nunca abre uma sessão de operador.

## Navegador e HTTP

- Aceitar GET, HEAD e POST somente nas rotas previstas. Outros métodos retornam 405. Limitar a URL a 2.048 bytes e recusar parâmetros ambíguos e callbacks JSONP com 400. Publicar apenas recursos estáticos nomeados. Cookies com nome e valor maiores que 4.096 bytes são erro interno.
- Emitir nonce aleatório novo por resposta nos scripts e na CSP. Avisar se JavaScript ou recursos necessários estiverem indisponíveis. POST /csp-report aceita apenas application/csp-report com objeto JSON contendo exclusivamente `csp-report` do tipo objeto, até 4.096 bytes. Retornar 204 sem eco, 400 ou 413. A rota anônima não altera estado clínico nem armazena URL, texto, cookies ou relatórios brutos.
- Erros inesperados produzem 500 genérico mesmo se o template falhar. Saturação do pool retorna 503. O registro de acesso usa rota parametrizada e resultado HTTP. Decisões de autorização não devem registrar conteúdo clínico.

## Identidade e operações críticas

- Vincular a sessão ao navegador e, em produção, à origem verificada. O contexto é um resumo autenticado. Mudança exige novo login. A conta recebe aviso local sobre tentativas suspeitas e alterações de credenciais, sem incluir fatores ou dados pessoais.
- Recusar `new_password` não vazio em /users/update. Apenas o titular escolhe a nova senha. POST /users/request-reset exige administrador reautenticado, CSRF, `user_id` inteiro positivo distinto e `identity_checked=on` após conferência presencial. Abre uma janela de 15 minutos para uma conta ativa com MFA. Não emitir senha temporária.
- GET /recover fornece CSRF anônimo. POST recebe somente `csrf_token`, `username`, `code` TOTP, `backup_code` de uso único e `new_password`, todos texto. Exigir ambos os fatores pessoais, janela válida, política de senha e limite de tentativas por origem e conta. Consumir autorização, invalidar sessões e redirecionar ao login. Falhas de identidade têm resposta genérica. Mudança de senha ou MFA cancela a janela.
- Em produção, redefinição de MFA e remoção de paciente exigem dois administradores ativos distintos, com reautenticação e o mesmo alvo em até dez minutos. O primeiro pedido fica pendente, o segundo consome a aprovação. Alterações de estado do alvo invalidam a autorização. A demonstração não requer dois terminais.
- Limitar repetições da presença pela web no intervalo de três segundos por paciente. Limitar envios de fotos por operador em janela diária, inclusive substituições. Rejeitar excesso com 429. A camada de armazenamento cria comprovante cifrado exclusivamente em arquivo novo sob a raiz permitida, sem sobrescrever.

## Operação

Limitar espera e concorrência do PostgreSQL e serializar inicialização do pool. Usar comparações seguras para verificadores e evitar leitura desnecessária de segredos. Inventariar dependências criptográficas a partir do código sem emitir valores. Testar com esquemas descartáveis e dados fictícios. A revisão registra evidências e limites para cada requisito, sem declarar certificação.

## Autoridade, revisão e rastreabilidade

- `APP_APPROVER_IDS` contém uma lista de IDs inteiros positivos separados por vírgula, controlada na implantação. Em produção somente os administradores ativos designados podem votar, com pelo menos dois IDs distintos. Recusar com 403 se a configuração estiver ausente ou malformada. Criar um novo administrador pelo painel não dá poder de aprovação. Na remoção, confirmar a versão do paciente dentro do bloqueio de escrita.
- O registro estruturado inclui a decisão de cada permissão consultada para uma ação, com resultado de acesso HTTP separado. Os únicos valores dos campos de decisão vêm do servidor. A coleta em produção independe da preferência de log da demonstração.
- Cada foto aceita consome uma operação e o tamanho do campo recebido, inclusive o prefixo da imagem. Limites de 100 e 8.000.000 bytes por data do banco. O sistema mantém apenas o último aviso da conta, por sete dias, e limpa artefatos de segurança vencidos no login. Nenhuma rotina apaga prontuários ou auditoria por iniciativa própria.
- Aprovar o reset de MFA consome o segundo voto e remove fator, sessões e autorização de senha na mesma transação. Alterar o cadastro entre os votos exige nova aprovação. O primeiro cadastro de MFA também gera aviso ao titular.
- Conferir a sintaxe dos octetos de URL e formulário antes da interpretação de campos. Escapes inválidos ou sequência UTF-8 inválida retornam 400. Não decodificar duas vezes.

## Revisão de retenção

`python -m scripts.review_retention --days N` recebe um inteiro entre 1 e 36.500 dias e imprime JSON com o marco UTC e totais de cadastros ativos sem atividade recente, registros de presença, referências a recibos e eventos de auditoria anteriores ao marco. Considerar criação, edição e última presença para a idade de um cadastro. Sem identificadores, dados clínicos ou conteúdo de arquivos. Não criar esquema, não alterar dados na consulta. A opção explícita `--cleanup-expired` aplica apenas prazos técnicos já definidos para sessões, tentativas, avisos, autorizações, votos e cotas. Política clínica, retenção legal e exceções dependem da organização. O comando nunca elimina histórico, conta ou arquivo.
