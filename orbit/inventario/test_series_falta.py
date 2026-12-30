import unittest

from orbit.inventario import series_falta as S


def _l(**k):
    return {"item_code": "N1", "item_name": "Forno", "qty": 2, **k}


class TestSeriesFalta(unittest.TestCase):
    def test_pede_um_por_unidade(self):
        self.assertEqual(S.em_falta([_l(serial_no="A1")], {"N1"}, True), [("Forno", 1, 2)])
        self.assertEqual(S.em_falta([_l(serial_no="A1\nA2")], {"N1"}, True), [])
        self.assertEqual(S.em_falta([_l(serial_no="A1, A1")], {"N1"}, True), [("Forno", 1, 2)])

    def test_nao_pede_a_quem_nao_tem(self):
        self.assertEqual(S.em_falta([_l()], set(), True), [])

    def test_fatura_de_guia_nao_repete(self):
        self.assertEqual(S.em_falta([_l(dn_detail="x")], {"N1"}, True), [])
        self.assertEqual(len(S.em_falta([_l(dn_detail="x")], {"N1"}, False)), 1)

    def test_provisorio(self):
        self.assertTrue(S.provisorio("SEM-NS-N000344-1"))
        self.assertFalse(S.provisorio("00L2311451"))
