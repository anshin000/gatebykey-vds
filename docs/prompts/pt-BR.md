# GateByKey Free — Português (Brasil)

[PROMPTS.md](../../PROMPTS.md#en) · [FREE.md](../../FREE.md)

Abra a pasta do aplicativo Python no Claude Code ou no Codex. Copie um único bloco para a conversa. Onde aparecer `my-vds`, substitua pelo seu alias SSH verificado. Nunca cole uma chave de API na instrução.
Para instalar, use uma cópia de desenvolvimento com o aplicativo parado e confira os [pré-requisitos](../../FREE.md#before-the-agent-runs). O GateByKey Free oferece chat de texto em Python com um único modelo fixo da OpenAI. O cadastro é automático. Os custos do VDS e do uso do modelo ficam por sua conta.

## Chave no VDS

Primeiro, o proprietário deve guardar a chave de API da OpenAI em um arquivo privado no VDS, em `~/.gatebykey/import/openai.key`. Não há chamadas ao modelo.

```text
Conecte este projeto Python ao GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Siga CLAUDE.md e FREE.md. Use meu alias SSH verificado my-vds.
A chave da OpenAI está no VDS. Cadastre o aplicativo, instale o conector,
atualize o código e verifique a conexão sem chamar o modelo.
Nunca abra nem exiba segredos.
```

## Transferência da chave do .env

**Uma única chamada à OpenAI, sujeita a cobrança.** Use um arquivo `.env` privado e fora do controle de versão. A ferramenta de linha de comando transfere a chave diretamente via SSH. Os backups e as demais cópias permanecem intactos.

```text
Conecte este projeto Python ao GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Siga CLAUDE.md e FREE.md. Use meu alias SSH verificado my-vds.
Autorizo o free.py a transferir OPENAI_API_KEY do .env diretamente para o meu VDS
via SSH e a fazer uma única chamada curta e paga à OpenAI.
Só remova a entrada após o sucesso da operação. Não abra o .env por conta própria nem exiba segredos.
Execute free.py check e informe o resultado. Não repita a chamada ao modelo.
```

## Aplicativo e conector no mesmo VDS

Use esta opção somente se aceitar que o usuário do aplicativo possa ler os arquivos do conector. Contas separadas no sistema operacional oferecem maior isolamento.

```text
Conecte este projeto Python ao GateByKey Free neste VDS.
https://github.com/anshin000/gatebykey-vds
Siga CLAUDE.md e FREE.md. Instale o conector na conta do usuário atual com --here.
A chave da OpenAI já está no arquivo de importação do VDS.
Cadastre o aplicativo, atualize o código e verifique a conexão sem usar SSH nem chamar o modelo.
Nunca abra nem exiba segredos.
```

## Verificação de compatibilidade offline

Requer Git e Python 3.12+. Só o download do repositório exige acesso à rede. O plano verifica a compatibilidade do código sem se conectar ao VDS ou ao provedor.

```text
Verifique se este projeto Python é compatível com o GateByKey.
https://github.com/anshin000/gatebykey-vds
Siga CLAUDE.md. Clone o repositório fora do projeto e execute apenas o plano offline
com integrate.py --project . Informe a compatibilidade e a contagem de chamadas.
Não aplique alterações, não faça cadastro, não acesse segredos, não use SSH nem chame modelos.
```

## Verificação de uma conexão existente

Use a pasta original do aplicativo e a conta original do sistema operacional. A verificação valida a resposta assinada do nó e a conexão com o serviço de retransmissão. Ela não testa a chave do provedor.

```text
Verifique a conexão existente deste projeto com o GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Siga CLAUDE.md e FREE.md. Clone o repositório fora do projeto.
Na pasta do aplicativo, use o ambiente Python dele para executar apenas free.py check.
Informe o estado sem abrir segredos. Não faça cadastro nem reinstalação,
não edite o projeto, não revogue o acesso nem chame modelos.
```
