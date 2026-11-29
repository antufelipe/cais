# Comando de voz

![Ligar a voz, segurar F9, falar e enviar o texto a outra aba](img/voz.gif)

## O que é

Um "aperte para falar" opcional: segure uma tecla, fale e solte. Começando com "Cais", a frase vira um comando (ir a um Projeto, a uma aba, abrir conversa, mandar um recado a outra aba). Sem "Cais", vira ditado na aba em foco. A transcrição é **local** e nenhum modelo de linguagem é chamado.

## Para que serve

Mandar um recado a outra aba ou trocar de Projeto sem largar o que está fazendo, e ditar um pedido longo sem digitar.

## Como usar

1. **Preferências › Voz › Comando de voz.** Na primeira vez o app mostra o tamanho do que vai baixar: os pacotes de voz (~310 MB instalados) e o modelo de fala base (~148 MB). O andamento aparece num aviso, com **Cancelar**.
2. Quando aparecer "Voz pronta", **segure F9** (a tecla muda em Preferências › Voz › Tecla para falar: F9, F8, F4, Pause ou Scroll Lock).
3. "Abrindo o microfone…" e depois "Ouvindo… 0:01": fale. Ao soltar, "Transcrevendo…".
4. O resultado depende da frase:
   - **"Cais, abre o projeto loja-online"**, **"Cais, vai para a aba API"**, **"Cais, nova conversa com Codex"**, **"Cais, próxima que precisa de mim"**, **"Cais, mostra o bordo"**: navega na hora, com um aviso do que foi feito.
   - **"Cais, avisa a aba API que rode os testes"**: abre a prévia **Enviar para outra aba**, com a aba de destino e o texto editável. **Enter** envia, **Esc** cancela.
   - **"Cais, fecha esta aba"**: sempre pede confirmação.
   - **Sem "Cais"**: o texto é colado na aba em foco, **sem Enter**, para você revisar.

## Detalhes e limites

- A voz entende os nomes que estão na tela agora: Projetos, títulos das abas, grupos e agentes. Um nome que não existe só gera o aviso "Não achei…"; ele nunca vira o Projeto ou a aba atual.
- Com um pedido de permissão aberto na aba de destino, nada é enviado (o Enter aprovaria a opção destacada). Num terminal PowerShell, ou com texto já digitado na aba de destino, o texto é colado sem Enter.
- Sem microfone, o app avisa ao segurar a tecla.
- Os pacotes (faster-whisper, sounddevice, rapidfuzz) não estão no `requirements.txt`: são instalados sob demanda.

## Privacidade

- O áudio é transcrito no seu PC (faster-whisper, modelo base). Ele **não sai da máquina e não é gravado em disco**.
- O comando é decidido por regras e busca aproximada contra os nomes da tela, **sem LLM**.
- A internet só é usada uma vez, para baixar os pacotes e o modelo (de uma revisão fixa) para `<dados>\voz\`. Depois funciona offline.
- Desligada, a voz não usa microfone nem memória. Para liberar o espaço, desligue e apague a pasta `<dados>\voz\`.

> Sobre a captura: sem microfone na gravação, as respostas do servidor de voz foram simuladas na página. A tela, o aviso de tamanho, os indicadores e a prévia são os reais; o comando foi interpretado pelo interpretador real do app, e o envio final à aba também é real.
