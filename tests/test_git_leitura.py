"""Conferir com o git (Bordo): só leitura, sob demanda, sem injeção nem path traversal."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tests.base import TesteIsolado, WINDOWS
from tests.fakes import TesteApi, escrever_jsonl, u

from co import bordo, git_leitura, sessions

TEM_GIT = shutil.which("git") is not None


def _git(pasta: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=Teste", "-c", "user.email=t@e.st", "-c", "commit.gpgsign=false", *args],
                          cwd=pasta, capture_output=True, text=True, check=True).stdout


def _isolar_git(tmp: Path) -> None:
    """Nada da config global/do sistema do usuário (gpgsign, hooks, fsmonitor) entra nos testes."""
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
    os.environ["GIT_CEILING_DIRECTORIES"] = str(tmp)


def _repo(pasta: Path) -> None:
    _git(pasta, "init", "-q", "-b", "main")
    (pasta / "a.py").write_text("um\ndois\n", encoding="utf-8")
    (pasta / "b.py").write_text("b\n", encoding="utf-8")
    (pasta / "c.py").write_text("c\n", encoding="utf-8")
    _git(pasta, "add", ".")
    with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z"}):
        _git(pasta, "commit", "-q", "-m", "inicial")  # bem antes de qualquer conversa


@unittest.skipUnless(TEM_GIT, "git ausente")
class LeituraTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        _isolar_git(self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _repo(self.repo)

    def test_pasta_sem_git_e_git_ausente(self):
        solta = self.tmp / "solta"
        solta.mkdir()
        with self.assertRaises(git_leitura.ErroGit) as cm:
            git_leitura.conferir(str(solta))
        self.assertEqual(cm.exception.motivo, "nao_repo")
        with self.assertRaises(git_leitura.ErroGit) as cm:
            git_leitura.conferir(str(self.tmp / "nao-existe"))
        self.assertEqual(cm.exception.motivo, "sem_pasta")
        with mock.patch("co.git_leitura.shutil.which", return_value=None), self.assertRaises(git_leitura.ErroGit) as cm:
            git_leitura.conferir(str(self.repo))
        self.assertEqual(cm.exception.motivo, "sem_git")

    def test_cruza_com_os_arquivos_tocados(self):
        inicio = datetime.now(timezone.utc) - timedelta(minutes=5)
        (self.repo / "a.py").write_text("um\nDOIS\ntres\n", encoding="utf-8")  # o agente tocou
        (self.repo / "b.py").write_text("b mudado por um comando\n", encoding="utf-8")  # mudou sem o agente
        novo = self.repo / "pasta nova" / "ação.py"
        novo.parent.mkdir()
        novo.write_text("x\n", encoding="utf-8")  # criado pelo agente (não rastreado)
        (self.repo / "c.py").write_text("c2\n", encoding="utf-8")
        _git(self.repo, "commit", "-q", "-m", "c pelo agente", "--", "c.py")  # tocado e já commitado (desfeito do status)
        tocados = [str(self.repo / "a.py"), str(novo), str(self.repo / "c.py"), str(self.tmp / "fora.txt")]
        r = git_leitura.conferir(str(self.repo), tocados, sessao_desde=inicio,
                                 turno_desde=datetime.now(timezone.utc) + timedelta(hours=1))
        self.assertTrue(r["ok"])
        self.assertEqual(r["branch"], "main")
        por = {m["caminho"]: m for m in r["mudados"]}
        self.assertEqual(set(por), {"a.py", "b.py", "pasta nova/ação.py"}, "acentos e espaços, sem aspas")
        self.assertTrue(por["a.py"]["tocado"])
        self.assertFalse(por["b.py"]["tocado"], "mudou fora dos Arquivos tocados")
        self.assertEqual((por["a.py"]["status"], por["a.py"]["adicionadas"], por["a.py"]["removidas"]), ("M", 2, 1))
        self.assertEqual(por["pasta nova/ação.py"]["status"], "??")
        self.assertTrue(por["pasta nova/ação.py"]["tocado"])
        self.assertEqual(por["a.py"]["quando"], "sessao", "mtime depois do início, antes do turno")
        self.assertEqual([m["caminho"] for m in r["mudados"]][:2], ["a.py", "pasta nova/ação.py"], "tocados primeiro")
        self.assertEqual(r["tocados_limpos"], [{"caminho": "c.py", "commitado": True, "existe": True}])
        self.assertEqual(r["tocados_fora"], 1)
        self.assertEqual([c["assunto"] for c in r["commits"]], ["c pelo agente"], "só os commits desde o início da conversa")

    def test_nao_regrava_o_indice(self):
        indice = self.repo / ".git" / "index"
        antes = indice.read_bytes()
        time.sleep(1.1)
        os.utime(self.repo / "a.py")  # stat mudou: um `git status` comum regravaria o índice
        git_leitura.conferir(str(self.repo))
        git_leitura.diff_arquivo(str(self.repo), "a.py")
        self.assertEqual(indice.read_bytes(), antes)
        self.assertFalse((self.repo / ".git" / "index.lock").exists())

    def test_fsmonitor_da_config_do_repo_nao_roda(self):
        marca = self.tmp / "PWNED"
        script = self.tmp / "fsmon.sh"
        script.write_text(f"#!/bin/sh\necho x > '{marca.as_posix()}'\n", encoding="utf-8", newline="\n")
        _git(self.repo, "config", "core.fsmonitor", script.as_posix())
        _git(self.repo, "config", "diff.external", script.as_posix())
        subprocess.run(["git", "status"], cwd=self.repo, capture_output=True)
        if not marca.exists():
            self.skipTest("este git não executou o fsmonitor nem sem a proteção")
        marca.unlink()
        (self.repo / "a.py").write_text("mudou\n", encoding="utf-8")
        (self.repo / "novo.py").write_text("novo\n", encoding="utf-8")
        git_leitura.conferir(str(self.repo))
        git_leitura.diff_arquivo(str(self.repo), "a.py")
        git_leitura.diff_arquivo(str(self.repo), "novo.py")  # --no-index também
        self.assertFalse(marca.exists(), "core.fsmonitor/diff.external do repositório não podem executar")

    def test_caminho_seguro(self):
        r = str(self.repo)
        for ruim in ["", "../fora.txt", "a/../../x", str(self.repo / "a.py"), "C:x", "/etc/passwd", "\\\\srv\\x",
                     "--output=x", "-p", ":(top)a.py", ".git/config", ".GIT/HEAD", ".", "a\0b", "x" * 2000]:
            with self.assertRaises(git_leitura.ErroGit, msg=ruim):
                git_leitura.caminho_seguro(r, ruim)
        self.assertEqual(git_leitura.caminho_seguro(r, "pasta\\sub/./x.py"), "pasta/sub/x.py")

    def test_caminho_seguro_resolve_antes_de_validar(self):
        """GIT~1 (nome curto 8.3), ponto ou espaço no fim e ADS abrem .git/config no Windows: valida o caminho real."""
        _git(self.repo, "config", "remote.origin.url", "https://usuario:TOKENFALSO@example.invalid/x.git")
        sub = self.repo / "sub"
        sub.mkdir()
        _git(sub, "init", "-q")
        r = str(self.repo)
        ruins = [".git./config", ".git /config", ".git:x/config", "a.py:fluxo", "sub/.git/config"] if WINDOWS else [".git/config", "sub/.git/config"]
        if os.path.exists(os.path.join(r, "GIT~1")):  # só existe com nomes 8.3 ligados no volume
            ruins += ["GIT~1/config", "GIT~1/HEAD", "git~1/config"]
        if os.path.exists(os.path.join(r, "sub", "GIT~1")):
            ruins.append("sub/GIT~1/config")
        for ruim in ruins:
            with self.assertRaises(git_leitura.ErroGit, msg=ruim) as cm:
                git_leitura.diff_arquivo(r, ruim)
            self.assertEqual(cm.exception.motivo, "caminho_invalido", ruim)
        for talvez in ["GIT~1/config", "sub/GIT~1/config"]:  # sem 8.3 no volume: aceito, mas nada vaza
            try:
                d = git_leitura.diff_arquivo(r, talvez)
            except git_leitura.ErroGit:
                continue
            self.assertNotIn("TOKENFALSO", d["diff"], talvez)
        self.assertEqual(git_leitura.caminho_seguro(r, "a.py"), "a.py")

    def test_diff_de_pasta_e_repositorio_aninhado(self):
        aninhado = self.repo / "aninhado"
        aninhado.mkdir()
        _git(aninhado, "init", "-q")
        (aninhado / "x.txt").write_text("x\n", encoding="utf-8")
        r = git_leitura.conferir(str(self.repo))
        item = next(m for m in r["mudados"] if m["caminho"].rstrip("/") == "aninhado")
        self.assertTrue(item["dir"])
        d = git_leitura.diff_arquivo(str(self.repo), "aninhado/")
        self.assertEqual((d["ok"], d["motivo"]), (False, "diretorio"))
        (self.repo / "a.py").write_text("um\n", encoding="utf-8")
        self.assertFalse(next(m for m in git_leitura.conferir(str(self.repo))["mudados"] if m["caminho"] == "a.py")["dir"])

    def test_prazo_total_do_diff(self):
        (self.repo / "a.py").write_text("um\nTROCADO\n", encoding="utf-8")
        with mock.patch.object(git_leitura, "TIMEOUT_TOTAL_S", -1), self.assertRaises(git_leitura.ErroGit) as cm:
            git_leitura.diff_arquivo(str(self.repo), "a.py")
        self.assertEqual(cm.exception.motivo, "tempo")
        self.assertIn("+TROCADO", git_leitura.diff_arquivo(str(self.repo), "a.py")["diff"])

    def test_diff_rastreado_novo_e_cortado(self):
        (self.repo / "a.py").write_text("um\nTROCADO\n", encoding="utf-8")
        d = git_leitura.diff_arquivo(str(self.repo), "a.py")
        self.assertIn("+TROCADO", d["diff"])
        self.assertIn("-dois", d["diff"])
        self.assertFalse(d["novo"])
        (self.repo / "novo.txt").write_text("linha nova\n", encoding="utf-8")
        d = git_leitura.diff_arquivo(str(self.repo), "novo.txt")
        self.assertTrue(d["novo"])
        self.assertIn("+linha nova", d["diff"])
        (self.repo / "grande.txt").write_text("y" * 50_000 + "\n", encoding="utf-8")
        with mock.patch.object(git_leitura, "MAX_DIFF", 1000):
            d = git_leitura.diff_arquivo(str(self.repo), "grande.txt")
        self.assertTrue(d["cortado"])
        self.assertLessEqual(len(d["diff"].encode()), 1000)

    def test_repositorio_sem_commits(self):
        vazio = self.tmp / "vazio"
        vazio.mkdir()
        _git(vazio, "init", "-q")
        (vazio / "x.py").write_text("x\n", encoding="utf-8")
        r = git_leitura.conferir(str(vazio), [str(vazio / "x.py")], sessao_desde=datetime.now(timezone.utc))
        self.assertTrue(r["sem_commits"])
        self.assertEqual([(m["caminho"], m["status"], m["tocado"]) for m in r["mudados"]], [("x.py", "??", True)])
        self.assertIn("+x", git_leitura.diff_arquivo(str(vazio), "x.py")["diff"])

    def test_timeout(self):
        class Lento:
            def __init__(self, *a, **k):
                self.stdout = self.stderr = open(os.devnull, "rb")
                self.mortos = 0

            def wait(self, timeout=None):
                if timeout is not None:
                    raise subprocess.TimeoutExpired("git", timeout)
                return -9

            def kill(self):
                self.mortos += 1

        mortos = []
        with mock.patch("co.git_leitura.subprocess.Popen", Lento), \
                mock.patch("co.git_leitura._matar_arvore", side_effect=lambda p, _g: mortos.append(p)), \
                self.assertRaises(git_leitura.ErroGit) as cm:
            git_leitura.conferir(str(self.repo))
        self.assertEqual(cm.exception.motivo, "tempo")
        self.assertEqual(len(mortos), 1, "o lançador Git/cmd/git.exe e o git de verdade morrem juntos")

    def test_prazo_total_da_conferencia(self):
        with mock.patch.object(git_leitura, "TIMEOUT_TOTAL_S", -1), self.assertRaises(git_leitura.ErroGit) as cm:
            git_leitura.conferir(str(self.repo))
        self.assertEqual(cm.exception.motivo, "tempo")
        self.assertTrue(git_leitura.conferir(str(self.repo))["ok"], "o prazo é por conferência, não fica preso na thread")

    def test_saida_grande_mata_a_arvore_e_corta(self):
        (self.repo / "grande.txt").write_text("z\n" * 300_000, encoding="utf-8")
        inicio = time.monotonic()
        d = git_leitura.diff_arquivo(str(self.repo), "grande.txt")
        self.assertTrue(d["cortado"])
        self.assertLess(time.monotonic() - inicio, 8, "cortar não pode esperar o git terminar de escrever")

    def test_sem_commits_nao_mostra_arquivo_ignorado(self):
        vazio = self.tmp / "vazio2"
        vazio.mkdir()
        _git(vazio, "init", "-q")
        (vazio / ".gitignore").write_text("segredo.env\n", encoding="utf-8")
        (vazio / "segredo.env").write_text("TOKEN=x\n", encoding="utf-8")
        self.assertEqual(git_leitura.diff_arquivo(str(vazio), "segredo.env")["diff"], "")

    def test_instante_rejeita_lixo(self):
        self.assertIsNone(git_leitura.instante("--all"))
        self.assertIsNone(git_leitura.instante(None))
        self.assertEqual(git_leitura.instante("2026-09-29T10:00:00Z").isoformat(), "2026-09-29T10:00:00+00:00")


@unittest.skipUnless(TEM_GIT, "git ausente")
class RotaGitTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        _isolar_git(self.tmp)
        bordo.esquecer_memoria()
        self.app.state.bordo_limiar_frio = None

    def test_pasta_sem_git_responde_motivo(self):
        tid = self.abrir()["tid"]
        d = self.cli.get(f"/api/terminais/{tid}/git").json()
        self.assertEqual((d["ok"], d["motivo"]), (False, "nao_repo"))

    def test_conferir_cruza_com_o_transcript(self):
        _repo(self.pasta_hub)
        (self.pasta_hub / "a.py").write_text("mudou\n", encoding="utf-8")
        (self.pasta_hub / "b.py").write_text("mudou por Bash\n", encoding="utf-8")
        tid = self.abrir()["tid"]
        sid = "sess-git"
        transcript = sessions.transcript_esperado(str(self.pasta_hub), sid)
        agora = datetime.now(timezone.utc) - timedelta(minutes=1)
        escrever_jsonl(transcript, [
            u("mexa no a", ts=agora.isoformat()),
            {"type": "assistant", "timestamp": agora.isoformat(), "message": {"content": [
                {"type": "tool_use", "id": "e1", "name": "Edit", "input": {"file_path": str(self.pasta_hub / "a.py")}}]}},
            {"type": "user", "timestamp": agora.isoformat(), "message": {"content": [{"type": "tool_result", "tool_use_id": "e1"}]}},
        ])
        self.hook(tid, "SessionStart", sid, source="startup", transcript_path=str(transcript))
        d = self.cli.get(f"/api/terminais/{tid}/git").json()
        self.assertTrue(d["ok"], d)
        self.assertTrue(d["cruzado"])
        self.assertEqual({m["caminho"]: m["tocado"] for m in d["mudados"]}, {"a.py": True, "b.py": False})
        r = self.cli.get(f"/api/terminais/{tid}/git/diff", params={"caminho": "a.py"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("+mudou", r.json()["diff"])

    def test_diff_recusa_caminho_perigoso_sem_criar_nada(self):
        _repo(self.pasta_hub)
        tid = self.abrir()["tid"]
        for ruim in ["--output=saida.txt", "../fora", str(self.pasta_hub / "a.py"), ":(top)a.py", ".git/config",
                     *([".git./config", ".git /config"] if WINDOWS else [])] + (["GIT~1/config"] if (self.pasta_hub / "GIT~1").exists() else []):
            r = self.cli.get(f"/api/terminais/{tid}/git/diff", params={"caminho": ruim})
            self.assertEqual(r.status_code, 400, ruim)
        self.assertFalse((self.pasta_hub / "saida.txt").exists())

    def test_aba_terminal_simples_e_erros(self):
        _repo(self.pasta_hub)
        shell = self.abrir(modo="shell")["tid"]
        d = self.cli.get(f"/api/terminais/{shell}/git").json()
        self.assertTrue(d["ok"])
        self.assertFalse(d["cruzado"])
        self.assertEqual(self.cli.get("/api/terminais/nao-existe/git").status_code, 404)
        self.assertEqual(self.cli.get("/api/terminais/nao-existe/git/diff?caminho=a.py").status_code, 404)
        self.assertEqual(TestClient(self.app).get(f"/api/terminais/{shell}/git").status_code, 401)

    def test_conversa_ilegivel_nao_finge_cruzamento(self):
        _repo(self.pasta_hub)
        (self.pasta_hub / "a.py").write_text("mudou\n", encoding="utf-8")
        tid = self.abrir()["tid"]
        sid = "sess-ilegivel"
        transcript = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_jsonl(transcript, [u("um")])
        self.hook(tid, "SessionStart", sid, source="startup", transcript_path=str(transcript))
        with mock.patch("co.bordo.ler", return_value=None):
            d = self.cli.get(f"/api/terminais/{tid}/git").json()
        self.assertTrue(d["ok"])
        self.assertFalse(d["cruzado"], "sem o passe do Bordo, tudo viraria 'mudou por fora'")

    def test_bordo_nao_roda_git(self):
        tid = self.abrir()["tid"]
        with mock.patch("co.git_leitura.rodar", side_effect=AssertionError("git no ciclo do Bordo")):
            self.assertEqual(self.cli.get(f"/api/terminais/{tid}/bordo").status_code, 200)
            self.assertEqual(self.cli.get("/api/terminais").status_code, 200)
