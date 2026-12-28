"""Voz do Cais (MVP): segurar uma tecla para falar, transcrever no próprio PC e entender o comando.

- Desligada (padrão), o custo é zero: este módulo só importa a biblioteca padrão; faster-whisper,
  sounddevice e numpy só entram quando a voz é ligada, e nenhuma thread fica rodando.
- Ligar instala sob demanda as dependências opcionais (`PACOTES`, com `pip install --target` numa
  pasta da pasta de dados do app, nunca no venv) e baixa o modelo base (~142 MB) de uma revisão fixa,
  com progresso e cancelamento. Se o venv já tiver os pacotes, usa os dele.
- A captura é do Python (sounddevice, 16 kHz mono, em memória: o áudio nunca vai para disco). A
  transcrição (faster-whisper base int8, VAD e prompt com os nomes vivos sempre ligados) roda na
  thread da requisição, fora do loop do servidor, com poucas threads de CPU.
- Sem LLM e sem rede depois do download: quem decide o comando é co/voz_parser.py.

Decisões medidas no protótipo de voz: base int8, beam 1, language="pt",
vad_filter=True, condition_on_previous_text=False, without_timestamps=True; áudio entra como numpy
(nunca caminho de arquivo: decode_audio quebra com av 19); fala com menos de 0,3 s é descartada.
"""

from __future__ import annotations

import gc
import hashlib
import importlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import config

# Dependências opcionais (as versões medidas juntas no Python 3.14 do protótipo).
PACOTES = ("faster-whisper==1.2.1", "sounddevice==0.5.6", "rapidfuzz==3.14.6")
MODULOS = ("faster_whisper", "sounddevice", "rapidfuzz")
# As mesmas três e tudo o que elas puxam, com versão e sha256 (packaging/travar.py --voz): o pip não escolhe nada
LOCK = Path(__file__).with_name("voz.lock")
PACOTES_MB = 310  # peso real em disco medido (site-packages); os downloads são ~70 MB de wheels
# Modelo base do CTranslate2, numa revisão fixa (tamanhos conferidos contra a cópia medida).
MODELO_NOME = "base"
MODELO_REPO = "Systran/faster-whisper-base"
MODELO_REVISAO = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
MODELO_ARQUIVOS: tuple[tuple[str, int], ...] = (
    ("config.json", 2309),
    ("tokenizer.json", 2203239),
    ("vocabulary.txt", 459861),
    ("model.bin", 145217532),
)
# sha256 de cada arquivo da revisão fixa (o do model.bin é o oid do LFS publicado pelo Hugging Face): o tamanho
# certo com o conteúdo errado (cache, proxy) não ganha o nome final
MODELO_SHA256: dict[str, str] = {
    "config.json": "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a",
    "tokenizer.json": "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    "vocabulary.txt": "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    "model.bin": "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
}
MODELO_URL = "https://huggingface.co/{repo}/resolve/{rev}/{arquivo}"
MARCA_PACOTES = ".cais-voz"  # dentro da pasta de pacotes: a lista instalada (instalação completa)

TAXA = 16000
MAX_FALA_S = 30.0  # janela do Whisper; a captura para sozinha aqui
MIN_FALA_S = 0.3  # menos que isso nem vai ao Whisper (só ruído)
ESCUTA_ORFA_S = MAX_FALA_S + 5  # sem "parar" (a tecla soltou fora da janela): o microfone fecha sozinho
PROMPT_MAX = 600  # caracteres: bem abaixo dos ~223 tokens que o faster-whisper guarda do prompt (ele corta o começo)
TECLAS = ("F9", "F8", "F4", "Pause", "ScrollLock")  # nenhuma é do terminal, do WebView2 ou de atalho do app
TECLA_PADRAO = "F9"

FASES = ("desligada", "instalando", "baixando", "carregando", "pronta", "erro")


class Cancelado(Exception):
    """O usuário cancelou a instalação ou o download."""


class ErroVoz(Exception):
    """Falha com mensagem para o usuário. `chave` é a do i18n (co/i18n.py), `detalhe` vai junto."""

    def __init__(self, chave: str, detalhe: str = "") -> None:
        super().__init__(f"{chave}: {detalhe}" if detalhe else chave)
        self.chave = chave
        self.detalhe = detalhe


class SemMicrofone(ErroVoz):
    def __init__(self, detalhe: str = "") -> None:
        super().__init__("voz.sem_microfone", detalhe)


# ---------------------------------------------------------------- pastas e verificação


def pasta_voz() -> Path:
    return config.data_dir() / "voz"


def pasta_pacotes(base: Path | None = None) -> Path:
    return (base or pasta_voz()) / "pacotes"


def pasta_modelo(base: Path | None = None) -> Path:
    return (base or pasta_voz()) / "modelos" / MODELO_NOME


def pacotes_no_venv() -> bool:
    """Os três módulos já existem no ambiente do app (sem importar nada)."""
    try:
        return all(importlib.util.find_spec(m) is not None for m in MODULOS)
    except (ImportError, ValueError):
        return False


def pacotes_na_pasta(pasta: Path) -> bool:
    """Instalação completa na pasta: a marca existe e lista exatamente os PACOTES de hoje."""
    try:
        return (pasta / MARCA_PACOTES).read_text(encoding="utf-8").split() == list(PACOTES)
    except OSError:
        return False


def limpar_restos(base: Path) -> None:
    """Apaga pastas temporárias de pip e `.part` de download deixados por uma preparação interrompida.
    Só com nenhuma outra preparação rodando (cada uma usa nomes únicos, mas estes são de todas)."""
    pac = pasta_pacotes(base)
    if pac.parent.is_dir():
        for x in pac.parent.glob(pac.name + ".tmp*"):
            shutil.rmtree(x, ignore_errors=True)
    mod = pasta_modelo(base)
    if mod.is_dir():
        for x in mod.glob("*.part"):
            try:
                x.unlink()
            except OSError:
                pass


def modelo_completo(pasta: Path) -> bool:
    try:
        return all((pasta / nome).stat().st_size == tam for nome, tam in MODELO_ARQUIVOS)
    except OSError:
        return False


def usar_pasta_pacotes(pasta: Path) -> None:
    """Põe a pasta de pacotes no FIM do sys.path: o que o app já tem (anyio, h11, click…) continua vindo do venv."""
    p = str(pasta)
    if pasta.is_dir() and p not in sys.path:
        sys.path.append(p)
    importlib.invalidate_caches()
    from . import voz_parser

    voz_parser.ativar_rapidfuzz()


# ---------------------------------------------------------------- instalação (pip --target)


def python_do_app() -> str:
    """O python.exe do venv (o app roda em pythonw.exe, que não tem console para o pip)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        irmao = exe.with_name("python.exe")
        if irmao.exists():
            return str(irmao)
    return str(exe)


def _resumo_pip(linha: str) -> str | None:
    """'Downloading ctranslate2-4.9.1-cp314-…whl (67.0 MB)' -> 'ctranslate2 (67.0 MB)'; 'Collecting x' -> 'x'."""
    linha = linha.strip()
    for prefixo in ("Downloading ", "Collecting ", "Using cached "):
        if linha.startswith(prefixo):
            resto = linha[len(prefixo):].strip()
            if " (from " in resto:
                resto = resto.split(" (from ", 1)[0]
            nome = resto.split()[0].rsplit("/", 1)[-1]
            if prefixo == "Collecting ":  # requisito: "huggingface-hub>=0.21", "tokenizers<1,>=0.13"
                m = re.match(r"[A-Za-z0-9_.\-]+", nome)
            else:  # arquivo: "ctranslate2-4.9.1-cp314-…whl"
                m = re.match(r"[A-Za-z0-9_.]+", nome)
            nome = m.group(0) if m else nome
            tam = resto[resto.rfind("("):] if prefixo != "Collecting " and resto.endswith(")") and "(" in resto else ""
            return f"{nome} {tam}".strip()
    if linha.startswith("Installing collected packages"):
        return ""  # a etapa longa (extrair ~300 MB): o front diz "instalando os arquivos"
    return None


def o_que_instalar() -> list[str]:
    """Os argumentos do pip. O lock vale para o Python do instalador (3.14, x64); rodando do código em outro Python,
    ficam as três versões fixas e o pip escolhe as dependências delas."""
    if sys.version_info[:2] == (3, 14) and sysconfig.get_platform() == "win-amd64":
        return ["--require-hashes", "--no-deps", "-r", str(LOCK)]
    return list(PACOTES)


class InstaladorPip:
    """`pip install --target <pasta>.tmp` com o que diz `o_que_instalar`; ao terminar bem, troca a pasta (nada fica pela metade)."""

    PACOTES_ESPERADOS = 28  # quantos pacotes a instalação puxa (para a barra; é estimativa)

    def __init__(self, comando: list[str] | None = None) -> None:
        self.comando = comando  # None = [python do app, -m, pip] (os testes trocam por um pip falso)
        self._proc: subprocess.Popen | None = None
        self._trava = threading.Lock()
        self._cancelado = False

    def cancelar(self) -> None:
        with self._trava:
            self._cancelado = True
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()  # só o pip que este instalador abriu
            except OSError:
                pass

    def __call__(self, destino: Path, progresso: Callable[[float, str], None]) -> None:
        # pasta temporária única por instalação: um cancelar seguido de religar não divide a pasta com o pip
        # anterior (o finally da thread antiga apagaria os arquivos do novo)
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=destino.name + ".tmp-", dir=destino.parent))
        cmd = [*(self.comando or [python_do_app(), "-m", "pip"]), "install", "--target", str(tmp),
               "--disable-pip-version-check", "--no-input", "--progress-bar", "off",
               "--only-binary", ":all:", *o_que_instalar()]  # só pacote pronto: nenhum código de instalação de terceiros roda aqui
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PIP_NO_INPUT="1", PYTHONUTF8="1")
        criacao = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cauda: list[str] = []
        n = 0
        try:
            with self._trava:
                if self._cancelado:
                    raise Cancelado()
                try:
                    self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                                  text=True, encoding="utf-8", errors="replace", env=env, creationflags=criacao)
                except OSError as e:
                    raise ErroVoz("voz.pip_falhou", str(e)) from e
            proc = self._proc
            assert proc.stdout is not None
            for linha in proc.stdout:
                cauda = (cauda + [linha.rstrip()])[-12:]
                resumo = _resumo_pip(linha)
                if resumo == "":
                    progresso(0.97, "")
                elif resumo:
                    if linha.lstrip().startswith(("Downloading", "Using cached")):
                        n += 1
                    progresso(min(0.95, n / self.PACOTES_ESPERADOS), resumo)
            rc = proc.wait()
            if self._cancelado:
                raise Cancelado()
            if rc != 0:
                detalhe = next((x for x in reversed(cauda) if x.strip().startswith("ERROR")), "") or (cauda[-1] if cauda else "")
                raise ErroVoz("voz.pip_falhou", detalhe.strip()[:300])
            shutil.rmtree(tmp / "bin", ignore_errors=True)  # programas de linha de comando dos pacotes: a voz não usa nenhum
            (tmp / MARCA_PACOTES).write_text("\n".join(PACOTES), encoding="utf-8")
            shutil.rmtree(destino, ignore_errors=True)
            os.replace(tmp, destino)
            progresso(1.0, "")
        finally:
            with self._trava:
                proc, self._proc = self._proc, None
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(5)
                if proc.stdout is not None:
                    proc.stdout.close()
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- download do modelo


class BaixadorModelo:
    """Baixa os arquivos do modelo (revisão fixa) em blocos, com progresso em bytes e cancelamento.

    Cada arquivo vai para `.part` e só ganha o nome final com o tamanho certo. O que já está completo
    não baixa de novo."""

    BLOCO = 256 * 1024

    def __init__(self, abrir: Callable[..., Any] | None = None, url: str = MODELO_URL) -> None:
        self.abrir = abrir or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))  # noqa: S310 — https fixo
        self.url = url
        self._cancelado = threading.Event()

    def cancelar(self) -> None:
        self._cancelado.set()

    def __call__(self, destino: Path, progresso: Callable[[int, int, str], None]) -> None:
        destino.mkdir(parents=True, exist_ok=True)
        total = sum(t for _, t in MODELO_ARQUIVOS)
        feito = 0
        for nome, tam in MODELO_ARQUIVOS:
            final = destino / nome
            if final.exists() and final.stat().st_size == tam:
                feito += tam
                progresso(feito, total, nome)
                continue
            fd, nome_parte = tempfile.mkstemp(prefix=nome + ".", suffix=".part", dir=destino)  # único: idem
            os.close(fd)
            parte = Path(nome_parte)
            soma = hashlib.sha256()
            url = self.url.format(repo=MODELO_REPO, rev=MODELO_REVISAO, arquivo=nome)
            req = urllib.request.Request(url, headers={"User-Agent": "cais-voz"})
            recebido = 0
            try:
                with self.abrir(req, timeout=30) as resp, open(parte, "wb") as f:
                    while True:
                        if self._cancelado.is_set():
                            raise Cancelado()
                        bloco = resp.read(self.BLOCO)
                        if not bloco:
                            break
                        f.write(bloco)
                        soma.update(bloco)
                        recebido += len(bloco)
                        progresso(feito + min(recebido, tam), total, nome)
            except Cancelado:
                parte.unlink(missing_ok=True)
                raise
            except OSError as e:  # URLError/HTTPError/timeout são OSError
                parte.unlink(missing_ok=True)
                raise ErroVoz("voz.download_falhou", f"{nome}: {e}") from e
            if recebido != tam:
                parte.unlink(missing_ok=True)
                raise ErroVoz("voz.download_falhou", f"{nome}: {recebido} != {tam} bytes")
            esperado = MODELO_SHA256.get(nome)
            if esperado and soma.hexdigest() != esperado:
                parte.unlink(missing_ok=True)
                raise ErroVoz("voz.download_falhou", f"{nome}: sha256 {soma.hexdigest()[:12]}… != {esperado[:12]}…")
            os.replace(parte, final)
            feito += tam


# ---------------------------------------------------------------- modelo e transcrição


def cpu_threads() -> int:
    """Poucas threads: metade dos núcleos, no máximo 4 (o protótipo mediu 0,60 s com 4 e 0,79 s com 2)."""
    return max(1, min(4, (os.cpu_count() or 2) // 2))


def carregar_modelo(pasta: Path):
    from faster_whisper import WhisperModel  # só com a voz ligada

    return WhisperModel(str(pasta), device="cpu", compute_type="int8", cpu_threads=cpu_threads(),
                        local_files_only=True)


def transcrever(modelo, audio, prompt: str | None = None) -> str:
    """`audio`: numpy float32 mono a 16 kHz (nunca um caminho de arquivo)."""
    segmentos, _info = modelo.transcribe(
        audio, language="pt", beam_size=1, vad_filter=True, initial_prompt=prompt or None,
        condition_on_previous_text=False, without_timestamps=True,
    )
    return " ".join(s.text.strip() for s in segmentos).strip()


def montar_prompt(abas: list[str], projetos: list[str], grupos: list[str], agentes: list[str] | None = None,
                  limite: int = PROMPT_MAX) -> str:
    """'Cais. Abas: … Projetos: … Grupos: …' com os nomes vivos, cortado em `limite` caracteres.

    O faster-whisper guarda só o FIM de um prompt longo; aqui o corte é nosso e tira itens do fim de cada
    lista, então "Cais" e as abas abertas (o mais dito) ficam sempre."""
    vistos: set[str] = set()

    def limpos(xs):
        out = []
        for x in xs or []:
            x = " ".join(str(x or "").split())
            if x and x.lower() not in vistos:
                vistos.add(x.lower())
                out.append(x)
        return out

    partes = [("Abas", limpos(abas)), ("Projetos", limpos(projetos)), ("Grupos", limpos(grupos)),
              ("Agentes", limpos(agentes))]
    texto = "Cais."
    for rotulo, nomes in partes:
        if not nomes:
            continue
        cabeca = f" {rotulo}:"
        if len(texto) + len(cabeca) + 1 + len(nomes[0]) + 1 > limite:
            break
        texto += cabeca
        for i, nome in enumerate(nomes):
            pedaco = (" " if i == 0 else ", ") + nome
            if len(texto) + len(pedaco) + 1 > limite:
                break
            texto += pedaco
        texto += "."
    return texto


# ---------------------------------------------------------------- captura


def aquecer_microfone() -> None:
    """Na preparação: importa o sounddevice e enumera os dispositivos (Pa_Initialize), para a 1ª fala não perder
    o começo (o "Cais") esperando por isso. Falha aqui não é erro: o ouvir() avisa se não houver microfone."""
    try:
        import sounddevice as sd

        sd.query_devices(kind="input")
    except Exception:  # noqa: BLE001
        pass


class GravadorSounddevice:
    """Captura do microfone padrão a 16 kHz mono, em memória, até MAX_FALA_S."""

    def __init__(self, taxa: int = TAXA, max_s: float = MAX_FALA_S) -> None:
        self.taxa = taxa
        self.max_amostras = int(taxa * max_s)
        self._blocos: list = []
        self._n = 0
        self._stream = None
        self._trava = threading.Lock()

    def iniciar(self) -> None:
        import sounddevice as sd  # só com a voz ligada

        try:
            dev = sd.query_devices(kind="input")
        except Exception as e:  # noqa: BLE001 — PortAudioError/ValueError: não há entrada padrão
            raise SemMicrofone(str(e)) from e
        if not dev:
            raise SemMicrofone()
        try:
            self._stream = sd.InputStream(samplerate=self.taxa, channels=1, dtype="float32", callback=self._cb)
            self._stream.start()
        except Exception as e:  # noqa: BLE001
            self._stream = None
            raise SemMicrofone(str(e)) from e

    def _cb(self, indata, frames, tempo, status) -> None:  # noqa: ARG002 — assinatura do sounddevice
        with self._trava:
            if self._n >= self.max_amostras:
                return
            self._blocos.append(indata[:, 0].copy())
            self._n += frames

    def _fechar(self) -> None:
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:  # noqa: BLE001
                pass

    def parar(self):
        import numpy as np

        self._fechar()
        with self._trava:
            blocos, self._blocos = self._blocos, []
        if not blocos:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(blocos)[: self.max_amostras].astype(np.float32, copy=False)

    def cancelar(self) -> None:
        self._fechar()
        with self._trava:
            self._blocos = []


# ---------------------------------------------------------------- gerenciador


class Voz:
    """Estado da voz no app (um por servidor, em app.state.voz). Tudo pesado é injetável para os testes."""

    def __init__(
        self,
        base: Path | None = None,
        *,
        instalador: Callable[[], Any] = InstaladorPip,
        baixador: Callable[[], Any] = BaixadorModelo,
        carregar: Callable[[Path], Any] = carregar_modelo,
        transcrever: Callable[..., str] = transcrever,
        gravador: Callable[[], Any] = GravadorSounddevice,
        no_venv: Callable[[], bool] = pacotes_no_venv,
        usar_pacotes: Callable[[Path], None] = usar_pasta_pacotes,
        aquecer: bool = True,
    ) -> None:
        self._base = base
        self._fab_instalador = instalador
        self._fab_baixador = baixador
        self._carregar = carregar
        self._transcrever = transcrever
        self._fab_gravador = gravador
        self._no_venv = no_venv
        self._usar_pacotes = usar_pacotes
        self._aquecer = aquecer
        self._trava = threading.RLock()
        self._trava_transcricao = threading.Lock()  # uma transcrição por vez (CPU)
        self.fase = "desligada"
        self.progresso: dict[str, Any] = {}
        self.erro: dict[str, str] | None = None
        self.modelo = None
        self._thread: threading.Thread | None = None
        self._threads: list[threading.Thread] = []  # preparações que ainda podem estar rodando (cancelar não espera)
        self._tarefa: Any = None  # instalador ou baixador em andamento (cancelável)
        self._cancelar = threading.Event()
        self._geracao = 0  # cada ligar/desligar invalida a preparação anterior
        self._gravador: Any = None
        self._abrindo = False  # ouvir() abrindo o microfone (fora da trava)
        self._escuta_inicio = 0.0
        self._timer_orfa: threading.Timer | None = None

    # -- pastas
    @property
    def base(self) -> Path:
        return self._base or pasta_voz()

    def instalada(self) -> dict[str, bool]:
        pac = self._no_venv() or pacotes_na_pasta(pasta_pacotes(self.base))
        return {"pacotes": pac, "modelo": modelo_completo(pasta_modelo(self.base))}

    def status(self) -> dict[str, Any]:
        with self._trava:
            return {
                "fase": self.fase,
                "progresso": dict(self.progresso),
                "erro": dict(self.erro) if self.erro else None,
                "ouvindo": self._gravador is not None,
                "instalada": self.instalada(),
                "tamanhos_mb": {"pacotes": PACOTES_MB, "modelo": round(sum(t for _, t in MODELO_ARQUIVOS) / 1e6)},
                "modelo": MODELO_NOME,
            }

    # -- ligar / desligar
    def ligar(self) -> None:
        """Começa a preparar (instalar, baixar, carregar) numa thread. Já pronta ou preparando: nada."""
        with self._trava:
            if self.fase in ("instalando", "baixando", "carregando", "pronta"):
                return
            self._geracao += 1
            ger = self._geracao
            self._cancelar = threading.Event()
            self.erro = None
            self.progresso = {}
            self.fase = "carregando"
            # sem preparação anterior ainda rodando (um cancelar recente), os restos de uma instalação
            # interrompida (app fechado no meio) podem ser apagados sem pisar em ninguém
            self._threads = [t for t in self._threads if t.is_alive()]
            sozinha = not self._threads
            self._thread = threading.Thread(target=self._preparar, args=(ger, self._cancelar, sozinha), name="voz-preparar", daemon=True)
            self._threads.append(self._thread)
            self._thread.start()

    def _viva(self, ger: int) -> bool:
        return ger == self._geracao

    def _definir(self, ger: int, **campos) -> None:
        with self._trava:
            if self._viva(ger):
                for k, v in campos.items():
                    setattr(self, k, v)

    def _preparar(self, ger: int, cancelar: threading.Event, sozinha: bool = False) -> None:
        try:
            base = self.base
            if sozinha:
                limpar_restos(base)
            if not self._no_venv():
                pasta = pasta_pacotes(base)
                if not pacotes_na_pasta(pasta):
                    self._definir(ger, fase="instalando", progresso={"etapa": "pacotes", "fracao": 0.0, "item": ""})
                    tarefa = self._fab_instalador()
                    with self._trava:
                        self._tarefa = tarefa
                    if cancelar.is_set():
                        raise Cancelado()
                    tarefa(pasta, lambda fr, item: self._definir(
                        ger, progresso={"etapa": "pacotes", "fracao": round(fr, 3), "item": item}))
                if cancelar.is_set():
                    raise Cancelado()
                self._usar_pacotes(pasta)
            else:
                self._usar_pacotes(pasta_pacotes(base))  # ativa o rapidfuzz do venv no parser
            modelo_dir = pasta_modelo(base)
            if not modelo_completo(modelo_dir):
                self._definir(ger, fase="baixando", progresso={"etapa": "modelo", "feito": 0, "total": 0, "item": ""})
                tarefa = self._fab_baixador()
                with self._trava:
                    self._tarefa = tarefa
                if cancelar.is_set():
                    raise Cancelado()
                tarefa(modelo_dir, lambda feito, total, item: self._definir(
                    ger, progresso={"etapa": "modelo", "feito": feito, "total": total, "item": item}))
            if cancelar.is_set():
                raise Cancelado()
            self._definir(ger, fase="carregando", progresso={"etapa": "carregar"})
            modelo = self._carregar(modelo_dir)
            if self._aquecer:
                try:
                    import numpy as np

                    self._transcrever(modelo, np.zeros(TAXA, dtype=np.float32), None)  # carrega o VAD agora
                except Exception:  # noqa: BLE001 — aquecer é só para a 1ª fala ser rápida
                    pass
                aquecer_microfone()
            with self._trava:
                if not self._viva(ger) or cancelar.is_set():
                    return
                self.modelo = modelo
                self.fase = "pronta"
                self.progresso = {}
        except Cancelado:
            self._definir(ger, fase="desligada", progresso={})
        except ErroVoz as e:
            self._definir(ger, fase="erro", progresso={}, erro={"chave": e.chave, "detalhe": e.detalhe})
        except Exception as e:  # noqa: BLE001 — nunca derruba o servidor
            self._definir(ger, fase="erro", progresso={}, erro={"chave": "voz.falhou", "detalhe": f"{type(e).__name__}: {e}"[:300]})
        finally:
            with self._trava:
                if self._viva(ger):
                    self._tarefa = None

    def cancelar(self) -> None:
        """Cancela a instalação/download em andamento (volta a 'desligada')."""
        with self._trava:
            self._cancelar.set()
            tarefa = self._tarefa
            preparando = self.fase in ("instalando", "baixando", "carregando")
        if tarefa is not None and hasattr(tarefa, "cancelar"):
            tarefa.cancelar()
        if preparando:
            with self._trava:
                self._geracao += 1  # a thread que ainda volta não muda mais nada
                self.fase = "desligada"
                self.progresso = {}
                self._tarefa = None

    def desligar(self) -> None:
        """Cancela o que estiver em andamento, fecha o microfone e solta o modelo."""
        self.cancelar()
        self.cancelar_escuta()
        with self._trava:
            self._geracao += 1
            self.modelo = None
            self.fase = "desligada"
            self.progresso = {}
            self.erro = None
        gc.collect()

    def aguardar(self, timeout: float = 10.0) -> None:
        """Testes: espera a thread de preparação terminar."""
        t = self._thread
        if t is not None:
            t.join(timeout)

    # -- escuta
    def ouvir(self) -> None:
        """Abre o microfone. A abertura (PortAudio) roda fora da trava: o GET /api/voz não espera por ela."""
        with self._trava:
            if self.fase != "pronta":
                raise ErroVoz("voz.nao_pronta")
            if self._gravador is not None or self._abrindo:
                return  # já ouvindo (tecla repetida)
            self._abrindo = True
            ger = self._geracao
        try:
            g = self._fab_gravador()
            g.iniciar()  # SemMicrofone sobe daqui
        except BaseException:
            with self._trava:
                self._abrindo = False
            raise
        with self._trava:
            self._abrindo = False
            if self.fase != "pronta" or ger != self._geracao:  # desligada enquanto abria
                g.cancelar()
                raise ErroVoz("voz.nao_pronta")
            self._gravador = g
            self._escuta_inicio = time.monotonic()
            self._timer_orfa = threading.Timer(ESCUTA_ORFA_S, self._escuta_orfa, args=(g,))
            self._timer_orfa.daemon = True
            self._timer_orfa.start()

    def _escuta_orfa(self, g) -> None:
        with self._trava:
            if self._gravador is not g:
                return
            self._gravador = None
        g.cancelar()

    def _soltar_gravador(self):
        with self._trava:
            g, self._gravador = self._gravador, None
            t, self._timer_orfa = self._timer_orfa, None
        if t is not None:
            t.cancel()
        return g

    def cancelar_escuta(self) -> None:
        g = self._soltar_gravador()
        if g is not None:
            g.cancelar()

    def parar(self, prompt: str | None = None) -> dict[str, Any]:
        """Para de ouvir e transcreve (bloqueia ~0,6 s: chamar fora do loop do servidor)."""
        g = self._soltar_gravador()
        if g is None:
            raise ErroVoz("voz.nao_ouvindo")
        audio = g.parar()
        dur = len(audio) / TAXA
        if dur < MIN_FALA_S:
            return {"texto": "", "duracao_s": round(dur, 2), "latencia_s": 0.0}
        modelo = self.modelo
        if modelo is None:
            raise ErroVoz("voz.nao_pronta")
        t0 = time.perf_counter()
        with self._trava_transcricao:
            texto = self._transcrever(modelo, audio, prompt)
        return {"texto": texto, "duracao_s": round(dur, 2), "latencia_s": round(time.perf_counter() - t0, 3)}

    def transcrever_audio(self, audio, prompt: str | None = None) -> str:
        """Transcreve um áudio já em memória (testes e diagnóstico; nunca lê arquivo por caminho)."""
        if self.modelo is None:
            raise ErroVoz("voz.nao_pronta")
        with self._trava_transcricao:
            return self._transcrever(self.modelo, audio, prompt)


# ---------------------------------------------------------------- nomes vivos -> comando com ids


def _nomes(itens: list[dict], campo: str) -> list[str]:
    vistos: list[str] = []
    for x in itens:
        n = " ".join(str(x.get(campo) or "").split())
        if n and n not in vistos:
            vistos.append(n)
    return vistos


def interpretar_com_ids(texto: str, vivos: dict[str, list[dict]], aba_ativa: str | None = None) -> dict[str, Any]:
    """Roda o parser sobre os nomes vivos e devolve o comando com os ids do alvo.

    vivos = {"projetos": [{id, nome}], "abas": [{tid, titulo, hub_id}], "grupos": [{id, nome}],
             "agentes": [{id, nome}]}.
    Acrescenta `alvo_id` (hub_id, tid ou id do grupo), `alvos` (todos os ids com aquele nome) e `agente_id`.
    Nome repetido (duas abas com o mesmo título) nunca escolhe sozinho: `alvo_id` fica None, `alvos` lista os
    candidatos e `precisa_confirmar` vira True.
    """
    from . import voz_parser

    projetos = vivos.get("projetos") or []
    abas = vivos.get("abas") or []
    grupos = vivos.get("grupos") or []
    agentes = vivos.get("agentes") or []
    estado = {"projetos": _nomes(projetos, "nome"), "abas": _nomes(abas, "titulo"),
              "grupos": _nomes(grupos, "nome"), "agentes": _nomes(agentes, "nome")}
    r = voz_parser.interpretar(texto, estado)
    r["alvo_id"] = None
    r["alvos"] = []
    r["agente_id"] = None
    alvo = r.get("alvo")
    intencao = r.get("intencao")

    def casar(itens, campo, chave):
        return [x.get(chave) for x in itens if " ".join(str(x.get(campo) or "").split()) == alvo]

    if alvo:
        if intencao in ("ir_projeto", "nova_conversa"):
            r["alvos"] = casar(projetos, "nome", "id")
        elif intencao in ("ir_aba", "enviar_aba", "fechar_aba"):
            r["alvos"] = casar(abas, "titulo", "tid")
        elif intencao == "alternar_grupo":
            r["alvos"] = casar(grupos, "nome", "id")
        if len(r["alvos"]) == 1:
            r["alvo_id"] = r["alvos"][0]
        elif len(r["alvos"]) > 1:
            r["precisa_confirmar"] = True
    elif intencao == "fechar_aba" and not r.get("nao_reconhecido") and aba_ativa:
        # "fecha esta aba": a aba em foco (sempre com prévia, já marcada pelo parser)
        r["alvo_id"] = aba_ativa
        r["alvos"] = [aba_ativa]
    if r.get("agente"):
        ids = [a.get("id") for a in agentes if a.get("nome") == r["agente"]]
        r["agente_id"] = ids[0] if ids else None
    r["motor"] = voz_parser.MOTOR
    return r
