"""Painel de arquivos: extração dos Edit/Write do transcript, rota e abrir arquivo no VS Code."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from tests.base import TesteIsolado, WINDOWS
from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import repo, sessions


def uso(tid, nome, ts="2026-09-29T10:01:00Z", cwd=None, **entrada) -> dict:
    linha = {
        "type": "assistant",
        "timestamp": ts,
        "message": {"model": "claude-opus-5-5", "content": [{"type": "tool_use", "id": tid, "name": nome, "input": entrada}]},
    }
    if cwd:
        linha["cwd"] = cwd
    return linha


def resultado(tid, erro=False, ts="2026-09-29T10:01:05Z") -> dict:
    bloco = {"type": "tool_result", "tool_use_id": tid, "content": "ok"}
    if erro:
        bloco["is_error"] = True
    return {"type": "user", "timestamp": ts, "message": {"content": [bloco]}}


class ExtracaoTests(TesteIsolado):
    def test_redutor_conta_edicoes_e_ignora_erros_e_outras_ferramentas(self):
        base = str(self.pasta_hub)
        arq = os.path.join(base, "co", "store.py")
        novo = os.path.join(base, "docs", "novo.md")
        nb = os.path.join(base, "nb.ipynb")
        linhas = [
            u("pedido"),
            uso("t1", "Edit", ts="2026-09-29T10:01:00Z", file_path=arq, old_string="a", new_string="b"),
            resultado("t1"),
            uso("t2", "Write", ts="2026-09-29T10:02:00Z", file_path=novo, content="x"),
            resultado("t2"),
            uso("t3", "MultiEdit", ts="2026-09-29T10:03:00Z", file_path=arq, edits=[]),
            resultado("t3"),
            uso("t4", "Edit", ts="2026-09-29T10:04:00Z", file_path=os.path.join(base, "negado.py")),
            resultado("t4", erro=True),
            uso("t5", "Read", file_path=os.path.join(base, "lido.py")),
            resultado("t5"),
            uso("t6", "NotebookEdit", ts="2026-09-29T10:05:00Z", notebook_path=nb, new_source="x"),
            resultado("t6"),
            a("pronto"),
        ]
        acc = sessions.extrair_arquivos(linhas)
        por_caminho = {v["caminho"]: v for v in acc["arquivos"].values()}
        self.assertEqual(set(por_caminho), {os.path.normpath(arq), os.path.normpath(novo), os.path.normpath(nb)})
        self.assertEqual(por_caminho[os.path.normpath(arq)]["edicoes"], 2)
        self.assertEqual(por_caminho[os.path.normpath(arq)]["ferramentas"], ["Edit", "MultiEdit"])
        self.assertEqual(por_caminho[os.path.normpath(arq)]["ultimo_em"], "2026-09-29T10:03:00Z")
        self.assertTrue(por_caminho[os.path.normpath(novo)]["criado"])
        self.assertFalse(por_caminho[os.path.normpath(arq)]["criado"])
        self.assertEqual(acc["pendentes"], {})

    def test_caminho_relativo_usa_o_cwd_da_linha(self):
        acc = sessions.extrair_arquivos([uso("t1", "Edit", cwd=str(self.pasta_hub), file_path="src/a.py"), resultado("t1")])
        (item,) = acc["arquivos"].values()
        self.assertEqual(item["caminho"], os.path.normpath(os.path.join(str(self.pasta_hub), "src", "a.py")))

    def test_arquivos_tocados_relativo_ordem_e_fora_do_projeto(self):
        t = self.tmp / "t.jsonl"
        base = str(self.pasta_hub)
        fora = str(self.tmp / "outro" / "x.py")
        escrever_jsonl(t, [
            uso("t1", "Edit", ts="2026-09-29T10:01:00Z", file_path=os.path.join(base, "co", "a.py")), resultado("t1"),
            uso("t2", "Write", ts="2026-09-29T10:09:00Z", file_path=fora), resultado("t2"),
        ])
        itens = sessions.arquivos_tocados(t, base)
        self.assertEqual([i["nome"] for i in itens], ["x.py", "a.py"], "mais recente primeiro")
        a_py = itens[1]
        self.assertEqual((a_py["relativo"], a_py["pasta"], a_py["dentro_do_projeto"]), ("co/a.py", "co", True))
        self.assertFalse(itens[0]["dentro_do_projeto"])

    def test_incremental_resultado_em_leitura_posterior(self):
        t = self.tmp / "t.jsonl"
        arq = os.path.join(str(self.pasta_hub), "a.py")
        escrever_jsonl(t, [uso("t1", "Edit", file_path=arq), uso("t2", "Edit", file_path=os.path.join(str(self.pasta_hub), "b.py"))])
        self.assertEqual(sessions.arquivos_tocados(t, str(self.pasta_hub)), [], "sem resultado ainda: pendente")
        escrever_jsonl(t, [resultado("t1"), resultado("t2", erro=True)], anexar=True)
        itens = sessions.arquivos_tocados(t, str(self.pasta_hub))
        self.assertEqual([(i["nome"], i["edicoes"]) for i in itens], [("a.py", 1)])
        escrever_jsonl(t, [uso("t3", "Edit", file_path=arq), resultado("t3")], anexar=True)
        self.assertEqual(sessions.arquivos_tocados(t, str(self.pasta_hub))[0]["edicoes"], 2)
        # reescrito menor: relê do zero
        escrever_jsonl(t, [uso("t9", "Write", file_path=arq), resultado("t9")])
        itens = sessions.arquivos_tocados(t, str(self.pasta_hub))
        self.assertEqual((itens[0]["edicoes"], itens[0]["criado"]), (1, True))

    def test_linha_incompleta_fica_para_a_proxima_leitura(self):
        t = self.tmp / "t.jsonl"
        arq = os.path.join(str(self.pasta_hub), "a.py")
        escrever_jsonl(t, [uso("t1", "Edit", file_path=arq)])
        with open(t, "a", encoding="utf-8") as fh:
            fh.write('{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"')
        self.assertEqual(sessions.arquivos_tocados(t, str(self.pasta_hub)), [])
        with open(t, "a", encoding="utf-8") as fh:
            fh.write('}]}}\n')
        self.assertEqual(len(sessions.arquivos_tocados(t, str(self.pasta_hub))), 1)


class RotaArquivosTests(TesteApi):
    def test_rota_com_contexto_e_conversa_sem_transcript(self):
        base = str(self.pasta_hub)
        transcript = sessions.transcript_esperado(base, "s1")
        escrever_jsonl(transcript, [
            u("pedido", gitBranch="main"),
            uso("t1", "Edit", file_path=os.path.join(base, "co", "a.py")), resultado("t1"),
            a("ok", modelo="claude-sonnet-5", gitBranch="main"),
            {"type": "cost-state", "totalCostUSD": 0.75, "totalLinesAdded": 3, "totalLinesRemoved": 1},
        ])
        r = self.cli.get(f"/api/sessoes/s1/arquivos?hub_id={self.hid}")
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual([x["relativo"] for x in j["arquivos"]], ["co/a.py"])
        self.assertEqual((j["contexto"]["git_branch"], j["contexto"]["modelo"], j["contexto"]["custo_usd"]), ("main", "claude-sonnet-5", 0.75))
        self.assertEqual(j["inicio"], "2026-09-29T10:00:00Z")

        aberta = self.abrir()  # registrada, sem transcript
        r = self.cli.get(f"/api/sessoes/{aberta['session_id']}/arquivos?hub_id={self.hid}")
        self.assertEqual((r.status_code, r.json()["arquivos"]), (200, []))

        self.assertEqual(self.cli.get(f"/api/sessoes/nao-existe/arquivos?hub_id={self.hid}").status_code, 404)
        self.assertEqual(self.cli.get(f"/api/sessoes/..%5Cx/arquivos?hub_id={self.hid}").status_code, 404)


class AbrirArquivoNoVsCodeTests(TesteApi):
    def post(self, alvo):
        return self.cli.post("/api/abrir-externo", json={"tipo": "vscode_arquivo", "alvo": alvo})

    def test_so_arquivo_dentro_de_projeto(self):
        sub = self.pasta_hub / "co"
        sub.mkdir()
        dentro = sub / "a.py"
        dentro.write_text("x", encoding="utf-8")
        fora = self.tmp / "fora.py"
        fora.write_text("x", encoding="utf-8")
        self.assertEqual(self.post(str(dentro)).status_code, 200)
        self.assertEqual(self.post(str(fora)).status_code, 403, "fora de qualquer Projeto")
        self.assertEqual(self.post(str(sub / ".." / ".." / "fora.py")).status_code, 403, "traversal com ..")
        self.assertEqual(self.post(str(sub / "sumiu.py")).status_code, 404)
        self.assertEqual(self.post("co/a.py").status_code, 400, "relativo")
        perigoso = sub / "a&b.py"
        perigoso.write_text("x", encoding="utf-8")
        if WINDOWS:
            self.assertEqual(self.post(str(perigoso)).status_code, 400, "metacaractere do cmd.exe")
        self.assertEqual(self.abertos_fora, [("vscode_arquivo", os.path.abspath(str(dentro)))])

    def test_repo_abre_com_dash_g(self):
        with mock.patch("co.repo.shutil.which", return_value=r"C:\code\code.cmd"), mock.patch("co.repo.subprocess.Popen") as popen:
            repo.abrir("vscode_arquivo", r"C:\proj\a.py")
            repo.abrir("vscode", r"C:\proj")
        self.assertEqual(popen.call_args_list[0].args[0], [r"C:\code\code.cmd", "-g", r"C:\proj\a.py"])
        self.assertEqual(popen.call_args_list[1].args[0], [r"C:\code\code.cmd", r"C:\proj"])

    def test_sem_vscode_501(self):
        def sem_code(tipo, alvo):
            raise FileNotFoundError("VS Code (code) não encontrado no PATH.")

        self.app.state.abridor = sem_code
        arq = self.pasta_hub / "a.py"
        arq.write_text("x", encoding="utf-8")
        self.assertEqual(self.post(str(arq)).status_code, 501)


if __name__ == "__main__":
    unittest.main()
