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

from co import bordo, compositor, git_leitura, sessions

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

    def test_situacoes_do_status(self):
        """O HEAD, o ramo e cada arquivo saem de um `status` só: conferidos contra o que o git responde em separado."""
        com_espaco = self.repo / "com espaço" / "ação 1.py"
        com_espaco.parent.mkdir()
        com_espaco.write_text("x\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-q", "-m", "dois")
        r = git_leitura.conferir(str(self.repo))
        self.assertEqual((r["mudados"], r["submodulos"], r["branch"], r["head"]), ([], False, "main", _git(self.repo, "rev-parse", "HEAD")[:8]))
        com_espaco.write_text("y\n", encoding="utf-8")
        (self.repo / "b.py").unlink()
        (self.repo / "a.py").write_text("um\n", encoding="utf-8")
        _git(self.repo, "add", "a.py")
        _git(self.repo, "mv", "c.py", "d.py")
        (self.repo / "novo 2.py").write_text("n\n", encoding="utf-8")
        _git(self.repo, "checkout", "-q", "--detach")
        r = git_leitura.conferir(str(self.repo))
        self.assertEqual({m["caminho"]: (m["status"], m["staged"], m["adicionadas"], m["removidas"]) for m in r["mudados"]}, {
            "com espaço/ação 1.py": ("M", False, 1, 1), "b.py": ("D", False, 0, 1), "a.py": ("M", True, 0, 1),
            "c.py": ("D", True, 0, 1), "d.py": ("A", True, 1, 0), "novo 2.py": ("??", False, None, None)})
        self.assertIsNone(r["branch"])
        self.assertIn("+y", git_leitura.diff_arquivo(str(self.repo), "com espaço/ação 1.py")["diff"])

    def test_conflito(self):
        _git(self.repo, "checkout", "-q", "-b", "outro/ramo")
        (self.repo / "a.py").write_text("deles\n", encoding="utf-8")
        _git(self.repo, "commit", "-qam", "deles")
        _git(self.repo, "checkout", "-q", "main")
        (self.repo / "a.py").write_text("nosso\n", encoding="utf-8")
        _git(self.repo, "commit", "-qam", "nosso")
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@e.st", "merge", "-q", "outro/ramo"], cwd=self.repo, capture_output=True)
        self.assertEqual([(m["caminho"], m["status"]) for m in git_leitura.conferir(str(self.repo))["mudados"]], [("a.py", "U")])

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

    def test_arquivo_chamado_head(self):
        (self.repo / "HEAD").write_text("x\n", encoding="utf-8")
        _git(self.repo, "add", "HEAD")
        _git(self.repo, "commit", "-q", "-m", "com HEAD")
        (self.repo / "HEAD").write_text("x\ny\n", encoding="utf-8")
        r = git_leitura.conferir(str(self.repo), sessao_desde=git_leitura.instante("2020-01-01T00:00:00Z"))
        self.assertEqual([(m["caminho"], m["adicionadas"], m["removidas"]) for m in r["mudados"]], [("HEAD", 1, 0)])
        self.assertEqual(r["commits"][0]["assunto"], "com HEAD")
        self.assertIn("+y", git_leitura.diff_arquivo(str(self.repo), "HEAD")["diff"])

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
class ProgramasConfiguradosTests(TesteIsolado):
    """A leitura usa os filtros que a pessoa configurou no git dela, e nenhum programa definido na config da pasta.
    Cada "programa" daqui só acrescenta uma linha num arquivo de marca."""

    def setUp(self) -> None:
        super().setUp()
        _isolar_git(self.tmp)
        self.conf_pessoa = self.tmp / "gitconfig"
        self.conf_pessoa.write_text("[user]\n\tname = Teste\n\temail = t@e.st\n", encoding="utf-8")
        os.environ["GIT_CONFIG_GLOBAL"] = str(self.conf_pessoa)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "a.py").write_text("um\n", encoding="utf-8", newline="\n")

    def programa(self, nome: str, corpo: str = "cat") -> tuple[str, Path]:
        marca, script = self.tmp / f"marca-{nome}", self.tmp / f"{nome}.sh"
        script.write_text(f"#!/bin/sh\necho x >> '{marca.as_posix()}'\n{corpo}\n", encoding="utf-8", newline="\n")
        script.chmod(0o755)
        return f"sh '{script.as_posix()}'", marca

    def commit(self, pasta: Path | None = None) -> None:
        _git(pasta or self.repo, "add", ".")
        _git(pasta or self.repo, "commit", "-q", "-m", "inicial")

    def tocar(self, pasta: Path | None = None) -> None:
        """Mesmo tamanho e mesmo conteúdo, hora diferente: o git precisa comparar o conteúdo."""
        t = time.time() + 5
        os.utime((pasta or self.repo) / "a.py", (t, t))

    def ler_tudo(self) -> dict:
        ontem = datetime.now(timezone.utc) - timedelta(days=1)
        r = git_leitura.conferir(str(self.repo), sessao_desde=ontem)
        git_leitura.diff_arquivo(str(self.repo), "a.py")
        return r

    def referencia(self, marca: Path, *args: str) -> None:
        """O git puro roda o programa? Sem isso o teste não provaria nada."""
        subprocess.run(["git", *args], cwd=self.repo, capture_output=True)
        if not marca.exists():
            self.skipTest("este git não iniciou o programa nem na leitura comum")
        marca.unlink()

    def test_filtro_so_da_pasta_nao_inicia(self):
        for campo in ("clean", "process"):
            for nome in ("simples", "com=igual", "com.ponto", "ação", ""):
                with self.subTest(campo=campo, nome=nome):
                    cmd, marca = self.programa("filtro")
                    (self.repo / ".gitattributes").write_text("", encoding="utf-8")
                    _git(self.repo, "add", ".")
                    _git(self.repo, "commit", "-q", "--allow-empty", "-m", "x")
                    (self.repo / ".gitattributes").write_text(f"*.py filter={nome}\n", encoding="utf-8")
                    _git(self.repo, "config", f"filter.{nome}.{campo}", cmd)
                    _git(self.repo, "config", f"filter.{nome}.required", "true")
                    self.tocar()
                    self.referencia(marca, "status", "--short")
                    r = self.ler_tudo()
                    self.assertFalse(marca.exists())
                    self.assertTrue(r["sem_filtro"])
                    self.assertNotIn("a.py", [m["caminho"] for m in r["mudados"]])
                    _git(self.repo, "config", "--remove-section", f"filter.{nome}")

    def test_filtro_com_nome_que_nao_e_utf8_recusa_a_leitura(self):
        for campo in ("clean", "process"):
            for nome in (b"fa\xe7a", b"a\xed\xa0\x80b"):
                with self.subTest(campo=campo, nome=nome):
                    cmd, marca = self.programa("bytes")
                    conf = self.repo / ".git" / "config"
                    original = conf.read_bytes()
                    (self.repo / ".gitattributes").write_text("", encoding="utf-8")
                    _git(self.repo, "add", ".")
                    _git(self.repo, "commit", "-q", "--allow-empty", "-m", "x")
                    (self.repo / ".gitattributes").write_bytes(b"*.py filter=" + nome + b"\n")
                    conf.write_bytes(original + b'[filter "' + nome + b'"]\n\t' + f'{campo} = "{cmd}"\n'.encode())
                    self.tocar()
                    self.referencia(marca, "status", "--short")
                    for ler in (lambda: git_leitura.conferir(str(self.repo)), lambda: git_leitura.diff_arquivo(str(self.repo), "a.py"),
                                lambda: git_leitura.diff_absoluto(str(self.repo), str(self.repo / "a.py"))):
                        with self.assertRaises(git_leitura.ErroGit) as cm:
                            ler()
                        self.assertEqual(cm.exception.motivo, "filtro")
                    self.assertFalse(marca.exists())
                    conf.write_bytes(original)

    def test_filtro_que_o_git_nao_desligou_recusa_a_leitura(self):
        """O que vale é a resposta do git: sem a troca no ambiente (git antigo, por exemplo), nada é lido."""
        cmd, marca = self.programa("sobra")
        (self.repo / ".gitattributes").write_text("*.py filter=f\n", encoding="utf-8")
        self.commit()
        _git(self.repo, "config", "filter.f.clean", cmd)
        self.tocar()
        env = git_leitura._env
        sem = lambda: {k: v for k, v in env().items() if k != "GIT_CONFIG_COUNT"}  # noqa: E731
        with mock.patch.object(git_leitura, "_env", sem), self.assertRaises(git_leitura.ErroGit) as cm:
            self.ler_tudo()
        self.assertEqual(cm.exception.motivo, "filtro")
        self.assertFalse(marca.exists())

    def test_git_antigo_recusa_a_leitura(self):
        rodar = git_leitura.rodar
        for texto, serve in (("git version 2.30.9", False), ("git version 1.9.5.msysgit.0", False), ("outra coisa", False), ("git version 2.31.0", True),
                             ("git version 2.39.5 (Apple Git-154)", True), ("git version 3.0.0", True)):
            pedidos = []

            def falso(pasta, args, *a, **k):
                pedidos.append(args[0])
                return (texto.encode() + b"\n", False) if args == ["version"] else rodar(pasta, args, *a, **k)

            with self.subTest(texto=texto), mock.patch.object(git_leitura, "_versao_ok", set()), mock.patch.object(git_leitura, "rodar", falso):
                if serve:
                    self.assertTrue(git_leitura.conferir(str(self.repo))["ok"])
                    git_leitura.conferir(str(self.repo))
                    self.assertEqual(pedidos.count("version"), 1, "não pergunta a versão a cada leitura")
                    continue
                for ler in (lambda: git_leitura.conferir(str(self.repo)), lambda: git_leitura.diff_arquivo(str(self.repo), "a.py")):
                    with self.assertRaises(git_leitura.ErroGit) as cm:
                        ler()
                    self.assertEqual((cm.exception.motivo, cm.exception.detalhe), ("git_antigo", texto.removeprefix("git version ")))
                self.assertEqual(set(pedidos), {"rev-parse", "version"}, "nada que leia os arquivos")

    def test_filtro_da_pessoa_continua_valendo(self):
        """O caso do Git LFS: o filtro global roda, o arquivo não aparece como mudado, e a pasta não troca o comando."""
        da_pessoa, marca = self.programa("pessoa", "sed s/GRANDE/ponteiro/")
        da_pasta, outra = self.programa("pasta", "echo trocado")
        _git(self.repo, "config", "--file", str(self.conf_pessoa), "filter.grande.clean", da_pessoa)
        _git(self.repo, "config", "--file", str(self.conf_pessoa), "filter.grande.required", "true")
        (self.repo / ".gitattributes").write_text("*.py filter=grande\n", encoding="utf-8")
        (self.repo / "a.py").write_text("GRANDE\n", encoding="utf-8", newline="\n")
        self.commit()
        self.assertEqual(_git(self.repo, "show", "HEAD:a.py").strip(), "ponteiro")
        for local in (False, True):
            with self.subTest(pasta_redefine=local):
                if local:
                    _git(self.repo, "config", "filter.grande.clean", da_pasta)
                self.tocar()
                marca.unlink(missing_ok=True)
                outra.unlink(missing_ok=True)
                r = self.ler_tudo()
                self.assertTrue(marca.exists(), "o filtro da pessoa roda")
                self.assertFalse(outra.exists())
                self.assertEqual((r["mudados"], r["sem_filtro"]), ([], False))

    def test_lfs_instalado_so_na_pasta_usa_o_comando_padrao(self):
        _git(self.repo, "config", "filter.lfs.clean", "git-lfs clean -- %f")
        _git(self.repo, "config", "filter.lfs.process", "git-lfs filter-process")
        with git_leitura._leitura():
            self.assertFalse(git_leitura._programas_da_pasta(str(self.repo)))
            self.assertEqual(git_leitura._operacao.config, [])
            for smudge, process in (("git-lfs smudge --skip -- %f", "git-lfs filter-process --skip"), ("git-lfs smudge --skip %f", "git-lfs filter-process --skip")):
                _git(self.repo, "config", "filter.lfs.smudge", smudge)  # git lfs install --local --skip-smudge
                _git(self.repo, "config", "filter.lfs.process", process)
                self.assertFalse(git_leitura._programas_da_pasta(str(self.repo)))
                self.assertEqual(git_leitura._operacao.config, [])
            _git(self.repo, "config", "filter.lfs.process", "git-lfs filter-process --skip; outro")
            self.assertTrue(git_leitura._programas_da_pasta(str(self.repo)))
            _git(self.repo, "config", "filter.lfs.process", "git-lfs filter-process")
            _git(self.repo, "config", "filter.lfs.clean", "outro-programa")
            self.assertTrue(git_leitura._programas_da_pasta(str(self.repo)))
            self.assertIn(("filter.lfs.clean", ""), git_leitura._operacao.config)

    def test_extensao_do_lfs_definida_na_pasta(self):
        _git(self.repo, "config", "--file", str(self.conf_pessoa), "filter.lfs.process", "git-lfs filter-process")
        _git(self.repo, "config", "lfs.extension.x.clean", "programa-da-pasta")
        with git_leitura._leitura():
            self.assertTrue(git_leitura._programas_da_pasta(str(self.repo)))
            self.assertEqual(dict(git_leitura._operacao.config), {
                "filter.lfs.clean": "", "filter.lfs.smudge": "", "filter.lfs.process": "", "filter.lfs.required": "false"})
        self.assertIsNone(git_leitura._operacao.config, "vale só durante a leitura")

    def test_log_nao_confere_assinatura(self):
        cmd, marca = self.programa("assina", "cat >/dev/null\nprintf -- '-----BEGIN PGP SIGNATURE-----\\n\\nx\\n-----END PGP SIGNATURE-----\\n'\n"
                                                "echo '[GNUPG:] SIG_CREATED ' >&2")
        _git(self.repo, "config", "gpg.program", (self.tmp / "assina.sh").as_posix())
        _git(self.repo, "add", ".")
        r = subprocess.run(["git", "commit", "-S", "-q", "-m", "x"], cwd=self.repo, capture_output=True)
        if r.returncode:
            self.skipTest("este git não assinou com o programa de teste")
        _git(self.repo, "config", "log.showSignature", "true")
        marca.unlink(missing_ok=True)
        self.referencia(marca, "log", "-1")
        self.assertEqual(len(self.ler_tudo()["commits"]), 1)
        self.assertFalse(marca.exists())

    def test_submodulo_mostra_so_o_commit_apontado(self):
        sub = self.tmp / "sub"
        sub.mkdir()
        _git(sub, "init", "-q", "-b", "main")
        (sub / "a.py").write_text("s\n", encoding="utf-8", newline="\n")
        self.commit(sub)
        _git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", sub.as_posix(), "sub")
        self.commit()
        dentro = self.repo / "sub"
        cmd, marca = self.programa("sub")
        (dentro / ".gitattributes").write_text("*.py filter=f\n", encoding="utf-8")
        _git(dentro, "config", "filter.f.clean", cmd)
        self.tocar(dentro)
        self.referencia(marca, "status", "--short")
        (dentro / "a.py").write_text("sem commit\n", encoding="utf-8")
        r = self.ler_tudo()
        self.assertEqual((r["mudados"], r["submodulos"]), ([], True), "a janela avisa que dele só se compara o commit")
        self.assertFalse(marca.exists())
        _git(dentro, "config", "--remove-section", "filter.f")
        _git(dentro, "commit", "-q", "--allow-empty", "-m", "novo")
        self.assertEqual([m["caminho"] for m in self.ler_tudo()["mudados"]], ["sub"], "o commit apontado continua à vista")

    def test_objeto_que_falta_nao_e_buscado(self):
        cmd, marca = self.programa("transporte", "exit 1")
        self.commit()
        blob = _git(self.repo, "rev-parse", "HEAD:a.py").strip()
        obj = self.repo / ".git" / "objects" / blob[:2] / blob[2:]
        obj.chmod(0o666)
        obj.unlink()
        for k, v in (("core.repositoryformatversion", "1"), ("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"),
                     ("remote.origin.url", "ssh://exemplo.invalid/x"), ("core.sshCommand", cmd)):
            _git(self.repo, "config", k, v)
        (self.repo / "a.py").write_text("dois\n", encoding="utf-8", newline="\n")
        self.referencia(marca, "diff", "HEAD")
        for antigo in (False, True):  # git antigo ignora GIT_NO_LAZY_FETCH: o protocolo vazio segura sozinho
            env = git_leitura._env
            sem = lambda: {k: v for k, v in env().items() if not (antigo and k == "GIT_NO_LAZY_FETCH")}  # noqa: E731
            with self.subTest(antigo=antigo), mock.patch.object(git_leitura, "_env", sem), self.assertRaises(git_leitura.ErroGit):
                self.ler_tudo()
            self.assertFalse(marca.exists())

    def test_lista_de_arquivos_da_mensagem(self):
        cmd, marca = self.programa("lista")
        (self.repo / ".gitattributes").write_text("*.py filter=f\n", encoding="utf-8")
        _git(self.repo, "add", "a.py")
        _git(self.repo, "config", "filter.f.clean", cmd)
        self.tocar()
        with mock.patch.object(git_leitura, "_programas_da_pasta", side_effect=AssertionError("um git a mais por tecla")):
            self.assertIn("a.py", compositor._do_git(str(self.repo)))
        self.assertFalse(marca.exists())

    def test_config_do_ambiente_da_pessoa_fica(self):
        os.environ.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.abbrev", GIT_CONFIG_VALUE_0="12")
        with git_leitura._leitura():
            git_leitura._operacao.config = [("filter.a=b.clean", "")]
            env = git_leitura._env()
        self.assertEqual((env["GIT_CONFIG_COUNT"], env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_KEY_1"]), ("2", "core.abbrev", "filter.a=b.clean"))


class AvisoDeSubmoduloTests(unittest.TestCase):
    def test_na_tela_nos_dois_idiomas_e_so_com_submodulo(self):
        estatico = Path(__file__).resolve().parent.parent / "static"
        self.assertIn('if (r.submodulos) notas.push(tx("gitSubmodulos"));', (estatico / "app.js").read_text(encoding="utf-8"))
        for lingua, trecho in (("pt-BR", "só se compara o commit"), ("en", "only the commit is compared")):
            linha = next(x for x in (estatico / "i18n" / f"{lingua}.js").read_text(encoding="utf-8").splitlines() if '"gitSubmodulos"' in x)
            self.assertIn(trecho, linha)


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
