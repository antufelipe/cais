"""Integração com o OpenBot (openbot.run) pela API de scripts locais.

O que existe do lado do OpenBot (0.81.2, só leitura do app instalado; nenhum endpoint inventado):
- HTTP em http://127.0.0.1:<porta aleatória>, `Authorization: Bearer <token>`, ativo só enquanto algum agente
  tem Permissões › Local scripts ligado. Porta e token mudam a cada início e ficam em
  %APPDATA%\\OpenBot\\automation\\{url,token} (ou OPENBOT_AUTOMATION_DIR).
- 403 com header Origin ou Host diferente de 127.0.0.1:<porta>; 401 token errado; 429 acima do limite por hora;
  corpo até 32 KiB. Sem stream: estado só por polling (deliveries/:id e pending).
- GET /v1/agents → [{id, name, routines}] (sem avatar nem modelo); POST .../messages {text, clientMessageId};
  GET .../deliveries/:id; GET .../pending; POST .../prompts/:rid/answer; POST .../approvals/:rid/respond;
  POST .../context/clear.

O Cais:
- `Conexao`/`Cliente`: urllib sem proxy, só para 127.0.0.1, nunca manda Origin; o token nunca sai daqui
  (nem front, nem log, nem mensagem de erro). Modo "auto" relê os arquivos do OpenBot a cada chamada (e de novo
  no 401); modo "manual" usa porta e token salvos nas preferências.
- `Sala`: uma thread de polling (só com a integração ligada), histórico local por agente (a API não tem
  histórico) e a tradução para eventos AG-UI (co/agui.py) publicados num barramento próprio (/ws/openbot).
- `registrar(app, st)`: rotas /api/openbot/*, /api/preferencias/openbot e o WebSocket /ws/openbot.
"""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException, WebSocket
from pydantic import BaseModel

from . import agui, privado, push

log = logging.getLogger("cais.openbot")

PREF = "openbot"
PADRAO: dict[str, Any] = {"ligado": False, "origem": "auto", "porta": None, "token": "", "avisar": True}
ORIGENS = ("auto", "manual")
RE_URL = re.compile(r"^http://127\.0\.0\.1:(\d{1,5})$")
RE_TOKEN = re.compile(r"^[^\s]{1,512}$")
LIMITE_BYTES = 30_000          # corpo JSON do POST messages (o OpenBot aceita 32 KiB)
LIMITE_RESPOSTA = 4 * 1024 * 1024  # corpo de uma resposta do OpenBot (answer pode ser longo); acima disso, recusa
LIMITE_ERRO = 64 * 1024        # corpo lido de uma resposta de erro (só o campo "error" interessa)
RESPONDIDOS_MAX = 256          # quantos pedidos respondidos aqui a sala lembra (para dizer "Aceito" e não "no OpenBot")
PRAZO_HTTP_S = 5.0
PRAZO_ENTREGA_S = 30 * 60      # para de consultar uma entrega depois disso (o OpenBot continua com ela)
HISTORICO_MAX = 500
FIM = frozenset({"completed", "failed", "interrupted", "cancelled"})


def agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def pasta_automation_padrao() -> Path:
    """Onde o OpenBot grava url/token da API de scripts locais (mesma regra do CLI oficial)."""
    alt = os.environ.get("OPENBOT_AUTOMATION_DIR")
    if alt:
        return Path(alt)
    if sys.platform == "darwin" and not os.environ.get("APPDATA"):
        # suposição (a pasta que os apps Electron usam): não conferida num Mac; OPENBOT_AUTOMATION_DIR corrige
        return Path.home() / "Library" / "Application Support" / "OpenBot" / "automation"
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "OpenBot" / "automation"


def normalizar_config(bruto: Any) -> dict[str, Any]:
    if isinstance(bruto, str):
        try:
            bruto = json.loads(bruto or "{}")
        except ValueError:
            bruto = {}
    salvo = bruto if isinstance(bruto, dict) else {}
    cfg = dict(PADRAO)
    if isinstance(salvo.get("ligado"), bool):
        cfg["ligado"] = salvo["ligado"]
    if salvo.get("origem") in ORIGENS:
        cfg["origem"] = salvo["origem"]
    porta = salvo.get("porta")
    if isinstance(porta, int) and 1 <= porta <= 65535:
        cfg["porta"] = porta
    token = salvo.get("token")
    if isinstance(token, str) and RE_TOKEN.match(token):
        cfg["token"] = token
    if isinstance(salvo.get("avisar"), bool):
        cfg["avisar"] = salvo["avisar"]
    return cfg


def config_dto(cfg: dict[str, Any]) -> dict[str, Any]:
    """O que o front pode ver da configuração: nunca o token."""
    return {"ligado": cfg["ligado"], "origem": cfg["origem"], "porta": cfg["porta"],
            "tem_token": bool(cfg.get("token")), "avisar": cfg["avisar"]}


# =========================================================================
# erros
# =========================================================================

# tipo → (status no Cais, chave i18n)
# "nao_configurado" é 503, não 409: no front, 409 numa aprovação/pergunta quer dizer "o pedido expirou".
ERROS: dict[str, tuple[int, str]] = {
    "nao_configurado": (503, "openbot.nao_configurado"),
    "fechado": (503, "openbot.fechado"),
    "token": (502, "openbot.token_invalido"),
    "proibido": (502, "openbot.proibido"),
    "nao_openbot": (502, "openbot.nao_openbot"),
    "scripts_desligado": (403, "openbot.scripts_desligado"),
    "so_dono": (403, "openbot.so_dono"),
    "agente_sumiu": (404, "openbot.agente_sumiu"),
    "expirado": (409, "openbot.expirado"),
    "ocupado": (409, "openbot.ocupado"),
    "limite": (429, "openbot.limite"),
    "invalido": (400, "openbot.invalido"),
    "interno": (502, "openbot.erro_interno"),
}
# tipo → motivo do estado da sala (o front traduz)
MOTIVOS = {"nao_configurado": "nao_configurado", "fechado": "fechado", "token": "token", "proibido": "proibido",
           "nao_openbot": "nao_openbot"}


class ErroOpenBot(Exception):
    def __init__(self, tipo: str, status: int | None = None, detalhe: str = "", n: int | None = None) -> None:
        super().__init__(tipo)
        self.tipo = tipo if tipo in ERROS else "interno"
        self.status = status
        self.detalhe = detalhe
        self.n = n

    def http(self) -> tuple[int, str, dict[str, Any]]:
        status, chave = ERROS[self.tipo]
        vars_: dict[str, Any] = {}
        if self.tipo == "limite":
            vars_["n"] = self.n if self.n is not None else "?"
        return status, chave, vars_


def _sanitizar(texto: Any, token: str = "") -> str:
    s = str(texto or "")
    if token:
        s = s.replace(token, "***")
    s = re.sub(r"(?i)bearer\s+\S+", "Bearer ***", s)
    s = re.sub(r"[\r\n\t]+", " ", s).strip()
    return s[:200]


# =========================================================================
# conexão e cliente
# =========================================================================

class Conexao:
    """Resolve (url, token) da configuração. O token não aparece no repr."""

    def __init__(self, cfg: dict[str, Any], pasta_auto: Path | None = None) -> None:
        self.cfg = cfg
        self.pasta_auto = Path(pasta_auto) if pasta_auto else pasta_automation_padrao()

    def __repr__(self) -> str:
        return f"Conexao(origem={self.cfg.get('origem')!r}, porta={self.cfg.get('porta')!r}, token=***)"

    @property
    def auto(self) -> bool:
        return self.cfg.get("origem") == "auto"

    def resolver(self) -> tuple[str, str]:
        if self.auto:
            try:
                url = (self.pasta_auto / "url").read_text(encoding="utf-8").strip()
                token = (self.pasta_auto / "token").read_text(encoding="utf-8").strip()
            except OSError:
                raise ErroOpenBot("fechado") from None  # arquivos só existem com Local scripts ligado
            m = RE_URL.match(url)
            if not m or not (1 <= int(m.group(1)) <= 65535) or not RE_TOKEN.match(token):
                raise ErroOpenBot("proibido")  # só 127.0.0.1: nada de SSRF por arquivo adulterado
            return url, token
        porta, token = self.cfg.get("porta"), self.cfg.get("token") or ""
        if not porta or not token:
            raise ErroOpenBot("nao_configurado")
        return f"http://127.0.0.1:{int(porta)}", token

    def endereco(self) -> str | None:
        """Só para mostrar: "127.0.0.1:<porta>". No modo auto lê apenas o arquivo url (o token não é lido)."""
        if self.auto:
            try:
                url = (self.pasta_auto / "url").read_text(encoding="utf-8").strip()
            except OSError:
                return None
            m = RE_URL.match(url)
            return url.removeprefix("http://") if m and 1 <= int(m.group(1)) <= 65535 else None
        porta = self.cfg.get("porta")
        return f"127.0.0.1:{int(porta)}" if porta and self.cfg.get("token") else None


class Cliente:
    """Chamadas à API de scripts locais. `obter()` devolve a Conexao atual (relida a cada chamada)."""

    def __init__(self, obter: Callable[[], Conexao], timeout: float = PRAZO_HTTP_S) -> None:
        self.obter = obter
        self.timeout = timeout
        # sem proxy e sem seguir redirect: um 3xx levaria o Authorization para outro host (RE_URL só vale no 1º salto)
        self._abridor = agui.abridor_local()

    def chamar(self, metodo: str, caminho: str, corpo: Any = None, *, resposta: bool = False) -> Any:
        conexao = self.obter()
        for tentativa in (1, 2):
            url, token = conexao.resolver()
            try:
                return self._uma(metodo, url + caminho, token, corpo)
            except ErroOpenBot as e:
                # 401: o OpenBot reiniciou e gerou outro token; no modo auto relê os arquivos uma vez (como o CLI)
                if e.tipo == "token" and conexao.auto and tentativa == 1:
                    continue
                if e.tipo == "scripts_desligado" and resposta:
                    e.tipo = "so_dono"  # 403 numa resposta de pedido: cartão que só o dono responde
                if e.status == 409 and resposta:
                    e.tipo = "expirado"  # 409 numa resposta de pedido: o pedido não está mais ativo
                raise
        raise ErroOpenBot("token")

    def _uma(self, metodo: str, url: str, token: str, corpo: Any) -> Any:
        dados = None if corpo is None else json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        # Host sai como 127.0.0.1:<porta> (urllib usa o da URL); Origin nunca vai
        req = urllib.request.Request(url, data=dados, method=metodo, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/json",
            **({"Content-Type": "application/json"} if dados is not None else {}),
        })
        try:
            with self._abridor.open(req, timeout=self.timeout) as resp:
                bruto = resp.read(LIMITE_RESPOSTA + 1)
        except urllib.error.HTTPError as exc:
            try:
                info = json.loads(exc.read(LIMITE_ERRO).decode("utf-8") or "null")
            except (ValueError, OSError, http.client.HTTPException):  # UnicodeDecodeError é ValueError
                info = None
            finally:
                exc.close()
            erro = _sanitizar(info.get("error") if isinstance(info, dict) else "", token)
            raise self._erro_http(exc.code, erro) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException):  # TimeoutError é OSError
            raise ErroOpenBot("fechado") from None
        # 200 que não é o OpenBot (ex.: dev server devolvendo index.html na porta do modo manual): não é JSON
        if len(bruto) > LIMITE_RESPOSTA:
            raise ErroOpenBot("nao_openbot", detalhe="resposta grande demais")
        try:
            texto = bruto.decode("utf-8")
            return json.loads(texto) if texto.strip() else None
        except ValueError:
            raise ErroOpenBot("nao_openbot", detalhe="resposta não é JSON") from None

    @staticmethod
    def _erro_http(status: int, erro: str) -> ErroOpenBot:
        if 300 <= status < 400:
            return ErroOpenBot("nao_openbot", status, "redirect recusado")  # o OpenBot nunca redireciona
        if status == 401:
            return ErroOpenBot("token", status)
        if status == 403:
            # {"error":"forbidden"} = Host/Origin recusados (falha do cliente); senão, Local scripts desligado
            return ErroOpenBot("proibido" if erro == "forbidden" else "scripts_desligado", status, erro)
        if status == 404:
            return ErroOpenBot("agente_sumiu", status, erro)
        if status == 409:
            ocupado = bool(re.search(r"(?i)busy|ocupad", erro))
            return ErroOpenBot("ocupado" if ocupado else "expirado", status, erro)
        if status == 429:
            m = re.search(r"\d+", erro)
            return ErroOpenBot("limite", status, erro, int(m.group(0)) if m else None)
        if status in (400, 413, 415):
            return ErroOpenBot("invalido", status, erro)
        return ErroOpenBot("interno", status, erro)

    # ---- rotas do OpenBot -------------------------------------------------------------------------------------
    def agentes(self) -> list[dict[str, Any]]:
        dados = self.chamar("GET", "/v1/agents")
        if not isinstance(dados, list):
            raise ErroOpenBot("nao_openbot", detalhe="GET /v1/agents não devolveu uma lista")
        saida = []
        for a in dados:
            if not isinstance(a, dict) or not isinstance(a.get("id"), str):
                continue
            rotinas = [{"id": str(r.get("id")), "nome": str(r.get("name") or ""), "ativa": bool(r.get("active"))}
                       for r in a.get("routines") or [] if isinstance(r, dict)]
            saida.append({"id": a["id"], "nome": str(a.get("name") or a["id"]), "rotinas": rotinas})
        return saida

    @staticmethod
    def _p(x: str) -> str:
        return urllib.request.quote(x, safe="")

    @staticmethod
    def _objeto(dados: Any) -> dict[str, Any]:
        """Estas rotas devolvem um objeto JSON; outra forma (lista, número) não veio do OpenBot."""
        if dados is None:
            return {}
        if not isinstance(dados, dict):
            raise ErroOpenBot("nao_openbot", detalhe="resposta com formato inesperado")
        return dados

    def enviar(self, aid: str, texto: str, cmid: str) -> dict[str, Any]:
        return self._objeto(self.chamar("POST", f"/v1/agents/{self._p(aid)}/messages", {"text": texto, "clientMessageId": cmid}))

    def entrega(self, aid: str, did: str) -> dict[str, Any]:
        return self._objeto(self.chamar("GET", f"/v1/agents/{self._p(aid)}/deliveries/{self._p(did)}"))

    def pendentes(self, aid: str) -> dict[str, Any]:
        return self._objeto(self.chamar("GET", f"/v1/agents/{self._p(aid)}/pending"))

    def responder_pergunta(self, aid: str, rid: str, respostas: dict[str, list[str]]) -> Any:
        return self.chamar("POST", f"/v1/agents/{self._p(aid)}/prompts/{self._p(rid)}/answer", {"answers": respostas}, resposta=True)

    def responder_aprovacao(self, aid: str, rid: str, decisao: str) -> Any:
        return self.chamar("POST", f"/v1/agents/{self._p(aid)}/approvals/{self._p(rid)}/respond", {"decision": decisao}, resposta=True)

    def limpar_contexto(self, aid: str) -> Any:
        try:
            return self.chamar("POST", f"/v1/agents/{self._p(aid)}/context/clear")
        except ErroOpenBot as e:
            if e.status == 409:
                e.tipo = "ocupado"  # o texto do OpenBot pode vir traduzido: decide pela rota, não pela frase
            raise


# =========================================================================
# sala: estado da equipe, polling, histórico e eventos AG-UI
# =========================================================================

def _pedido_resumo(p: dict[str, Any]) -> dict[str, Any]:
    d = p["dados"]
    return {"tipo": p["tipo"], "requestId": d.get("requestId"), "kind": d.get("kind"),
            "command": (d.get("command") or "")[:200] if isinstance(d.get("command"), str) else None}


class _Parado(BaseException):
    """A thread do polling foi parada enquanto esperava o OpenBot: o passo termina sem gravar nada."""


class _ClienteParavel:
    """Envolve o Cliente: depois de cada chamada (com sucesso ou erro), se a thread foi parada, levanta _Parado."""

    def __init__(self, cliente: Any, parar: threading.Event) -> None:
        self._cliente = cliente
        self._parar = parar

    def __getattr__(self, nome: str) -> Any:
        f = getattr(self._cliente, nome)
        if not callable(f):
            return f

        def chamada(*a: Any, **k: Any) -> Any:
            try:
                r = f(*a, **k)
            except Exception:
                if self._parar.is_set():
                    raise _Parado from None
                raise
            if self._parar.is_set():
                raise _Parado
            return r
        return chamada


class Sala:
    INTERVALOS = {
        "entrega": 2.0, "pend_foco": 2.0, "pend_aberta": 6.0, "pend_fechada": 20.0,
        "agentes_aberta": 15.0, "agentes_fechada": 60.0,
    }
    BACKOFF = (5.0, 10.0, 30.0)

    def __init__(self, pasta_dados: Path, barramento: push.Barramento, principal: push.Barramento | None = None,
                 pasta_auto: Path | None = None) -> None:
        self.pasta = Path(pasta_dados)
        self.barramento = barramento
        self.principal = principal
        self.pasta_auto = pasta_auto
        self.cfg: dict[str, Any] = dict(PADRAO)
        self.trava = threading.RLock()
        self.agentes: dict[str, dict[str, Any]] = {}
        self.entregas: dict[str, dict[str, Any]] = {}     # did → {agente, item, status, posicao, inicio, step, prox}
        self.pend: dict[str, dict[str, dict[str, Any]]] = {}  # aid → rid → {tipo, dados}
        self.marcas: dict[str, dict[str, Any]] = {}       # aid → {ultimo, visto, ultima, desde}
        self.respondidos: dict[str, str] = {}             # rid → "aceito" | "recusado" | "respondido"
        self.historicos: dict[str, list[dict[str, Any]]] = {}
        self.estado: dict[str, Any] = {"conectado": False, "motivo": "desligado"}
        self.vistas = 0
        self.focos: dict[str, int] = {}
        self.intervalos = dict(self.INTERVALOS)
        self.tick = 0.5
        self._prox: dict[str, float] = {}
        self._falhas = 0
        self._thread: threading.Thread | None = None
        self._velhas: list[threading.Thread] = []      # threads paradas que ainda não saíram de um HTTP
        self._parar = threading.Event()                 # o da thread atual (um novo a cada iniciar)
        self._ciclo = threading.Lock()                  # iniciar/parar (nunca a trava da sala: o poller a usa)
        self._acordar = threading.Event()
        self.fabrica_cliente: Callable[[], Cliente] = lambda: Cliente(self.conexao)
        # ganchos do ferramental (co/membros.py, co/server.py); rodam fora da trava da sala e nunca a derrubam
        self.ao_agentes: Callable[[list[dict[str, Any]]], Any] | None = None   # lista que deu certo (kit, órfãos)
        self.info_kit: Callable[[str], dict[str, Any] | None] | None = None    # "kit" no DTO do agente
        self.ao_fim_entrega: Callable[[str, str, str, str], Any] | None = None  # (aid, did, status, resposta)

    # ---- configuração e ciclo de vida --------------------------------------------------------------------------
    def conexao(self) -> Conexao:
        return Conexao(self.cfg, self.pasta_auto)

    def configurar(self, cfg: dict[str, Any]) -> None:
        with self.trava:
            self.cfg = normalizar_config(cfg)
            self._prox.clear()
            self._falhas = 0
            self.estado = {"conectado": False, "motivo": "conectando" if self.cfg["ligado"] else "desligado"}
        if self.cfg["ligado"]:
            self.iniciar()
            self.acordar()
        else:
            self.parar()
        self._publicar_estado()

    def iniciar(self) -> None:
        # cada thread tem o próprio Event de parada: uma thread antiga presa num HTTP lento (até PRAZO_HTTP_S)
        # nunca "revive" quando o usuário desliga e religa logo em seguida
        with self._ciclo:
            if self._thread and self._thread.is_alive():
                return
            self._parar = threading.Event()
            self._thread = threading.Thread(target=self._laco, args=(self._parar,), name="cais-openbot", daemon=True)
            self._thread.start()

    def parar(self, timeout: float = 3.0) -> None:
        # _ciclo, não self.trava: o poller toma a trava, e o join aqui não pode esperar por ela
        with self._ciclo:
            self._parar.set()
            self._acordar.set()
            if self._thread:
                self._velhas.append(self._thread)
            self._thread = None
            fim = time.monotonic() + timeout
            for t in self._velhas:
                if t.is_alive() and t is not threading.current_thread():
                    t.join(max(0.0, fim - time.monotonic()))
            # quem ainda está preso num HTTP sai sozinho (o Event dela já está marcado); fica aqui para o próximo join
            self._velhas = [t for t in self._velhas if t.is_alive()]

    def acordar(self) -> None:
        self._acordar.set()

    def _laco(self, parar: threading.Event) -> None:
        erros_seguidos = 0
        while not parar.is_set():
            try:
                self.passo(parar)
                erros_seguidos = 0
            except Exception:  # noqa: BLE001 — o poller nunca morre por um erro
                # falha inesperada (resposta com forma estranha, bug): mesmo backoff de uma falha de conexão,
                # e o traceback só na primeira de uma sequência (nada de um traceback a cada tick)
                if erros_seguidos == 0:
                    log.exception("OpenBot: falha no polling")
                else:
                    log.debug("OpenBot: falha no polling (repetida)", exc_info=True)
                erros_seguidos += 1
                if not parar.is_set():
                    self._falhou(ErroOpenBot("interno"))
            if parar.is_set():
                break
            self._acordar.wait(self.tick)
            self._acordar.clear()

    # ---- vistas (WebSockets abertos) e foco -------------------------------------------------------------------
    def entrar(self) -> None:
        with self.trava:
            self.vistas += 1
            self._prox.pop("agentes", None)
        self.acordar()

    def sair(self, foco: str | None) -> None:
        with self.trava:
            self.vistas = max(0, self.vistas - 1)
            self.focar(foco, None)

    def focar(self, antes: str | None, depois: str | None) -> None:
        with self.trava:
            if antes and antes in self.focos:
                self.focos[antes] -= 1
                if self.focos[antes] <= 0:
                    del self.focos[antes]
            if depois:
                self.focos[depois] = self.focos.get(depois, 0) + 1
                self._prox.pop(f"pend:{depois}", None)
                self.marcar_visto(depois)
        self.acordar()

    def marcar_visto(self, aid: str) -> None:
        with self.trava:
            m = self.marcas.get(aid)
            if m and not m.get("visto"):
                m["visto"] = True
                self._equipe_mudou()

    # ---- publicação -------------------------------------------------------------------------------------------
    def _emitir(self, aid: str, ev: dict[str, Any]) -> None:
        self.barramento.publicar("agui", None, agente=aid, ev=ev)

    def _equipe_mudou(self) -> None:
        self.barramento.publicar("equipe")

    def _publicar_estado(self) -> None:
        self.barramento.publicar("estado")

    def _avisar_principal(self, aid: str | None, novo: bool) -> None:
        if not self.principal:
            return
        with self.trava:
            total = sum(len(p) for p in self.pend.values())
            nome = self.agentes.get(aid, {}).get("nome") if aid else None
            n = len(self.pend.get(aid, {})) if aid else 0
            avisar = novo and self.cfg.get("avisar") and self.vistas == 0
        self.principal.publicar("openbot", None, agente=aid, nome=nome, pendencias=n, total=total,
                                novo=True if avisar else None)

    def _falhou(self, e: ErroOpenBot) -> None:
        with self.trava:
            motivo = MOTIVOS.get(e.tipo, "fechado")
            mudou = self.estado.get("conectado") or self.estado.get("motivo") != motivo
            self.estado = {"conectado": False, "motivo": motivo}
            espera = self.BACKOFF[min(self._falhas, len(self.BACKOFF) - 1)]
            self._falhas += 1
            self._prox["agentes"] = time.monotonic() + espera
            self.estado["tentar_em"] = round(espera)
        if mudou:
            self._publicar_estado()
            self._equipe_mudou()

    # ---- DTOs -------------------------------------------------------------------------------------------------
    def estado_dto(self) -> dict[str, Any]:
        with self.trava:
            cfg = self.cfg
            conexao = self.conexao()
            configurado = cfg["origem"] == "auto" or bool(cfg.get("porta") and cfg.get("token"))
            dto = {"configurado": configurado, "ligado": cfg["ligado"], "origem": cfg["origem"],
                   "conectado": bool(self.estado.get("conectado")), "agentes_n": len(self.agentes),
                   "pendencias": sum(len(p) for p in self.pend.values()), "avisar": cfg["avisar"]}
            if not cfg["ligado"]:
                motivo = "desligado"
            elif not configurado:
                motivo = "nao_configurado"
            elif dto["conectado"]:
                motivo = None if self.agentes else "sem_agentes"
            else:
                motivo = self.estado.get("motivo") or "fechado"
            if motivo:
                dto["motivo"] = motivo
            if self.estado.get("tentar_em") and not dto["conectado"]:
                dto["tentar_em"] = self.estado["tentar_em"]
        if cfg["ligado"] and configurado:
            end = conexao.endereco()  # modo auto: só lê o arquivo url (o token não sai daqui)
            if end:
                dto["endereco"] = end
        return dto

    def _estado_agente(self, aid: str) -> tuple[str, dict[str, Any] | None]:
        n = len(self.pend.get(aid, {}))
        marca = self.marcas.get(aid, {})
        ativas = [e for e in self.entregas.values() if e["agente"] == aid]
        if n:
            return "aguardando", None
        if marca.get("ultimo") == "erro" and not marca.get("visto"):
            return "erro", None
        if ativas:
            e = min(ativas, key=lambda x: x["inicio_ts"])
            return "trabalhando", {"status": e["status"], "posicao": e.get("posicao"), "desde": e["inicio"]}
        if marca.get("ultimo") == "respondeu" and not marca.get("visto"):
            return "respondeu", None
        return "ocioso", None

    def agente_dto(self, aid: str) -> dict[str, Any]:
        with self.trava:
            a = self.agentes.get(aid) or {"id": aid, "nome": aid, "rotinas": []}
            estado, fila = self._estado_agente(aid)
            marca = self.marcas.get(aid, {})
            pend = list(self.pend.get(aid, {}).values())
            dto = {"id": aid, "nome": a["nome"], "rotinas": a.get("rotinas", []), "estado": estado,
                   "pendencias": len(pend), "pedidos": [_pedido_resumo(p) for p in pend[:3]],
                   "modelo": None, "ultima": marca.get("ultima"), "desde": marca.get("desde"), "fila": fila}
        if self.info_kit is not None:
            try:
                dto["kit"] = self.info_kit(aid)
            except Exception:  # noqa: BLE001 — o selo do kit é acessório
                dto["kit"] = None
        return dto

    def equipe(self) -> list[dict[str, Any]]:
        with self.trava:
            return [self.agente_dto(aid) for aid in self.agentes]

    # ---- histórico local (JSONL por agente) -------------------------------------------------------------------
    def _arquivo(self, aid: str) -> Path:
        return self.pasta / f"{hashlib.sha1(aid.encode('utf-8')).hexdigest()[:16]}.jsonl"

    def historico(self, aid: str) -> list[dict[str, Any]]:
        with self.trava:
            if aid not in self.historicos:
                itens: list[dict[str, Any]] = []
                try:
                    with open(self._arquivo(aid), encoding="utf-8") as fh:
                        for linha in fh:
                            try:
                                it = json.loads(linha)
                            except ValueError:
                                continue
                            if isinstance(it, dict) and it.get("id") and it.get("k") in ("user", "texto", "sistema"):
                                itens.append(it)
                except OSError:
                    pass
                self.historicos[aid] = itens[-HISTORICO_MAX:]
                ultima = next((x for x in reversed(itens) if x["k"] == "texto"), None)
                if ultima and aid not in self.marcas:
                    self.marcas[aid] = {"ultimo": None, "visto": True,
                                        "ultima": {"texto": ultima["texto"][:240], "ts": ultima.get("ts")},
                                        "desde": ultima.get("ts")}
            return self.historicos[aid]

    def _gravar(self, aid: str) -> None:
        itens = self.historicos.get(aid, [])[-HISTORICO_MAX:]
        self.historicos[aid] = itens
        try:
            privado.pasta(self.pasta)
            alvo = self._arquivo(aid)
            tmp = alvo.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8", newline="\n", opener=privado.abridor) as fh:
                for it in itens:
                    fh.write(json.dumps(it, ensure_ascii=False) + "\n")
            os.replace(tmp, alvo)
        except OSError:
            log.warning("OpenBot: não foi possível gravar o histórico local")

    def _guardar(self, aid: str, item: dict[str, Any]) -> None:
        with self.trava:
            hist = self.historico(aid)
            for i, x in enumerate(hist):
                if x["id"] == item["id"]:
                    hist[i] = item
                    break
            else:
                hist.append(item)
            self._gravar(aid)

    def conversa(self, aid: str) -> dict[str, Any]:
        with self.trava:
            itens = [dict(x) for x in self.historico(aid)]
            pend = list(self.pend.get(aid, {}).values())
            entregas = [{"id": did, "status": e["status"], "posicao": e.get("posicao"), "desde": e["inicio"],
                         "item": e["item"]} for did, e in self.entregas.items() if e["agente"] == aid]
            return {
                "agente": self.agente_dto(aid), "itens": itens, "entregas": entregas,
                "pendentes": {
                    "perguntas": [p["dados"] for p in pend if p["tipo"] == "prompt"],
                    "aprovacoes": [p["dados"] for p in pend if p["tipo"] == "approval"],
                    "navegador": [p["dados"] for p in pend if p["tipo"] == "browser"],
                },
            }

    # ---- ações do usuário (rotas) ------------------------------------------------------------------------------
    def _exigir(self) -> Cliente:
        if not self.cfg["ligado"]:
            raise ErroOpenBot("nao_configurado")
        return self.fabrica_cliente()

    def enviar(self, aid: str, texto: str, repetir: str | None = None) -> dict[str, Any]:
        cliente = self._exigir()
        item = None
        if repetir:
            item = next((x for x in self.historico(aid) if x["id"] == repetir and x["k"] == "user"), None)
        if item is None:
            item = {"k": "user", "id": f"cais-{uuid.uuid4().hex}", "texto": texto, "ts": agora_iso()}
        item = {**item, "status": "enviando"}
        item.pop("erro", None)
        self._guardar(aid, item)
        try:
            r = cliente.enviar(aid, item["texto"], item["id"])
        except ErroOpenBot as e:
            self._guardar(aid, {**item, "status": "falhou", "erro": e.tipo})
            if e.tipo in MOTIVOS:
                self._falhou(e)
            raise
        entregas = [d for d in r.get("deliveries") or [] if isinstance(d, dict) and d.get("id")]
        d = next((x for x in entregas if x.get("recipientAgentId") in (aid, None)), entregas[0] if entregas else None)
        item = {**item, "status": "enviado"}
        if d:
            item["entrega"] = str(d["id"])
        self._guardar(aid, item)
        if d:
            self._abrir_entrega(aid, str(d["id"]), item["id"], str(d.get("status") or "queued"), d.get("position"))
        self.acordar()
        return {"item": item, "entrega": {"id": d["id"], "status": d.get("status"), "posicao": d.get("position")} if d else None}

    def _lembrar_resposta(self, rid: str, como: str | None) -> None:
        """Marca (ou desmarca, com None) um pedido como respondido aqui. Tamanho limitado: a entrada fica para o
        caso de um polling buscado antes da resposta trazer o pedido de volta e o seguinte o ver sumir."""
        with self.trava:
            self.respondidos.pop(rid, None)
            if como:
                self.respondidos[rid] = como
                while len(self.respondidos) > RESPONDIDOS_MAX:
                    self.respondidos.pop(next(iter(self.respondidos)))

    def _responder(self, aid: str, rid: str, como: str, chamada: Callable[[Cliente], Any]) -> None:
        cliente = self._exigir()
        # grava ANTES de chamar o OpenBot: se o polling vir o pedido sumir no meio, já sabe que foi "Aceito" aqui
        self._lembrar_resposta(rid, como)
        try:
            chamada(cliente)
        except Exception:
            self._lembrar_resposta(rid, None)
            raise
        self._resolvido_aqui(aid, rid, como)

    def responder_aprovacao(self, aid: str, rid: str, decisao: str) -> None:
        self._responder(aid, rid, "aceito" if decisao == "aceitar" else "recusado",
                        lambda c: c.responder_aprovacao(aid, rid, "accept" if decisao == "aceitar" else "decline"))

    def responder_pergunta(self, aid: str, rid: str, respostas: dict[str, list[str]]) -> None:
        self._responder(aid, rid, "respondido", lambda c: c.responder_pergunta(aid, rid, respostas))

    def nova_conversa(self, aid: str) -> None:
        self._exigir().limpar_contexto(aid)
        self._guardar(aid, {"k": "sistema", "id": f"cais-limpo-{uuid.uuid4().hex[:12]}", "texto": "", "ts": agora_iso(),
                            "status": "contexto_limpo"})

    def testar(self, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        """Uma chamada a GET /v1/agents com a configuração dada (ou a atual), sem mexer na sala."""
        alvo = normalizar_config({**self.cfg, **(cfg or {}), "ligado": True})
        conexao = Conexao(alvo, self.pasta_auto)
        try:
            agentes = Cliente(lambda: conexao).agentes()
        except ErroOpenBot as e:
            return {"ok": False, "motivo": MOTIVOS.get(e.tipo, e.tipo)}
        return {"ok": True, "agentes_n": len(agentes), "endereco": conexao.endereco(),
                "agentes": [{"id": a["id"], "nome": a["nome"]} for a in agentes[:12]]}

    def _resolvido_aqui(self, aid: str, rid: str, como: str) -> None:
        self._lembrar_resposta(rid, como)
        with self.trava:
            p = self.pend.get(aid, {}).pop(rid, None)
        if p:
            self._emitir(aid, self._atividade(p, "resolvido", como))
            self._equipe_mudou()
            self._avisar_principal(aid, False)
        self._prox.pop(f"pend:{aid}", None)
        self.acordar()

    # ---- tradução para AG-UI -----------------------------------------------------------------------------------
    @staticmethod
    def _tid_agui(aid: str) -> str:
        return f"openbot:{aid}"

    def _abrir_entrega(self, aid: str, did: str, item_id: str, status: str, posicao: Any) -> None:
        with self.trava:
            if did in self.entregas:
                return
            self.entregas[did] = {"agente": aid, "item": item_id, "status": status, "posicao": posicao,
                                  "inicio": agora_iso(), "inicio_ts": time.monotonic(), "step": False,
                                  "prox": time.monotonic() + self.intervalos["entrega"]}
            m = self.marcas.setdefault(aid, {"ultimo": None, "visto": True, "ultima": None, "desde": None})
            m["ultimo"] = None
            m["desde"] = agora_iso()
        self._emitir(aid, agui.run_iniciado(self._tid_agui(aid), did))
        self._emitir(aid, agui.evento("CUSTOM", name="openbot.delivery", value={"runId": did, "status": status, "position": posicao, "item": item_id}))
        if status in ("running", "starting"):
            self._atualizar_entrega(did, {"status": status})
        self._equipe_mudou()

    def _avisar_fim(self, aid: str, did: str, status: str, resposta: str) -> None:
        if self.ao_fim_entrega is None:
            return
        try:
            self.ao_fim_entrega(aid, did, status, resposta)
        except Exception:  # noqa: BLE001 — a ponte do túnel nunca derruba o polling
            log.debug("OpenBot: falha ao avisar o fim da entrega", exc_info=True)

    def _atualizar_entrega(self, did: str, dados: dict[str, Any]) -> None:
        evs: list[dict[str, Any]] = []
        fim: tuple[str, str, str, str] | None = None
        with self.trava:
            e = self.entregas.get(did)
            if not e:
                return
            aid = e["agente"]
            status = str(dados.get("status") or e["status"])
            mudou = status != e["status"]
            e["status"] = status
            if status in ("running", "starting") and not e["step"]:
                e["step"] = True
                # runId: campo extra (o AG-UI não proíbe) para o front saber de qual entrega é o passo
                evs.append(agui.evento("STEP_STARTED", stepName="turn", runId=did))
            elif mudou and status not in FIM:
                evs.append(agui.evento("CUSTOM", name="openbot.delivery",
                                       value={"runId": did, "status": status, "position": e.get("posicao")}))
            if status in FIM:
                if e["step"]:
                    evs.append(agui.evento("STEP_FINISHED", stepName="turn"))
                m = self.marcas.setdefault(aid, {"ultimo": None, "visto": True, "ultima": None, "desde": None})
                tid = self._tid_agui(aid)
                if status == "completed":
                    resposta = str(dados.get("answer") or "")
                    mid = f"ob:{did}"
                    evs.extend(agui.texto_completo(mid, resposta))
                    evs.append(agui.evento("RUN_FINISHED", threadId=tid, runId=did))
                    self._guardar(aid, {"k": "texto", "id": mid, "texto": resposta, "ts": agora_iso(), "entrega": did})
                    m.update(ultimo="respondeu", visto=bool(self.focos.get(aid)),
                             ultima={"texto": resposta[:240], "ts": agora_iso()}, desde=agora_iso())
                elif status == "failed":
                    erro = _sanitizar(dados.get("error")) or "failed"
                    evs.append(agui.evento("RUN_ERROR", message=erro, code="openbot.failed", metadata={"runId": did}))
                    self._guardar(aid, {"k": "sistema", "id": f"ob-err:{did}", "texto": erro, "ts": agora_iso(),
                                        "entrega": did, "status": "failed"})
                    m.update(ultimo="erro", visto=bool(self.focos.get(aid)), desde=agora_iso())
                else:
                    evs.append(agui.evento("RUN_FINISHED", threadId=tid, runId=did, outcome={"type": "cancelled"}))
                    self._guardar(aid, {"k": "sistema", "id": f"ob-fim:{did}", "texto": "", "ts": agora_iso(),
                                        "entrega": did, "status": status})
                    m.update(ultimo=None, desde=agora_iso())
                self.entregas.pop(did, None)
                mudou = True
                fim = (aid, did, status, str(dados.get("answer") or "") if status == "completed" else "")
        for ev in evs:
            self._emitir(aid, ev)
        if mudou:
            self._equipe_mudou()
        if fim:
            self._avisar_fim(*fim)

    def _perder_entrega(self, did: str, porque: str) -> None:
        """O Cais parou de acompanhar a entrega (passou de PRAZO_ENTREGA_S ou o OpenBot respondeu 404): fecha o run
        com um RUN_ERROR próprio, para o front tirar o "trabalhando há…" no lugar de contar para sempre."""
        evs: list[dict[str, Any]] = []
        with self.trava:
            e = self.entregas.pop(did, None)
            if not e:
                return
            aid = e["agente"]
            if e["step"]:
                evs.append(agui.evento("STEP_FINISHED", stepName="turn"))
            evs.append(agui.evento("RUN_ERROR", message=porque, code="openbot.perdida", metadata={"runId": did}))
            self._guardar(aid, {"k": "sistema", "id": f"ob-perdida:{did}", "texto": "", "ts": agora_iso(),
                                "entrega": did, "status": "perdida"})
            m = self.marcas.setdefault(aid, {"ultimo": None, "visto": True, "ultima": None, "desde": None})
            m.update(ultimo=None, desde=agora_iso())
        for ev in evs:
            self._emitir(aid, ev)
        self._equipe_mudou()
        self._avisar_fim(aid, did, "perdida", "")

    @staticmethod
    def _atividade(p: dict[str, Any], estado: str, como: str | None = None) -> dict[str, Any]:
        d = p["dados"]
        tipo = {"approval": "openbot.approval", "prompt": "openbot.prompt", "browser": "openbot.browser"}[p["tipo"]]
        conteudo = {**d, "estado": estado}
        if como:
            conteudo["como"] = como
        return agui.evento("ACTIVITY_SNAPSHOT", messageId=f"ob-req:{d.get('requestId')}", activityType=tipo,
                           content=conteudo, replace=True if estado != "aberto" else None)

    def _atualizar_pendentes(self, aid: str, dados: dict[str, Any]) -> None:
        novos: dict[str, dict[str, Any]] = {}
        for p in dados.get("prompts") or []:
            if isinstance(p, dict) and p.get("requestId"):
                qs = []
                for q in p.get("questions") or []:
                    if not isinstance(q, dict):
                        continue
                    ops = q.get("options")
                    qs.append({"id": str(q.get("id") or "choice"), "header": str(q.get("header") or ""),
                               "question": str(q.get("question") or ""), "multiple": bool(q.get("multiSelect") or q.get("multiple")),
                               "options": [{"label": str(o.get("label") or ""), "description": str(o.get("description") or "")}
                                           for o in ops if isinstance(o, dict)] if isinstance(ops, list) else None})
                novos[str(p["requestId"])] = {"tipo": "prompt", "dados": {
                    "requestId": str(p["requestId"]), "questions": qs, "requiresOpenBot": bool(p.get("requiresOpenBot"))}}
        for a in dados.get("approvals") or []:
            if isinstance(a, dict) and a.get("requestId"):
                novos[str(a["requestId"])] = {"tipo": "approval", "dados": {
                    "requestId": str(a["requestId"]), "kind": a.get("kind"), "command": a.get("command"),
                    "cwd": a.get("cwd"), "reason": a.get("reason"), "grantRoot": a.get("grantRoot"),
                    "permissions": a.get("permissions")}}
        for b in dados.get("browserTakeovers") or []:
            if isinstance(b, dict) and b.get("requestId"):
                novos[str(b["requestId"])] = {"tipo": "browser", "dados": {"requestId": str(b["requestId"]), "requiresOpenBot": True}}
        with self.trava:
            antigos = self.pend.get(aid, {})
            # um polling buscado antes de uma resposta dada aqui não traz o pedido de volta
            novos = {r: v for r, v in novos.items() if r in antigos or r not in self.respondidos}
            entraram = [novos[r] for r in novos if r not in antigos]
            sairam = [antigos[r] for r in antigos if r not in novos]
            self.pend[aid] = novos
        for p in entraram:
            self._emitir(aid, self._atividade(p, "aberto"))
        for p in sairam:
            rid = p["dados"].get("requestId")
            with self.trava:
                como = self.respondidos.get(rid, "fora")  # .get: a entrada vale para uma volta tardia do pedido
            self._emitir(aid, self._atividade(p, "resolvido", como))
        if entraram or sairam:
            self._equipe_mudou()
            self._avisar_principal(aid, bool(entraram))

    # ---- um passo do polling ----------------------------------------------------------------------------------
    def passo(self, parar: threading.Event | None = None) -> None:
        """Um passo do polling. Com `parar` (a thread do _laco), uma thread parada no meio de um HTTP não grava
        nada depois que ele volta (nem estado, nem backoff, nem eventos) por cima da thread nova."""
        try:
            self._passo(parar)
        except _Parado:
            pass

    def _passo(self, parar: threading.Event | None) -> None:
        if not self.cfg["ligado"]:
            return
        agora = time.monotonic()
        cliente = self.fabrica_cliente()
        if parar is not None:
            cliente = _ClienteParavel(cliente, parar)
        with self.trava:
            aberta = self.vistas > 0
            vence_agentes = agora >= self._prox.get("agentes", 0)
        if vence_agentes:
            try:
                lista = cliente.agentes()
            except ErroOpenBot as e:
                self._falhou(e)
                return
            with self.trava:
                antes = set(self.agentes)
                self.agentes = {a["id"]: a for a in lista}
                for a in lista:
                    self.historico(a["id"])
                voltou = not self.estado.get("conectado")
                self.estado = {"conectado": True}
                self._falhas = 0
                chave = "agentes_aberta" if aberta else "agentes_fechada"
                self._prox["agentes"] = agora + self.intervalos[chave]
                mudou = antes != set(self.agentes) or voltou
            if voltou:
                self._publicar_estado()
            if self.ao_agentes is not None:
                try:
                    if self.ao_agentes(lista):  # kit aplicado ou órfão marcado: o selo do cartão muda
                        mudou = True
                except Exception:  # noqa: BLE001 — o kit nunca derruba o polling
                    log.exception("OpenBot: falha no kit de boas-vindas")
            if mudou:
                self._equipe_mudou()
        if not self.estado.get("conectado"):
            return
        try:
            for did, e in list(self.entregas.items()):
                if agora < e["prox"]:
                    continue
                if agora - e["inicio_ts"] > PRAZO_ENTREGA_S:
                    self._perder_entrega(did, "prazo")
                    continue
                e["prox"] = agora + self.intervalos["entrega"]
                try:
                    self._atualizar_entrega(did, cliente.entrega(e["agente"], did))
                except ErroOpenBot as err:
                    if err.tipo in MOTIVOS:
                        raise
                    if err.tipo == "agente_sumiu":  # 404: a entrega (ou o agente) não existe mais no OpenBot
                        self._perder_entrega(did, "nao_encontrada")
            for aid in list(self.agentes):
                chave = f"pend:{aid}"
                if agora < self._prox.get(chave, 0):
                    continue
                intervalo = ("pend_foco" if self.focos.get(aid) else "pend_aberta" if aberta else "pend_fechada")
                self._prox[chave] = agora + self.intervalos[intervalo]
                try:
                    self._atualizar_pendentes(aid, cliente.pendentes(aid))
                except ErroOpenBot as err:
                    if err.tipo in MOTIVOS:
                        raise
        except ErroOpenBot as e:
            self._falhou(e)


# =========================================================================
# rotas e WebSocket
# =========================================================================

# corpos das rotas (no nível do módulo: com `from __future__ import annotations` o FastAPI precisa resolvê-los)
class PrefIn(BaseModel):
    ligado: bool | None = None
    origem: str | None = None
    porta: int | None = None
    token: str | None = None
    apagar_token: bool | None = None
    avisar: bool | None = None

class TestarIn(BaseModel):
    origem: str | None = None
    porta: int | None = None
    token: str | None = None

class MensagemIn(BaseModel):
    texto: str
    repetir: str | None = None

class DecisaoIn(BaseModel):
    decisao: str

class RespostasIn(BaseModel):
    respostas: dict[str, list[str]]



def registrar(app: Any, st: Callable[[], Any]) -> Sala:
    """Rotas /api/openbot/*, /api/preferencias/openbot e /ws/openbot. Devolve a sala (app.state.openbot)."""
    from . import config
    from .i18n import M

    app.state.push_openbot = push.Barramento()
    sala = Sala(config.data_dir() / "openbot", app.state.push_openbot, app.state.push)
    app.state.openbot = sala
    try:
        sala.configurar(normalizar_config(st().preferencia(PREF)))
    except Exception:  # noqa: BLE001 — preferência ilegível nunca impede o app de subir
        sala.configurar(dict(PADRAO))

    def falha(e: ErroOpenBot) -> HTTPException:
        status, chave, vars_ = e.http()
        return HTTPException(status, M(chave, **vars_))

    def salvo() -> dict[str, Any]:
        return normalizar_config(st().preferencia(PREF))

    @app.get("/api/preferencias/openbot")
    def obter_pref_openbot() -> dict[str, Any]:
        # "salva": já houve configuração (o diálogo só liga o interruptor sozinho na primeira vez)
        return {**config_dto(salvo()), "salva": bool(st().preferencia(PREF))}

    @app.put("/api/preferencias/openbot")
    def definir_pref_openbot(body: PrefIn) -> dict[str, Any]:
        cfg = salvo()
        if body.origem is not None:
            if body.origem not in ORIGENS:
                raise HTTPException(400, M("api.requisicao_invalida", campos="origem"))
            cfg["origem"] = body.origem
        if body.porta is not None:
            if not 1 <= body.porta <= 65535:
                raise HTTPException(400, M("openbot.porta_invalida"))
            cfg["porta"] = body.porta
        if body.token is not None and body.token.strip():
            token = body.token.strip()
            if not RE_TOKEN.match(token):
                raise HTTPException(400, M("openbot.token_formato"))
            cfg["token"] = token
        if body.apagar_token:
            cfg["token"] = ""
        if body.ligado is not None:
            cfg["ligado"] = body.ligado
        if body.avisar is not None:
            cfg["avisar"] = body.avisar
        st().definir_preferencia(PREF, json.dumps(cfg))
        sala.configurar(cfg)
        return config_dto(cfg)

    @app.get("/api/openbot/estado")
    def estado_openbot() -> dict[str, Any]:
        return sala.estado_dto()

    @app.post("/api/openbot/testar")
    def testar_openbot(body: TestarIn | None = None) -> dict[str, Any]:
        extra = {k: v for k, v in (body.model_dump(exclude_none=True) if body else {}).items()}
        if "token" in extra and not str(extra["token"]).strip():
            extra.pop("token")
        r = sala.testar(extra)
        if r["ok"] and sala.cfg["ligado"]:
            with sala.trava:
                sala._prox.pop("agentes", None)
            sala.acordar()
        return r

    @app.get("/api/openbot/agentes")
    def agentes_openbot() -> list[dict[str, Any]]:
        return sala.equipe()

    @app.get("/api/openbot/agentes/{aid}/conversa")
    def conversa_openbot(aid: str) -> dict[str, Any]:
        return sala.conversa(aid)

    @app.post("/api/openbot/agentes/{aid}/mensagens", status_code=202)
    def mensagem_openbot(aid: str, body: MensagemIn) -> dict[str, Any]:
        texto = body.texto.strip()
        if not texto:
            raise HTTPException(400, M("openbot.texto_vazio"))
        tamanho = len(json.dumps({"text": texto, "clientMessageId": "cais-" + "0" * 32}, ensure_ascii=False).encode("utf-8"))
        if tamanho > LIMITE_BYTES:
            raise HTTPException(400, M("openbot.texto_longo", kb=LIMITE_BYTES // 1000))
        try:
            return sala.enviar(aid, texto, body.repetir)
        except ErroOpenBot as e:
            raise falha(e) from None

    @app.post("/api/openbot/agentes/{aid}/aprovacoes/{rid}")
    def aprovar_openbot(aid: str, rid: str, body: DecisaoIn) -> dict[str, bool]:
        if body.decisao not in ("aceitar", "recusar"):
            raise HTTPException(400, M("api.requisicao_invalida", campos="decisao"))
        try:
            sala.responder_aprovacao(aid, rid, body.decisao)
        except ErroOpenBot as e:
            if e.tipo == "expirado":
                sala._resolvido_aqui(aid, rid, "expirado")
            raise falha(e) from None
        return {"ok": True}

    @app.post("/api/openbot/agentes/{aid}/perguntas/{rid}")
    def responder_openbot(aid: str, rid: str, body: RespostasIn) -> dict[str, bool]:
        respostas = {str(k)[:128]: [str(v)[:4000] for v in vs][:20] for k, vs in body.respostas.items()}
        if not respostas:
            raise HTTPException(400, M("api.requisicao_invalida", campos="respostas"))
        try:
            sala.responder_pergunta(aid, rid, respostas)
        except ErroOpenBot as e:
            if e.tipo == "expirado":
                sala._resolvido_aqui(aid, rid, "expirado")
            raise falha(e) from None
        return {"ok": True}

    @app.post("/api/openbot/agentes/{aid}/nova-conversa")
    def nova_conversa_openbot(aid: str) -> dict[str, bool]:
        try:
            sala.nova_conversa(aid)
        except ErroOpenBot as e:
            raise falha(e) from None
        return {"ok": True}

    @app.post("/api/openbot/agentes/{aid}/visto")
    def visto_openbot(aid: str) -> dict[str, bool]:
        sala.marcar_visto(aid)
        return {"ok": True}

    @app.websocket("/ws/openbot")
    async def ws_openbot(ws: WebSocket):
        """A sala ao vivo. Servidor → cliente: {t:"inicio", estado, agentes} | {t:"equipe", agentes} |
        {t:"estado", estado} | {t:"agui", agente, ev}. Cliente → servidor: {t:"foco", agente|null}.
        Enquanto houver um aberto, o polling das pendências fica mais rápido."""
        enviado = ws.query_params.get("token") or ""
        origem = ws.headers.get("origin") or ""
        host = ws.headers.get("host") or ""
        if not secrets.compare_digest(enviado, app.state.token) or (origem and origem != f"http://{host}"):
            await ws.close(code=4401)
            return
        await ws.accept()
        barramento = app.state.push_openbot
        sub = barramento.assinar()
        await asyncio.to_thread(sala.entrar)
        foco: str | None = None
        leitor = asyncio.create_task(ws.receive())

        async def enviar(obj: dict[str, Any]) -> None:
            await ws.send_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))

        # estado_dto/equipe/focar tomam a trava da sala (que o poller segura enquanto lê/grava JSONL) e o estado
        # lê o arquivo url do OpenBot: fora do event loop
        async def inicio() -> None:
            estado, agentes = await asyncio.to_thread(lambda: (sala.estado_dto(), sala.equipe()))
            await enviar({"t": "inicio", "estado": estado, "agentes": agentes})

        try:
            await inicio()
            while True:
                if leitor.done():
                    try:
                        msg = leitor.result()
                    except BaseException:  # noqa: BLE001
                        break
                    if msg.get("type") == "websocket.disconnect":
                        break
                    try:
                        dado = json.loads(msg.get("text") or "{}")
                    except ValueError:
                        dado = {}
                    if isinstance(dado, dict) and dado.get("t") == "foco":
                        novo = dado.get("agente") if isinstance(dado.get("agente"), str) else None
                        await asyncio.to_thread(sala.focar, foco, novo)
                        foco = novo
                    leitor = asyncio.create_task(ws.receive())
                item = await sub.proximo(0.25)
                while item is not None:
                    tipo = item.get("tipo")
                    if tipo == push.RESSINCRONIZAR:
                        await inicio()
                    elif tipo == "agui":
                        await enviar({"t": "agui", "agente": item.get("agente"), "ev": item.get("ev")})
                    elif tipo == "equipe":
                        await enviar({"t": "equipe", "agentes": await asyncio.to_thread(sala.equipe)})
                    elif tipo == "estado":
                        await enviar({"t": "estado", "estado": await asyncio.to_thread(sala.estado_dto)})
                    try:
                        item = sub.fila.get_nowait()
                    except asyncio.QueueEmpty:
                        item = None
        except Exception:  # noqa: BLE001 (o cliente saiu no meio do envio)
            pass
        finally:
            leitor.cancel()
            barramento.cancelar(sub)
            try:
                await asyncio.to_thread(sala.sair, foco)
            except BaseException:  # noqa: BLE001 — cancelado no encerramento: sai mesmo assim, direto
                sala.sair(foco)
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass

    return sala
