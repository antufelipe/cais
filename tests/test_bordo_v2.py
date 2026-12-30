"""Bordo V2: +/− de linhas por arquivo, "tocado por outra aba", diff pelo arquivo do Bordo e abrir anexo fora do app."""

from __future__ import annotations

import contextlib
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

from tests.base import TesteIsolado, WINDOWS, so_windows
from tests.fakes import TesteApi, escrever_jsonl, u
from tests.test_bordo import resultado, uso_ferramenta
from tests.test_git_leitura import _isolar_git, _repo

from co import anexos, bordo, git_leitura, sessions

TEM_GIT = shutil.which("git") is not None


class ContagemLinhasTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        bordo.esquecer_memoria()
        self.t = self.tmp / "conversa.jsonl"
        self.base = str(self.pasta_hub)

    def test_edit_conta_so_o_que_mudou(self):
        self.assertEqual(sessions.contar_linhas("Edit", {"old_string": "a\nb\nc\n", "new_string": "a\nX\nY\nc\n"}), (2, 1))
        self.assertEqual(sessions.contar_linhas("Edit", {"old_string": "um", "new_string": "um\ndois"}), (1, 0))
        self.assertEqual(sessions.contar_linhas("Edit", {"old_string": "x\r\ny", "new_string": "x\ny"}), (0, 0), "CRLF = LF")
        self.assertEqual(sessions.contar_linhas("Edit", {"old_string": "a\nb", "new_string": ""}), (0, 2))

    def test_multiedit_write_notebook_e_campos_ruins(self):
        edits = [{"old_string": "a", "new_string": "b"}, {"old_string": "", "new_string": "n1\nn2\n"}, "lixo"]
        self.assertEqual(sessions.contar_linhas("MultiEdit", {"edits": edits}), (3, 1))
        self.assertEqual(sessions.contar_linhas("Write", {"content": "1\n2\n3"}), (3, 0))
        self.assertEqual(sessions.contar_linhas("NotebookEdit", {"new_source": "x = 1\n"}), (1, 0))
        self.assertEqual(sessions.contar_linhas("Edit", {"file_path": "a.py"}), (0, 0), "sem old/new_string")
        self.assertEqual(sessions.contar_linhas("Edit", {"old_string": 3, "new_string": None}), (0, 0))
        self.assertEqual(sessions.contar_linhas("MultiEdit", {"edits": "x"}), (0, 0))

    def test_passe_soma_por_arquivo_e_descarta_erro(self):
        arq = os.path.join(self.base, "a.py")
        novo = os.path.join(self.base, "novo.md")
        escrever_jsonl(self.t, [
            u("um"),
            uso_ferramenta("e1", "Edit", file_path=arq, old_string="x\n", new_string="y\nz\n"), resultado("e1"),
            uso_ferramenta("e2", "Edit", file_path=arq, old_string="q\nw\n", new_string=""), resultado("e2", erro=True),
            uso_ferramenta("w1", "Write", file_path=novo, content="1\n2\n"), {**resultado("w1"), "toolUseResult": {"type": "create"}},
        ])
        acc = bordo.ler(self.t)
        a = acc["arquivos"][sessions._chave_arquivo(arq)]
        self.assertEqual((a["adicionadas"], a["removidas"], a["linhas_aprox"]), (2, 1, False), "o Edit com erro não conta")
        n = acc["arquivos"][sessions._chave_arquivo(novo)]
        self.assertEqual((n["adicionadas"], n["removidas"], n["linhas_aprox"]), (2, 0, False), "Write que criou: tudo é +")
        self.assertNotIn("old_string", str(acc["pendentes"]), "o pendente guarda só os números, não o texto")
        # Write por cima de um arquivo já editado: o que saiu não está no transcript
        escrever_jsonl(self.t, [uso_ferramenta("w2", "Write", file_path=arq, content="tudo\nnovo\n"), resultado("w2")], anexar=True)
        a = bordo.ler(self.t)["arquivos"][sessions._chave_arquivo(arq)]
        self.assertEqual((a["adicionadas"], a["removidas"], a["linhas_aprox"]), (4, 1, True))

    def test_write_como_primeira_operacao_so_e_exato_se_criou(self):
        reescrito = os.path.join(self.base, "velho.py")
        sem_info = os.path.join(self.base, "outro.py")
        dois = os.path.join(self.base, "dois.py")
        escrever_jsonl(self.t, [
            u("um"),
            uso_ferramenta("w1", "Write", file_path=reescrito, content="a\nb\n"), {**resultado("w1"), "toolUseResult": {"type": "update"}},
            uso_ferramenta("w2", "Write", file_path=sem_info, content="a\n"), resultado("w2"),
            # dois tool_result na mesma linha: o toolUseResult da linha não diz de qual é
            uso_ferramenta("w3", "Write", file_path=dois, content="a\n"),
            {"type": "user", "timestamp": "2026-09-29T10:01:05Z", "toolUseResult": {"type": "create"},
             "message": {"content": [{"type": "tool_result", "tool_use_id": "w3", "content": "ok"},
                                     {"type": "tool_result", "tool_use_id": "x9", "content": "ok"}]}},
        ])
        arqs = bordo.ler(self.t)["arquivos"]
        r = arqs[sessions._chave_arquivo(reescrito)]
        self.assertEqual((r["adicionadas"], r["removidas"], r["linhas_aprox"], r["criado"]), (2, 0, True, False), "reescreveu: ~ e não é novo")
        self.assertTrue(arqs[sessions._chave_arquivo(sem_info)]["linhas_aprox"], "sem garantia de que é novo: ~")
        self.assertTrue(arqs[sessions._chave_arquivo(dois)]["linhas_aprox"])

    def test_replace_all_vira_estimativa(self):
        arq = os.path.join(self.base, "r.py")
        multi = os.path.join(self.base, "m.py")
        escrever_jsonl(self.t, [
            u("um"),
            uso_ferramenta("e1", "Edit", file_path=arq, old_string="a", new_string="b", replace_all=True), resultado("e1"),
            uso_ferramenta("m1", "MultiEdit", file_path=multi, edits=[{"old_string": "x", "new_string": "y", "replace_all": True}]),
            resultado("m1"),
        ])
        acc = bordo.ler(self.t)
        for p in (arq, multi):
            self.assertTrue(acc["arquivos"][sessions._chave_arquivo(p)]["linhas_aprox"], p)

    def test_estado_da_versao_anterior_e_relido(self):
        arq = os.path.join(self.base, "a.py")
        escrever_jsonl(self.t, [u("um"), uso_ferramenta("e1", "Edit", file_path=arq, old_string="", new_string="l\n"), resultado("e1")])
        with mock.patch.object(bordo, "VERSAO", bordo.VERSAO - 1):
            bordo.ler(self.t)  # grava como a versão antiga
        bordo.esquecer_memoria()
        a = bordo.ler(self.t)["arquivos"][sessions._chave_arquivo(arq)]
        self.assertEqual(a["adicionadas"], 1, "estado de outra versão é ignorado: relê do zero com a contagem")


class EspiarTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        bordo.esquecer_memoria()
        self.t = self.tmp / "conversa.jsonl"

    def test_espiar_nao_toca_no_transcript(self):
        escrever_jsonl(self.t, [u("um"), uso_ferramenta("e1", "Edit", file_path=str(self.tmp / "a.py")), resultado("e1")])
        self.assertIsNone(bordo.espiar(self.t), "sem passe nenhum: nada")
        bordo.ler(self.t)
        bordo.esquecer_memoria()  # só o estado gravado no centro.db
        real = os.stat

        def sem_stat(p, *a, **k):  # fora do Windows abrir o banco também consulta a pasta de dados: ali só o transcript é proibido
            if WINDOWS or str(p) == str(self.t):
                raise AssertionError("stat no transcript")
            return real(p, *a, **k)

        with mock.patch.object(bordo, "_avancar", side_effect=AssertionError("leu o transcript")), \
                mock.patch("co.bordo.os.stat", side_effect=sem_stat), \
                mock.patch.object(bordo, "_ler_em_segundo_plano", side_effect=AssertionError("thread")):
            acc = bordo.espiar(self.t)
            self.assertEqual(len(acc["arquivos"]), 1)
            self.assertIs(bordo.espiar(self.t), acc, "fica na memória")

    def test_sem_estado_nao_volta_ao_banco_a_cada_ciclo(self):
        with mock.patch.object(bordo, "_carregar", return_value=None) as carregar:
            self.assertIsNone(bordo.espiar(self.t))
            self.assertIsNone(bordo.espiar(self.t))
            self.assertEqual(carregar.call_count, 1, "o None fica memorizado por SEM_ESTADO_S")
            with mock.patch.object(bordo, "SEM_ESTADO_S", 0.0):
                bordo.espiar(self.t)
            self.assertEqual(carregar.call_count, 2, "vencido, consulta de novo")


class TocadoPorOutraAbaTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        bordo.esquecer_memoria()
        self.app.state.bordo_limiar_frio = None
        self.comum = os.path.join(str(self.pasta_hub), "comum.py")

    def _aba(self, sid, arquivos):
        tid = self.abrir()["tid"]
        transcript = sessions.transcript_esperado(str(self.pasta_hub), sid)
        linhas = [u("um")]
        for i, arq in enumerate(arquivos):
            linhas += [uso_ferramenta(f"e{i}", "Edit", file_path=arq, old_string="a", new_string="b"), resultado(f"e{i}")]
        escrever_jsonl(transcript, linhas)
        self.hook(tid, "SessionStart", sid, source="startup", transcript_path=str(transcript))
        return tid, transcript

    def test_marca_com_a_outra_aba_so_do_que_ja_esta_lido(self):
        a, _ta = self._aba("sess-a", [self.comum, os.path.join(str(self.pasta_hub), "so_a.py")])
        b, tb = self._aba("sess-b", [self.comum])
        d = self.cli.get(f"/api/terminais/{a}/bordo").json()
        self.assertTrue(all(x["outras"] == [] for x in d["arquivos"]["itens"]), "a aba B nunca foi lida: não relê")
        self.assertNotIn(str(tb), bordo._CACHE, "o cruzamento não roda o passe da outra aba")
        self.cli.get(f"/api/terminais/{b}/bordo")  # o passe da aba B existe (o cartão ou o Bordo dela pediram)
        itens = {x["nome"]: x for x in self.cli.get(f"/api/terminais/{a}/bordo").json()["arquivos"]["itens"]}
        self.assertEqual([o["tid"] for o in itens["comum.py"]["outras"]], [b])
        self.assertTrue(itens["comum.py"]["outras"][0]["titulo"])
        self.assertEqual(itens["so_a.py"]["outras"], [])
        itens_b = self.cli.get(f"/api/terminais/{b}/bordo").json()["arquivos"]["itens"]
        self.assertEqual([o["tid"] for o in itens_b[0]["outras"]], [a])

    def test_ciclo_memoriza_a_conversa_vizinha(self):
        a, _ = self._aba("sess-a", [self.comum])
        _b, tb = self._aba("sess-b", [self.comum])
        self.cli.get(f"/api/terminais/{a}/bordo")
        with mock.patch("co.server.sessions.caminho_longo", wraps=sessions.caminho_longo) as longo:
            self.assertEqual(self.cli.get(f"/api/terminais/{a}/bordo").status_code, 200)
        vistos = {os.path.normcase(str(c.args[0])) for c in longo.call_args_list}
        self.assertNotIn(os.path.normcase(str(tb)), vistos, "a conversa da vizinha fica memorizada entre ciclos")

    def test_mesma_conversa_e_terminal_simples_nao_marcam(self):
        a, _ = self._aba("sess-a", [self.comum])
        self.abrir(modo="shell")
        self.cli.get(f"/api/terminais/{a}/bordo")
        itens = self.cli.get(f"/api/terminais/{a}/bordo").json()["arquivos"]["itens"]
        self.assertEqual(itens[0]["outras"], [])

    def test_falha_no_cruzamento_nao_derruba_o_bordo(self):
        a, _ = self._aba("sess-a", [self.comum])
        self._aba("sess-b", [self.comum])
        with mock.patch("co.bordo.espiar", side_effect=RuntimeError("x")):
            r = self.cli.get(f"/api/terminais/{a}/bordo")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["arquivos"]["itens"][0]["outras"], [])


@unittest.skipUnless(TEM_GIT, "git ausente")
class DiffPeloArquivoTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        _isolar_git(self.tmp)
        bordo.esquecer_memoria()
        self.app.state.bordo_limiar_frio = None
        _repo(self.pasta_hub)
        (self.pasta_hub / "a.py").write_text("mudou\n", encoding="utf-8")
        (self.pasta_hub / "b.py").write_text("mudou por Bash\n", encoding="utf-8")
        self.fora = self.tmp / "fora.txt"
        self.fora.write_text("x\n", encoding="utf-8")
        self.tid = self.abrir()["tid"]
        sid = "sess-diff"
        transcript = sessions.transcript_esperado(str(self.pasta_hub), sid)
        tocados = [str(self.pasta_hub / "a.py"), str(self.fora), str(self.pasta_hub / ".git" / "config"), r"\\servidor\share\x.py"]
        linhas = [u("um")]
        for i, arq in enumerate(tocados):
            linhas += [uso_ferramenta(f"e{i}", "Edit", file_path=arq), resultado(f"e{i}")]
        escrever_jsonl(transcript, linhas)
        self.hook(self.tid, "SessionStart", sid, source="startup", transcript_path=str(transcript))

    def _diff(self, arquivo):
        return self.cli.get(f"/api/terminais/{self.tid}/git/diff", params={"arquivo": arquivo})

    def test_diff_de_arquivo_tocado(self):
        r = self._diff(str(self.pasta_hub / "a.py"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        self.assertIn("+mudou", r.json()["diff"])
        self.assertEqual(r.json()["caminho"], "a.py")

    def test_so_arquivos_que_o_agente_editou(self):
        self.assertEqual(self._diff(str(self.pasta_hub / "b.py")).status_code, 403, "mudou, mas não está nos Arquivos")
        self.assertEqual(self._diff("a.py").status_code, 403, "relativo não é um dos Arquivos")
        shell = self.abrir(modo="shell")["tid"]
        r = self.cli.get(f"/api/terminais/{shell}/git/diff", params={"arquivo": str(self.pasta_hub / "a.py")})
        self.assertEqual(r.status_code, 403)

    def test_tocado_fora_do_repo_ou_perigoso(self):
        d = self._diff(str(self.fora)).json()
        self.assertEqual((d["ok"], d["motivo"]), (False, "fora_do_repo"))
        self.assertEqual(self._diff(str(self.pasta_hub / ".git" / "config")).status_code, 400, ".git continua recusado")
        real = os.path.realpath

        def sem_unc(p, *a, **k):
            if str(p).startswith("\\\\"):
                raise AssertionError("realpath em UNC")
            return real(p, *a, **k)

        with mock.patch("os.path.realpath", side_effect=sem_unc) if WINDOWS else contextlib.nullcontext():
            self.assertEqual(self._diff(r"\\servidor\share\x.py").status_code, 400 if WINDOWS else 403, "UNC: nem chega ao realpath")

    def test_bordo_continua_sem_git_no_ciclo(self):
        with mock.patch("co.git_leitura.rodar", side_effect=AssertionError("git no ciclo do Bordo")):
            self.assertEqual(self.cli.get(f"/api/terminais/{self.tid}/bordo").status_code, 200)


class NivelAbrirTests(TesteIsolado):
    def test_niveis(self):
        d = self.tmp
        self.assertEqual(anexos.nivel_abrir(str(d / "spec.pdf")), "direto")
        self.assertEqual(anexos.nivel_abrir(str(d / "foto.PNG")), "direto")
        self.assertEqual(anexos.nivel_abrir(str(d / "pagina.html")), "confirmar")
        self.assertEqual(anexos.nivel_abrir(str(d / "x.svg")), "confirmar")
        self.assertEqual(anexos.nivel_abrir(str(d / "semextensao")), "confirmar")
        self.assertEqual(anexos.nivel_abrir(str(d / "macro.docm")), "confirmar")
        for ruim in ("a.exe", "a.BAT", "a.cmd", "a.ps1", "a.lnk", "a.url", "a.msi", "a.scr", "a.hta", "a.vbs", "a.js",
                     "a.exe.", "a.exe . ", "a.pdf:x.exe", "a.reg", "a.cpl", "a.appref-ms", "a.settingcontent-ms",
                     "a.pyc", "a.PYO", "a.pyzw", "a.vsto", "a.jnlp", "a.ps2", "a.psc2", "a.ps2xml", "a.diagpkg", "a.diagcfg"):
            self.assertEqual(anexos.nivel_abrir(str(d / ruim)), "recusar", ruim)

    def test_pathext_e_alvo_do_link(self):
        with mock.patch.dict(os.environ, {"PATHEXT": ".COM;.EXE;.XYZ"}):
            self.assertEqual(anexos.nivel_abrir(str(self.tmp / "a.xyz")), "recusar")
        alvo = self.tmp / "real.exe"
        alvo.write_bytes(b"MZ")
        with mock.patch("co.anexos.os.path.realpath", return_value=str(alvo)):
            self.assertEqual(anexos.nivel_abrir(str(self.tmp / "disfarce.pdf")), "recusar", "vale o nome do alvo")


class AbridorRealTests(TesteIsolado):
    @so_windows("os.startfile; no macOS é o open, em test_mac")
    def test_arquivo_vai_para_o_app_padrao(self):
        from co import repo

        alvo = str(self.tmp / "spec.pdf")
        with mock.patch("co.repo.os.startfile", create=True) as sf:
            repo.abrir("arquivo", alvo)
        sf.assert_called_once_with(alvo)


class AbrirAnexoTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        os.environ[anexos.ENV_PASTA] = str(self.tmp / "anexos")
        self.tid = self.abrir()["tid"]

    def _anexar(self, nome, dados=b"x"):
        r = self.cli.post(f"/api/terminais/{self.tid}/anexos?nome={nome}", content=dados)
        self.assertEqual(r.status_code, 200, r.text)
        return next(x for x in self.cli.get(f"/api/terminais/{self.tid}/bordo").json()["anexos"] if x["caminho"] == r.json()["arquivos"][0]["caminho"])

    def test_direto_abre_pelo_registro(self):
        x = self._anexar("spec.pdf", b"%PDF-1.4")
        self.assertEqual(x["abrir"], "direto")
        r = self.cli.post(f"/api/anexos/{x['id']}/abrir", json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.abertos_fora, [("arquivo", os.path.abspath(x["caminho"]))])

    def test_confirmar_e_recusar(self):
        h = self._anexar("pagina.html", b"<p>oi</p>")
        self.assertEqual(h["abrir"], "confirmar")
        self.assertEqual(self.cli.post(f"/api/anexos/{h['id']}/abrir", json={}).status_code, 409)
        self.assertEqual(self.abertos_fora, [])
        self.assertEqual(self.cli.post(f"/api/anexos/{h['id']}/abrir", json={"confirmado": True}).status_code, 200)
        for nome in ("setup.exe", "rodar.bat", "x.ps1", "atalho.lnk"):
            e = self._anexar(nome, b"MZ")
            self.assertEqual(e["abrir"], "recusar", nome)
            self.assertEqual(self.cli.post(f"/api/anexos/{e['id']}/abrir", json={"confirmado": True}).status_code, 403, nome)
        self.assertEqual(len(self.abertos_fora), 1, "só o html confirmado abriu")

    def test_id_desconhecido_sumiu_e_sem_token(self):
        from fastapi.testclient import TestClient

        self.assertEqual(self.cli.post("/api/anexos/99999/abrir", json={}).status_code, 404)
        x = self._anexar("spec.pdf", b"%PDF")
        self.assertEqual(TestClient(self.app).post(f"/api/anexos/{x['id']}/abrir", json={}).status_code, 401)
        Path(x["caminho"]).unlink()
        self.assertEqual(self.cli.post(f"/api/anexos/{x['id']}/abrir", json={}).status_code, 404)
        self.assertEqual(self.abertos_fora, [])

    def test_abrir_externo_continua_sem_abrir_anexo_pelo_caminho(self):
        # a rota antiga (caminho do cliente) só abre o que foi colado nesta execução, e agora só tipo "direto"
        for nome, dados in (("setup.exe", b"MZ"), ("pagina.html", b"<p>")):
            x = self._anexar(nome, dados)
            r = self.cli.post("/api/abrir-externo", json={"tipo": "arquivo", "alvo": x["caminho"]})
            self.assertEqual(r.status_code, 403, nome)
        self.assertEqual(self.abertos_fora, [])
        pdf = self._anexar("spec.pdf", b"%PDF")
        self.assertEqual(self.cli.post("/api/abrir-externo", json={"tipo": "arquivo", "alvo": pdf["caminho"]}).status_code, 200)

    def test_rota_nao_aceita_caminho_do_cliente(self):
        x = self._anexar("spec.pdf", b"%PDF")
        outro = self.tmp / "segredo.pdf"
        outro.write_bytes(b"%PDF")
        self.cli.post(f"/api/anexos/{x['id']}/abrir", json={"caminho": str(outro), "alvo": str(outro)})
        self.assertEqual(self.abertos_fora, [("arquivo", os.path.abspath(x["caminho"]))], "campos extras ignorados")


if __name__ == "__main__":
    unittest.main()
