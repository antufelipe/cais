"""Servidor MCP (stdio) do Cais para agentes externos (OpenBot e qualquer cliente MCP): o "Ferramental do Cais".

Só biblioteca padrão e nenhum import do pacote `co`: o cliente MCP lança este arquivo direto com o Python do
Cais. JSON-RPC 2.0, uma mensagem por linha (stdin/stdout em UTF-8).

Credencial (token de MEMBRO, nunca o principal), procurada nesta ordem a cada chamada:
1. a variável de ambiente CAIS_MEMBRO_TOKEN (com CAIS_DATA_DIR opcional);
2. `.cais/membro.json`, subindo pelas pastas a partir do cwd (o OpenBot roda o agente na pasta dele,
   ~/OpenBot/Agents/<id>/, e o kit de boas-vindas grava o arquivo lá);
3. CAIS_AGENTE_ID=<id do agente>: `<OPENBOT_AGENTS_DIR ou ~/OpenBot/Agents>/<id>/.cais/membro.json`.
Sem nenhuma: toda ferramenta explica como dar as boas-vindas ao agente no Cais.

A porta do Cais muda a cada início: vem de `<pasta de dados>/instancia.json` (o `data_dir` do membro.json,
CAIS_DATA_DIR, ou %LOCALAPPDATA%\\Cais). Nível, projetos, limites e travas ficam no servidor (co/ferramental.py).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

VERSAO = "1.0.0"
PROTOCOLOS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
AGUARDAR_MAX_S = 120
AGUARDAR_PADRAO_S = 60
INTERVALO_S = 1.0
PRAZO_HTTP_S = 15.0
HEADER = "X-Cais-Membro"
ARQ_CREDENCIAL = Path(".cais") / "membro.json"
NIVEIS = ("leitura", "conversa", "controle")

INSTRUCOES = (
    "Ferramental do Cais: o Cais é um app que roda abas de agentes de código (Claude, Codex, Cursor, Gemini) "
    "organizadas em projetos e grupos de abas. Você é um membro externo do Cais, com um nível de acesso.\n"
    "- Leitura: estrutura() primeiro; depois aba(tid), ler(tid), tarefas(tid), bordo(), aguardar_mudanca().\n"
    "- Conversa: pares(), enviar(para, texto), mensagens(), aguardar() — o túnel entre você e as abas.\n"
    "- Controle: escrever(tid, texto), abrir_aba(projeto, …), interromper(tid) — com travas no servidor.\n"
    "Etiqueta: leia antes de agir; prefira o túnel a escrever direto na aba; não interrompa aba trabalhando; "
    "nunca responda permissão sem o usuário pedir; mensagens curtas, sem confirmação de recebimento. "
    "Se o Cais recusar (nível, limite, trava), pare e conte ao usuário. Veja a skill `cais` para receitas."
)

TEXTOS = {
    "sem_credencial": (
        "Este agente ainda não recebeu o kit de boas-vindas do Cais (nenhum token de membro encontrado). "
        "No Cais: Equipe OpenBot › cartão do agente › \"Dar boas-vindas\" (ou Ferramental do Cais). "
        "O kit grava .cais/membro.json na pasta do agente. Outra opção: defina CAIS_MEMBRO_TOKEN no MCP."
    ),
    "sem_cais": "O Cais não está aberto (não achei {arq}). Abra o Cais e tente de novo.",
    "falha": "O Cais não respondeu: {erro}",
    "desconhecida": "Ferramenta desconhecida ou fora do seu nível: {nome}",
    "expirou": "Nada mudou em {s} s.",
    "nada": "Nenhuma mensagem nova.",
    "enviada": "Mensagem {id} enviada para {para}.",
}


def tx(chave: str, **v: Any) -> str:
    return TEXTOS[chave].format(**v) if v else TEXTOS[chave]


# =========================================================================
# credencial e descoberta do Cais
# =========================================================================

def pasta_dados_padrao(env: dict[str, str]) -> Path:
    if sys.platform == "darwin" and not env.get("LOCALAPPDATA"):
        return Path.home() / "Library" / "Application Support" / "Cais"
    local = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Cais"


def pasta_agentes(env: dict[str, str]) -> Path:
    alt = env.get("OPENBOT_AGENTS_DIR")
    return Path(alt) if alt else Path.home() / "OpenBot" / "Agents"


def _ler_credencial(arq: Path) -> dict[str, Any] | None:
    try:
        dados = json.loads(arq.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict) or not isinstance(dados.get("token"), str) or not dados["token"].strip():
        return None
    return dados


def descobrir(env: dict[str, str], cwd: Path) -> dict[str, Any] | None:
    """{token, data_dir, nome, fonte} ou None."""
    token = (env.get("CAIS_MEMBRO_TOKEN") or "").strip()
    if token:
        dd = (env.get("CAIS_DATA_DIR") or "").strip()
        return {"token": token, "data_dir": Path(dd) if dd else pasta_dados_padrao(env), "nome": None, "fonte": "env"}
    try:
        atual = cwd.resolve()
    except OSError:
        atual = cwd
    for d in [atual, *atual.parents]:
        dados = _ler_credencial(d / ARQ_CREDENCIAL)
        if dados:
            return _de_arquivo(dados, env, str(d / ARQ_CREDENCIAL))
    aid = (env.get("CAIS_AGENTE_ID") or "").strip()
    if aid and "/" not in aid and "\\" not in aid and aid not in (".", ".."):
        arq = pasta_agentes(env) / aid / ARQ_CREDENCIAL
        dados = _ler_credencial(arq)
        if dados:
            return _de_arquivo(dados, env, str(arq))
    return None


def _de_arquivo(dados: dict[str, Any], env: dict[str, str], fonte: str) -> dict[str, Any]:
    dd = (env.get("CAIS_DATA_DIR") or "").strip() or str(dados.get("data_dir") or "")
    return {"token": dados["token"].strip(), "data_dir": Path(dd) if dd else pasta_dados_padrao(env),
            "nome": dados.get("nome"), "fonte": fonte}


def porta_do_cais(data_dir: Path) -> int | None:
    try:
        dados = json.loads((data_dir / "instancia.json").read_text(encoding="utf-8"))
        porta = int(dados.get("porta"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return porta if 1 <= porta <= 65535 else None


class ErroCais(Exception):
    pass


class Api:
    def __init__(self, env: dict[str, str] | None = None, cwd: Path | None = None) -> None:
        self.env = dict(os.environ if env is None else env)
        self.cwd = Path(cwd) if cwd else Path.cwd()
        self._abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def credencial(self) -> dict[str, Any]:
        c = descobrir(self.env, self.cwd)
        if c is None:
            raise ErroCais(tx("sem_credencial"))
        return c

    def chamar(self, metodo: str, caminho: str, corpo: Any = None, query: dict[str, Any] | None = None) -> tuple[int, Any]:
        c = self.credencial()
        porta = porta_do_cais(c["data_dir"])
        if porta is None:
            raise ErroCais(tx("sem_cais", arq=str(c["data_dir"] / "instancia.json")))
        q = {k: v for k, v in (query or {}).items() if v not in (None, "")}
        url = f"http://127.0.0.1:{porta}{caminho}" + (("?" + urllib.parse.urlencode(q)) if q else "")
        dados = None if corpo is None else json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=dados, method=metodo, headers={
            HEADER: c["token"], "X-CO-Lang": "en" if (self.env.get("CO_IDIOMA") or "").lower().startswith("en") else "pt-BR",
            "Content-Type": "application/json"})
        try:
            with self._abridor.open(req, timeout=PRAZO_HTTP_S) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            try:
                info = json.loads(exc.read().decode("utf-8") or "null")
            except ValueError:
                info = None
            detalhe = info.get("detail") if isinstance(info, dict) else None
            return exc.code, {"detail": detalhe or f"HTTP {exc.code}"}


# =========================================================================
# ferramentas
# =========================================================================

def _obj(props: dict[str, Any] | None = None, req: list[str] | None = None) -> dict[str, Any]:
    s: dict[str, Any] = {"type": "object", "properties": props or {}, "additionalProperties": False}
    if req:
        s["required"] = req
    return s


S_TID = {"type": "string", "description": "Id da aba (o id curto de 6 letras de estrutura() serve)."}
S_TIMEOUT = {"type": "integer", "minimum": 1, "maximum": AGUARDAR_MAX_S, "description": "Segundos de espera (1 a 120; padrão 60)."}

FERRAMENTAS: list[tuple[str, str, dict[str, Any], bool]] = [
    # (nome, nível, schema, só leitura)
    ("estrutura", "leitura", _obj(), True),
    ("aba", "leitura", _obj({"tid": S_TID}, ["tid"]), True),
    ("ler", "leitura", _obj({"tid": S_TID, "n": {"type": "integer", "minimum": 1, "maximum": 30,
                                                  "description": "Quantos turnos do fim (padrão 5)."}}, ["tid"]), True),
    ("tarefas", "leitura", _obj({"tid": S_TID}, ["tid"]), True),
    ("bordo", "leitura", _obj({"tid": S_TID, "projeto": {"type": "string", "description": "Nome ou id do projeto."}}), True),
    ("aguardar_mudanca", "leitura", _obj({"tid": {**S_TID, "description": "Só esta aba (opcional)."}, "timeout_s": S_TIMEOUT}), True),
    ("pares", "conversa", _obj(), True),
    ("enviar", "conversa", _obj({"para": {"type": "string", "description": "Id curto da aba destino (veja pares())."},
                                 "texto": {"type": "string", "description": "Texto curto (máximo 8 KB)."},
                                 "canal": {"type": "integer", "description": "Id do canal (opcional)."}}, ["para", "texto"]), False),
    ("mensagens", "conversa", _obj(), False),
    ("aguardar", "conversa", _obj({"timeout_s": S_TIMEOUT}), False),
    ("escrever", "controle", _obj({"tid": S_TID, "texto": {"type": "string", "description": "Uma linha (máx. 4000)."}},
                                  ["tid", "texto"]), False),
    ("abrir_aba", "controle", _obj({"projeto": {"type": "string", "description": "Nome ou id do projeto."},
                                    "cli": {"type": "string", "enum": ["claude", "codex", "cursor-agent", "gemini"]},
                                    "pasta": {"type": "string", "description": "Alias da pasta (só projeto workspace)."},
                                    "tarefa": {"type": "string", "description": "Primeiro pedido para a aba nova (opcional)."}},
                                   ["projeto"]), False),
    ("interromper", "controle", _obj({"tid": S_TID}, ["tid"]), False),
    ("responder_pedido", "pedidos", _obj({"tid": S_TID, "opcao": {"type": "string", "enum": ["permitir", "negar"]},
                                          "pedido": {"type": "string", "description": "Id do pedido (de aba())."}},
                                         ["tid", "opcao"]), False),
]

DESCRICOES = {
    "estrutura": "O mapa do Cais agora: projetos, grupos de abas e abas (agente, estado, pasta, branch). Chame primeiro.",
    "aba": "Detalhes de uma aba: estado, último pedido e resposta, pedido de permissão pendente, diálogo na tela.",
    "ler": "O fim da conversa da aba (formato do modo Chat) ou, sem conversa legível, o fim do terminal.",
    "tarefas": "Workflows e subagentes da aba (rodando e recentes).",
    "bordo": "O Bordo: arquivos tocados, anexos e o agora de uma aba (tid) ou das abas de um projeto (projeto).",
    "aguardar_mudanca": "Espera alguma aba mudar de estado (ou uma, com tid) ou chegar mensagem no túnel. Até 120 s.",
    "pares": "Seus canais do túnel e quem está em cada um (id curto, título, agente, projeto, estado).",
    "enviar": "Manda uma mensagem curta pelo túnel para uma aba (para = id curto). Chega marcada [OpenBot · seu nome].",
    "mensagens": "Lê as mensagens do túnel que chegaram para você (e marca como lidas).",
    "aguardar": "Espera chegar mensagem no túnel (até 120 s) e devolve o que chegou.",
    "escrever": "Escreve na caixa de mensagem de uma aba e envia (Enter). Recusa se a aba trabalha, tem diálogo, "
                "menu ou texto do usuário. Chega marcada [OpenBot · seu nome]. Prefira enviar() pelo túnel.",
    "abrir_aba": "Abre uma aba de agente num projeto permitido para controle, com uma tarefa inicial opcional.",
    "interromper": "Interrompe (Esc) uma aba que está trabalhando. Use só quando o usuário pedir.",
    "responder_pedido": "Responde um pedido de permissão segurado pelo Cais (permitir/negar). Só com a chave ligada "
                        "pelo usuário, e nunca o diálogo de confiança na pasta.",
}


def _texto(conteudo: Any, erro: bool = False) -> dict[str, Any]:
    texto = conteudo if isinstance(conteudo, str) else json.dumps(conteudo, ensure_ascii=False, indent=1)
    return {"content": [{"type": "text", "text": texto}], "isError": erro}


class Servidor:
    def __init__(self, env: dict[str, str] | None = None, api: Api | None = None, dormir: Any = time.sleep,
                 cwd: Path | None = None) -> None:
        self.env = dict(os.environ if env is None else env)
        self.api = api or Api(self.env, cwd)
        self.dormir = dormir

    def _api(self, metodo: str, caminho: str, corpo: Any = None, query: dict[str, Any] | None = None) -> tuple[bool, Any]:
        try:
            status, r = self.api.chamar(metodo, caminho, corpo, query)
        except ErroCais as e:
            return False, str(e)
        except (OSError, ValueError) as e:
            return False, tx("falha", erro=e)
        if status >= 400:
            return False, str(r.get("detail") if isinstance(r, dict) else r)
        return True, r

    def eu(self) -> dict[str, Any] | None:
        ok, r = self._api("GET", "/api/membro/eu")
        return r if ok and isinstance(r, dict) else None

    def ferramentas(self) -> list[dict[str, Any]]:
        eu = self.eu()
        nivel = eu.get("nivel") if eu else "leitura"
        pode = NIVEIS[: NIVEIS.index(nivel) + 1] if nivel in NIVEIS else ("leitura",)
        saida = []
        for nome, minimo, schema, leitura in FERRAMENTAS:
            if minimo == "pedidos":
                if not (eu and eu.get("nivel") == "controle" and eu.get("responder_pedidos")):
                    continue
            elif minimo not in pode:
                continue
            f = {"name": nome, "description": DESCRICOES[nome], "inputSchema": schema}
            if leitura:
                f["annotations"] = {"readOnlyHint": True}
            saida.append(f)
        return saida

    def chamar_ferramenta(self, nome: str, a: dict[str, Any]) -> dict[str, Any]:
        tid = str(a.get("tid") or "").strip()
        q = urllib.parse.quote
        if nome == "estrutura":
            ok, r = self._api("GET", "/api/membro/estrutura")
        elif nome == "aba":
            ok, r = self._api("GET", f"/api/membro/abas/{q(tid, safe='')}")
        elif nome == "ler":
            ok, r = self._api("GET", f"/api/membro/abas/{q(tid, safe='')}/ler", query={"n": a.get("n")})
        elif nome == "tarefas":
            ok, r = self._api("GET", f"/api/membro/abas/{q(tid, safe='')}/tarefas")
        elif nome == "bordo":
            ok, r = self._api("GET", "/api/membro/bordo", query={"tid": tid, "projeto": a.get("projeto")})
        elif nome == "aguardar_mudanca":
            return self._aguardar_mudanca(tid or None, a.get("timeout_s"))
        elif nome == "pares":
            ok, r = self._api("GET", "/api/membro/tunel/pares")
        elif nome == "enviar":
            corpo = {"para": str(a.get("para") or ""), "texto": str(a.get("texto") or "")}
            if a.get("canal") not in (None, ""):
                try:
                    corpo["canal"] = int(a["canal"])
                except (TypeError, ValueError):
                    pass
            ok, r = self._api("POST", "/api/membro/tunel/enviar", corpo)
            if ok and isinstance(r, dict):
                return _texto(tx("enviada", id=r.get("id"), para=r.get("para")))
        elif nome == "mensagens":
            ok, r = self._api("POST", "/api/membro/tunel/ler", {})
            if ok and isinstance(r, dict) and not r.get("mensagens"):
                return _texto(tx("nada"))
        elif nome == "aguardar":
            return self._aguardar(a.get("timeout_s"))
        elif nome == "escrever":
            ok, r = self._api("POST", f"/api/membro/abas/{q(tid, safe='')}/escrever", {"texto": str(a.get("texto") or "")})
        elif nome == "abrir_aba":
            corpo = {k: a.get(k) for k in ("projeto", "cli", "pasta", "tarefa") if a.get(k) not in (None, "")}
            corpo["projeto"] = str(corpo.get("projeto") or "")
            ok, r = self._api("POST", "/api/membro/abas", corpo)
        elif nome == "interromper":
            ok, r = self._api("POST", f"/api/membro/abas/{q(tid, safe='')}/interromper", {})
        elif nome == "responder_pedido":
            corpo = {"opcao": str(a.get("opcao") or "")}
            if a.get("pedido"):
                corpo["pedido"] = str(a["pedido"])
            ok, r = self._api("POST", f"/api/membro/abas/{q(tid, safe='')}/responder", corpo)
        else:
            return _texto(tx("desconhecida", nome=nome), True)
        return _texto(r, not ok)

    def _prazo(self, bruto: Any) -> int:
        try:
            p = int(bruto or AGUARDAR_PADRAO_S)
        except (TypeError, ValueError):
            p = AGUARDAR_PADRAO_S
        return max(1, min(AGUARDAR_MAX_S, p))

    def _aguardar(self, bruto: Any) -> dict[str, Any]:
        prazo = self._prazo(bruto)
        limite = time.monotonic() + prazo
        while True:
            ok, r = self._api("GET", "/api/membro/tunel/pendentes")
            if not ok:
                return _texto(r, True)
            if isinstance(r, dict) and r.get("pendentes"):
                ok, r = self._api("POST", "/api/membro/tunel/ler", {})
                return _texto(r, not ok)
            if time.monotonic() >= limite:
                return _texto(tx("expirou", s=prazo))
            self.dormir(INTERVALO_S)

    def _aguardar_mudanca(self, tid: str | None, bruto: Any) -> dict[str, Any]:
        prazo = self._prazo(bruto)
        limite = time.monotonic() + prazo
        ok, antes = self._api("GET", "/api/membro/mudancas", query={"tid": tid})
        if not ok:
            return _texto(antes, True)
        while time.monotonic() < limite:
            self.dormir(INTERVALO_S)
            ok, agora = self._api("GET", "/api/membro/mudancas", query={"tid": tid})
            if not ok:
                return _texto(agora, True)
            mudou = []
            for k, v in (agora.get("abas") or {}).items():
                a = (antes.get("abas") or {}).get(k)
                if a is None:
                    mudou.append({"tid": k, "titulo": v.get("titulo"), "mudanca": "aba_nova", "estado": v.get("estado")})
                elif (a.get("estado"), a.get("desde")) != (v.get("estado"), v.get("desde")):
                    mudou.append({"tid": k, "titulo": v.get("titulo"), "de": a.get("estado"), "para": v.get("estado")})
            for k, a in (antes.get("abas") or {}).items():
                if k not in (agora.get("abas") or {}):
                    mudou.append({"tid": k, "titulo": a.get("titulo"), "mudanca": "aba_fechada"})
            novas = int(agora.get("tunel_pendentes") or 0) > int(antes.get("tunel_pendentes") or 0)
            if mudou or novas:
                return _texto({"mudancas": mudou, "tunel_mensagens_novas": novas})
        return _texto(tx("expirou", s=prazo))

    # ---- JSON-RPC ----------------------------------------------------------------------------------
    def tratar(self, msg: Any) -> dict[str, Any] | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            mid = msg.get("id") if isinstance(msg, dict) else None
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32600, "message": "Invalid Request"}}
        if "id" not in msg:
            return None
        metodo, mid = msg["method"], msg["id"]
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        try:
            if metodo == "initialize":
                pedido = str(params.get("protocolVersion") or "")
                resultado: dict[str, Any] = {
                    "protocolVersion": pedido if pedido in PROTOCOLOS else PROTOCOLOS[1],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "cais", "title": "Cais (membro externo)", "version": VERSAO},
                    "instructions": INSTRUCOES,
                }
            elif metodo == "ping":
                resultado = {}
            elif metodo == "tools/list":
                resultado = {"tools": self.ferramentas()}
            elif metodo == "tools/call":
                args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
                resultado = self.chamar_ferramenta(str(params.get("name") or ""), args)
            elif metodo in ("resources/list", "prompts/list"):
                resultado = {metodo.split("/")[0]: []}
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {metodo}"}}
        except Exception as exc:  # noqa: BLE001 — o servidor nunca cai por uma chamada
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(exc)[:300]}}
        return {"jsonrpc": "2.0", "id": mid, "result": resultado}

    def rodar(self, entrada: Any = None, saida: Any = None) -> int:
        entrada = entrada or sys.stdin.buffer
        saida = saida or sys.stdout.buffer
        for bruto in entrada:
            linha = bruto.decode("utf-8", errors="replace").strip() if isinstance(bruto, bytes) else str(bruto).strip()
            if not linha:
                continue
            try:
                msg = json.loads(linha)
            except ValueError:
                respostas: list[Any] = [{"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}]
            else:
                lote = msg if isinstance(msg, list) else [msg]
                respostas = [r for r in (self.tratar(m) for m in lote) if r is not None]
                if isinstance(msg, list) and respostas:
                    respostas = [respostas]
            for r in respostas:
                saida.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))
                saida.flush()
        return 0


def main() -> int:
    return Servidor().rodar()


if __name__ == "__main__":
    sys.exit(main())
