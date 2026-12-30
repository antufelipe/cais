"""O que muda fora do Windows: o zsh da aba, o terminal do Unix, a árvore de processos e as permissões dos arquivos.

A primeira metade são contas e textos e roda em qualquer sistema. A segunda abre processos de verdade e só roda no macOS e no Linux.
Passar no Linux não prova o macOS: o que depende do Mac está em docs/macos.md."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.base import TesteIsolado
from tests.fakes import TesteApi, escrever_jsonl, u
from tests.test_bordo import resultado, uso_ferramenta

from co import bordo, clis, config, hook, launcher, privado, processos, segundo_plano, sessions, shell_posix

RAIZ = Path(__file__).resolve().parents[1]
UNIX = sys.platform != "win32"
ZSH = UNIX and (os.access("/bin/zsh", os.X_OK) or shutil.which("zsh") is not None)


def como_unix():
    return mock.patch.object(launcher, "posix", return_value=True)


class LinhaTests(TesteIsolado):
    def montar(self, **kw):
        with como_unix():
            return launcher.montar({"id": 7, "nome": "Loja d'água", "pasta": str(self.pasta_hub)}, **kw)

    def test_a_linha_vai_no_ambiente_e_nao_nos_argumentos(self):
        lanc = self.montar(prompt="olá; rm -rf $HOME `x` 'y' !z")
        self.assertEqual(lanc.argv[1:], ["-l", "-i"])
        self.assertTrue(os.path.basename(lanc.argv[0]).startswith("zsh"))
        self.assertEqual(lanc.env["CO_CMD_INICIAL"], lanc.comando)
        self.assertEqual(lanc.env["ZDOTDIR"], str(config.data_dir() / "zsh"))
        partes = shlex.split(lanc.linha)
        self.assertEqual(partes[:3], ["claude", "--session-id", lanc.session_id])
        self.assertEqual(partes[-1], "olá; rm -rf $HOME `x` 'y' !z", "o pedido chega inteiro, como um argumento só")
        self.assertTrue(lanc.comando.endswith(f"{{ {lanc.linha} }} always {{ {launcher.FUNCAO_FIM} }}"))
        self.assertNotIn("&", partes)

    def test_aba_de_terminal_nao_roda_nada(self):
        with mock.patch.dict(os.environ, {"CO_CMD_INICIAL": "resto de outra aba"}):
            lanc = self.montar(modo="shell")
        self.assertNotIn("CO_CMD_INICIAL", lanc.env)
        self.assertIsNone(lanc.comando)

    def test_todos_os_agentes(self):
        for cli in ("codex", "cursor-agent", "gemini"):
            partes = shlex.split(self.montar(cli=cli, hook_porta=8123, hook_token="t").linha)
            self.assertEqual(partes[0], cli)
        with como_unix():
            self.assertEqual(shlex.split(clis.perfil_personalizado("meu 'com espaço'").linha("novo")), ["meu", "com espaço"])

    def test_chave_da_aba_fica_fora_da_linha(self):
        lanc = self.montar(hook_porta=8123, hook_token="segredo-da-aba")
        self.assertNotIn("segredo-da-aba", " ".join(lanc.argv) + lanc.comando)
        self.assertEqual(lanc.env["CO_HOOK_TOKEN"], "segredo-da-aba")

    def test_hook_powershell_vira_exec(self):
        with como_unix():
            self.assertEqual(launcher.resolver_modo_hook("powershell", 8123), "exec")
            self.assertEqual(launcher.resolver_modo_hook(None, 8123), "http")

    def test_aspas(self):
        for texto in ("a b", "d'água", "$(id)", "`id`", 'a"b', "linha\nnova", "\\", "", "~", "*"):
            self.assertEqual(shlex.split(shell_posix.aspas(texto)), [texto])
        self.assertEqual(shell_posix.aspas("a\0b"), "'ab'")

    def test_co_shell_so_aceita_zsh(self):
        self.assertTrue(shell_posix.zsh({"CO_SHELL": "/bin/bash"}).endswith("zsh"))

    def test_lang_so_quando_falta(self):
        dados = config.data_dir()
        self.assertEqual(shell_posix.ambiente({}, None, dados)["LANG"], "en_US.UTF-8")
        self.assertNotIn("LANG", shell_posix.ambiente({"LC_ALL": "pt_BR.UTF-8"}, None, dados))


class ProcessosTests(unittest.TestCase):
    # zsh 10 → agente 11 → ferramenta 12; 13 órfão da mesma sessão; 20 daemon (sessão própria) aberto pelo agente → conversa 21 → 22
    PROCS = [(1, 0, "launchd"), (10, 5, "zsh"), (11, 10, "claude"), (12, 11, "node"), (13, 1, "node"), (14, 1, "outro"),
             (20, 11, "claude"), (21, 20, "claude"), (22, 21, "bash"), (30, 11, "servidor")]
    SESSAO = {10: 10, 11: 10, 12: 10, 13: 10, 14: 14, 20: 20, 21: 20, 22: 22, 30: 30, 1: 1}

    def test_fecha_a_aba_inteira_e_so_ela(self):
        from co import processos as p
        with mock.patch.dict(sys.modules):
            pty = _pty_posix()
        meu = mock.patch.object(pty.os, "getpid", return_value=999)  # num contêiner, o PID do próprio teste pode ser um destes
        meu.start()
        self.addCleanup(meu.stop)
        self.assertEqual(pty.da_aba(10, self.PROCS, [], self.SESSAO.get), {11, 12, 13, 20, 21, 22, 30})
        self.assertEqual(pty.da_aba(10, self.PROCS, [21], self.SESSAO.get), {11, 12, 13, 30}, "a conversa em segundo plano fica")
        self.assertEqual(pty.da_aba(10, self.PROCS, [999], self.SESSAO.get), {11, 12, 13, 20, 21, 22, 30}, "arquivo velho")
        self.assertEqual(p.pids_com_nome(10, {"claude"}, self.PROCS), {11, 20, 21})

    def test_ler_ps(self):
        saida = "    1     0 /sbin/launchd\n  501     1 /Applications/Meu App.app/Contents/MacOS/Meu App\n 600 501 -zsh\nlixo\n"
        self.assertEqual(processos.ler_ps(saida), [(1, 0, "launchd"), (501, 1, "meu app"), (600, 501, "zsh")])

    def test_nomes_fora_do_windows(self):
        with mock.patch.object(processos, "posix", return_value=True), tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(processos.normalizar_nomes("codex.exe, outro"), {"codex", "outro"})
            binario, script = Path(tmp) / "claude", Path(tmp) / "shim"
            binario.write_bytes(b"\xcf\xfa\xed\xfe")
            script.write_bytes(b"#!/usr/bin/env node\n")
            self.assertEqual(processos.nomes_de_executavel(str(binario)), {"claude"})
            self.assertIsNone(processos.nomes_de_executavel(str(script)), "roda dentro do node: o vigia fica desligado")
            self.assertIsNone(processos.nomes_de_executavel(str(Path(tmp) / "nao-existe")))

    def test_pids_das_conversas_ao_fundo(self):
        with tempfile.TemporaryDirectory() as tmp:
            for nome, d in {"11": {"kind": "bg", "pid": 11}, "12": {"kind": "interactive", "pid": 12}, "x": {"kind": "bg", "pid": 13}}.items():
                (Path(tmp) / f"{nome}.json").write_text(json.dumps(d), encoding="utf-8")
            with mock.patch.object(segundo_plano, "pasta_sessoes", return_value=Path(tmp)):
                self.assertEqual(segundo_plano.pids(), {11})


def _pty_posix():
    """co/pty_posix.py importa o `ptyprocess`, que não existe no Windows: as contas dele se testam com um no lugar."""
    if not UNIX:
        from types import SimpleNamespace
        sys.modules["ptyprocess"] = SimpleNamespace(PtyProcess=object, PtyProcessError=Exception)
    from co import pty_posix
    return pty_posix


class PastaDeDadosTests(TesteIsolado):
    def test_os_testes_nao_enxergam_a_pasta_da_pessoa(self):
        """cais.preparar_dados() procura ali o banco da versão antiga para copiar: sem isto, copiava o de verdade."""
        self.assertTrue(config.pasta_de_dados_do_sistema().is_relative_to(self.tmp))
        self.assertTrue(Path(self._env["LOCALAPPDATA"]).is_relative_to(tempfile.gettempdir()), "nem quem não herda de TesteIsolado")

    def test_por_sistema(self):
        os.environ.pop("LOCALAPPDATA", None)
        os.environ.pop("XDG_DATA_HOME", None)
        casa = Path.home()
        self.assertEqual(config.pasta_de_dados_do_sistema("darwin"), casa / "Library" / "Application Support")
        self.assertEqual(config.pasta_de_dados_do_sistema("win32"), casa / "AppData" / "Local")
        self.assertEqual(config.pasta_de_dados_do_sistema("linux"), casa / ".local" / "share")


@unittest.skipUnless(UNIX, "modo do arquivo é do macOS e do Linux (no Windows: test_seguranca, DACL)")
class PermissoesTests(TesteIsolado):
    def modo(self, p) -> int:
        return stat.S_IMODE(os.stat(p).st_mode)

    def test_tudo_o_que_o_app_grava_e_so_do_usuario(self):
        antes = os.umask(0o022)
        self.addCleanup(os.umask, antes)
        from co import diario, hook, protocolo
        from co.store import Store

        dados = config.data_dir()
        self.assertEqual(self.modo(dados), 0o700)
        store = Store()
        self.addCleanup(store.close)
        store.definir_preferencia("x", "1")
        launcher.escrever_hook_settings(dados, porta=8123)
        launcher.contexto_tunel("aabbccddeeff", 8123, "segredo", data_dir=dados)
        protocolo.escrever_instancia(dados, 8123, "t" * 24)
        diario.anotar("open", "aabbccddeeff", 1)
        hook._log_erro("teste")
        config.espelhos_dir()
        shell_posix.gravar_rc(dados)
        abertos = {str(p.relative_to(dados)): oct(self.modo(p)) for p in dados.rglob("*") if self.modo(p) & 0o077}
        self.assertEqual(abertos, {})
        for nome in ("centro.db", "hook-settings.json", "instancia.json", "terminais.log", "hook.log", "tunel/mcp-aabbccddeeff.json"):
            self.assertTrue((dados / nome).is_file(), nome)

    def test_arquivo_antigo_aberto_e_fechado_ao_gravar(self):
        alvo = self.tmp / "velho.json"
        alvo.write_text("{}")
        alvo.chmod(0o644)
        privado.escrever(alvo, "novo")
        self.assertEqual((alvo.read_text(), self.modo(alvo)), ("novo", 0o600))

    def test_pasta_por_atalho_nao_conta_como_minha(self):
        (self.tmp / "real").mkdir()
        (self.tmp / "atalho").symlink_to(self.tmp / "real")
        self.assertTrue(privado.e_minha(self.tmp / "real"))
        self.assertFalse(privado.e_minha(self.tmp / "atalho"))
        self.assertTrue(privado.tornar_privada(self.tmp / "real"))
        self.assertEqual(self.modo(self.tmp / "real"), 0o700)


@unittest.skipUnless(UNIX, "no Windows as travas do SQLite são do handle, não do processo")
class BancoEmUsoTests(TesteIsolado):
    """No Unix, fechar qualquer descritor de um arquivo solta todas as travas que o processo tem nele, inclusive as do SQLite
    (sqlite.org/howtocorrupt.html, 2.2). O hook, que é outro processo, acha então que o banco está livre e apaga o -wal em uso."""

    OUTRO = ("import sys; from co.store import Store; s = Store(sys.argv[1]); "
             "s.definir_preferencia('do_hook', '1'); s.close()")

    def outro_processo(self) -> None:
        r = subprocess.run([sys.executable, "-c", self.OUTRO, str(config.db_path())], cwd=RAIZ, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_o_hook_de_outro_processo_nao_troca_o_diario_em_uso(self):
        from co.store import Store

        store = Store()
        self.addCleanup(store.close)
        wal = Path(f"{config.db_path()}-wal")
        store.definir_preferencia("a", "1")
        inode = wal.stat().st_ino
        for volta in range(3):  # cada rota numa thread nova abre mais uma conexão; o hook vem depois
            t = threading.Thread(target=lambda: (store.listar_hubs(), store.liberar_thread()))
            t.start()
            t.join()
            self.outro_processo()
            self.assertEqual(wal.stat().st_ino if wal.exists() else None, inode, f"volta {volta}: o diário em uso foi trocado")
        self.assertEqual(store.preferencia("do_hook"), "1", "o que o hook gravou chega ao app")
        store.definir_preferencia("b", "2")
        self.assertEqual(store.conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_nada_abre_o_banco_por_fora_do_sqlite(self):
        from co.store import Store

        Store().close()
        config.db_path().chmod(0o644)
        with mock.patch.object(privado.os, "open", wraps=os.open) as abrir:
            store = Store()
            self.addCleanup(store.close)
        fechados = [c for c in abrir.call_args_list if "centro.db" in str(c.args[0]) and not c.args[1] & os.O_EXCL]
        self.assertEqual(fechados, [])
        self.assertEqual(stat.S_IMODE(config.db_path().stat().st_mode), 0o600, "um banco antigo aberto aos outros é fechado sem abrir")


@unittest.skipUnless(UNIX, "criar link pede privilégio no Windows, e lá o agente informa a pasta como a recebeu")
class ProjetoPorLinkTests(TesteApi):
    """Projeto cadastrado por um link (no macOS, /tmp e /var já são). O agente informa a pasta de verdade: ela é a mesma do Projeto."""

    def setUp(self) -> None:
        super().setUp()
        self.real = Path(os.path.realpath(self.tmp)) / "de verdade"
        (self.real / "src").mkdir(parents=True)
        (self.real / "src" / "a.py").write_text("x", encoding="utf-8")
        self.link = self.tmp / "atalho"
        self.link.symlink_to(self.real)

    def cadastrar(self, **corpo) -> dict:
        r = self.cli.post("/api/hubs", json=corpo)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_store_acha_o_projeto_pela_pasta_de_verdade(self):
        hub = self.cadastrar(nome="Link", pasta=str(self.link))
        self.assertEqual(hub["pasta"], str(self.link), "o caminho mostrado continua o que a pessoa escolheu")
        self.assertEqual(self.store.hub_por_pasta(str(self.real / "src"))["id"], hub["id"])
        self.assertEqual(self.store.hub_por_pasta(str(self.link / "src"))["id"], hub["id"])
        self.assertIsNone(self.store.hub_por_pasta(str(self.real) + "-vizinha"))
        sub = self.cadastrar(nome="Sub", pasta=str(self.link / "src"))
        self.assertEqual(self.store.hub_por_pasta(str(self.real / "src"))["id"], sub["id"], "o mais específico, também por link")

    def test_bordo_mostra_dentro_do_projeto_e_abre(self):
        hub = self.cadastrar(nome="Link", pasta=str(self.link))
        arq = str(self.real / "src" / "a.py")
        fora = str(self.real.parent / "fora.py")
        tid = self.cli.post(f"/api/hubs/{hub['id']}/terminais", json={"modo": "novo"}).json()["tid"]
        sid = self.app.state.terminais.obter(tid).lancamento.session_id
        linhas = [u("um")]
        for i, x in enumerate((arq, fora)):
            linhas += [uso_ferramenta(f"e{i}", "Edit", cwd=str(self.real), file_path=x, old_string="x", new_string="y"), resultado(f"e{i}")]
        conversa = sessions.transcript_esperado(str(self.link), sid)
        escrever_jsonl(conversa, linhas)
        bordo.esquecer_memoria()
        self.app.state.bordo_limiar_frio = None
        itens = {i["caminho"]: i for i in self.cli.get(f"/api/terminais/{tid}/bordo").json()["arquivos"]["itens"]}
        self.assertEqual((itens[arq]["relativo"], itens[arq]["dentro_do_projeto"]), ("src/a.py", True))
        self.assertEqual((itens[fora]["relativo"], itens[fora]["dentro_do_projeto"]), (fora, False))
        r = self.cli.post("/api/abrir-externo", json={"tipo": "vscode_arquivo", "alvo": arq})
        self.assertEqual((r.status_code, self.abertos_fora), (200, [("vscode_arquivo", arq)]))
        self.assertEqual(self.cli.post("/api/abrir-externo", json={"tipo": "vscode_arquivo", "alvo": fora}).status_code, 403)

    def test_workspace_retoma_na_pasta_da_conversa(self):
        ws = self.cadastrar(nome="WS", tipo="workspace", pasta="", pastas=[
            {"pasta": str(self.pasta_hub), "alias": "principal", "principal": True}, {"pasta": str(self.link), "alias": "outra"}])
        hook.processar({"session_id": "filha", "hook_event_name": "SessionStart", "source": "startup", "cwd": str(self.real)},
                       self.store, hook.Contexto(tid=None, hub_id=ws["id"]))
        self.assertEqual(self.store.sessao("filha")["pasta_cwd"], str(self.real), "o agente informa a pasta de verdade")
        self.cli.post(f"/api/hubs/{ws['id']}/terminais", json={"modo": "resume", "session_id": "filha"})
        self.assertEqual(self.app.state.terminais.lancados[-1].cwd, str(self.link))


@unittest.skipUnless(ZSH, "precisa do zsh (macOS, ou Linux com zsh)")
class AbaTests(TesteIsolado):
    """A aba de verdade: GerenciadorTerminais, zsh e um "claude" falso."""

    def setUp(self) -> None:
        super().setUp()
        from co import pty_bridge

        self.casa = self.tmp / "casa"
        self.casa.mkdir()
        os.environ["HOME"] = str(self.casa)
        os.environ.pop("ZDOTDIR", None)
        self.g = pty_bridge.GerenciadorTerminais()
        self.addCleanup(self.g.fechar_todos)

    def falso(self, corpo: str) -> None:
        arq = self.tmp / "claude"
        arq.write_text("#!/bin/sh\n" + corpo + "\n")
        arq.chmod(0o755)
        os.environ["CO_CLAUDE_BIN"] = str(arq)

    def abrir(self, modo="novo", **kw):
        lanc = launcher.montar({"id": 1, "nome": "Hub", "pasta": str(self.pasta_hub)}, modo=modo, **kw)
        return self.g.abrir(1, "t", lanc, 200, 30)

    def espera(self, cond, s=10.0, que="") -> None:
        ate = time.time() + s
        while time.time() < ate:
            if cond():
                return
            time.sleep(0.02)
        self.fail(f"não aconteceu em {s:.0f} s: {que}\n" + "\n".join(repr(t.cauda_buffer(1500)) for t in self.g.listar()))

    def ve(self, t, texto: str, s=10.0) -> None:
        self.espera(lambda: texto in t.cauda_buffer(200000), s, texto)

    def test_agente_sai_o_marcador_chega_e_o_shell_continua(self):
        self.falso('echo "pasta=$(pwd) sobra=[$CO_CMD_INICIAL] tid=$CO_TID"; exit 3')
        t = self.abrir()
        self.espera(lambda: t.claude_sumiu_em, que="marcador")
        self.assertEqual(t.claude_codigo, 3)
        self.ve(t, f"tid={t.tid}")
        self.assertIn(f"pasta={os.path.realpath(self.pasta_hub)} sobra=[] ", t.cauda_buffer(5000).replace("\r\n", ""))
        t.escrever("echo vivo-$((40+2))\r")
        self.ve(t, "vivo-42")
        t.escrever(launcher.linha_retomar("abc") + "\r")
        t.relancar(0)
        self.espera(lambda: t.claude_sumiu_em, que="marcador do retomar")
        self.assertEqual(t.claude_codigo, 3)

    def test_arquivos_da_pessoa_sao_carregados_e_a_zdotdir_volta(self):
        outra = self.casa / "conf"
        outra.mkdir()
        (self.casa / ".zshenv").write_text(f'export ZDOTDIR="{outra}"\nexport VIA_ENV=1\n')
        (outra / ".zprofile").write_text("export VIA_PROFILE=1\n")
        (outra / ".zshrc").write_text("export VIA_RC=1\n")
        (outra / ".zlogin").write_text("export VIA_LOGIN=1\n")
        self.falso('echo "r=$VIA_ENV$VIA_PROFILE$VIA_RC$VIA_LOGIN z=$ZDOTDIR."')
        self.ve(self.abrir(), f"r=1111 z={outra}.")

    def test_sem_zdotdir_nada_do_cais_sobra(self):
        self.falso('echo "z=[$ZDOTDIR$CO_ZDOTDIR_CAIS$CO_ZDOTDIR_ORIG]"')
        self.ve(self.abrir(), "z=[]")

    def test_historico_e_o_da_pessoa(self):
        # o /etc/zshrc do macOS põe o histórico dentro da ZDOTDIR: aqui, o .zshenv da pessoa faz o papel dele
        (self.casa / ".zprofile").write_text('HISTFILE="$CO_ZDOTDIR_CAIS/.zsh_history"\n')
        t = self.abrir("shell")
        t.escrever("echo h=$HISTFILE.\r")
        self.ve(t, f"h={self.casa}/.zsh_history.")

    def test_tema_que_desvia_a_saida_durante_o_zshrc(self):
        # o que o powerlevel10k faz (instant prompt): a tela só volta no primeiro precmd
        (self.casa / ".zshrc").write_text(
            "exec {fora}>&1 1>/dev/null 2>&1\nvolta() { exec 1>&$fora 2>&1; precmd_functions=(${precmd_functions:#volta}) }\nprecmd_functions=(volta)\n")
        self.falso("[ -t 1 ] && echo na-tela")
        self.ve(self.abrir(), "na-tela")

    def test_ctrl_c_no_agente_nao_derruba_a_aba(self):
        self.falso("echo pronto; sleep 60")
        t = self.abrir()
        self.ve(t, "pronto")
        t.escrever("\x03")
        self.espera(lambda: t.claude_sumiu_em, que="marcador depois do Ctrl+C")
        self.assertEqual(t.claude_codigo, 130)
        t.escrever("echo vivo-$((40+2))\r")
        self.ve(t, "vivo-42")

    def test_fechar_leva_o_que_a_aba_abriu_e_poupa_o_segundo_plano(self):
        marca = shlex.quote(f"{self.tmp}/pids")
        solto = "import os,sys,time; os.setsid(); open(sys.argv[1],'a').write(f'{sys.argv[2]}={os.getpid()}\\n'); time.sleep(120)"
        self.falso(f"""trap '' INT HUP
{shlex.quote(sys.executable)} -c {shlex.quote(solto)} {marca} solto &
{shlex.quote(sys.executable)} -c {shlex.quote(solto)} {marca} fundo &
sleep 120 & echo "neto=$!" >> {marca}
echo "agente=$$" >> {marca}
while :; do sleep 1; done""")
        t = self.abrir()
        arq = self.tmp / "pids"
        self.espera(lambda: arq.exists() and len(arq.read_text().split()) == 4, que="os quatro processos")
        pids = {k: int(v) for k, v in (x.split("=") for x in arq.read_text().split())}
        self.addCleanup(lambda: [_matar(p) for p in pids.values()])
        zsh = t.proc.pid
        with mock.patch.object(segundo_plano, "pids", return_value={pids["fundo"]}):
            self.g.fechar(t.tid, esperar=True)
        # o sinal já foi; com a máquina ocupada, o sistema leva um instante para tirar o processo da tabela
        self.espera(lambda: {n for n, p in pids.items() if _vivo(p)} <= {"fundo"}, 5, "só a conversa em segundo plano viva")
        self.assertTrue(_vivo(pids["fundo"]))
        self.assertFalse(_vivo(zsh))
        self.espera(lambda: t.encerrado, que="fim da leitura")

    def test_programa_ao_fundo_nao_segura_a_aba_depois_do_exit(self):
        t = self.abrir("shell")
        t.escrever("sleep 30 &!\r")
        t.escrever("exit\r")
        self.espera(lambda: t.encerrado, que="aba encerrada")

    def test_texto_grande_e_acentos(self):
        t = self.abrir("shell")
        t.escrever("stty -echo; cat > saida.txt\r")
        time.sleep(0.5)
        linhas = [f"{i} ação — 漢字 🚀" for i in range(3000)]
        t.escrever("\r".join(linhas) + "\r")
        t.escrever("\x04")
        alvo = self.pasta_hub / "saida.txt"
        self.espera(lambda: alvo.exists() and alvo.read_text(encoding="utf-8", errors="replace").splitlines() == linhas, 20, "texto inteiro")

    def test_sigpipe_volta_ao_normal(self):
        t = self.abrir("shell")
        t.escrever("yes | head -1; echo fim=$pipestatus[1]\r")
        self.ve(t, "fim=141")

    def test_tamanho_da_janela(self):
        t = self.abrir("shell")
        t.redimensionar(133, 41)
        t.escrever("stty size\r")
        self.ve(t, "41 133")

    def test_vigia_ve_o_agente_aberto_a_mao(self):
        copia = self.tmp / "claude"
        if sys.platform == "darwin":  # um programa do sistema copiado pode ser barrado pelo macOS; o nome do atalho vale igual
            copia.symlink_to("/bin/sleep")
            linha = f"{shlex.quote(str(copia))} 30\r"
        else:
            shutil.copy("/bin/bash", copia)
            linha = f"{shlex.quote(str(copia))} -c 'sleep 30; :'\r"
        t = self.abrir("shell")
        t.escrever(linha)
        self.espera(lambda: processos.pids_com_nome(t.proc.pid, processos.nomes_de_executavel(str(copia)), processos.snapshot()), que="claude no ps")

    def test_pasta_que_sumiu(self):
        lanc = launcher.montar({"id": 1, "nome": "Hub", "pasta": str(self.tmp / "nao-existe")}, modo="shell")
        with self.assertRaises(FileNotFoundError):
            self.g.abrir(1, "t", lanc)


def _vivo(pid: int) -> bool:
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(r.stdout.strip()) and not r.stdout.strip().startswith("Z")


def _matar(pid: int) -> None:
    try:
        os.kill(pid, 9)
    except OSError:
        pass


if __name__ == "__main__":
    unittest.main()
