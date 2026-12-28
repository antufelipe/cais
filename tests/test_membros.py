"""Membros externos e Ferramental do Cais (co/membros.py, co/ferramental.py): token, níveis, kit de boas-vindas,
detecção de agente novo, revogação, túnel com pares ob: e as travas do nível Controle.

Tudo em pastas temporárias: a base dos agentes é OPENBOT_AGENTS_DIR (tests/base.py), nunca ~/OpenBot real."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tests.fakes import TOKEN, TesteApi, escrever_jsonl, u
from tests.openbot_falso import OpenBotFalso

from co import bordo, membros, tunel
from co.ferramental import dialogo_na_tela, texto_da_tela
from co.membros import Membros
from co.openbot import Sala

AID = "agent-0000aaaa-1111-2222-3333-444455556666"


class BaseMembros(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.app.state.tunel_atraso_enter = 0
        self.agentes = Path(os.environ["OPENBOT_AGENTS_DIR"])
        self.pasta_ag = self.agentes / AID
        self.pasta_ag.mkdir(parents=True)
        self.app.state.ferramental.sincrono = True
        self.sala: Sala = self.app.state.openbot

    def kit(self, nivel="leitura", aid=AID, nome="Bot Teste", **extra) -> dict:
        r = self.cli.post("/api/membros/boas-vindas", json={"agente_id": aid, "nome": nome, "nivel": nivel, **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def token_do_arquivo(self, aid=AID) -> str:
        return json.loads((self.agentes / aid / ".cais" / "membro.json").read_text(encoding="utf-8"))["token"]

    def bot(self, token: str) -> TestClient:
        c = TestClient(self.app)
        c.headers["X-Cais-Membro"] = token
        return c


class TokenTests(BaseMembros):
    def test_kit_grava_credencial_skill_e_so_o_hash(self):
        r = self.kit()
        m = r["membro"]
        self.assertEqual((m["par"], m["nivel"], m["ativo"]), ("ob:Bot-Teste", "leitura", True))
        self.assertTrue(m["skill_instalada"] and m["credencial"])
        for sub in (".agents/skills/cais/SKILL.md", ".claude/skills/cais/SKILL.md"):
            texto = (self.pasta_ag / sub).read_text(encoding="utf-8")
            self.assertIn("name: cais", texto)
        cred = json.loads((self.pasta_ag / ".cais" / "membro.json").read_text(encoding="utf-8"))
        self.assertTrue(cred["token"].startswith("cais_m_"))
        self.assertNotIn(TOKEN, json.dumps(cred), "o token principal nunca vai para o agente")
        self.assertNotIn("token", m, "o DTO não traz token")
        linha = self.store._one("SELECT * FROM membros_externos WHERE agente_id = ?", (AID,))
        self.assertEqual(linha["token_hash"], membros.hash_token(cred["token"]))
        self.assertNotIn(cred["token"], json.dumps(linha))

    def test_token_principal_nao_abre_rota_de_membro_e_vice_versa(self):
        self.kit()
        tok = self.token_do_arquivo()
        crua = TestClient(self.app)
        self.assertEqual(crua.get("/api/membro/eu", headers={"X-CO-Token": TOKEN}).status_code, 401)
        self.assertEqual(crua.get("/api/membro/eu", params={"token": TOKEN}).status_code, 401)
        self.assertEqual(crua.get("/api/membro/eu", params={"token": tok}).status_code, 401, "nunca por ?token=")
        self.assertEqual(crua.get("/api/membro/eu", headers={"X-Cais-Membro": tok}).status_code, 200)
        self.assertEqual(crua.get("/api/membro/eu", headers={"Authorization": f"Bearer {tok}"}).status_code, 200)
        # o de membro não abre nenhuma outra rota (nem a gestão /api/membros)
        for rota in ("/api/terminais", "/api/membros", "/api/hubs"):
            self.assertEqual(crua.get(rota, headers={"X-Cais-Membro": tok, "X-CO-Token": tok}).status_code, 401, rota)
        self.assertEqual(crua.get("/api/membros").status_code, 401)

    def test_token_novo_invalida_o_antigo_e_regrava_o_arquivo(self):
        mid = self.kit()["membro"]["id"]
        antigo = self.token_do_arquivo()
        r = self.cli.post(f"/api/membros/{mid}/token").json()
        self.assertNotEqual(r["token"], antigo)
        self.assertEqual(self.token_do_arquivo(), r["token"])
        self.assertEqual(self.bot(antigo).get("/api/membro/eu").status_code, 401)
        self.assertEqual(self.bot(r["token"]).get("/api/membro/eu").status_code, 200)

    def test_kit_recusa_id_estranho_e_agente_sem_pasta(self):
        for aid in ("../fora", "a/b", ".."):
            r = self.cli.post("/api/membros/boas-vindas", json={"agente_id": aid})
            self.assertEqual(r.status_code, 400, aid)
        r = self.cli.post("/api/membros/boas-vindas", json={"agente_id": "agent-sem-pasta"})
        self.assertEqual(r.status_code, 409)
        self.assertFalse((self.agentes / "agent-sem-pasta").exists(), "o kit não cria a pasta do agente")

    def test_controle_sem_projetos_fica_em_conversa_com_aviso(self):
        r = self.kit(nivel="controle")
        self.assertEqual((r["membro"]["nivel"], r["aviso"]), ("conversa", "falta_projetos"))
        mid = r["membro"]["id"]
        m = self.cli.put(f"/api/membros/{mid}", json={"nivel": "controle", "projetos_controle": [self.hid]}).json()
        self.assertEqual((m["nivel"], m["projetos_controle"], m["aviso"]), ("controle", [self.hid], None))
        # com projetos, o kit aplica controle direto
        outro = "agent-com-projetos"
        (self.agentes / outro).mkdir()
        r = self.kit(nivel="controle", aid=outro, nome="Outro", projetos_controle=[self.hid])
        self.assertEqual((r["membro"]["nivel"], r["aviso"]), ("controle", None))

    def test_revogar_apaga_credencial_e_opcionalmente_a_skill(self):
        mid = self.kit()["membro"]["id"]
        tok = self.token_do_arquivo()
        r = self.cli.post(f"/api/membros/{mid}/revogar", json={"remover_skill": False}).json()
        self.assertTrue(r["credencial_apagada"])
        self.assertFalse((self.pasta_ag / ".cais" / "membro.json").exists())
        self.assertTrue((self.pasta_ag / ".claude" / "skills" / "cais" / "SKILL.md").exists(), "sem confirmação, a skill fica")
        self.assertEqual(self.bot(tok).get("/api/membro/eu").status_code, 401)
        self.assertFalse(r["membro"]["ativo"])
        # de novo, com a skill
        self.kit()
        r = self.cli.post(f"/api/membros/{mid}/revogar", json={"remover_skill": True}).json()
        self.assertEqual(len(r["skill_removida"]), 2)
        self.assertFalse((self.pasta_ag / ".claude" / "skills" / "cais").exists())
        self.assertFalse((self.pasta_ag / ".agents" / "skills" / "cais").exists())
        self.assertTrue(self.pasta_ag.is_dir(), "a pasta do agente continua")
        # o nome continua o mesmo: o kit reativa o mesmo membro
        self.assertEqual(self.kit()["membro"]["id"], mid)

    def test_atividade_e_teste_de_estrutura(self):
        mid = self.kit()["membro"]["id"]
        self.assertFalse(self.cli.get(f"/api/membros/{mid}/teste").json()["chamou_estrutura"])
        bot = self.bot(self.token_do_arquivo())
        self.assertEqual(bot.get("/api/membro/estrutura").status_code, 200)
        t = self.cli.get(f"/api/membros/{mid}/teste").json()
        self.assertTrue(t["chamou_estrutura"] and t["credencial"] and t["skill_instalada"])
        ativ = self.cli.get(f"/api/membros/{mid}/atividade").json()["atividade"]
        self.assertEqual(ativ[0]["ferramenta"], "estrutura")
        self.assertTrue(ativ[0]["ok"])


@unittest.skipUnless(sys.platform == "win32", "junção de pastas do Windows")
class AtalhoNaPastaDoAgenteTests(BaseMembros):
    """O agente manda na pasta dele: uma junção ali não pode levar o Cais a gravar ou apagar em outro lugar."""

    def juncao(self, atalho: Path, alvo: Path) -> None:
        atalho.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["cmd", "/c", "mklink", "/J", str(atalho), str(alvo)], check=True, capture_output=True)

    def fora(self) -> Path:
        d = self.tmp / "do-usuario"
        (d / "sub").mkdir(parents=True)
        for rel in ("SKILL.md", "importante.txt", "membro.json", "sub/x.txt"):
            (d / rel).write_text("meu", encoding="utf-8")
        return d

    def intacto(self, d: Path) -> None:
        self.assertEqual({str(p.relative_to(d)): p.read_text(encoding="utf-8") for p in d.rglob("*") if p.is_file()},
                         {"SKILL.md": "meu", "importante.txt": "meu", "membro.json": "meu", os.path.join("sub", "x.txt"): "meu"})

    def test_kit_recusa_em_qualquer_nivel_do_caminho(self):
        for i, rel in enumerate((".cais", ".agents", ".agents/skills", ".claude/skills/cais")):
            with self.subTest(rel):
                d = self.tmp / f"alvo{i}"
                d.mkdir()
                (d / "x.txt").write_text("meu", encoding="utf-8")
                aid = f"agent-{i + 1}000aaaa-1111-2222-3333-444455556666"
                (self.agentes / aid).mkdir()
                self.juncao(self.agentes / aid / rel, d)
                r = self.cli.post("/api/membros/boas-vindas", json={"agente_id": aid, "nome": f"Bot {i}", "nivel": "leitura"})
                self.assertEqual(r.status_code, 409, r.text)
                self.assertIn("atalho", r.json()["detail"])
                self.assertEqual([p.name for p in d.rglob("*")], ["x.txt"])
        self.assertEqual(self.store._all("SELECT id FROM membros_externos"), [], "recusado: nenhum membro criado")

    def test_atualizar_e_revogar_nao_seguem_a_juncao(self):
        d = self.fora()
        mid = self.kit()["membro"]["id"]
        skill = self.pasta_ag / ".claude" / "skills" / "cais"
        (skill / "SKILL.md").unlink()
        skill.rmdir()
        self.juncao(skill, d)
        with self.assertRaises(membros.MembroErro):
            membros.instalar_skill(self.pasta_ag)
        with self.assertRaises(membros.MembroErro):
            membros.remover_skill(self.pasta_ag)
        self.intacto(d)
        # a atualização da partida: pula este agente, não estoura e cuida dos outros
        outro = "agent-9000aaaa-1111-2222-3333-444455556666"
        (self.agentes / outro).mkdir()
        mid2 = self.kit(aid=outro, nome="Bot Dois")["membro"]["id"]
        velho = self.agentes / outro / ".agents" / "skills" / "cais" / "SKILL.md"
        velho.write_text("velha", encoding="utf-8")
        self.assertEqual(membros.atualizar_kits(Membros(self.store), self.agentes), [mid2])
        self.assertIn("name: cais", velho.read_text(encoding="utf-8"))
        self.intacto(d)
        tok = self.token_do_arquivo()
        self.assertLess(self.cli.post(f"/api/membros/{mid}/revogar", json={"remover_skill": True}).status_code, 300)
        self.assertEqual(self.bot(tok).get("/api/membro/eu").status_code, 401, "o acesso cai mesmo assim")
        self.intacto(d)

    def test_kit_automatico_e_revogar_com_a_pasta_da_credencial_trocada(self):
        d = self.fora()
        self.cli.put("/api/preferencias/membros-kit", json={"modo": "automatico", "nivel_padrao": "conversa"})
        self.juncao(self.pasta_ag / ".cais", d)
        self.sala.ao_agentes([{"id": AID, "nome": "Bot Teste", "rotinas": []}])
        self.assertIsNone(Membros(self.store).por_agente(AID), "fica com o botão, sem membro criado")
        self.intacto(d)
        (self.pasta_ag / ".cais").rmdir()
        self.sala.ao_agentes([{"id": AID, "nome": "Bot Teste", "rotinas": []}])
        m = Membros(self.store).por_agente(AID)
        for p in (self.pasta_ag / ".cais").iterdir():
            p.unlink()
        (self.pasta_ag / ".cais").rmdir()
        self.juncao(self.pasta_ag / ".cais", d)
        self.assertEqual(self.cli.post(f"/api/membros/{m['id']}/revogar", json={"remover_skill": True}).status_code, 200)
        self.intacto(d)

    def test_link_fisico_nao_leva_o_kit_para_outro_arquivo(self):
        d = self.fora()
        skill = self.pasta_ag / ".claude" / "skills" / "cais"
        skill.mkdir(parents=True)
        (self.pasta_ag / ".cais").mkdir()
        os.link(d / "SKILL.md", skill / "SKILL.md")
        for i, nome in enumerate(("membro.json", "membro.json.tmp", "cais.cmd")):
            os.link(d / ("membro.json" if i == 0 else "importante.txt"), self.pasta_ag / ".cais" / nome)
        self.kit()
        self.intacto(d)
        self.assertTrue(membros.kit_em_dia(self.pasta_ag))
        self.assertTrue(self.token_do_arquivo().startswith("cais_m_"))
        self.assertEqual([p.name for p in self.pasta_ag.rglob("*") if re.search(r"\.[0-9a-f]{16}$", p.name)], [], "sem sobra")

    def test_recusado_nada_muda(self):
        self.kit()
        tok = self.token_do_arquivo()
        alvo = self.tmp / "pasta-alvo"
        alvo.mkdir()
        (self.pasta_ag / ".cais" / "cais.cmd").unlink()
        self.juncao(self.pasta_ag / ".cais" / "cais.cmd", alvo)
        r = self.cli.post("/api/membros/boas-vindas", json={"agente_id": AID, "nome": "Bot Teste", "nivel": "conversa"})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(self.bot(tok).get("/api/membro/eu").json()["nivel"], "leitura", "a chave de antes continua valendo")

    def test_gravacao_que_falha_deixa_membro_e_chave_como_estavam(self):
        def aplicar():
            return self.cli.post("/api/membros/boas-vindas", json={"agente_id": AID, "nome": "Bot Teste", "nivel": "conversa"}).status_code
        (self.pasta_ag / ".cais" / "membro.json").mkdir(parents=True)  # uma pasta no lugar do arquivo
        self.assertEqual((aplicar(), self.cli.get("/api/membros").json()["membros"]), (500, []))
        (self.pasta_ag / ".cais" / "membro.json").rmdir()
        self.kit()
        tok = self.token_do_arquivo()
        with mock.patch.object(membros.os, "replace", side_effect=PermissionError("em uso")):
            with mock.patch.object(membros, "gravar_atalho"):
                self.assertEqual(aplicar(), 500)
        self.assertEqual(self.bot(tok).get("/api/membro/eu").json()["nivel"], "leitura", "a chave do arquivo continua valendo")

    def test_arquivo_do_agente_na_pasta_da_skill_fica(self):
        self.kit()
        nota = self.pasta_ag / ".agents" / "skills" / "cais" / "minhas-notas.md"
        nota.write_text("do agente", encoding="utf-8")
        membros.instalar_skill(self.pasta_ag)
        membros.remover_skill(self.pasta_ag)
        self.assertEqual([p.name for p in nota.parent.iterdir()], ["minhas-notas.md"])
        self.assertFalse((self.pasta_ag / ".claude" / "skills" / "cais").exists())


class DeteccaoTests(BaseMembros):
    def lista(self, *ids):
        return [{"id": i, "nome": f"Nome {i[-4:]}", "rotinas": []} for i in ids]

    def test_perguntar_so_avisa(self):
        self.sala.ao_agentes(self.lista(AID))
        self.assertIsNone(Membros(self.store).por_agente(AID))
        self.assertEqual(self.app.state.membros_novos, 1)
        self.assertEqual(self.sala.info_kit(AID)["estado"], "sem_kit")
        self.assertFalse((self.pasta_ag / ".cais").exists())

    def test_automatico_aplica_com_o_nivel_padrao(self):
        self.cli.put("/api/preferencias/membros-kit", json={"modo": "automatico", "nivel_padrao": "conversa"})
        self.assertTrue(self.sala.ao_agentes(self.lista(AID, "agent-sem-pasta")))
        m = Membros(self.store).por_agente(AID)
        self.assertEqual((m["nivel"], bool(m["kit_em"])), ("conversa", True))
        self.assertTrue((self.pasta_ag / ".cais" / "membro.json").exists())
        self.assertIsNone(Membros(self.store).por_agente("agent-sem-pasta"), "sem pasta: fica com o botão")
        self.assertEqual(self.app.state.membros_novos, 1)
        ativ = Membros(self.store).atividade(m["id"])
        self.assertEqual(ativ[0]["ferramenta"], "kit_automatico")
        self.assertEqual(self.sala.info_kit(AID)["estado"], "recebido")
        # idempotente: a segunda passada não troca o token
        tok = self.token_do_arquivo()
        self.sala.ao_agentes(self.lista(AID))
        self.assertEqual(self.token_do_arquivo(), tok)

    def test_automatico_com_controle_aplica_conversa_e_sinaliza(self):
        self.cli.put("/api/preferencias/membros-kit", json={"modo": "automatico", "nivel_padrao": "controle"})
        self.sala.ao_agentes(self.lista(AID))
        m = Membros(self.store).por_agente(AID)
        self.assertEqual((m["nivel"], m["aviso"]), ("conversa", "falta_projetos"))

    def test_orfao_so_com_lista_e_volta(self):
        self.kit()
        self.sala.ao_agentes(self.lista("agent-outro"))
        self.assertTrue(Membros(self.store).por_agente(AID)["orfao"])
        self.sala.ao_agentes(self.lista(AID))
        self.assertFalse(Membros(self.store).por_agente(AID)["orfao"])

    def test_preferencia_invalida(self):
        self.assertEqual(self.cli.put("/api/preferencias/membros-kit", json={"modo": "sempre"}).status_code, 400)
        self.assertEqual(self.cli.put("/api/preferencias/membros-kit", json={"nivel_padrao": "dono"}).status_code, 400)
        self.assertEqual(self.cli.get("/api/preferencias/membros-kit").json(), {"modo": "perguntar", "nivel_padrao": "leitura"})


class LeituraTests(BaseMembros):
    def test_estrutura_e_niveis(self):
        a = self.abrir()["tid"]
        self.kit()
        bot = self.bot(self.token_do_arquivo())
        e = bot.get("/api/membro/estrutura").json()
        self.assertEqual([x["tid"] for x in e["abas"]], [a])
        self.assertEqual(e["projetos"][0]["nome"], "A")
        self.assertFalse(e["projetos"][0]["controle"])
        self.assertEqual(bot.get(f"/api/membro/abas/{a[:6]}").json()["tid"], a, "id curto serve")
        self.assertEqual(bot.get(f"/api/membro/abas/{a}/ler").json()["fonte"], "terminal")
        self.assertEqual(bot.get("/api/membro/tunel/pares").status_code, 403, "leitura não conversa")
        self.assertEqual(bot.post(f"/api/membro/abas/{a}/escrever", json={"texto": "x"}).status_code, 403)

    def test_projetos_de_leitura_escondem_abas(self):
        a = self.abrir()["tid"]
        outra = self.tmp / "Outra"
        outra.mkdir()
        h2 = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(outra)}).json()["id"]
        b = self.cli.post(f"/api/hubs/{h2}/terminais", json={"modo": "novo"}).json()["tid"]
        mid = self.kit()["membro"]["id"]
        self.cli.put(f"/api/membros/{mid}", json={"projetos_leitura": [h2]})
        bot = self.bot(self.token_do_arquivo())
        self.assertEqual([x["tid"] for x in bot.get("/api/membro/estrutura").json()["abas"]], [b])
        self.assertEqual(bot.get(f"/api/membro/abas/{a}").status_code, 404)
        self.cli.put(f"/api/membros/{mid}", json={"leitura_todos": True})
        self.assertEqual(len(bot.get("/api/membro/estrutura").json()["abas"]), 2)

    def test_dialogo_na_tela(self):
        self.assertEqual(texto_da_tela("a\x1b[2Cb\x1b[31mc"), "a b c")

        class T:
            def __init__(self, s):
                self.s = s

            def cauda_buffer(self, n):
                return self.s
        self.assertEqual(dialogo_na_tela(T("Do you trust the files in this folder?\x1b[1C❯ 1. Yes, proceed")), "confianca")
        self.assertEqual(dialogo_na_tela(T("Yes,\x1b[1CI\x1b[1Ctrust\x1b[1Cthis\x1b[1Cfolder")), "confianca")
        self.assertEqual(dialogo_na_tela(T("❯ 1. Yes\n 2. No\nEsc to cancel")), "menu")
        self.assertIsNone(dialogo_na_tela(T("Do you want to proceed? I think so.")))
        self.assertEqual(dialogo_na_tela(T("Cursor Agent v2026\x1b[2C Press any key to log in...")), "menu", "sem conta: a tecla abriria o navegador")
        self.assertIsNone(dialogo_na_tela(T("Press any key to log in..." + " texto comum" * 100)), "já saiu da tela")


class TunelBotTests(BaseMembros):
    def setUp(self) -> None:
        super().setUp()
        self.a = self.abrir()["tid"]
        self.b = self.abrir()["tid"]
        self.cli.post("/api/grupos-abas", json={"membros": [{"tid": self.a, "posicao": 0}, {"tid": self.b, "posicao": 1}]})
        self.mid = self.kit(nivel="conversa")["membro"]["id"]
        self.botc = self.bot(self.token_do_arquivo())
        self.par = "ob:Bot-Teste"

    def enviar(self, de, **corpo):
        return self.cli.post("/api/tunel/mensagens", json=corpo, headers={"X-CO-Tid": de})

    def test_bot_aparece_nos_pares_da_aba_e_recebe_so_o_endereçado(self):
        pares = self.cli.get("/api/tunel/eu/pares", headers={"X-CO-Tid": self.a}).json()
        ids = {p["id"] for c in pares["canais"] for p in c["membros"]}
        self.assertIn(self.par, ids)
        # "todos" no grupo continua funcionando (o canal do bot não conta) e não inclui o bot
        r = self.enviar(self.a, texto="para o grupo", para="todos")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([d["tid"] for d in r.json()["destinos"]], [self.b])
        r = self.enviar(self.a, texto="oi bot", para=self.par)
        self.assertEqual(r.status_code, 200, r.text)
        lidas = self.botc.post("/api/membro/tunel/ler").json()["mensagens"]
        self.assertEqual([(m["de"], m["texto"]) for m in lidas], [(self.a[:6], "oi bot")])
        # aba não usa o canal do bot para falar com outra aba fora do grupo
        c = self.abrir()["tid"]
        self.assertEqual(self.enviar(self.a, texto="x", para=c[:6]).status_code, 400)

    def test_bot_envia_marcado_e_respeita_limite_e_pausa(self):
        r = self.botc.post("/api/membro/tunel/enviar", json={"para": self.a[:6], "texto": "revise o diff"})
        self.assertEqual(r.status_code, 200, r.text)
        lidas = self.cli.post("/api/tunel/eu/ler", headers={"X-CO-Tid": self.a}).json()["mensagens"]
        self.assertEqual(lidas[0]["texto"], "[OpenBot · Bot Teste] revise o diff")
        self.assertEqual(lidas[0]["de"], self.par)
        self.assertIn("OpenBot · Bot Teste", lidas[0]["de_rotulo"])
        self.assertEqual(self.botc.post("/api/membro/tunel/enviar", json={"para": "todos", "texto": "x"}).status_code, 400)
        canal = r.json()["canal"]
        self.cli.put(f"/api/tunel/canais/{canal}", json={"pausado": True})
        self.assertEqual(self.botc.post("/api/membro/tunel/enviar", json={"para": self.a[:6], "texto": "y"}).status_code, 423)
        self.cli.put(f"/api/tunel/canais/{canal}", json={"pausado": False})
        os.environ.pop("X", None)
        # limite por hora do membro
        orig = membros.LIMITE_HORA
        try:
            membros.LIMITE_HORA = 1
            self.assertEqual(self.botc.post("/api/membro/tunel/enviar", json={"para": self.a[:6], "texto": "z"}).status_code, 429)
        finally:
            membros.LIMITE_HORA = orig

    def test_revogado_some_do_tunel(self):
        self.cli.post(f"/api/membros/{self.mid}/revogar", json={})
        pares = self.cli.get("/api/tunel/eu/pares", headers={"X-CO-Tid": self.a}).json()
        ids = {p["id"] for c in pares["canais"] for p in c["membros"]}
        self.assertNotIn(self.par, ids)
        self.assertEqual(self.enviar(self.a, texto="x", para=self.par).status_code, 400)

    def test_canal_manual_pode_incluir_bot(self):
        r = self.cli.post("/api/tunel/canais", json={"membros": [self.a, self.par]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn(self.par, r.json()["membros"])


class PonteOpenBotTests(BaseMembros):
    def setUp(self) -> None:
        super().setUp()
        self.falso = OpenBotFalso(agentes=[{"id": AID, "name": "Bot Teste", "routines": []}]).iniciar()
        self.sala.pasta_auto = self.tmp / "automation"
        self.sala.intervalos = {k: 0.0 for k in Sala.INTERVALOS}
        self.sala.tick = 0.02
        self.a = self.abrir()["tid"]
        self.kit(nivel="conversa")

    def tearDown(self) -> None:
        self.sala.parar()
        self.falso.fechar()
        super().tearDown()

    def test_pergunta_da_aba_vai_ao_openbot_e_a_resposta_volta(self):
        self.falso.resposta = "Revisei: tudo certo."
        self.cli.put("/api/preferencias/openbot", json={"ligado": True, "origem": "manual", "porta": self.falso.porta,
                                                         "token": self.falso.token})
        r = self.cli.post("/api/tunel/mensagens", json={"texto": "pode revisar?", "para": "ob:Bot-Teste"},
                          headers={"X-CO-Tid": self.a})
        self.assertEqual(r.status_code, 200, r.text)
        posts = [c for c in self.falso.recebidos if c[0] == "POST" and c[1].endswith("/messages")]
        self.assertEqual(len(posts), 1)
        self.assertIn("pode revisar?", posts[0][3]["text"])
        self.assertIn("[Cais · túnel]", posts[0][3]["text"])
        fim = time.time() + 8
        lidas = []
        while time.time() < fim and not lidas:
            lidas = self.cli.post("/api/tunel/eu/ler", headers={"X-CO-Tid": self.a}).json()["mensagens"]
            time.sleep(0.05)
        self.assertEqual([(m["de"], m["texto"]) for m in lidas], [("ob:Bot-Teste", "[OpenBot · Bot Teste] Revisei: tudo certo.")])
        self.assertEqual(self.cli.get("/api/terminais").json()[0]["tunel_pendentes"], 0)

    def test_openbot_desligado_deixa_na_fila(self):
        self.cli.post("/api/tunel/mensagens", json={"texto": "oi", "para": "ob:Bot-Teste"}, headers={"X-CO-Tid": self.a})
        self.assertEqual(self.falso.recebidos, [])
        bot = self.bot(self.token_do_arquivo())
        self.assertEqual(bot.get("/api/membro/tunel/pendentes").json()["pendentes"], 1)


class ControleTests(BaseMembros):
    def setUp(self) -> None:
        super().setUp()
        t = self.abrir()
        self.a, sid = t["tid"], t["session_id"]
        self.hook(self.a, "SessionStart", sid, source="startup")
        self.hook(self.a, "UserPromptSubmit", sid, prompt="oi")
        self.hook(self.a, "Stop", sid)
        self.term = self.app.state.terminais.obter(self.a)
        self.term.ultima_digitacao = 0
        self.mid = self.kit(nivel="controle", projetos_controle=[self.hid])["membro"]["id"]
        self.botc = self.bot(self.token_do_arquivo())

    def test_prova_declarada_nao_vale_como_teste(self):
        corpo = {"comando": "pytest", "resultado": "ok", "log": "3 passed"}
        url = f"/api/membro/abas/{self.a}/provas"
        self.assertEqual(self.botc.post(url, json=corpo).status_code, 409, "sem conversa gravada")
        sid = self.term.lancamento.session_id
        caminho = Path(os.environ["CO_CLAUDE_PROJECTS"]) / "p" / f"{sid}.jsonl"
        escrever_jsonl(caminho, [u("oi")])
        self.store.atualizar_sessao(sid, transcript_path=str(caminho))
        usadas = self.store._one("SELECT COUNT(*) AS n FROM membros_atividade WHERE escrita = 1")["n"]
        r = self.botc.post(url, json=corpo)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.store._one("SELECT COUNT(*) AS n FROM membros_atividade WHERE escrita = 1")["n"], usadas + 1, "conta no limite")
        for _ in range(8):
            bordo.registrar_prova(caminho, "x", "ok", "", por="Bot Teste")
        acc = bordo.ler(caminho)
        acc["edicao"] = {"ts": "2026-09-29T10:00:00Z", "passo": 0}
        p = bordo.provas(acc)
        self.assertTrue(p["sem_teste"], "só o teste que o agente rodou tira o aviso")
        self.assertEqual((len(p["itens"]), {x["por"] for x in p["itens"]}, acc["provas"]), (bordo.PROVAS_EXTERNAS_MAX, {"Bot Teste"}, []))
        self.cli.put(f"/api/membros/{self.mid}", json={"nivel": "leitura"})
        self.assertEqual(self.botc.post(url, json=corpo).status_code, 403, "leitura não registra")

    def test_escreve_marcado_quando_livre(self):
        r = self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "rode os testes\nagora"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.term.proc.escrito[-2:], ["[OpenBot · Bot Teste] rode os testes agora", "\r"])

    def test_dialogo_de_confianca_trava_escrever_interromper_e_responder(self):
        self.cli.put(f"/api/membros/{self.mid}", json={"responder_pedidos": True})
        self.term._publicar("\x1b[2J Do you trust the files in this folder?\r\n ❯ 1. Yes, proceed\r\n   2. No, exit\r\n Enter to confirm")
        antes = list(self.term.proc.escrito)
        r = self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "1"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("confiança", r.json()["detail"])
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/interromper").status_code, 409)
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/responder", json={"opcao": "permitir"}).status_code, 409)
        self.assertEqual(self.term.proc.escrito, antes, "nada chegou ao terminal")
        ativ = self.cli.get(f"/api/membros/{self.mid}/atividade").json()["atividade"]
        self.assertFalse(ativ[0]["ok"])

    def test_menu_rascunho_e_ocupada_travam(self):
        self.term._publicar("❯ 1. Yes\r\n  2. No\r\nEsc to cancel")
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "x"}).status_code, 409)
        self.term._publicar("\r\n" + "texto comum " * 400)  # o menu sai da tela
        self.term.rascunho = (3, False)
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "x"}).status_code, 409)
        self.term.rascunho = (0, False)
        self.term.ultima_digitacao = time.time()
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "x"}).status_code, 409)
        self.term.ultima_digitacao = 0
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "x"}).status_code, 200)

    def test_projeto_fora_e_interromper_so_trabalhando(self):
        self.cli.put(f"/api/membros/{self.mid}", json={"projetos_controle": []})
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "x"}).status_code, 403)
        self.cli.put(f"/api/membros/{self.mid}", json={"projetos_controle": [self.hid]})
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/interromper").status_code, 409)

    def test_responder_pedido_precisa_da_chave_e_de_pedido_segurado(self):
        r = self.botc.post(f"/api/membro/abas/{self.a}/responder", json={"opcao": "permitir"})
        self.assertEqual(r.status_code, 403)
        self.cli.put(f"/api/membros/{self.mid}", json={"responder_pedidos": True})
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/responder", json={"opcao": "permitir", "pedido": "x"}).status_code, 409)
        p = self.app.state.pendentes.abrir(self.a, {"tool_name": "Bash", "tool_input": {"command": "npm test"}}, segurar=True)
        self.assertEqual(self.botc.post(f"/api/membro/abas/{self.a}/responder", json={"opcao": "negar"}).status_code, 400,
                         "sem o id do pedido, um sim solto aprovaria o que estiver aberto")
        self.assertIsNone(p.decisao)
        r = self.botc.post(f"/api/membro/abas/{self.a}/responder", json={"opcao": "negar", "pedido": p.id})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(p.decisao, "deny")

    def test_so_escreve_em_estado_livre(self):
        """Lista de permitidos: aba sem nenhum evento (o diálogo de confiança aparece antes do 1º hook) e aba de
        outro CLI sem sinal de turno recusam, mesmo sem nada reconhecível na tela."""
        nova = self.abrir()["tid"]
        self.app.state.terminais.obter(nova).ultima_digitacao = 0
        r = self.botc.post(f"/api/membro/abas/{nova}/escrever", json={"texto": "x"})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(self.app.state.terminais.obter(nova).proc.escrito, [])
        livres = {x["tid"]: x.get("sem_sinal") for x in self.botc.get("/api/membro/torre").json()["livres"]}
        self.assertTrue(livres[nova], "a torre avisa que ela ainda não aceita texto")
        self.assertIsNone(livres.get(self.a))
        cx = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "cli": "codex"}).json()["tid"]
        self.app.state.terminais.obter(cx).ultima_digitacao = 0
        self.assertEqual(self.botc.post(f"/api/membro/abas/{cx}/escrever", json={"texto": "x"}).status_code, 409)
        self.assertEqual(self.app.state.terminais.obter(cx).proc.escrito, [])

    def test_nome_do_bot_e_texto_sem_controle(self):
        self.store.conn.execute("UPDATE membros_externos SET nome = ? WHERE id = ?", ("Bot\x1b[31m Teste", self.mid))
        self.store.conn.commit()
        r = self.botc.post(f"/api/membro/abas/{self.a}/escrever", json={"texto": "a\x1b]0;x\x07b"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("\x1b", self.term.proc.escrito[-2])
        self.assertEqual(membros.nome_do_par("Ana\x1b Lúcia!"), "Ana-Lucia")

    def test_descer_de_nivel_desliga_a_chave_de_pedidos(self):
        self.cli.put(f"/api/membros/{self.mid}", json={"responder_pedidos": True})
        m = self.cli.put(f"/api/membros/{self.mid}", json={"nivel": "conversa"}).json()
        self.assertFalse(m["responder_pedidos"])

    def test_tarefa_com_aspas_nao_vira_argumento(self):
        r = self.botc.post("/api/membro/abas", json={"projeto": "A", "cli": "claude", "tarefa": 'x" --dangerously "y\nz'})
        self.assertEqual(r.status_code, 200, r.text)
        lanc = self.app.state.terminais.lancados[-1]
        linha = lanc.argv[lanc.argv.index("-Command") + 1]
        self.assertNotIn('" --dangerously', linha)
        self.assertNotIn("\nz", linha)

    def test_abrir_aba_so_agente_conhecido(self):
        self.assertEqual(self.botc.post("/api/membro/abas", json={"projeto": "A", "cli": "powershell"}).status_code, 400)
        r = self.botc.post("/api/membro/abas", json={"projeto": "A", "cli": "claude", "tarefa": "rode os testes"})
        self.assertEqual(r.status_code, 200, r.text)
        lanc = self.app.state.terminais.lancados[-1]
        self.assertEqual(lanc.modo, "novo")
        linha = lanc.argv[lanc.argv.index("-Command") + 1]
        self.assertIn("[OpenBot · Bot Teste] rode os testes", linha)
        self.assertEqual(self.botc.post("/api/membro/abas", json={"projeto": "Nao Existe"}).status_code, 404)
