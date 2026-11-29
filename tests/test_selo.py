"""co/selo.py: selo numérico no botão da barra de tarefas (desenho puro + fila com Win32 falso)."""

from __future__ import annotations

import sys
import threading
import time
import unittest

from co import selo


def pixel(bgra: bytes, tam: int, x: int, y: int) -> tuple[int, int, int, int]:
    k = (y * tam + x) * 4
    b, g, r, a = bgra[k:k + 4]
    return r, g, b, a


class DesenhoTests(unittest.TestCase):
    def test_zero_nao_tem_selo(self):
        self.assertIsNone(selo.pixels_selo(0))
        self.assertIsNone(selo.pixels_selo(-3))
        self.assertEqual(selo.texto_selo(0), "")

    def test_teto_99(self):
        self.assertEqual(selo.texto_selo(7), "7")
        self.assertEqual(selo.texto_selo(150), "99")

    def test_disco_ambar_com_numero_escuro_e_cantos_transparentes(self):
        for n in (1, 8, 42, 99):
            for tam in (16, 20, 24, 32):
                with self.subTest(n=n, tam=tam):
                    px = selo.pixels_selo(n, tam)
                    self.assertEqual(len(px), tam * tam * 4)
                    self.assertEqual(pixel(px, tam, 0, 0)[3], 0, "canto fora do disco")
                    cores = {pixel(px, tam, x, y)[:3] for y in range(tam) for x in range(tam)
                             if pixel(px, tam, x, y)[3] == 255}
                    self.assertIn(selo.COR_DISCO, cores)
                    self.assertIn(selo.COR_NUMERO, cores, "o número aparece")

    def test_numeros_diferentes_desenham_diferente(self):
        desenhos = {selo.pixels_selo(n, 16) for n in range(1, 12)}
        self.assertEqual(len(desenhos), 11)

    def test_numero_fica_dentro_do_disco(self):
        tam = 16
        px = selo.pixels_selo(88, tam)
        for y in range(tam):
            for x in range(tam):
                r, g, b, a = pixel(px, tam, x, y)
                if (r, g, b) == selo.COR_NUMERO:
                    self.assertGreater(a, 0, f"algarismo fora do disco em {(x, y)}")


class W32Falso:
    def __init__(self, ok=True, iniciar=True):
        self.ok, self._iniciar = ok, iniciar
        self.icones: list[tuple[int, int]] = []
        self.sobreposicoes: list[tuple[int, int | None, str]] = []
        self.threads: set[str] = set()

    def iniciar(self):
        self.threads.add(threading.current_thread().name)
        return self._iniciar

    def tamanho(self):
        return 16

    def criar_icone(self, bgra, tam):
        self.icones.append((len(bgra), tam))
        return 1000 + len(self.icones)

    def sobrepor(self, hwnd, hicon, descricao):
        self.threads.add(threading.current_thread().name)
        self.sobreposicoes.append((hwnd, hicon, descricao))
        return self.ok


class SeloTests(unittest.TestCase):
    def novo(self, w=None, **kw):
        w = w or W32Falso()
        return selo.Selo(win32_fabrica=lambda: w, windows=True, sincrono=True, **kw), w

    def test_aplica_e_tira(self):
        s, w = self.novo()
        self.assertTrue(s.aplicar(5, 3, "3 aguardam você"))
        self.assertTrue(s.aplicar(5, 0))
        self.assertEqual(w.sobreposicoes, [(5, 1001, "3 aguardam você"), (5, None, "")])

    def test_mesmo_numero_nao_repete_e_icone_em_cache(self):
        s, w = self.novo()
        s.aplicar(5, 2)
        self.assertEqual(s.aplicar(5, 2), "repetido")
        s.aplicar(6, 2)  # outra janela, mesmo número: reaproveita o HICON
        self.assertEqual(len(w.icones), 1)
        self.assertEqual([x[:2] for x in w.sobreposicoes], [(5, 1001), (6, 1001)])

    def test_falha_tenta_de_novo_no_proximo_pedido(self):
        w = W32Falso(ok=False)
        s, _ = self.novo(w)
        self.assertEqual(s.aplicar(5, 2), "", "falhou: o front não marca como enviado")
        self.assertEqual(s.aplicar(5, 2), "", "o botão ainda não existia: o mesmo pedido vale de novo")
        self.assertEqual(len(w.sobreposicoes), 2, "tentou as duas vezes")
        self.assertEqual([x[2] for x in s.aplicados], [False, False])
        w.ok = True
        self.assertEqual(s.aplicar(5, 2), "ok")

    def test_forcar_reaplica_o_repetido(self):
        """Explorer reiniciado: o overlay se perdeu, o dedup diria "repetido"; o foco da janela força."""
        s, w = self.novo()
        s.aplicar(5, 2, "2")
        self.assertEqual(s.aplicar(5, 2, "2", forcar=True), "ok")
        self.assertEqual(len(w.sobreposicoes), 2)

    def test_descricao_nova_reenvia(self):
        """Troca de idioma: mesmo número, frase acessível nova."""
        s, w = self.novo()
        s.aplicar(5, 2, "2 precisam de você")
        self.assertEqual(s.aplicar(5, 2, "2 need you"), "ok")
        self.assertEqual(w.sobreposicoes[-1][2], "2 need you")

    def test_esquecer_libera_hwnd_reaproveitado(self):
        s, w = self.novo()
        s.aplicar(5, 2, "x")
        s.esquecer(5)
        self.assertEqual(s.aplicar(5, 2, "x"), "ok", "janela nova com o mesmo hwnd ganha o selo")
        self.assertEqual(len(w.sobreposicoes), 2)

    def test_taskbarlist_indisponivel_tenta_de_novo_depois(self):
        agora = [0.0]
        w = W32Falso(iniciar=False)
        s = selo.Selo(win32_fabrica=lambda: w, windows=True, sincrono=True, relogio=lambda: agora[0])
        s.aplicar(5, 2)
        self.assertTrue(s.falhou)
        agora[0] = selo.NOVA_TENTATIVA_S - 1
        self.assertEqual(s.aplicar(5, 2), "")
        w._iniciar = True
        agora[0] = selo.NOVA_TENTATIVA_S + 1
        self.assertEqual(s.aplicar(5, 2), "ok")
        self.assertFalse(s.falhou)

    def test_sem_taskbarlist_desiste_quieto(self):
        s, w = self.novo(W32Falso(iniciar=False))
        s.aplicar(5, 2)
        self.assertTrue(s.falhou)
        self.assertEqual(s.aplicar(5, 3), "")
        self.assertEqual(w.sobreposicoes, [])

    def test_sem_windows_ou_sem_hwnd_nao_faz_nada(self):
        s = selo.Selo(win32_fabrica=lambda: (_ for _ in ()).throw(AssertionError("win32")), windows=False)
        self.assertFalse(s.aplicar(5, 1))
        s2, w = self.novo()
        self.assertFalse(s2.aplicar(None, 1))
        self.assertFalse(s2.aplicar(0, 1))
        self.assertEqual(w.sobreposicoes, [])

    def test_falha_na_thread_repete_sozinha(self):
        """Modo real: o JS já recebeu "ok" (só enfileirado); a falha do SetOverlayIcon é repetida no Python."""
        w = W32Falso(ok=False)
        s = selo.Selo(win32_fabrica=lambda: w, windows=True)
        antes = selo.REPETIR_FALHA_S
        selo.REPETIR_FALHA_S = (0.05, 0.05)
        try:
            self.assertEqual(s.aplicar(9, 2, "2"), "ok")
            prazo = time.time() + 5
            while time.time() < prazo and len(s.aplicados) < 2:
                time.sleep(0.02)
            w.ok = True
            while time.time() < prazo and not (s.aplicados and s.aplicados[-1][2]):
                time.sleep(0.02)
        finally:
            selo.REPETIR_FALHA_S = antes
        self.assertTrue(s.aplicados[-1][2], "acabou aplicando sem o front pedir de novo")
        self.assertEqual(s.aplicar(9, 2, "2"), "repetido")

    def test_thread_propria_e_ultimo_pedido_vence(self):
        w = W32Falso()
        s = selo.Selo(win32_fabrica=lambda: w, windows=True)
        for n in (1, 2, 3):
            s.aplicar(9, n)
        prazo = time.time() + 5
        while time.time() < prazo and not (s.aplicados and s.aplicados[-1][1] == 3):
            time.sleep(0.02)
        self.assertEqual(s.aplicados[-1][:2], (9, 3))
        self.assertEqual(w.threads, {"cais-selo"}, "COM sempre na thread do selo")


@unittest.skipUnless(sys.platform == "win32", "Win32")
class Win32Tests(unittest.TestCase):
    def test_cria_icone_de_verdade(self):
        w = selo._Win32Selo()
        h = w.criar_icone(selo.pixels_selo(4, 16), 16)
        self.assertTrue(h)
        w.destruir_icone(h)


if __name__ == "__main__":
    unittest.main()
