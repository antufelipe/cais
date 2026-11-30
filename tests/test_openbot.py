"""Integração com o OpenBot (co/openbot.py) contra um OpenBot falso (tests/openbot_falso.py)."""

from __future__ import annotations

import io
import json
import logging
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tests.base import TesteIsolado
from tests.fakes import TesteApi
from tests.openbot_falso import OpenBotFalso

from co import openbot, push
from co.openbot import Cliente, Conexao, ErroOpenBot, Sala


def porta_livre() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class BarramentoGravador(push.Barramento):
    """Guarda tudo o que foi publicado (sem loop asyncio)."""

    def __init__(self) -> None:
        super().__init__()
        self.itens: list[dict] = []

    def publicar(self, tipo, tid=None, **extra):
        self.itens.append({"tipo": tipo, **{k: v for k, v in extra.items() if v is not None}})
        return 0

    def eventos(self, agente=None) -> list[dict]:
        return [i["ev"] for i in self.itens if i["tipo"] == "agui" and (agente is None or i["agente"] == agente)]


def manual(falso: OpenBotFalso, **extra) -> dict:
    return {"ligado": True, "origem": "manual", "porta": falso.porta, "token": falso.token, **extra}


class ServidorCru:
    """Um serviço local qualquer (não é o OpenBot): responde sempre `status`, `corpo` e `headers`.
    Guarda (método, caminho, headers) de cada requisição em `recebidos`."""

    def __init__(self, status: int = 200, corpo: bytes = b"", headers: dict[str, str] | None = None) -> None:
        self.recebidos: list[tuple[str, str, dict[str, str]]] = []
        dono = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _tratar(self, metodo):
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    self.rfile.read(n)
                dono.recebidos.append((metodo, self.path, dict(self.headers)))
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def do_GET(self):
                self._tratar("GET")

            def do_POST(self):
                self._tratar("POST")

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.porta = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def fechar(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


class TesteServicoQueNaoEOpenBot(TesteIsolado):
    """Redirect, HTML e resposta enorme na porta informada: nada vaza o token e tudo vira ErroOpenBot."""

    def cliente(self, porta: int) -> Cliente:
        c = Conexao(openbot.normalizar_config({"ligado": True, "origem": "manual", "porta": porta, "token": "tok-segredo"}))
        return Cliente(lambda: c)

    def test_redirect_nao_e_seguido_nem_leva_o_token(self):
        outro = ServidorCru(200, b"[]", {"Content-Type": "application/json"})
        try:
            for codigo in (301, 302, 303, 307, 308):
                srv = ServidorCru(codigo, b"", {"Location": f"http://127.0.0.1:{outro.porta}/roubar"})
                try:
                    with self.assertRaises(ErroOpenBot, msg=codigo) as cm:
                        self.cliente(srv.porta).agentes()
                    self.assertEqual(cm.exception.tipo, "nao_openbot")
                    with self.assertRaises(ErroOpenBot, msg=f"POST {codigo}") as cm:
                        self.cliente(srv.porta).enviar("agt", "oi", "cais-1")
                    self.assertEqual(cm.exception.tipo, "nao_openbot")
                finally:
                    srv.fechar()
            self.assertEqual(outro.recebidos, [], "o host do Location nunca recebe nada (nem o Authorization)")
        finally:
            outro.fechar()

    def test_html_de_dev_server_vira_erro_e_testar_responde_ok_false(self):
        srv = ServidorCru(200, b"<!doctype html><html><body>vite</body></html>", {"Content-Type": "text/html"})
        try:
            with self.assertRaises(ErroOpenBot) as cm:
                self.cliente(srv.porta).agentes()
            self.assertEqual(cm.exception.tipo, "nao_openbot")
            sala = Sala(self.tmp / "h", BarramentoGravador(), pasta_auto=self.tmp / "nada")
            r = sala.testar({"origem": "manual", "porta": srv.porta, "token": "tok-segredo"})
            self.assertEqual(r, {"ok": False, "motivo": "nao_openbot"})
        finally:
            srv.fechar()

    def test_bytes_invalidos_formato_errado_e_resposta_enorme(self):
        for corpo in (b"\xff\xfe\x00{", b'{"agents": []}', b"[" + b" " * (openbot.LIMITE_RESPOSTA + 10) + b"]"):
            srv = ServidorCru(200, corpo, {"Content-Type": "application/json"})
            try:
                with self.assertRaises(ErroOpenBot, msg=corpo[:20]) as cm:
                    self.cliente(srv.porta).agentes()
                self.assertEqual(cm.exception.tipo, "nao_openbot")
            finally:
                srv.fechar()
        srv = ServidorCru(200, b"[1, 2]", {"Content-Type": "application/json"})
        try:
            with self.assertRaises(ErroOpenBot) as cm:
                self.cliente(srv.porta).pendentes("agt")  # lista onde vem objeto: não quebra o poller com AttributeError
            self.assertEqual(cm.exception.tipo, "nao_openbot")
        finally:
            srv.fechar()

    def test_polling_contra_html_aplica_backoff(self):
        srv = ServidorCru(200, b"<html></html>", {"Content-Type": "text/html"})
        try:
            sala = Sala(self.tmp / "h", BarramentoGravador(), pasta_auto=self.tmp / "nada")
            sala.cfg = openbot.normalizar_config({"ligado": True, "origem": "manual", "porta": srv.porta, "token": "tok"})
            sala.passo()
            self.assertEqual(sala.estado_dto()["motivo"], "nao_openbot")
            self.assertGreater(sala._prox["agentes"] - time.monotonic(), 3, "backoff de 5 s, não a cada tick")
            n = len(srv.recebidos)
            sala.passo()
            self.assertEqual(len(srv.recebidos), n, "dentro do backoff não sai outra requisição")
        finally:
            srv.fechar()


class ClienteQuebrado:
    """Cliente de mentira: agentes() levanta uma exceção que não é ErroOpenBot (bug, forma estranha)."""

    def __init__(self) -> None:
        self.chamadas = 0

    def agentes(self):
        self.chamadas += 1
        raise RuntimeError("forma inesperada")


class ClienteLento:
    """agentes() fica preso até `soltar` (um HTTP lento de até PRAZO_HTTP_S); conta chamadas por thread."""

    def __init__(self) -> None:
        self.soltar = threading.Event()
        self.chamadas: list[int] = []
        self.trava = threading.Lock()

    def agentes(self):
        with self.trava:
            self.chamadas.append(threading.get_ident())
            n = len(self.chamadas)
        self.soltar.wait(5)
        return [{"id": f"agt-{n}", "nome": f"Agente {n}", "rotinas": []}]  # a 1ª chamada (da velha) devolve agt-1

    def pendentes(self, aid):
        return {}


class TesteCicloDeVida(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.sala = Sala(self.tmp / "h", BarramentoGravador(), pasta_auto=self.tmp / "nada")
        self.sala.tick = 0.01

    def tearDown(self) -> None:
        self.sala.parar()
        super().tearDown()

    def test_falha_inesperada_aplica_backoff_e_loga_uma_vez(self):
        quebrado = ClienteQuebrado()
        self.sala.fabrica_cliente = lambda: quebrado
        log = io.StringIO()
        h = logging.StreamHandler(log)
        h.setLevel(logging.ERROR)
        logging.getLogger("cais.openbot").addHandler(h)
        try:
            self.sala.configurar({"ligado": True, "origem": "manual", "porta": 1, "token": "t"})
            time.sleep(0.3)
            self.sala.parar()
        finally:
            logging.getLogger("cais.openbot").removeHandler(h)
        self.assertEqual(quebrado.chamadas, 1, "backoff de 5 s depois da falha: nada de uma requisição por tick")
        self.assertFalse(self.sala.estado["conectado"])
        self.assertEqual(log.getvalue().count("falha no polling"), 1)

    def test_desligar_e_religar_com_http_lento_deixa_um_poller_so(self):
        lento = ClienteLento()
        self.sala.fabrica_cliente = lambda: lento
        cfg = {"ligado": True, "origem": "manual", "porta": 1, "token": "t"}
        self.sala.configurar(cfg)
        time.sleep(0.1)
        velha = self.sala._thread
        self.assertTrue(velha.is_alive())
        self.sala.parar(timeout=0.05)          # o join esgota: a thread ainda está no "HTTP"
        self.assertTrue(velha.is_alive())
        self.sala.iniciar()                     # religa logo em seguida
        nova = self.sala._thread
        self.assertIsNot(nova, velha)
        lento.soltar.set()                      # o "HTTP" da velha termina
        velha.join(2)
        self.assertFalse(velha.is_alive(), "a thread antiga sai: o Event dela continua marcado")
        self.assertTrue(nova.is_alive())
        time.sleep(0.1)
        self.assertEqual(lento.chamadas.count(velha.ident), 1, "a velha não voltou a chamar o OpenBot depois de sair do HTTP")
        self.assertEqual(set(self.sala.agentes), {"agt-2"}, "a velha, parada, não grava a resposta dela por cima da nova")
        t = self.sala._thread
        self.sala.parar()
        self.assertFalse(t.is_alive())
        self.assertIsNone(self.sala._thread)


class TesteCliente(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.falso = OpenBotFalso().iniciar()

    def tearDown(self) -> None:
        self.falso.fechar()
        super().tearDown()

    def cliente(self, cfg: dict, pasta: Path | None = None) -> Cliente:
        c = Conexao(openbot.normalizar_config(cfg), pasta)
        return Cliente(lambda: c)

    def test_lista_e_normaliza_sem_origin(self):
        ags = self.cliente(manual(self.falso)).agentes()
        self.assertEqual([a["id"] for a in ags], ["agt-pesquisa", "agt-revisor"])
        self.assertEqual(ags[0]["nome"], "Pesquisadora")
        self.assertEqual(ags[0]["rotinas"], [{"id": "r1", "nome": "Resumo diário", "ativa": True}])
        for _, _, headers, _ in self.falso.recebidos:
            self.assertNotIn("Origin", headers, "o cliente nunca manda Origin")
            self.assertEqual(headers["Host"], f"127.0.0.1:{self.falso.porta}")

    def test_token_errado_e_porta_fechada(self):
        with self.assertRaises(ErroOpenBot) as cm:
            self.cliente({**manual(self.falso), "token": "outro"}).agentes()
        self.assertEqual(cm.exception.tipo, "token")
        with self.assertRaises(ErroOpenBot) as cm:
            self.cliente({**manual(self.falso), "porta": porta_livre()}).agentes()
        self.assertEqual(cm.exception.tipo, "fechado")

    def test_manual_sem_token_nao_configurado(self):
        with self.assertRaises(ErroOpenBot) as cm:
            self.cliente({"ligado": True, "origem": "manual", "porta": 123}).agentes()
        self.assertEqual(cm.exception.tipo, "nao_configurado")

    def test_auto_relê_arquivos_no_401(self):
        pasta = self.tmp / "automation"
        self.falso.escrever_automation(pasta)
        conexao = Conexao(openbot.normalizar_config({"ligado": True, "origem": "auto"}), pasta)
        cli = Cliente(lambda: conexao)
        self.assertEqual(len(cli.agentes()), 2)
        # o OpenBot "reinicia": token novo nos arquivos; a primeira tentativa vale com o arquivo novo já
        self.falso.token = "tok-novo"
        (pasta / "token").write_text("tok-novo", encoding="utf-8")
        self.assertEqual(len(cli.agentes()), 2)

    def test_auto_sem_arquivos_e_url_nao_loopback(self):
        pasta = self.tmp / "nada"
        with self.assertRaises(ErroOpenBot) as cm:
            self.cliente({"ligado": True, "origem": "auto"}, pasta).agentes()
        self.assertEqual(cm.exception.tipo, "fechado")
        pasta.mkdir()
        (pasta / "token").write_text("x", encoding="utf-8")
        for url in ("http://example.com:80", "http://localhost:1", "https://127.0.0.1:5", "http://127.0.0.1:5/x"):
            (pasta / "url").write_text(url, encoding="utf-8")
            with self.assertRaises(ErroOpenBot, msg=url) as cm:
                self.cliente({"ligado": True, "origem": "auto"}, pasta).agentes()
            self.assertEqual(cm.exception.tipo, "proibido")

    def test_dedup_limite_expirado_so_dono(self):
        cli = self.cliente(manual(self.falso))
        r1 = cli.enviar("agt-pesquisa", "oi", "cais-1")
        r2 = cli.enviar("agt-pesquisa", "oi", "cais-1")
        self.assertEqual(r1, r2, "mesmo clientMessageId: mesma entrega")
        self.assertEqual(self.falso.envios, 1)
        self.falso.limite = 1
        with self.assertRaises(ErroOpenBot) as cm:
            cli.enviar("agt-pesquisa", "de novo", "cais-2")
        self.assertEqual((cm.exception.tipo, cm.exception.n), ("limite", 1))
        self.falso.expirados.add("req-x")
        with self.assertRaises(ErroOpenBot) as cm:
            cli.responder_aprovacao("agt-pesquisa", "req-x", "accept")
        self.assertEqual(cm.exception.tipo, "expirado")
        self.falso.so_dono.add("req-y")
        with self.assertRaises(ErroOpenBot) as cm:
            cli.responder_pergunta("agt-pesquisa", "req-y", {"q": ["a"]})
        self.assertEqual(cm.exception.tipo, "so_dono")
        with self.assertRaises(ErroOpenBot) as cm:
            cli.pendentes("agt-que-nao-existe")
        self.assertEqual(cm.exception.tipo, "agente_sumiu")

    def test_409_decidido_pela_rota_nao_pelo_texto(self):
        cli = self.cliente(manual(self.falso))
        self.falso.ocupados.add("agt-pesquisa")
        with self.assertRaises(ErroOpenBot) as cm:
            cli.limpar_contexto("agt-pesquisa")
        self.assertEqual(cm.exception.tipo, "ocupado")
        self.falso.expirados.add("req-z")
        with self.assertRaises(ErroOpenBot) as cm:
            cli.responder_pergunta("agt-pesquisa", "req-z", {"q": ["a"]})
        self.assertEqual(cm.exception.tipo, "expirado")

    def test_repr_da_conexao_nao_mostra_token(self):
        c = Conexao(openbot.normalizar_config(manual(self.falso)))
        self.assertNotIn(self.falso.token, repr(c))


class TesteSala(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.falso = OpenBotFalso().iniciar()
        self.bar = BarramentoGravador()
        self.principal = BarramentoGravador()
        self.sala = Sala(self.tmp / "hist", self.bar, self.principal, pasta_auto=self.tmp / "auto-inexistente")
        self.sala.intervalos = {k: 0.0 for k in Sala.INTERVALOS}
        self.sala.cfg = openbot.normalizar_config(manual(self.falso))  # sem thread: o teste chama passo()

    def tearDown(self) -> None:
        self.sala.parar()
        self.falso.fechar()
        super().tearDown()

    def test_entrega_vira_eventos_agui_em_ordem(self):
        self.sala.passo()
        self.assertTrue(self.sala.estado["conectado"])
        r = self.sala.enviar("agt-pesquisa", "Resuma os arquivos")
        self.assertEqual(r["entrega"]["id"], "dlv-1")
        self.assertEqual(self.sala.agente_dto("agt-pesquisa")["estado"], "trabalhando")
        for _ in range(4):
            self.sala.passo()
        tipos = [e["type"] for e in self.bar.eventos("agt-pesquisa")]
        self.assertEqual(tipos, ["RUN_STARTED", "CUSTOM", "STEP_STARTED", "STEP_FINISHED", "TEXT_MESSAGE_START",
                                 "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_END", "RUN_FINISHED"])
        evs = self.bar.eventos("agt-pesquisa")
        self.assertEqual(evs[0]["protocolVersion"], "1.0")
        self.assertEqual(evs[0]["threadId"], "openbot:agt-pesquisa")
        self.assertEqual(evs[5]["delta"], self.falso.resposta)
        self.assertNotIn("outcome", evs[-1], "sucesso: outcome omitido, não null")
        conv = self.sala.conversa("agt-pesquisa")
        self.assertEqual([i["k"] for i in conv["itens"]], ["user", "texto"])
        self.assertEqual(conv["itens"][0]["status"], "enviado")
        self.assertEqual(self.sala.agente_dto("agt-pesquisa")["estado"], "respondeu")
        self.sala.focar(None, "agt-pesquisa")
        self.assertEqual(self.sala.agente_dto("agt-pesquisa")["estado"], "ocioso")

    def test_falha_e_cancelamento(self):
        self.sala.passo()
        self.falso.passos = ["queued", "failed"]
        self.sala.enviar("agt-revisor", "x")
        self.sala.passo()
        self.sala.passo()
        tipos = [e["type"] for e in self.bar.eventos("agt-revisor")]
        self.assertEqual(tipos[-1], "RUN_ERROR")
        self.assertEqual(self.sala.agente_dto("agt-revisor")["estado"], "erro")
        self.falso.passos = ["queued", "cancelled"]
        self.sala.enviar("agt-revisor", "y")
        self.sala.passo()
        ultimo = self.bar.eventos("agt-revisor")[-1]
        self.assertEqual((ultimo["type"], ultimo["outcome"]), ("RUN_FINISHED", {"type": "cancelled"}))

    def test_pendencias_viram_activity_e_avisam_fora_da_sala(self):
        self.falso.pendentes["agt-pesquisa"] = {"approvals": [{"requestId": "req-1", "kind": "command", "command": "npm test", "cwd": "C:/proj", "reason": "rodar testes"}],
                                                "prompts": [{"requestId": "req-2", "requiresOpenBot": False, "questions": [{"id": "q1", "header": "Formato", "question": "Qual formato?", "options": [{"label": "PDF", "description": ""}]}]}]}
        self.sala.passo()
        acts = [e for e in self.bar.eventos("agt-pesquisa") if e["type"] == "ACTIVITY_SNAPSHOT"]
        self.assertEqual({a["activityType"] for a in acts}, {"openbot.approval", "openbot.prompt"})
        self.assertTrue(all(a["content"]["estado"] == "aberto" and "replace" not in a for a in acts))
        self.assertEqual(self.sala.agente_dto("agt-pesquisa")["estado"], "aguardando")
        aviso = [i for i in self.principal.itens if i["tipo"] == "openbot"][-1]
        self.assertEqual((aviso["nome"], aviso["pendencias"], aviso.get("novo")), ("Pesquisadora", 2, True))
        self.sala.responder_aprovacao("agt-pesquisa", "req-1", "aceitar")
        self.assertEqual(self.falso.corpos("/approvals/req-1/respond"), [{"decision": "accept"}])
        resolvido = self.bar.eventos("agt-pesquisa")[-1]
        self.assertEqual((resolvido["content"]["estado"], resolvido["content"]["como"], resolvido["replace"]), ("resolvido", "aceito", True))
        # some do pending pelo OpenBot (respondido lá): resolvido "fora"
        self.falso.pendentes["agt-pesquisa"]["prompts"] = []
        self.sala.passo()
        self.assertEqual(self.bar.eventos("agt-pesquisa")[-1]["content"]["como"], "fora")
        self.assertEqual(self.sala.agente_dto("agt-pesquisa")["pendencias"], 0)

    def test_openbot_fecha_backoff_e_volta(self):
        self.sala.passo()
        self.falso.fechar()
        self.sala._prox.clear()
        self.sala.passo()
        self.assertFalse(self.sala.estado["conectado"])
        self.assertEqual(self.sala.estado_dto()["motivo"], "fechado")
        p1 = self.sala._prox["agentes"]
        self.sala._prox["agentes"] = 0
        self.sala.passo()
        self.assertGreater(self.sala._prox["agentes"] - time.monotonic(), 8, "backoff cresce: 5 s, 10 s, 30 s")
        self.assertGreater(p1, 0)

    def test_historico_persiste(self):
        self.sala.passo()
        self.sala.enviar("agt-pesquisa", "oi")
        for _ in range(3):
            self.sala.passo()
        outra = Sala(self.tmp / "hist", BarramentoGravador())
        self.assertEqual([i["k"] for i in outra.historico("agt-pesquisa")], ["user", "texto"])

    def test_thread_para(self):
        self.sala.tick = 0.01
        self.sala.configurar(manual(self.falso))
        time.sleep(0.15)
        self.assertTrue(self.sala._thread.is_alive())
        t = self.sala._thread
        self.sala.parar()
        self.assertFalse(t.is_alive())

    def test_entrega_continua_sem_ws(self):
        self.sala.passo()
        self.sala.enviar("agt-pesquisa", "oi")
        self.assertEqual(self.sala.vistas, 0)
        for _ in range(3):
            self.sala.passo()
        self.assertEqual(self.sala.entregas, {})

    def test_eventos_da_entrega_dizem_qual_entrega(self):
        self.sala.passo()
        self.falso.passos_agente["agt-pesquisa"] = ["queued", "queued", "running"]
        self.sala.enviar("agt-pesquisa", "primeira")
        self.sala.enviar("agt-pesquisa", "segunda")
        self.sala.passo()
        self.sala.passo()
        evs = self.bar.eventos("agt-pesquisa")
        customs = [e for e in evs if e["type"] == "CUSTOM"]
        self.assertEqual([c["value"]["runId"] for c in customs], ["dlv-1", "dlv-2"])
        steps = [e for e in evs if e["type"] == "STEP_STARTED"]
        self.assertEqual({s["runId"] for s in steps}, {"dlv-1", "dlv-2"})

    def test_resposta_e_polling_ao_mesmo_tempo_nao_viram_fora(self):
        self.falso.pendentes["agt-pesquisa"] = {"approvals": [{"requestId": "req-1", "command": "ls"}]}
        self.sala.passo()
        antes = {"prompts": [], "approvals": [{"requestId": "req-1", "command": "ls"}]}  # buscado antes da resposta
        sala = self.sala
        original = sala.fabrica_cliente

        class ClienteComCorrida(Cliente):
            def responder_aprovacao(self, aid, rid, decisao):
                r = super().responder_aprovacao(aid, rid, decisao)
                sala._atualizar_pendentes(aid, self.pendentes(aid))  # o poller roda entre o OpenBot e o Cais
                return r

        sala.fabrica_cliente = lambda: ClienteComCorrida(sala.conexao)
        sala.responder_aprovacao("agt-pesquisa", "req-1", "aceitar")
        sala.fabrica_cliente = original
        acts = [e for e in self.bar.eventos("agt-pesquisa") if e["type"] == "ACTIVITY_SNAPSHOT" and e["content"]["estado"] == "resolvido"]
        self.assertEqual([a["content"]["como"] for a in acts], ["aceito"], "nunca 'respondido no OpenBot' por cima de 'Aceito'")
        # um polling atrasado (buscado antes da resposta) não traz o pedido de volta
        n = len(self.bar.eventos("agt-pesquisa"))
        sala._atualizar_pendentes("agt-pesquisa", antes)
        self.assertEqual(len(self.bar.eventos("agt-pesquisa")), n)
        self.assertEqual(sala.agente_dto("agt-pesquisa")["pendencias"], 0)
        # falha na resposta: a marca sai
        self.falso.pendentes["agt-pesquisa"] = {"approvals": [{"requestId": "req-2", "command": "ls"}]}
        self.falso.expirados.add("req-2")
        sala._prox.clear()
        sala.passo()
        with self.assertRaises(ErroOpenBot):
            sala.responder_aprovacao("agt-pesquisa", "req-2", "aceitar")
        self.assertNotIn("req-2", sala.respondidos)

    def test_respondidos_tem_tamanho_limitado(self):
        for i in range(openbot.RESPONDIDOS_MAX + 50):
            self.sala._resolvido_aqui("agt-pesquisa", f"req-{i}", "aceito")
        self.assertEqual(len(self.sala.respondidos), openbot.RESPONDIDOS_MAX)
        self.assertIn(f"req-{openbot.RESPONDIDOS_MAX + 49}", self.sala.respondidos)

    def test_entrega_perdida_por_prazo_ou_404_fecha_o_run(self):
        self.sala.passo()
        self.falso.passos_agente["agt-pesquisa"] = ["queued", "running"]  # nunca termina
        self.sala.enviar("agt-pesquisa", "longa")
        self.sala.passo()
        self.sala.entregas["dlv-1"]["inicio_ts"] -= openbot.PRAZO_ENTREGA_S + 1
        self.sala.passo()
        evs = self.bar.eventos("agt-pesquisa")
        self.assertEqual([e["type"] for e in evs[-2:]], ["STEP_FINISHED", "RUN_ERROR"])
        self.assertEqual((evs[-1]["code"], evs[-1]["metadata"]["runId"]), ("openbot.perdida", "dlv-1"))
        self.assertEqual(self.sala.entregas, {})
        self.assertEqual(self.sala.agente_dto("agt-pesquisa")["estado"], "ocioso")
        self.assertEqual(self.sala.conversa("agt-pesquisa")["itens"][-1]["status"], "perdida")
        # 404 na entrega: o OpenBot não a conhece mais
        self.sala.enviar("agt-pesquisa", "outra")
        self.falso.entregas.pop("dlv-2")
        self.sala.passo()
        ultimo = self.bar.eventos("agt-pesquisa")[-1]
        self.assertEqual((ultimo["type"], ultimo["code"]), ("RUN_ERROR", "openbot.perdida"))
        self.assertEqual(self.sala.entregas, {})

    def test_endereco_no_modo_auto_nao_le_o_token(self):
        pasta = self.tmp / "auto"
        pasta.mkdir()
        (pasta / "url").write_text(self.falso.url, encoding="utf-8")  # sem arquivo token
        c = Conexao(openbot.normalizar_config({"ligado": True, "origem": "auto"}), pasta)
        self.assertEqual(c.endereco(), f"127.0.0.1:{self.falso.porta}")
        (pasta / "url").write_text("http://example.com:80", encoding="utf-8")
        self.assertIsNone(c.endereco())


class TesteRotasOpenBot(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.falso = OpenBotFalso().iniciar()
        self.sala: Sala = self.app.state.openbot
        self.sala.pasta_auto = self.tmp / "automation"  # nunca a pasta real do OpenBot
        self.sala.intervalos = {k: 0.0 for k in Sala.INTERVALOS}
        self.sala.tick = 0.02
        self.log = io.StringIO()
        self._h = logging.StreamHandler(self.log)
        logging.getLogger().addHandler(self._h)
        logging.getLogger().setLevel(logging.DEBUG)

    def tearDown(self) -> None:
        logging.getLogger().removeHandler(self._h)
        self.sala.parar()
        self.falso.fechar()
        super().tearDown()

    def ligar(self, **extra) -> dict:
        r = self.cli.put("/api/preferencias/openbot", json={"ligado": True, "origem": "manual", "porta": self.falso.porta, "token": self.falso.token, **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def esperar(self, cond, seg=5.0):
        fim = time.time() + seg
        while time.time() < fim:
            v = cond()
            if v:
                return v
            time.sleep(0.03)
        self.fail("tempo esgotado")

    def test_desligado_por_padrao_sem_thread(self):
        self.assertIsNone(self.sala._thread)
        e = self.cli.get("/api/openbot/estado").json()
        self.assertEqual((e["ligado"], e["motivo"]), (False, "desligado"))
        r = self.cli.post("/api/openbot/agentes/agt-pesquisa/mensagens", json={"texto": "oi"})
        self.assertEqual(r.status_code, 503, "não 409: no front, 409 numa aprovação quer dizer 'expirou'")
        self.assertIn("Conexão com o OpenBot", r.json()["detail"])
        r = self.cli.post("/api/openbot/agentes/agt-pesquisa/aprovacoes/req-1", json={"decisao": "aceitar"})
        self.assertEqual(r.status_code, 503)
        self.assertFalse(self.cli.get("/api/preferencias/openbot").json()["salva"])

    def test_preferencia_nunca_devolve_token(self):
        dto = self.ligar()
        self.assertEqual(dto, {"ligado": True, "origem": "manual", "porta": self.falso.porta, "tem_token": True, "avisar": True})
        self.assertTrue(self.cli.get("/api/preferencias/openbot").json()["salva"])
        self.assertNotIn(self.falso.token, self.cli.get("/api/preferencias/openbot").text)
        self.esperar(lambda: self.cli.get("/api/openbot/estado").json()["conectado"])
        corpos = [self.cli.get("/api/openbot/estado").text, self.cli.get("/api/openbot/agentes").text,
                  self.cli.post("/api/openbot/testar").text]
        for c in corpos:
            self.assertNotIn(self.falso.token, c)
        self.assertNotIn(self.falso.token, self.log.getvalue())
        r = self.cli.put("/api/preferencias/openbot", json={"apagar_token": True})
        self.assertFalse(r.json()["tem_token"])
        self.assertEqual(self.cli.put("/api/preferencias/openbot", json={"porta": 70000}).status_code, 400)
        self.assertEqual(self.cli.put("/api/preferencias/openbot", json={"token": "com espaço"}).status_code, 400)

    def test_fluxo_mensagem_aprovacao_pergunta(self):
        self.ligar()
        self.esperar(lambda: len(self.cli.get("/api/openbot/agentes").json()) == 2)
        r = self.cli.post("/api/openbot/agentes/agt-pesquisa/mensagens", json={"texto": "Resuma"})
        self.assertEqual(r.status_code, 202, r.text)
        self.assertEqual(r.json()["item"]["k"], "user")
        conv = self.esperar(lambda: (c := self.cli.get("/api/openbot/agentes/agt-pesquisa/conversa").json())
                            and len(c["itens"]) == 2 and c)
        self.assertEqual(conv["itens"][1]["texto"], self.falso.resposta)
        self.falso.pendentes["agt-revisor"] = {"approvals": [{"requestId": "req-9", "command": "git push"}],
                                               "prompts": [{"requestId": "req-8", "questions": [{"id": "q", "question": "?"}]}]}
        self.esperar(lambda: self.cli.get("/api/openbot/agentes/agt-revisor/conversa").json()["pendentes"]["aprovacoes"])
        r = self.cli.post("/api/openbot/agentes/agt-revisor/aprovacoes/req-9", json={"decisao": "recusar"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.falso.corpos("approvals/req-9")[-1], {"decision": "decline"})
        r = self.cli.post("/api/openbot/agentes/agt-revisor/perguntas/req-8", json={"respostas": {"q": ["sim"]}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.falso.corpos("prompts/req-8")[-1], {"answers": {"q": ["sim"]}})

    def test_mapa_de_erros(self):
        self.ligar()
        self.esperar(lambda: self.cli.get("/api/openbot/estado").json()["conectado"])
        self.assertEqual(self.cli.post("/api/openbot/agentes/agt-x/mensagens", json={"texto": "a"}).status_code, 404)
        self.assertEqual(self.cli.post("/api/openbot/agentes/agt-pesquisa/mensagens", json={"texto": "  "}).status_code, 400)
        longo = self.cli.post("/api/openbot/agentes/agt-pesquisa/mensagens", json={"texto": "ç" * 16000})
        self.assertEqual(longo.status_code, 400, "limite em bytes UTF-8, não em caracteres")
        self.falso.expirados.add("req-v")
        self.assertEqual(self.cli.post("/api/openbot/agentes/agt-pesquisa/aprovacoes/req-v", json={"decisao": "aceitar"}).status_code, 409)
        self.falso.limite = 0
        r = self.cli.post("/api/openbot/agentes/agt-pesquisa/mensagens", json={"texto": "a"}, headers={"X-CO-Lang": "en"})
        self.assertEqual(r.status_code, 429)
        self.assertIn("Limit of 0 messages per hour", r.json()["detail"])
        self.falso.token = "trocado"
        r = self.cli.post("/api/openbot/agentes/agt-pesquisa/mensagens", json={"texto": "b"})
        self.assertEqual(r.status_code, 502)
        self.assertNotIn("trocado", r.text)
        self.falso.fechar()
        r = self.cli.post("/api/openbot/agentes/agt-pesquisa/mensagens", json={"texto": "c"})
        self.assertEqual(r.status_code, 503)

    def test_sem_token_do_cais(self):
        r = self.cli.get("/api/openbot/estado", headers={"X-CO-Token": "errado"})
        self.assertEqual(r.status_code, 401)

    def test_testar_modo_auto_com_pasta_de_teste(self):
        self.falso.escrever_automation(self.sala.pasta_auto)
        r = self.cli.post("/api/openbot/testar", json={"origem": "auto"}).json()
        self.assertEqual((r["ok"], r["agentes_n"]), (True, 2))
        self.assertEqual(r["endereco"], f"127.0.0.1:{self.falso.porta}")

    def test_websocket(self):
        self.ligar()
        self.esperar(lambda: self.cli.get("/api/openbot/estado").json()["conectado"])
        with self.cli.websocket_connect("/ws/openbot?token=segredo") as ws:
            ini = ws.receive_json()
            self.assertEqual(ini["t"], "inicio")
            self.assertEqual(len(ini["agentes"]), 2)
            ws.send_json({"t": "foco", "agente": "agt-pesquisa"})
            self.cli.post("/api/openbot/agentes/agt-pesquisa/mensagens", json={"texto": "oi"})
            tipos = []
            fim = time.time() + 6
            while time.time() < fim and "RUN_FINISHED" not in tipos:
                f = ws.receive_json()
                self.assertNotIn(self.falso.token, json.dumps(f))
                if f["t"] == "agui":
                    tipos.append(f["ev"]["type"])
            self.assertEqual(tipos[0], "RUN_STARTED")
            self.assertIn("TEXT_MESSAGE_CONTENT", tipos)
            self.assertEqual(tipos[-1], "RUN_FINISHED")

    def test_websocket_token_invalido(self):
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect) as cm:
            with self.cli.websocket_connect("/ws/openbot?token=errado") as ws:
                ws.receive_json()
        self.assertIn(cm.exception.code, (4401, 1008))  # fechado antes do accept: o TestClient vê 1008


if __name__ == "__main__":
    unittest.main()
