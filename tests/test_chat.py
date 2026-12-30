"""Modo Chat (co/chat.py): normalizador, janela de trás para a frente, cauda incremental, subagentes,
pedidos de permissão (hook PermissionRequest segurado) e as rotas /api/hook/permissao, /ws/chat."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import threading
import time
import unittest
from pathlib import Path

from tests.base import TesteIsolado
from tests.fakes import TOKEN, TesteApi, escrever_jsonl

from co import chat, compositor, config, launcher


def prompt(texto, uid, ts="2026-11-30T10:00:00Z"):
    return {"type": "user", "uuid": uid, "timestamp": ts, "message": {"role": "user", "content": texto}}


def resposta(texto, uid):
    return {"type": "assistant", "uuid": uid, "message": {"id": "msg_" + uid, "content": [{"type": "text", "text": texto}]}}


def uso(tid_uso, nome, entrada, uid, cwd=None):
    d = {"type": "assistant", "uuid": uid, "message": {"content": [{"type": "tool_use", "id": tid_uso, "name": nome, "input": entrada}]}}
    if cwd:
        d["cwd"] = cwd
    return d


def res(tid_uso, conteudo, uid, tur=None, erro=False):
    d = {"type": "user", "uuid": uid, "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid_uso, "content": conteudo, "is_error": erro}]}}
    if tur is not None:
        d["toolUseResult"] = tur
    return d


class TestNormalizar(unittest.TestCase):
    def test_prompt_texto_e_ruido(self):
        self.assertEqual(chat.normalizar(prompt("oi", "u1")), [{"k": "user", "id": "u1", "texto": "oi", "ts": "2026-11-30T10:00:00Z"}])
        self.assertEqual(chat.normalizar({**prompt("oi", "u1"), "isMeta": True}), [])
        self.assertEqual(chat.normalizar({**resposta("x", "a1"), "isSidechain": True}), [], "subagente inline fica fora")
        self.assertEqual(chat.normalizar({"type": "ai-title", "aiTitle": "t"}), [])
        self.assertEqual(chat.normalizar("lixo"), [])
        it = chat.normalizar(resposta("olá", "a1"))
        self.assertEqual((it[0]["k"], it[0]["id"], it[0]["texto"]), ("texto", "a1:0", "olá"))

    def test_ferramenta_e_resultado_com_patch(self):
        f = chat.normalizar(uso("toolu_1", "Edit", {"file_path": "C:/p/a.py", "old_string": "a", "new_string": "b"}, "a2", cwd="C:/p"))[0]
        self.assertEqual((f["k"], f["id"], f["nome"]), ("ferramenta", "toolu_1", "Edit"))
        self.assertEqual(f["resumo"], "Edit: a.py")
        self.assertEqual(f["entrada"]["new_string"], "b")
        patch = [{"oldStart": 1, "oldLines": 1, "newStart": 1, "newLines": 1, "lines": ["-a", "+b"]}]
        r = chat.normalizar(res("toolu_1", "ok", "u2", {"structuredPatch": patch, "originalFile": "x" * 100000, "filePath": "a"}))[0]
        self.assertEqual((r["k"], r["id"], r["patch"][0]["lines"]), ("resultado", "toolu_1", ["-a", "+b"]))
        self.assertNotIn("originalFile", json.dumps(r))
        self.assertLess(len(json.dumps(r)), 500)

    def test_bash_saida_cortada_e_erro(self):
        r = chat.normalizar(res("t", "x", "u", {"stdout": "a" * 10000, "stderr": "fim", "interrupted": False}, erro=True))[0]
        self.assertTrue(r["erro"])
        self.assertLessEqual(len(r["saida"]), chat.SAIDA_MAX + 5)
        self.assertTrue(r["saida"].endswith("fim"), "a cauda da saída fica")
        self.assertEqual(r["saida_cortada"], 10004)

    def test_todo_pergunta_imagem_e_agente(self):
        f = chat.normalizar(uso("t", "TodoWrite", {"todos": [{"content": "a", "status": "completed"}, {"content": "b", "status": "x"}]}, "a"))[0]
        self.assertEqual(f["entrada"]["todos"], [{"content": "a", "status": "completed"}, {"content": "b", "status": "pending"}])
        q = {"questions": [{"question": "Cor?", "header": "Cor", "multiSelect": False, "options": [{"label": "Azul", "description": "d"}]}]}
        f = chat.normalizar(uso("t2", "AskUserQuestion", q, "b"))[0]
        self.assertEqual(f["entrada"]["questions"][0]["options"][0]["label"], "Azul")
        r = chat.normalizar(res("t3", [{"type": "text", "text": "x"}, {"type": "image", "source": {"data": "A" * 9999}}], "c",
                                {"agentId": "ag1", "status": "async_launched"}))[0]
        self.assertEqual((r["imagens"], r["agente"], r["fundo"]), (1, "ag1", True))
        self.assertNotIn("AAAA", json.dumps(r))
        w = chat.normalizar(uso("t4", "Write", {"file_path": "a", "content": "z\n" * 50000}, "d"))[0]
        self.assertLessEqual(len(w["entrada"]["content"]), chat.CAMPO_MAX)
        self.assertEqual(w["entrada"]["linhas"], 50000)

    def test_sistema_compact_resumo_e_comandos(self):
        self.assertEqual(chat.normalizar({"type": "system", "subtype": "compact_boundary", "uuid": "s", "compactMetadata": {"trigger": "auto"}})[0]["sub"], "compact")
        r = chat.normalizar({**prompt("Resumo da conversa…", "c"), "isCompactSummary": True})[0]
        self.assertEqual((r["k"], r["sub"]), ("sistema", "resumo"), "resumo da compactação não vira balão do usuário")
        c = chat.normalizar(prompt("<command-name>/model</command-name>\n<command-message>model</command-message>\n<command-args>opus</command-args>", "m"))[0]
        self.assertEqual((c["sub"], c["texto"]), ("comando", "/model opus"))
        o = chat.normalizar(prompt("<local-command-stdout>Kept model as \x1b[1mOpus\x1b[22m</local-command-stdout>", "o"))[0]
        self.assertEqual((o["sub"], o["texto"]), ("saida", "Kept model as Opus"))
        self.assertEqual(chat.normalizar(prompt("<system-reminder>x</system-reminder>", "r")), [])
        n = chat.normalizar(prompt("<task-notification><summary>Agente terminou</summary></task-notification>", "n"))[0]
        self.assertEqual((n["sub"], n["texto"]), ("notificacao", "Agente terminou"))

    def test_assinatura_liga_hook_ao_transcript(self):
        # o PreToolUse/PermissionRequest traz campos a mais (replace_all) que o tool_use do modelo pode não ter
        a = chat.assinatura("Edit", {"file_path": "C:/x.txt", "old_string": "hi", "new_string": "hi\nbye", "replace_all": False})
        b = chat.assinatura("Edit", {"file_path": "C:/x.txt", "old_string": "hi", "new_string": "hi\nbye"})
        self.assertEqual(a, b)
        self.assertNotEqual(a, chat.assinatura("Write", {"file_path": "C:/x.txt"}))


class TestJanelaECauda(TesteIsolado):
    def setUp(self):
        super().setUp()
        self.arq = self.tmp / "s.jsonl"
        linhas = []
        for i in range(30):
            linhas += [prompt(f"p{i}", f"u{i}"), resposta(f"r{i}" + "x" * 5000, f"a{i}")]
        escrever_jsonl(self.arq, linhas)

    def test_janela_ultimos_turnos_e_anteriores(self):
        j = chat.janela(self.arq, None, 5)
        users = [x["texto"] for x in j["itens"] if x["k"] == "user"]
        self.assertEqual(users, ["p25", "p26", "p27", "p28", "p29"])
        self.assertGreater(j["inicio"], 0)
        self.assertEqual(j["fim"], self.arq.stat().st_size)
        vistos = list(users)
        antes = j["inicio"]
        while antes > 0:
            k = chat.janela(self.arq, antes, 7)
            vistos = [x["texto"] for x in k["itens"] if x["k"] == "user"] + vistos
            self.assertEqual(k["fim"], antes)
            antes = k["inicio"]
        self.assertEqual(vistos, [f"p{i}" for i in range(30)], "as páginas cobrem a conversa sem buraco nem repetição")

    def test_janela_tem_teto_de_bytes(self):
        # poucos prompts e muito trabalho: a janela para no começo de uma linha e as páginas seguem sem buraco
        tam = self.arq.stat().st_size
        ini = chat.inicio_da_janela(self.arq, tam, 1000, max_bytes=20_000)
        self.assertGreater(ini, 0)
        self.assertLess(tam - ini, 20_000 + 2 * 5200)
        with open(self.arq, "rb") as fh:
            fh.seek(ini - 1)
            self.assertEqual(fh.read(1), b"\n", "começa numa linha")

    def test_janela_ignora_linha_parcial_e_arquivo_curto(self):
        with open(self.arq, "a", encoding="utf-8") as fh:
            fh.write('{"type":"user","uuid":"zz","message":{"content":"parcial"')
        j = chat.janela(self.arq, None, 100)
        self.assertEqual(j["inicio"], 0)
        self.assertNotIn("parcial", json.dumps(j["itens"]))

    def test_cauda_incremental_parcial_e_reescrito(self):
        c = chat.Cauda(self.arq, chat.fim_seguro(self.arq))
        self.assertEqual(c.ler(), ([], False))
        with open(self.arq, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(prompt("novo", "n1")) + "\n" + '{"type":"assistant","uuid":"n2"')
        itens, rein = c.ler()
        self.assertEqual(([x["texto"] for x in itens], rein), (["novo"], False))
        with open(self.arq, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(',"message":{"content":[{"type":"text","text":"resp"}]}}\n')
        itens, _ = c.ler()
        self.assertEqual([x["texto"] for x in itens], ["resp"], "a linha que estava sendo escrita vem inteira depois")
        # reescrito (mesmo tamanho ou maior, âncora diferente) e encolhido
        dados = self.arq.read_bytes()
        self.arq.write_bytes(dados.replace(b'"resp"', b'"RESP"') + json.dumps(prompt("x", "x")).encode() + b"\n")
        self.assertEqual(c.ler(), ([], True))
        c2 = chat.Cauda(self.arq, chat.fim_seguro(self.arq))
        self.arq.write_bytes(b"")
        self.assertEqual(c2.ler(), ([], True))

    def test_subagentes(self):
        sub = self.tmp / "s" / "subagents"
        escrever_jsonl(sub / "agent-abc.jsonl", [uso("t1", "Bash", {"command": "ls"}, "x"), uso("t2", "Read", {"file_path": "C:/a.py"}, "y")])
        c = chat.Cauda(self.arq, chat.fim_seguro(self.arq))
        itens = c.ler_subagentes(True)
        self.assertEqual(itens, [{"k": "subagente", "id": "abc", "acoes": 2, "ultima": "Read: C:/a.py"}])
        self.assertEqual(c.ler_subagentes(), [], "nada mudou")
        escrever_jsonl(sub / "agent-abc.jsonl", [uso("t3", "Grep", {"pattern": "foo"}, "z")], anexar=True)
        (sub / "agent-abc.meta.json").write_text(json.dumps({"agentType": "x", "toolUseId": "toolu_task"}), encoding="utf-8")
        it = c.ler_subagentes()[0]
        self.assertEqual((it["acoes"], it["uso"]), (3, "toolu_task"), "meta.json liga o subagente à linha do Agent/Task")


def evento_perm(nome="Bash", entrada=None, sugestoes=None):
    ev = {"session_id": "s", "hook_event_name": "PermissionRequest", "tool_name": nome,
          "tool_input": entrada if entrada is not None else {"command": "rm -rf build"}}
    if sugestoes is not None:
        ev["permission_suggestions"] = sugestoes
    return ev


class TestPendentes(unittest.TestCase):
    def setUp(self):
        self.avisos = []
        self.p = chat.Pendentes(ao_mudar=self.avisos.append)

    def test_decisao_so_com_pedido_segurado(self):
        a = self.p.abrir("t1", evento_perm(), segurar=True)
        self.assertTrue(a.segurando)
        self.assertFalse(self.p.decidir("t2", a.id, "allow"), "outra aba")
        self.assertFalse(self.p.decidir("t1", a.id, "talvez"))
        self.assertTrue(self.p.decidir("t1", a.id, "allow"))
        self.assertFalse(self.p.decidir("t1", a.id, "deny"), "já decidido")
        self.assertEqual(chat.resposta_hook(a)["hookSpecificOutput"]["decision"], {"behavior": "allow"})
        n = self.p.abrir("t1", evento_perm(), segurar=True)
        self.assertTrue(self.p.decidir("t1", n.id, "deny", "use o banco local"))
        d = chat.resposta_hook(n)["hookSpecificOutput"]["decision"]
        self.assertEqual(d["behavior"], "deny")
        self.assertTrue(d["message"].endswith("use o banco local"), "a orientação vai junto com a negativa")
        b = self.p.abrir("t1", evento_perm(), segurar=False)
        self.assertFalse(self.p.decidir("t1", b.id, "allow"), "sem chat: resposta só por tecla")
        self.assertEqual(chat.resposta_hook(b), {})
        self.assertEqual([x["id"] for x in self.p.abertos("t1")], [b.id])
        self.assertIn("t1", self.avisos)

    def test_pergunta_e_plano_nunca_segurados(self):
        q = self.p.abrir("t1", evento_perm("AskUserQuestion", {"questions": [{"question": "?", "options": [{"label": "A"}]}]}), segurar=True)
        e = self.p.abrir("t1", evento_perm("ExitPlanMode", {"plan": "# plano"}), segurar=True)
        self.assertEqual((q.segurando, q.tipo, e.segurando, e.tipo), (False, "pergunta", False, "plano"))

    def test_soltar_liberar_e_resultado(self):
        a = self.p.abrir("t1", evento_perm(), segurar=True)
        self.p.soltar_aba("t1", "tecla")
        self.assertFalse(a.segurando)
        self.assertEqual(len(self.p.abertos("t1")), 1, "o cartão fica, agora por tecla")
        self.assertEqual(self.p.fechar_por_assinatura("t1", chat.assinatura("Bash", {"command": "rm -rf build"})), 1)
        self.assertEqual(self.p.abertos("t1"), [])
        self.p.abrir("t1", evento_perm(), segurar=True)
        self.p.abrir("t2", evento_perm(), segurar=True)
        self.assertEqual(self.p.liberar_aba("t1", "Stop"), 1)
        self.assertEqual((len(self.p.abertos("t1")), len(self.p.abertos("t2"))), (0, 1))

    def test_dto_tem_entrada_resumida_e_sugestoes(self):
        a = self.p.abrir("t1", evento_perm("Edit", {"file_path": "C:/a", "old_string": "x", "new_string": "y"},
                                           [{"type": "setMode", "mode": "acceptEdits"}]), segurar=False)
        d = a.dto()
        self.assertEqual((d["tipo"], d["sugestoes"], d["entrada"]["new_string"]), ("permissao", 1, "y"))


class TestSegurar(unittest.TestCase):
    def rodar(self, coro):
        return asyncio.run(coro)

    def test_clique_vira_decisao(self):
        pend = chat.Pendentes()
        p = pend.abrir("t", evento_perm(), segurar=True)

        async def cenario():
            async def nao():
                return False
            asyncio.get_running_loop().call_later(0.15, pend.decidir, "t", p.id, "deny")
            return await chat.segurar(pend, p, nao, lambda: True, prazo_s=5, passo=0.02)

        saida = self.rodar(cenario())
        self.assertEqual(saida["hookSpecificOutput"]["decision"]["behavior"], "deny")
        self.assertIn("message", saida["hookSpecificOutput"]["decision"])

    def test_prazo_chat_fechado_e_terminal_devolvem_vazio(self):
        async def nao():
            return False

        async def sim():
            return True

        pend = chat.Pendentes()
        p = pend.abrir("t", evento_perm(), segurar=True)
        t0 = time.monotonic()
        self.assertEqual(self.rodar(chat.segurar(pend, p, nao, lambda: True, prazo_s=0.1, passo=0.02)), {})
        self.assertLess(time.monotonic() - t0, 2)
        self.assertEqual((p.segurando, p.fechado, len(pend.abertos("t"))), (False, False, 1), "prazo: cartão segue, por tecla")
        q = pend.abrir("t", evento_perm(), segurar=True)
        self.assertEqual(self.rodar(chat.segurar(pend, q, nao, lambda: False, prazo_s=5, passo=0.02)), {})
        r = pend.abrir("t", evento_perm(), segurar=True)
        self.assertEqual(self.rodar(chat.segurar(pend, r, sim, lambda: True, prazo_s=5, passo=0.02)), {})
        self.assertTrue(r.fechado, "o Claude abortou a requisição: respondido no terminal")


class TestLauncherPermissao(TesteIsolado):
    def test_http_registra_permission_request_na_rota_propria(self):
        cfg = launcher.hook_settings(porta=8123)
        h = cfg["hooks"]["PermissionRequest"][0]["hooks"][0]
        self.assertEqual((h["type"], h["url"], h["timeout"]), ("http", "http://127.0.0.1:8123/api/hook/permissao", launcher.TIMEOUT_PERMISSAO))
        self.assertGreater(h["timeout"], chat.PRAZO_PERMISSAO_S, "o servidor solta antes do timeout do Claude")
        self.assertIn("X-CO-Tid", h["headers"])
        self.assertNotIn("async", h)
        for modo in ("exec", "powershell"):
            self.assertNotIn("PermissionRequest", launcher.hook_settings(porta=8123, modo=modo)["hooks"], modo)
        import os
        os.environ[launcher.ENV_CHAT_PERMISSOES] = "0"
        self.assertNotIn("PermissionRequest", launcher.hook_settings(porta=8123)["hooks"])

    def test_nenhum_flag_de_bypass(self):
        bruto = json.dumps(launcher.hook_settings(porta=8123)).lower()
        self.assertNotIn("bypass", bruto)
        self.assertNotIn("dangerously", bruto)


# o chat.js de verdade num DOM mínimo: o que o Esc foca depende da ordem dos botões que os cartões montam
_DOM = r"""
let foco = null;
class No {
  constructor(tag, attrs = {}) { this.tag = tag; this.a = attrs; this.f = []; this.pai = null; this.ouvintes = {}; this.dataset = {}; this.disabled = false; this.hidden = false; }
  get cls() { return (this.a.class || "").split(" "); }
  append(...xs) { for (const x of xs.flat()) if (x !== null && x !== undefined && x !== false) { if (x instanceof No) x.pai = this; this.f.push(x); } }
  replaceChildren(...xs) { this.f = []; this.append(...xs); }
  addEventListener(tipo, fn) { (this.ouvintes[tipo] ||= []).push(fn); }
  contains(n) { for (; n; n = n.pai) if (n === this) return true; return false; }
  setAttribute(k, v) { this.a[k] = v; }
  focus() { foco = this; }
  get textContent() { return this.f.map((x) => (x instanceof No ? x.textContent : String(x))).join(""); }
  *todos() { for (const x of this.f) if (x instanceof No) { yield x; yield* x.todos(); } }
  casa(sel) { // "tag.classe:not(:disabled)"
    if (sel.includes(":not(:disabled)")) { if (this.disabled) return false; sel = sel.replace(":not(:disabled)", ""); }
    const [tag, ...cs] = sel.split(".");
    return (!tag || tag === this.tag) && cs.every((c) => this.cls.includes(c));
  }
  querySelectorAll(sel) {
    const alts = sel.split(",").map((s) => s.trim().split(/\s+/));
    return [...this.todos()].filter((n) => alts.some((ps) => {
      if (!n.casa(ps[ps.length - 1])) return false;
      let i = ps.length - 2;
      for (let p = n.pai; p && i >= 0; p = p.pai) if (p.casa(ps[i])) i--;
      return i < 0;
    }));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
const el = (tag, attrs, ...f) => { const n = new No(tag, attrs || {}); n.append(...f); return n; };
const icone = () => el("svg"), tx = (k) => k, txp = tx, claudeSaiu = () => false, nomeAgente = () => "Claude", detalheDe = () => "", perguntaAoAbrir = () => false;
const renderMarkdown = () => el("div", {}, el("button", { class: "md-copiar" }, "copiarCodigo")); // plano com bloco de código
let situacao = "aguardando_permissao", menu = false, teclas = [];
const estadoDaAba = () => situacao, capsDaAba = () => ({});
const Compositor = { dialogoAberto: () => menu, tecla: (_t, d) => teclas.push(d), prefs: {} };
const window = { getSelection: () => null };
const document = { get activeElement() { return foco; } };
"""

_CASOS = r"""
let lista;
const onde = () => (foco === lista ? "lista" : !foco ? null : foco.cls.includes("cmp-perm") ? "cartao" : foco.textContent);
function aba(pedidos, estado = "aguardando_permissao", comMenu = false) {
  situacao = estado; menu = comMenu; teclas = []; foco = null;
  lista = el("div", { class: "lista" });
  return { info: { vivo: true, tid: "a" }, chat: { lista, status: el("div"), irFim: el("button", {}, el("span"), el("span")), pedidos, nos: new Map(), noFim: false } };
}
function tecla(key, shiftKey = false) { // devolve se o cartão tratou a tecla
  let tratou = false;
  const ev = { key, shiftKey, target: foco, preventDefault() { tratou = true; } };
  for (let n = foco; n; n = n.pai) for (const fn of n.ouvintes.keydown || []) fn(ev);
  return tratou;
}
function caso(...args) {
  const t = aba(...args);
  Chat.esc(t);
  const r = { esc: onde(), nome: !!foco?.a["aria-label"], tabindex: foco?.a.tabindex };
  if (r.esc === "cartao") {
    r.tratadas = ["Enter", " ", "Escape", "w", "1"].filter((k) => tecla(k));
    r.voltar = tecla("Tab", true); // o navegador segue sozinho: não prende
    r.depois = onde();
    tecla("Tab"); r.tab = onde();
  }
  return { ...r, teclas };
}
const bash = (segurando, id = "p") => ({ id, tipo: "permissao", ferramenta: "Bash", entrada: { command: "npm test" }, segurando, sugestoes: 1 });
const pergunta = (multi) => ({ id: "q", tipo: "pergunta", entrada: { questions: [{ question: "?", multiSelect: multi, options: [{ label: "Sim" }, { label: "Não" }] }] } });
function repintura(noBotao, depois) {
  const t = aba([bash(true)]);
  Chat.esc(t);
  const antes = foco;
  if (noBotao) tecla("Tab");
  depois(t);
  Chat.aoAtualizar(t);
  return [onde(), foco !== antes, teclas];
}
const outro = (t) => { t.chat.pedidos = [bash(true, "p2")]; }, respondido = (t) => { t.chat.pedidos = []; situacao = "trabalhando"; };
function respondendo() {
  const t = aba([bash(true)]);
  Chat.esc(t);
  t.chat.status.querySelectorAll("button").forEach((b) => { b.disabled = true; });
  Chat.esc(t);
  return [onde(), tecla("Tab"), onde(), teclas];
}
console.log(JSON.stringify({
  permissao: caso([bash(true)]), porTecla: caso([bash(false)]), pergunta: caso([pergunta(false)]), varias: caso([pergunta(true)]),
  plano: caso([{ id: "x", tipo: "plano", entrada: { plan: "..." } }]), generico: caso([]), menu: caso([], "trabalhando", true),
  trabalhando: caso([], "trabalhando"), livre: caso([], "sua_vez"), respondendo: respondendo(),
  repinta: { cartao: repintura(false, outro), botao: repintura(true, outro), some: repintura(true, respondido) },
}));
"""


@unittest.skipUnless(shutil.which("node"), "sem node")
class EscTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        js = _DOM + (config.RAIZ / "static" / "chat.js").read_text(encoding="utf-8") + _CASOS
        r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, encoding="utf-8", timeout=30)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        cls.d = json.loads(r.stdout)

    def test_esc_foca_o_cartao_nunca_um_botao(self):
        # com o foco num botão, o espaço ou o Enter de quem seguiu digitando aprovaria o pedido
        for caso, primeira in {"permissao": "cmpChatPermitir", "porTecla": "1cmpChatPermitir", "generico": "1cmpChatPermitir", "pergunta": "1Sim",
                               "varias": "cmpChatVerTerminal", "plano": "cmpChatVerTerminal", "menu": "cmpChatVerTerminal"}.items():
            with self.subTest(caso):
                d = self.d[caso]
                self.assertEqual((d["esc"], d["tabindex"], d["nome"]), ("cartao", "-1", True))
                self.assertEqual((d["tratadas"], d["voltar"], d["depois"]), ([], False, "cartao"), "só o Tab faz algo no cartão")
                self.assertEqual(d["tab"], primeira, "o Tab leva à primeira ação, não ao Copiar código")
                self.assertEqual(d["teclas"], [], "nada vai ao terminal")

    def test_repintura_devolve_o_foco_ao_cartao(self):
        self.assertEqual(self.d["repinta"], {"cartao": ["cartao", True, []], "botao": ["cartao", True, []], "some": ["lista", True, []]})

    def test_sem_cartao_interrompe_e_com_resposta_a_caminho_nao_manda_nada(self):
        self.assertEqual((self.d["trabalhando"]["esc"], self.d["trabalhando"]["teclas"]), (None, ["\x1b"]))
        self.assertEqual((self.d["livre"]["esc"], self.d["livre"]["teclas"]), ("lista", []))
        self.assertEqual(self.d["respondendo"], ["cartao", False, "cartao", []])


class TestPrefsChat(unittest.TestCase):
    def test_normaliza(self):
        d = compositor.normalizar_prefs({"chat_padrao": 1, "chat_sessoes": {"a": 1, "b": 0, "": True, **{f"s{i}": True for i in range(400)}}})
        self.assertIs(d["chat_padrao"], True)
        self.assertEqual((d["chat_letra"], d["chat_passos"]), ("normal", False))
        d2 = compositor.normalizar_prefs({"chat_letra": "grande", "chat_passos": 1})
        self.assertEqual((d2["chat_letra"], d2["chat_passos"]), ("grande", True))
        self.assertEqual(compositor.normalizar_prefs({"chat_letra": "enorme"})["chat_letra"], "normal")
        self.assertEqual(len(d["chat_sessoes"]), compositor.MAX_CHAT_SESSOES)
        self.assertIn("s399", d["chat_sessoes"], "as mais recentes ficam")
        self.assertNotIn("a", d["chat_sessoes"])
        self.assertEqual(compositor.normalizar_prefs({"chat_sessoes": "x"})["chat_sessoes"], {})


class TestRotasChat(TesteApi):
    def setUp(self):
        super().setUp()
        self.app.state.chat_tick_s = 0.05
        t = self.abrir()
        self.tid, self.sid = t["tid"], t["session_id"]
        self.arq = self.tmp / "projects" / "x" / f"{self.sid}.jsonl"
        escrever_jsonl(self.arq, [prompt("primeiro", "u1"), resposta("olá", "a1")])
        self.hook(self.tid, "SessionStart", self.sid, source="startup", transcript_path=str(self.arq))
        self.headers = {"X-CO-Token": TOKEN, "X-CO-Tid": self.tid, "X-CO-Cli": "claude"}

    def post_perm(self, evento, saida):
        saida.append(self.cli.post("/api/hook/permissao", json=evento, headers=self.headers).json())

    def esperar(self, cond, t=5.0):
        fim = time.time() + t
        while time.time() < fim:
            r = cond()
            if r:
                return r
            time.sleep(0.02)
        return None

    def test_sem_chat_aberto_nao_segura_mas_mostra(self):
        r = self.cli.post("/api/hook/permissao", json=evento_perm(), headers=self.headers)
        self.assertEqual(r.json(), {})
        self.assertEqual(len(self.app.state.pendentes.abertos(self.tid)), 1)
        self.assertEqual(self.cli.post("/api/hook/permissao", json=evento_perm(), headers={**self.headers, "X-CO-Cli": "codex"}).json(), {})
        self.assertEqual(self.cli.post("/api/hook/permissao", json=evento_perm(), headers={**self.headers, "X-CO-Tid": "nao-existe"}).json(), {})
        # Stop pelo hook http fecha os pedidos da aba
        self.cli.post("/api/hook", json={"session_id": self.sid, "hook_event_name": "Stop"}, headers=self.headers)
        self.assertEqual(self.app.state.pendentes.abertos(self.tid), [])

    def test_com_chat_aberto_segura_ate_o_clique(self):
        self.app.state.chat_vistas[self.tid] = 1
        saida: list = []
        th = threading.Thread(target=self.post_perm, args=(evento_perm(), saida))
        th.start()
        ped = self.esperar(lambda: self.app.state.pendentes.abertos(self.tid))
        self.assertTrue(ped and ped[0]["segurando"])
        self.assertEqual(self.cli.post(f"/api/terminais/{self.tid}/permissao", json={"id": ped[0]["id"], "decisao": "talvez"}).status_code, 400)
        r = self.cli.post(f"/api/terminais/{self.tid}/permissao", json={"id": ped[0]["id"], "decisao": "allow"})
        self.assertEqual(r.json(), {"ok": True})
        th.join(5)
        self.assertEqual(saida[0], {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}})
        term = self.app.state.terminais.obter(self.tid)
        self.assertIsNotNone(getattr(term, "ultima_tecla_fecha", None), "o AGUARDA não segura a caixa depois da decisão")
        self.assertEqual(self.cli.post(f"/api/terminais/{self.tid}/permissao", json={"id": ped[0]["id"], "decisao": "allow"}).json(), {"ok": False})

    def test_prazo_e_tecla_soltam(self):
        self.app.state.chat_vistas[self.tid] = 1
        self.app.state.perm_prazo_s = 0.2
        t0 = time.time()
        self.assertEqual(self.cli.post("/api/hook/permissao", json=evento_perm(), headers=self.headers).json(), {})
        self.assertLess(time.time() - t0, 3)
        self.app.state.perm_prazo_s = 30
        saida: list = []
        th = threading.Thread(target=self.post_perm, args=(evento_perm(), saida))
        th.start()
        self.esperar(lambda: any(p["segurando"] for p in self.app.state.pendentes.abertos(self.tid)))
        with self.cli.websocket_connect(f"/ws/terminais/{self.tid}?token={TOKEN}") as ws:
            ws.send_text(json.dumps({"t": "i", "d": "\x1b[B"}))  # seta: só navega no menu
            time.sleep(0.3)
            self.assertTrue(th.is_alive(), "seta não responde o diálogo: o hook continua segurando")
            ws.send_text(json.dumps({"t": "i", "d": "1"}))
            th.join(5)
        self.assertEqual(saida, [{}], "tecla no terminal: o hook solta sem decidir")
        self.assertEqual(self.app.state.pendentes.abertos(self.tid), [], "e o cartão some (não fica em modo tecla)")

    def test_ws_chat_segue_fork_e_clear(self):
        with self.cli.websocket_connect(f"/ws/chat/{self.tid}?token={TOKEN}") as ws:
            self.assertEqual(ws.receive_json()["t"], "pedidos")
            self.assertEqual(ws.receive_json()["session_id"], self.sid)
            novo = "b" * 8 + "-0000-0000-0000-000000000000"
            arq2 = self.tmp / "projects" / "x" / f"{novo}.jsonl"
            escrever_jsonl(arq2, [prompt("depois do clear", "c1")])
            self.hook(self.tid, "SessionStart", novo, source="clear", transcript_path=str(arq2))
            m = ws.receive_json()
            while m["t"] != "inicio":
                m = ws.receive_json()
            self.assertEqual((m["session_id"], [x.get("texto") for x in m["itens"]]), (novo, ["depois do clear"]))

    def test_ws_chat_inicio_itens_e_pedidos(self):
        with self.cli.websocket_connect(f"/ws/chat/{self.tid}?token={TOKEN}") as ws:
            m = ws.receive_json()
            self.assertEqual((m["t"], m["itens"]), ("pedidos", []))
            m = ws.receive_json()
            self.assertEqual((m["t"], m["session_id"]), ("inicio", self.sid))
            self.assertEqual([x["k"] for x in m["itens"]], ["user", "texto"])
            self.assertEqual(self.app.state.chat_vistas.get(self.tid), 1)
            escrever_jsonl(self.arq, [uso("toolu_9", "Bash", {"command": "ls"}, "a2")], anexar=True)
            m = ws.receive_json()
            self.assertEqual((m["t"], m["itens"][0]["k"], m["itens"][0]["id"]), ("itens", "ferramenta", "toolu_9"))
            self.cli.post("/api/hook/permissao", json=evento_perm("AskUserQuestion", {"questions": [{"question": "Cor?", "options": [{"label": "A"}]}]}), headers=self.headers)
            m = ws.receive_json()
            self.assertEqual((m["t"], m["itens"][0]["tipo"], m["itens"][0]["segurando"]), ("pedidos", "pergunta", False))
            escrever_jsonl(self.arq, [res("toolu_9", "a.txt", "u3", {"stdout": "a.txt", "stderr": ""})], anexar=True)
            m = ws.receive_json()
            self.assertEqual((m["t"], m["itens"][0]["k"], m["itens"][0]["saida"]), ("itens", "resultado", "a.txt"))
        self.assertTrue(self.esperar(lambda: self.tid not in self.app.state.chat_vistas, 3), "fechou o chat: o hook não segura mais")

    def test_rota_anteriores(self):
        linhas = []
        for i in range(20):
            linhas += [prompt(f"p{i}", f"x{i}"), resposta(f"r{i}", f"y{i}")]
        escrever_jsonl(self.arq, linhas, anexar=True)
        r = self.cli.get(f"/api/terminais/{self.tid}/chat?turnos=3").json()
        self.assertEqual([x["texto"] for x in r["itens"] if x["k"] == "user"], ["p17", "p18", "p19"])
        r2 = self.cli.get(f"/api/terminais/{self.tid}/chat?antes_de={r['inicio']}&turnos=2").json()
        self.assertEqual([x["texto"] for x in r2["itens"] if x["k"] == "user"], ["p15", "p16"])
        self.assertEqual(self.cli.get(f"/api/terminais/{self.tid}/chat?turnos=0").status_code, 400)
        self.assertEqual(self.cli.get("/api/terminais/zzz/chat").status_code, 404)


if __name__ == "__main__":
    unittest.main()
