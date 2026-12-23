"""Bordo: passe incremental do transcript (com estado no centro.db), rota /bordo e registro de anexos."""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tests.base import TesteIsolado
from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import anexos, area_transferencia, bordo, chat, config, sessions


def uso_ferramenta(tid, nome, ts="2026-09-29T10:01:00Z", cwd=None, **entrada) -> dict:
    linha = {"type": "assistant", "timestamp": ts,
             "message": {"model": "claude-opus-5-5", "content": [{"type": "tool_use", "id": tid, "name": nome, "input": entrada}]}}
    if cwd:
        linha["cwd"] = cwd
    return linha


def resultado(tid, erro=False, ts="2026-09-29T10:01:05Z") -> dict:
    bloco = {"type": "tool_result", "tool_use_id": tid, "content": "ok"}
    if erro:
        bloco["is_error"] = True
    return {"type": "user", "timestamp": ts, "message": {"content": [bloco]}}


def resposta(texto, entrada=10, cache_leitura=0, cache_escrita=0, saida=5, modelo="claude-opus-5-5", ts="2026-09-29T10:02:00Z", **extra) -> dict:
    return {"type": "assistant", "timestamp": ts,
            "message": {"model": modelo, "content": [{"type": "text", "text": texto}],
                        "usage": {"input_tokens": entrada, "cache_read_input_tokens": cache_leitura,
                                  "cache_creation_input_tokens": cache_escrita, "output_tokens": saida}}, **extra}


class PasseTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        bordo.esquecer_memoria()
        self.t = self.tmp / "conversa.jsonl"
        self.base = str(self.pasta_hub)

    def test_interrupcao_marca_o_turno_e_nao_vira_pedido(self):
        escrever_jsonl(self.t, [u("migra o banco"), uso_ferramenta("b1", "Bash", command="pytest -q"), resultado("b1"),
                                u("[Request interrupted by user]")])
        acc = bordo.ler(self.t)
        self.assertEqual(acc["turno"], 2, "a numeração segue a do leitor e a dos checkpoints")
        (t,) = bordo.recap(acc)["turnos"]
        self.assertEqual((t["prompt"], t["interrompido"]), ("migra o banco", True))
        self.assertEqual(bordo.provas(acc)["comandos_no_turno"], 1)
        self.assertEqual(sessions.ler_metadados(self.t)["ultimo_prompt"], "migra o banco")
        escrever_jsonl(self.t, [u("Resumo da conversa até aqui", isCompactSummary=True)], anexar=True)
        self.assertEqual(sessions.ler_metadados(self.t)["ultimo_prompt"], "migra o banco", "nem o resumo da compactação")
        self.assertEqual([x["k"] for x in chat.janela(self.t, chat.fim_seguro(self.t), 5)["itens"] if x["k"] in ("user", "sistema")][:2], ["user", "sistema"])
        def comando(nome, args):
            return u(f"<command-name>{nome}</command-name>\n<command-message>x</command-message>\n<command-args>{args}</command-args>")
        escrever_jsonl(self.t, [comando("/goal", "arrume a fila de mensagens"), comando("/model", "opus")], anexar=True)
        self.assertEqual(sessions.ler_metadados(self.t)["ultimo_prompt"], "/goal arrume a fila de mensagens")
        self.assertEqual(bordo.ler(self.t)["comando"]["prompt"], "/goal arrume a fila de mensagens")
        escrever_jsonl(self.t, [u("continua")], anexar=True)
        acc = bordo.ler(self.t)
        self.assertEqual([(t["n"], t["interrompido"]) for t in bordo.recap(acc)["turnos"]], [(4, False), (3, False), (1, True)])
        self.assertEqual(bordo.provas(acc)["comandos_no_turno"], 1, "pedido recém-chegado: valem os comandos do turno anterior")

    def test_turnos_arquivos_comandos_uso_e_ultima_acao(self):
        arq = os.path.join(self.base, "co", "store.py")
        escrever_jsonl(self.t, [
            u("primeiro pedido"),
            uso_ferramenta("e1", "Edit", file_path=arq, old_string="a", new_string="b"), resultado("e1"),
            resposta("Feito o primeiro.", entrada=100, cache_leitura=50_000, cache_escrita=1_000, saida=300),
            u("segundo pedido", ts="2026-09-29T11:00:00Z"),
            uso_ferramenta("b1", "Bash", command="pytest -q"), resultado("b1"),
            uso_ferramenta("b2", "PowerShell", command="dir"), resultado("b2"),
            uso_ferramenta("e2", "Edit", file_path=arq), resultado("e2"),
            uso_ferramenta("e3", "Write", file_path=os.path.join(self.base, "novo.md")), resultado("e3", erro=True),
            resposta("Segundo pronto.\n\nDetalhes.", entrada=20, cache_leitura=60_000),
        ])
        acc = bordo.ler(self.t)
        self.assertEqual(acc["turno"], 2)
        r = bordo.recap(acc)
        self.assertEqual([t["n"] for t in r["turnos"]], [2, 1], "o mais recente primeiro")
        t2, t1 = r["turnos"]
        self.assertEqual((t2["prompt"], t2["comandos"], t2["arquivos"]), ("segundo pedido", 2, 1))
        self.assertTrue(t2["resposta"].startswith("Segundo pronto."))
        self.assertEqual((t1["comandos"], t1["arquivos"]), (0, 1))
        (item,) = acc["arquivos"].values()
        self.assertEqual((item["edicoes"], item["turno"]), (2, 2), "turno da última edição (filtro 'neste turno')")
        self.assertTrue(acc["ultima_acao"]["resumo"].startswith("Write: "))
        self.assertEqual(acc["ultima_acao"]["ferramenta"], "Write")
        c = bordo.contexto(acc)
        self.assertEqual(c["tokens"], 60_020)
        self.assertEqual(c["janela"], 200_000)
        self.assertAlmostEqual(c["pct"], 30.0, places=0)

    def test_ignora_subagente_e_mensagem_sintetica_no_contexto(self):
        escrever_jsonl(self.t, [
            u("pedido"),
            resposta("principal", entrada=1000),
            resposta("do subagente", entrada=150_000, isSidechain=True),
            resposta("erro de API", entrada=5, modelo="<synthetic>"),
        ])
        self.assertEqual(bordo.contexto(bordo.ler(self.t))["tokens"], 1000)

    def test_compactacao_recap_nativo_e_resumo(self):
        escrever_jsonl(self.t, [
            u("pedido"),
            resposta("ok", entrada=10, cache_leitura=180_000),
            {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-09-29T12:00:00Z",
             "compactMetadata": {"trigger": "auto", "preTokens": 212_000, "postTokens": 31_000}},
            {"type": "user", "isCompactSummary": True, "timestamp": "2026-09-29T12:00:01Z",
             "message": {"role": "user", "content": "This session is being continued from a previous conversation."}},
            {"type": "system", "subtype": "away_summary", "timestamp": "2026-09-29T12:30:00Z", "content": "Você estava ajustando o painel."},
            resposta("depois", entrada=10, cache_leitura=40_000, ts="2026-09-29T12:31:00Z"),
        ])
        acc = bordo.ler(self.t)
        c = bordo.contexto(acc)
        self.assertEqual(c["compactacoes"], 1)
        self.assertEqual((c["ultima_compactacao"]["antes"], c["ultima_compactacao"]["depois"]), (212_000, 31_000))
        self.assertEqual(c["janela"], 1_000_000, "passou de 200k: a janela é a grande")
        r = bordo.recap(acc)
        self.assertEqual(r["nativo"]["texto"], "Você estava ajustando o painel.")
        self.assertTrue(r["compactacao"]["texto"].startswith("This session"))
        self.assertTrue(r["turnos"][0]["compactacao"])
        self.assertIsNone(r["turnos"][0]["prompt"])

    def test_janela_grande_pelo_modelo_da_sessao(self):
        escrever_jsonl(self.t, [u("pedido"), resposta("ok", entrada=10, cache_leitura=100_000)])
        acc = bordo.ler(self.t)
        self.assertEqual(bordo.contexto(acc)["janela"], 200_000)
        c = bordo.contexto(acc, "claude-opus-5-5[1m]")
        self.assertEqual(c["janela"], 1_000_000, "o SessionStart diz [1m]: o transcript não grava")
        self.assertAlmostEqual(c["pct"], 10.0, places=0)

    def test_pct_some_quando_passa_da_janela(self):
        acc = bordo.acc_vazio()
        acc["uso"] = {"contexto": 250_000, "modelo": "x"}
        acc["max_contexto"] = 0
        with mock.patch.object(bordo, "janela_estimada", return_value=200_000):
            c = bordo.contexto(acc)
        self.assertEqual(c["tokens"], 250_000)
        self.assertIsNone(c["pct"])

    def test_arquivo_que_cresce_le_so_o_final(self):
        escrever_jsonl(self.t, [u("um"), resposta("r1")])
        self.assertEqual(bordo.ler(self.t)["turno"], 1)
        escrever_jsonl(self.t, [u("dois"), resposta("r2")], anexar=True)
        lidos = []
        original = bordo.aplicar_linha
        with mock.patch.object(bordo, "aplicar_linha", side_effect=lambda acc, d: (lidos.append(d), original(acc, d))):
            acc = bordo.ler(self.t)
        self.assertEqual(acc["turno"], 2)
        self.assertEqual(len(lidos), 2, "só as duas linhas novas")

    def test_arquivo_que_encolhe_rele_do_zero(self):
        escrever_jsonl(self.t, [u("um"), resposta("r1"), u("dois"), resposta("r2")])
        self.assertEqual(bordo.ler(self.t)["turno"], 2)
        escrever_jsonl(self.t, [u("outro")])
        self.assertEqual(bordo.ler(self.t)["turno"], 1)

    def test_linha_sem_quebra_fica_para_depois(self):
        escrever_jsonl(self.t, [u("um")])
        with open(self.t, "a", encoding="utf-8") as fh:
            fh.write('{"type": "user", "timestamp": "x", "message": {"content": "do')
        self.assertEqual(bordo.ler(self.t)["turno"], 1)
        with open(self.t, "a", encoding="utf-8") as fh:
            fh.write('is"}}\n')
        self.assertEqual(bordo.ler(self.t)["turno"], 2)

    def test_reescrito_com_mesmo_tamanho_ou_maior_rele_do_zero(self):
        escrever_jsonl(self.t, [u("aaaa"), resposta("r")])
        bordo.ler(self.t)
        escrever_jsonl(self.t, [u("bbbb"), resposta("outra resposta, outro conteúdo"), u("cccc")])  # âncora não bate
        acc = bordo.ler(self.t)
        self.assertEqual(acc["turno"], 2)
        self.assertEqual(acc["turnos"][0]["prompt"], "bbbb")

    def test_partida_fria_retoma_do_estado_gravado(self):
        escrever_jsonl(self.t, [u("um"), resposta("r1")])
        bordo.ler(self.t)
        db = config.db_path()
        conn = sqlite3.connect(db)
        try:
            (offset,) = conn.execute("SELECT offset FROM bordo_transcripts WHERE caminho = ?", (str(self.t),)).fetchone()
        finally:
            conn.close()
        self.assertEqual(offset, self.t.stat().st_size)
        escrever_jsonl(self.t, [u("dois")], anexar=True)
        bordo.esquecer_memoria()  # o app reiniciou
        lidos = []
        original = bordo.aplicar_linha
        with mock.patch.object(bordo, "aplicar_linha", side_effect=lambda acc, d: (lidos.append(d), original(acc, d))):
            acc = bordo.ler(self.t)
        self.assertEqual(acc["turno"], 2)
        self.assertEqual(len(lidos), 1, "retomou do offset gravado, não releu tudo")

    def test_estado_de_outra_versao_e_ignorado(self):
        escrever_jsonl(self.t, [u("um")])
        bordo.ler(self.t)
        bordo.esquecer_memoria()
        with mock.patch.object(bordo, "VERSAO", bordo.VERSAO + 1):
            lidos = []
            original = bordo.aplicar_linha
            with mock.patch.object(bordo, "aplicar_linha", side_effect=lambda acc, d: (lidos.append(d), original(acc, d))):
                self.assertEqual(bordo.ler(self.t)["turno"], 1)
            self.assertEqual(len(lidos), 1, "releu do zero")

    def test_caminho_frio_vai_para_thread(self):
        escrever_jsonl(self.t, [u("um"), resposta("r1")])
        self.assertIsNone(bordo.ler(self.t, limiar_frio=10), "muito a ler sem estado: devolve None e lê em segundo plano")
        for _ in range(200):
            if not bordo.em_leitura(self.t):
                break
            time.sleep(0.01)
        acc = bordo.ler(self.t, limiar_frio=10)
        self.assertIsNotNone(acc)
        self.assertEqual(acc["turno"], 1)

    def test_arquivos_tocados_espera_o_passe_frio_em_vez_de_lista_vazia(self):
        escrever_jsonl(self.t, [uso_ferramenta("e1", "Edit", file_path=os.path.join(self.base, "a.py")), resultado("e1")])
        original = bordo.aplicar_linha
        with mock.patch.object(bordo, "aplicar_linha", side_effect=lambda acc, d: (time.sleep(0.15), original(acc, d))):
            self.assertIsNone(bordo.ler(self.t, limiar_frio=10))
            self.assertTrue(bordo.em_leitura(self.t))
            itens = sessions.arquivos_tocados(self.t, self.base)
        self.assertEqual([i["nome"] for i in itens], ["a.py"], "outro painel não recebe [] enquanto a thread lê")

    def test_passe_frio_cede_o_gil(self):
        escrever_jsonl(self.t, [u("um"), resposta("r1"), u("dois")])
        pausas = []
        with mock.patch.object(bordo, "CEDER_A_CADA", 1), mock.patch.object(bordo.time, "sleep", side_effect=pausas.append):
            bordo._avancar(self.t, 0, bordo.acc_vazio(), ceder=True)
            self.assertEqual(len(pausas), 3)
            pausas.clear()
            bordo._avancar(self.t, 0, bordo.acc_vazio())
            self.assertEqual(pausas, [], "o passe na requisição (incremental) não pausa")

    def test_janela_certa_so_com_pista(self):
        escrever_jsonl(self.t, [u("um"), resposta("r", entrada=5, cache_leitura=180_000)])
        acc = bordo.ler(self.t)
        self.assertFalse(bordo.contexto(acc)["janela_certa"], "200k é palpite: uma sessão de 1M também cai nele")
        self.assertTrue(bordo.contexto(acc, "claude-opus-5-5[1m]")["janela_certa"])

    def test_arquivos_tocados_usa_o_mesmo_passe(self):
        escrever_jsonl(self.t, [uso_ferramenta("e1", "Edit", file_path=os.path.join(self.base, "a.py")), resultado("e1")])
        itens = sessions.arquivos_tocados(self.t, self.base)
        self.assertEqual([i["nome"] for i in itens], ["a.py"])
        self.assertIn("turno", itens[0])

    def test_linha_malformada_nao_quebra(self):
        with open(self.t, "w", encoding="utf-8") as fh:
            fh.write('{"type": "user", quebrado\n')
            fh.write('{"type": "system", "subtype": "compact_boundary", "compactMetadata": "texto"}\n')
            fh.write('{"type": "assistant", "message": {"model": "m", "usage": {"input_tokens": "x"}, "content": 3}}\n')
        acc = bordo.ler(self.t)
        self.assertEqual(acc["compactacoes"]["n"], 1)
        self.assertIsNone(acc["uso"])


class RotaBordoTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        bordo.esquecer_memoria()
        self.app.state.bordo_limiar_frio = None
        os.environ[anexos.ENV_PASTA] = str(self.tmp / "anexos")

    def _aba_com_transcript(self, linhas):
        tid = self.abrir()["tid"]
        sid = "sess-bordo"
        transcript = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_jsonl(transcript, linhas)
        self.hook(tid, "SessionStart", sid, source="startup", transcript_path=str(transcript))
        return tid, sid, transcript

    def test_bordo_com_transcript(self):
        arq = os.path.join(str(self.pasta_hub), "co", "x.py")
        tid, sid, _t = self._aba_com_transcript([
            u("corrigir o teste"),
            uso_ferramenta("e1", "Edit", cwd=str(self.pasta_hub), file_path=arq), resultado("e1"),
            resposta("Corrigido.", entrada=5, cache_leitura=20_000),
        ])
        self.hook(tid, "UserPromptSubmit", sid, prompt="corrigir o teste")
        self.hook(tid, "Stop", sid, last_assistant_message="Corrigido.")
        r = self.cli.get(f"/api/terminais/{tid}/bordo")
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertTrue(d["transcript"])
        self.assertFalse(d["lendo"])
        self.assertEqual(d["agora"]["ultimo_prompt"], "corrigir o teste")
        self.assertEqual(d["agora"]["ultima_resposta"], "Corrigido.")
        self.assertEqual(d["agora"]["ultima_acao"]["resumo"], "Edit: co/x.py")
        self.assertEqual(d["arquivos"]["turno"], 1)
        self.assertEqual(d["arquivos"]["itens"][0]["relativo"], "co/x.py")
        self.assertEqual(d["contexto"]["tokens"], 20_005)
        self.assertEqual(d["recap"]["turnos"][0]["prompt"], "corrigir o teste")
        self.assertEqual(d["card"]["arquivos"][0]["nome"], "x.py", "o cartão lê do Bordo enquanto ele está aberto")
        self.assertEqual(d["anexos"], [])

    def test_bordo_usa_o_modelo_do_session_start_para_a_janela(self):
        tid, sid, transcript = self._aba_com_transcript([u("um"), resposta("r", entrada=5, cache_leitura=100_000)])
        self.assertEqual(self.cli.get(f"/api/terminais/{tid}/bordo").json()["contexto"]["janela"], 200_000)
        self.hook(tid, "SessionStart", sid, source="resume", transcript_path=str(transcript), model="claude-opus-5-5[1m]")
        self.assertEqual(self.cli.get(f"/api/terminais/{tid}/bordo").json()["contexto"]["janela"], 1_000_000)

    def test_bordo_acha_o_transcript_esperado_sem_transcript_path(self):
        tid = self.abrir()["tid"]
        sid = "sess-sem-caminho"
        transcript = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_jsonl(transcript, [u("um"), uso_ferramenta("e1", "Edit", file_path=os.path.join(str(self.pasta_hub), "a.py")), resultado("e1")])
        self.hook(tid, "SessionStart", sid, source="startup")
        self.assertFalse(self.store.sessao(sid).get("transcript_path"))
        d = self.cli.get(f"/api/terminais/{tid}/bordo").json()
        self.assertTrue(d["transcript"], "a mesma resolução do /arquivos")
        self.assertEqual(d["card"]["fonte"], "transcript")
        self.assertEqual([x["nome"] for x in d["card"]["arquivos"]], ["a.py"])

    def test_bordo_caminho_frio_responde_lendo(self):
        self.app.state.bordo_limiar_frio = 1
        tid, _sid, transcript = self._aba_com_transcript([u("um"), resposta("r")])
        d = self.cli.get(f"/api/terminais/{tid}/bordo").json()
        self.assertTrue(d["transcript"])
        self.assertIsNone(d["arquivos"])
        for _ in range(200):
            if not bordo.em_leitura(transcript):
                break
            time.sleep(0.01)
        d = self.cli.get(f"/api/terminais/{tid}/bordo").json()
        self.assertFalse(d["lendo"])
        self.assertEqual(d["recap"]["total_turnos"], 1)

    def test_bordo_sem_transcript_e_terminal_simples(self):
        tid = self.abrir()["tid"]
        d = self.cli.get(f"/api/terminais/{tid}/bordo").json()
        self.assertFalse(d["transcript"])
        self.assertIsNone(d["arquivos"])
        shell = self.abrir(modo="shell")["tid"]
        r = self.cli.get(f"/api/terminais/{shell}/bordo")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["modo"], "shell")
        self.assertEqual(self.cli.get("/api/terminais/nao-existe/bordo").status_code, 404)

    def test_bordo_agente_basico(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "cli": "codex"})
        self.assertEqual(r.status_code, 200, r.text)
        d = self.cli.get(f"/api/terminais/{r.json()['tid']}/bordo").json()
        self.assertEqual(d["cli"], "codex")
        self.assertFalse(d["transcript"])
        self.assertEqual(d["tripulacao"], [])

    def test_bordo_exige_token(self):
        tid = self.abrir()["tid"]
        self.assertEqual(TestClient(self.app).get(f"/api/terminais/{tid}/bordo").status_code, 401)


class AnexosRegistroTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        os.environ[anexos.ENV_PASTA] = str(self.tmp / "anexos")
        self.tid = self.abrir()["tid"]

    def _colar_imagem(self) -> dict:
        def salvar(destino):
            Path(destino).write_bytes(b"\x89PNG\r\n\x1a\nfalso")
            return True

        with mock.patch.object(area_transferencia, "ler_arquivos", return_value=None), \
                mock.patch.object(area_transferencia, "salvar_imagem_png", side_effect=salvar):
            return self.cli.post(f"/api/terminais/{self.tid}/anexos/area-de-transferencia").json()

    def test_registro_miniatura_e_colar_de_novo(self):
        colado = self._colar_imagem()
        self.cli.post(f"/api/terminais/{self.tid}/anexos?nome=spec.pdf", content=b"%PDF-1.4")
        lista = self.cli.get(f"/api/terminais/{self.tid}/bordo").json()["anexos"]
        self.assertEqual([x["nome"] for x in lista], ["spec.pdf", colado["arquivos"][0]["nome"]], "mais recente primeiro")
        pdf, png = lista
        self.assertFalse(pdf["imagem"])
        self.assertTrue(png["imagem"] and png["miniatura"] and png["existe"])
        self.assertEqual(png["texto"], colado["texto"], "colar de novo = o mesmo texto do anexar")
        r = self.cli.get(f"/api/anexos/{png['id']}/arquivo")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "image/png")
        self.assertIn("private", r.headers["cache-control"])
        self.assertEqual(r.content[:4], b"\x89PNG")
        # o <img> manda o token na query
        self.assertEqual(TestClient(self.app).get(f"/api/anexos/{png['id']}/arquivo?token=segredo").status_code, 200)
        self.assertEqual(self.cli.get(f"/api/anexos/{pdf['id']}/arquivo").status_code, 415, "só imagem raster")

    def test_rota_recusa_id_desconhecido_e_pedido_sem_token(self):
        colado = self._colar_imagem()
        aid = self.cli.get(f"/api/terminais/{self.tid}/bordo").json()["anexos"][0]["id"]
        self.assertEqual(self.cli.get("/api/anexos/99999/arquivo").status_code, 404)
        self.assertEqual(TestClient(self.app).get(f"/api/anexos/{aid}/arquivo").status_code, 401)
        self.assertEqual(TestClient(self.app).get(f"/api/anexos/{aid}/arquivo?token=errado").status_code, 401)
        Path(colado["arquivos"][0]["caminho"]).unlink()
        self.assertEqual(self.cli.get(f"/api/anexos/{aid}/arquivo").status_code, 404)

    def test_svg_nao_e_servido(self):
        self.cli.post(f"/api/terminais/{self.tid}/anexos?nome=x.svg", content=b"<svg onload='alert(1)'/>")
        aid = self.cli.get(f"/api/terminais/{self.tid}/bordo").json()["anexos"][0]["id"]
        self.assertEqual(self.cli.get(f"/api/anexos/{aid}/arquivo").status_code, 415)

    def test_anexos_seguem_a_conversa(self):
        sid = "sess-anexo"
        self.hook(self.tid, "SessionStart", sid, source="startup")
        self._colar_imagem()
        linha = self.store.anexos_da_aba("outro-tid", sid)
        self.assertEqual(len(linha), 1, "a conversa reaberta (outro tid) continua vendo o anexo")
        self.assertEqual(self.store.anexos_da_aba(None, None), [])

    def test_mostrar_na_pasta_aceita_anexo_registrado_de_outra_execucao(self):
        colado = self._colar_imagem()
        caminho = colado["arquivos"][0]["caminho"]
        self.app.state.pdfs_gerados.clear()  # outra execução do app
        self.assertEqual(self.cli.post("/api/abrir-externo", json={"tipo": "pasta_do_arquivo", "alvo": caminho}).status_code, 200)
        self.assertEqual(self.cli.post("/api/abrir-externo", json={"tipo": "arquivo", "alvo": caminho}).status_code, 403,
                         "abrir com o app padrão continua só para o que foi gerado nesta execução")
