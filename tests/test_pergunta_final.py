"""Quando a última resposta termina numa pergunta (co/estado.py)."""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import estado, membros, sessions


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


    def test_so_a_pessoa_da_baixa_na_pergunta(self):
        arq = Path(tempfile.mkdtemp()) / "c.jsonl"
        uso = {"type": "assistant", "message": {"role": "assistant", "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {}}]}}
        volta = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]}}
        escrever_jsonl(arq, [u("melhora o nome"), a("Isto é rascunho, serve?"), uso, volta, a("Pronto.\n\nTroco para Painel?")])
        aberta = lambda: (estado.pergunta_aberta(arq) or {}).get("texto")  # noqa: E731
        self.assertEqual(aberta(), "Troco para Painel?")
        for outro in ("[OpenBot · Hal] chegou?", "[Cais · túnel] Mensagem de API (a1b2c3) para você: oi", "[Túnel] Mensagem de x: oi",
                      '<pasted_content id="d5">\n[OpenBot · Hal] longa', "<task-notification>\n<summary>fim</summary>"):
            escrever_jsonl(arq, [u(outro)], anexar=True)
            self.assertIsNone(aberta(), "o turno ainda não acabou")
            escrever_jsonl(arq, [a("Vejo isso?"), uso, volta, a("Chegou.")], anexar=True)
            self.assertEqual(aberta(), "Troco para Painel?", outro)
        escrever_jsonl(arq, [u("[OpenBot · Hal] e agora"), a("Publico hoje?")], anexar=True)
        self.assertEqual(aberta(), "Publico hoje?", "a mais nova vence")
        self.assertFalse(estado.de_outro('<pasted_content id="d5">\n[OpenBot · Hal] x\n</pasted_content>\npode seguir'), "colou e respondeu")
        escrever_jsonl(arq, [u("[Nome do botão] sim, troca"), a("Troquei.")], anexar=True)
        self.assertIsNone(aberta(), "a resposta da pessoa, mesmo a que sai da Torre com o nome do assunto, dá baixa")


class RespondendoTests(TesteApi):
    def test_a_resposta_a_caminho_nao_apaga_nem_repete_a_pergunta(self):
        """Respondida: sai de "espera você" e fica à parte até chegar. Não chegou: volta, com o texto na fila."""
        tid = self.abrir()["tid"]
        sid = self.app.state.terminais.obter(tid).lancamento.session_id
        agora = estado.iso(time.time())
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), sid), [u("faz", ts=agora), a("Pronto. Verde ou azul?", ts=agora)])
        self.hook(tid, "UserPromptSubmit", sid, prompt="faz")
        self.hook(tid, "Stop", sid, last_assistant_message="Pronto. Verde ou azul?")
        ver = lambda: [bool(self.terminais()[tid][k]) for k in ("pergunta", "respondendo")]  # noqa: E731
        fila = self.app.state.fila
        self.assertEqual(ver(), [True, False])
        fila.por(tid, "recado", de="ob:Hal")
        self.assertEqual(ver(), [True, False], "um bot não responde por você")
        mid = fila.por(tid, "Verde")["id"]
        self.assertEqual(ver(), [False, True])
        term = self.app.state.terminais.obter(tid)
        fila._escrever(term, fila._linha(mid))
        self.assertEqual((self.terminais()[tid]["estado"], ver()), ("trabalhando", [False, True]), "no terminal e sem confirmação: ainda a caminho")
        term.otimista = None
        fila._exec("UPDATE fila_mensagens SET situacao = 'retida', motivo = 'sem_confirmacao' WHERE id = ?", (mid,))
        self.assertEqual(ver(), [True, False])
        self.assertEqual([m["texto"] for m in self.terminais()[tid]["fila"]], ["recado", "Verde"])
        fila.por(tid, "Azul")
        self.assertEqual(ver(), [True, False], "presa atrás da retida, não está a caminho")
        fila.soltar(tid)
        self.assertEqual(ver(), [False, True])
        for m in fila.da_aba(tid):
            fila.tirar(tid, m["id"])
        self.assertEqual(ver(), [True, False])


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
