"""Metadados incrementais, cache persistente e espelho incremental (V2, lote L2)."""

from __future__ import annotations

import hashlib
import json
import os
import random
import threading
from pathlib import Path
from unittest import mock

from tests.base import TesteIsolado

from co import sessions


def _ler_metadados_v1(transcript: Path) -> dict:
    """Implementação da v1 (texto, arquivo inteiro), copiada como referência independente."""
    meta = {
        "titulo_custom": None, "titulo_ai": None, "primeiro_prompt": None, "ultimo_prompt": None,
        "n_prompts": 0, "inicio": None, "fim": None, "git_branch": None, "modelo": None,
        "pr_url": None, "pr_numero": None, "custo_usd": None, "linhas_mais": None, "linhas_menos": None,
    }
    try:
        with open(transcript, encoding="utf-8", errors="replace") as fh:
            for linha in fh:
                try:
                    d = json.loads(linha)
                except json.JSONDecodeError:
                    continue
                tipo = d.get("type")
                ts = d.get("timestamp")
                if ts:
                    meta["inicio"] = meta["inicio"] or ts
                    if tipo in ("user", "assistant") and not d.get("isMeta") and not d.get("isSidechain"):
                        meta["fim"] = ts
                if d.get("gitBranch") and not d.get("isSidechain"):
                    meta["git_branch"] = None if d["gitBranch"] == "HEAD" else d["gitBranch"]
                if tipo == "custom-title" and d.get("customTitle"):
                    meta["titulo_custom"] = d["customTitle"]
                elif tipo == "ai-title" and d.get("aiTitle"):
                    meta["titulo_ai"] = d["aiTitle"]
                elif tipo == "pr-link" and d.get("prUrl"):
                    meta["pr_url"], meta["pr_numero"] = d["prUrl"], d.get("prNumber")
                elif tipo == "cost-state":
                    meta["custo_usd"] = d.get("totalCostUSD", meta["custo_usd"])
                    meta["linhas_mais"] = d.get("totalLinesAdded", meta["linhas_mais"])
                    meta["linhas_menos"] = d.get("totalLinesRemoved", meta["linhas_menos"])
                elif tipo == "assistant" and not d.get("isSidechain"):
                    modelo = (d.get("message") or {}).get("model")
                    if modelo and not modelo.startswith("<"):
                        meta["modelo"] = modelo
                elif tipo == "user":
                    texto = sessions.prompt_da_linha(d)
                    if texto:
                        meta["n_prompts"] += 1
                        meta["primeiro_prompt"] = meta["primeiro_prompt"] or sessions.resumir(texto)
                        meta["ultimo_prompt"] = sessions.resumir(texto, sessions.PEDIDO_MAX)
    except OSError:
        pass
    return meta


def gerar_linhas(n: int, semente: int = 7, prefixo: str = "") -> list[bytes]:
    """Transcript variado: prompts (com acento), respostas com modelo, títulos, custo,
    PR, sidechain, branch (inclusive HEAD) e linha quebrada."""
    rnd = random.Random(semente)
    saida = []
    for i in range(n):
        ts = f"2026-10-01T10:{i // 60 % 60:02d}:{i % 60:02d}Z"
        r = rnd.random()
        if r < 0.25:
            d = {"type": "user", "timestamp": ts, "gitBranch": rnd.choice(["main", "feat/x", "HEAD"]),
                 "message": {"role": "user", "content": f"{prefixo}pedido {i} ação ñ " + "x" * rnd.randint(0, 300)}}
        elif r < 0.5:
            d = {"type": "assistant", "timestamp": ts, "isSidechain": rnd.random() < 0.2,
                 "message": {"model": rnd.choice(["claude-opus-5-5", "<synthetic>", "claude-sonnet-5"]),
                             "content": [{"type": "text", "text": "resposta " * rnd.randint(1, 40)}]}}
        elif r < 0.55:
            d = {"type": "custom-title", "customTitle": f"Título {i}"}
        elif r < 0.6:
            d = {"type": "ai-title", "aiTitle": f"IA {i}"}
        elif r < 0.65:
            d = {"type": "cost-state", "totalCostUSD": i / 10, "totalLinesAdded": i, "totalLinesRemoved": i // 2}
        elif r < 0.68:
            d = {"type": "pr-link", "prUrl": f"https://exemplo/pr/{i}", "prNumber": i}
        elif r < 0.72:
            d = {"type": "user", "isMeta": True, "message": {"content": "<command-name>/x</command-name>"}}
        elif r < 0.75:
            saida.append(b'{"type": "user", "quebrado\n')
            continue
        else:
            d = {"type": "user", "timestamp": ts,
                 "message": {"content": [{"type": "tool_result", "content": "saída " * rnd.randint(1, 50)}]}}
        saida.append((json.dumps(d, ensure_ascii=rnd.random() < 0.5) + "\n").encode("utf-8"))
    return saida


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class MetadadosIncrementaisTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        sessions._CACHE_META.clear()
        self.t = self.tmp / "t.jsonl"

    def tearDown(self) -> None:
        sessions.fechar_cache_persistente()
        super().tearDown()

    def _escrever_em_passos(self, dados: bytes, passos: int, semente: int = 3):
        """Escreve `dados` em append, cortando em bytes arbitrários (meio de linha e de UTF-8)."""
        rnd = random.Random(semente)
        cortes = sorted({rnd.randint(1, len(dados) - 1) for _ in range(passos)} | {len(dados)})
        self.t.write_bytes(b"")
        anterior = 0
        for corte in cortes:
            with open(self.t, "ab") as fh:
                fh.write(dados[anterior:corte])
            anterior = corte
            yield corte

    def test_crescendo_bate_com_parse_completo(self):
        dados = b"".join(gerar_linhas(400))
        n = 0
        for _ in self._escrever_em_passos(dados, 60):
            self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))
            self.assertEqual(sessions._ler_metadados(self.t), _ler_metadados_v1(self.t))
            n += 1
        self.assertGreater(n, 40)
        final = sessions.ler_metadados(self.t)
        self.assertGreater(final["n_prompts"], 50)

    def test_le_so_o_que_cresceu(self):
        linhas = gerar_linhas(300)
        self.t.write_bytes(b"".join(linhas[:200]))
        sessions.ler_metadados(self.t)
        with mock.patch.object(sessions, "_aplicar_linha", wraps=sessions._aplicar_linha) as espiao:
            with open(self.t, "ab") as fh:
                fh.write(b"".join(linhas[200:]))
            self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))
            self.assertEqual(espiao.call_count, 100)
            sessions.ler_metadados(self.t)  # sem mudança: cache, nenhuma linha
            self.assertEqual(espiao.call_count, 100)

    def test_ultima_linha_sem_quebra_fica_para_depois(self):
        linhas = gerar_linhas(50)
        prompt = (json.dumps({"type": "user", "timestamp": "2026-10-02T00:00:00Z",
                              "message": {"content": "último pedido"}}) + "\n").encode()
        self.t.write_bytes(b"".join(linhas) + prompt[:-1])  # sem o \n final
        meta = sessions.ler_metadados(self.t)
        self.assertEqual(meta["ultimo_prompt"], "último pedido")  # a cauda entra no resultado…
        est = sessions._CACHE_META[str(self.t)]
        self.assertEqual(est["offset"], len(b"".join(linhas)))  # …mas não no acumulador
        with open(self.t, "ab") as fh:
            fh.write(b"\n" + linhas[0])
        self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))
        self.assertGreater(sessions._CACHE_META[str(self.t)]["offset"], len(b"".join(linhas)) + len(prompt) - 1)

    def test_truncado_e_reescrito(self):
        a = b"".join(gerar_linhas(200, semente=1))
        self.t.write_bytes(a)
        self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))
        # truncado (encolheu)
        self.t.write_bytes(a[: len(a) // 3])
        self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))
        # reescrito maior com outro conteúdo (o offset antigo cairia no meio de uma linha)
        b = b"".join(gerar_linhas(260, semente=99, prefixo="outro "))
        self.t.write_bytes(b)
        self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))
        # truncado e regravado até passar do offset antigo
        self.t.write_bytes(b[:100])
        with open(self.t, "ab") as fh:
            fh.write(a)
        self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))

    def test_arquivo_ausente(self):
        self.assertEqual(sessions.ler_metadados(self.tmp / "nao.jsonl")["n_prompts"], 0)

    def test_cache_persistente_partida_fria(self):
        linhas = gerar_linhas(300)
        self.t.write_bytes(b"".join(linhas[:250]))
        esperado = sessions.ler_metadados(self.t)
        # "reinicia o app": memória vazia
        sessions._CACHE_META.clear()
        sessions._PERSIST_CARREGADO.clear()
        sessions.fechar_cache_persistente()
        with mock.patch.object(sessions, "_aplicar_linha", wraps=sessions._aplicar_linha) as espiao:
            self.assertEqual(sessions.ler_metadados(self.t), esperado)
            self.assertEqual(espiao.call_count, 0, "partida fria não reparseia")
            with open(self.t, "ab") as fh:
                fh.write(b"".join(linhas[250:]))
            sessions._CACHE_META.clear()
            sessions._PERSIST_CARREGADO.clear()
            self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))
            self.assertEqual(espiao.call_count, 50, "retoma do offset salvo")
        sessions._CACHE_META.clear()
        sessions._PERSIST_CARREGADO.clear()
        self.t.write_bytes(b"".join(gerar_linhas(100, semente=5)))  # reescrito: âncora não bate
        self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))

    def test_cache_de_outra_versao_e_ignorado(self):
        self.t.write_bytes(b"".join(gerar_linhas(80)))
        esperado = sessions.ler_metadados(self.t)
        sessions._CACHE_META.clear()
        sessions._PERSIST_CARREGADO.clear()
        with mock.patch.object(sessions, "VERSAO_META", sessions.VERSAO_META + 1):
            with mock.patch.object(sessions, "_aplicar_linha", wraps=sessions._aplicar_linha) as espiao:
                self.assertEqual(sessions.ler_metadados(self.t), esperado)
                self.assertEqual(espiao.call_count, 80, "linha de outra versão: reparse")

    def test_cache_persistente_desligado_nao_quebra(self):
        self.t.write_bytes(b"".join(gerar_linhas(30)))
        with mock.patch.object(sessions, "_PERSIST_DESLIGADO", True):
            sessions._CACHE_META.clear()
            self.assertEqual(sessions.ler_metadados(self.t), _ler_metadados_v1(self.t))

    def test_um_parse_por_arquivo_de_cada_vez(self):
        self.t.write_bytes(b"".join(gerar_linhas(400)))
        resultados, erros = [], []

        def ler():
            try:
                resultados.append(sessions.ler_metadados(self.t))
            except Exception as e:  # noqa: BLE001
                erros.append(e)
            finally:
                sessions.fechar_cache_persistente()

        with mock.patch.object(sessions, "_aplicar_linha", wraps=sessions._aplicar_linha) as espiao:
            threads = [threading.Thread(target=ler) for _ in range(6)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()
            self.assertEqual(erros, [])
            self.assertEqual(espiao.call_count, 400, "as outras threads esperam e usam o cache")
        self.assertTrue(all(r == _ler_metadados_v1(self.t) for r in resultados))


class EspelhoIncrementalTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.t = self.tmp / "orig.jsonl"
        self.e = self.tmp / "esp" / "orig.jsonl"

    def test_crescendo_mesmo_sha_da_copia_completa(self):
        dados = b"".join(gerar_linhas(500))
        rnd = random.Random(11)
        cortes = sorted({rnd.randint(1, len(dados) - 1) for _ in range(40)} | {len(dados)})
        self.t.write_bytes(b"")
        anterior, base, modos = 0, None, []
        completo = self.tmp / "completo.jsonl"
        for corte in cortes:
            with open(self.t, "ab") as fh:
                fh.write(dados[anterior:corte])
            anterior = corte
            res = sessions.espelhar(self.t, self.e, base=base)
            modos.append(res["modo"])
            completo.write_bytes(self.t.read_bytes())  # cópia completa de referência
            self.assertEqual(sha(self.e), sha(completo))
            self.assertEqual(sha(self.e), hashlib.sha256(dados[:corte]).hexdigest())
            self.assertEqual(res["bytes"], corte)
            self.assertEqual(res["linhas"], dados[:corte].count(b"\n"))
            base = (res["bytes"], res["linhas"]) if len(modos) % 2 else None  # com e sem base
        self.assertEqual(modos[0], "completo")
        self.assertTrue(all(m == "incremental" for m in modos[1:]))
        self.assertEqual(sessions.espelhar(self.t, self.e)["modo"], "igual")

    def test_reescrito_ou_truncado_faz_copia_completa(self):
        self.t.write_bytes(b"".join(gerar_linhas(100)))
        sessions.espelhar(self.t, self.e)
        self.t.write_bytes(b"".join(gerar_linhas(150, semente=42)))  # maior, outro conteúdo
        res = sessions.espelhar(self.t, self.e, base=(10, 999))
        self.assertEqual(res["modo"], "completo")
        self.assertEqual(sha(self.e), sha(self.t))
        self.assertEqual(res["linhas"], self.t.read_bytes().count(b"\n"))
        self.t.write_bytes(self.t.read_bytes()[:500])  # encolheu
        res = sessions.espelhar(self.t, self.e)
        self.assertEqual((res["modo"], sha(self.e)), ("completo", sha(self.t)))
        self.assertFalse(self.e.with_suffix(".jsonl.tmp").exists())

    def test_assinatura_antiga(self):
        self.t.write_bytes(b"".join(gerar_linhas(20)))
        sessions.espelhar(self.t, self.e)  # sem base, retorno ignorado (uso dos outros lotes)
        self.assertEqual(self.e.read_bytes(), self.t.read_bytes())
        self.assertEqual(sessions.digest(self.e)[0], sha(self.t))
