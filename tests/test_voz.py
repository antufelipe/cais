"""Voz (co/voz.py e rotas /api/voz*): custo zero desligada, instalação e download com progresso e
cancelamento, escuta com dublês (não há microfone na máquina de testes), nomes vivos -> ids, envio ao terminal.

Nenhum teste exige as dependências opcionais (faster-whisper, sounddevice, numpy, rapidfuzz) nem rede.
"""

from __future__ import annotations

import hashlib
import io
import sys
import textwrap
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tests.base import TesteIsolado
from tests.fakes import TOKEN, TesteApi

from co import voz
from co.launcher import Lancamento
from co.pty_bridge import Terminal
from co.server import TOKEN_HEADER, criar_app
from tests.fakes import ProcFalso

PESADOS = ("faster_whisper", "sounddevice", "numpy", "ctranslate2", "onnxruntime", "av")

ARQS_PEQUENOS = (("config.json", 10), ("model.bin", 1000))


# ---------------------------------------------------------------- dublês


class GravadorFalso:
    """Devolve uma lista de 'amostras' (o Voz só usa len(); numpy não é preciso nos testes)."""

    instancias: list["GravadorFalso"] = []

    def __init__(self, amostras: int = voz.TAXA * 2, falhar: Exception | None = None) -> None:
        self.amostras = amostras
        self.falhar = falhar
        self.aberto = False
        self.cancelado = False
        GravadorFalso.instancias.append(self)

    def iniciar(self) -> None:
        if self.falhar:
            raise self.falhar
        self.aberto = True

    def parar(self):
        self.aberto = False
        return [0.0] * self.amostras

    def cancelar(self) -> None:
        self.aberto = False
        self.cancelado = True


class TarefaFalsa:
    """Instalador/baixador que chama o progresso e, se pedido, espera o cancelamento."""

    def __init__(self, esperar: threading.Event | None = None, erro: Exception | None = None, cria=None) -> None:
        self.esperar = esperar
        self.erro = erro
        self.cria = cria
        self.cancelada = threading.Event()
        self.chamadas = 0

    def cancelar(self) -> None:
        self.cancelada.set()

    def __call__(self, destino: Path, progresso) -> None:
        self.chamadas += 1
        try:
            progresso(0.5, "ctranslate2 (67.0 MB)")
        except TypeError:
            progresso(50, 100, "model.bin")
        if self.esperar is not None:
            self.esperar.set()
            if self.cancelada.wait(5):
                raise voz.Cancelado()
        if self.erro:
            raise self.erro
        if self.cria:
            self.cria(destino)


def voz_falsa(base: Path, **kw) -> voz.Voz:
    transcritos: list = []

    def transcrever(modelo, audio, prompt):
        transcritos.append((len(audio), prompt))
        return kw.pop("_texto", "Cais, abre o projeto Atlas")

    padrao = dict(
        instalador=lambda: TarefaFalsa(cria=lambda d: (d.mkdir(parents=True), (d / voz.MARCA_PACOTES).write_text("\n".join(voz.PACOTES)))),
        baixador=lambda: TarefaFalsa(cria=lambda d: _criar_modelo(d)),
        carregar=lambda pasta: "MODELO",
        transcrever=transcrever,
        gravador=GravadorFalso,
        no_venv=lambda: False,
        usar_pacotes=lambda pasta: None,
        aquecer=False,
    )
    padrao.update({k: v for k, v in kw.items() if not k.startswith("_")})
    v = voz.Voz(base, **padrao)
    v.transcritos = transcritos  # type: ignore[attr-defined]
    return v


def modelo_pequeno(caso) -> None:
    """O modelo tem 147 MB: gravar um falso desse tamanho em cada teste passava do prazo em disco lento."""
    p = mock.patch.object(voz, "MODELO_ARQUIVOS", ARQS_PEQUENOS)
    p.start()
    caso.addCleanup(p.stop)


def _criar_modelo(d: Path) -> None:
    d.mkdir(parents=True, exist_ok=True)
    for nome, tam in voz.MODELO_ARQUIVOS:
        (d / nome).write_bytes(b"\0" * tam)


def esperar(cond, timeout: float = 5.0) -> bool:
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


# ---------------------------------------------------------------- custo zero


class CustoZeroTests(TesteIsolado):
    def test_desligada_nao_importa_nada_pesado_nem_abre_thread(self):
        antes = {t.name for t in threading.enumerate()}
        app = criar_app(token=TOKEN)
        cli = TestClient(app)
        cli.headers[TOKEN_HEADER] = TOKEN
        r = cli.get("/api/voz").json()
        self.assertEqual((r["ligada"], r["fase"], r["tecla"]), (False, "desligada", "F9"))
        self.assertEqual(r["teclas"], list(voz.TECLAS))
        self.assertFalse(r["ouvindo"])
        self.assertEqual(r["instalada"]["modelo"], False)
        # chamar /api/voz/ligar com a preferência desligada não liga nada
        self.assertEqual(cli.post("/api/voz/ligar").json()["fase"], "desligada")
        for m in PESADOS:
            self.assertNotIn(m, sys.modules, m)
        novas = {t.name for t in threading.enumerate()} - antes
        self.assertFalse([n for n in novas if n.startswith("voz")], novas)
        app.state.store.close()


# ---------------------------------------------------------------- gerenciador


class VozTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        modelo_pequeno(self)
        GravadorFalso.instancias.clear()
        self.base = self.tmp / "voz"

    def test_ligar_instala_baixa_carrega_e_fica_pronta(self):
        v = voz_falsa(self.base)
        v.ligar()
        v.aguardar()
        st = v.status()
        self.assertEqual(st["fase"], "pronta", st)
        self.assertEqual(st["instalada"], {"pacotes": True, "modelo": True})
        self.assertEqual(v.modelo, "MODELO")
        # ligar de novo não refaz nada
        v.ligar()
        self.assertEqual(v.fase, "pronta")

    def test_ligar_sozinha_limpa_restos_de_instalacao_interrompida(self):
        resto = voz.pasta_pacotes(self.base).with_name("pacotes.tmp-abc")
        (resto / "x").mkdir(parents=True)
        legado = voz.pasta_pacotes(self.base).with_name("pacotes.tmp")
        legado.mkdir()
        mod = voz.pasta_modelo(self.base)
        mod.mkdir(parents=True)
        (mod / "model.bin.123.part").write_bytes(b"x")
        v = voz_falsa(self.base)
        v.ligar()
        v.aguardar()
        self.assertEqual(v.fase, "pronta")
        self.assertFalse(resto.exists() or legado.exists())
        self.assertFalse(list(mod.glob("*.part")))

    def test_religar_com_a_preparacao_anterior_viva_nao_limpa(self):
        entrou = threading.Event()
        inst = TarefaFalsa(esperar=entrou)
        v = voz_falsa(self.base, instalador=lambda: inst)
        v.ligar()
        self.assertTrue(entrou.wait(5))
        v.cancelar()  # a thread antiga ainda pode estar no finally
        with mock.patch.object(voz, "limpar_restos") as limpar:
            v._threads.append(threading.Thread(target=lambda: None))  # uma anterior "viva"
            v._threads[-1].is_alive = lambda: True  # type: ignore[method-assign]
            v.ligar()
            v.aguardar()
        limpar.assert_not_called()

    def test_ouvir_abre_o_microfone_fora_da_trava(self):
        """O GET /api/voz (status) não espera a abertura do PortAudio."""
        abrindo, soltar = threading.Event(), threading.Event()

        class GravadorLento(GravadorFalso):
            def iniciar(self) -> None:
                abrindo.set()
                soltar.wait(5)
                super().iniciar()
        v = voz_falsa(self.base, gravador=GravadorLento)
        v.ligar()
        v.aguardar()
        t = threading.Thread(target=v.ouvir)
        t.start()
        self.assertTrue(abrindo.wait(5))
        lido = threading.Event()
        threading.Thread(target=lambda: (v.status(), lido.set())).start()
        self.assertTrue(lido.wait(2), "status() bloqueado pela abertura do microfone")
        v.ouvir()  # tecla repetida enquanto abre: não abre um segundo
        soltar.set()
        t.join(5)
        self.assertEqual(len(GravadorFalso.instancias), 1)
        self.assertTrue(v.status()["ouvindo"])
        v.cancelar_escuta()

    def test_desligar_enquanto_abre_fecha_o_microfone(self):
        abrindo, soltar = threading.Event(), threading.Event()

        class GravadorLento(GravadorFalso):
            def iniciar(self) -> None:
                abrindo.set()
                soltar.wait(5)
                super().iniciar()
        v = voz_falsa(self.base, gravador=GravadorLento)
        v.ligar()
        v.aguardar()
        erro: list = []
        t = threading.Thread(target=lambda: self._capturar(v.ouvir, erro))
        t.start()
        self.assertTrue(abrindo.wait(5))
        v.desligar()
        soltar.set()
        t.join(5)
        self.assertEqual([getattr(e, "chave", None) for e in erro], ["voz.nao_pronta"])
        self.assertTrue(GravadorFalso.instancias[-1].cancelado)
        self.assertFalse(v.status()["ouvindo"])

    @staticmethod
    def _capturar(fn, erro) -> None:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            erro.append(e)

    def test_pacotes_do_venv_dispensam_o_pip(self):
        inst = TarefaFalsa()
        v = voz_falsa(self.base, no_venv=lambda: True, instalador=lambda: inst)
        v.ligar()
        v.aguardar()
        self.assertEqual(v.fase, "pronta")
        self.assertEqual(inst.chamadas, 0)

    def test_progresso_visivel_e_cancelar_na_instalacao(self):
        entrou = threading.Event()
        inst = TarefaFalsa(esperar=entrou)
        v = voz_falsa(self.base, instalador=lambda: inst)
        v.ligar()
        self.assertTrue(entrou.wait(5))
        st = v.status()
        self.assertEqual(st["fase"], "instalando")
        self.assertEqual(st["progresso"], {"etapa": "pacotes", "fracao": 0.5, "item": "ctranslate2 (67.0 MB)"})
        v.cancelar()
        self.assertTrue(inst.cancelada.is_set())
        self.assertEqual(v.fase, "desligada")
        v.aguardar()
        self.assertEqual(v.fase, "desligada", "a thread que volta depois do cancelamento não muda nada")
        self.assertIsNone(v.modelo)

    def test_cancelar_no_download(self):
        entrou = threading.Event()
        baix = TarefaFalsa(esperar=entrou)
        v = voz_falsa(self.base, baixador=lambda: baix)
        v.ligar()
        self.assertTrue(entrou.wait(5))
        st = v.status()
        self.assertEqual(st["fase"], "baixando")
        self.assertEqual(st["progresso"]["etapa"], "modelo")
        self.assertEqual((st["progresso"]["feito"], st["progresso"]["total"]), (50, 100))
        v.cancelar()
        v.aguardar()
        self.assertEqual(v.fase, "desligada")

    def test_erro_vira_fase_erro_com_chave(self):
        v = voz_falsa(self.base, baixador=lambda: TarefaFalsa(erro=voz.ErroVoz("voz.download_falhou", "timeout")))
        v.ligar()
        v.aguardar()
        st = v.status()
        self.assertEqual(st["fase"], "erro")
        self.assertEqual(st["erro"], {"chave": "voz.download_falhou", "detalhe": "timeout"})
        # tentar de novo depois do erro volta a preparar
        v._fab_baixador = lambda: TarefaFalsa(cria=_criar_modelo)
        v.ligar()
        v.aguardar()
        self.assertEqual(v.fase, "pronta")

    def test_falha_inesperada_nao_derruba(self):
        def carregar(p):
            raise RuntimeError("ctranslate2 quebrou")
        v = voz_falsa(self.base, carregar=carregar)
        v.ligar()
        v.aguardar()
        self.assertEqual(v.fase, "erro")
        self.assertEqual(v.erro["chave"], "voz.falhou")
        self.assertIn("ctranslate2 quebrou", v.erro["detalhe"])

    def _pronta(self, **kw) -> voz.Voz:
        v = voz_falsa(self.base, **kw)
        v.ligar()
        v.aguardar()
        self.assertEqual(v.fase, "pronta")
        return v

    def test_ouvir_e_parar_transcreve_com_prompt(self):
        v = self._pronta()
        v.ouvir()
        self.assertTrue(v.status()["ouvindo"])
        v.ouvir()  # tecla repetida: um gravador só
        self.assertEqual(len(GravadorFalso.instancias), 1)
        r = v.parar("Cais. Abas: API.")
        self.assertEqual(r["texto"], "Cais, abre o projeto Atlas")
        self.assertEqual(r["duracao_s"], 2.0)
        self.assertEqual(v.transcritos, [(voz.TAXA * 2, "Cais. Abas: API.")])
        self.assertFalse(v.status()["ouvindo"])
        with self.assertRaises(voz.ErroVoz) as cm:
            v.parar()
        self.assertEqual(cm.exception.chave, "voz.nao_ouvindo")

    def test_fala_curta_nem_vai_ao_whisper(self):
        v = self._pronta(gravador=lambda: GravadorFalso(amostras=int(voz.TAXA * 0.2)))
        v.ouvir()
        r = v.parar()
        self.assertEqual(r["texto"], "")
        self.assertEqual(v.transcritos, [])

    def test_ouvir_sem_estar_pronta(self):
        v = voz_falsa(self.base)
        with self.assertRaises(voz.ErroVoz) as cm:
            v.ouvir()
        self.assertEqual(cm.exception.chave, "voz.nao_pronta")

    def test_sem_microfone(self):
        v = self._pronta(gravador=lambda: GravadorFalso(falhar=voz.SemMicrofone("Error querying device -1")))
        with self.assertRaises(voz.SemMicrofone):
            v.ouvir()
        self.assertFalse(v.status()["ouvindo"])

    def test_escuta_orfa_fecha_o_microfone(self):
        v = self._pronta()
        with mock.patch.object(voz, "ESCUTA_ORFA_S", 0.05):
            v.ouvir()
            g = GravadorFalso.instancias[-1]
            self.assertTrue(esperar(lambda: g.cancelado))
        self.assertFalse(v.status()["ouvindo"])

    def test_cancelar_escuta_e_desligar(self):
        v = self._pronta()
        v.ouvir()
        g = GravadorFalso.instancias[-1]
        v.cancelar_escuta()
        self.assertTrue(g.cancelado)
        v.ouvir()
        g2 = GravadorFalso.instancias[-1]
        v.desligar()
        self.assertTrue(g2.cancelado)
        self.assertEqual((v.fase, v.modelo), ("desligada", None))


# ---------------------------------------------------------------- pip e download


PIP_FALSO = textwrap.dedent('''
    import sys, time, pathlib
    args = sys.argv[1:]
    alvo = pathlib.Path(args[args.index("--target") + 1])
    modo = pathlib.Path(__file__).with_name("modo.txt").read_text().strip()
    print("Collecting faster-whisper==1.2.1", flush=True)
    print("  Downloading ctranslate2-4.9.1-cp314-cp314-win_amd64.whl (67.0 MB)", flush=True)
    if modo == "dormir":
        time.sleep(30)
    if modo == "falhar":
        print("ERROR: No matching distribution found for faster-whisper==1.2.1", flush=True)
        sys.exit(1)
    alvo.mkdir(parents=True, exist_ok=True)
    (alvo / "faster_whisper").mkdir()
    (alvo / "bin").mkdir()
    (alvo / "bin" / "hf.exe").write_bytes(b"MZ")
    pathlib.Path(__file__).with_name("args.txt").write_text("\\n".join(args), encoding="utf-8")
    print("Installing collected packages: ctranslate2, faster-whisper", flush=True)
    print("Successfully installed", flush=True)
''')


class InstaladorPipTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.pip = self.tmp / "pipfalso" / "pip_falso.py"
        self.pip.parent.mkdir()
        self.pip.write_text(PIP_FALSO, encoding="utf-8")
        self.destino = self.tmp / "voz" / "pacotes"
        self.destino.parent.mkdir()

    def _inst(self, modo: str) -> voz.InstaladorPip:
        (self.pip.parent / "modo.txt").write_text(modo)
        return voz.InstaladorPip([sys.executable, "-I", str(self.pip)])

    def test_resumo_das_linhas_do_pip(self):
        self.assertEqual(voz._resumo_pip("  Downloading ctranslate2-4.9.1-cp314-cp314-win_amd64.whl (67.0 MB)"), "ctranslate2 (67.0 MB)")
        self.assertEqual(voz._resumo_pip("Collecting faster-whisper==1.2.1"), "faster-whisper")
        self.assertEqual(voz._resumo_pip("Collecting av>=11"), "av")
        self.assertEqual(voz._resumo_pip("Collecting tokenizers<1,>=0.13 (from faster-whisper==1.2.1)"), "tokenizers")
        self.assertEqual(voz._resumo_pip("Collecting huggingface-hub>=0.21 (from faster-whisper==1.2.1)"), "huggingface-hub")
        self.assertEqual(voz._resumo_pip("  Using cached faster_whisper-1.2.1-py3-none-any.whl.metadata (16 kB)"), "faster_whisper (16 kB)")
        self.assertEqual(voz._resumo_pip("Installing collected packages: numpy, av"), "")
        self.assertIsNone(voz._resumo_pip("Requirement already satisfied: numpy"))

    def test_instala_e_troca_a_pasta(self):
        prog = []
        self._inst("ok")(self.destino, lambda f, item: prog.append((f, item)))
        self.assertTrue(voz.pacotes_na_pasta(self.destino))
        self.assertTrue((self.destino / "faster_whisper").is_dir())
        self.assertFalse((self.destino / "bin").exists(), "nenhum programa de terceiros fica na pasta de dados")
        self.assertFalse(list(self.destino.parent.glob("pacotes.tmp*")))
        self.assertIn("ctranslate2 (67.0 MB)", [i for _, i in prog])
        self.assertEqual(prog[-1][0], 1.0)

    def test_so_instala_o_que_esta_no_lock(self):
        with mock.patch.object(voz.sys, "version_info", (3, 14, 0)), mock.patch.object(voz.sysconfig, "get_platform", return_value="win-amd64"):
            self._inst("ok")(self.destino, lambda f, i: None)
        args = (self.pip.parent / "args.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(args[-4:], ["--require-hashes", "--no-deps", "-r", str(voz.LOCK)])
        linhas = [x for x in voz.LOCK.read_text(encoding="utf-8").splitlines() if not x.startswith("#")]
        for linha in linhas:
            self.assertRegex(linha, r"^[a-z0-9-]+==\S+( --hash=sha256:[0-9a-f]{64})+$")
        self.assertLessEqual(set(voz.PACOTES), {x.split()[0] for x in linhas})

    def test_em_outro_python_ficam_as_versoes_fixas(self):
        with mock.patch.object(voz.sys, "version_info", (3, 12, 0)):
            self.assertEqual(voz.o_que_instalar(), list(voz.PACOTES))

    def test_falha_traz_a_linha_de_erro_e_nao_deixa_resto(self):
        with self.assertRaises(voz.ErroVoz) as cm:
            self._inst("falhar")(self.destino, lambda f, i: None)
        self.assertEqual(cm.exception.chave, "voz.pip_falhou")
        self.assertIn("No matching distribution", cm.exception.detalhe)
        self.assertFalse(self.destino.exists())
        self.assertFalse(list(self.destino.parent.glob("pacotes.tmp*")))

    def test_cancelar_mata_o_pip(self):
        inst = self._inst("dormir")
        erro: list = []
        t = threading.Thread(target=lambda: self._rodar(inst, erro))
        t0 = time.monotonic()
        t.start()
        self.assertTrue(esperar(lambda: inst._proc is not None))
        time.sleep(0.3)
        inst.cancelar()
        t.join(10)
        self.assertLess(time.monotonic() - t0, 10)
        self.assertEqual([type(e) for e in erro], [voz.Cancelado])
        self.assertFalse(self.destino.exists())
        self.assertFalse(list(self.destino.parent.glob("pacotes.tmp*")))

    def test_cada_instalacao_usa_uma_pasta_temporaria_propria(self):
        """Cancelar e religar logo em seguida: o finally do pip antigo não pode apagar a pasta do novo."""
        vistas: list[Path] = []
        real = voz.tempfile.mkdtemp

        def mkdtemp(**kw):
            vistas.append(Path(real(**kw)))
            return str(vistas[-1])
        with mock.patch.object(voz.tempfile, "mkdtemp", mkdtemp):
            self._inst("ok")(self.destino, lambda f, i: None)
            self._inst("ok")(self.destino, lambda f, i: None)
        self.assertEqual(len(set(vistas)), 2)
        self.assertTrue(all(v.parent == self.destino.parent and v.name.startswith("pacotes.tmp-") for v in vistas))

    def _rodar(self, inst, erro) -> None:
        try:
            inst(self.destino, lambda f, i: None)
        except Exception as e:  # noqa: BLE001
            erro.append(e)


class RespostaFalsa(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class BaixadorTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.p = mock.patch.object(voz, "MODELO_ARQUIVOS", ARQS_PEQUENOS)
        self.p.start()
        self.addCleanup(self.p.stop)
        shas = {n: hashlib.sha256(b"x" * t).hexdigest() for n, t in ARQS_PEQUENOS}
        self.s = mock.patch.object(voz, "MODELO_SHA256", shas)
        self.s.start()
        self.addCleanup(self.s.stop)
        self.destino = self.tmp / "modelo"
        self.urls: list[str] = []

    def _abrir(self, tamanhos=None, falhar=None, byte=b"x"):
        def abrir(req, timeout):
            self.urls.append(req.full_url)
            nome = req.full_url.rsplit("/", 1)[-1]
            if falhar == nome:
                raise OSError("rede caiu")
            n = (tamanhos or dict(ARQS_PEQUENOS))[nome]
            return RespostaFalsa((byte if nome == "model.bin" else b"x") * n)
        return abrir

    def test_conteudo_errado_com_o_tamanho_certo_nao_fica(self):
        b = voz.BaixadorModelo(abrir=self._abrir(byte=b"y"))
        with self.assertRaises(voz.ErroVoz) as cm:
            b(self.destino, lambda *a: None)
        self.assertEqual(cm.exception.chave, "voz.download_falhou")
        self.assertIn("sha256", cm.exception.detalhe)
        self.assertFalse((self.destino / "model.bin").exists())
        self.assertFalse(list(self.destino.glob("*.part")))

    def test_sha256_da_revisao_fixa_cobre_todos_os_arquivos(self):
        self.p.stop()
        self.s.stop()
        try:
            self.assertEqual(set(voz.MODELO_SHA256), {n for n, _ in voz.MODELO_ARQUIVOS})
            self.assertTrue(all(len(h) == 64 for h in voz.MODELO_SHA256.values()))
        finally:
            self.p.start()
            self.s.start()

    def test_baixa_da_revisao_fixa_com_progresso(self):
        prog = []
        b = voz.BaixadorModelo(abrir=self._abrir())
        b.BLOCO = 100
        b(self.destino, lambda feito, total, item: prog.append((feito, total, item)))
        self.assertTrue(voz.modelo_completo(self.destino))
        self.assertTrue(all(voz.MODELO_REVISAO in u and voz.MODELO_REPO in u for u in self.urls))
        feitos = [f for f, _, _ in prog]
        self.assertEqual(feitos, sorted(feitos))
        self.assertEqual(prog[-1][:2], (1010, 1010))
        self.assertFalse(list(self.destino.glob("*.part")))
        # já completo: não baixa de novo
        self.urls.clear()
        b(self.destino, lambda *a: None)
        self.assertEqual(self.urls, [])

    def test_tamanho_errado_nao_fica(self):
        b = voz.BaixadorModelo(abrir=self._abrir(tamanhos={"config.json": 10, "model.bin": 999}))
        with self.assertRaises(voz.ErroVoz) as cm:
            b(self.destino, lambda *a: None)
        self.assertEqual(cm.exception.chave, "voz.download_falhou")
        self.assertFalse((self.destino / "model.bin").exists())
        self.assertFalse(list(self.destino.glob("*.part")))
        self.assertTrue((self.destino / "config.json").exists(), "o que veio completo fica")

    def test_falha_de_rede(self):
        b = voz.BaixadorModelo(abrir=self._abrir(falhar="model.bin"))
        with self.assertRaises(voz.ErroVoz) as cm:
            b(self.destino, lambda *a: None)
        self.assertIn("rede caiu", cm.exception.detalhe)

    def test_cancelar_no_meio(self):
        b = voz.BaixadorModelo(abrir=self._abrir())
        b.BLOCO = 100

        def prog(feito, total, item):
            if feito > 300:
                b.cancelar()
        with self.assertRaises(voz.Cancelado):
            b(self.destino, prog)
        self.assertFalse((self.destino / "model.bin").exists())
        self.assertFalse(list(self.destino.glob("*.part")))


class GravadorSounddeviceTests(unittest.TestCase):
    def test_sem_entrada_padrao_vira_sem_microfone(self):
        falso = types.ModuleType("sounddevice")

        def query_devices(kind=None):
            raise ValueError("No input device matching -1")
        falso.query_devices = query_devices
        with mock.patch.dict(sys.modules, {"sounddevice": falso}):
            with self.assertRaises(voz.SemMicrofone) as cm:
                voz.GravadorSounddevice().iniciar()
        self.assertEqual(cm.exception.chave, "voz.sem_microfone")
        self.assertIn("-1", cm.exception.detalhe)

    def test_captura_em_memoria_com_teto(self):
        """Com um sounddevice falso: o callback guarda os blocos até MAX_FALA_S (sem numpy: só o teto)."""
        falso = types.ModuleType("sounddevice")
        abertos = []

        class Stream:
            def __init__(self, **kw):
                self.kw = kw
                abertos.append(self)

            def start(self):
                self.ativo = True

            def stop(self):
                self.ativo = False

            def close(self):
                pass
        falso.query_devices = lambda kind=None: {"name": "Mic"}
        falso.InputStream = Stream

        class Bloco(list):
            def __getitem__(self, k):
                if isinstance(k, tuple):
                    return Bloco(x[0] for x in self)
                return list.__getitem__(self, k)

            def copy(self):
                return list(self)
        with mock.patch.dict(sys.modules, {"sounddevice": falso}):
            g = voz.GravadorSounddevice(max_s=0.001)  # 16 amostras
            g.iniciar()
            self.assertEqual(abertos[0].kw["samplerate"], 16000)
            self.assertEqual(abertos[0].kw["channels"], 1)
            for _ in range(5):
                g._cb(Bloco([[0.1]] * 10), 10, None, None)
            self.assertEqual(g._n, 20, "para de guardar depois do teto")
            g.cancelar()
            self.assertEqual(g._blocos, [])
            self.assertFalse(abertos[0].ativo)


# ---------------------------------------------------------------- prompt e ids


class PromptTests(unittest.TestCase):
    def test_ordem_e_formato(self):
        p = voz.montar_prompt(["API", "Teste de conversa", "API"], ["LAB", "Atlas"], ["Frontend"], ["Claude"])
        self.assertEqual(p, "Cais. Abas: API, Teste de conversa. Projetos: LAB, Atlas. Grupos: Frontend. Agentes: Claude.")

    def test_corte_mantem_cais_e_abas(self):
        abas = [f"Aba numero {i}" for i in range(200)]
        p = voz.montar_prompt(abas, ["Projeto X"] * 3, [])
        self.assertLessEqual(len(p), voz.PROMPT_MAX)
        self.assertTrue(p.startswith("Cais. Abas: Aba numero 0, Aba numero 1"))
        self.assertTrue(p.endswith("."))

    def test_vazio(self):
        self.assertEqual(voz.montar_prompt([], [], []), "Cais.")


VIVOS = {
    "projetos": [{"id": 1, "nome": "LAB"}, {"id": 2, "nome": "Atlas"}],
    "abas": [{"tid": "t1", "titulo": "API", "hub_id": 1}, {"tid": "t2", "titulo": "Teste de conversa", "hub_id": 2},
             {"tid": "t3", "titulo": "Teste de conversa", "hub_id": 1}],
    "grupos": [{"id": 7, "nome": "Frontend"}],
    "agentes": [{"id": "claude", "nome": "Claude"}, {"id": "codex", "nome": "Codex"}],
}


class IdsTests(unittest.TestCase):
    def test_projeto(self):
        r = voz.interpretar_com_ids("Cais, abre o projeto Atlas", VIVOS)
        self.assertEqual((r["intencao"], r["alvo_id"], r["precisa_confirmar"]), ("ir_projeto", 2, False))

    def test_aba_unica(self):
        r = voz.interpretar_com_ids("Cais, vai para a aba API", VIVOS)
        self.assertEqual((r["intencao"], r["alvo_id"]), ("ir_aba", "t1"))

    def test_titulo_repetido_nunca_escolhe_sozinho(self):
        r = voz.interpretar_com_ids("Cais, vai para a aba Teste de conversa", VIVOS)
        self.assertEqual(r["alvo_id"], None)
        self.assertEqual(sorted(r["alvos"]), ["t2", "t3"])
        self.assertTrue(r["precisa_confirmar"])

    def test_fechar_esta_aba_usa_a_ativa_com_previa(self):
        r = voz.interpretar_com_ids("Cais, fecha esta aba", VIVOS, aba_ativa="t2")
        self.assertEqual((r["intencao"], r["alvo_id"], r["precisa_confirmar"]), ("fechar_aba", "t2", True))

    def test_fechar_nome_nao_reconhecido_nao_vira_a_atual(self):
        r = voz.interpretar_com_ids("Cais, fecha a aba Zebra Listrada", VIVOS, aba_ativa="t2")
        self.assertEqual(r["intencao"], "fechar_aba")
        self.assertIsNone(r["alvo_id"])
        self.assertTrue(r["nao_reconhecido"])

    def test_nova_conversa_com_agente_e_projeto_nao_reconhecido(self):
        r = voz.interpretar_com_ids("Cais, nova conversa com Codex no projeto Atlas", VIVOS)
        self.assertEqual((r["intencao"], r["alvo_id"], r["agente_id"]), ("nova_conversa", 2, "codex"))
        r = voz.interpretar_com_ids("Cais, nova conversa no projeto Zebra Listrada", VIVOS)
        self.assertEqual((r["intencao"], r["alvo_id"]), ("nova_conversa", None))
        self.assertTrue(r["nao_reconhecido"])
        self.assertTrue(r["precisa_confirmar"])

    def test_enviar_e_dispara(self):
        r = voz.interpretar_com_ids("Cais, avisa a aba API que rode os testes", VIVOS)
        self.assertEqual((r["intencao"], r["alvo_id"], r["texto"], r["precisa_confirmar"]), ("enviar_aba", "t1", "rode os testes", True))
        r = voz.interpretar_com_ids("Cais, dispara a aba API que rode os testes", VIVOS)
        self.assertEqual((r["intencao"], r["alvo_id"], r["precisa_confirmar"]), ("enviar_aba", "t1", True))

    def test_grupo_e_ditado(self):
        self.assertEqual(voz.interpretar_com_ids("Cais, vai para o grupo Frontend", VIVOS)["alvo_id"], 7)
        r = voz.interpretar_com_ids("rode os testes de novo", VIVOS)
        self.assertEqual((r["intencao"], r["precisa_confirmar"]), ("ditado", False))


# ---------------------------------------------------------------- rotas


class RotasVozTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        modelo_pequeno(self)
        GravadorFalso.instancias.clear()
        self.app.state.voz = voz_falsa(self.tmp / "voz")

    def tearDown(self) -> None:
        self.app.state.voz.desligar()
        super().tearDown()

    def _ligar(self) -> dict:
        r = self.cli.put("/api/preferencias/voz", json={"ligada": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.app.state.voz.aguardar()
        return self.cli.get("/api/voz").json()

    def test_preferencia_persiste_e_liga(self):
        st = self._ligar()
        self.assertEqual((st["ligada"], st["fase"]), (True, "pronta"))
        r = self.cli.put("/api/preferencias/voz", json={"tecla": "F8"}).json()
        self.assertEqual((r["tecla"], r["ligada"]), ("F8", True))
        self.assertEqual(self.cli.put("/api/preferencias/voz", json={"tecla": "F12"}).status_code, 400)
        self.assertEqual(self.cli.put("/api/preferencias/voz", json={"tecla": "F12"}, headers={"X-CO-Lang": "en"}).json()["detail"],
                         "Unsupported push-to-talk key: F12.")
        r = self.cli.put("/api/preferencias/voz", json={"ligada": False}).json()
        self.assertEqual((r["ligada"], r["fase"], r["tecla"]), (False, "desligada", "F8"))

    def test_ligar_ao_abrir_so_com_a_preferencia_e_a_instalacao_completa(self):
        self.assertEqual(self.cli.post("/api/voz/ligar").json()["fase"], "desligada")
        self.store.definir_preferencia("voz", '{"ligada": true, "tecla": "F9"}')
        # ligada, mas sem instalação: a partida nunca baixa nada (só o interruptor, que avisa o tamanho)
        r = self.cli.post("/api/voz/ligar").json()
        self.assertEqual((r["fase"], r["ligada"], r["instalada"]), ("desligada", True, {"pacotes": False, "modelo": False}))
        base = self.tmp / "voz"
        pac = voz.pasta_pacotes(base)
        pac.mkdir(parents=True)
        (pac / voz.MARCA_PACOTES).write_text("\n".join(voz.PACOTES), encoding="utf-8")
        _criar_modelo(voz.pasta_modelo(base))
        self.cli.post("/api/voz/ligar")
        self.app.state.voz.aguardar()
        self.assertEqual(self.cli.get("/api/voz").json()["fase"], "pronta")

    def test_cancelar_desliga_a_preferencia(self):
        entrou = threading.Event()
        inst = TarefaFalsa(esperar=entrou)
        self.app.state.voz._fab_instalador = lambda: inst
        self.cli.put("/api/preferencias/voz", json={"ligada": True})
        self.assertTrue(entrou.wait(5))
        self.assertEqual(self.cli.get("/api/voz").json()["fase"], "instalando")
        r = self.cli.post("/api/voz/cancelar").json()
        self.assertEqual((r["fase"], r["ligada"]), ("desligada", False))

    def test_erro_traduzido(self):
        self.app.state.voz._fab_baixador = lambda: TarefaFalsa(erro=voz.ErroVoz("voz.download_falhou", "timeout"))
        self._ligar()
        r = self.cli.get("/api/voz", headers={"X-CO-Lang": "en"}).json()
        self.assertEqual(r["fase"], "erro")
        self.assertEqual(r["erro"]["mensagem"], "Couldn't download the voice model: timeout")

    def test_ouvir_parar_interpreta_com_os_nomes_vivos(self):
        self._ligar()
        self.assertEqual(self.cli.post("/api/voz/ouvir").json(), {"ouvindo": True})
        r = self.cli.post("/api/voz/parar", json=VIVOS)
        self.assertEqual(r.status_code, 200, r.text)
        r = r.json()
        self.assertEqual(r["texto"], "Cais, abre o projeto Atlas")
        self.assertEqual((r["comando"]["intencao"], r["comando"]["alvo_id"]), ("ir_projeto", 2))
        prompt = self.app.state.voz.transcritos[-1][1]
        self.assertTrue(prompt.startswith("Cais. Abas: API, Teste de conversa. Projetos: LAB, Atlas."), prompt)
        self.assertEqual(self.cli.post("/api/voz/parar", json=VIVOS).status_code, 409)

    def test_ouvir_sem_microfone_e_sem_estar_pronta(self):
        r = self.cli.post("/api/voz/ouvir")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"], "A voz não está pronta.")
        self._ligar()
        self.app.state.voz._fab_gravador = lambda: GravadorFalso(falhar=voz.SemMicrofone("-1"))
        r = self.cli.post("/api/voz/ouvir")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"], "Nenhum microfone encontrado. Conecte um e tente de novo.")

    def test_cancelar_escuta(self):
        self._ligar()
        self.cli.post("/api/voz/ouvir")
        self.assertEqual(self.cli.post("/api/voz/cancelar-escuta").json(), {"ouvindo": False})
        self.assertTrue(GravadorFalso.instancias[-1].cancelado)

    def test_interpretar_sem_voz_ligada(self):
        r = self.cli.post("/api/voz/interpretar", json={**VIVOS, "texto": "Cais, fecha esta aba", "aba_ativa": "t1"}).json()
        self.assertEqual((r["intencao"], r["alvo_id"], r["precisa_confirmar"]), ("fechar_aba", "t1", True))

    def _term(self, tid: str, modo: str = "novo", aberta: bool = True) -> ProcFalso:
        lanc = Lancamento(argv=[], cwd=str(self.pasta_hub), env={}, session_id=None, tid=tid, modo=modo)
        term = Terminal(tid=tid, hub_id=self.hid, titulo="x", lancamento=lanc, proc=ProcFalso())
        self.app.state.terminais.terminais[tid] = term
        if modo != "shell" and aberta:
            self.store.registrar_evento(f"s-{tid}", "SessionStart", {"source": "startup"}, tid)  # já abriu: antes disto a voz espera
        return term.proc

    def test_enviar_cola_sem_enter_e_com_enter_atrasado(self):
        self.app.state.tunel_atraso_enter = 0
        proc = self._term("tA")
        r = self.cli.post("/api/voz/enviar", json={"tid": "tA", "texto": "rode\nos testes\x1b[2J"}).json()
        self.assertEqual(r, {"ok": True, "enter": False, "motivo": None})
        self.assertEqual(proc.escrito, ["rode os testes [2J"])
        self.app.state.terminais.obter("tA").rascunho = (0, False)  # o usuário enviou o ditado (Enter no teclado)
        r = self.cli.post("/api/voz/enviar", json={"tid": "tA", "texto": "pode seguir", "enter": True}).json()
        self.assertEqual(r["enter"], True)
        self.assertEqual(proc.escrito[-2:], ["pode seguir", "\r"])

    def test_enviar_nunca_da_enter_no_shell(self):
        proc = self._term("tS", modo="shell")
        r = self.cli.post("/api/voz/enviar", json={"tid": "tS", "texto": "dir", "enter": True}).json()
        self.assertEqual(r["enter"], False)
        self.assertEqual(proc.escrito, ["dir"])

    def test_enviar_sem_agente_vivo_so_cola(self):
        """O agente encerrou e a aba voltou ao PowerShell: texto + Enter viraria comando."""
        proc = self._term("tX", aberta=False)
        self.app.state.terminais.obter("tX").estado_claude = lambda: {"sumiu_em": time.time() - 5, "codigo": 0}
        r = self.cli.post("/api/voz/enviar", json={"tid": "tX", "texto": "del *", "enter": True}).json()
        self.assertEqual(r["enter"], False)
        self.assertEqual(proc.escrito, ["del *"])

    def test_enviar_com_enter_deixa_a_caixa_vazia(self):
        """O Enter atrasado não passa por rascunho_apos: sem zerar, a aba ficaria 'suja' e a entrega automática
        do túnel ficaria parada."""
        self.app.state.tunel_atraso_enter = 0
        self._term("tA")
        r = self.cli.post("/api/voz/enviar", json={"tid": "tA", "texto": "pode seguir", "enter": True}).json()
        self.assertEqual(r["enter"], True)
        self.assertEqual(self.app.state.terminais.obter("tA").rascunho[0], 0)
        # ditado (sem Enter): o texto fica na caixa
        self.cli.post("/api/voz/enviar", json={"tid": "tA", "texto": "meia frase"})
        self.assertEqual(self.app.state.terminais.obter("tA").rascunho[0], len("meia frase"))

    def test_enviar_com_rascunho_sujo_cola_sem_enter(self):
        self.app.state.tunel_atraso_enter = 0
        proc = self._term("tA")
        self.app.state.terminais.obter("tA").rascunho = (5, False)  # o usuário tinha digitado algo
        r = self.cli.post("/api/voz/enviar", json={"tid": "tA", "texto": "rode os testes", "enter": True}).json()
        self.assertEqual(r, {"ok": True, "enter": False, "motivo": "rascunho"})
        self.assertEqual(proc.escrito, ["rode os testes"])

    def test_enviar_com_permissao_pendente_nao_escreve(self):
        """O menu de permissão: o texto viraria teclas do menu e o Enter aprovaria a opção destacada."""
        self.app.state.tunel_atraso_enter = 0
        proc = self._term("tA")
        perm = {"estado": "aguardando_permissao", "claude_ativo": True, "precisa_de_voce": True}
        with mock.patch("co.server.estado.calcular", return_value=perm):
            for enter in (True, False):
                r = self.cli.post("/api/voz/enviar", json={"tid": "tA", "texto": "sim", "enter": enter}).json()
                self.assertEqual(r, {"ok": False, "enter": False, "motivo": "permissao"})
        self.assertEqual(proc.escrito, [])

    def test_enviar_corta_texto_longo(self):
        proc = self._term("tA")
        self.cli.post("/api/voz/enviar", json={"tid": "tA", "texto": "a" * 5000})
        self.assertEqual(len(proc.escrito[0]), 2000)

    def test_enviar_aba_inexistente_ou_texto_vazio(self):
        self.assertEqual(self.cli.post("/api/voz/enviar", json={"tid": "nada", "texto": "x"}).status_code, 404)
        self._term("tB")
        self.assertEqual(self.cli.post("/api/voz/enviar", json={"tid": "tB", "texto": " \n "}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
