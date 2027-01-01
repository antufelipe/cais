"""Perfis de CLI (co/clis) e o launcher com cli != claude (contrato C3)."""

from __future__ import annotations

import os
from datetime import datetime
from unittest import mock

from tests.base import TesteIsolado, so_powershell, so_windows

from co import clis, launcher, processos
from co.clis import base as clis_base
from co.pty_bridge import GerenciadorTerminais, Terminal


class ProcComPid:
    def __init__(self, pid):
        self.pid = pid


class RegistroTests(TesteIsolado):
    def test_predefinidos(self):
        ids = [p["id"] for p in clis.listar()]
        self.assertEqual(ids[:4], ["claude", "codex", "cursor-agent", "gemini"])
        cl = clis.obter("claude")
        self.assertEqual(cl.caps.hooks, "completo")
        self.assertTrue(all(cl.caps.como_dict()[k] for k in ("id_controlavel", "retomar", "bifurcar", "ler_conversa",
                                                             "bifurcar_em_turno", "busca", "titulo_remoto")))
        cx = clis.obter("codex")
        self.assertEqual((cx.caps.hooks, cx.caps.retomar, cx.caps.bifurcar, cx.caps.id_controlavel),
                         ("turno", False, False, False))
        self.assertEqual(cx.fonte_sinais(), "codex")
        self.assertIsNone(clis.obter("gemini").fonte_sinais())
        self.assertEqual(clis.obter("cursor-agent").comando, "cursor-agent")
        self.assertIs(clis.obter(None), cl, "padrão: claude")

    def test_listar_formato(self):
        with mock.patch.object(clis_base.shutil, "which", side_effect=lambda x: r"C:\bin\codex.cmd" if x == "codex" else None):
            itens = {p["id"]: p for p in clis.listar()}
        self.assertTrue(itens["codex"]["disponivel"])
        self.assertFalse(itens["gemini"]["disponivel"])
        for p in itens.values():
            self.assertTrue({"id", "nome", "disponivel", "caps"} <= set(p))
            self.assertIsInstance(p["caps"], dict)
            self.assertEqual(set(p["caps"]), {"id_controlavel", "retomar", "bifurcar", "hooks", "ler_conversa",
                                              "bifurcar_em_turno", "busca", "titulo_remoto", "colar_sem_enviar"})
        self.assertEqual(itens["codex"]["modos"], ["novo", "shell"])
        self.assertEqual(itens["claude"]["modos"], ["novo", "resume", "fork", "shell"])

    def test_desconhecido_e_value_error(self):
        with self.assertRaises(ValueError):
            clis.obter("xpto")
        with self.assertRaises(ValueError):
            clis.obter("personalizado-9", [{"id": 1, "nome": "A", "comando": "aider"}])
        with self.assertRaises(clis.CLIDesconhecido) as ctx:
            clis.obter("xpto")
        self.assertEqual(ctx.exception.cli, "xpto")
        with self.assertRaises(ValueError) as ctx:  # comando vazio: ValueError comum, não "desconhecido"
            clis.perfil_personalizado({"comando": " "})
        self.assertNotIsInstance(ctx.exception, clis.CLIDesconhecido)

    @so_windows("nomes com .exe; os outros em test_unix.ProcessosTests")
    def test_personalizados_por_lista_ou_store(self):
        linhas = [{"id": 3, "nome": "Aider", "comando": "aider --model x", "processos": "aider"},
                  {"id": 4, "nome": "", "comando": "", "processos": ""}]  # quebrada: ignorada
        ids = [p["id"] for p in clis.listar(linhas)]
        self.assertIn("personalizado-3", ids)
        self.assertNotIn("personalizado-4", ids)
        p = clis.obter("personalizado-3", linhas)
        self.assertEqual((p.nome, p.comando, p.personalizado), ("Aider", "aider --model x", True))
        self.assertEqual(p.nomes_processo(), {"aider.exe"})

        class StoreFalso:
            def clis_personalizados(self):
                return linhas

        self.assertEqual(clis.obter("personalizado-3", StoreFalso()).comando, "aider --model x")
        self.assertTrue(any(x["personalizado"] for x in clis.listar(StoreFalso())))


class NomesDeProcessoTests(TesteIsolado):
    @so_windows("nomes com .exe; os outros em test_unix.ProcessosTests")
    def test_por_perfil(self):
        self.assertEqual(clis.obter("codex").nomes_processo(), {"codex.exe"})
        self.assertIsNone(clis.obter("cursor-agent").nomes_processo(), "node: vigia desligado")
        self.assertIsNone(clis.obter("gemini").nomes_processo())
        with mock.patch.object(processos.shutil, "which", return_value=r"C:\u\claude.exe"):
            self.assertEqual(clis.obter("claude").nomes_processo(), {"claude.exe"})
        with mock.patch.object(processos.shutil, "which", return_value=r"C:\npm\claude.cmd"):
            self.assertIsNone(clis.obter("claude").nomes_processo())
        g = clis.Generico("x", "X", "meucli --a")
        with mock.patch.object(processos.shutil, "which", return_value=r"C:\b\meucli.EXE"):
            self.assertEqual(g.nomes_processo(), {"meucli.exe"})

    @so_windows("nomes com .exe; os outros em test_unix.ProcessosTests")
    def test_normalizar_nomes(self):
        self.assertEqual(processos.normalizar_nomes("codex.exe, Outro; 'c:\\x\\y.exe'"), {"codex.exe", "outro.exe", "y.exe"})
        self.assertIsNone(processos.normalizar_nomes(""))
        self.assertIsNone(processos.normalizar_nomes(None))


class LauncherGenericoTests(TesteIsolado):
    def hub(self):
        return {"id": 7, "nome": "Projeto X", "pasta": str(self.pasta_hub)}

    @so_powershell
    def test_codex_novo(self):
        lanc = launcher.montar(self.hub(), "novo", cli="codex", agora=datetime(2026, 9, 29, 18, 5))
        self.assertEqual(lanc.linha, "& 'codex' '--no-alt-screen' '-c' 'tui.notifications=true' "
                                     "'-c' 'tui.notification_method=''osc9''' '-c' 'tui.notification_condition=''always'''")
        self.assertEqual(lanc.extra.get("sinais"), "codex", "a aba lê o estado de turno do PTY")
        self.assertNotIn("sinais_prompt", lanc.extra)
        com_prompt = launcher.montar(self.hub(), "novo", cli="codex", prompt="Responda ok")
        self.assertTrue(com_prompt.extra.get("sinais_prompt"), "aba com prompt: o primeiro spinner é o turno")
        self.assertEqual(lanc.comando, f"{launcher.DEFINICAO_FIM}; {lanc.linha}; {launcher.FUNCAO_FIM}")
        self.assertEqual(lanc.argv[4], lanc.comando)
        self.assertIsNone(lanc.session_id, "codex: ID só depois do spawn")
        self.assertEqual((lanc.cli, lanc.env["CO_CLI"], lanc.env["CO_ORIGEM"]), ("codex", "codex", "novo"))
        self.assertEqual(lanc.nomes_processo, frozenset({"codex.exe"}))
        self.assertTrue(lanc.nomes_definidos)
        self.assertNotIn("--settings", lanc.linha)
        self.assertEqual(lanc.nome, "Projeto X 2026-09-29 18:05")

    def test_generico_rejeita_resume_fork(self):
        for modo in ("resume", "fork"):
            with self.assertRaises(ValueError):
                launcher.montar(self.hub(), modo, "abc", cli="codex")
        with self.assertRaises(ValueError):
            launcher.montar(self.hub(), "novo", cli="xpto")
        s = launcher.montar(self.hub(), "shell", cli="gemini")
        self.assertIsNone(s.linha)
        self.assertEqual(s.cli, "gemini")

    @so_powershell
    def test_prompt(self):
        lanc = launcher.montar(self.hub(), "novo", cli="cursor-agent", prompt='-faz "isso"\nagora')
        self.assertEqual(lanc.linha, "& 'cursor-agent' 'faz ''isso'' agora'")
        with self.assertRaises(ValueError):
            launcher.montar(self.hub(), "novo", cli="gemini", prompt="oi")

    @so_powershell
    def test_comando_personalizado(self):
        cfg = {"id": 5, "nome": "Aider", "comando": "aider --model \"gpt x\"", "processos": ""}
        lanc = launcher.montar(self.hub(), "novo", cli="personalizado-5", comando_personalizado=cfg)
        self.assertEqual(lanc.linha, "& 'aider' '--model' 'gpt x'")
        self.assertEqual(lanc.cli, "personalizado-5")
        lanc = launcher.montar(self.hub(), "novo", cli="personalizado-5", comando_personalizado=[cfg])
        self.assertEqual(lanc.cli, "personalizado-5")
        lanc = launcher.montar(self.hub(), "novo", cli="personalizado-8", comando_personalizado="meu-cli 'a b'")
        self.assertEqual((lanc.linha, lanc.cli), ("& 'meu-cli' 'a b'", "personalizado-8"))
        with self.assertRaises(ValueError):
            launcher.montar(self.hub(), "novo", cli="personalizado-5", comando_personalizado={"comando": " "})
        with self.assertRaises(ValueError):
            launcher.montar(self.hub(), "resume", "x", cli="personalizado-5", comando_personalizado=cfg)

    def test_shell_nao_vigia(self):
        self.assertIsNone(launcher.montar(self.hub(), "shell").nomes_processo)


class VigiaPorPerfilTests(TesteIsolado):
    def term(self, tid, pid, cli="claude", nomes=None, definidos=False, modo="novo"):
        lanc = launcher.Lancamento(argv=[], cwd=".", env={}, session_id=None, modo=modo, tid=tid, cli=cli,
                                   nomes_processo=nomes, nomes_definidos=definidos)
        return Terminal(tid=tid, hub_id=1, titulo="x", lancamento=lanc, proc=ProcComPid(pid), criado_em=0.0)

    def test_cada_aba_com_os_nomes_do_seu_perfil(self):
        g = GerenciadorTerminais()
        a = self.term("a", 100, "claude", frozenset({"claude.exe"}), True)
        b = self.term("b", 200, "codex", frozenset({"codex.exe"}), True)
        c = self.term("c", 300, "cursor-agent", None, True)  # node: fora do vigia
        for t in (a, b, c):
            g.terminais[t.tid] = t
        procs = [(100, 1, "powershell.exe"), (101, 100, "claude.exe"),
                 (200, 1, "powershell.exe"), (201, 200, "node.exe"), (202, 201, "codex.exe"),
                 (300, 1, "powershell.exe"), (301, 300, "node.exe")]
        self.assertTrue(g.vigiar(agora=10.0, procs=procs))
        self.assertEqual((a.claude_presente, b.claude_presente, c.claude_presente), (True, True, None))
        self.assertEqual(b.claude_pids, {202})

    def test_sem_nomes_em_nenhuma_aba_nao_tira_snapshot(self):
        g = GerenciadorTerminais()
        t = self.term("c", 300, "cursor-agent", None, True)
        g.terminais[t.tid] = t
        with mock.patch.object(processos, "snapshot") as snap:
            self.assertFalse(g.vigiar())
        snap.assert_not_called()

    @so_windows("nomes com .exe; os outros em test_unix.ProcessosTests")
    def test_lancamento_sem_nomes_resolve_pelo_cli(self):
        g = GerenciadorTerminais()
        t = self.term("x", 1, "codex")
        self.assertEqual(g.nomes_do_terminal(t), {"codex.exe"})
        t2 = self.term("y", 2, "personalizado-1")
        self.assertIsNone(g.nomes_do_terminal(t2), "personalizado sem a linha do banco: vigia desligado")
        with mock.patch.object(processos.shutil, "which", return_value=r"C:\u\claude.exe"):
            self.assertEqual(g.nomes_do_terminal(self.term("z", 3)), {"claude.exe"})

    def test_resumo_tem_cli(self):
        self.assertEqual(self.term("a", 1, "codex").resumo()["cli"], "codex")


if __name__ == "__main__":
    import unittest

    unittest.main()
