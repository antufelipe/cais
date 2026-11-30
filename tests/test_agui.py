"""Camada AG-UI (co/agui.py): construtores, parser SSE e cliente HTTP+SSE contra um servidor falso."""

from __future__ import annotations

import json
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from co import agui


class TesteEventos(unittest.TestCase):
    def test_omite_none_e_valida_tipo(self):
        ev = agui.evento("RUN_FINISHED", threadId="t", runId="r", outcome=None)
        self.assertEqual(ev, {"type": "RUN_FINISHED", "threadId": "t", "runId": "r"})
        with self.assertRaises(ValueError):
            agui.evento("INVENTADO")
        self.assertEqual(len(agui.EVENTOS), 31)

    def test_run_iniciado_declara_versao(self):
        self.assertEqual(agui.run_iniciado("t", "r")["protocolVersion"], "1.0")

    def test_texto_completo(self):
        tipos = [e["type"] for e in agui.texto_completo("m1", "oi")]
        self.assertEqual(tipos, ["TEXT_MESSAGE_START", "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_END"])
        self.assertEqual([e["type"] for e in agui.texto_completo("m2", "")], ["TEXT_MESSAGE_START", "TEXT_MESSAGE_END"])

    def test_run_input(self):
        r = agui.run_input("th", [{"id": "1", "role": "user", "content": "oi"}], run_id="x")
        self.assertEqual((r["threadId"], r["runId"], "resume" in r), ("th", "x", False))


class TesteSse(unittest.TestCase):
    def test_comentario_multilinha_campos_ignorados_crlf(self):
        linhas = [": keep-alive\r\n", "event: x\r\n", "id: 7\r\n", 'data: {"type":"RUN_STARTED",\r\n',
                  'data: "threadId":"t","runId":"r"}\r\n', "\r\n", 'data: {"type":"RUN_FINISHED","threadId":"t","runId":"r"}\n', "\n"]
        evs = list(agui.ler_sse(linhas))
        self.assertEqual([e["type"] for e in evs], ["RUN_STARTED", "RUN_FINISHED"])
        self.assertEqual(evs[0]["threadId"], "t")

    def test_tipo_desconhecido_descartado_e_json_invalido_fatal(self):
        with self.assertLogs("cais.agui", "WARNING"):
            self.assertEqual(list(agui.ler_sse(['data: {"type":"NOVO_TIPO"}', ""])), [])
        with self.assertRaises(agui.ErroAgui):
            list(agui.ler_sse(["data: {quebrado", ""]))

    def test_bytes_e_ultimo_evento_sem_linha_vazia(self):
        evs = list(agui.ler_sse([b'data: {"type":"RUN_ERROR","message":"x"}']))
        self.assertEqual(evs[0]["type"], "RUN_ERROR")


class ServidorSse:
    """Agente AG-UI falso: responde ao POST com o stream de `quadros` (ou um status de erro)."""

    def __init__(self, quadros: list[str], status: int = 200, extra: dict[str, str] | None = None) -> None:
        self.recebido = None
        dono = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                dono.recebido = (dict(self.headers), json.loads(self.rfile.read(n)))
                self.send_response(status)
                self.send_header("Content-Type", "text/event-stream" if status == 200 else "application/json")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                if status != 200:
                    self.send_header("Content-Length", "0")
                self.end_headers()
                if status == 200:
                    for q in quadros:
                        self.wfile.write(q.encode("utf-8"))
                        self.wfile.flush()

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/agente"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def fechar(self):
        self.srv.shutdown()
        self.srv.server_close()


def quadro(ev: dict) -> str:
    return f"data: {json.dumps(ev)}\n\n"


class TesteHttp(unittest.TestCase):
    def test_run_completo(self):
        evs = [agui.run_iniciado("t", "r"), *agui.texto_completo("m", "olá"), agui.evento("RUN_FINISHED", threadId="t", runId="r")]
        s = ServidorSse([": ping\n\n"] + [quadro(e) for e in evs])
        try:
            res = agui.rodar_http(s.url, agui.run_input("t", [], run_id="r"), timeout=5)
        finally:
            s.fechar()
        self.assertFalse(res.truncado)
        self.assertEqual([e["type"] for e in res.eventos][-1], "RUN_FINISHED")
        self.assertEqual(s.recebido[0]["Accept"], "text/event-stream")
        self.assertEqual(s.recebido[1]["threadId"], "t")

    def test_run_truncado_nao_inventa_fim(self):
        s = ServidorSse([quadro(agui.run_iniciado("t", "r")), quadro(agui.evento("TEXT_MESSAGE_START", messageId="m"))])
        try:
            res = agui.rodar_http(s.url, agui.run_input("t", []), timeout=5)
        finally:
            s.fechar()
        self.assertTrue(res.truncado)
        self.assertNotIn("RUN_FINISHED", [e["type"] for e in res.eventos])

    def test_erro_http_antes_do_stream(self):
        s = ServidorSse([], status=401)
        try:
            with self.assertRaises(agui.ErroAgui) as cm:
                agui.rodar_http(s.url, agui.run_input("t", []), timeout=5)
        finally:
            s.fechar()
        self.assertEqual(cm.exception.status, 401)

    def test_redirect_recusado_sem_levar_authorization(self):
        destino = ServidorSse([quadro(agui.run_iniciado("t", "r"))])
        origem = ServidorSse([], status=307, extra={"Location": destino.url})
        try:
            with self.assertRaises(agui.ErroAgui) as cm:
                agui.rodar_http(origem.url, agui.run_input("t", []), headers={"Authorization": "Bearer segredo"}, timeout=5)
        finally:
            origem.fechar()
            destino.fechar()
        self.assertEqual(cm.exception.status, 307)
        self.assertIsNone(destino.recebido, "o destino do redirect nunca recebe a requisição")

    def test_porta_fechada_e_utf8_invalido_viram_erro_agui(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
        s.close()
        with self.assertRaises(agui.ErroAgui):
            agui.rodar_http(f"http://127.0.0.1:{porta}/x", agui.run_input("t", []), timeout=2)
        with self.assertRaises(agui.ErroAgui):
            list(agui.ler_sse([b"data: {\"type\":\"RUN_STARTED\"}\xff\n", b"\n"]))


if __name__ == "__main__":
    unittest.main()
