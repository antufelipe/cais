"""Quando a última resposta termina numa pergunta (co/estado.py)."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.fakes import a, escrever_jsonl, u

from co import estado, membros


class PerguntaTests(unittest.TestCase):
    def test_so_o_fim_da_resposta_conta(self):
        for texto, esperado in {
            "Pronto.\n\nQuer que eu **publique** agora?": "Quer que eu publique agora?",
            "Qual prefere?\n- azul\n- verde": "Qual prefere?",
            "Qual prefere?\n\n1. azul\n2. verde": "Qual prefere?",
            "Por que falhou? Porque o disco encheu. Corrigi.": None,
            "O que mudou?\n\nNada que você precise fazer.": None,
            "## O que mudou?\n- a cor": None,
            "Rode assim:\n```\nls ?\n```": None,
            "- **Posso apagar?**": "Posso apagar?",
            "": None, None: None,
        }.items():
            self.assertEqual(estado.pergunta_final(texto), esperado, texto)

    def test_resposta_so_de_turno_acabado(self):
        arq = Path(tempfile.mkdtemp()) / "c.jsonl"
        escrever_jsonl(arq, [u("oi"), a("Olá")])
        self.assertEqual(estado.resposta_final(arq)["texto"], "Olá")
        escrever_jsonl(arq, [{"type": "frame-link"}, u("e agora?")], anexar=True)
        self.assertIsNone(estado.resposta_final(arq))
        # compactada depois de terminar: o resumo e os anexos no fim não escondem a resposta
        escrever_jsonl(arq, [a("Feito"), {**u("This session is being continued…"), "isCompactSummary": True},
                             {"type": "attachment", "x": "y" * 300_000}], anexar=True)
        self.assertEqual(estado.resposta_final(arq)["texto"], "Feito")
        # um ajuste (/model) depois da resposta não é pedido; "/goal …" com texto é
        cmd = lambda nome, args: u(f"<command-name>/{nome}</command-name><command-args>{args}</command-args>")  # noqa: E731
        escrever_jsonl(arq, [cmd("model", "opus"), u("<local-command-stdout>Set model</local-command-stdout>")], anexar=True)
        self.assertEqual(estado.resposta_final(arq)["texto"], "Feito")
        escrever_jsonl(arq.with_name("b.jsonl"), [a("Feito"), u('<pasted_content id="x">erro na linha 3</pasted_content>')])
        self.assertIsNone(estado.resposta_final(arq.with_name("b.jsonl")), "texto colado é pedido")
        escrever_jsonl(arq, [cmd("goal", "arrume a fila de mensagens")], anexar=True)
        self.assertIsNone(estado.resposta_final(arq))
        self.assertIsNone(estado.resposta_final(arq.with_name("nao-existe.jsonl")))


class AtalhoTests(unittest.TestCase):
    """O cais.cmd de verdade: o cmd do Windows entrega só a primeira linha de um argumento."""

    def rodar(self, *args: str) -> tuple[int, str]:
        pasta = Path(tempfile.mkdtemp())
        atalho = membros.gravar_atalho(pasta)
        r = subprocess.run([str(atalho), *args], capture_output=True, encoding="utf-8", timeout=60)
        return r.returncode, r.stdout + r.stderr

    @unittest.skipUnless(os.name == "nt", "cmd.exe")
    def test_varias_linhas_recusa_em_vez_de_cortar(self):
        cod, texto = self.rodar("escrever", "tid=a1b2c3", "texto=primeira\nsegunda")
        self.assertEqual(cod, 2)
        self.assertIn("texto=-", texto)
        cod, texto = self.rodar("escrever", "tid!x=1")  # uma linha passa, e o "!" chega inteiro
        self.assertEqual(cod, 2)
        self.assertIn("tid!x", texto)


if __name__ == "__main__":
    unittest.main()
