# Manual do operador — Presença Clínica

O Presença Clínica registra a frequência de pacientes. Este manual acompanha o
cadastro, a confirmação de uma presença e a consulta dos registros. Na demonstração,
use apenas dados fictícios e uma amostra de texto para o simulador.

O público deste documento são as pessoas que operam o sistema pela tela: **recepcionistas**, **administradores** e **auditores**. Não é necessário conhecimento técnico — quando um termo técnico aparece, ele é explicado no momento em que surge.

> **Escopo:** este manual cobre apenas o uso da interface. Instalação, configuração do servidor e cópias de segurança são assunto dos documentos técnicos (`docs/implantacao-local.md` e `scripts/BACKUP-RESTORE.md`).

---

## 1. Conceitos usados neste manual

| Termo | O que significa na prática |
|---|---|
| **App autenticador (TOTP)** | Aplicativo de celular compatível com TOTP que gera um código numérico de 6 dígitos que muda a cada 30 segundos. É o “segundo fator” exigido em todo login. |
| **Código de backup** | Código de uso único no formato `XXXX-XXXX` que substitui o código do app caso você perca o celular. Cada código só funciona uma vez. |
| **Reautenticação** | Confirmação extra (senha + motivo) exigida antes de abrir áreas sensíveis, mesmo com a sessão já aberta. |
| **Mascaramento** | Exibição parcial de um dado: o sistema mostra apenas os 4 últimos caracteres de CPF, prontuário e telefone (ex.: `*******9-00`), nunca o valor completo nas listagens. |
| **Anonimização** | Forma de “remoção” de paciente: os identificadores são removidos do cadastro ativo; o histórico mínimo de presenças permanece. Cópias de backup seguem a retenção institucional. |
| **Unidade de atendimento** | Rótulo opcional que restringe quais pacientes cada conta enxerga (detalhes na seção 6.2). |

---

## 2. Primeiro acesso

Sua conta é criada por um administrador, que informa o **usuário** e a **senha inicial**. O primeiro login tem uma etapa a mais: o cadastro do app autenticador.

### 2.1 Entrar com usuário e senha

1. Abra o endereço do sistema no navegador. Você verá a tela **“Entrar no sistema”**.
2. Preencha **Usuário** e **Senha** e clique em **“Entrar”**.

Se a senha estiver errada, aparece **“Credenciais inválidas.”**. Após várias tentativas erradas seguidas, o acesso é bloqueado temporariamente (ver seção 10).

### 2.2 Cadastrar o autenticador (só no primeiro login)

Após a senha, o sistema abre a tela **“Configure o autenticador”**:

1. Abra o app autenticador no celular e **escaneie o QR code** exibido na tela. Se a câmera não funcionar, use o **“Segredo manual”** mostrado logo abaixo do QR, digitando-o no app.
2. Expanda a seção **“Códigos de backup (uso único)”** e **guarde os 10 códigos exibidos** — anote em papel ou salve em local seguro fora do computador da recepção. **Eles aparecem uma única vez** e não podem ser consultados depois. São a sua porta de entrada se o celular for perdido.
3. Digite no campo **“Código do autenticador”** o código de 6 dígitos que o app está mostrando e clique em **“Confirmar e ativar”**.

Se aparecer **“Código inválido. Confira o app autenticador e tente novamente.”**, verifique se escaneou o QR certo e se o relógio do celular está com a hora automática.

### 2.3 Logins seguintes

Todo login passa a ter duas etapas:

1. **Usuário + senha** na tela de entrada.
2. **Código do app** na tela **“Informe o código”**: digite os 6 dígitos atuais do autenticador e clique em **“Verificar”**.

Sem o celular em mãos, digite um **código de backup** (`XXXX-XXXX`) no mesmo campo. O código usado é invalidado permanentemente. Se os códigos de backup acabarem (ou forem perdidos junto com o celular), peça a um administrador o reset do seu MFA (seção 6.4).

### 2.4 Errou de conta na etapa do código?

As telas do segundo fator têm o botão **“Sair e trocar de usuário”**. Use-o quando alguém iniciou o login com a conta errada em um computador compartilhado — ele encerra a tentativa e volta para a tela de login.

---

## 3. A tela do sistema

Depois do login, toda página mostra no topo:

- o **menu de navegação**, que varia conforme o seu perfil (seção 4);
- a caixa **“Sessão ativa”** com seu nome de usuário e o rótulo do seu perfil;
- o botão **“Sair”**, que encerra a sessão.

O **Painel** (página inicial) resume a operação: totais de pacientes ativos, biometrias prontas e presenças registradas, além dos últimos registros com atalho para o comprovante.

---

## 4. Perfis e o que cada um pode fazer

O sistema tem três perfis. O menu só exibe as áreas que o perfil pode acessar.

| Área do menu | Administrador | Recepção | Auditoria |
|---|:-:|:-:|:-:|
| Painel | Sim | Sim | Sim |
| Cadastrar paciente | Sim | Sim | — |
| Pacientes (consulta) | Sim | Sim | Sim (somente leitura) |
| Presença (registrar) | Sim | Sim | — |
| Registros (histórico geral) | Sim | Sim | Sim |
| Usuários | Sim | — | — |
| Auditoria | Sim | — | Sim |

Observações:

- O perfil **Auditoria** consulta cadastros, históricos, comprovantes e a trilha de auditoria, mas não cria nem edita nada — nas listagens de pacientes aparece a marcação “somente leitura”.
- O perfil **Recepção** opera o dia a dia (cadastro, presença, comprovantes), mas não administra usuários nem vê a trilha de auditoria.
- Comprovantes de presença podem ser abertos pelos três perfis, sempre mediante reautenticação (seção 7).

---

## 5. Rotinas da recepção

### 5.1 Cadastrar um paciente

Menu **“Cadastrar paciente”** (caminho `/patients/new`).

**Campos da ficha:** Nome completo, CPF/documento, Prontuário, Atendimento, Data e Hora, Matrícula SAME, CNS, Cidade, Bairro, Estado, Médico, Leito, Sexo, Estado Civil, Número APAC, Validade APAC, Data de nascimento, Telefone e Observações. Datas seguem o formato brasileiro indicado nos exemplos de cada campo (ex.: `14/05/2026 09:30`).

**Foto pela webcam:**

1. Clique em **“Ativar câmera”** e autorize o navegador a usar a webcam.
2. Enquadre o paciente e clique em **“Capturar foto”**.
3. Se necessário, clique em **“Refazer”**. A foto é capturada localmente e salva junto com o cadastro.

**Amostra biométrica:** o leitor biométrico real ainda não está integrado; hoje o campo **“Amostra biométrica simulada”** recebe um **token de texto** que faz o papel da digital. Regras:

- mínimo de **4 caracteres** (o sistema recusa amostras menores com a mensagem “A amostra biométrica simulada deve possuir ao menos 4 caracteres.”);
- **o mesmo token será exigido depois, ao registrar presença** — combine com a equipe um padrão e registre-o com cuidado;
- em uma edição, deixe o campo em branco para **manter** a biometria existente; preencha apenas se quiser substituí-la.

**Procedimentos (Radioterapia):** use o campo de busca por código ou nome, marque os procedimentos aplicáveis e confira a lista de selecionados (cada item tem botão **“Remover”**).

Ao final, clique em **“Salvar paciente”**. A confirmação é a mensagem **“Paciente salvo com sucesso.”**.

> O seletor **“Unidade de atendimento”** só aparece para administradores. Cadastros feitos pela recepção herdam automaticamente a unidade da própria conta.

### 5.2 Buscar um paciente

Menu **“Pacientes”** (caminho `/patients`).

- A busca aceita **CPF, prontuário/laudo completo ou nome**. Buscas por nome com menos de 3 caracteres não retornam resultados.
- A tabela mostra CPF/documento, prontuário e telefone **mascarados** (apenas os 4 últimos caracteres visíveis) — isso é proteção de dados, não erro.
- Em cada linha há atalhos: o nome abre o **histórico** do paciente; **“Editar cadastro”** abre a ficha; **“Imprimir ficha”** abre a folha de frequência.

### 5.3 Registrar presença

Menu **“Presença”** (caminho `/attendance`).

1. Selecione o paciente na lista. Cada opção mostra o nome e o documento/prontuário **mascarados** — confirme o paciente pelos 4 últimos dígitos. **Só aparecem pacientes com biometria cadastrada**; se a lista exibir “Nenhum paciente com biometria ativa”, complete o cadastro biométrico primeiro.
2. Informe a **Amostra biométrica** — o mesmo token registrado no cadastro do paciente.
3. Preencha **Observações do atendimento** se necessário e clique em **“Confirmar presença”**.

Em caso de sucesso, aparece **“Presença registrada com sucesso.”** e o painel lateral **“Comprovante”** passa a apontar para o comprovante recém-gerado.

### 5.4 Abrir o comprovante de presença

O comprovante é um arquivo de texto gerado a cada presença confirmada. Ele contém dados do atendimento e por isso é **protegido por reautenticação**:

- Na tela de Presença ou de Registros, clique em **“Liberar comprovante”** (ou **“Abrir comprovante”** no Painel).
- O sistema abre a tela de **reautenticação**: confirme sua **senha** e escreva o **motivo do acesso** (seção 7).
- Após liberar, o texto do comprovante fica visível e o link **“Abrir comprovante”** / **“Abrir versao texto”** baixa a versão completa (`/receipts/<número>.txt`).

A liberação vale só para aquele comprovante específico e expira em cerca de 10 minutos.

### 5.5 Histórico do paciente

Na lista de pacientes, clique no **nome** do paciente (caminho `/patients/<id>/history`). A página mostra a ficha resumida (dados mascarados e foto) e a tabela de presenças, com filtro por **Semana**, **Mês**, **Ano** ou **Todo o histórico**.

O histórico geral de todas as presenças fica no menu **“Registros”** (`/records`), com paginação e o detalhe/comprovante do registro selecionado.

### 5.6 Folha de frequência (impressão)

Em qualquer lista ou histórico, clique em **“Imprimir ficha”** (caminho `/patients/<id>/frequency-sheet`). Abre-se a **“Ficha de frequência individual”** em formato próprio para papel, com os dados do paciente, os procedimentos e a tabela de frequências. O campo **Unidade de cadastro** mostra a unidade atual do paciente e fica em branco se nenhuma tiver sido atribuída. Use o botão **“Imprimir ficha”** da barra superior para enviar à impressora e **“Voltar”** para retornar ao histórico.

---

## 6. Rotinas do administrador

O menu **“Usuários”** (`/users`) exige reautenticação já na entrada: informe senha e motivo antes de ver a página (seção 7).

### 6.1 Criar usuário

No painel **“Criar usuário”**:

| Campo | Regra |
|---|---|
| Usuário | 4 a 64 caracteres (ex.: `recepcao.turno1`). |
| Papel | Administrador, Recepção ou Auditoria. |
| Unidade de atendimento | Opcional — **leia a seção 6.2 antes de deixar em branco**. |
| Usuário ativo | Marcado por padrão; desmarque para criar a conta já desativada. |
| Senha inicial | 12 a 128 caracteres. |

Clique em **“Criar usuário”**. Confirmação: **“Usuário criado com sucesso.”**. No primeiro login, a pessoa fará o cadastro do autenticador (seção 2.2).

### 6.2 Unidade de atendimento — regra que costuma surpreender

A unidade controla **quais pacientes a conta enxerga**:

- **Administrador:** vê todos os pacientes, de todas as unidades. A visão global é exclusiva deste papel.
- **Recepção/Auditoria com unidade definida:** vê os pacientes da própria unidade **e também** os pacientes sem unidade.
- **Recepção/Auditoria sem unidade definida:** vê **somente** os pacientes sem unidade — não herda visão global.

Na prática: se um recepcionista “não encontra” pacientes que existem, o primeiro ponto a conferir é a coluna **Unidade** da conta dele na tela de Usuários. Pacientes cadastrados pela recepção herdam a unidade da conta que os cadastrou; apenas administradores podem atribuir ou trocar a unidade de um paciente na ficha.

### 6.3 Editar ou desativar usuário

Na tabela **“Usuários e perfis”**, cada linha permite alterar **papel**, **unidade**, o estado **“Ativo”** e definir uma **nova senha** (opcional) — depois clique em **“Salvar”**. Confirmação: **“Usuário atualizado com sucesso.”**.

- **Desativar** (desmarcar “Ativo”) bloqueia o login imediatamente, sem apagar a conta. É o caminho recomendado para desligamentos.
- Se um administrador editar **a própria conta**, a sessão dele é encerrada por segurança e ele volta à tela de login com o aviso “Sessão encerrada. Entre novamente com as políticas atualizadas.”.

### 6.4 Resetar o MFA de quem perdeu o celular

Quando um usuário perde o aparelho **e** os códigos de backup, não existe recuperação pela própria conta — isso é proposital, para que ninguém contorne o segundo fator sozinho. O caminho é administrativo:

1. Em **“Usuários”**, localize a pessoa e clique em **“Resetar MFA”**.
2. Confirme o aviso: “Zerar o segundo fator (MFA) deste usuário? Ele fará novo cadastro no próximo login.”.
3. A operação exige reautenticação (se a janela tiver expirado, o sistema pedirá senha e motivo novamente) e fica registrada na auditoria.

Confirmação: **“Segundo fator (MFA) zerado. O usuário fará novo cadastro no próximo login.”**. No próximo login, o usuário verá de novo a tela do QR code e receberá novos códigos de backup.

### 6.5 Ler a trilha de auditoria

Menu **“Auditoria”** (`/audit`) — disponível para administradores e auditores, sempre com reautenticação na entrada.

A tabela lista os eventos do sistema (logins, cadastros, presenças, acessos negados, aberturas de comprovante etc.) com data, ator, ação, entidade, status e rota. Pontos de leitura:

- **Nenhum dado pessoal em texto claro:** os registros guardam apenas identificadores numéricos, ação e hashes; metadados sensíveis são redigidos automaticamente antes de gravar.
- O indicador **“Cadeia”** no topo mostra a integridade da trilha: **“Integra”** significa que nenhum registro foi adulterado; **“Alerta”** indica corrupção ou adulteração e deve ser reportado imediatamente ao responsável técnico.
- A própria consulta à auditoria também gera um evento — quem lê a trilha deixa rastro nela.

---

## 7. Reautenticação — a tela “Liberar acesso sensível”

Mesmo com a sessão aberta, algumas áreas pedem uma confirmação extra. A tela de reautenticação aparece antes de:

- abrir a **trilha de auditoria**;
- abrir **comprovantes** de presença (inclusive o preview nas telas de Presença e Registros);
- entrar na **administração de usuários** (e nas ações dessa tela, como criar, editar e resetar MFA);
- **remover** um paciente.

Como funciona:

1. Digite a sua **senha atual**.
2. Escreva o **motivo do acesso** — texto objetivo entre 8 e 180 caracteres (ex.: “conferência do comprovante 153 a pedido do faturamento”). Motivos vazios ou genéricos demais são recusados com a mensagem “Informe um motivo objetivo para liberar o acesso sensível.”.
3. Clique em **“Liberar acesso”**.

O que fica registrado: o escopo liberado e um **hash** do motivo (uma impressão digital matemática do texto) com o seu tamanho — **o texto do motivo não fica gravado em claro**, mas o registro comprova que um motivo foi dado.

A liberação vale por **cerca de 10 minutos**, apenas para aquele tipo de acesso (e, no caso de comprovantes e remoção, apenas para aquele registro/paciente específico). Depois disso, o sistema pede senha e motivo de novo. A liberação para **remoção de paciente é de uso único**: após uma remoção, uma nova remoção exige nova reautenticação.

---

## 8. Sessão: expiração e sessão única

- **Inatividade:** a sessão expira após **15 minutos** sem uso. Qualquer clique renova a contagem.
- **Teto absoluto:** independentemente de atividade, a sessão dura no máximo **4 horas**; depois disso é preciso entrar de novo (senha + código do app).
- **Sessão única por usuário:** cada conta só mantém **uma** sessão ativa. Entrar em outro computador (ou outro navegador) **derruba a sessão anterior** na hora. Se você foi “deslogado sozinho”, a causa mais provável é um login com a sua conta em outra máquina — se não foi você, avise o administrador e troque a senha.
- Ao sair de perto do computador, use o botão **“Sair”**. Em balcões compartilhados, nunca deixe a sessão aberta.

Quando a sessão expira, o sistema simplesmente volta para a tela de login; nada é perdido além de formulários não enviados.

---

## 9. Remover paciente do cadastro ativo

“Remover” um paciente **não apaga o histórico** — e **não tem desfazer**. O que acontece:

- nome, documentos, contato, foto e biometria são removidos do cadastro ativo;
- a biometria e os comprovantes do paciente são excluídos;
- o histórico mínimo de presenças é preservado com IDs, datas e auditoria, enquanto
  os identificadores diretos são removidos do cadastro ativo. A equipe responsável avalia
  a retenção e a possibilidade de reidentificação desse conjunto.

Como fazer (perfis com edição de pacientes):

1. Abra a ficha do paciente (**“Editar cadastro”**).
2. Na área inferior da ficha, clique em **“Liberar remoção”** e conclua a reautenticação (senha + motivo).
3. De volta à ficha, leia o aviso e clique em **“Remover do sistema”**.

Confirmação: **“Paciente removido do fluxo operacional com histórico anonimizado.”**. A partir daí a ficha exibe apenas o estado “Paciente removido do fluxo operacional”, sem dados pessoais. **Não há função de desfazer na interface.** Backups anteriores podem conter dados
removidos; o TI aplica a política de retenção e considera essas remoções ao recuperar
um backup. Em caso de dúvida, prefira corrigir o cadastro.

---

## 10. Erros e mensagens comuns

| O que aparece | O que significa | O que fazer |
|---|---|---|
| “Credenciais inválidas.” | Usuário ou senha errados. | Confira e tente de novo; após muitos erros a conta bloqueia temporariamente. |
| “Muitas tentativas de login. Tente novamente em aproximadamente N minuto(s).” | Bloqueio temporário por tentativas seguidas (por usuário e por máquina de origem). | Aguarde o tempo indicado. O bloqueio expira sozinho. |
| “Código de verificação inválido.” | O código do app (ou de backup) não confere. | Verifique a hora automática do celular; códigos de backup já usados não valem de novo. |
| “Muitas tentativas. Aguarde alguns minutos e tente novamente.” | Bloqueio temporário na etapa do código (MFA). | Aguarde alguns minutos antes de tentar de novo. |
| “Sessão de login expirou. Recarregue a página e tente novamente.” | A página de login ficou aberta tempo demais antes do envio. | Recarregue a página e entre de novo. |
| “Acesso negado.” (erro 403) | Seu perfil não tem permissão para essa página ou a confirmação de segurança falhou. | Se acredita que deveria ter acesso, fale com um administrador. |
| “Acesso não autorizado.” | O paciente pertence a outra unidade de atendimento. | Verifique a unidade da sua conta (seção 6.2). |
| “Muitas requisições. Aguarde alguns instantes e tente novamente.” (erro 429) | Excesso de cliques/ações em pouco tempo. | Aguarde alguns segundos e repita a ação. |
| Volta inesperada para a tela de login | Sessão expirada (15 min sem uso, teto de 4 h) ou login da mesma conta em outra máquina. | Entre novamente. Se não foi você em outra máquina, avise o administrador. |
| “Rota não encontrada.” (erro 404) | Endereço digitado errado ou link antigo. | Navegue pelo menu. |
| “Falha interna. Consulte a equipe responsável.” (erro 500) | Erro do sistema. | Anote o horário e o que estava fazendo e acione o suporte técnico. |
| “Comprovante protegido. Reautentique a sessão…” | O preview do comprovante exige reautenticação. | Clique em “Liberar comprovante” e confirme senha + motivo. |

---

## 11. Guia rápido — “quero fazer X”

| Quero… | Caminho na tela |
|---|---|
| Entrar no sistema | Tela de login → senha → código do app autenticador |
| Cadastrar paciente | Menu **Cadastrar paciente** → preencher ficha → foto → amostra biométrica → **Salvar paciente** |
| Encontrar um paciente | Menu **Pacientes** → buscar por CPF, prontuário completo ou nome |
| Registrar presença | Menu **Presença** → selecionar paciente → informar amostra biométrica → **Confirmar presença** |
| Abrir um comprovante | Painel/Presença/Registros → **Liberar comprovante** → senha + motivo → **Abrir comprovante** |
| Ver o histórico de um paciente | Menu **Pacientes** → clicar no nome do paciente → filtrar por semana/mês/ano |
| Imprimir a folha de frequência | Lista ou histórico do paciente → **Imprimir ficha** → **Imprimir ficha** na barra superior |
| Editar um cadastro | Menu **Pacientes** → **Editar cadastro** → alterar → **Atualizar paciente** |
| Remover (anonimizar) paciente | Ficha do paciente → **Liberar remoção** → senha + motivo → **Remover do sistema** — **sem desfazer** |
| Criar uma conta de usuário | Menu **Usuários** (admin) → senha + motivo → **Criar usuário** |
| Desativar uma conta | Menu **Usuários** → desmarcar **Ativo** na linha do usuário → **Salvar** |
| Resetar o MFA de alguém | Menu **Usuários** → **Resetar MFA** na linha do usuário → confirmar |
| Consultar a auditoria | Menu **Auditoria** (admin/auditoria) → senha + motivo |
| Encerrar a sessão | Botão **Sair** no topo da tela |
| Sair de um login iniciado por engano na etapa do código | Botão **Sair e trocar de usuário** na tela do código |
