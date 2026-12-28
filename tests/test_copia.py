"""Cópia das conversas (Preferências): desligada por padrão, sem perder a Linha do tempo."""

from __future__ import annotations

from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import config, sessions


class CopiaTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.t = sessions.transcript_esperado(str(self.pasta_hub), "s1")
        self.itens = [u("um"), a("ok")]
        escrever_jsonl(self.t, self.itens)
        self.hook("a1", "SessionStart", "s1", source="startup", transcript_path=str(self.t))

    def turno(self, texto: str | None = None, tipo: str = "Stop") -> None:
        if texto:
            self.itens += [u(texto), a("ok")]
            escrever_jsonl(self.t, self.itens)
        self.hook("a1", tipo, "s1", transcript_path=str(self.t))

    def ligar(self, ligada: bool) -> None:
        self.assertEqual(self.cli.put("/api/preferencias/copia", json={"ligada": ligada}).json(), {"ligada": ligada})

    def copias(self) -> list[bytes]:
        return [p.read_bytes() for p in config.espelhos_dir().rglob("*.jsonl")]

    def conferir_ultimo_ponto(self, quantos: int) -> None:
        cks, dados = self.store.checkpoints("s1"), self.t.read_bytes()
        self.assertEqual(len(cks), quantos)
        self.assertEqual((cks[-1]["linhas"], cks[-1]["bytes"]), (dados.count(b"\n"), len(dados)))

    def test_desligada_por_padrao_e_a_linha_do_tempo_continua(self):
        self.assertEqual(self.cli.get("/api/preferencias/copia").json(), {"ligada": False})
        self.turno()
        self.turno()  # nada mudou: sem ponto novo
        self.conferir_ultimo_ponto(1)
        self.turno("dois")
        self.conferir_ultimo_ponto(2)
        self.turno(tipo="SessionEnd")
        self.assertEqual((self.copias(), self.store.sessao("s1")["espelho_path"]), ([], None))
        pontos = self.cli.get("/api/sessoes/s1/checkpoints").json()
        self.assertEqual([p["turno_conversa"] for p in pontos], [1, 2])
        self.assertTrue(self.store.sessao_teve_conversa("s1"))

    def test_arquivo_reescrito_conta_do_zero(self):
        self.turno("dois")
        self.itens = [u("x")]
        self.turno("y")  # menor que antes
        self.conferir_ultimo_ponto(2)
        self.t.write_bytes(b"{}\n" * 3 + b'{"a": "' + b"z" * 5000 + b'"}\n')  # maior, e o ponto antigo cai no meio de uma linha
        self.turno()
        self.conferir_ultimo_ponto(3)

    def test_ligar_copia_e_religar_alcanca_o_que_ficou_para_tras(self):
        self.turno()
        self.ligar(True)
        self.turno()  # mesmo sem mudança desde o último ponto
        self.assertEqual(self.copias(), [self.t.read_bytes()])
        antiga = self.t.read_bytes()
        self.ligar(False)
        self.turno("dois")
        self.assertEqual(self.copias(), [antiga], "desligar não apaga nem atualiza")
        self.ligar(True)
        self.turno()
        self.assertEqual(self.copias(), [self.t.read_bytes()])
        self.conferir_ultimo_ponto(2)

    def test_copia_que_ja_existia_ainda_devolve_a_conversa(self):
        self.ligar(True)
        self.turno()
        self.ligar(False)
        self.t.unlink()
        self.assertEqual(self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "resume", "session_id": "s1"}).status_code, 200)
        self.assertTrue(self.t.is_file())
