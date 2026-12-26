# Configurar o leitor — roteiro para TI e fornecedor

> **Limite desta versão**. A simulação só funciona em ambiente local com
> dados fictícios. Produção exige preparação separada da base e recusa o
> texto do simulador. Configurar uma classe de leitor ainda exige integrar
> e homologar o canal autenticado de captura. Consulte o
> [aceite atual](aceite-seguranca.md) e o [guia de implantação](../DEPLOY.md).

O sistema foi desenvolvido e testado localmente, sem leitor físico disponível.
Ele entrega o cadastro, o fluxo de presença e o ponto de extensão para um conector.
A integração depende do equipamento e da plataforma de cada instalação.

## 1. O que precisa ser fornecido

Peça ao fornecedor do leitor estes dois componentes compatíveis com a plataforma
escolhida. Eles podem ser entregues juntos pelo mesmo integrador:

| Componente | Onde funciona | Função |
| --- | --- | --- |
| Captura do fabricante: driver, SDK e agente/integração do navegador | Computador em que o leitor está conectado | Capturar a digital e preencher `biometric_sample` no formulário. |
| Conector Python compatível com `BiometricProvider` | Processo/ambiente Python do servidor | Criar o template e comparar nova captura com o template salvo, usando o SDK ou serviço do fabricante. |

O navegador não acessa uma DLL Windows pelo simples preenchimento do `.env`.
Uma DLL Windows também não roda diretamente no container Linux. O fornecedor
define se o servidor usará um SDK compatível ou se consultará o serviço do agente.
Se já existir um conector compatível, basta instalá-lo e ativá-lo. Caso contrário,
o fornecedor implementa a adaptação descrita em [integração biométrica](integracao-biometrica.md).

Antes de adquirir o leitor, confirme: modelo/SDK, sistema operacional do posto,
suporte ao navegador usado e compatibilidade do conector com o servidor escolhido.
O projeto não declara compatibilidade prévia com uma marca/modelo específico.

## 2. Instalar e testar a captura no posto

1. Instale driver/SDK conforme o fabricante e confira a captura no utilitário do leitor.
2. Instale o agente ou integração de navegador fornecida pelo integrador.
3. Faça a integração preencher o campo `biometric_sample` de cadastro/edição
   (`/patients/new`) e de presença (`/attendance`) antes do envio normal do formulário.
4. Preserve os demais campos e o envio normal do formulário. O servidor continua
   responsável pela sessão, validação e registro da presença.

O valor enviado é uma **string de até 256 caracteres**, após remoção de espaços nas
extremidades. Em SDKs com capturas maiores, use uma referência compacta de captura
resolvida pelo conector/serviço do fornecedor. O token demonstrativo do simulador
não é um template de digital e não deve ser convertido em “biometria real”.

## 3. Instalar e ativar o conector no servidor

O fornecedor entrega o pacote Python e informa o nome `modulo:Classe`. A classe
tem construtor sem argumentos, `provider_name`, `enroll(sample)` e
`verify(sample, template)`; `self_test()` é opcional. Configurações específicas do
fabricante são lidas pelo próprio conector. O contrato completo descreve formatos,
erros e concorrência.

Instalação nativa, no mesmo ambiente virtual que executa a aplicação:

```bash
python -m pip install /caminho/fornecido/conector_exemplo.whl
```

Em Docker, instale esse pacote e suas dependências na etapa de construção da
imagem, antes de copiar o ambiente virtual para o runtime; reconstrua a imagem.
Instalar somente no Python do host não instala o conector no container. O pacote,
o caminho e eventuais bibliotecas do sistema são fornecidos pelo integrador.

Em produção, instale o adaptador como um arquivo `.py` de nível superior
em caminho de importação protegido. Defina `APP_BIOMETRIC_PROVIDER_SHA256`
com os 64 dígitos hexadecimais da versão homologada, obtidos por canal de
confiança. O módulo é conferido antes da importação. A forma com ponto,
como `integracao.leitor`, fica restrita ao desenvolvimento. Controle à parte
o SDK, os drivers e as bibliotecas nativas. O verificador só deve ser usado
com código previamente revisado em ambiente isolado.

No ambiente do serviço web, configure a classe e o resumo aprovado.

```dotenv
# Exemplo: substituir pelo módulo/classe do pacote instalado
APP_BIOMETRIC_PROVIDER=leitor_autorizado:LeitorExemplo
APP_ALLOW_MOCK_BIOMETRICS=false
```

Preencha também as variáveis do fabricante e reinicie o processo. Nenhuma mudança
na lógica de pacientes/presença é necessária para selecionar uma implementação
que já cumpra esse contrato. Instalação do ambiente: [DEPLOY](../DEPLOY.md).

## 4. Verificar antes do uso

Execute na raiz do projeto e no mesmo ambiente Python/configuração da aplicação:

```bash
python scripts/verificar_provider.py leitor_autorizado:LeitorExemplo
```

Essa primeira execução verifica partes do contrato. Sem amostras, o ciclo de
cadastro/verificação aparece como pulado e não comprova o funcionamento do leitor.
Um código de saída zero significa apenas que as verificações executadas não
reprovaram. Também confira avisos, itens pulados e a disponibilidade em `/readyz`.

Com referências de capturas de teste obtidas pelo fornecedor:

```bash
python scripts/verificar_provider.py leitor_autorizado:LeitorExemplo \
  --amostra "REFERENCIA_DE_CAPTURA_DE_TESTE" \
  --amostra-errada "REFERENCIA_DE_OUTRA_CAPTURA_DE_TESTE"
```

O comando reutiliza a amostra informada para testar serialização e comparação.
Uma referência consumível uma única vez exige uma referência de teste reutilizável
fornecida pelo integrador ou execução equivalente no seu ambiente de testes.
Não colocar imagem/template biométrico de paciente em argumento de comando.

## 5. Testar a integração

Em ambiente isolado e com dados de teste, confira os seguintes pontos.

- Cadastro pela interface com captura do equipamento.
- Nova captura do mesmo dedo aceitando a presença; outro dedo sendo recusado.
- Desconexão do leitor produzindo orientação de indisponibilidade, sem presença aceita.
- Comprovante, consulta e recuperação de cadastro após reiniciar a aplicação.
- Captura em cada posto que será utilizado, incluindo a comunicação com o servidor.

O verificador não mede precisão do equipamento nem substitui essa homologação.
Registre modelo, versões de driver, SDK e conector, plataforma e data dos testes.
Use uma base separada para a demonstração. Os registros `mock-token` não servem
para verificar amostras de um leitor físico.

A confirmação da presença exige uma amostra. Defina um procedimento alternativo
para os casos em que a captura seja inviável.
