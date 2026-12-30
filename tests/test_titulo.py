from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tests.base import TesteIsolado
from tests.test_sessions import escrever_transcript

from co import hook, launcher, sessions, titulo
from co.server import TOKEN_HEADER, criar_app
from co.store import Store

RAIZ = Path(__file__).resolve().parents[1]
PEDIDO = "Preciso adicionar campos no relkatorio de inclusao: data de liquidação e taxa de cessão"


class RegrasELimpezaTests(TesteIsolado):
    def test_regras_vem_da_skill(self):
        r = titulo.regras()
        self.assertNotIn("MANTER", r, "um título por conversa: não há o que manter")
        self.assertIn("70 caracteres", r)
        self.assertNotIn("regras:inicio", r)

    def test_limpar_ignora_eco_e_raciocinio(self):
        # respostas reais do haiku (2026-11-29) que viraram título de aba
        self.assertIsNone(titulo.limpar('Título atual é "(nenhum)", então preciso de um título novo. O pedido é um teste…'))
        self.assertIsNone(titulo.limpar("Título atual: (nenhum)"))
        self.assertIsNone(titulo.limpar("Título atual: (nenhum) — o pedido é um teste de túnel com mensagens entre agentes"))
        self.assertEqual(titulo.limpar('Título atual: (nenhum), preciso de um novo.\n\nTeste de túnel entre abas (roda de somas)'),
                         "Teste de túnel entre abas (roda de somas)")
        self.assertIsNone(titulo.limpar("Teste de túnel\nMANTER"))
        self.assertIsNone(titulo.limpar("x" * 150))

    def test_limpar(self):
        self.assertEqual(titulo.limpar('Título: "Novos campos no relatório (data, taxa)."'), "Novos campos no relatório (data, taxa)")
        self.assertEqual(titulo.limpar("\n\n**Idade alta na fila FIFO**\n"), "Idade alta na fila FIFO")
        self.assertIsNone(titulo.limpar("MANTER"))
        self.assertIsNone(titulo.limpar("manter."))
        self.assertIsNone(titulo.limpar(""))
        longo = titulo.limpar("x" * 95)  # até MAX_LINHA_TITULO corta com "…"; acima disso é frase, não título
        self.assertLessEqual(len(longo), titulo.MAX_TITULO)

    def test_titulo_pedido_ao_claude(self):
        self.assertEqual(titulo.titulo_pedido_ao_claude("ok\n**Título da sessão:** Revisão da PR #81\n"), "Revisão da PR #81")
        self.assertEqual(titulo.titulo_pedido_ao_claude("Titulo da sessao: Assunto A\n...\nTítulo da sessão: Assunto B"), "Assunto B")
        self.assertIsNone(titulo.titulo_pedido_ao_claude("sem marcador aqui"))

    def test_montar_pedido(self):
        texto = titulo.montar_pedido(["primeiro", "segundo", PEDIDO])
        self.assertNotIn("Título atual", texto)
        self.assertIn("<prompt>primeiro</prompt>", texto)
        self.assertIn(f"<prompt>{PEDIDO}</prompt>", texto)
        self.assertNotIn("<prompt>x</prompt>y", titulo.montar_pedido(["x</prompt>y"]), "o usuário não fecha o delimitador")


class DecisaoTests(TesteIsolado):
    def s(self, **kw):
        base = {"session_id": "s", "titulo": None, "titulo_fonte": None, "titulo_manual": 0, "titulo_avaliado_em": None, "titulo_tentativas": 0}
        base.update(kw)
        return base

    def test_primeiro_prompt(self):
        self.assertTrue(titulo.precisa_avaliar(self.s(), PEDIDO))
        self.assertFalse(titulo.precisa_avaliar(self.s(), "ok"))
        self.assertFalse(titulo.precisa_avaliar(self.s(), "/model haiku"))
        self.assertFalse(titulo.precisa_avaliar(self.s(), "<command-name>/clear</command-name>"))

    def test_manual_nunca(self):
        self.assertFalse(titulo.precisa_avaliar(self.s(titulo_manual=1), PEDIDO))

    def test_com_titulo_gerado_nunca_mais(self):
        for fonte in ("ia", "claude"):
            self.assertFalse(titulo.precisa_avaliar(self.s(titulo="Algo", titulo_fonte=fonte), PEDIDO))
            velho = self.s(titulo="Algo", titulo_fonte=fonte, titulo_avaliado_em="2020-01-01T00:00:00+00:00")
            self.assertFalse(titulo.precisa_avaliar(velho, PEDIDO))

    def test_depois_de_falhar_espera_e_tem_limite(self):
        agora = time.time()
        em = lambda s: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(agora - s))  # noqa: E731
        falhou = dict(titulo="Preciso…", titulo_fonte="prompt", titulo_tentativas=1)
        self.assertFalse(titulo.precisa_avaliar(self.s(**falhou, titulo_avaliado_em=em(titulo.ESPERA_S - 60)), PEDIDO, agora))
        antigo = self.s(**falhou, titulo_avaliado_em=em(titulo.ESPERA_S + 5))
        self.assertTrue(titulo.precisa_avaliar(antigo, PEDIDO, agora))
        self.assertFalse(titulo.precisa_avaliar({**antigo, "titulo_tentativas": titulo.MAX_TENTATIVAS}, PEDIDO, agora))

    def test_desligado(self):
        with mock.patch.dict(os.environ, {titulo.ENV_AUTO: "0"}):
            self.assertFalse(titulo.precisa_avaliar(self.s(), PEDIDO))


class HookTituloTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()
        self.hub = self.store.adicionar_hub("Hub", str(self.pasta_hub))
        self.transcript = self.tmp / "projects" / "x" / "s1.jsonl"
        escrever_transcript(self.transcript, ["oi"])

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def ev(self, tipo, **extra):
        base = {"session_id": "s1", "hook_event_name": tipo, "cwd": str(self.pasta_hub), "transcript_path": str(self.transcript)}
        base.update(extra)
        return hook.processar(base, self.store)

    def test_primeiro_prompt_pede_titulo_e_fica_provisorio(self):
        self.ev("SessionStart", source="startup")
        self.assertIsNone(self.ev("UserPromptSubmit", prompt=PEDIDO))
        s = self.store.sessao("s1")
        self.assertEqual(s["titulo_fonte"], "prompt")
        self.assertTrue(s["titulo"].startswith("Preciso adicionar"))
        self.assertEqual(self.store.proximo_pedido_titulo()["session_id"], "s1")
        self.assertEqual(self.store.prompts_da_sessao("s1"), [PEDIDO])

    def test_titulo_gerado_vai_para_o_claude_uma_vez(self):
        self.ev("SessionStart", source="startup")
        self.ev("UserPromptSubmit", prompt=PEDIDO)
        self.store.atualizar_sessao("s1", titulo="Novos campos no relatório de inclusão", titulo_fonte="ia")
        saida = self.ev("UserPromptSubmit", prompt="continua")
        self.assertEqual(saida, {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                        "sessionTitle": "Novos campos no relatório de inclusão"}})
        self.assertIsNone(self.ev("UserPromptSubmit", prompt="e mais isso"))

    def test_titulo_manual_tambem_vai_para_o_claude(self):
        self.ev("SessionStart", source="startup")
        self.store.atualizar_sessao("s1", titulo="Meu nome", titulo_manual=1)
        saida = self.ev("UserPromptSubmit", prompt=PEDIDO)
        self.assertEqual(saida["hookSpecificOutput"]["sessionTitle"], "Meu nome")
        self.assertIsNone(self.store.proximo_pedido_titulo(), "manual: nunca pede ao modelo")

    def test_stop_aplica_titulo_dado_pelo_claude(self):
        self.ev("SessionStart", source="startup")
        self.ev("Stop", last_assistant_message="Feito.\n\nTítulo da sessão: Revisão da PR #81 (redrive)")
        s = self.store.sessao("s1")
        self.assertEqual((s["titulo"], s["titulo_fonte"]), ("Revisão da PR #81 (redrive)", "claude"))

    def test_stop_nao_troca_titulo_manual(self):
        self.ev("SessionStart", source="startup")
        self.store.atualizar_sessao("s1", titulo="Meu nome", titulo_manual=1)
        self.ev("Stop", last_assistant_message="Título da sessão: Outro")
        self.assertEqual(self.store.sessao("s1")["titulo"], "Meu nome")

    def test_hook_real_imprime_session_title_em_json(self):
        self.ev("SessionStart", source="startup")
        self.store.atualizar_sessao("s1", titulo="Novos campos (data, taxa)", titulo_fonte="ia")
        dado = {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "cwd": str(self.pasta_hub), "prompt": "segue"}
        r = subprocess.run([sys.executable, str(RAIZ / "hook_entry.py"), "--data-dir", os.environ["CO_DATA_DIR"]],
                           input=json.dumps(dado).encode(), capture_output=True, env=dict(os.environ), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["sessionTitle"], "Novos campos (data, taxa)")


class GeradorTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()
        self.store.adicionar_hub("Hub", str(self.pasta_hub))
        self.store.registrar_sessao("s1", 1)
        self.store.atualizar_sessao("s1", titulo="Preciso adicionar campos", titulo_fonte="prompt")
        self.store.registrar_evento("s1", "UserPromptSubmit", {"prompt": PEDIDO})
        self.store.pedir_titulo("s1")
        self.chamadas: list[str] = []

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def gerador(self, resposta):
        def executar(texto):
            self.chamadas.append(texto)
            if isinstance(resposta, Exception):
                raise resposta
            return resposta
        return titulo.GeradorTitulos(self.store, executar=executar)

    def test_gera_e_grava(self):
        g = self.gerador("Novos campos no relatório de inclusão (data de liquidação, taxa de cessão)\n")
        self.assertTrue(g.atender_um())
        s = self.store.sessao("s1")
        self.assertEqual(s["titulo"], "Novos campos no relatório de inclusão (data de liquidação, taxa de cessão)")
        self.assertEqual(s["titulo_fonte"], "ia")
        self.assertIsNone(self.store.proximo_pedido_titulo())
        self.assertFalse(g.atender_um())

    def test_pedido_que_sobrou_nao_chama_o_modelo_de_novo(self):
        """Pedido de outra versão ou de outra execução, com a conversa já com título."""
        self.store.atualizar_sessao("s1", titulo="Título bom", titulo_fonte="ia")
        self.assertTrue(self.gerador("Outro título").atender_um())
        self.assertEqual((self.store.sessao("s1")["titulo"], self.chamadas), ("Título bom", []))
        self.assertIsNone(self.store.proximo_pedido_titulo())

    def test_falha_conta_no_banco_e_para_no_limite(self):
        for i, resposta in enumerate([RuntimeError("sem rede"), subprocess.TimeoutExpired("claude", 120), "MANTER", "Título"], 1):
            self.store.pedir_titulo("s1")
            self.gerador(resposta).atender_um()  # um gerador novo por vez: como fechar e abrir o Cais
            s = self.store.sessao("s1")
            self.assertEqual((s["titulo"], s["titulo_tentativas"]), ("Preciso adicionar campos", min(i, titulo.MAX_TENTATIVAS)))
            self.assertIsNone(self.store.proximo_pedido_titulo(), "não volta para a fila sozinho")
            self.assertFalse(titulo.precisa_avaliar(s, PEDIDO), "nem no turno seguinte")
        self.assertEqual(len(self.chamadas), titulo.MAX_TENTATIVAS)

    def test_fechar_no_meio_da_chamada_conta(self):
        with self.assertRaises(KeyboardInterrupt):
            titulo.GeradorTitulos(self.store, executar=mock.Mock(side_effect=KeyboardInterrupt)).atender_um()
        self.assertEqual(self.store.sessao("s1")["titulo_tentativas"], 1)

    def test_rename_no_claude_vence(self):
        t = self.tmp / "projects" / "x" / "s1.jsonl"
        escrever_transcript(t, [PEDIDO], titulo="Nome dado com /rename")
        self.store.conn.execute("UPDATE sessoes SET transcript_path = ?, nome = 'Hub 2026-12-29 10:00'", (str(t),))
        self.gerador("Título do modelo").atender_um()
        self.assertEqual((self.store.sessao("s1")["titulo_fonte"], self.chamadas), ("prompt", []))
        self.store.atualizar_sessao("s1", titulo="Gerado antes", titulo_fonte="ia")
        self.assertIsNone(titulo.titulo_para_o_claude(self.store, self.store.sessao("s1")), "não manda por cima do /rename")
        self.store.conn.execute("UPDATE sessoes SET nome = 'Nome dado com /rename', titulo_fonte = 'prompt'")  # é o -n da abertura
        self.store.pedir_titulo("s1")
        self.gerador("Título do modelo").atender_um()
        self.assertEqual(self.store.sessao("s1")["titulo"], "Título do modelo")

    def test_erro_do_modelo_nao_quebra(self):
        self.gerador(RuntimeError("sem rede")).atender_um()
        self.assertEqual(self.store.sessao("s1")["titulo"], "Preciso adicionar campos")
        self.assertIsNone(self.store.proximo_pedido_titulo())

    def test_manual_durante_a_geracao_vence(self):
        def executar(texto):
            self.store.atualizar_sessao("s1", titulo="Nome do usuário", titulo_manual=1)
            return "Título do modelo"
        titulo.GeradorTitulos(self.store, executar=executar).atender_um()
        self.assertEqual(self.store.sessao("s1")["titulo"], "Nome do usuário")

    def test_prompt_durante_a_geracao_nao_gera_outro(self):
        def executar(texto):
            self.chamadas.append(texto)
            titulo.avaliar_no_prompt(self.store, "s1", PEDIDO + " e mais um campo")
            return "Título A"
        g = titulo.GeradorTitulos(self.store, executar=executar)
        while g.atender_um():
            pass
        self.assertEqual((self.store.sessao("s1")["titulo"], len(self.chamadas)), ("Título A", 1))


class UmaVezPorConversaTests(TesteIsolado):
    """O caminho inteiro (hook + thread), com o banco reaberto no meio, como fechar e abrir o Cais."""

    def setUp(self) -> None:
        super().setUp()
        self.chamadas: list[str] = []
        self.store = Store()
        self.hub = self.store.adicionar_hub("Hub", str(self.pasta_hub))

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def reabrir(self):
        self.store.close()
        self.store = Store()

    def turno(self, prompt, sid="s1", source=None):
        base = {"session_id": sid, "cwd": str(self.pasta_hub)}
        if source:
            hook.processar({**base, "hook_event_name": "SessionStart", "source": source}, self.store)
        hook.processar({**base, "hook_event_name": "UserPromptSubmit", "prompt": prompt}, self.store)
        g = titulo.GeradorTitulos(self.store, executar=lambda t: self.chamadas.append(t) or f"Título {len(self.chamadas)}")
        while g.atender_um():
            pass
        return self.store.sessao(sid)["titulo"]

    def muito_depois(self):
        self.store.conn.execute("UPDATE sessoes SET titulo_avaliado_em = '2020-01-01T00:00:00+00:00'")
        self.store.conn.commit()

    def test_reabrir_e_retomar_nao_geram_outro(self):
        self.assertEqual(self.turno(PEDIDO, source="startup"), "Título 1")
        for source in (None, "resume", "compact"):
            self.reabrir()
            self.muito_depois()
            self.assertEqual(self.turno("Agora outro assunto: investiga a fila que parou de andar desde ontem", source=source), "Título 1")
        self.assertEqual(len(self.chamadas), 1)
        self.assertEqual(self.turno(PEDIDO, sid="s2", source="startup"), "Título 2", "outra conversa tem o dela")

    def test_titulo_do_usuario_fica_e_apagar_devolve_o_gerado(self):
        self.turno(PEDIDO, source="startup")
        for nome in ("Meu nome", "Meu outro nome"):
            self.store.editar_sessao("s1", self.hub["id"], titulo=nome)
            self.reabrir()
            self.muito_depois()
            self.assertEqual(self.turno(PEDIDO, source="resume"), nome)
        self.assertEqual(self.store.editar_sessao("s1", self.hub["id"], titulo="")["titulo"], "Título 1")
        self.assertEqual(self.store.editar_sessao("s1", self.hub["id"], titulo="")["titulo"], "Título 1", "apagar de novo não perde")
        self.assertEqual((self.turno(PEDIDO), len(self.chamadas)), ("Título 1", 1))

    def test_nome_dado_durante_a_geracao_e_apagado_nao_gera_outro(self):
        def executar(texto):
            self.chamadas.append(texto)
            if len(self.chamadas) == 1:
                self.store.editar_sessao("s1", self.hub["id"], titulo="Meu nome")
            return f"Gerado {len(self.chamadas)}"

        def turno(prompt):
            hook.processar({"session_id": "s1", "cwd": str(self.pasta_hub), "hook_event_name": "UserPromptSubmit", "prompt": prompt}, self.store)
            g = titulo.GeradorTitulos(self.store, executar=executar)
            while g.atender_um():
                pass
            return self.store.sessao("s1")["titulo"]

        self.assertEqual(turno(PEDIDO), "Meu nome")
        self.assertFalse(titulo.falta_titulo({**self.store.sessao("s1"), "titulo_manual": 0}), "já houve uma geração, mesmo coberta")
        s = self.store.editar_sessao("s1", self.hub["id"], titulo="")
        self.assertEqual((s["titulo"], s["titulo_fonte"]), ("Gerado 1", "ia"))
        self.reabrir()
        self.muito_depois()
        self.assertEqual((turno(PEDIDO + " e outro campo"), len(self.chamadas)), ("Gerado 1", 1))

    def test_nome_dado_antes_do_primeiro_pedido_e_apagado_gera_uma_vez(self):
        hook.processar({"session_id": "s1", "cwd": str(self.pasta_hub), "hook_event_name": "SessionStart", "source": "startup"}, self.store)
        self.store.editar_sessao("s1", self.hub["id"], titulo="Meu nome")
        self.assertEqual((self.turno(PEDIDO), self.chamadas), ("Meu nome", []))
        self.store.editar_sessao("s1", self.hub["id"], titulo="")
        self.assertEqual((self.turno(PEDIDO), self.turno(PEDIDO), len(self.chamadas)), ("Título 1", "Título 1", 1))


class LauncherToolkitTests(TesteIsolado):
    def hub(self):
        return {"id": 1, "nome": "Hub", "pasta": str(self.pasta_hub)}

    def test_toolkit_carregado(self):
        lanc = launcher.montar(self.hub(), "novo")
        self.assertIn(f"--plugin-dir '{launcher.TOOLKIT}'", lanc.linha)
        self.assertLess(lanc.linha.index("--plugin-dir"), lanc.linha.index("--settings"))
        self.assertIn("--plugin-dir", launcher.linha_retomar("abc"))

    def test_toolkit_desligado(self):
        with mock.patch.dict(os.environ, {launcher.ENV_TOOLKIT: "0"}):
            self.assertNotIn("--plugin-dir", launcher.montar(self.hub(), "novo").linha)

    def test_plugin_tem_manifesto_e_skill(self):
        manifesto = json.loads((launcher.TOOLKIT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifesto["name"], "cais")
        self.assertTrue(titulo.SKILL.is_file())
        self.assertIn("name: titulo-da-sessao", titulo.SKILL.read_text(encoding="utf-8"))


class PrioridadeNaListaTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.app = criar_app(token="t")
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = "t"
        self.hid = self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).json()["id"]

    def tearDown(self) -> None:
        self.app.state.store.close()
        super().tearDown()

    def test_titulo_gerado_vence_custom_e_primeiro_prompt(self):
        t = sessions.transcript_esperado(str(self.pasta_hub), "s1")
        escrever_transcript(t, [PEDIDO], titulo="Algum custom-title")
        st = self.app.state.store
        st.registrar_sessao("s1", self.hid, transcript_path=str(t))
        st.atualizar_sessao("s1", titulo="Novos campos no relatório de inclusão", titulo_fonte="ia")
        s = [x for x in self.cli.get(f"/api/hubs/{self.hid}/sessoes").json() if x["session_id"] == "s1"][0]
        self.assertEqual(s["titulo"], "Novos campos no relatório de inclusão")

    def test_thread_de_titulos_nao_sobe_nos_testes(self):
        self.assertIsNone(self.app.state.titulos._thread)

