"""Revisão do lote de push/visto/avisos: push por WebSocket (/ws/eventos), marca visto/dispensado só para a
frente, "marcar todas" com um push só, estado_desde do Esc pela linha da marca, scandir dos subagentes só
perto do teto, teto de PRONTO só quando avisou e FLASHW_STOP ao esquecer/focar."""

from __future__ import annotations

import os
import unittest

from starlette.websockets import WebSocketDisconnect

from co import avisos, estado
from tests.base import VARIAVEIS_HERDADAS, TesteIsolado
from tests.fakes import TOKEN, TesteApi, a, escrever_jsonl, u
from tests.test_avisos import novo

T0 = 1_800_000_000.0


def ev(tipo, ts, **payload):
    return {"tipo": tipo, "ts": estado.iso(ts), "payload": payload}


def interrupcao(ts="2026-09-29T10:01:00Z"):
    linha = {"type": "user", "message": {"role": "user", "content": "[Request interrupted by user]"}}
    if ts is not None:
        linha["timestamp"] = ts
    return linha


# ---- push por WebSocket -----------------------------------------------------------------------------


class WsEventosTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.app.state.sse_tick_s = 0.02
        self.app.state.sse_prazo_s = 10.0

    def test_ola_e_visto(self):
        t = self.abrir()
        self.app.state.sse_limite = 2
        with self.cli.websocket_connect(f"/ws/eventos?token={TOKEN}") as ws:
            self.assertEqual(ws.receive_json(), {"tipo": "ola"})
            self.cli.post(f"/api/terminais/{t['tid']}/visto")
            self.assertEqual(ws.receive_json(), {"tipo": "visto", "tid": t["tid"]})
        self.assertEqual(self.app.state.push.assinantes, 0, "assinatura removida ao fechar")

    def test_heartbeat(self):
        self.app.state.sse_heartbeat_s = 0.05
        self.app.state.sse_limite = 2
        with self.cli.websocket_connect(f"/ws/eventos?token={TOKEN}") as ws:
            self.assertEqual([ws.receive_json()["tipo"], ws.receive_json()["tipo"]], ["ola", "ping"])

    def test_token_errado_fecha(self):
        with self.assertRaises(WebSocketDisconnect) as cm:
            with self.cli.websocket_connect("/ws/eventos?token=errado") as ws:
                ws.receive_json()
        self.assertEqual(cm.exception.code, 4401)

    def test_cliente_sai_e_assinatura_some(self):
        with self.cli.websocket_connect(f"/ws/eventos?token={TOKEN}") as ws:
            self.assertEqual(ws.receive_json(), {"tipo": "ola"})
        # o servidor nota a desconexão pelo receive em segundo plano e cancela a assinatura
        import time
        fim = time.monotonic() + 3
        while self.app.state.push.assinantes and time.monotonic() < fim:
            time.sleep(0.02)
        self.assertEqual(self.app.state.push.assinantes, 0)


# ---- marcas só para a frente e "marcar todas" ----------------------------------------------------


class MarcasTests(TesteApi):
    def concluida(self):
        t = self.abrir()
        self.hook(t["tid"], "UserPromptSubmit", t["session_id"], prompt="x")
        self.hook(t["tid"], "Stop", t["session_id"])
        return t["tid"]

    def test_visto_atrasado_mais_velho_nao_desfaz_o_novo(self):
        tid = self.concluida()
        atual = self.terminais()[tid]["estado_desde"]
        r = self.cli.post(f"/api/terminais/{tid}/visto", json={"estado_desde": atual}).json()
        self.assertTrue(r["visto"])
        # o POST de outra janela, com um estado_desde anterior, chega depois
        r = self.cli.post(f"/api/terminais/{tid}/visto", json={"estado_desde": "2000-01-01T00:00:00+00:00"}).json()
        self.assertTrue(r["visto"])
        self.assertEqual(r["visto_estado_desde"], atual)

    def test_dispensado_atrasado_tambem(self):
        tid = self.concluida()
        self.cli.post(f"/api/terminais/{tid}/dispensado", json={"estado_desde": "2030-01-01T00:00:00+00:00"})
        r = self.cli.post(f"/api/terminais/{tid}/dispensado", json={"estado_desde": "2029-01-01T00:00:00+00:00"}).json()
        self.assertEqual(r["dispensado_estado_desde"], "2030-01-01T00:00:00+00:00")

    def test_marcar_todas_publica_um_push_so(self):
        t1, t2, t3 = self.concluida(), self.concluida(), self.concluida()
        publicados = []
        original = self.app.state.push.publicar
        self.app.state.push.publicar = lambda tipo, tid=None, **kw: publicados.append((tipo, tid)) or original(tipo, tid, **kw)
        r = self.cli.post("/api/terminais/vistos", json={}).json()
        self.assertEqual(set(r["marcadas"]), {t1, t2, t3})
        self.assertEqual(publicados, [("visto", None)])
        self.assertTrue(all(x["visto"] for x in self.terminais().values()))


# ---- Esc: estado_desde pela linha da marca ---------------------------------------------------------


class EscMarcaTests(TesteIsolado):
    def test_marca_interrupcao_devolve_o_timestamp_da_linha(self):
        p = self.tmp / "t.jsonl"
        escrever_jsonl(p, [u("faça"), a("ok"), interrupcao("2026-09-29T10:01:00Z"), {"type": "last-prompt"}])
        self.assertEqual(estado.marca_interrupcao(p), estado._ts("2026-09-29T10:01:00Z"))
        self.assertTrue(estado.cauda_interrompida(p))

    def test_marca_sem_timestamp_devolve_true(self):
        p = self.tmp / "t.jsonl"
        escrever_jsonl(p, [u("faça"), interrupcao(None)])
        self.assertIs(estado.marca_interrupcao(p), True)

    def test_sem_marca_devolve_false(self):
        p = self.tmp / "t.jsonl"
        escrever_jsonl(p, [u("faça"), a("feito")])
        self.assertIs(estado.marca_interrupcao(p), False)
        self.assertFalse(estado.cauda_interrompida(p))

    def test_estado_desde_e_o_da_marca_mesmo_com_gravacao_tardia(self):
        evs = [ev("UserPromptSubmit", T0, prompt="faça")]
        marca = T0 + 5
        r1 = estado.calcular(evs, vivo=True, criado_em=T0 - 600, mtime_transcript=T0 + 6, agora=T0 + 40,
                             interrompido=lambda: marca)
        # o CLI gravou um metadado depois (mtime andou): passados os 20 s, o estado_desde é o mesmo
        r2 = estado.calcular(evs, vivo=True, criado_em=T0 - 600, mtime_transcript=T0 + 30, agora=T0 + 60,
                             interrompido=lambda: marca)
        self.assertEqual((r1["estado"], r2["estado"]), ("concluido", "concluido"))
        self.assertEqual(r1["estado_desde"], estado.iso(marca))
        self.assertEqual(r2["estado_desde"], r1["estado_desde"], "o visto não se perde")

    def test_true_sem_timestamp_usa_o_mtime(self):
        r = estado.calcular([ev("UserPromptSubmit", T0, prompt="faça")], vivo=True, criado_em=T0 - 600,
                            mtime_transcript=T0 + 5, agora=T0 + 40, interrompido=lambda: True)
        self.assertEqual(r["estado_desde"], estado.iso(T0 + 5))


class SubagScandirTests(TesteIsolado):
    def test_scandir_so_perto_do_teto(self):
        chamado = []
        evs = [ev("Stop", T0, background_tasks=[{"id": "a", "type": "subagent", "status": "running"}])]
        r = estado.calcular(evs, vivo=True, criado_em=T0 - 600, agora=T0 + 60,
                            subagentes_mtime=lambda: chamado.append(1))
        self.assertEqual(r["estado"], "aguardando_subagentes")
        self.assertEqual(chamado, [], "longe do teto: nenhum scandir")
        estado.calcular(evs, vivo=True, criado_em=T0 - 600, agora=T0 + estado.SUBAG_TETO_S + 1,
                        subagentes_mtime=lambda: chamado.append(1))
        self.assertEqual(chamado, [1])


# ---- avisos: teto de PRONTO e FLASHW_STOP --------------------------------------------------------------


class AvisosRevisaoTests(unittest.TestCase):
    def test_pronto_suprimido_pelo_foco_nao_conta_no_teto(self):
        a_, u_, chamadas, timers, relogio, _ = novo()
        a_.avisar({"tipo": "pronto", "tid": "t1", "chave": "p", "titulo": "x"})
        u_.pid_frente = 42  # voltou ao Cais durante a espera: nada mostrado
        relogio.t += 10
        timers.disparar()
        u_.pid_frente = 999
        relogio.t += 5
        a_.avisar({"tipo": "pronto", "tid": "t2", "chave": "p", "titulo": "y"})
        self.assertEqual([s for s, _ in timers.fila], [avisos.AGRUPAR_PRONTO_S])

    def test_esquecer_para_o_flash_daquela_janela(self):
        a_, u_, *_ = novo()
        a_.avisar({"tipo": "n1", "tid": "t1", "chave": "c", "titulo": "x"}, hwnd=7)
        a_.avisar({"tipo": "n1", "tid": "t2", "chave": "c", "titulo": "y"}, hwnd=7)
        a_.esquecer("t1")
        self.assertNotIn((7, avisos.FLASHW_STOP), u_.piscadas, "t2 ainda pisca a mesma janela")
        a_.esquecer("t2")
        self.assertEqual(u_.piscadas[-1], (7, avisos.FLASHW_STOP))

    def test_focou_para_todos(self):
        a_, u_, *_ = novo()
        a_.avisar({"tipo": "n1", "tid": "t1", "chave": "c", "titulo": "x"}, hwnd=7)
        a_.avisar({"tipo": "n1", "tid": "t2", "chave": "c", "titulo": "y"}, hwnd=8)
        api = avisos.ApiJanela(a_, lambda: None)
        self.assertTrue(api.focou())
        self.assertEqual(sorted(p for p in u_.piscadas if p[1] == avisos.FLASHW_STOP),
                         [(7, avisos.FLASHW_STOP), (8, avisos.FLASHW_STOP)])
        n = len(u_.piscadas)
        a_.esquecer("t1")  # já parado: nada a fazer
        self.assertEqual(len(u_.piscadas), n)


# ---- tests/base.py: nada do ambiente de uma aba do Cais ----------------------------------------------


class AmbienteHerdadoTests(TesteIsolado):
    def test_sem_variaveis_da_aba_e_data_dir_temporario(self):
        for k in VARIAVEIS_HERDADAS:
            self.assertNotIn(k, os.environ)
        self.assertTrue(os.environ["CO_DATA_DIR"].startswith(str(self.tmp)))
