"""Onda 4: claude saiu dentro da aba (SessionEnd, marcador de fim, vigia de processos, retomar aqui),
pasta de projetos do Claude (CLAUDE_CONFIG_DIR), bifurcar sessão externa, "trabalhando" otimista
(o /git por projeto saiu na V2)."""

from __future__ import annotations

import os
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.base import TesteIsolado, so_powershell, so_windows
from tests.fakes import TesteApi, escrever_jsonl, u, a

from co import config, estado, launcher, processos, sessions
from co.pty_bridge import AUSENCIA_S, Terminal


def ev(tipo, ts="2026-09-29T10:00:00+00:00", id_=1, **payload):
    return {"id": id_, "tipo": tipo, "ts": ts, "payload": payload}


T0 = estado._ts("2026-09-29T10:00:00+00:00")


class CicloDoClaudeTests(unittest.TestCase):
    """estado.calcular com o ciclo de vida do claude (sem servidor)."""

    def est(self, *eventos, **kw):
        return estado.calcular(list(eventos), vivo=kw.pop("vivo", True), criado_em=0.0, **kw)

    def test_session_end_vira_claude_saiu(self):
        r = self.est(ev("SessionEnd", reason="prompt_input_exit"), ev("Stop"))
        self.assertEqual((r["estado"], r["evento"], r["detalhe"], r["precisa_de_voce"]),
                         ("claude_saiu", "SessionEnd", "prompt_input_exit", False))
        self.assertFalse(r["claude_ativo"])
        self.assertEqual(r["saida"], {"motivo": "prompt_input_exit", "em": "2026-09-29T10:00:00+00:00", "codigo": None})

    def test_clear_e_resume_nao_sao_saida(self):
        for motivo in ("clear", "resume"):
            with self.subTest(motivo):
                r = self.est(ev("SessionEnd", reason=motivo), ev("Stop"))
                self.assertEqual((r["estado"], r["claude_ativo"], r["saida"]), ("concluido", True, None))

    def test_session_start_depois_volta_a_ativo(self):
        r = self.est(ev("SessionStart", "2026-09-29T10:05:00+00:00", source="resume"), ev("SessionEnd", reason="other"))
        self.assertEqual((r["estado"], r["claude_ativo"], r["saida"]), ("ocioso", True, None))

    def test_sumiu_sem_session_end(self):
        r = self.est(ev("Stop"), claude={"sumiu_em": T0 + 30, "codigo": 1})
        self.assertEqual((r["estado"], r["evento"], r["detalhe"]), ("claude_saiu", "processo", "processo_encerrado"))
        self.assertEqual(r["saida"], {"motivo": "processo_encerrado", "em": estado.iso(T0 + 30), "codigo": 1})
        # nem abriu (sem evento nenhum): o marcador de fim basta
        r = self.est(claude={"sumiu_em": 5.0, "codigo": 1})
        self.assertEqual((r["estado"], r["claude_ativo"]), ("claude_saiu", False))

    def test_session_start_depois_do_sumico_vence(self):
        r = self.est(ev("SessionStart", "2026-09-29T10:01:00+00:00", source="startup"), claude={"sumiu_em": T0 + 30})
        self.assertTrue(r["claude_ativo"])

    def test_codigo_do_marcador_acompanha_o_session_end(self):
        r = self.est(ev("SessionEnd", reason="logout"), claude={"sumiu_em": T0 + 0.5, "codigo": 0})
        self.assertEqual(r["saida"]["motivo"], "logout")
        self.assertEqual(r["saida"]["codigo"], 0)

    def test_claude_digitado_a_mao_depois_da_saida(self):
        fim = ev("SessionEnd", reason="prompt_input_exit")
        r = self.est(fim, claude={"presente": True, "novo_em": T0 + 60})
        self.assertEqual((r["estado"], r["evento"], r["claude_ativo"]), ("ocioso", "processo", True))
        r = self.est(fim, claude={"presente": False, "novo_em": T0 + 60, "sumiu_em": T0 + 90})
        self.assertEqual((r["estado"], r["saida"]["motivo"]), ("claude_saiu", "processo_encerrado"))
        # o claude antigo visto antes do SessionEnd não conta como novo
        r = self.est(fim, claude={"presente": True, "novo_em": T0 - 60})
        self.assertEqual(r["estado"], "claude_saiu")

    def test_processo_da_aba_morto(self):
        r = self.est(ev("Stop"), vivo=False, encerrado_em=60.0)
        self.assertEqual((r["estado"], r["claude_ativo"]), ("encerrado", False))
        self.assertEqual(r["saida"]["motivo"], "terminal_encerrado")
        r = self.est(ev("SessionEnd", reason="logout"), vivo=False, encerrado_em=60.0)
        self.assertEqual((r["estado"], r["saida"]["motivo"]), ("encerrado", "logout"))

    def test_otimista(self):
        r = self.est(ev("Stop"), otimista_desde=T0 + 5)
        self.assertEqual((r["estado"], r["evento"], r["estado_desde"]), ("trabalhando", "otimista", estado.iso(T0 + 5)))
        r = self.est(ev("Notification", notification_type="permission_prompt"), otimista_desde=T0 + 5)
        self.assertEqual((r["estado"], r["precisa_de_voce"]), ("trabalhando", False))
        r = self.est(ev("SessionEnd", reason="other"), otimista_desde=T0 + 5)
        self.assertEqual(r["estado"], "claude_saiu", "otimista não ressuscita claude que saiu")


class TerminalCicloTests(unittest.TestCase):
    def term(self) -> Terminal:
        lanc = launcher.Lancamento(argv=[], cwd=".", env={}, session_id="s", modo="novo")
        return Terminal(tid="t", hub_id=1, titulo="x", lancamento=lanc, proc=None, criado_em=100.0)

    def test_marcador_inteiro_partido_e_sem_codigo(self):
        t = self.term()
        t.ver_marcador("texto qualquer\r\n", agora=1.0)
        self.assertIsNone(t.claude_sumiu_em)
        t.ver_marcador("fim\x1b]633;co-cla", agora=2.0)
        self.assertIsNone(t.claude_sumiu_em)
        t.ver_marcador("ude-fim;1\x07\x1b[0mPS C:\\> ", agora=3.0)
        self.assertEqual((t.claude_sumiu_em, t.claude_codigo, t.claude_presente), (3.0, 1, False))
        t.ver_marcador("mais saída", agora=4.0)
        self.assertEqual(t.claude_sumiu_em, 3.0, "o mesmo marcador não conta duas vezes")
        t2 = self.term()
        t2.ver_marcador("\x1b]633;co-claude-fim;\x07", agora=5.0)  # claude nem existia: $LASTEXITCODE vazio
        self.assertEqual((t2.claude_sumiu_em, t2.claude_codigo), (5.0, None))
        t3 = self.term()
        t3.ver_marcador("\x1b]633;co-claude-fim;-1073741510\x07", agora=6.0)
        self.assertEqual(t3.claude_codigo, -1073741510)
        t4 = self.term()  # terminador ST (ESC \\), com os dois bytes em leituras diferentes
        t4.ver_marcador("\x1b]633;co-claude-fim;2\x1b", agora=7.0)
        self.assertIsNone(t4.claude_sumiu_em)
        t4.ver_marcador("\\PS C:\\> ", agora=8.0)
        self.assertEqual((t4.claude_sumiu_em, t4.claude_codigo), (8.0, 2))

    def test_vigia_visto_ausente_e_novo(self):
        t = self.term()
        t.observar_claude(set(), 10.0)
        t.observar_claude(set(), 20.0)
        self.assertIsNone(t.claude_sumiu_em, "nunca visto: o vigia não declara (quem cobre é o marcador)")
        t.observar_claude({50}, 21.0)
        self.assertEqual((t.claude_presente, t.claude_novo_em), (True, 21.0))
        t.observar_claude(set(), 24.0)
        t.observar_claude(set(), 24.0 + AUSENCIA_S)
        self.assertIsNone(t.claude_sumiu_em, f"ausente só {AUSENCIA_S} s ainda não é saída")
        t.observar_claude(set(), 24.0 + AUSENCIA_S + 0.1)
        self.assertEqual(t.claude_sumiu_em, 24.0)
        t.observar_claude({50}, 30.0)  # o mesmo pid (zumbi) não desfaz a saída
        self.assertEqual(t.claude_sumiu_em, 24.0)
        t.observar_claude({77}, 40.0)
        self.assertEqual((t.claude_sumiu_em, t.claude_novo_em), (None, 40.0))

    def test_relancar_esquece_o_ciclo(self):
        t = self.term()
        t.observar_claude({50}, 1.0)
        t.ver_marcador("\x1b]633;co-claude-fim;1\x07", agora=2.0)
        t.otimista = (1.0, 3)
        t.relancar(9, agora=500.0)
        self.assertEqual((t.partida_em, t.partida_evento_id, t.claude_sumiu_em, t.claude_codigo, t.otimista),
                         (500.0, 9, None, None, None))


class ProcessosTests(unittest.TestCase):
    def test_descendentes(self):
        procs = [(1, 0, "wininit.exe"), (10, 1, "powershell.exe"), (11, 10, "claude.exe"), (12, 11, "node.exe"),
                 (13, 99, "claude.exe"), (0, 0, "[system process]"), (20, 1, "powershell.exe"), (21, 20, "claude.exe")]
        self.assertEqual(sorted(processos.descendentes(10, procs)), [(11, "claude.exe"), (12, "node.exe")])
        self.assertEqual(processos.pids_com_nome(10, {"claude.exe"}, procs), {11})

    @so_windows("nomes com .exe; os outros em test_unix.ProcessosTests")
    def test_nomes_do_claude(self):
        with mock.patch.object(processos.shutil, "which", return_value=r"C:\u\.local\bin\claude.EXE"):
            self.assertEqual(processos.nomes_do_claude("claude"), {"claude.exe"})
        with mock.patch.object(processos.shutil, "which", return_value=r"C:\npm\claude.CMD"):
            self.assertIsNone(processos.nomes_do_claude("claude"), "shim npm: rede desligada (falha aberta)")

    @unittest.skipUnless(os.name == "nt", "só Windows")
    def test_snapshot_real_acha_este_processo(self):
        procs = processos.snapshot()
        self.assertTrue(any(pid == os.getpid() for pid, _pp, _exe in procs))


class ClaudeSaiuApiTests(TesteApi):
    def _conversa(self, sid: str) -> Path:
        t = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_jsonl(t, [u("oi"), a("olá")])
        return t

    def test_session_end_e_novo_session_start_na_mesma_aba(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.assertEqual((t["claude_ativo"], t["saida"]), (True, None))
        self.hook(tid, "SessionStart", sid, source="startup")
        self.hook(tid, "SessionEnd", sid, reason="prompt_input_exit")
        a_ = self.terminais()[tid]
        self.assertEqual((a_["estado"], a_["claude_ativo"], a_["saida"]["motivo"], a_["precisa_de_voce"]),
                         ("claude_saiu", False, "prompt_input_exit", False))
        self.assertTrue(a_["vivo"], "o PowerShell continua")
        self.hook(tid, "SessionStart", "outra", source="startup")  # `claude --settings …` de novo na aba
        a_ = self.terminais()[tid]
        self.assertEqual((a_["claude_ativo"], a_["session_id"], a_["estado"]), (True, "outra", "ocioso"))

    def test_marcador_de_fim_sem_hook(self):
        t = self.abrir()
        term = self.app.state.terminais.obter(t["tid"])
        term.ver_marcador("No conversation found\r\n\x1b]633;co-claude-fim;1\x07")
        a_ = self.terminais()[t["tid"]]
        self.assertEqual((a_["estado"], a_["claude_ativo"], a_["saida"]["motivo"], a_["saida"]["codigo"]),
                         ("claude_saiu", False, "processo_encerrado", 1))

    def test_vigia_pela_api(self):
        t = self.abrir()
        term = self.app.state.terminais.obter(t["tid"])
        term.proc.pid = 500
        g = self.app.state.terminais
        self.assertTrue(g.vigiar(agora=1000.0, procs=[(500, 1, "powershell.exe"), (501, 500, "claude.exe")], nomes={"claude.exe"}))
        self.assertTrue(self.terminais()[t["tid"]]["claude_ativo"])
        so_shell = [(500, 1, "powershell.exe")]
        g.vigiar(agora=1001.0, procs=so_shell, nomes={"claude.exe"})
        g.vigiar(agora=1005.0, procs=so_shell, nomes={"claude.exe"})
        a_ = self.terminais()[t["tid"]]
        self.assertEqual((a_["estado"], a_["saida"]["motivo"]), ("claude_saiu", "processo_encerrado"))
        shell = self.abrir("shell")
        self.app.state.terminais.obter(shell["tid"]).proc.pid = 600
        self.assertEqual((shell["claude_ativo"], shell["saida"]), (None, None))

    def test_vigia_sem_abas_de_claude_nao_tira_snapshot(self):
        self.abrir("shell")
        with mock.patch.object(processos, "snapshot") as snap:
            self.assertFalse(self.app.state.terminais.vigiar())
        snap.assert_not_called()

    @so_powershell
    def test_retomar_aqui(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.assertEqual(self.cli.post(f"/api/terminais/{tid}/retomar-aqui").status_code, 409, "claude ainda ativo")
        self.hook(tid, "SessionStart", sid, source="startup")
        self.hook(tid, "SessionEnd", sid, reason="other")
        self.assertEqual(self.cli.post(f"/api/terminais/{tid}/retomar-aqui").status_code, 400, "sem conversa gravada")
        self._conversa(sid)
        r = self.cli.post(f"/api/terminais/{tid}/retomar-aqui")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["claude_ativo"], r.json()["estado"]), (True, "ocioso"), "o ciclo anterior não conta")
        escrito = "".join(self.app.state.terminais.obter(tid).proc.escrito)
        self.assertEqual(escrito, launcher.linha_retomar(sid) + "\r")
        self.assertIn(f"& 'claude' --resume '{sid}' ", escrito)
        self.assertIn(" --settings ", escrito)  # com o --plugin-dir do toolkit antes
        self.assertTrue(escrito.endswith(f"; {launcher.FUNCAO_FIM}\r"))
        self.hook(tid, "SessionStart", sid, source="resume")
        self.hook(tid, "UserPromptSubmit", sid, prompt="continua")
        self.assertEqual(self.terminais()[tid]["estado"], "trabalhando")

    def test_retomar_aqui_restaura_do_espelho(self):
        self.store.definir_preferencia("copia_conversas", True)
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        transcript = self._conversa(sid)
        self.hook(tid, "SessionStart", sid, source="startup", transcript_path=str(transcript))
        self.hook(tid, "Stop", sid, transcript_path=str(transcript))
        self.hook(tid, "SessionEnd", sid, reason="other", transcript_path=str(transcript))
        transcript.unlink()  # o Claude limpou
        self.assertEqual(self.cli.post(f"/api/terminais/{tid}/retomar-aqui").status_code, 200)
        self.assertTrue(transcript.is_file())

    def test_retomar_aqui_erros(self):
        self.assertEqual(self.cli.post("/api/terminais/xpto/retomar-aqui").status_code, 404)
        shell = self.abrir("shell")
        self.assertEqual(self.cli.post(f"/api/terminais/{shell['tid']}/retomar-aqui").status_code, 400)
        f = self.abrir("fork", self._pai())
        term = self.app.state.terminais.obter(f["tid"])
        term.ver_marcador("\x1b]633;co-claude-fim;1\x07")
        r = self.cli.post(f"/api/terminais/{f['tid']}/retomar-aqui")
        self.assertEqual(r.status_code, 400, "fork que não chegou a abrir não tem sessão")
        term.encerrado = True
        self.assertEqual(self.cli.post(f"/api/terminais/{f['tid']}/retomar-aqui").status_code, 409)

    def _pai(self) -> str:
        t = self._conversa("pai")
        self.store.registrar_sessao("pai", self.hid, transcript_path=str(t))
        return "pai"


class OtimistaApiTests(TesteApi):
    def test_trabalhando_ate_o_hook(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "SessionStart", sid, source="startup")
        self.hook(tid, "Stop", sid, last_assistant_message="pronto")
        r = self.cli.post(f"/api/terminais/{tid}/estado", json={"estado": "trabalhando"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["estado"], r.json()["evento"]), ("trabalhando", "otimista"))
        self.assertEqual(self.terminais()[tid]["estado"], "trabalhando")
        self.hook(tid, "UserPromptSubmit", sid, prompt="faz")
        self.assertEqual(self.terminais()[tid]["evento"], "UserPromptSubmit", "o hook confirmou")
        self.hook(tid, "Stop", sid)
        self.assertEqual(self.terminais()[tid]["estado"], "concluido")

    def test_volta_ao_anterior_sem_hook(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "Stop", sid, last_assistant_message="pronto")
        self.cli.post(f"/api/terminais/{tid}/estado", json={"estado": "trabalhando"})
        term = self.app.state.terminais.obter(tid)
        term.otimista = (time.time() - 16, term.otimista[1])  # 16 s sem nenhum hook
        a_ = self.terminais()[tid]
        self.assertEqual((a_["estado"], a_["detalhe"]), ("concluido", "pronto"))
        self.assertIsNone(term.otimista)

    def test_erros(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.assertEqual(self.cli.post(f"/api/terminais/{tid}/estado", json={"estado": "concluido"}).status_code, 400)
        self.assertEqual(self.cli.post("/api/terminais/xpto/estado", json={"estado": "trabalhando"}).status_code, 404)
        shell = self.abrir("shell")
        self.assertEqual(
            self.cli.post(f"/api/terminais/{shell['tid']}/estado", json={"estado": "trabalhando"}).status_code, 400
        )
        self.hook(tid, "SessionEnd", sid, reason="prompt_input_exit")
        self.assertEqual(self.cli.post(f"/api/terminais/{tid}/estado", json={"estado": "trabalhando"}).status_code, 409)


class PastaDeProjetosTests(TesteIsolado):
    def test_ordem(self):
        self.assertEqual(config.claude_projects_dir(), self.tmp / "projects", "CO_CLAUDE_PROJECTS (testes) vence")
        os.environ.pop("CO_CLAUDE_PROJECTS")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "cfg")
        self.assertEqual(config.claude_projects_dir(), self.tmp / "cfg" / "projects")
        self.assertEqual(sessions.dir_projeto(str(self.pasta_hub)).parent, self.tmp / "cfg" / "projects")
        os.environ["CLAUDE_CONFIG_DIR"] = "  "
        self.assertEqual(config.claude_projects_dir(), Path.home() / ".claude" / "projects")
        os.environ.pop("CLAUDE_CONFIG_DIR")
        self.assertEqual(config.claude_projects_dir(), Path.home() / ".claude" / "projects")


class BifurcarExternaTests(TesteApi):
    def test_bifurca_sessao_externa(self):
        t = sessions.transcript_esperado(str(self.pasta_hub), "ext")
        linhas = [
            {"type": "user", "uuid": "a1", "parentUuid": None, "sessionId": "ext", "timestamp": "2026-09-29T10:00:00Z",
             "message": {"role": "user", "content": "pergunta um"}},
            {"type": "assistant", "uuid": "a2", "parentUuid": "a1", "sessionId": "ext", "timestamp": "2026-09-29T10:00:05Z",
             "message": {"content": [{"type": "text", "text": "resposta um"}]}},
            {"type": "user", "uuid": "a3", "parentUuid": "a2", "sessionId": "ext", "timestamp": "2026-09-29T10:01:00Z",
             "message": {"role": "user", "content": "pergunta dois"}},
        ]
        escrever_jsonl(t, linhas)
        self.assertIsNone(self.store.sessao("ext"))
        r = self.cli.post("/api/sessoes/ext/bifurcar-em", json={"hub_id": self.hid, "turno": 1})
        self.assertEqual(r.status_code, 200, r.text)
        novo = r.json()["session_id"]
        pai = self.store.sessao("ext")
        self.assertEqual((pai["origem"], pai["iniciada_em"]), ("externa", "2026-09-29T10:00:00Z"))
        filho = self.store.sessao(novo)
        self.assertEqual((filho["origem"], filho["pai_session_id"]), ("fork", "ext"))
        self.assertTrue(filho["titulo"].startswith("↳ pergunta um"), filho["titulo"])
        conv = self.cli.get(f"/api/sessoes/{novo}/conversa").json()
        self.assertEqual(conv["total_turnos"], 1)
        self.assertEqual(self.cli.post("/api/sessoes/naoexiste/bifurcar-em", json={"hub_id": self.hid, "turno": 1}).status_code, 404)

    def test_pasta_profunda_passa_do_max_path(self):
        # a validação real achou: transcript de 250+ caracteres dava 404 ao registrar a externa
        pasta = self.tmp / ("p" * 90) / ("q" * 60)
        pasta.mkdir(parents=True)
        hid = self.cli.post("/api/hubs", json={"nome": "Fundo", "pasta": str(pasta)}).json()["id"]
        t = sessions.transcript_esperado(str(pasta), "fundo")
        self.assertGreater(len(str(t)), 260)
        escrever_jsonl(sessions.caminho_longo(t), [u("pergunta um"), a("resposta um"), u("pergunta dois")])
        r = self.cli.post("/api/sessoes/fundo/bifurcar-em", json={"hub_id": hid, "turno": 1})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.store.sessao("fundo")["transcript_path"], str(t), "guardado sem o prefixo \\?\\")
        novo = sessions.caminho_longo(sessions.transcript_esperado(str(pasta), r.json()["session_id"]))
        self.assertTrue(novo.is_file())
        r = self.cli.post("/api/sessoes/mover", json={"hub_id": hid, "session_ids": ["fundo"], "grupo_id": None})
        self.assertEqual(r.status_code, 200, r.text)


if __name__ == "__main__":
    unittest.main()
