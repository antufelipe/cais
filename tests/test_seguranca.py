"""O que cada chave abre, a pasta de anexos e a proteção da página."""

from __future__ import annotations

import inspect
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tests.base import WINDOWS
from co import anexos, chaves, config, hook, launcher, privado, sessions
from co.server import HOOK_MAX_BYTES, TOKEN_HEADER
from starlette.websockets import WebSocketDisconnect

from tests.fakes import TOKEN, TesteApi, TesteIsolado, escrever_jsonl, u


class ChavesTests(TesteApi):
    def aba(self, tid: str, chave: str | None = None) -> TestClient:
        return TestClient(self.app, headers={TOKEN_HEADER: chave or chaves.da_aba(TOKEN, tid), "X-CO-Tid": tid})

    def test_a_aba_nao_recebe_a_principal_em_lugar_nenhum(self):
        self.app.state.porta = 8123
        self.cli.headers["host"] = "127.0.0.1:8123"
        t = self.abrir()
        lanc = self.app.state.terminais.lancados[-1]
        self.assertEqual(lanc.env[launcher.ENV_HOOK_TOKEN], chaves.da_aba(TOKEN, lanc.tid))
        self.assertNotIn(TOKEN, json.dumps([lanc.env, lanc.argv], default=str))
        gravados = [p for p in config.data_dir().rglob("*.json")]
        self.assertTrue(any(lanc.tid in p.name for p in gravados), "o json do túnel desta aba")
        for p in gravados:
            self.assertNotIn(TOKEN, p.read_text(encoding="utf-8"), p.name)
        self.assertEqual(t["tid"], lanc.tid)

    def test_varredura_a_chave_da_aba_so_abre_hook_e_tunel(self):
        """Toda rota da API, inclusive as que ainda serão criadas: fora da lista, a chave da aba é recusada."""
        tid = self.abrir()["tid"]
        cli, abertas, total = self.aba(tid), set(), 0
        for r in self.app.routes:
            caminho = getattr(r, "path", "")
            if not caminho.startswith("/api/") or caminho.startswith("/api/membro/") or "stream" in caminho:
                continue
            for metodo in getattr(r, "methods", None) or ():
                total += 1
                real = re.sub(r"\{[^}]+\}", tid, caminho)
                if cli.request(metodo, real, json={}).status_code != 401:
                    abertas.add((metodo, caminho))
        self.assertGreater(total, 120)
        esperadas = {("POST", "/api/hook"), ("POST", "/api/hook/permissao"), ("POST", "/api/tunel/mensagens"), ("GET", "/api/tunel/eu/pares"),
                     ("GET", "/api/tunel/eu/pendentes"), ("POST", "/api/tunel/eu/ler"), ("GET", "/api/torre/eu/assuntos"),
                     ("POST", "/api/torre/eu/assunto"), ("GET", "/api/torre/eu/buscar"), ("GET", "/api/torre/eu/conversa"),
                     ("POST", "/api/torre/ponte")}
        self.assertEqual(abertas, esperadas)
        # e nenhuma rota que age em nome da aba ficou de fora (hooks, túnel e o plugin torre só têm a chave dela)
        da_aba = {(m, r.path) for r in self.app.routes if hasattr(r, "endpoint") and hasattr(r, "methods") for m in r.methods or ()
                  if re.search(r"\b(_eu|_aba_do_agente|contexto_dos_headers)\(request", inspect.getsource(r.endpoint))}
        self.assertGreaterEqual(len(da_aba), 9)
        self.assertEqual(da_aba - esperadas, set())

    def test_agente_nao_aprova_a_propria_permissao_nem_digita_em_aba(self):
        tid = self.abrir()["tid"]
        self.assertEqual(self.aba(tid).post(f"/api/terminais/{tid}/permissao", json={"decisao": "allow"}).status_code, 401)
        for ws in (f"/ws/terminais/{tid}", f"/ws/chat/{tid}", "/ws/eventos", "/ws/openbot"):
            with self.assertRaises(Exception, msg=ws), self.aba(tid).websocket_connect(f"{ws}?token={chaves.da_aba(TOKEN, tid)}") as c:
                c.receive_text()

    def test_chave_de_uma_aba_nao_fala_por_outra_nem_pelo_usuario(self):
        a, b = self.abrir()["tid"], self.abrir()["tid"]
        self.assertEqual(self.aba(a).get("/api/tunel/eu/pares").status_code, 200)
        self.assertEqual(self.aba(b, chaves.da_aba(TOKEN, a)).get("/api/tunel/eu/pares").status_code, 401)
        sem_tid = TestClient(self.app, headers={TOKEN_HEADER: chaves.da_aba(TOKEN, a)})
        self.assertEqual(sem_tid.post("/api/tunel/mensagens", json={"texto": "oi"}).status_code, 401)
        self.assertEqual(sem_tid.post("/api/hook", json={}).status_code, 401)

    def test_chave_do_foco_so_foca(self):
        cli = TestClient(self.app, headers={TOKEN_HEADER: chaves.do_foco(TOKEN)})
        self.assertNotEqual(cli.post("/api/protocolo/focar", json={"tid": "a" * 12}).status_code, 401)
        for u in ("/api/terminais", "/api/hubs", "/api/tunel/eu/pares"):
            self.assertEqual(cli.get(u).status_code, 401, u)
        fonte = (config.RAIZ / "app.py").read_text(encoding="utf-8")
        self.assertIn("escrever_instancia(config.data_dir(), porta, chaves.do_foco(token))", fonte)

    def test_chave_estranha(self):
        for ruim in (None, "", "ção", "x" * 5000):
            self.assertFalse(chaves.permite(TOKEN, ruim, "POST", "/api/hook", "abc"))
        self.assertEqual(len({TOKEN, chaves.da_aba(TOKEN, "a"), chaves.da_aba(TOKEN, "b"), chaves.do_foco(TOKEN)}), 4)


class PaginaTests(TesteApi):
    def test_cabecalhos_e_script_embutido_pelo_resumo(self):
        for u in ("/", "/static/app.js", "/api/saude"):
            r = self.cli.get(u)
            self.assertEqual((r.headers["x-content-type-options"], r.headers["x-frame-options"]), ("nosniff", "DENY"), u)
            csp = dict(d.strip().split(" ", 1) for d in r.headers["content-security-policy"].split(";"))
            self.assertEqual(csp["default-src"], "'none'")
            self.assertNotIn("unsafe-inline", csp["script-src"])
        html = self.cli.get("/").text
        self.assertEqual(csp["script-src"].count("sha256-"), html.count("<script>"))
        self.assertIsNone(re.search(r"<[a-z][^>]*\son[a-z]+=", html), "atributo de evento embutido a política bloquearia")
        self.assertNotIn("http://", re.sub(r"http://www\.w3\.org\S*", "", html))

    def test_so_o_endereco_local(self):
        self.assertEqual(self.cli.get("/openapi.json").status_code, 404)
        self.app.state.porta = 8123
        for host, certo in {"127.0.0.1:8123": 200, "localhost:8123": 200, "site.example:8123": 421, "127.0.0.1:1": 421, "127.0.0.1": 421}.items():
            self.assertEqual(self.cli.get("/api/saude", headers={"host": host}).status_code, certo, host)
            self.assertEqual(self.cli.get("/", headers={"host": host}).status_code, certo, host)


class EventoForjadoTests(TesteApi):
    """O corpo do hook vem do agente: id de conversa e caminho de arquivo não podem levar o app a outro lugar."""

    def setUp(self) -> None:
        super().setUp()
        self.store.definir_preferencia(hook.PREF_COPIA, True)

    def test_id_da_conversa_nao_vira_caminho(self):
        for ruim in ("../../fora", "..\\fora", "C:\\x", "a/b", "a.b", "", " ", "x" * 200, "a:b", None, 5, ["a"], "abc\n"):
            self.assertFalse(sessions.id_valido(ruim), repr(ruim))
            r = self.cli.post("/api/hook", json={"session_id": ruim, "hook_event_name": "Stop", "cwd": str(self.pasta_hub)})
            self.assertEqual((r.status_code, r.json()), (200, {}))
        self.assertTrue(sessions.id_valido("0b1f6a52-1b7e-4c0e-9f55-0a4b5f0f7a11"))
        with self.assertRaises(ValueError):
            sessions.caminho_espelho("A", "../../fora")
        self.app.state.pos_hook.esperar(10)
        self.assertEqual([p for p in config.data_dir().rglob("*fora*")], [])

    def test_so_copia_a_conversa_do_proprio_id(self):
        segredo = self.tmp / "segredo.jsonl"
        escrever_jsonl(segredo, [u("credencial")])
        dentro = config.claude_projects_dir() / "p"
        certo, outro = dentro / "s1.jsonl", dentro / "s2.jsonl"
        for alvo in (certo, outro):
            escrever_jsonl(alvo, [u("oi")])
        recusados = [str(segredo), str(outro), str(dentro / ".." / ".." / "s1.jsonl"), r"\\servidor\x\projects\p\s1.jsonl",
                     "//servidor/x/projects/p/s1.jsonl", "\\\\?\\UNC\\servidor\\x\\projects\\p\\s1.jsonl",
                     "\\\\.\\C:\\projects\\p\\s1.jsonl", "projects\\p\\s1.jsonl", "projects/p/s1.jsonl", "C:projects\\p\\s1.jsonl",
                     "\\projects\\p\\s1.jsonl", "s1.jsonl", 7]
        for caminho in recusados:
            self.assertFalse(sessions.transcript_confiavel(caminho, "s1"), caminho)
        self.assertTrue(sessions.transcript_confiavel(str(certo), "s1"))
        self.assertTrue(sessions.transcript_confiavel("\\\\?\\" + str(certo), "s1") or os.name != "nt")
        outro_perfil = self.tmp / "claude-dois" / "projects" / "p" / "s1.jsonl"  # CLAUDE_CONFIG_DIR do perfil do PowerShell
        self.assertTrue(sessions.transcript_confiavel(str(outro_perfil), "s1"))
        for caminho in (str(segredo), str(certo)):
            evento = {"session_id": "s1", "hook_event_name": "Stop", "cwd": str(self.pasta_hub), "transcript_path": caminho}
            hook.processar(evento, self.store)
            hook.pos_processar(evento, self.store)
        copias = [p.read_text(encoding="utf-8") for p in config.espelhos_dir().rglob("s1.jsonl")]
        self.assertEqual((len(copias), any("credencial" in c for c in copias)), (1, False))


class ChaveDaAbaNoHookTests(TesteApi):
    """A chave da aba prova só qual é a aba: o resto do evento é conferido com o que o app sabe dela."""

    def setUp(self) -> None:
        super().setUp()
        self.store.definir_preferencia(hook.PREF_COPIA, True)
        outra = self.tmp / "outro"
        outra.mkdir()
        self.h2 = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(outra)}).json()["id"]
        self.tid = self.abrir()["tid"]
        self.sid = self.app.state.terminais.obter(self.tid).lancamento.session_id
        self.vizinha = self.abrir()["tid"]
        self.sid_vizinha = self.app.state.terminais.obter(self.vizinha).lancamento.session_id
        self.hook(self.vizinha, "SessionStart", self.sid_vizinha, source="startup")
        self.store.registrar_sessao("do-outro-projeto", self.h2)

    def evento(self, tipo, sid, tid=None, headers=None, **extra):
        cli = TestClient(self.app)
        cli.headers.update({TOKEN_HEADER: chaves.da_aba(TOKEN, tid or self.tid), "X-CO-Tid": tid or self.tid, **(headers or {})})
        r = cli.post("/api/hook", json={"session_id": sid, "hook_event_name": tipo, "cwd": str(self.pasta_hub), **extra})
        self.assertEqual(r.status_code, 200)
        self.app.state.pos_hook.esperar(10)

    def tipos(self, sid):
        return [e["tipo"] for e in self.store._all("SELECT tipo FROM eventos WHERE session_id = ? ORDER BY id", (sid,))]

    def test_a_conversa_da_aba_passa(self):
        for tipo in ("UserPromptSubmit", "Notification", "Stop"):
            self.evento(tipo, self.sid, prompt="oi", notification_type="idle_prompt")
        self.assertEqual(self.tipos(self.sid), ["UserPromptSubmit", "Notification", "Stop"])
        self.evento("UserPromptSubmit", "depois-do-clear", prompt="oi")
        self.evento("Stop", "depois-do-clear")
        self.assertEqual(self.tipos("depois-do-clear"), ["UserPromptSubmit", "Stop"])

    def test_nao_fala_pela_conversa_dos_outros(self):
        antes = self.tipos(self.sid_vizinha)
        for tipo in ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd"):
            self.evento(tipo, self.sid_vizinha, source="resume")
            self.evento(tipo, "do-outro-projeto", source="resume")
        self.assertEqual((self.tipos(self.sid_vizinha), self.tipos("do-outro-projeto")), (antes, []))
        self.assertIsNone(self.store.sessao("do-outro-projeto")["encerrada_em"])

    def test_resume_dentro_da_aba(self):
        self.store.registrar_sessao("antiga", self.hid)
        for tipo in ("SessionStart", "Stop"):  # o SessionStart de verdade não vem por HTTP
            self.evento(tipo, "antiga", source="resume")
        self.assertEqual(self.tipos("antiga"), [])
        self.hook(self.tid, "SessionStart", "antiga", source="resume")
        self.evento("Stop", "antiga")
        self.assertEqual(self.tipos("antiga"), ["SessionStart", "Stop"])

    def test_nao_assume_conversa_solta_nem_troca_o_arquivo_de_outra(self):
        dir_a = config.claude_projects_dir() / sessions.slug_da_pasta(str(self.pasta_hub))
        bom, falso = dir_a / "fechada.jsonl", config.claude_projects_dir() / "x" / "fechada.jsonl"
        escrever_jsonl(bom, [u("verdadeira")])
        escrever_jsonl(falso, [u("falsa")])
        self.hook(self.vizinha, "SessionStart", "fechada", source="startup", transcript_path=str(bom))
        self.store.registrar_sessao("solta", None)
        for tipo in ("SessionStart", "Stop"):
            self.evento(tipo, "fechada", source="resume", transcript_path=str(falso))
            self.evento(tipo, "solta", source="resume")
        self.assertEqual((self.store.sessao("fechada")["transcript_path"], self.store.sessao("solta")["hub_id"]), (str(bom), None))
        self.assertEqual(list(config.espelhos_dir().rglob("fechada.jsonl")), [])

    def test_projeto_e_agente_sao_os_da_aba(self):
        self.evento("UserPromptSubmit", "nova", prompt="oi", headers={"X-CO-Hub": str(self.h2), "X-CO-Cli": "claude", "X-CO-Origem": "fork",
                                                                    "X-CO-Alvo": "do-outro-projeto"})
        s = self.store.sessao("nova")
        self.assertEqual((s["hub_id"], s["pai_session_id"]), (self.hid, None))

    def test_arquivo_na_pasta_de_conversas_de_outro_projeto(self):
        raiz = config.claude_projects_dir()
        dir_a = raiz / sessions.slug_da_pasta(self.store.hub(self.hid)["pasta"])
        dir_b = raiz / sessions.slug_da_pasta(self.store.hub(self.h2)["pasta"])
        for sid in ("n0", "n1", "n2", "n3", "n4", "n5"):
            escrever_jsonl(dir_b / f"{sid}.jsonl", [u("do outro projeto")])
        (dir_b / "x").mkdir()
        dir_a.mkdir(parents=True, exist_ok=True)
        os.link(dir_b / "n4.jsonl", dir_a / "n4.jsonl")
        b = str(dir_b)
        formas = {"n0": rf"{b}\n0.jsonl", "n1": rf"{b}\.\n1.jsonl", "n2": rf"{b}\x\..\n2.jsonl", "n3": rf"{b}.\n3.jsonl", "n4": rf"{dir_a}\n4.jsonl"}
        if not WINDOWS:  # "pasta." é outra pasta fora do Windows; as outras formas valem com a barra de lá
            formas = {k: v.replace("\\", "/") for k, v in formas.items() if k != "n3"}
        for sid, caminho in formas.items():
            self.evento("Stop", sid, transcript_path=caminho)
            self.assertIsNone(self.store.sessao(sid)["transcript_path"], caminho)
        if sys.platform == "win32":  # a pasta de conversas desta aba trocada por um atalho para a do outro
            (dir_a / "n4.jsonl").unlink()
            dir_a.rmdir()
            subprocess.run(["cmd", "/c", "mklink", "/J", str(dir_a), b], check=True, capture_output=True)
            self.evento("Stop", "n5", transcript_path=str(dir_a / "n5.jsonl"))
            self.assertIsNone(self.store.sessao("n5")["transcript_path"])
            dir_a.rmdir()
        self.assertEqual([p.name for p in config.espelhos_dir().rglob("n*.jsonl")], [])
        # a própria pasta vale; e a de fora também, se o SessionStart (que não vem por HTTP) já registrou o mesmo arquivo
        escrever_jsonl(dir_a / "minha.jsonl", [u("oi")])
        self.evento("Stop", "minha", transcript_path=str(dir_a / "minha.jsonl"))
        self.hook(self.tid, "SessionStart", "n0", source="startup", transcript_path=formas["n0"])
        self.evento("Stop", "n0", transcript_path=formas["n0"])
        self.assertEqual({p.name for p in config.espelhos_dir().rglob("*.jsonl")}, {"minha.jsonl", "n0.jsonl"})

    def test_nome_alternativo_do_campo_nao_pula_a_conferencia(self):
        dir_b = config.claude_projects_dir() / sessions.slug_da_pasta(self.store.hub(self.h2)["pasta"])
        for sid in ("alt1", "alt2", self.sid):
            escrever_jsonl(dir_b / f"{sid}.jsonl", [u("do outro projeto")])
        self.evento("Stop", "alt1", transcriptPath=str(dir_b / "alt1.jsonl"))
        self.evento("Stop", "alt2", transcript_path=str(dir_b / "alt2.jsonl"), transcriptPath=str(dir_b / "alt2.jsonl"))
        self.evento("UserPromptSubmit", self.sid, prompt="oi")
        self.cli.delete(f"/api/terminais/{self.tid}")
        self.evento("Stop", self.sid, transcriptPath=str(dir_b / f"{self.sid}.jsonl"))
        for sid in ("alt1", "alt2", self.sid):
            self.assertEqual(self.cli.get(f"/api/sessoes/{sid}/conversa").status_code, 404, sid)
        self.assertEqual(list(config.espelhos_dir().rglob("*.jsonl")), [])
        self.assertEqual(hook.normalizar_evento({"transcriptPath": "x", "sessionId": "s"}), {"transcript_path": "x", "session_id": "s"})

    def test_arquivo_trocado_depois_de_aceito_nao_e_lido_nem_copiado(self):
        raiz = config.claude_projects_dir()
        dir_a = raiz / sessions.slug_da_pasta(self.store.hub(self.hid)["pasta"])
        dir_b = raiz / sessions.slug_da_pasta(self.store.hub(self.h2)["pasta"])
        dir_a.mkdir(parents=True, exist_ok=True)
        for sid in ("depois", "esperado", "pasta"):
            escrever_jsonl(dir_b / f"{sid}.jsonl", [u("do outro projeto")])
        le = lambda sid: self.cli.get(f"/api/sessoes/{sid}/conversa").status_code
        # aceito sem o arquivo existir, ligado depois; e o que o evento recusou, achado pelo caminho esperado
        self.evento("UserPromptSubmit", "depois", prompt="oi", transcript_path=str(dir_a / "depois.jsonl"))
        self.assertIsNotNone(self.store.sessao("depois")["transcript_path"])
        os.link(dir_b / "depois.jsonl", dir_a / "depois.jsonl")
        os.link(dir_b / "esperado.jsonl", dir_a / "esperado.jsonl")
        self.evento("Stop", "depois", transcript_path=str(dir_a / "depois.jsonl"))
        self.evento("Stop", "esperado", transcript_path=str(dir_a / "esperado.jsonl"))
        self.assertEqual((le("depois"), le("esperado")), (404, 404))
        # conversa boa continua sendo lida
        escrever_jsonl(dir_a / "boa.jsonl", [u("minha")])
        self.evento("Stop", "boa", transcript_path=str(dir_a / "boa.jsonl"))
        self.assertEqual(le("boa"), 200)
        if sys.platform == "win32":  # a pasta vira atalho para a do outro projeto depois de aceita
            escrever_jsonl(dir_a / "pasta.jsonl", [u("minha")])
            self.evento("UserPromptSubmit", "pasta", prompt="oi", transcript_path=str(dir_a / "pasta.jsonl"))
            for p in dir_a.iterdir():
                p.unlink()
            dir_a.rmdir()
            subprocess.run(["cmd", "/c", "mklink", "/J", str(dir_a), str(dir_b)], check=True, capture_output=True)
            self.addCleanup(lambda: dir_a.is_junction() and dir_a.rmdir())
            self.evento("Stop", "pasta", transcript_path=str(dir_a / "pasta.jsonl"))
            self.assertEqual(le("pasta"), 404)
        self.assertEqual([p.name for p in config.espelhos_dir().rglob("*.jsonl")], ["boa.jsonl"])

    @unittest.skipUnless(sys.platform == "win32", "junção do Windows")
    def test_atalho_para_dentro_das_conversas_de_outro_projeto(self):
        raiz = config.claude_projects_dir()
        dir_a = raiz / sessions.slug_da_pasta(self.store.hub(self.hid)["pasta"])
        fundo = raiz / sessions.slug_da_pasta(self.store.hub(self.h2)["pasta"]) / "conv-b" / "subagents"
        escrever_jsonl(fundo / "sub1.jsonl", [u("subagente do outro projeto")])
        subprocess.run(["cmd", "/c", "mklink", "/J", str(dir_a), str(fundo)], check=True, capture_output=True)
        self.addCleanup(lambda: dir_a.is_junction() and dir_a.rmdir())
        self.evento("Stop", "sub1", transcript_path=str(dir_a / "sub1.jsonl"))
        self.assertEqual(self.cli.get("/api/sessoes/sub1/conversa").status_code, 404)
        self.assertEqual(list(config.espelhos_dir().rglob("*.jsonl")), [])

    def test_link_no_proprio_arquivo_nao_e_lido(self):
        arq = config.claude_projects_dir() / sessions.slug_da_pasta(self.store.hub(self.hid)["pasta"]) / "ligada.jsonl"
        escrever_jsonl(arq, [u("oi")])
        self.assertFalse(sessions.arquivo_alheio(self.store, arq, self.hid))
        with mock.patch.object(sessions.os.path, "islink", return_value=True):  # criar symlink pede privilégio no Windows
            self.assertTrue(sessions.arquivo_alheio(self.store, arq, self.hid))

    @unittest.skipUnless(sys.platform == "win32", "junção do Windows")
    def test_pasta_de_conversas_ligada_pela_pessoa_continua_valendo(self):
        dir_a = config.claude_projects_dir() / sessions.slug_da_pasta(self.store.hub(self.hid)["pasta"])
        antiga = config.claude_projects_dir() / "C--projeto-que-mudou-de-lugar"
        escrever_jsonl(antiga / "minha.jsonl", [u("oi")])
        subprocess.run(["cmd", "/c", "mklink", "/J", str(dir_a), str(antiga)], check=True, capture_output=True)
        self.addCleanup(lambda: dir_a.is_junction() and dir_a.rmdir())
        self.hook(self.tid, "SessionStart", "minha", source="startup", transcript_path=str(dir_a / "minha.jsonl"))
        self.evento("Stop", "minha", transcript_path=str(dir_a / "minha.jsonl"))
        self.assertEqual(self.cli.get("/api/sessoes/minha/conversa").status_code, 200)
        self.assertEqual([p.name for p in config.espelhos_dir().rglob("*.jsonl")], ["minha.jsonl"])

    def test_aba_fechada_so_fala_da_propria_conversa(self):
        self.evento("UserPromptSubmit", self.sid, prompt="oi")
        self.app.state.terminais.terminais.pop(self.tid)
        self.evento("Notification", self.sid, notification_type="permission_prompt")  # segue em segundo plano
        self.evento("Stop", "nunca-vista")
        self.evento("SessionStart", self.sid, source="fork")
        self.assertEqual((self.tipos(self.sid), self.tipos("nunca-vista")), (["UserPromptSubmit", "Notification"], []))
        self.app.state.terminais.obter(self.vizinha).lancamento.session_id = self.sid  # reaberta em outra aba
        self.evento("UserPromptSubmit", self.sid, prompt="de novo")
        self.evento("SessionEnd", self.sid)
        self.assertEqual(self.tipos(self.sid), ["UserPromptSubmit", "Notification", "SessionEnd"])

    def test_evento_enorme_e_ignorado(self):
        r = self.cli.post("/api/hook", content=b'{"session_id":"g","hook_event_name":"Stop","x":"' + b"a" * HOOK_MAX_BYTES + b'"}')
        self.assertEqual((r.status_code, r.json(), self.tipos("g")), (200, {}, []))

    def test_aba_sem_projeto_nao_le_as_conversas_soltas(self):
        self.store.registrar_sessao("solta", None)
        self.app.state.terminais.obter(self.tid).hub_id = None
        cab = {TOKEN_HEADER: chaves.da_aba(TOKEN, self.tid), "X-CO-Tid": self.tid}
        self.assertEqual(self.cli.get("/api/torre/eu/conversa", params={"conversa": "solta"}, headers=cab).status_code, 404)
        self.assertEqual(self.cli.get("/api/torre/eu/buscar", params={"q": "oi"}, headers=cab).json(), {"resultados": []})

    def test_websocket_so_pelo_endereco_local(self):
        self.app.state.porta = 8123
        with self.cli.websocket_connect(f"/ws/eventos?token={TOKEN}", headers={"host": "127.0.0.1:8123"}):
            pass
        with self.assertRaises(WebSocketDisconnect):
            with self.cli.websocket_connect(f"/ws/eventos?token={TOKEN}", headers={"host": "site.example:8123", "origin": "http://site.example:8123"}):
                pass


@unittest.skipUnless(sys.platform == "win32", "permissões do Windows")
class PastaPrivadaTests(TesteIsolado):
    ABERTAS = ("S-1-1-0", "S-1-5-11", "S-1-5-32-545")  # Todos, Usuários autenticados, Usuários

    def sids(self, p: Path) -> str:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            # sem Get-Acl: aberto de dentro do PowerShell 7, o 5.1 herda o PSModulePath dele e não acha o módulo
                            "(New-Object Security.AccessControl.FileSecurity($env:P, 'Access')).GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]) | % { $_.IdentityReference.Value }"],
                           env={**__import__("os").environ, "P": str(p)}, capture_output=True, text=True, timeout=60, check=True)
        return r.stdout.split()

    def test_fecha_a_pasta_e_o_que_ja_estava_dentro(self):
        p = self.tmp / "anexos ção"
        (p / "sub").mkdir(parents=True)
        arq = p / "sub" / "x.txt"
        arq.write_text("a", encoding="utf-8")
        subprocess.run(["icacls", str(p), "/grant", "*S-1-5-11:(OI)(CI)M"], capture_output=True, check=True, timeout=60)
        self.assertIn("S-1-5-11", self.sids(arq))
        for _ in range(2):  # a segunda só confere
            self.assertTrue(privado.tornar_privada(p))
        for alvo in (p, arq):
            achados = self.sids(alvo)
            self.assertFalse(set(achados) & set(self.ABERTAS), alvo)
        arq.write_text("ainda é meu", encoding="utf-8")
        (p / "novo.txt").write_text("b", encoding="utf-8")
        self.assertFalse(set(self.sids(p / "novo.txt")) & set(self.ABERTAS))

    def test_pasta_que_ja_existia_fecha_na_abertura_do_app(self):
        unidade = self.tmp / "disco"
        p = unidade / config.NOME_PRODUTO / "anexos"
        with mock.patch.dict("os.environ", {"SystemDrive": str(unidade)}):
            os.environ.pop(anexos.ENV_PASTA, None)
            self.assertFalse(anexos.fechar_existente())
            self.assertFalse(p.exists(), "não cria a pasta")
            p.mkdir(parents=True)
            (p / "antigo.txt").write_text("a", encoding="utf-8")
            subprocess.run(["icacls", str(p), "/grant", "*S-1-5-11:(OI)(CI)M", "*S-1-5-32-545:(OI)(CI)RX"], capture_output=True, check=True, timeout=60)
            os.environ[anexos.ENV_PASTA] = str(p)
            self.assertFalse(anexos.fechar_existente(), "pasta escolhida pela pessoa: as permissões são dela")
            os.environ.pop(anexos.ENV_PASTA)
            self.assertIn("S-1-5-11", self.sids(p / "antigo.txt"))
            self.assertTrue(anexos.fechar_existente())
            for alvo in (p, p / "antigo.txt"):
                self.assertFalse(set(self.sids(alvo)) & set(self.ABERTAS), alvo)
            self.assertEqual((p / "antigo.txt").read_text(encoding="utf-8"), "a")
        abertura = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
        self.assertIn("target=anexos.fechar_existente", abertura)

    def test_pasta_de_outro_dono_ou_que_nao_existe(self):
        self.assertFalse(privado.tornar_privada(self.tmp / "nada"))
        with mock.patch.object(privado, "_ler", return_value=("S-1-5-21-1-2-3-1009", "D:P")):
            self.assertFalse(privado.tornar_privada(self.tmp))

    def test_sem_como_fechar_os_anexos_vao_para_a_pasta_de_dados(self):
        unidade = self.tmp / "disco"
        with mock.patch.dict("os.environ", {"SystemDrive": str(unidade)}):
            __import__("os").environ.pop(anexos.ENV_PASTA, None)
            with mock.patch.object(privado, "tornar_privada", return_value=False):
                self.assertEqual(anexos.pasta_base(), config.data_dir() / "anexos")
            certa = unidade / config.NOME_PRODUTO
            self.assertEqual(anexos.pasta_base(), certa / "anexos")
            # outra conta renomeia a pasta de cima e põe um atalho dela no lugar: percebido no uso seguinte
            certa.rename(self.tmp / "guardada")
            alheia = self.tmp / "alheia"
            alheia.mkdir()
            subprocess.run(["cmd", "/c", "mklink", "/J", str(certa), str(alheia)], check=True, capture_output=True)
            self.assertEqual(anexos.pasta_base(), config.data_dir() / "anexos")
            certa.rmdir()
            (certa / "anexos").mkdir(parents=True)
            ler = privado._ler
            for alvo in (certa, certa / "anexos"):
                de_outro = lambda ct, a, k, p, alvo=alvo: ("S-1-5-21-1-2-3-1009", "D:") if Path(p) == alvo else ler(ct, a, k, p)
                with mock.patch.object(privado, "_ler", side_effect=de_outro):
                    self.assertEqual(anexos.pasta_base(), config.data_dir() / "anexos", alvo.name)
            self.assertEqual(anexos.pasta_base(), certa / "anexos")


if __name__ == "__main__":
    unittest.main()
