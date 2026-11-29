# Conferir com o git

![Conferir com o git no Bordo: o que o agente mudou, o que mudou por fora e os commits](img/conferir-git.gif)

## O que é

Uma seção do [Bordo](bordo.md) que, **só quando você clica**, roda `git` em modo só leitura na pasta da aba e cruza o resultado com os arquivos que o agente tocou.

## Para que serve

A seção Arquivos do Bordo sabe o que o agente editou com as próprias ferramentas, mas não vê o que mudou por comandos (Bash), por você ou por outro agente. O Conferir com o git fecha essa lacuna antes de você revisar ou commitar: mostra o que de fato mudou no repositório desde o começo da conversa.

## Como usar

1. Abra o Bordo (**Ctrl+Shift+E** ou o botão **Bordo**).
2. Clique em **Conferir com o git** (ou, na paleta, "Bordo: conferir com o git").
3. Leia os grupos:
   - **O agente tocou e mudou**: arquivos que o agente editou e que o git vê como alterados (no GIF, `carrinho.ts` e o novo `cupom.ts`).
   - **Mudou fora dos Arquivos**: alterações que não vieram das edições do agente, como um README editado à mão.
   - **O agente tocou, o git não vê mudança**: já commitado, desfeito ou ignorado.
   - **Commits desde o início da conversa**.
4. Clique num arquivo para ver o diff contra o último commit. Um arquivo novo aparece inteiro; diffs enormes são cortados (256 KB).
5. Para ver de novo, **Conferir de novo**. A seção nunca se atualiza sozinha.

## Detalhes e limites

- "neste turno" e "antes da conversa" vêm da data de modificação do arquivo.
- Pasta fora de um repositório, `git` não instalado ou git lento (mais de 5 s) geram uma mensagem simples; o resto do Bordo segue igual. O `git` é dependência **opcional** do Cais.
- Para Codex, Cursor, Gemini e o Terminal, a seção funciona, mas sem separar o que foi do agente.

## Segurança: git só leitura

- Roda só quando você clica: nunca em polling, nunca a partir de um hook.
- Usa só comandos de leitura (`status`, `diff-index`, `log`), com `--no-optional-locks`, sem pager, sem diff externo e sem textconv. O `diff-index` é usado no lugar do `git diff` porque este regrava o `.git/index`. Nada é escrito no repositório.
- Cada comando é uma lista de argumentos, nunca uma linha de shell. Variáveis que redirecionariam o git (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_EXTERNAL_DIFF`…) saem do ambiente.
- A pasta vem do lançamento da aba, nunca da interface. O caminho do diff precisa ser relativo, dentro do repositório e fora de `.git`.
- Saída limitada (2 MB e 500 entradas por comando) e timeout de 5 s por comando.
- Os filtros `clean`/`smudge` configurados no próprio repositório continuam valendo, como em qualquer `git status`.
