"""Idiomas do app: textos visíveis ao usuário que o servidor devolve.

pt-BR é a fonte de verdade da copy (o texto de sempre) e o fallback; en é o
inglês de produto (não tradução literal). Novo idioma = um arquivo
`co/locales/<código>.json` com `"_nome"` (nome no próprio idioma) e as chaves
que quiser traduzir; o que faltar cai no pt-BR.

Exceções de domínio carregam uma `Mensagem` (str com o texto pt-BR + chave e
variáveis): `str(exc)` continua idêntico ao de antes e a rota traduz com
`traduzir(valor, idioma)` no idioma da requisição. Todos os módulos do app
levantam `Mensagem` (sessions, repo e anexos inclusive); texto pt-BR solto que
ainda chegue (código antigo, terceiros) é reconhecido pelo molde (`de_texto`),
só como rede de segurança.

Títulos montados pelo app (aba, conversa duplicada, continuação) também são
`Mensagem`: guardados com chave e variáveis (`para_json`/`de_json`), voltam no
idioma de quem lê; o título digitado pelo usuário é texto puro e não muda.

Não passa por aqui: payloads de hook, nomes de eventos, dados de transcript,
identificadores e códigos (estados, motivos), que o front traduz.
"""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator

PADRAO = "pt-BR"
HEADER = "X-CO-Lang"
PREF_IDIOMA = "idioma"  # preferência no banco (tabela preferencias)

NOMES: dict[str, str] = {"pt-BR": "Português (Brasil)", "en": "English"}

PT_BR: dict[str, str] = {
    # ---- API / geral
    "api.token_invalido": "token inválido",
    "api.requisicao_invalida": "Requisição inválida: {campos}.",
    "api.json_invalido": "Requisição inválida: o corpo não é um JSON válido.",
    "idioma.nao_suportado": "Idioma não suportado: {codigo}.",
    "pasta.nao_encontrada": "Pasta não encontrada: {pasta}",
    "pasta.seletor_indisponivel": "Seletor de pasta indisponível no modo navegador.",
    # ---- agentes (perfis de CLI)
    "cli.personalizado_nao_encontrado": "Agente personalizado não encontrado.",
    "cli.desconhecido": "Agente desconhecido: {cli}",
    "cli.nome_vazio": "Informe o nome do agente.",
    "cli.comando_vazio": "Informe o comando que abre o agente.",
    "clis.comando_personalizado_vazio": "comando personalizado vazio",
    "clis.desconhecido": "agente desconhecido: {cli}",
    "clis.so_novo": "{agente} só abre conversa nova",
    "clis.comando_vazio": "{agente}: comando vazio",
    # ---- launcher
    "launcher.modo_invalido": "modo inválido: {modo}",
    "launcher.nao_permite.resume": "{agente} não permite retomar conversa",
    "launcher.nao_permite.fork": "{agente} não permite duplicar conversa",
    "launcher.nao_permite.novo": "{agente} não permite abrir conversa nova",
    "launcher.nao_permite.shell": "{agente} não permite shell",
    "launcher.exige_id": "retomar ou duplicar exige o ID da conversa",
    "launcher.prompt_so_novo": "mensagem inicial só em conversa nova",
    "launcher.sem_prompt": "{agente} não aceita mensagem inicial",
    # ---- abrir externo
    "externo.so_http": "Só URLs http(s).",
    "externo.arquivo_absoluto": "Informe o caminho absoluto do arquivo.",
    "externo.so_anexos": "Só arquivos gerados pelo app nesta execução (anexos do terminal).",
    "externo.arquivo_sumiu": "O arquivo não existe mais: {alvo}",
    "externo.so_arquivos_projeto": "Só arquivos dentro da pasta de um Projeto cadastrado.",
    "externo.caracteres_vscode": "O caminho tem caracteres que o VS Code (code.cmd) não recebe com segurança.",
    "externo.pasta_absoluta": "Informe o caminho absoluto da pasta.",
    "externo.so_pasta_projeto": "Só a pasta de um Projeto cadastrado ou uma subpasta dela.",
    "externo.tipo_invalido": "tipo deve ser url, pasta, vscode, vscode_arquivo, arquivo ou pasta_do_arquivo.",
    "externo.falha_abrir": "Não foi possível abrir {alvo}: {erro}",
    "repo.vscode_ausente": "VS Code (code) não encontrado no PATH.",
    "repo.tipo_invalido": "tipo inválido: {tipo}",
    "git.caminho_invalido": "Caminho inválido: só arquivos dentro do repositório da aba, relativos à raiz.",
    "git.so_tocados": "Só arquivos que o agente desta aba editou (Arquivos do Bordo).",
    # ---- Projetos
    "projeto.nao_encontrado": "Projeto não encontrado.",
    "projeto.pasta_sumiu": "Pasta do Projeto não existe mais: {pasta}",
    "hub.nome_vazio": "Informe o nome do Projeto.",
    "hub.pasta_vazia": "Informe a pasta do Projeto.",
    "hub.caminho_relativo": "Informe um caminho absoluto (ex.: C:\\Projetos\\meu-repo).",
    "hub.pasta_duplicada": "Essa pasta já é o Projeto '{nome}'.",
    "hub.falha_subpasta": "Não foi possível criar a subpasta {pasta}: {erro}",
    "hub.nome_duplicado": "Já existe um Projeto chamado '{nome}'.",
    # ---- workspaces (Projeto com várias pastas)
    "ws.tipo_invalido": "Tipo de Projeto inválido: {tipo}. Use pasta ou workspace.",
    "ws.sem_pastas": "Um workspace precisa de pelo menos uma pasta.",
    "ws.pasta_relativa": "Informe o caminho absoluto de cada pasta do workspace: {pasta}",
    "ws.pasta_repetida": "A pasta {pasta} aparece mais de uma vez no workspace.",
    "ws.alias_invalido": "Alias inválido: '{alias}'. Use letras minúsculas, números e hífen (ex.: backend-api).",
    "ws.alias_duplicado": "O alias '{alias}' já é de outra pasta deste workspace.",
    "ws.alias_reservado": "O alias '{alias}' é reservado pelo app. Escolha outro.",
    "ws.principal_multipla": "Marque só uma pasta como principal.",
    "ws.arquivo_invalido": "Informe o caminho absoluto de um arquivo .code-workspace.",
    "ws.arquivo_nao_encontrado": "Arquivo .code-workspace não encontrado: {arquivo}",
    "ws.arquivo_ilegivel": "Não foi possível ler o .code-workspace: {erro}",
    "ws.arquivo_sem_pastas": "O .code-workspace não lista nenhuma pasta local.",
    "ws.nao_eh_workspace": "Esse Projeto não é um workspace.",
    "ws.alias_desconhecido": "Este workspace não tem a pasta '{alias}'.",
    "ws.pasta_so_novo": "A pasta principal só pode ser trocada ao abrir uma conversa nova ou um terminal.",
    "ws.mapa": (
        "Workspace {nome}, aberto pelo {produto} com várias pastas (alias = caminho): {pastas}. "
        "Pasta de trabalho atual: {atual}. Antes de trabalhar numa pasta, leia o CLAUDE.md dela. "
        "Agentes, skills e comandos de uma pasta X são invocados como X:Nome; os da pasta atual, sem prefixo. "
        "Os das outras pastas também podem aparecer sem prefixo: sempre use a forma X:Nome para eles."
    ),
    # ---- conversas
    "conversa.de_outro_projeto": "A conversa {session_id} é de outro Projeto.",
    "conversa.nao_encontrada": "Conversa não encontrada: {session_id}",
    "conversa.paginacao": "Use desde_turno >= 1, limite entre 1 e 500 e ate_turno >= 0.",
    "conversa.turno_inexistente": "A conversa tem {total} turno(s); o turno {turno} não existe.",
    "campo.nao_nulo": "'{campo}' não pode ser nulo.",
    "busca.hub_invalido": "hub_id deve ser o número de um Projeto ou 'todos'.",
    # ---- Duplicar
    "fork.falha_gravar": "Não foi possível gravar o arquivo da conversa duplicada: {erro}",
    "fork.rotulo": "{titulo} (turno {turno})",
    # ---- Tópicos
    "topico.nao_encontrado": "Tópico não encontrado.",
    "topico.sem_conversas": "O Tópico não tem conversas para continuar.",
    "topico.de_outro_projeto": "Esse Tópico não pertence a este Projeto.",
    "topico.nome_vazio": "Informe o nome do Tópico.",
    "topico.nome_duplicado": "Já existe um Tópico chamado '{nome}' neste Projeto.",
    "topico.estranhos": "Tópicos que não são deste Projeto: {ids}",
    # ---- abas e terminais
    "aba.titulo.resume": "Retomar",
    "aba.titulo.fork": "Duplicar",
    "aba.titulo.shell": "Terminal",
    "aba.duplicar": "Duplicar: {rotulo}",
    "aba.continuar": "Continuar: {nome}",
    "aba.continuacao": "Continuação: {nome}",
    # título montado pelo app (re-renderizado no idioma atual; o digitado pelo usuário não muda)
    "aba.titulo_composto": "{projeto} · {rotulo}",
    "aba.titulo_conversa": "{modo}: {nome}",
    "fork.titulo_sessao": "↳ {rotulo}",
    "aba.nao_encontrada": "Aba não encontrada.",
    "aba.eh_terminal": "Esta aba é um terminal, não uma conversa com um agente.",
    "aba.terminal_encerrado": "O terminal desta aba já foi encerrado.",
    "terminal.nao_encontrado": "Terminal não encontrado.",
    "terminal.falha_abrir": "Falha ao abrir o terminal: {erro}",
    "terminal.grupo_no_shell": "grupo_id não se aplica ao terminal.",
    "retomar.nao_permite": "{agente} não permite retomar conversa.",
    "retomar.agente_rodando": "O agente ainda está rodando nesta aba.",
    "retomar.sem_conversa": "A aba ainda não tem uma conversa para retomar (o agente não chegou a abrir).",
    "retomar.nada_gravado": "Essa conversa não tem nada gravado para retomar; abra uma conversa nova.",
    "estado.so_trabalhando": "Só o estado 'trabalhando' pode ser marcado pelo front.",
    "estado.agente_parado": "O agente não está rodando nesta aba.",
    "reabrir.projeto_removido": "Projeto removido",
    "reabrir.pasta_sumiu": "pasta do Projeto não existe mais: {pasta}",
    "restauracao.agente_de_novo": "{agente} abriu de novo na mesma pasta (não dá para retomar a conversa dele)",
    "restauracao.agente_removido": "o agente não existe mais: {cli}",
    # ---- grupos de abas (faixa do topo) e janelas destacadas
    "grupo_aba.nao_encontrado": "Grupo de abas não encontrado.",
    "grupo_aba.nome_vazio": "Informe o nome do grupo.",
    "grupo_aba.nome_padrao": "Grupo {n}",
    "grupo_aba.layout_invalido": "Layout '{layout}' não existe. Use um destes: {validos}.",
    "grupo_aba.membro_sem_tid": "Cada aba do grupo precisa do tid.",
    "grupo_aba.membro_repetido": "A aba {tid} aparece duas vezes no grupo.",
    "grupo_aba.posicao_invalida": "Posição inválida para a aba {tid}: use um número inteiro a partir de 0.",
    "grupo_aba.aba_desconhecida": "A aba {tid} não está aberta nesta execução.",
    "grupo_aba.estranhos": "Grupos que não são desta execução: {ids}",
    "janela.alvo": "Informe grupo_aba_id ou tid (só um dos dois).",
    "janela.nao_encontrada": "Janela não encontrada.",
    "janela.falha_abrir": "Não foi possível abrir a janela: {erro}",
    "janela.titulo_grupo": "{produto} — {nome}",
    "janela.titulo_aba": "{produto} — {nome}",
    # ---- cor do Projeto
    "cor.invalida": "Cor inválida: '{cor}'. Use uma cor da paleta de Projeto ou #rrggbb.",
    "cor.contraste_baixo": "A cor {cor} fica apagada sobre o painel escuro. Escolha uma mais clara (contraste mínimo 3:1).",
    "cor_projeto.teal": "Verde-água",
    "cor_projeto.violeta": "Violeta",
    "cor_projeto.rosa": "Rosa",
    "cor_projeto.lima": "Lima",
    "cor_projeto.ciano": "Ciano",
    "cor_projeto.indigo": "Índigo",
    "cor_projeto.terroso": "Terroso",
    "cor_projeto.oliva": "Oliva",
    "cor_projeto.magenta": "Magenta",
    "cor_projeto.areia": "Areia",
    # ---- anexos
    "anexo.falha_salvar": "Não foi possível salvar o anexo: {erro}",
    "anexo.falha_salvar_nome": "Não foi possível salvar {nome}: {erro}",
    "anexo.grande_demais": "{nome}: maior que {mb} MB.",
    "anexo.grande_demais_curto": "{nome}: maior que {mb} MB",
    "anexo.falha_pasta": "Não foi possível criar a pasta de anexos.",
    "anexo.nomes_demais": "Nomes demais iguais na pasta de anexos.",
    "anexo.aviso_nao_encontrado": "{nome}: não encontrado",
    "anexo.aviso_grande_original": "{nome}: maior que {mb} MB — vai o caminho original",
    "anexo.aviso_vazio": "A área de transferência não tem arquivos nem imagem.",
    "anexo.nao_registrado": "Anexo não encontrado no registro.",
    "anexo.nao_e_imagem": "Este anexo não é uma imagem.",
    "anexo.sumiu": "O arquivo do anexo não existe mais.",
    "anexo.tipo_recusado": "O Cais não abre este tipo de arquivo (executável, script ou atalho). Use \"Mostrar na pasta\".",
    "anexo.confirmar_tipo": "Este tipo de arquivo pede confirmação antes de abrir.",
    # ---- Continuar em nova sessão (co/contexto.py)
    "ctx.titulo": "# Contexto do Tópico: {nome}",
    "ctx.gerado": "Projeto **{projeto}** · gerado em {quando} pelo {produto}.",
    "ctx.intro": (
        "Condensado das conversas deste Tópico, das mais recentes para as mais antigas. Contém só os prompts "
        "do usuário e o texto das respostas; saídas de ferramentas ficaram de fora e conversas longas perderam "
        "as mensagens mais antigas. As conversas originais continuam retomáveis pelo ID."
    ),
    "ctx.instrucao": "## Instrução para esta conversa",
    "ctx.usuario": "Usuário",
    "ctx.agente": "Agente",
    "ctx.conversa": "- Conversa `{session_id}` · {inicio} → {fim} · {n} mensagens",
    "ctx.omitidas": "_(… {n} mensagens mais antigas omitidas)_",
    "ctx.prompt": (
        "Leia o arquivo {caminho} com o contexto condensado das conversas anteriores do Tópico '{nome}' "
        "e retome o trabalho de onde parou. Se o arquivo tiver uma instrução no topo, siga-a. "
        "Comece resumindo em poucas linhas o estado atual e o próximo passo, e confirme comigo antes de agir."
    ),
    # ---- túnel entre abas (co/tunel.py)
    "tunel.aba_desconhecida": "Aba não encontrada ou fechada: {tid}",
    "tunel.poucos_membros": "Um canal do túnel precisa de pelo menos duas abas abertas.",
    "tunel.canal_nao_encontrado": "Canal do túnel não encontrado.",
    "tunel.membros_do_grupo": "Os membros do canal de um grupo são as abas do grupo: mude o grupo.",
    "tunel.nome_do_grupo": "O canal de um grupo usa o nome do grupo: renomeie o grupo.",
    "tunel.nome_vazio": "Informe o nome do canal.",
    "tunel.remover_grupo": "O canal de um grupo some quando o grupo é desfeito.",
    "tunel.destino_fora": "'{para}' não é membro deste canal do túnel.",
    "tunel.canal_obrigatorio": "Escolha o canal do túnel.",
    "tunel.sem_canal": "Esta aba não está em nenhum canal do túnel (aba solta só conversa por canal manual).",
    "tunel.varios_canais": "Esta aba está em mais de um canal; informe o canal: {canais}",
    "tunel.texto_vazio": "A mensagem está vazia.",
    "tunel.texto_grande": "Mensagem grande demais (máximo de {kb} KB).",
    "tunel.nao_membro": "Esta aba não é membro deste canal do túnel.",
    "tunel.para_si": "Não dá para mandar mensagem para a própria aba.",
    "tunel.sem_destino": "Ninguém mais neste canal para receber a mensagem.",
    "tunel.pausado": "O túnel deste canal está pausado pelo usuário.",
    "tunel.limite_canal": "Limite de {n} mensagens por minuto neste canal. Espere um pouco e seja mais conciso.",
    "tunel.limite_par": "Limite de {n} mensagens por minuto para o mesmo destino. Espere a resposta.",
    "tunel.limite_saltos": (
        "Limite de {n} respostas seguidas entre agentes. Pare de responder pelo túnel e devolva ao usuário."
    ),
    "tunel.sem_aba": "Chamada do túnel sem a aba de origem (X-CO-Tid).",
    "tunel.nada_a_entregar": "Nada pendente para entregar nesta mensagem.",
    "tunel.mensagem_nao_encontrada": "Mensagem do túnel não encontrada.",
    "tunel.agente_parado": "O agente desta aba não está rodando: a mensagem ficou na fila.",
    "tunel.nome_padrao": "Canal {n}",
    "tunel.voce": "você",
    "tunel.linha_entrega": "[Túnel] Mensagem de {de}: {texto}",
    "tunel.bloqueio_stop": (
        "Você tem {n} mensagem(ns) no túnel do Cais de {de}: “{previa}”. Use a ferramenta mensagens() "
        "do servidor cais para ler e responda pelo túnel com enviar(), de forma concisa. "
        "Não responda só para confirmar recebimento."
    ),
    "tunel.contexto_prompt": (
        "Há {n} mensagem(ns) não lida(s) no túnel do Cais (de {de}). Leia com mensagens() quando fizer sentido."
    ),
    "tunel.prompt_sistema": (
        "Você está numa aba do Cais com o túnel ativo: o servidor MCP 'cais' liga esta aba a outras abas "
        "(pares, enviar, mensagens, aguardar). Responda pelo túnel quando a mensagem vier de lá, seja conciso "
        "e não fique em loop de confirmações."
    ),
    "tunel.json_invalido": "{caminho} não é um JSON válido; nada foi alterado.",
    "tunel.falha_gravar": "Não foi possível gravar {caminho}: {erro}",
    # ---- título pelo assunto (co/titulo.py): as regras da skill já pedem pt-BR
    "titulo.instrucao_idioma": "",
    # ---- voz (co/voz.py)
    "voz.sem_microfone": "Nenhum microfone encontrado. Conecte um e tente de novo.",
    "voz.nao_pronta": "A voz não está pronta.",
    "voz.nao_ouvindo": "A voz não estava ouvindo.",
    "voz.pip_falhou": "Não foi possível instalar os pacotes da voz: {detalhe}",
    "voz.download_falhou": "Não foi possível baixar o modelo de voz: {detalhe}",
    "voz.falhou": "A voz falhou ao carregar: {detalhe}",
    "voz.tecla_invalida": "Tecla não suportada para falar: {tecla}.",
    "voz.aba_nao_encontrada": "Essa aba não está mais aberta.",
    "voz.texto_vazio": "Não há texto para enviar.",
}

EN: dict[str, str] = {
    "api.token_invalido": "invalid token",
    "api.requisicao_invalida": "Invalid request: {campos}.",
    "api.json_invalido": "Invalid request: the body isn't valid JSON.",
    "idioma.nao_suportado": "Unsupported language: {codigo}.",
    "pasta.nao_encontrada": "Folder not found: {pasta}",
    "pasta.seletor_indisponivel": "The folder picker isn't available in browser mode.",
    "cli.personalizado_nao_encontrado": "Custom agent not found.",
    "cli.desconhecido": "Unknown agent: {cli}",
    "cli.nome_vazio": "Enter the agent's name.",
    "cli.comando_vazio": "Enter the command that starts the agent.",
    "clis.comando_personalizado_vazio": "custom command is empty",
    "clis.desconhecido": "unknown agent: {cli}",
    "clis.so_novo": "{agente} only starts new conversations",
    "clis.comando_vazio": "{agente}: empty command",
    "launcher.modo_invalido": "invalid mode: {modo}",
    "launcher.nao_permite.resume": "{agente} can't resume conversations",
    "launcher.nao_permite.fork": "{agente} can't duplicate conversations",
    "launcher.nao_permite.novo": "{agente} can't start a new conversation",
    "launcher.nao_permite.shell": "{agente} can't open a shell",
    "launcher.exige_id": "resume and duplicate need the conversation ID",
    "launcher.prompt_so_novo": "an initial message only works in a new conversation",
    "launcher.sem_prompt": "{agente} doesn't take an initial message",
    "externo.so_http": "Only http(s) URLs.",
    "externo.arquivo_absoluto": "Enter the file's absolute path.",
    "externo.so_anexos": "Only files the app created in this run (terminal attachments).",
    "externo.arquivo_sumiu": "The file no longer exists: {alvo}",
    "externo.so_arquivos_projeto": "Only files inside a registered Project's folder.",
    "externo.caracteres_vscode": "The path has characters VS Code (code.cmd) can't receive safely.",
    "externo.pasta_absoluta": "Enter the folder's absolute path.",
    "externo.so_pasta_projeto": "Only a registered Project's folder or one of its subfolders.",
    "externo.tipo_invalido": "tipo must be url, pasta, vscode, vscode_arquivo, arquivo or pasta_do_arquivo.",
    "externo.falha_abrir": "Couldn't open {alvo}: {erro}",
    "repo.vscode_ausente": "VS Code (code) not found on PATH.",
    "repo.tipo_invalido": "invalid type: {tipo}",
    "git.caminho_invalido": "Invalid path: only files inside the tab's repository, relative to its root.",
    "git.so_tocados": "Only files this tab's agent edited (the Bordo's Files).",
    "projeto.nao_encontrado": "Project not found.",
    "projeto.pasta_sumiu": "The Project folder no longer exists: {pasta}",
    "hub.nome_vazio": "Enter the Project's name.",
    "hub.pasta_vazia": "Enter the Project's folder.",
    "hub.caminho_relativo": "Enter an absolute path (e.g. C:\\Projects\\my-repo).",
    "hub.pasta_duplicada": "This folder is already the Project '{nome}'.",
    "hub.falha_subpasta": "Couldn't create the subfolder {pasta}: {erro}",
    "hub.nome_duplicado": "A Project named '{nome}' already exists.",
    # ---- workspaces
    "ws.tipo_invalido": "Invalid Project type: {tipo}. Use pasta or workspace.",
    "ws.sem_pastas": "A workspace needs at least one folder.",
    "ws.pasta_relativa": "Enter the absolute path of each workspace folder: {pasta}",
    "ws.pasta_repetida": "The folder {pasta} appears more than once in the workspace.",
    "ws.alias_invalido": "Invalid alias: '{alias}'. Use lowercase letters, digits and hyphens (e.g. backend-api).",
    "ws.alias_duplicado": "The alias '{alias}' already belongs to another folder in this workspace.",
    "ws.alias_reservado": "The alias '{alias}' is reserved by the app. Pick another one.",
    "ws.principal_multipla": "Mark only one folder as the main one.",
    "ws.arquivo_invalido": "Enter the absolute path of a .code-workspace file.",
    "ws.arquivo_nao_encontrado": ".code-workspace file not found: {arquivo}",
    "ws.arquivo_ilegivel": "Couldn't read the .code-workspace file: {erro}",
    "ws.arquivo_sem_pastas": "The .code-workspace file doesn't list any local folder.",
    "ws.nao_eh_workspace": "This Project isn't a workspace.",
    "ws.alias_desconhecido": "This workspace has no folder '{alias}'.",
    "ws.pasta_so_novo": "The main folder can only be changed when opening a new conversation or a terminal.",
    "ws.mapa": (
        "Workspace {nome}, opened by {produto} with several folders (alias = path): {pastas}. "
        "Current working folder: {atual}. Before working in a folder, read its CLAUDE.md. "
        "Agents, skills and commands of a folder X are invoked as X:Name; those of the current folder have no prefix. "
        "Those of other folders may also appear without a prefix: always use the X:Name form for them."
    ),
    "conversa.de_outro_projeto": "Conversation {session_id} belongs to another Project.",
    "conversa.nao_encontrada": "Conversation not found: {session_id}",
    "conversa.paginacao": "Use desde_turno >= 1, limite between 1 and 500, and ate_turno >= 0.",
    "conversa.turno_inexistente": "The conversation has {total} turn(s); turn {turno} doesn't exist.",
    "campo.nao_nulo": "'{campo}' can't be null.",
    "busca.hub_invalido": "hub_id must be a Project number or 'todos'.",
    "fork.falha_gravar": "Couldn't write the duplicated conversation's file: {erro}",
    "fork.rotulo": "{titulo} (turn {turno})",
    "topico.nao_encontrado": "Topic not found.",
    "topico.sem_conversas": "This Topic has no conversations to continue.",
    "topico.de_outro_projeto": "This Topic doesn't belong to this Project.",
    "topico.nome_vazio": "Enter the Topic's name.",
    "topico.nome_duplicado": "A Topic named '{nome}' already exists in this Project.",
    "topico.estranhos": "Topics that aren't in this Project: {ids}",
    "aba.titulo.resume": "Resume",
    "aba.titulo.fork": "Duplicate",
    "aba.titulo.shell": "Terminal",
    "aba.duplicar": "Duplicate: {rotulo}",
    "aba.continuar": "Continue: {nome}",
    "aba.continuacao": "Continued: {nome}",
    "aba.titulo_composto": "{projeto} · {rotulo}",
    "aba.titulo_conversa": "{modo}: {nome}",
    "fork.titulo_sessao": "↳ {rotulo}",
    "aba.nao_encontrada": "Tab not found.",
    "aba.eh_terminal": "This tab is a terminal, not a conversation with an agent.",
    "aba.terminal_encerrado": "This tab's terminal has already exited.",
    "terminal.nao_encontrado": "Terminal not found.",
    "terminal.falha_abrir": "Couldn't open the terminal: {erro}",
    "terminal.grupo_no_shell": "grupo_id doesn't apply to a terminal.",
    "retomar.nao_permite": "{agente} can't resume conversations.",
    "retomar.agente_rodando": "The agent is still running in this tab.",
    "retomar.sem_conversa": "This tab has no conversation to resume yet (the agent never started).",
    "retomar.nada_gravado": "Nothing was saved in this conversation to resume; start a new one.",
    "estado.so_trabalhando": "Only the 'trabalhando' state can be set by the front end.",
    "estado.agente_parado": "The agent isn't running in this tab.",
    "reabrir.projeto_removido": "Project removed",
    "reabrir.pasta_sumiu": "Project folder no longer exists: {pasta}",
    "restauracao.agente_de_novo": "{agente} opened again in the same folder (its conversation can't be resumed)",
    "restauracao.agente_removido": "the agent no longer exists: {cli}",
    "grupo_aba.nao_encontrado": "Tab group not found.",
    "grupo_aba.nome_vazio": "Enter the group's name.",
    "grupo_aba.nome_padrao": "Group {n}",
    "grupo_aba.layout_invalido": "There's no '{layout}' layout. Use one of: {validos}.",
    "grupo_aba.membro_sem_tid": "Each tab in the group needs its tid.",
    "grupo_aba.membro_repetido": "Tab {tid} appears twice in the group.",
    "grupo_aba.posicao_invalida": "Invalid position for tab {tid}: use a whole number from 0 up.",
    "grupo_aba.aba_desconhecida": "Tab {tid} isn't open in this session.",
    "grupo_aba.estranhos": "Groups that aren't from this session: {ids}",
    "janela.alvo": "Send grupo_aba_id or tid (only one of them).",
    "janela.nao_encontrada": "Window not found.",
    "janela.falha_abrir": "Couldn't open the window: {erro}",
    "janela.titulo_grupo": "{produto} — {nome}",
    "janela.titulo_aba": "{produto} — {nome}",
    "cor.invalida": "Invalid color: '{cor}'. Use a Project palette color or #rrggbb.",
    "cor.contraste_baixo": "The color {cor} is too faint on the dark panel. Pick a lighter one (minimum contrast 3:1).",
    "cor_projeto.teal": "Teal",
    "cor_projeto.violeta": "Violet",
    "cor_projeto.rosa": "Pink",
    "cor_projeto.lima": "Lime",
    "cor_projeto.ciano": "Cyan",
    "cor_projeto.indigo": "Indigo",
    "cor_projeto.terroso": "Clay",
    "cor_projeto.oliva": "Olive",
    "cor_projeto.magenta": "Magenta",
    "cor_projeto.areia": "Sand",
    "anexo.falha_salvar": "Couldn't save the attachment: {erro}",
    "anexo.falha_salvar_nome": "Couldn't save {nome}: {erro}",
    "anexo.grande_demais": "{nome}: larger than {mb} MB.",
    "anexo.grande_demais_curto": "{nome}: larger than {mb} MB",
    "anexo.falha_pasta": "Couldn't create the attachments folder.",
    "anexo.nomes_demais": "Too many files with the same name in the attachments folder.",
    "anexo.aviso_nao_encontrado": "{nome}: not found",
    "anexo.aviso_grande_original": "{nome}: larger than {mb} MB — using the original path",
    "anexo.aviso_vazio": "The clipboard has no files or image.",
    "anexo.nao_registrado": "Attachment not found in the registry.",
    "anexo.nao_e_imagem": "This attachment is not an image.",
    "anexo.sumiu": "The attachment file no longer exists.",
    "anexo.tipo_recusado": "Cais doesn't open this file type (executable, script or shortcut). Use \"Show in folder\".",
    "anexo.confirmar_tipo": "This file type needs confirmation before opening.",
    "ctx.titulo": "# Topic context: {nome}",
    "ctx.gerado": "Project **{projeto}** · generated {quando} by {produto}.",
    "ctx.intro": (
        "A condensed copy of this Topic's conversations, newest first. It keeps only the user's prompts "
        "and the text of the replies; tool output was left out, and long conversations lost their oldest "
        "messages. The original conversations can still be resumed by ID."
    ),
    "ctx.instrucao": "## Instructions for this conversation",
    "ctx.usuario": "User",
    "ctx.agente": "Agent",
    "ctx.conversa": "- Conversation `{session_id}` · {inicio} → {fim} · {n} messages",
    "ctx.omitidas": "_(… {n} older messages omitted)_",
    "ctx.prompt": (
        "Read the file {caminho}, which holds the condensed context of the previous conversations in the "
        "Topic '{nome}', and pick up the work where it left off. If the file has instructions at the top, "
        "follow them. Start with a short summary of the current state and the next step, and check with me "
        "before acting."
    ),
    "tunel.aba_desconhecida": "Tab not found or closed: {tid}",
    "tunel.poucos_membros": "A tunnel channel needs at least two open tabs.",
    "tunel.canal_nao_encontrado": "Tunnel channel not found.",
    "tunel.membros_do_grupo": "A group's channel members are the group's tabs: change the group instead.",
    "tunel.nome_do_grupo": "A group's channel uses the group's name: rename the group instead.",
    "tunel.nome_vazio": "Enter the channel name.",
    "tunel.remover_grupo": "A group's channel goes away when the group is ungrouped.",
    "tunel.destino_fora": "'{para}' isn't a member of this tunnel channel.",
    "tunel.canal_obrigatorio": "Pick the tunnel channel.",
    "tunel.sem_canal": "This tab isn't in any tunnel channel (a loose tab only talks through manual channels).",
    "tunel.varios_canais": "This tab is in more than one channel; pass the channel: {canais}",
    "tunel.texto_vazio": "The message is empty.",
    "tunel.texto_grande": "Message too large ({kb} KB max).",
    "tunel.nao_membro": "This tab isn't a member of this tunnel channel.",
    "tunel.para_si": "A tab can't message itself.",
    "tunel.sem_destino": "Nobody else in this channel to receive the message.",
    "tunel.pausado": "The user paused the tunnel for this channel.",
    "tunel.limite_canal": "Limit of {n} messages per minute in this channel. Wait a bit and be more concise.",
    "tunel.limite_par": "Limit of {n} messages per minute to the same recipient. Wait for the reply.",
    "tunel.limite_saltos": (
        "Limit of {n} back-to-back replies between agents. Stop replying through the tunnel and hand it back "
        "to the user."
    ),
    "tunel.sem_aba": "Tunnel call without the source tab (X-CO-Tid).",
    "tunel.nada_a_entregar": "Nothing pending to deliver for this message.",
    "tunel.mensagem_nao_encontrada": "Tunnel message not found.",
    "tunel.agente_parado": "The agent in this tab isn't running: the message stays queued.",
    "tunel.nome_padrao": "Channel {n}",
    "tunel.voce": "you",
    "tunel.linha_entrega": "[Tunnel] Message from {de}: {texto}",
    "tunel.bloqueio_stop": (
        "You have {n} message(s) in the Cais tunnel from {de}: “{previa}”. Use the mensagens() tool of the "
        "cais server to read them and reply through the tunnel with enviar(), concisely. "
        "Don't reply just to acknowledge."
    ),
    "tunel.contexto_prompt": (
        "There are {n} unread message(s) in the Cais tunnel (from {de}). Read them with mensagens() when it "
        "makes sense."
    ),
    "tunel.prompt_sistema": (
        "You are in a Cais tab with the tunnel on: the 'cais' MCP server links this tab to other tabs "
        "(pares, enviar, mensagens, aguardar). Reply through the tunnel when a message came from it, be concise "
        "and don't loop on acknowledgements."
    ),
    "tunel.json_invalido": "{caminho} isn't valid JSON; nothing was changed.",
    "tunel.falha_gravar": "Couldn't write {caminho}: {erro}",
    "titulo.instrucao_idioma": (
        "Write the title in English, even if the rules above ask for Brazilian Portuguese."
    ),
    "voz.sem_microfone": "No microphone found. Connect one and try again.",
    "voz.nao_pronta": "Voice isn't ready.",
    "voz.nao_ouvindo": "Voice wasn't listening.",
    "voz.pip_falhou": "Couldn't install the voice packages: {detalhe}",
    "voz.download_falhou": "Couldn't download the voice model: {detalhe}",
    "voz.falhou": "Voice failed to load: {detalhe}",
    "voz.tecla_invalida": "Unsupported push-to-talk key: {tecla}.",
    "voz.aba_nao_encontrada": "That tab is no longer open.",
    "voz.texto_vazio": "There's no text to send.",
}

TEXTOS: dict[str, dict[str, str]] = {"pt-BR": PT_BR, "en": EN}

PASTA_LOCALES = Path(__file__).resolve().parent / "locales"


IDIOMAS: tuple[str, ...] = tuple(TEXTOS)


def _carregar_locales(pasta: Path = PASTA_LOCALES) -> None:
    """`co/locales/<código>.json`: idioma novo (ou chaves a mais para um existente). Lido na partida."""
    global IDIOMAS
    if not pasta.is_dir():
        return
    for arq in sorted(pasta.glob("*.json")):
        try:
            dados = json.loads(arq.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(dados, dict):
            continue
        codigo = arq.stem
        nome = dados.pop("_nome", None)
        TEXTOS.setdefault(codigo, {}).update({str(k): str(v) for k, v in dados.items()})
        if nome or codigo not in NOMES:
            NOMES[codigo] = str(nome or codigo)
    IDIOMAS = tuple(TEXTOS)


_carregar_locales()


def disponiveis() -> list[dict[str, str]]:
    return [{"codigo": c, "nome": NOMES.get(c, c)} for c in IDIOMAS]


def normalizar(valor: Any, padrao: str | None = PADRAO) -> str | None:
    """Código suportado para "en-US", "pt", "pt_BR", "EN"…; senão `padrao`."""
    texto = str(valor or "").strip().replace("_", "-")
    if not texto:
        return padrao
    minus = {c.lower(): c for c in IDIOMAS}
    if texto.lower() in minus:
        return minus[texto.lower()]
    base = texto.split("-")[0].lower()
    if base in minus:
        return minus[base]
    for c in IDIOMAS:  # "pt" → "pt-BR", "pt-PT" → "pt-BR"
        if c.split("-")[0].lower() == base:
            return c
    return padrao


def _aceitos(cabecalho: str | None) -> str | None:
    """Primeiro idioma suportado do Accept-Language (pela ordem de q)."""
    itens = []
    for i, parte in enumerate((cabecalho or "").split(",")):
        partes = parte.strip().split(";")
        tag = partes[0].strip()
        if not tag or tag == "*":
            continue
        q = 1.0
        for p in partes[1:]:
            p = p.strip()
            if p.startswith("q="):
                try:
                    q = float(p[2:])
                except ValueError:
                    q = 0.0
        itens.append((-q, i, tag))
    for _q, _i, tag in sorted(itens):
        codigo = normalizar(tag, None)
        if codigo:
            return codigo
    return None


def idioma_salvo(store: Any) -> str | None:
    if store is None:
        return None
    try:
        return normalizar(store.preferencia(PREF_IDIOMA), None)
    except Exception:  # noqa: BLE001 — banco fechado/fake sem preferências: sem preferência
        return None


def idioma_do_navegador(request: Any) -> str | None:
    """Primeiro idioma suportado do Accept-Language da requisição (None se nenhum)."""
    headers = getattr(request, "headers", None) or {}
    return _aceitos(headers.get("accept-language"))


def idioma_da_requisicao(request: Any, store: Any = None) -> str:
    """X-CO-Lang > preferência salva "idioma" > Accept-Language > padrão."""
    headers = getattr(request, "headers", None) or {}
    codigo = normalizar(headers.get(HEADER), None)
    if codigo:
        return codigo
    if store is None:
        estado = getattr(getattr(request, "app", None), "state", None)
        store = getattr(estado, "store", None)
    return idioma_salvo(store) or _aceitos(headers.get("accept-language")) or PADRAO


class _Vars(dict):
    def __missing__(self, chave: str) -> str:
        return "{" + chave + "}"


class Mensagem(str):
    """Texto pt-BR (o de sempre) que lembra a chave e as variáveis para ser traduzido depois."""

    chave: str
    vars: dict[str, Any]

    def __new__(cls, chave: str, /, **vars: Any) -> "Mensagem":
        obj = super().__new__(cls, t(chave, PADRAO, **vars))
        obj.chave = chave
        obj.vars = vars
        return obj

    def em(self, idioma: str | None) -> str:
        return t(self.chave, idioma, **self.vars)


M = Mensagem


def t(chave: str, idioma: str | None = PADRAO, **vars: Any) -> str:
    """Texto da chave no idioma; sem ela, o pt-BR; sem nenhum, a própria chave."""
    codigo = normalizar(idioma) or PADRAO
    molde = TEXTOS.get(codigo, {}).get(chave)
    if molde is None:
        molde = PT_BR.get(chave)
    if molde is None:
        molde = chave
    if not vars:
        return molde
    valores = _Vars({k: (v.em(codigo) if isinstance(v, Mensagem) else v) for k, v in vars.items()})
    try:
        return molde.format_map(valores)
    except (ValueError, IndexError, AttributeError, KeyError):
        return molde


# ---- reconhecer texto pt-BR vindo de módulos que não usam Mensagem ----------

_RE_VAR = re.compile(r"\\\{(\w+)\\\}")
_MOLDES: list[tuple[re.Pattern[str], str]] | None = None


def _moldes() -> list[tuple[re.Pattern[str], str]]:
    global _MOLDES
    if _MOLDES is None:
        saida = []
        for chave, molde in PT_BR.items():
            literal = re.sub(r"\{\w+\}", "", molde)
            if len(literal.strip()) < 8 or chave.startswith(("ctx.", "aba.", "fork.", "titulo.")):
                continue  # só um placeholder ou texto curto demais: casaria com qualquer coisa
            padrao = _RE_VAR.sub(lambda m: f"(?P<{m.group(1)}>.+?)", re.escape(molde))
            saida.append((len(literal), re.compile(padrao, re.S), chave))
        saida.sort(key=lambda x: -x[0])
        _MOLDES = [(p, c) for _n, p, c in saida]
    return _MOLDES


def de_texto(texto: Any) -> Any:
    """Mensagem para um texto que bate com um molde pt-BR; senão o próprio texto."""
    if isinstance(texto, Mensagem) or not isinstance(texto, str):
        return texto
    for padrao, chave in _moldes():
        m = padrao.fullmatch(texto)
        if m:
            return Mensagem(chave, **m.groupdict())
    return texto


def de_excecao(exc: BaseException) -> Any:
    """A Mensagem da exceção (ou reconhecida pelo texto); senão str(exc)."""
    if exc.args and isinstance(exc.args[0], Mensagem) and len(exc.args) == 1:
        return exc.args[0]
    return de_texto(str(exc))


def traduzir(valor: Any, idioma: str | None) -> Any:
    """Mensagem → texto no idioma; str reconhecível → idem; o resto volta como veio (str puro)."""
    valor = de_texto(valor)
    if isinstance(valor, Mensagem):
        return valor.em(idioma)
    return valor


def no_idioma(valor: Any, idioma: str | None) -> Any:
    """Mensagem → texto no idioma; qualquer outro valor volta como veio (sem reconhecer molde).

    Para títulos: o que o usuário digitou nunca é "reconhecido" e traduzido por acaso."""
    return valor.em(idioma) if isinstance(valor, Mensagem) else valor


# ---- Mensagem guardada (títulos montados pelo app) ---------------------------------------------


def _var_para_json(v: Any) -> Any:
    if isinstance(v, Mensagem):
        return {"$m": _dict_da_mensagem(v)}
    if v is None or isinstance(v, (bool, int, float)):
        return v
    return str(v)


def _dict_da_mensagem(m: Mensagem) -> dict[str, Any]:
    return {"chave": m.chave, "vars": {k: _var_para_json(v) for k, v in m.vars.items()}}


def para_json(m: Mensagem) -> str:
    """Chave + variáveis (Mensagens aninhadas inclusive) num JSON curto, para guardar no banco."""
    return json.dumps(_dict_da_mensagem(m), ensure_ascii=False, separators=(",", ":"))


def _mensagem_do_dict(d: Any) -> Mensagem:
    if not isinstance(d, dict) or not isinstance(d.get("chave"), str):
        raise ValueError("mensagem guardada inválida")
    vars_ = {}
    for k, v in (d.get("vars") or {}).items():
        vars_[str(k)] = _mensagem_do_dict(v["$m"]) if isinstance(v, dict) and "$m" in v else v
    return Mensagem(d["chave"], **vars_)


def de_json(texto: Any) -> Mensagem | None:
    """A Mensagem de `para_json`; None se vazio ou ilegível (o chamador fica com o texto gravado)."""
    if not texto:
        return None
    try:
        return _mensagem_do_dict(json.loads(texto))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


# ---- idioma de quem está lendo (a requisição em curso) -----------------------------------------
#   O servidor põe aqui o X-CO-Lang da requisição (middleware); quem monta DTO longe da rota (o Store,
#   ao devolver título de conversa) lê sem precisar receber o request. Fora de requisição: None.

_IDIOMA_LEITOR: ContextVar[str | None] = ContextVar("co_idioma_leitor", default=None)


def definir_idioma_leitor(codigo: str | None) -> Any:
    return _IDIOMA_LEITOR.set(normalizar(codigo, None))


def idioma_leitor(store: Any = None) -> str:
    """X-CO-Lang da requisição em curso > preferência salva > pt-BR."""
    return _IDIOMA_LEITOR.get() or idioma_salvo(store) or PADRAO


@contextmanager
def como_leitor(codigo: str | None) -> Iterator[None]:
    """Lê no idioma dado (ex.: o rótulo de aba que vai para o agente, no idioma do app)."""
    marca = definir_idioma_leitor(codigo)
    try:
        yield
    finally:
        _IDIOMA_LEITOR.reset(marca)


__all__ = [
    "HEADER", "IDIOMAS", "M", "Mensagem", "NOMES", "PADRAO", "PREF_IDIOMA", "TEXTOS",
    "como_leitor", "de_excecao", "de_json", "de_texto", "definir_idioma_leitor", "disponiveis", "idioma_da_requisicao",
    "idioma_leitor", "idioma_salvo", "no_idioma", "normalizar", "para_json", "t", "traduzir",
]
