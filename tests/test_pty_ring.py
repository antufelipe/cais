"""Anel de replay do terminal, marcador de fim (caminho rápido) e ponte thread→asyncio."""

from __future__ import annotations

import asyncio
import random
import re
import threading
import unittest
from collections import deque
from unittest import mock

from co import launcher, pty_bridge
from co.pty_bridge import Terminal, aparar, inicio_seguro, ponte_async

# Um replay "começa no meio" se o primeiro caractere é continuação de CSI/OSC.
_SEQ = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def _term(modo="novo") -> Terminal:
    lanc = launcher.Lancamento(argv=[], cwd=".", env={}, session_id="s", modo=modo)
    return Terminal(tid="t", hub_id=1, titulo="x", lancamento=lanc, proc=None, criado_em=0.0)


def _fluxo(n: int, semente: int = 7) -> str:
    rnd = random.Random(semente)
    partes = []
    for i in range(n):
        r = rnd.random()
        if r < 0.3:
            partes.append(f"\x1b[{rnd.randint(0, 107)};{rnd.randint(1, 9)}m")
        elif r < 0.4:
            partes.append(f"\x1b]0;título {i} ação\x1b\\")  # OSC com ST
        elif r < 0.45:
            partes.append(f"\x1b]633;outro;{i}\x07")  # OSC com BEL
        elif r < 0.55:
            partes.append("\r\n")
        elif r < 0.6:
            partes.append(f"\x1b[{rnd.randint(1, 40)};{rnd.randint(1, 120)}H")
        else:
            partes.append("texto " * rnd.randint(1, 6))
    return "".join(partes)


def _comeca_limpo(texto_total: str, replay: str) -> bool:
    """O replay é um sufixo do fluxo que começa numa fronteira de sequência (não dentro de uma)."""
    if not replay:
        return True
    inicio = len(texto_total) - len(replay)
    if texto_total[inicio:] != replay:
        return False
    for m in _SEQ.finditer(texto_total):
        if m.start() < inicio < m.end():
            return False
    return True


class InicioSeguroTests(unittest.TestCase):
    def test_casos(self):
        self.assertEqual(inicio_seguro("abc\x1b[0m"), 3)
        self.assertEqual(inicio_seguro("1;31mtexto\nmais"), 11)
        self.assertEqual(inicio_seguro("titulo\x1b\\depois\x1b[1m"), 14, "ESC \\ é ST: não inicia sequência")
        self.assertEqual(inicio_seguro("sem nada"), -1)
        self.assertEqual(inicio_seguro("fim\x1b"), -1, "ESC no fim: não dá para saber")
        self.assertEqual(inicio_seguro("\x1b[2J"), 0)
        self.assertEqual(inicio_seguro("a\nb\x1b[m"), 2)


class AnelTests(unittest.TestCase):
    def test_nunca_passa_do_maximo_nem_comeca_no_meio(self):
        for semente in range(12):
            total = _fluxo(3000, semente)
            rnd = random.Random(semente)
            maximo = rnd.choice([200, 1000, 4096])
            buf: deque = deque()
            tam = 0
            i = 0
            while i < len(total):
                n = rnd.randint(1, 300)
                buf.append(total[i:i + n])
                tam = aparar(buf, tam + n if i + n <= len(total) else tam + len(total) - i, maximo)
                i += n
                replay = "".join(buf)
                self.assertEqual(tam, len(replay))
                self.assertLessEqual(tam, maximo)
                self.assertTrue(_comeca_limpo(total[:i], replay), (semente, i, replay[:30]))

    def test_pedaco_unico_enorme(self):
        buf = deque(["x" * 100 + "\x1b[31m" + "y" * 50 + "\n" + "z" * 900])
        tam = aparar(buf, 100 + 5 + 50 + 1 + 900, 1000)
        replay = "".join(buf)
        self.assertLessEqual(tam, 1000)
        self.assertEqual(tam, len(replay))
        self.assertTrue(replay.startswith("\x1b[31m") or replay.startswith("z"), replay[:10])

    def test_sem_corte_quando_cabe(self):
        buf = deque(["1;31mabc"])
        self.assertEqual(aparar(buf, 8, 100), 8)
        self.assertEqual(list(buf), ["1;31mabc"], "sem descarte não mexe no começo")

    def test_terminal_publicar_respeita_scrollback(self):
        t = _term()
        total = _fluxo(60000, 3)
        self.assertGreater(len(total), pty_bridge.SCROLLBACK_MAX, "o teste precisa estourar o anel")
        for i in range(0, len(total), 777):
            t._publicar(total[i:i + 777])
        replay = t.assinar(lambda d: None)
        self.assertLessEqual(len(replay), pty_bridge.SCROLLBACK_MAX)
        self.assertEqual(t.tamanho_buffer, len(replay))
        self.assertTrue(_comeca_limpo(total, replay))
        self.assertEqual(t.cauda_buffer(50), total[-50:])


class MarcadorRapidoTests(unittest.TestCase):
    def test_prefixo_partido_entre_leituras(self):
        for corte in range(1, len("\x1b]633;co-claude-fim;1\x07")):
            m = "\x1b]633;co-claude-fim;1\x07"
            t = _term()
            t.ver_marcador("saída longa " * 20 + m[:corte], agora=1.0)
            self.assertIsNone(t.claude_sumiu_em, corte)
            t.ver_marcador(m[corte:] + "PS C:\\> ", agora=2.0)
            self.assertEqual((t.claude_sumiu_em, t.claude_codigo), (2.0, 1), corte)

    def test_caminho_rapido_nao_usa_regex(self):
        t = _term()
        with mock.patch.object(pty_bridge, "_MARCADOR") as rx:
            t.ver_marcador("\x1b[31mtexto comum\x1b[0m" * 100)
        rx.finditer.assert_not_called()
        self.assertEqual(len(t._cauda), pty_bridge._CAUDA_MARCADOR)

    def test_leitura_grande(self):
        self.assertEqual(pty_bridge.TAMANHO_LEITURA, 65536)


class PonteRajadaTests(unittest.TestCase):
    def test_uma_volta_no_loop_por_rajada_e_ordem(self):
        async def cenario():
            loop = asyncio.get_running_loop()
            fila: asyncio.Queue = asyncio.Queue()
            chamadas = []
            original = loop.call_soon_threadsafe

            def contar(*a, **k):
                chamadas.append(1)
                return original(*a, **k)

            with mock.patch.object(loop, "call_soon_threadsafe", side_effect=contar):
                cb = ponte_async(loop, fila)
                pronto = threading.Event()

                def leitora():
                    for i in range(200):
                        cb(f"{i},")
                    cb(None)
                    pronto.set()

                th = threading.Thread(target=leitora)
                th.start()
                th.join()
                saida = []
                while True:
                    item = await asyncio.wait_for(fila.get(), 2)
                    if item is None:
                        break
                    saida.append(item)
            return chamadas, saida

        chamadas, saida = asyncio.run(cenario())
        self.assertEqual("".join(saida), "".join(f"{i}," for i in range(200)))
        self.assertEqual(len(chamadas), 1, "a rajada inteira numa só volta do loop")
        self.assertEqual(len(saida), 1)

    def test_texto_depois_do_fim_nao_passa_na_frente(self):
        async def cenario():
            loop = asyncio.get_running_loop()
            fila: asyncio.Queue = asyncio.Queue()
            cb = ponte_async(loop, fila)
            cb("a")
            cb("b")
            cb(None)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            itens = []
            while not fila.empty():
                itens.append(fila.get_nowait())
            return itens

        self.assertEqual(asyncio.run(cenario()), ["ab", None])

    def test_loop_fechado_nao_explode(self):
        loop = asyncio.new_event_loop()
        fila: asyncio.Queue = asyncio.Queue()
        loop.close()
        cb = ponte_async(loop, fila)
        cb("x")  # não levanta


if __name__ == "__main__":
    unittest.main()
