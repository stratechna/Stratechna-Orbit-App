import json
import unittest

from orbit.inventario import catalogo as C

SUSPEITO = {("HR", "pa_peso", "30 kg"), ("HR", "pa_potencia", "9.6 kW"), ("HR", "weight_per_unit", 30.0)}


def _origem(**k):
    return {"name": "CE2", "item_group": "Fogões", "image": "/files/ce2.jpg", "orbit_fabricante": "HR", "weight_per_unit": 30,
            "orbit_largura": 40, "orbit_comprimento": 75, "orbit_altura": 86.5, "orbit_atributos": "pa_peso: 30 kg\npa_potencia: 9.6 kW\npa_gas: Natural",
            "orbit_atributos_locais": "Dimensões (L × P × A): 400 × 750 × 865 mm", **k}


def _artigo(**k):
    return {"name": "N000464", "item_name": "Fogão CE2", "description": "<p>Duas placas.</p>", "orbit_ficha_estado": "Por rever",
            "orbit_descricao_curta": "<p><strong>43.000464</strong></p><p>43.CE2P750E</p><p>Fogão elétrico</p><p>Potência: 2 kW</p><p>Dim: 400x750x880mm</p>", **k}


class TestCatalogo(unittest.TestCase):
    def test_codigo_no_site(self):
        """30-12: o N é só do Orbit; o site recebe fornecedor + número quando o artigo o tem."""
        p = C.ficha(_artigo(name="N000340", orbit_codigo_site="37.000340"), _origem(), False, set(), "")[0]
        self.assertEqual(p["ref"], "37.000340")
        self.assertEqual(C.preparada(_artigo(name="N000340", orbit_codigo_site="37.000340"), False, "")["ref"], "37.000340")
        self.assertEqual(C.ficha(_artigo(name="43.C4F900E"), _origem(), False, set(), "")[0]["ref"], "43.C4F900E")

    def test_sem_codigos_precos_nem_valores_repetidos(self):
        p, rever = C.ficha(_artigo(), _origem(), True, SUSPEITO, "https://x")
        self.assertEqual(p["curta"], ["Fogão elétrico"])
        self.assertEqual((p["largura"], p["profundidade"], p["altura"], p["peso"]), (400, 750, 865, 0))
        self.assertEqual(p["atributos"], {"Gas": "Natural", "Potência": "2 kW"})
        self.assertFalse({"preco", "custo", "fornecedor", "stock"} & set(p))
        self.assertNotIn("43.", json.dumps(p))
        self.assertTrue(any("medidas do artigo" in r for r in rever))
        self.assertFalse(p["aprovada"])

    def test_so_aprovada_publica(self):
        self.assertTrue(C.ficha(_artigo(orbit_ficha_estado="Aprovada"), _origem(), False, set(), "")[0]["aprovada"])

    def test_repetidos(self):
        iguais = [_origem() for _ in range(25)]
        self.assertIn(("HR", "weight_per_unit", 30.0), C.repetidos(iguais))
        self.assertEqual(C.repetidos(iguais[:5]), set())

    def test_medidas_trocadas_nao_sao_diferentes(self):
        a = _artigo(orbit_descricao_curta="<p>Dim: 750x400x865mm</p>")
        self.assertFalse(any("medidas do artigo" in r for r in C.ficha(a, _origem(), False, set(), "")[1]))

    def test_medidas_de_origem_repetidas_usam_as_do_artigo(self):
        o = _origem(orbit_largura=80, orbit_comprimento=23, orbit_altura=47)
        p, _ = C.ficha(_artigo(), o, False, C.repetidos([o] * 9), "")
        self.assertEqual((p["largura"], p["profundidade"], p["altura"]), (400, 750, 880))

    def test_ficha_preparada_usa_so_os_campos_do_site(self):
        a = _artigo(orbit_ficha_descricao="Duas placas.\n\nBase aberta.", orbit_ficha_titulo="Fogão CE2", orbit_ficha_medidas="400 x 750 x 865",
                    orbit_ficha_familia="Confeção > Fogões", orbit_ficha_caracteristicas="Potência: 2 kW\nPeso: 38,5 kg", orbit_ficha_imagem="/files/a.jpg")
        p = C.preparada(a, True, "https://x")
        self.assertEqual((p["familia"], p["largura"], p["peso"], p["atributos"]), (["Confeção", "Fogões"], 400, 38.5, {"Potência": "2 kW"}))
        self.assertEqual(p["descricao"], ["Duas placas.", "Base aberta."])
        self.assertFalse({"preco", "custo", "fornecedor", "stock"} & set(p))

    def test_modelo_e_imagens_em_campos_proprios_e_fornecedor_nunca_sai(self):
        a = _artigo(orbit_ficha_descricao="## Para o balcão\n\nDuas placas.", orbit_ficha_modelo="CE2F750", orbit_ficha_imagem="/files/a.jpg",
                    orbit_ficha_imagens="/files/a.jpg\n/files/b.jpg\nhttps://fora/x.jpg", orbit_ficha_fornecedor="Fornecedor X")
        p = C.preparada(a, False, "https://x")
        self.assertEqual((p["modelo"], p["imagens"]), ("CE2F750", ["https://x/files/b.jpg"]))
        self.assertEqual(p["descricao"][0], "## Para o balcão")
        self.assertNotIn("Fornecedor X", json.dumps(p))
