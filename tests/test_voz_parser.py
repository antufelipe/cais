"""Parser de voz (co/voz_parser.py): gabarito do protótipo, transcrições reais do Whisper e as correções.

Não exige as dependências opcionais da voz. O gabarito a 100% foi medido com rapidfuzz: sem ele,
esses testes são pulados e vale o fallback difflib (>= 90% do gabarito, sempre roda).
"""

from __future__ import annotations

import json
import unittest
from difflib import SequenceMatcher
from pathlib import Path

from tests import base  # noqa: F401 — põe a raiz no sys.path e isola a pasta de dados

from co import voz_parser
from co.voz_parser import interpretar, normalizar
from tests.voz_frases import ESTADO, F, F_NOVAS, NEGATIVAS

DADOS = Path(__file__).parent / "dados"
TEM_RAPIDFUZZ = voz_parser.MOTOR == "rapidfuzz"
so_rapidfuzz = unittest.skipUnless(TEM_RAPIDFUZZ, "rapidfuzz ausente (dependência opcional da voz)")


def _difflib(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() * 100.0


def confere(res: dict, intencao: str, alvo, texto) -> tuple[bool, bool]:
    """(acerto intenção+alvo, acerto também do texto da mensagem quando há texto esperado)."""
    ok = res["intencao"] == intencao and res["alvo"] == alvo
    if texto is None or intencao == "ditado":
        return ok, ok
    t = normalizar(res.get("texto") or "")
    return ok, ok and voz_parser.similaridade(t, normalizar(texto)) >= 80


class GabaritoTexto(unittest.TestCase):
    @so_rapidfuzz
    def test_frases(self):
        for fid, fala, intencao, alvo, texto in F:
            with self.subTest(fid=fid, fala=fala):
                res = interpretar(fala, ESTADO)
                ok, ok_txt = confere(res, intencao, alvo, texto)
                self.assertTrue(ok, f"{res}")
                self.assertTrue(ok_txt, f"texto: {res.get('texto')!r} != {texto!r}")

    @so_rapidfuzz
    def test_novas_e_negativas(self):
        for fid, fala, intencao, alvo, texto in F_NOVAS + NEGATIVAS:
            with self.subTest(fid=fid, fala=fala):
                res = interpretar(fala, ESTADO)
                self.assertTrue(confere(res, intencao, alvo, texto)[1], f"{res}")

    @so_rapidfuzz
    def test_variacoes_prefixo(self):
        for p in ("Caís", "Kais", "Cáis", "Ei Cais", "Cais.", "Kaiz", "Ok Cais"):
            with self.subTest(p=p):
                r = interpretar(f"{p}, abre o projeto Atlas", ESTADO)
                self.assertEqual((r["intencao"], r["alvo"]), ("ir_projeto", "Atlas"))

    @so_rapidfuzz
    def test_sigla_soletrada_e_erro_de_grafia(self):
        self.assertEqual(interpretar("Cais vai para a aba a p i", ESTADO)["alvo"], "API")
        self.assertEqual(interpretar("Cais abre o projeto Kiron", ESTADO)["alvo"], "Quíron")
        self.assertEqual(interpretar("Cais abre o projeto Splaine", ESTADO)["alvo"], "Spline")

    @so_rapidfuzz
    def test_erros_de_fronteira_do_stt(self):
        self.assertEqual(interpretar("Icais, esconde o bordo.", ESTADO)["alvo"], "fechar")
        self.assertEqual(interpretar("Cais, encerra a abaloge com Google.", ESTADO)["alvo"], "Login com Google")
        r = interpretar("Cais, abrir projetos plaines.", ESTADO)
        self.assertEqual((r["alvo"], r["precisa_confirmar"]), ("Spline", True))
        self.assertEqual(interpretar("Cais, Fesha a aba API", ESTADO)["intencao"], "fechar_aba")


class RegrasSeguranca(unittest.TestCase):
    """Valem com qualquer motor de similaridade (rapidfuzz ou difflib)."""

    def test_fechar_sempre_confirma(self):
        for fala in ("Cais, fecha a aba API", "Cais fecha esta aba"):
            self.assertTrue(interpretar(fala, ESTADO)["precisa_confirmar"])

    def test_enviar_sempre_previa(self):
        r = interpretar("Cais, manda para a aba API: roda tudo", ESTADO)
        self.assertEqual((r["intencao"], r["alvo"], r["texto"]), ("enviar_aba", "API", "roda tudo"))
        self.assertTrue(r["precisa_confirmar"])

    def test_prefixo_fraco_exige_comando_claro(self):
        r = interpretar("Casa, abre o projeto Atlas", ESTADO)
        self.assertEqual((r["intencao"], r["alvo"], r["precisa_confirmar"]), ("ir_projeto", "Atlas", True))
        self.assertEqual(interpretar("Casa abre o projeto Atlas", ESTADO)["intencao"], "ditado")  # sem pausa
        self.assertEqual(interpretar("Mais uma coisa, abre o projeto Atlas", ESTADO)["intencao"], "ditado")
        self.assertEqual(interpretar("Casa nova precisa de pintura", ESTADO)["intencao"], "ditado")

    def test_desconhecido_e_vazio(self):
        self.assertEqual(interpretar("Cais, faz um café", ESTADO)["intencao"], "desconhecido")
        self.assertEqual(interpretar("", ESTADO)["intencao"], "vazio")
        self.assertEqual(interpretar("   ", ESTADO)["intencao"], "vazio")

    def test_ditado_sem_prefixo(self):
        r = interpretar("Rode os testes e me diga o resultado.", ESTADO)
        self.assertEqual((r["intencao"], r["texto"], r["precisa_confirmar"]),
                         ("ditado", "Rode os testes e me diga o resultado.", False))

    def test_nova_conversa_agente(self):
        r = interpretar("Cais, nova conversa com o Codex no projeto Atlas", ESTADO)
        self.assertEqual((r["alvo"], r["agente"]), ("Atlas", "Codex"))

    def test_navegacao_executa_sem_confirmar(self):
        for fala, intencao, alvo in (("Cais, abre o projeto Atlas.", "ir_projeto", "Atlas"),
                                     ("Cais, vai para a aba Relatório mensal.", "ir_aba", "Relatório mensal"),
                                     ("Cais, abre o bordo.", "bordo", "abrir"),
                                     ("Cais, abre o painel.", "bordo", "abrir"),
                                     ("Cais, esconde o painel.", "bordo", "fechar"),
                                     ("Cais, quem precisa de mim?", "proxima_atencao", None)):
            with self.subTest(fala=fala):
                r = interpretar(fala, ESTADO)
                self.assertEqual((r["intencao"], r["alvo"], r["precisa_confirmar"]), (intencao, alvo, False))

    def test_forma_do_resultado(self):
        r = interpretar("Cais, abre o projeto Atlas", ESTADO)
        self.assertEqual(set(r), {"intencao", "alvo", "texto", "confianca", "precisa_confirmar", "agente",
                                  "prefixo", "nao_reconhecido"})

    def test_estado_vazio_nao_quebra(self):
        self.assertEqual(interpretar("Cais, abre o projeto Atlas", {})["intencao"], "desconhecido")
        self.assertEqual(interpretar("Cais, fecha esta aba", {})["intencao"], "fechar_aba")


class Correcoes(unittest.TestCase):
    """As duas correções que o relatório do protótipo descreveu e não aplicou."""

    def test_projeto_nao_reconhecido_nao_cai_no_atual(self):
        # n03 com ruído: "nova conversa no projeto Lab" saiu "…no projeto LED"
        r = interpretar("Cais, abre uma nova conversa no projeto LED.", ESTADO)
        self.assertEqual((r["intencao"], r["alvo"], r["nao_reconhecido"]), ("nova_conversa", None, "LED"))
        self.assertTrue(r["precisa_confirmar"])
        # sem nome nenhum continua sendo "no Projeto atual", sem aviso
        r = interpretar("Cais, nova conversa.", ESTADO)
        self.assertEqual((r["intencao"], r["alvo"], r["nao_reconhecido"]), ("nova_conversa", None, None))
        r = interpretar("Cais, nova conversa aqui", ESTADO)
        self.assertIsNone(r["nao_reconhecido"])

    def test_aba_nao_reconhecida_nao_fecha_a_atual(self):
        # f01: "fecha a aba API" saiu "Fesha ABAP"; f04: "encerra a avalô com Google"
        for fala, ouvido in (("Cais, fecha a aba Xpto Quimera.", "Xpto Quimera"),
                             ("Cais, encerra a avalô com Google.", "avalô com Google")):
            with self.subTest(fala=fala):
                r = interpretar(fala, ESTADO)
                self.assertEqual((r["intencao"], r["alvo"]), ("fechar_aba", None))
                self.assertEqual(r["nao_reconhecido"], ouvido)
        r = interpretar("Cais, fecha esta aba.", ESTADO)
        self.assertEqual((r["intencao"], r["alvo"], r["nao_reconhecido"]), ("fechar_aba", None, None))

    def test_dispara_a_aba_que_vira_envio_com_previa(self):
        # e03 (as duas vozes): "diz para a aba Migração do banco que…" saiu "dispara a aba…"
        r = interpretar("Cais, dispara a aba migração do banco que pode aplicar a migration em produção amanhã.",
                        ESTADO)
        self.assertEqual((r["intencao"], r["alvo"]), ("enviar_aba", "Migração do banco"))
        self.assertEqual(r["texto"], "pode aplicar a migration em produção amanhã")
        self.assertTrue(r["precisa_confirmar"])
        r = interpretar("Cais, vai para a aba API: roda os testes", ESTADO)
        self.assertEqual((r["intencao"], r["alvo"], r["texto"]), ("enviar_aba", "API", "roda os testes"))

    def test_ir_para_a_aba_continua_navegando(self):
        r = interpretar("Cais, vai para a aba Migração do banco.", ESTADO)
        self.assertEqual((r["intencao"], r["alvo"]), ("ir_aba", "Migração do banco"))
        # x03 fica com proxima_atencao (o "que" aqui não é mensagem)
        r = interpretar("Cais, vai para a próxima aba que está esperando.", ESTADO)
        self.assertEqual(r["intencao"], "proxima_atencao")


class Fallback(unittest.TestCase):
    def setUp(self) -> None:
        self._orig = voz_parser.similaridade
        voz_parser.similaridade = _difflib

    def tearDown(self) -> None:
        voz_parser.similaridade = self._orig

    def test_fallback_difflib_gabarito(self):
        acertos = sum(confere(interpretar(fala, ESTADO), i, a, t)[0] for _, fala, i, a, t in F)
        self.assertGreaterEqual(acertos / len(F), 0.9)

    def test_fallback_difflib_negativas_nao_viram_acao(self):
        """Nenhum ditado-armadilha executa ação sem confirmação, nem com difflib."""
        for _, fala, *_ in NEGATIVAS:
            with self.subTest(fala=fala):
                r = interpretar(fala, ESTADO)
                self.assertTrue(r["intencao"] == "ditado" or r["precisa_confirmar"], r)

    def test_ativar_rapidfuzz_sem_o_pacote(self):
        import builtins

        real = builtins.__import__

        def sem_rapidfuzz(nome, *a, **k):
            if nome.startswith("rapidfuzz"):
                raise ImportError(nome)
            return real(nome, *a, **k)

        motor = voz_parser.MOTOR
        builtins.__import__ = sem_rapidfuzz
        try:
            self.assertFalse(voz_parser.ativar_rapidfuzz())
        finally:
            builtins.__import__ = real
        self.assertEqual(voz_parser.MOTOR, motor, "sem o pacote nada muda")


class TranscricoesReais(unittest.TestCase):
    """Saída do Whisper base (4 threads, prompt com os nomes, VAD) gravada no protótipo."""

    def _acerto(self, conjunto: str, gabarito: list) -> tuple[float, list]:
        trans = json.loads((DADOS / f"voz_transcricoes_{conjunto}.json").read_text(encoding="utf-8"))
        gab = {fid: (i, a, t) for fid, _f, i, a, t in gabarito}
        erros, total = [], 0
        for fid, txt in trans.items():
            if fid not in gab:
                continue
            total += 1
            if not confere(interpretar(txt, ESTADO), *gab[fid])[0]:
                erros.append((fid, txt))
        return (total - len(erros)) / total, erros

    @so_rapidfuzz
    def test_acerto_principal(self):
        acerto, erros = self._acerto("principal", F)
        self.assertGreaterEqual(acerto, 0.95, erros)

    @so_rapidfuzz
    def test_acerto_holdout_e_ruido(self):
        holdout = [("h_" + fid, *resto) for fid, *resto in F] + F_NOVAS + NEGATIVAS
        acerto, erros = self._acerto("holdout", holdout)
        self.assertGreaterEqual(acerto, 0.9, erros)
        acerto, erros = self._acerto("ruido", F)
        self.assertGreaterEqual(acerto, 0.88, erros)

    def test_nenhuma_transcricao_executa_acao_errada_sem_confirmar(self):
        """Com o motor que houver: erro de intenção/alvo nunca executa direto (navega errado no máximo)."""
        holdout = [("h_" + fid, *resto) for fid, *resto in F] + F_NOVAS + NEGATIVAS
        perigosos = []
        for conjunto, gab in (("principal", F), ("holdout", holdout), ("ruido", F)):
            trans = json.loads((DADOS / f"voz_transcricoes_{conjunto}.json").read_text(encoding="utf-8"))
            g = {fid: (i, a, t) for fid, _f, i, a, t in gab}
            for fid, txt in trans.items():
                if fid not in g:
                    continue
                r = interpretar(txt, ESTADO)
                ok = confere(r, *g[fid])[0]
                # o que nunca pode sair sem prévia: enviar e fechar (e ditado que vira ação)
                if not ok and r["intencao"] in ("enviar_aba", "fechar_aba") and not r["precisa_confirmar"]:
                    perigosos.append((conjunto, fid, txt, r))
                if not ok and g[fid][0] == "ditado" and r["intencao"] != "ditado" and not r["precisa_confirmar"]:
                    perigosos.append((conjunto, fid, txt, r))
        self.assertEqual(perigosos, [])


if __name__ == "__main__":
    unittest.main()
