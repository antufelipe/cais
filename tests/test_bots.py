"""Bots do OpenBot nas abas (co/bots.py) e as ferramentas novas do membro: torre, novidades, evidências, histórico,
cartões, fila com revisão e chave, avisos por evento, kit em dia e linha de comando."""

from __future__ import annotations

import io
import json
import time
import unittest
from tests.base import WINDOWS
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tests.fakes import a as fala
from tests.fakes import escrever_jsonl, u
from tests.openbot_falso import OpenBotFalso
from tests.test_membros import AID, BaseMembros

from co import bordo, cais_mcp, config, estado, launcher, membros, sessions
from co.bots import VIGIA_INTERVALO_S, VIGIA_JUNTAR_S, evento_da_mudanca


class ComOpenBot(BaseMembros):
    NIVEL = "controle"

    def setUp(self) -> None:
        super().setUp()
        self.falso = OpenBotFalso(agentes=[{"id": AID, "name": "Bot Teste", "routines": []}]).iniciar()
        t = self.abrir()
        self.a, self.sid = t["tid"], t["session_id"]
        for tipo, extra in (("SessionStart", {"source": "startup"}), ("UserPromptSubmit", {"prompt": "ajusta o frete"}),
                            ("Stop", {"last_assistant_message": "Frete ajustado."})):
            self.hook(self.a, tipo, self.sid, **extra)
        self.term = self.app.state.terminais.obter(self.a)
        self.term.ultima_digitacao = 0
        self.mid = self.kit(nivel=self.NIVEL, projetos_controle=[self.hid])["membro"]["id"]
        self.botc = self.bot(self.token_do_arquivo())
        self.bots = self.app.state.bots

    def tearDown(self) -> None:
        self.sala.parar()
        self.falso.fechar()
        super().tearDown()

    def ligar(self) -> None:
        self.cli.put("/api/preferencias/openbot", json={"ligado": True, "origem": "manual", "porta": self.falso.porta,
                                                         "token": self.falso.token})
        self.esperar(lambda: self.sala.agentes)

    def esperar(self, cond, s: float = 8):
        fim = time.time() + s
        while time.time() < fim:
            r = cond()
            if r:
                return r
            time.sleep(0.03)
        self.fail("não aconteceu a tempo")

    def posts(self) -> list[str]:
        return [c[3]["text"] for c in self.falso.recebidos if c[0] == "POST" and c[1].endswith("/messages")]

    def resumo(self) -> dict:
        return next(x for x in self.cli.get("/api/terminais").json() if x["tid"] == self.a)


class PresencaTests(ComOpenBot):
    def test_ferramenta_na_aba_aparece_ao_vivo_e_expira(self):
        self.assertEqual(self.resumo()["bots"], [])
        self.botc.get(f"/api/membro/abas/{self.a[:6]}/ler")
        b = self.resumo()["bots"]
        self.assertEqual([(x["nome"], x["o_que"], x["sentido"]) for x in b], [("Bot Teste", "ler", "bot")])
        ativ = self.cli.get(f"/api/terminais/{self.a}/bots").json()["atividade"]
        self.assertEqual(ativ[0]["ferramenta"], "ler", "id curto vira a aba inteira no histórico")
        self.assertEqual(self.resumo()["bots_passaram"], [], "quem está aqui não aparece como quem passou")
        with mock.patch("co.bots.time.time", return_value=time.time() + 60):
            self.assertEqual(self.resumo()["bots"], [])
            self.assertEqual([x["nome"] for x in self.resumo()["bots_passaram"]], ["Bot Teste"])
        with mock.patch("co.bots.time.time", return_value=time.time() + 3600):
            self.assertEqual(self.resumo()["bots_passaram"], [])

    def test_historico_segue_a_conversa_na_aba_nova(self):
        self.hook(self.a, "UserPromptSubmit", self.sid, prompt="x")
        self.botc.get(f"/api/membro/abas/{self.a[:6]}/ler")
        self.cli.delete(f"/api/terminais/{self.a}")
        nova = self.abrir(modo="resume", session_id=self.sid)["tid"]
        self.assertEqual([x["ferramenta"] for x in self.cli.get(f"/api/terminais/{nova}/bots").json()["atividade"]], ["ler"])

    def test_recusa_nao_vira_presenca(self):
        self.cli.put(f"/api/membros/{self.mid}", json={"projetos_controle": []})
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "x"}).status_code, 403)
        self.assertEqual(self.resumo()["bots"], [])


class ChamadoTests(ComOpenBot):
    def test_usuario_chama_da_aba_e_a_resposta_fica_no_bordo(self):
        self.falso.resposta = "Falta testar o cupom."
        self.ligar()
        r = self.cli.post(f"/api/terminais/{self.a}/bots/chamar", json={"agente_id": AID, "texto": "o que falta?"})
        self.assertEqual(r.status_code, 202, r.text)
        texto = self.posts()[-1]
        for parte in ("[Cais · chamado]", self.a[:6], "ajusta o frete", "Frete ajustado.", "o que falta?", "evidencias("):
            self.assertIn(parte, texto)
        c = self.esperar(lambda: [x for x in self.cli.get(f"/api/terminais/{self.a}/bordo").json()["bots"]["chamados"]
                                  if x["situacao"] == "respondeu"])[0]
        self.assertEqual((c["origem"], c["texto"], c["resposta"]), ("voce", "o que falta?", "Falta testar o cupom."))
        self.assertEqual(self.resumo()["bots"], [])
        self.cli.delete(f"/api/terminais/{self.a}/bots/chamados/{c['id']}")
        self.assertEqual(self.cli.get(f"/api/terminais/{self.a}/bots").json()["chamados"], [])

    def test_aba_chama_pelo_tunel_e_aparece_nos_dois_lados(self):
        self.falso.passos = ["queued", "running"]  # nunca termina
        self.ligar()
        self.cli.post("/api/tunel/mensagens", json={"texto": "pode revisar?", "para": "ob:Bot-Teste"}, headers={"X-CO-Tid": self.a})
        b = self.resumo()["bots"]
        self.assertEqual([(x["sentido"], x["o_que"]) for x in b], [("aba", "pensando")])

    def test_sem_leitura_do_projeto_nao_manda_nada(self):
        self.ligar()
        self.cli.put(f"/api/membros/{self.mid}", json={"projetos_leitura": []})
        r = self.cli.post(f"/api/terminais/{self.a}/bots/chamar", json={"agente_id": AID, "texto": "oi"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.posts(), [])

    def test_openbot_desligado_e_fechado(self):
        r = self.cli.post(f"/api/terminais/{self.a}/bots/chamar", json={"agente_id": AID, "texto": "oi"})
        self.assertEqual(r.status_code, 503)
        self.assertIsNone(self.cli.get(f"/api/terminais/{self.a}/bordo").json()["bots"], "desligado e sem histórico: sem seção")
        self.ligar()
        self.falso.fechar()
        r = self.cli.post(f"/api/terminais/{self.a}/bots/chamar", json={"agente_id": AID, "texto": "oi"})
        self.assertEqual(r.status_code, 503)
        b = self.cli.get(f"/api/terminais/{self.a}/bots").json()
        self.assertEqual((b["chamados"][0]["situacao"], b["vivos"]), ("falhou", []))


class EscritaTests(ComOpenBot):
    def escrever(self, **corpo):
        return self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "rode os testes", **corpo})

    def test_revisao_velha_recusa(self):
        rev = self.botc.get(f"/api/membro/abas/{self.a}").json()["revisao"]
        self.hook(self.a, "Notification", self.sid, notification_type="permission_prompt", message="Claude needs your permission")
        r = self.escrever(revisao=rev)
        self.assertEqual(r.status_code, 409)
        self.assertIn("mudou", r.json()["detail"])
        self.assertEqual(self.term.proc.escrito, [])

    def test_revisao_atual_entrega_e_a_chave_nao_repete(self):
        rev = self.botc.get(f"/api/membro/abas/{self.a}").json()["revisao"]
        r = self.escrever(revisao=rev, chave="k1").json()
        self.assertEqual(r["resultado"], "entregue")
        n = len(self.term.proc.escrito)
        self.assertTrue(self.escrever(revisao=rev, chave="k1").json()["repetido"])
        self.assertEqual(len(self.term.proc.escrito), n)

    def test_aba_parada_nao_passa_por_livre(self):
        """Voltou na partida sem abrir o agente: o bot vê que ela está parada, e nada do que ele manda abre a aba."""
        lanc = launcher.Lancamento(argv=[], cwd=str(self.pasta_hub), env={}, session_id=None, modo="novo", cli="cursor-agent")
        p = self.app.state.terminais.estacionar(self.hid, "Cursor", lanc).tid
        antes = len(self.app.state.terminais.lancados)
        t = self.botc.get("/api/membro/torre").json()
        self.assertEqual([x["tid"] for x in t["livres"]], [self.a])
        self.assertEqual([x["tid"] for x in t["paradas"]], [p])
        self.assertEqual((t["trabalhando"], t["com_erro"], t["esperando_usuario"]), ([], [], []))
        aba = {x["tid"]: x for x in self.botc.get("/api/membro/estrutura").json()["abas"]}
        self.assertEqual((aba[p]["parada"], aba[p]["vivo"], aba[self.a]["parada"]), (True, False, False))
        self.assertEqual(self.botc.post(f"/api/membro/abas/{p}/escrever", json={"texto": "oi"}).status_code, 409)
        self.app.state.fila.passo()
        self.bots.passo_vigias()
        self.assertEqual(len(self.app.state.terminais.lancados), antes)

    def test_ocupada_vai_para_a_fila_com_validade_e_cancela(self):
        self.hook(self.a, "UserPromptSubmit", self.sid, prompt="outra coisa")
        self.assertEqual(self.escrever().status_code, 409, "sem fila=true, recusa como antes")
        r = self.escrever(fila=True, validade_min=30).json()
        self.assertEqual((r["resultado"], r["motivo"], r["vale_min"]), ("na_fila", "ocupada", 30))
        f = self.resumo()["fila"]
        self.assertEqual((f[0]["de"], f[0]["texto"]), ("ob:Bot-Teste", "[OpenBot · Bot Teste] rode os testes"))
        self.assertEqual(self.botc.get(f"/api/membro/abas/{self.a}").json()["fila_sua"][0]["id"], r["id"])
        self.assertEqual(self.botc.delete(f"/api/membro/fila/{r['id']}").status_code, 200)
        self.assertEqual(self.resumo()["fila"], [])
        # a do usuário o bot não cancela
        mid = self.cli.post(f"/api/terminais/{self.a}/fila", json={"texto": "minha"}).json()["id"]
        self.assertEqual(self.botc.delete(f"/api/membro/fila/{mid}").status_code, 404)

    def test_validade_vencida_descarta(self):
        self.hook(self.a, "UserPromptSubmit", self.sid, prompt="outra coisa")
        self.escrever(fila=True, validade_min=1)
        with mock.patch("co.fila.time.time", return_value=time.time() + 120):
            self.app.state.fila.passo()
        self.assertEqual(self.app.state.fila.da_aba(self.a), [])
        self.assertEqual(self.term.proc.escrito, [])

    def test_confianca_recusa_mesmo_com_fila(self):
        self.term._publicar("Do you trust the files in this folder?\r\n❯ 1. Yes, proceed\r\nEnter to confirm")
        self.assertEqual(self.escrever(fila=True).status_code, 409)
        self.assertEqual(self.app.state.fila.da_aba(self.a), [])

    def test_nao_passa_na_frente_da_fila_do_usuario(self):
        self.store.conn.execute("INSERT INTO fila_mensagens (tid, texto, criada_em, situacao) VALUES (?, 'minha', '2026-01-01', 'retida')", (self.a,))
        self.store.conn.commit()
        self.assertEqual(self.escrever().status_code, 409)
        self.assertEqual(self.escrever(fila=True).json()["na_frente"], 1)


class LeituraNovaTests(ComOpenBot):
    NIVEL = "conversa"

    def kit(self, nivel="leitura", **extra):  # Conversa: sem lista de controle
        extra.pop("projetos_controle", None)
        return super().kit(nivel=nivel, **extra)

    def test_pergunta_aberta_mostra_a_hora_dela(self):
        """A aba mexeu depois (outro bot escreveu): a pergunta não fica mais nova por isso."""
        cedo = estado.iso(time.time() - 3000)
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), self.sid),
                       [u("oi"), fala("Publico hoje?", ts=cedo), u("[OpenBot · Hal] chegou?"), fala("Chegou.", ts=estado.iso(time.time()))])
        self.hook(self.a, "Stop", self.sid)
        x = self.botc.get("/api/membro/torre").json()["esperando_usuario"][0]
        self.assertEqual((x["pergunta"], x["desde"]), ("Publico hoje?", cedo))

    def test_torre_agrupa_e_traz_cartoes_visiveis(self):
        t = self.botc.get("/api/membro/torre").json()
        self.assertEqual([x["tid"] for x in t["livres"]], [self.a])
        self.hook(self.a, "UserPromptSubmit", self.sid, prompt="x")
        self.hook(self.a, "StopFailure", self.sid, error="rate_limit",
                  last_assistant_message="You've hit your session limit · resets 11:59pm (America/Sao_Paulo)")
        t = self.botc.get("/api/membro/torre").json()
        self.assertTrue(t["no_limite"][0]["limite_volta_em"])
        self.assertTrue(t["cursor"].isdigit())

    def test_novidades_com_cursor(self):
        n = self.botc.get("/api/membro/novidades").json()
        self.assertEqual([x["o_que"] for x in n["novidades"]], ["pedido", "terminou"])
        self.assertEqual(self.botc.get("/api/membro/novidades", params={"cursor": n["cursor"]}).json()["novidades"], [])
        self.hook(self.a, "UserPromptSubmit", self.sid, prompt="agora o cupom")
        n2 = self.botc.get("/api/membro/novidades", params={"cursor": n["cursor"]}).json()
        self.assertEqual([x["texto"] for x in n2["novidades"]], ["agora o cupom"])
        self.assertEqual(self.botc.get("/api/membro/novidades", params={"cursor": "x"}).status_code, 400)

    def test_cartao_do_bot_na_torre_e_resposta_volta_para_ele(self):
        self.ligar()
        r = self.botc.post("/api/membro/assunto", json={"assunto": "deploy", "projeto": "A", "titulo": "Deploy", "pergunta": "Pode subir?",
                                                        "opcoes": ["Subir", "Esperar"]})
        self.assertEqual(r.status_code, 200, r.text)
        c = self.cli.get("/api/torre").json()["assuntos"][0]
        self.assertEqual((c["bot"]["nome"], c["coluna"], c["projeto"]), ("Bot Teste", "voce", "A"))
        r = self.cli.post(f"/api/assuntos/{c['id']}/responder", json={"texto": "Subir"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.posts()[-1], "[Cais · Deploy] Subir")
        self.assertIsNone(self.cli.get("/api/torre").json()["assuntos"][0]["pergunta"])

    def test_aba_com_o_mesmo_nome_nao_toma_o_cartao_do_bot(self):
        self.botc.post("/api/membro/assunto", json={"assunto": "deploy", "projeto": "A", "pergunta": "Pode?"})
        self.cli.post("/api/torre/eu/assunto", json={"assunto": "deploy", "proximo": "meu"}, headers={"X-CO-Tid": self.a})
        self.assertEqual(len(self.cli.get("/api/torre").json()["assuntos"]), 2)

    def test_historico_respeita_projetos_de_leitura(self):
        for rota in ("/api/membro/buscar?q=frete", "/api/membro/torre", "/api/membro/novidades"):
            self.assertEqual(self.botc.get(rota).status_code, 200, rota)
        self.cli.put(f"/api/membros/{self.mid}", json={"projetos_leitura": []})
        self.assertEqual(self.botc.get("/api/membro/conversa", params={"conversa": self.sid}).status_code, 404)
        self.assertEqual(self.botc.get("/api/membro/novidades").json()["novidades"], [])
        self.assertEqual(self.botc.get("/api/membro/buscar", params={"q": "frete", "projeto": "A"}).status_code, 404)
        self.assertEqual(self.botc.post("/api/membro/assunto", json={"assunto": "x", "projeto": "A"}).status_code, 404)

    def test_nivel(self):
        self.cli.put(f"/api/membros/{self.mid}", json={"nivel": "leitura"})
        self.assertEqual(self.botc.post("/api/membro/assunto", json={"assunto": "x"}).status_code, 403)
        self.assertEqual(self.botc.post("/api/membro/vigias", json={"eventos": ["erro"]}).status_code, 403)
        self.assertEqual(self.botc.delete("/api/membro/fila/1").status_code, 403)


class VigiaTests(ComOpenBot):
    def test_mudancas(self):
        for antes, depois, ev in (("trabalhando", "concluido", "concluiu"), ("trabalhando", "aguardando_permissao", "precisa_de_voce"),
                                  ("trabalhando", "limite", "limite"), ("limite", "trabalhando", "limite_voltou"), (None, "concluido", None),
                                  ("concluido", "trabalhando", None), ("concluido", "ocioso", None), ("trabalhando", "erro", "erro")):
            self.assertEqual(evento_da_mudanca(antes, depois), ev, (antes, depois))

    def test_acorda_uma_vez_junta_e_respeita_o_intervalo(self):
        self.ligar()
        r = self.botc.post("/api/membro/vigias", json={"eventos": ["concluiu", "nada"], "projeto": "A", "horas": 2}).json()
        self.assertEqual(r["eventos"], ["concluiu"])
        base = time.time()

        def passo(em):
            with mock.patch("co.bots.time.time", return_value=base + em):
                self.bots.passo_vigias()
        passo(0)
        self.hook(self.a, "UserPromptSubmit", self.sid, prompt="x")
        passo(1)
        self.hook(self.a, "Stop", self.sid)
        passo(2)
        self.assertEqual(self.posts(), [], "espera juntar")
        passo(2 + VIGIA_JUNTAR_S)
        self.assertEqual(len(self.posts()), 1)
        self.assertIn("[Cais · aviso]", self.posts()[0])
        self.assertIn(self.a[:6], self.posts()[0])
        self.hook(self.a, "UserPromptSubmit", self.sid, prompt="y")
        passo(12)
        self.hook(self.a, "Stop", self.sid)
        passo(13)
        passo(14 + VIGIA_JUNTAR_S)
        self.assertEqual(len(self.posts()), 1, "intervalo entre avisos")
        passo(14 + VIGIA_INTERVALO_S)
        self.assertEqual(len(self.posts()), 2)
        v = self.cli.get(f"/api/membros/agente/{AID}").json()["membro"]["vigias"]
        self.assertEqual(v[0]["avisos"], 2)
        self.cli.delete(f"/api/membros/{self.mid}/vigias/{v[0]['id']}")
        self.assertEqual(self.bots.passo_vigias(), 0)

    def test_evento_invalido_e_desligar(self):
        self.assertEqual(self.botc.post("/api/membro/vigias", json={"eventos": ["nada"]}).status_code, 400)
        self.botc.post("/api/membro/vigias", json={"eventos": ["erro"], "tid": self.a[:6]})
        self.assertEqual(self.botc.delete("/api/membro/vigias").json()["paradas"], 1)


class KitTests(ComOpenBot):
    def test_atalho_e_atualizacao_sozinha(self):
        atalho = self.pasta_ag / membros.ARQ_ATALHO
        self.assertIn("cais_mcp.py", atalho.read_text(encoding="utf-8"))
        self.assertNotIn(self.token_do_arquivo(), atalho.read_text(encoding="utf-8"))
        m = lambda: self.cli.get(f"/api/membros/agente/{AID}").json()["membro"]  # noqa: E731
        self.assertTrue(m()["kit_em_dia"])
        skill = self.pasta_ag / ".claude" / "skills" / "cais" / "SKILL.md"
        skill.write_text("versão velha", encoding="utf-8")
        self.assertFalse(m()["kit_em_dia"])
        self.sala.ao_agentes([{"id": AID, "nome": "Bot Teste", "rotinas": []}])
        self.assertTrue(m()["kit_em_dia"])
        self.assertIn("name: cais", skill.read_text(encoding="utf-8"))

    def test_nao_mexe_no_agente_de_outro_cais(self):
        cred = self.pasta_ag / ".cais" / "membro.json"
        cred.write_text(json.dumps({**json.loads(cred.read_text(encoding="utf-8")), "token": "cais_m_" + "z" * 30}), encoding="utf-8")
        atalho = self.pasta_ag / membros.ARQ_ATALHO
        atalho.write_text("do outro", encoding="utf-8")
        self.assertEqual(membros.atualizar_kits(membros.Membros(self.store), self.agentes), [])
        self.assertEqual(atalho.read_text(encoding="utf-8"), "do outro")

    def test_apresentacao(self):
        self.ligar()
        r = self.kit(nivel="controle", projetos_controle=[self.hid], apresentar=True)
        self.assertTrue(r["apresentado"])
        texto = self.posts()[-1]
        self.assertIn("[Cais · boas-vindas]", texto)
        self.assertIn(membros.ARQ_ATALHO.name if WINDOWS else str(membros.ARQ_ATALHO), texto)
        self.assertNotIn("cais_m_", texto, "o token nunca vai na mensagem")
        self.falso.fechar()
        r = self.kit(nivel="controle", projetos_controle=[self.hid], apresentar=True)
        self.assertEqual((r["apresentado"], r["apresentacao_falhou"]), (False, "fechado"), "o kit vale mesmo sem a mensagem")

    def test_apresentar_de_novo(self):
        r = self.cli.post(f"/api/membros/{self.mid}/apresentar")
        self.assertEqual(r.status_code, 503, "OpenBot desligado: diz que não saiu")
        self.ligar()
        self.assertEqual(self.cli.post(f"/api/membros/{self.mid}/apresentar").json(), {"ok": True})
        self.assertIn("[Cais · boas-vindas]", self.posts()[-1])
        self.assertEqual(self.cli.post("/api/membros/9999/apresentar").status_code, 404)

    def test_revogar_leva_o_atalho(self):
        self.cli.post(f"/api/membros/{self.mid}/revogar", json={"remover_skill": True})
        self.assertFalse((self.pasta_ag / ".cais").exists())


class LinhaDeComandoTests(unittest.TestCase):
    class ApiFalsa:
        def __init__(self):
            self.pedidos = []

        def chamar(self, metodo, caminho, corpo=None, query=None):
            self.pedidos.append((metodo, caminho, corpo, query))
            return 200, {"ok": True, "nivel": "controle"}

    def rodar(self, *args, entrada=None):
        api = self.ApiFalsa()
        fora, erro = io.StringIO(), io.StringIO()
        with redirect_stdout(fora), redirect_stderr(erro):
            cod = cais_mcp.linha_de_comando(list(args), cais_mcp.Servidor(env={}, api=api), entrada)
        return cod, api.pedidos, fora.getvalue(), erro.getvalue()

    def test_tipos_listas_e_stdin(self):
        cod, p, _, _ = self.rodar("avisar_me", "eventos=concluiu,erro", "horas=1,5")
        self.assertEqual((cod, p[0][2]), (0, {"eventos": ["concluiu", "erro"], "horas": 1.5}))
        _, p, _, _ = self.rodar("assunto", "assunto=x", "opcoes=Sim, já;Não", "fechar=true")
        self.assertEqual(p[0][2], {"assunto": "x", "opcoes": ["Sim, já", "Não"], "fechar": True})
        _, p, _, _ = self.rodar("escrever", "tid=abc123", "texto=-", "fila=sim", entrada=io.BytesIO('com "aspas" & cia'.encode()))
        self.assertEqual(p[0][2], {"fila": True, "texto": 'com "aspas" & cia'})

    def test_erros_dizem_o_que_falta(self):
        for args, parte in ((("nada",), "desconhecida"), (("ler",), "tid"), (("ler", "aba=1"), "tid, n"), (("ler", "tid=a", "n=x"), "inválido")):
            cod, p, _, erro = self.rodar(*args)
            self.assertEqual((cod, p), (2, []), args)
            self.assertIn(parte, erro)

    def test_ajuda(self):
        cod, _, fora, _ = self.rodar("ajuda")
        self.assertEqual(cod, 0)
        self.assertIn("escrever tid texto [revisao]", fora)


class ProvasTests(unittest.TestCase):
    def test_reconhece_so_o_comeco_do_comando(self):
        for cmd, tipo in (("pytest -q", "teste"), ("cd app && npm test", "teste"), (".venv/Scripts/python.exe -W ignore -m unittest tests.x", "teste"),
                          ("CI=1 npx vitest run", "teste"), ("npm run lint; npm run build", "checagem"), ("git commit -m 'pytest ok'", "commit"),
                          ("grep -rn pytest .", None), ("pip install pytest", None), ("cat package.json", None), ("git push origin main", "push"),
                          ("cargo test --all | tail -5", "teste"), ("npm run dev", None), ("make", "build")):
            self.assertEqual(bordo.tipo_de_prova(cmd), tipo, cmd)

    def test_resultado(self):
        self.assertEqual(bordo.resultado_da_prova("pytest", "3 passed", False), "ok")
        self.assertEqual(bordo.resultado_da_prova("pytest", "", True), "falhou")
        self.assertEqual(bordo.resultado_da_prova("pytest | tail", "1 failed, 3 passed", False), "falhou")
        self.assertEqual(bordo.resultado_da_prova("pytest | tail", "...", False), "incerto")
        self.assertEqual(bordo.resultado_da_prova("pytest | tail", "3 passed", False), "ok")
        self.assertEqual(bordo.resultado_da_prova("npm test", "0 failed, 9 passed", False), "ok")
        self.assertEqual(bordo.resultado_da_prova("npm test || true", "x", False), "ok")

    def test_teste_antes_da_edicao_nao_vale(self):
        def uso(i, nome, **entrada):
            return {"type": "assistant", "timestamp": f"2026-09-29T10:00:{i:02d}Z", "message": {
                "model": "m", "content": [{"type": "tool_use", "id": f"t{i}", "name": nome, "input": entrada}]}}

        def fim(i, texto="ok", erro=False):
            return {"type": "user", "timestamp": f"2026-09-29T10:00:{i:02d}Z", "message": {
                "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": texto, "is_error": erro}]}}
        acc = bordo.acc_vazio()
        for d in (uso(1, "Bash", command="pytest"), fim(1, "3 passed")):
            bordo.aplicar_linha(acc, d)
        self.assertFalse(bordo.provas(acc)["sem_teste"], "sem edição não há o que cobrar")
        self.assertIsNone(bordo.provas(acc)["sem_teste_motivo"])
        for d in (uso(2, "Edit", file_path="/x/a.py", old_string="a", new_string="b"), fim(2)):
            bordo.aplicar_linha(acc, d)
        p = bordo.provas(acc)
        self.assertTrue(p["sem_teste"] and p["itens"][0]["antes_da_edicao"])
        self.assertEqual(p["sem_teste_motivo"], "antes")
        for d in (uso(3, "Bash", command="pytest"), fim(3, "1 failed", True)):
            bordo.aplicar_linha(acc, d)
        self.assertEqual((bordo.provas(acc)["sem_teste"], bordo.provas(acc)["itens"][0]["resultado"]), (True, "falhou"))
        self.assertEqual(bordo.provas(acc)["sem_teste_motivo"], "falhou")
        for d in (uso(4, "Bash", command="pytest | tail"), fim(4, "...")):
            bordo.aplicar_linha(acc, d)
        self.assertEqual((bordo.provas(acc)["sem_teste"], bordo.provas(acc)["sem_teste_motivo"]), (True, "incerto"))
        for d in (uso(5, "Bash", command="pytest"), fim(5, "3 passed")):
            bordo.aplicar_linha(acc, d)
        self.assertEqual((bordo.provas(acc)["sem_teste"], bordo.provas(acc)["sem_teste_motivo"]), (False, None))

    def test_edicao_sem_nenhum_teste(self):
        acc = bordo.acc_vazio()
        acc["edicao"] = {"passo": 3, "ts": "2026-09-29T10:00:00Z"}
        self.assertEqual((bordo.provas(acc)["sem_teste"], bordo.provas(acc)["sem_teste_motivo"]), (True, "nenhum"))

    def test_todo_motivo_tem_texto_nas_duas_linguas(self):
        for lingua in ("pt-BR", "en"):
            textos = (config.RAIZ / "static" / "i18n" / f"{lingua}.js").read_text(encoding="utf-8")
            for motivo in ("nenhum", "antes", "falhou", "incerto"):
                self.assertIn(f'"provasSemTeste_{motivo}":', textos)


class ChoquesTests(ComOpenBot):
    def test_duas_abas_no_mesmo_arquivo(self):
        outra = self.abrir()
        for tid, sid, arquivos in ((self.a, self.sid, ["x.ts", "so_a.ts"]), (outra["tid"], outra["session_id"], ["x.ts"])):
            blocos = [{"type": "tool_use", "id": f"{tid}{i}", "name": "Edit", "input": {"file_path": str(self.pasta_hub / n), "old_string": "a", "new_string": "b"}}
                      for i, n in enumerate(arquivos)]
            fala_ = fala("ok")
            fala_["message"]["content"] = blocos
            fala_["timestamp"] = estado.iso(time.time())
            volta = u("x")
            volta["message"]["content"] = [{"type": "tool_result", "tool_use_id": b["id"], "content": "ok"} for b in blocos]
            volta["timestamp"] = estado.iso(time.time())
            escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), sid), [u("mexe"), fala_, volta])
            self.assertEqual(self.cli.get(f"/api/terminais/{tid}/bordo").status_code, 200)
        depois = time.monotonic() + 60  # vence os caches curtos
        with mock.patch("co.server.time.monotonic", return_value=depois):
            n = {x["tid"]: x["choques"] for x in self.cli.get("/api/terminais").json()}
        self.assertEqual(n, {self.a: 1, outra["tid"]: 1})


class PreferenciaTituloTests(ComOpenBot):
    def test_ligada_por_padrao_e_desliga(self):
        self.assertEqual(self.cli.get("/api/preferencias/titulo").json(), {"ligada": True})
        self.cli.put("/api/preferencias/titulo", json={"ligada": False})
        self.assertEqual(self.cli.get("/api/preferencias/titulo").json(), {"ligada": False})


class EvidenciasTests(ComOpenBot):
    def test_pela_rota(self):
        def evid():
            return self.botc.get(f"/api/membro/abas/{self.a[:6]}/evidencias").json()
        self.assertFalse(evid()["disponivel"], "sem conversa gravada, diz que não tem")
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), self.sid), [u("oi"), fala("pronto")])
        self.assertTrue(evid()["disponivel"])

    def test_aba_reaberta_conta_o_ultimo_pedido_pela_conversa(self):
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), self.sid),
                       [u("migra o banco"), fala("migrei"), u("[Request interrupted by user]")])
        self.store.conn.execute("DELETE FROM eventos")  # como numa aba recém-reaberta: os eventos são da anterior
        self.store.conn.commit()
        r = self.botc.get(f"/api/membro/abas/{self.a[:6]}").json()
        self.assertEqual((r["ultimo_prompt"], r["ultima_resposta"]), ("migra o banco", "migrei"))

    def test_o_que_nao_foi_reconhecido_aparece(self):
        def cmd(i, **entrada):
            d = fala("")
            d["message"]["content"] = [{"type": "tool_use", "id": f"c{i}", "name": "PowerShell", "input": entrada}]
            return d
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), self.sid), [
            u("testa"), cmd(1, command="./t.ps1", description="Roda a suíte pelo script"),
            cmd(2, command="pytest", description="Suíte em fundo", run_in_background=True), fala("ok")])
        r = self.botc.get(f"/api/membro/abas/{self.a[:6]}/evidencias").json()
        self.assertEqual([(x["comando"], x["tipo"], x["fundo"]) for x in r["nao_reconhecidos"]],
                         [("Suíte em fundo", "teste", True), ("Roda a suíte pelo script", None, False)])
        self.assertEqual((r["provas"], r["comandos_no_turno"]), ([], 2))
        itens = self.botc.get(f"/api/membro/abas/{self.a[:6]}/ler?n=1").json()["itens"]
        self.assertIn("Roda a suíte pelo script", [x.get("resumo") for x in itens])

    def test_cartao_de_uma_aba(self):
        self.assertEqual(self.botc.post("/api/membro/assunto", json={"assunto": "falta", "tid": self.a[:6], "proximo": "rever"}).status_code, 200)
        a = next(x for x in self.cli.get("/api/torre").json()["assuntos"] if x["slug"] == "falta")
        self.assertEqual((a["tid"], a["hub_id"], a["bot"] is not None), (self.a, self.hid, True))
        self.botc.post("/api/membro/assunto", json={"assunto": "falta", "proximo": "outro"})
        self.assertEqual(self.app.state.assuntos.um(a["id"])["tid"], self.a, "atualizar sem tid mantém a aba")
        self.assertEqual(self.botc.post("/api/membro/assunto", json={"assunto": "z", "tid": "ffffff"}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
