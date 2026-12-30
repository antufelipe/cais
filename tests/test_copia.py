"""Cópia das conversas (Preferências): desligada por padrão, sem perder a Linha do tempo."""

from __future__ import annotations

import threading
import time
from unittest import mock

from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import config, hook, sessions


class CopiaTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.t = sessions.transcript_esperado(str(self.pasta_hub), "s1")
        self.itens = [u("um"), a("ok")]
        escrever_jsonl(self.t, self.itens)
        self.hook("a1", "SessionStart", "s1", source="startup", transcript_path=str(self.t))

    def turno(self, texto: str | None = None, tipo: str = "Stop") -> None:
        if texto:
            self.itens += [u(texto), a("ok")]
            escrever_jsonl(self.t, self.itens)
        self.hook("a1", tipo, "s1", transcript_path=str(self.t))

    def ligar(self, ligada: bool) -> None:
        self.assertEqual(self.cli.put("/api/preferencias/copia", json={"ligada": ligada}).json(), {"ligada": ligada})

    def copias(self) -> list[bytes]:
        return [p.read_bytes() for p in config.espelhos_dir().rglob("*.jsonl")]

    def conferir_ultimo_ponto(self, quantos: int) -> None:
        cks, dados = self.store.checkpoints("s1"), self.t.read_bytes()
        self.assertEqual(len(cks), quantos)
        self.assertEqual((cks[-1]["linhas"], cks[-1]["bytes"]), (dados.count(b"\n"), len(dados)))

    def test_desligada_por_padrao_e_a_linha_do_tempo_continua(self):
        self.assertEqual(self.cli.get("/api/preferencias/copia").json(), {"ligada": False})
        self.turno()
        self.turno()  # nada mudou: sem ponto novo
        self.conferir_ultimo_ponto(1)
        self.turno("dois")
        self.conferir_ultimo_ponto(2)
        self.turno(tipo="SessionEnd")
        self.assertEqual((self.copias(), self.store.sessao("s1")["espelho_path"]), ([], None))
        pontos = self.cli.get("/api/sessoes/s1/checkpoints").json()
        self.assertEqual([p["turno_conversa"] for p in pontos], [1, 2])
        self.assertTrue(self.store.sessao_teve_conversa("s1"))

    def test_arquivo_reescrito_conta_do_zero(self):
        self.turno("dois")
        self.itens = [u("x")]
        self.turno("y")  # menor que antes
        self.conferir_ultimo_ponto(2)
        self.t.write_bytes(b"{}\n" * 3 + b'{"a": "' + b"z" * 5000 + b'"}\n')  # maior, e o ponto antigo cai no meio de uma linha
        self.turno()
        self.conferir_ultimo_ponto(3)

    def test_ligar_copia_e_religar_alcanca_o_que_ficou_para_tras(self):
        self.turno()
        self.ligar(True)
        self.turno()  # mesmo sem mudança desde o último ponto
        self.assertEqual(self.copias(), [self.t.read_bytes()])
        antiga = self.t.read_bytes()
        self.ligar(False)
        self.turno("dois")
        self.assertEqual(self.copias(), [antiga], "desligar não apaga nem atualiza")
        self.ligar(True)
        self.turno()
        self.assertEqual(self.copias(), [self.t.read_bytes()])
        self.conferir_ultimo_ponto(2)

    def test_copia_que_ja_existia_ainda_devolve_a_conversa(self):
        self.ligar(True)
        self.turno()
        self.ligar(False)
        self.t.unlink()
        self.assertEqual(self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "resume", "session_id": "s1"}).status_code, 200)
        self.assertTrue(self.t.is_file())


class UltimaRespostaTests(TesteApi):
    """O Claude Code manda o Stop antes de gravar a última resposta (visto ao vivo na 2.2.19)."""

    def setUp(self) -> None:
        super().setUp()
        self.t = sessions.transcript_esperado(str(self.pasta_hub), "s1")
        escrever_jsonl(self.t, [u("um"), a("ok")])
        self.hook("a1", "SessionStart", "s1", source="startup", transcript_path=str(self.t))
        self.ctx = hook.Contexto(tid="a1", hub_id=self.hid)
        self.stop = {"session_id": "s1", "hook_event_name": "Stop", "cwd": str(self.pasta_hub), "transcript_path": str(self.t)}

    def fim(self, resposta) -> float:
        t0 = time.monotonic()
        hook.pos_processar({**self.stop, "last_assistant_message": resposta}, self.store, self.ctx)
        return time.monotonic() - t0

    def test_ponto_e_copia_esperam_a_resposta_que_chega_depois(self):
        self.store.definir_preferencia(hook.PREF_COPIA, True)
        escrever_jsonl(self.t, [u("um"), a("ok"), u("dois")])  # a resposta do turno anterior também era "ok"
        depois = threading.Timer(0.3, escrever_jsonl, (self.t, [u("um"), a("ok"), u("dois"), a("ok")]))
        depois.start()
        self.assertGreater(self.fim("ok\n"), 0.2)
        depois.join()
        self.assertEqual(self.store.checkpoints("s1")[-1]["bytes"], self.t.stat().st_size)
        self.assertEqual(next(config.espelhos_dir().rglob("s1.jsonl")).read_bytes(), self.t.read_bytes())

    def test_ja_gravada_ou_sem_resposta_nao_espera(self):
        with mock.patch.object(hook.time, "sleep") as dormiu:
            for resposta in ("ok", None, "", 7):
                self.fim(resposta)
        dormiu.assert_not_called()

    def test_resposta_que_nunca_chega_tem_prazo(self):
        with mock.patch.object(hook, "ESPERA_RESPOSTA_S", 0.2):
            self.assertLess(self.fim("outra"), 2)
        self.assertEqual(len(self.store.checkpoints("s1")), 1)

    def test_a_tela_so_e_avisada_com_o_ponto_ja_salvo(self):
        """O leitor aberto e a lista buscam nesse aviso: antes do ponto, ficariam sem a última resposta."""
        vistos = []
        def publicar(tipo, tid=None, **extra):
            if tipo == "fim_do_turno":
                vistos.append((tid, len(self.store.checkpoints("s1"))))
        with mock.patch.object(self.app.state.push, "publicar", publicar):
            r = self.cli.post("/api/hook", json={**self.stop, "last_assistant_message": "ok"}, headers={"X-CO-Tid": "a1"})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(self.app.state.pos_hook.esperar(10))
        self.assertEqual(vistos, [("a1", 1)])

    def test_dentro_do_hook_nao_espera(self):
        with mock.patch.object(hook.time, "sleep") as dormiu:
            hook.processar({**self.stop, "last_assistant_message": "outra"}, self.store, self.ctx)
        dormiu.assert_not_called()
        self.assertEqual(len(self.store.checkpoints("s1")), 1)
