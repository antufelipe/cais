from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from unittest import mock

from tests.base import TesteIsolado, WINDOWS
from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import repo, sessions


def linhas_ricas(titulo_ai=None, titulo_custom=None) -> list[dict]:
    linhas = [
        u("primeiro pedido", gitBranch="main"),
        a("ok", modelo="claude-sonnet-5", gitBranch="main"),
        {"type": "pr-link", "prNumber": 7, "prUrl": "https://github.com/org/repo/pull/7", "prRepository": "org/repo"},
        {"type": "cost-state", "totalCostUSD": 0.5, "totalLinesAdded": 3, "totalLinesRemoved": 1},
        u("segundo", gitBranch="intencao/x"),
        a("erro", modelo="<synthetic>", gitBranch="intencao/x"),
        a("sub", modelo="claude-haiku", gitBranch="outra", isSidechain=True),
        {"type": "cost-state", "totalCostUSD": 1.25, "totalLinesAdded": 40, "totalLinesRemoved": 12},
    ]
    if titulo_ai:
        linhas.append({"type": "ai-title", "aiTitle": titulo_ai})
    if titulo_custom:
        linhas.append({"type": "custom-title", "customTitle": titulo_custom})
    return linhas


class MetadadosTests(TesteIsolado):
    def test_contexto_do_transcript(self):
        t = self.tmp / "t.jsonl"
        escrever_jsonl(t, linhas_ricas())
        meta = sessions.ler_metadados(t)
        self.assertEqual(
            sessions.contexto(meta),
            {
                "git_branch": "intencao/x", "modelo": "claude-sonnet-5",
                "pr_url": "https://github.com/org/repo/pull/7", "pr_numero": 7,
                "custo_usd": 1.25, "linhas_mais": 40, "linhas_menos": 12, "n_prompts": 2,
            },
        )
        self.assertEqual(sessions.contexto(None), dict.fromkeys(
            ("git_branch", "modelo", "pr_url", "pr_numero", "custo_usd", "linhas_mais", "linhas_menos", "n_prompts")
        ))

    def test_precedencia_de_titulo(self):
        t = self.tmp / "t.jsonl"
        escrever_jsonl(t, linhas_ricas())
        self.assertEqual(sessions.titulo_automatico(sessions.ler_metadados(t)), "primeiro pedido")
        escrever_jsonl(t, linhas_ricas(titulo_ai="Título da IA"))
        self.assertEqual(sessions.titulo_automatico(sessions.ler_metadados(t)), "Título da IA")
        escrever_jsonl(t, linhas_ricas(titulo_ai="Título da IA", titulo_custom="Meu /rename"))
        self.assertEqual(sessions.titulo_automatico(sessions.ler_metadados(t)), "Meu /rename")


class SessoesComContextoTests(TesteApi):
    def test_campos_na_lista_e_titulo_manual_vence(self):
        propria = sessions.transcript_esperado(str(self.pasta_hub), "p")
        escrever_jsonl(propria, linhas_ricas(titulo_ai="Título da IA"))
        self.store.registrar_sessao("p", self.hid, transcript_path=str(propria))
        self.store.atualizar_sessao("p", titulo="primeiro pedido")  # o que o hook grava
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), "ext"), linhas_ricas())
        aberta = self.abrir()  # sem transcript ainda

        lista = {s["session_id"]: s for s in self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()}
        p = lista["p"]
        self.assertEqual((p["titulo"], p["titulo_manual"]), ("Título da IA", False), "ai-title vence o do hook")
        self.assertEqual((p["git_branch"], p["modelo"], p["pr_numero"], p["custo_usd"]), ("intencao/x", "claude-sonnet-5", 7, 1.25))
        self.assertEqual((p["linhas_mais"], p["linhas_menos"], p["n_prompts"]), (40, 12, 2))
        e = lista["ext"]
        self.assertEqual((e["origem"], e["pr_url"], e["n_prompts"], e["titulo"]), ("externa", "https://github.com/org/repo/pull/7", 2, "primeiro pedido"))
        vazia = lista[aberta["session_id"]]
        self.assertEqual(
            [vazia[k] for k in ("git_branch", "modelo", "pr_url", "custo_usd", "linhas_mais", "n_prompts")], [None] * 6
        )

        r = self.cli.put("/api/sessoes/p", json={"hub_id": self.hid, "titulo": "Do usuário"})
        self.assertEqual((r.json()["titulo"], r.json()["titulo_manual"]), ("Do usuário", True))
        escrever_jsonl(propria, [{"type": "custom-title", "customTitle": "rename"}], anexar=True)
        lista = {s["session_id"]: s for s in self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()}
        self.assertEqual(lista["p"]["titulo"], "Do usuário")  # por id: a ordem empata no mesmo segundo
        r = self.cli.put("/api/sessoes/p", json={"hub_id": self.hid, "titulo": ""})
        self.assertEqual((r.json()["titulo"], r.json()["titulo_manual"]), ("rename", False))


class AbrirExternoTests(TesteApi):
    def post(self, tipo, alvo):
        return self.cli.post("/api/abrir-externo", json={"tipo": tipo, "alvo": alvo})

    def test_url(self):
        self.assertEqual(self.post("url", "https://github.com/org/repo/pull/7").status_code, 200)
        for ruim in ("file:///C:/Windows", "javascript:alert(1)", "http://", "https://a b", "ftp://x", "notepad.exe"):
            self.assertEqual(self.post("url", ruim).status_code, 400, ruim)
        self.assertEqual(self.abertos_fora, [("url", "https://github.com/org/repo/pull/7")])

    def test_pasta_e_vscode_so_de_hub(self):
        sub = self.pasta_hub / "sub"
        sub.mkdir()
        self.assertEqual(self.post("pasta", str(self.pasta_hub)).status_code, 200)
        self.assertEqual(self.post("vscode", str(sub)).status_code, 200)
        self.assertEqual(self.post("pasta", str(self.tmp)).status_code, 403, "fora de qualquer hub")
        self.assertEqual(self.post("pasta", str(self.pasta_hub / "sub" / ".." / "..")).status_code, 403)
        self.assertEqual(self.post("pasta", str(self.pasta_hub / "nao-existe")).status_code, 400)
        self.assertEqual(self.post("pasta", "relativa").status_code, 400)
        perigosa = self.pasta_hub / "a&b"
        perigosa.mkdir()
        self.assertEqual(self.post("vscode", str(perigosa)).status_code, 400 if WINDOWS else 200)  # só o code.cmd passa pelo cmd.exe
        self.assertEqual(self.post("pasta", str(perigosa)).status_code, 200, "Explorer não passa por cmd.exe")
        self.assertEqual(self.post("shell", str(self.pasta_hub)).status_code, 400)
        self.assertEqual([t for t, _ in self.abertos_fora], ["pasta", "vscode", "pasta"] if WINDOWS else ["pasta", "vscode", "vscode", "pasta"])

    def test_vscode_ausente_501(self):
        def sem_code(tipo, alvo):
            raise FileNotFoundError("VS Code (`code`) não está no PATH.")

        self.app.state.abridor = sem_code
        self.assertEqual(self.post("vscode", str(self.pasta_hub)).status_code, 501)
