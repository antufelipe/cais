from __future__ import annotations

import os
from pathlib import Path
from unittest import mock

from tests.base import TesteIsolado
from tests.fakes import TesteApi

from co import anexos, area_transferencia


class AnexosBase(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.base = self.tmp / "anexos"
        os.environ[anexos.ENV_PASTA] = str(self.base)


class NomesEPastaTests(AnexosBase):
    def test_nome_seguro(self):
        self.assertEqual(anexos.nome_seguro("Relatório Final (v2).pdf"), "Relatorio-Final-v2.pdf")
        self.assertEqual(anexos.nome_seguro(r"..\..\Windows\x.txt"), "x.txt")
        self.assertEqual(anexos.nome_seguro("../../etc/passwd"), "passwd")
        self.assertEqual(anexos.nome_seguro(""), "anexo")
        self.assertNotIn(" ", anexos.nome_seguro("a b c.d e"))

    def test_pasta_do_dia_por_hub(self):
        p = anexos.pasta_do_dia("Hub d'Água Exemplo")
        self.assertTrue(p.is_dir())
        self.assertEqual(p.parent.name, "Hub-d-Agua-Exemplo")
        self.assertEqual(p.parent.parent, self.base)

    def test_reserva_quando_a_pasta_nao_pode_ser_criada(self):
        os.environ[anexos.ENV_PASTA] = str(self.tmp / "arquivo-no-caminho" / "anexos")
        (self.tmp / "arquivo-no-caminho").write_text("x")  # um arquivo onde deveria haver pasta
        self.assertEqual(anexos.pasta_base(), Path(os.environ["CO_DATA_DIR"]) / "anexos")

    def test_nunca_sobrescreve(self):
        pasta = anexos.pasta_do_dia("h")
        a = anexos.destino_livre(pasta, "x.txt")
        a.write_text("1")
        b = anexos.destino_livre(pasta, "x.txt")
        self.assertNotEqual(a, b)
        self.assertTrue(b.name.endswith("-2.txt"))

    def test_texto_para_o_prompt(self):
        self.assertEqual(anexos.texto_para_o_prompt([{"caminho": r"C:\a\b.png"}, {"caminho": r"C:\com espaço\c.txt"}]),
                         'C:\\a\\b.png "C:\\com espaço\\c.txt" ')
        self.assertEqual(anexos.texto_para_o_prompt([]), "")


class CopiarTests(AnexosBase):
    def test_copia_arquivo_pasta_vai_original_e_ausente_avisa(self):
        orig = self.tmp / "origem"
        orig.mkdir()
        (orig / "nota fiscal.pdf").write_bytes(b"%PDF-1.4 teste")
        sub = orig / "uma pasta"
        sub.mkdir()
        r = anexos.copiar_arquivos([str(orig / "nota fiscal.pdf"), str(sub), str(orig / "sumiu.txt")], "Hub")
        tipos = [a["tipo"] for a in r["arquivos"]]
        self.assertEqual(tipos, ["arquivo", "pasta"])
        copia = Path(r["arquivos"][0]["caminho"])
        self.assertTrue(copia.is_relative_to(self.base))
        self.assertEqual(copia.read_bytes(), b"%PDF-1.4 teste")
        self.assertTrue(copia.name.endswith("-nota-fiscal.pdf"))
        self.assertEqual(r["arquivos"][1]["caminho"], str(sub), "pasta não é copiada")
        self.assertEqual(len(r["avisos"]), 1)

    def test_arquivo_grande_demais_vai_o_original(self):
        f = self.tmp / "grande.bin"
        f.write_bytes(b"0" * 20)
        with mock.patch.object(anexos, "MAX_BYTES", 10):
            r = anexos.copiar_arquivos([str(f)], "Hub")
        self.assertEqual((r["arquivos"][0]["tipo"], r["arquivos"][0]["caminho"]), ("original", str(f)))
        self.assertTrue(r["avisos"])

    def test_da_area_de_transferencia_arquivos_imagem_ou_nada(self):
        f = self.tmp / "a.txt"
        f.write_text("oi")
        with mock.patch.object(area_transferencia, "ler_arquivos", return_value=[str(f)]):
            self.assertEqual(anexos.da_area_de_transferencia("h")["arquivos"][0]["tipo"], "arquivo")

        def salvar(destino):
            Path(destino).write_bytes(b"\x89PNG")
            return True

        with mock.patch.object(area_transferencia, "ler_arquivos", return_value=None), \
                mock.patch.object(area_transferencia, "salvar_imagem_png", side_effect=salvar):
            r = anexos.da_area_de_transferencia("h")
        self.assertEqual(r["arquivos"][0]["tipo"], "imagem")
        self.assertTrue(r["arquivos"][0]["caminho"].endswith("-imagem.png"))

        with mock.patch.object(area_transferencia, "ler_arquivos", return_value=None), \
                mock.patch.object(area_transferencia, "salvar_imagem_png", return_value=False):
            r = anexos.da_area_de_transferencia("h")
        self.assertEqual(r["arquivos"], [])
        self.assertTrue(r["avisos"])


class RotasAnexosTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        os.environ[anexos.ENV_PASTA] = str(self.tmp / "anexos")
        self.tid = self.abrir()["tid"]

    def test_upload_de_arquivo_solto(self):
        r = self.cli.post(f"/api/terminais/{self.tid}/anexos?nome=Planilha de taxas.xlsx", content=b"PK\x03\x04dados")
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertTrue(d["ok"])
        caminho = Path(d["arquivos"][0]["caminho"])
        self.assertEqual(caminho.read_bytes(), b"PK\x03\x04dados")
        self.assertEqual(caminho.parent.parent.name, "A", "pasta do hub")
        self.assertEqual(d["texto"], f"{caminho} ")
        # "Mostrar na pasta" liberado só para o que o app gravou
        self.assertEqual(self.cli.post("/api/abrir-externo", json={"tipo": "pasta_do_arquivo", "alvo": str(caminho)}).status_code, 200)
        outro = self.tmp / "outro.txt"
        outro.write_text("x")
        self.assertEqual(self.cli.post("/api/abrir-externo", json={"tipo": "pasta_do_arquivo", "alvo": str(outro)}).status_code, 403)

    def test_upload_grande_demais(self):
        with mock.patch.object(anexos, "MAX_BYTES", 4):
            r = self.cli.post(f"/api/terminais/{self.tid}/anexos?nome=x.bin", content=b"123456")
        self.assertEqual(r.status_code, 413)

    def test_area_de_transferencia_com_imagem(self):
        def salvar(destino):
            Path(destino).write_bytes(b"\x89PNG")
            return True

        with mock.patch.object(area_transferencia, "ler_arquivos", return_value=None), \
                mock.patch.object(area_transferencia, "salvar_imagem_png", side_effect=salvar):
            d = self.cli.post(f"/api/terminais/{self.tid}/anexos/area-de-transferencia").json()
        self.assertTrue(d["ok"])
        self.assertTrue(d["texto"].strip().endswith(".png"))

    def test_terminal_inexistente(self):
        self.assertEqual(self.cli.post("/api/terminais/nao-existe/anexos?nome=a", content=b"x").status_code, 404)

    def test_exige_token(self):
        from fastapi.testclient import TestClient
        self.assertEqual(TestClient(self.app).post(f"/api/terminais/{self.tid}/anexos?nome=a", content=b"x").status_code, 401)


class AreaTransferenciaRealTests(TesteIsolado):
    """Só LEEM a área de transferência real (nunca escrevem): valem com qualquer conteúdo."""

    def test_ler_arquivos_nao_quebra(self):
        import sys
        if sys.platform != "win32":
            self.skipTest("só no Windows")
        r = area_transferencia.ler_arquivos()
        self.assertTrue(r is None or (isinstance(r, list) and all(isinstance(c, str) for c in r)))

    def test_salvar_png_roda_o_powershell(self):
        import sys
        if sys.platform != "win32":
            self.skipTest("só no Windows")
        destino = self.tmp / "teste.png"
        ok = area_transferencia.salvar_imagem_png(str(destino))
        if ok:  # havia imagem copiada: tem de ser PNG
            self.assertEqual(destino.read_bytes()[:4], b"\x89PNG")
        else:
            self.assertFalse(destino.exists() and destino.stat().st_size > 0)
