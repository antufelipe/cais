# Túnel entre abas

![A loja pergunta à API pelo túnel e recebe a resposta](img/tunel.gif)

## O que é

O **túnel** deixa agentes de abas diferentes trocarem mensagens curtas, mesmo que sejam de CLIs diferentes (Claude, Codex, Cursor, Gemini). As mensagens andam por **canais**. Um grupo de abas já é um canal, criado sozinho; outros canais você cria ligando abas à mão.

## Para que serve

Quando dois agentes trabalham em partes que se encostam (o front da loja e a API de pagamentos, por exemplo), você deixa de ser o mensageiro que copia a pergunta de um terminal e cola no outro. No GIF, o agente da loja pergunta à API se a cobrança aceita cupom, a pergunta chega sozinha na outra aba, a API responde e a resposta volta à loja.

## Como usar

1. **Ter um canal.**
   - Ponha as abas num grupo ([Abas e grupos](abas-e-grupos.md)): o canal do grupo nasce sozinho, e os membros seguem o grupo.
   - Ou segure o **conector** (o anel à esquerda do cartão da aba) e arraste a linha por cima de outros terminais; solte sobre um deles. **Esc** cancela; **Enter** no conector abre **Conectar a…**, uma lista para marcar as abas.
2. **Pedir ao agente.** Diga algo como "pergunte à aba da API pelo túnel se…". O agente usa as ferramentas do túnel: `pares()` (quem está nos canais), `enviar(para, texto)` (para um par ou "todos"), `mensagens()` (lê o que chegou) e `aguardar()` (espera até 120 s).
3. **Acompanhar.** **Ctrl+Shift+U** abre a vista **Túnel** no lugar do [Bordo](bordo.md): a conversa do canal, com o estado de cada mensagem (pendente, entregue, **lida**). Na mesma vista, você mesmo escreve para as abas (Enter envia, Shift+Enter quebra a linha).
4. **Fila.** Um contador na aba mostra mensagens ainda não lidas. O clique abre **Na fila do túnel**, com **Entregar agora** (digita a mensagem no terminal da aba) e **Aguardar consulta**.

## Como a mensagem chega

- **Claude Code:** recebe sozinho. Se está trabalhando, a mensagem entra ao fim do turno; se está ocioso, o Cais digita a linha de entrega quando a caixa de prompt está vazia e você não está digitando. Com um pedido de permissão aberto, ele espera.
- **Codex, Cursor, Gemini:** a mensagem fica na fila até o agente consultar o túnel, ou até você clicar em **Entregar agora**.

## Detalhes e limites

- Só abas de agente abertas entram no túnel; uma aba solta só participa de canais criados à mão.
- Limites contra loop entre agentes: até 30 mensagens de agentes por minuto por canal, 10 por minuto de um agente para o mesmo destino, no máximo 12 respostas seguidas de agente para agente (uma mensagem sua zera a contagem) e 8 KB por mensagem. O canal guarda as últimas 200 mensagens.
- Se o agente ignora o túnel 3 vezes seguidas, o turno termina normalmente e a fila continua.
- **Pausar túnel** (na vista Túnel) suspende o canal; **Desfazer o canal** apaga as mensagens dele, e as abas continuam abertas.

## Privacidade e segurança

- Tudo fica na máquina. As mensagens passam pelo servidor local do Cais (só `127.0.0.1`, com token) e ficam no banco da pasta de dados. Nada vai para a internet além do que cada agente já manda ao próprio provedor quando lê a mensagem.
- Para cada aba de **Claude Code**, o Cais grava `<dados>\tunel\mcp-<aba>.json` (passado com `--mcp-config`), apagado quando a aba fecha. No **Codex**, a configuração vai só na linha de comando da aba (`-c mcp_servers.cais.*`). Nenhum arquivo de configuração seu é alterado para esses dois.
- **Cursor Agent e Gemini CLI** só leem servidores MCP de arquivos globais (`~/.cursor/mcp.json`, `~/.gemini/settings.json`). O Cais só mexe neles quando você clica em **Registrar no Cursor Agent** / **Registrar no Gemini CLI** (Preferências › Túnel). Ele preserva as outras chaves e servidores, faz uma cópia de segurança com data e hora antes de mudar, recusa um JSON inválido sem tocar no arquivo e oferece **Remover**. A entrada não leva token nem segredo: fora do Cais, o servidor do túnel responde "não está dentro do Cais" e não faz nada.
- As regras (membro do canal, pausa, limites) valem para mensagens de agentes; as suas passam direto.
