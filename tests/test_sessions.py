from __future__ import annotations

import json
from pathlib import Path

from tests.base import TesteIsolado, so_windows

from co import sessions


def escrever_transcript(path: Path, prompts: list[str], titulo: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    linhas: list[dict] = [{"type": "user", "isMeta": True, "message": {"content": "<command-name>/x</command-name>"}}]
    for i, p in enumerate(prompts):
        linhas.append({"type": "user", "timestamp": f"2026-09-29T10:0{i}:00Z", "message": {"role": "user", "content": p}})
        linhas.append(
            {"type": "assistant", "timestamp": f"2026-09-29T10:0{i}:30Z", "message": {"content": [{"type": "text", "text": "ok"}]}}
        )
    linhas.append({"type": "user", "message": {"content": [{"type": "tool_result", "content": "..."}]}})
    if titulo:
        linhas.append({"type": "custom-title", "customTitle": titulo})
    path.write_text("\n".join(json.dumps(x) for x in linhas) + "\n", encoding="utf-8")


class SessionsTests(TesteIsolado):
    @so_windows("caminho com letra de unidade")
    def test_slug(self):
        self.assertEqual(sessions.slug_da_pasta(r"C:\Users\x\Meu.Hub.Ia"), "C--Users-x-Meu-Hub-Ia")

    def test_metadados(self):
        t = self.tmp / "t.jsonl"
        escrever_transcript(t, ["<system-reminder>x</system-reminder>", "primeiro   pedido\nlinha 2", "segundo"])
        meta = sessions.ler_metadados(t)
        self.assertEqual(meta["primeiro_prompt"], "primeiro pedido linha 2")
        self.assertEqual(meta["ultimo_prompt"], "segundo")
        self.assertEqual(meta["n_prompts"], 2)
        self.assertEqual(meta["inicio"], "2026-09-29T10:00:00Z")

    def test_titulo_custom_vence(self):
        t = self.tmp / "t.jsonl"
        escrever_transcript(t, ["a"], titulo="Meu título")
        self.assertEqual(sessions.ler_metadados(t)["titulo_custom"], "Meu título")

    def test_resumir_corta(self):
        self.assertEqual(len(sessions.resumir("x" * 200, 80)), 80)
        self.assertTrue(sessions.resumir("x" * 200, 80).endswith("…"))

    def test_externas_ignora_conhecidas_e_vazias(self):
        base = sessions.dir_projeto(str(self.pasta_hub))
        escrever_transcript(base / "s1.jsonl", ["oi"])
        escrever_transcript(base / "s2.jsonl", ["tchau"])
        escrever_transcript(base / "vazia.jsonl", [])
        externas = sessions.sessoes_externas(str(self.pasta_hub), {"s1"})
        self.assertEqual([s["session_id"] for s in externas], ["s2"])
        self.assertEqual(externas[0]["origem"], "externa")

    def test_espelho_e_restauracao(self):
        original = sessions.transcript_esperado(str(self.pasta_hub), "sid")
        escrever_transcript(original, ["oi"])
        espelho = sessions.caminho_espelho("Hub X", "sid")
        sessions.espelhar(original, espelho)
        self.assertEqual(espelho.read_bytes(), original.read_bytes())
        self.assertFalse(sessions.restaurar_se_preciso(str(self.pasta_hub), "sid", str(espelho)))
        original.unlink()
        self.assertTrue(sessions.restaurar_se_preciso(str(self.pasta_hub), "sid", str(espelho)))
        self.assertTrue(original.exists())
