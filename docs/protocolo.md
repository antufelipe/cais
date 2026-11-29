# Protocolo `cais://`

*Sem GIF: o registro do Windows e o clique no aviso não aparecem numa captura da página.*

## O que é

Um protocolo próprio do Windows (`cais://aba/<id>`) que leva o Cais para a frente numa aba. É o que faz o clique num [aviso do Windows](notificacoes.md) abrir a aba que avisou.

## Para que serve

Sem ele, o aviso diz que uma conversa precisa de você, mas o clique só fecha o aviso, e você ainda procura a janela e a aba. Com ele, um clique e você está no terminal certo.

## Como registrar

Na pasta do app, num PowerShell:

```powershell
.\Iniciar-Cais.ps1 -Atalho
```

Isso cria o atalho "Cais" na Área de Trabalho e registra o protocolo em `HKCU\Software\Classes\cais`: só para o seu usuário, sem pedir administrador. Se você mover a pasta do app, rode `-Atalho` de novo. Toda cópia do Cais registra o mesmo protocolo, então vale o último `-Atalho` rodado.

## Como remover

```powershell
.\Iniciar-Cais.ps1 -RemoverProtocolo
```

Apaga a chave `HKCU\Software\Classes\cais` inteira e sai, sem abrir o app. Ele só apaga um `cais://` cujo comando tem exatamente a forma que o Cais grava; um registro de outro programa com o mesmo nome fica intacto. O atalho da Área de Trabalho você apaga como qualquer atalho.

## Segurança

- O registro aponta para o Python do app rodando `co\protocolo.py`, com a pasta de dados. Nada além disso é gravado no registro.
- Qualquer página ou programa pode disparar um link `cais://` (o navegador pergunta antes). Por isso o handler aceita **só** `cais://aba/` seguido de 12 caracteres hexadecimais, conferidos por regex sobre a URL inteira; qualquer outra coisa é recusada. **Nada da URL vira caminho, arquivo ou comando.**
- O handler lê `instancia.json` na pasta de dados (porta, token e processo do Cais aberto) e chama o servidor local em `127.0.0.1` com esse token. O pior que um link de fora consegue fazer é trazer o Cais para a frente.
- Sem Cais aberto, o clique abre o Cais nessa pasta de dados, sem parâmetro. Se o Cais aberto não responder, o clique não abre um segundo Cais ao lado.
- O aviso só leva o link quando o registro aponta para este handler e para a pasta de dados da instância que avisa. Caso contrário, o clique só fecha o aviso.
