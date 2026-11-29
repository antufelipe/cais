# Documentação do Cais

Uma página por funcionalidade, com o que é, para que serve, como usar e os limites. O passo a passo de instalação, histórico, Tópicos e busca está no [guia de uso](../USO.md); a referência técnica (API, dados, módulos) está no [README da raiz](../README.md).

![Visão geral do Cais](img/visao-geral.gif)

## Funcionalidades

| Página | Em uma linha |
|---|---|
| [Visão geral](visao-geral.md) | uma janela para todas as conversas com agentes, cada uma numa aba com terminal real |
| [Estados das abas](estados.md) | `ATIVO`, `AGUARDA`, `SUBAG`, `PRONTO`…: quem precisa de você aparece primeiro |
| [Abas, grupos e grade](abas-e-grupos.md) | até seis terminais lado a lado, em grupos com layout próprio |
| [Paleta "Ir para…"](paleta.md) | Ctrl+K: qualquer Projeto, aba, conversa ou ação pelo nome |
| [Bordo](bordo.md) | o painel à direita: agora, subagentes, recap, arquivos, anexos, contexto e custo |
| [Conferir com o git](conferir-git.md) | git só leitura, sob demanda: o que o agente mudou e o que mudou por fora |
| [Túnel entre abas](tunel.md) | agentes de abas diferentes trocando mensagens, sem você de mensageiro |
| [Janela destacada](janela-destacada.md) | um grupo numa janela própria, num segundo monitor |
| [Retomar onde parei](restaurar-estado.md) | ao abrir, abas, grupos, aba ativa e Bordo voltam sozinhos |
| [Comando de voz](voz.md) | segure F9 e fale; transcrição local, sem LLM |
| [Preferências, tema e idioma](preferencias-e-tema.md) | claro ou escuro, português ou inglês, sons, voz e túnel |
| [Abertura](splash.md) | a tela de abertura enquanto o app sobe |
| [Notificações e sons](notificacoes.md) | piscada, selo, aviso do Windows e som quando você não está olhando |
| [Protocolo `cais://`](protocolo.md) | o clique no aviso leva à aba certa; como registrar e remover |
Nas páginas, `<dados>` é a pasta de dados do Cais: `%LOCALAPPDATA%\Cais` quando ele é aberto pelo `Iniciar-Cais.ps1`, ou a pasta indicada na variável `CO_DATA_DIR`.

## Sobre as capturas

Os GIFs foram gravados com o app real, rodando da fonte, com dados fictícios (Projetos `loja-online`, `api-pagamentos` e `app-mobile`):

- **Agente de demonstração.** As abas de "Claude" rodam um agente de roteiro, rotulado "agente de demonstração" na tela, não o Claude Code real. Ele manda os hooks de verdade, grava a conversa no formato real e edita arquivos de verdade num repositório fictício. Por isso estados, Bordo, Tripulação, túnel e git são os do servidor real.
- **Caminhos mascarados.** O começo dos caminhos foi trocado na página por `D:\dev` (Projetos) e `D:\cais-dados` (dados). O cursor do mouse foi desenhado por cima.
- **Tempo.** Esperas foram cortadas e a reprodução acelerada por igual, para caber em até 12 s. A [abertura](splash.md) está em tempo real.
- **Voz.** Sem microfone na gravação, as respostas do servidor de voz foram simuladas na página; a tela, os indicadores, a prévia, o interpretador do comando e o envio à aba são os reais.
- **Janela destacada.** Mostra o modo navegador (uma janela pop-up), não a janela nativa.
- **Retomar onde parei.** O "fechar" foi um encerramento forçado do servidor, não um fechamento normal.
- Sem captura: o `(N)` no título da janela (a página não tem barra de título), os avisos do Windows e o protocolo `cais://`.
