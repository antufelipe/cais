# Preferências, tema e idioma

![Trocar para o tema claro, para inglês e de volta](img/preferencias-e-tema.gif)

## O que é

O menu **Preferências** (ícone no rodapé da lateral) reúne aparência, terminal, idioma, som e avisos, voz e túnel. Tudo muda na hora, sem reiniciar.

## Para que serve

Ajustar o Cais ao seu ambiente: tema claro para o dia, interface em inglês para quem não lê português, sons só quando o app está sem foco.

## O que tem

| Grupo | Opções |
|---|---|
| **Aparência** | Escuro, Claro ou Seguir o sistema |
| **Terminal** | Terminal claro no tema claro (por padrão o terminal fica escuro em qualquer tema, como os agentes esperam); Aceleração de GPU (WebGL), que volta sozinha ao modo DOM se a GPU falhar; Ao abrir, retomar onde parei ([detalhes](restaurar-estado.md)) |
| **Idioma / Language** | Português (Brasil) ou English. A interface troca ao vivo, e os títulos que o app monta ("Retomar: …", "Continuação: …") acompanham |
| **Som e avisos** | Som "precisa de você" e Som "terminou": Desligado, Só com o app sem foco ou Sempre, com **Ouvir**; volume Baixo, Médio ou Alto. No modo navegador, Notificações do navegador ([detalhes](notificacoes.md)) |
| **Voz** | Comando de voz e Tecla para falar ([detalhes](voz.md)) |
| **Túnel** | Registrar no Cursor Agent / Registrar no Gemini CLI ([detalhes](tunel.md#privacidade-e-segurança)) |

## Detalhes

- As preferências ficam no servidor local, na pasta de dados: a janela nativa abre numa porta nova a cada início e perde o armazenamento do navegador.
- Os sons são sintetizados na hora (não há arquivos de áudio), nunca se repetem em loop e tocam no máximo uma vez a cada 4 s.
- Um título que você digitou nunca é traduzido.
