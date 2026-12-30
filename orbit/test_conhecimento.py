import unittest
from types import SimpleNamespace as N

from orbit.interface import conhecimento as C


class TestConhecimento(unittest.TestCase):
    def _publica(self, **k):
        p = N(**{"published": 1, "allow_guest": 1, "route": "vela/pagar", "tags": "", **k})
        p.get = lambda c: p.tags
        return C._publica(p)

    def test_so_paginas_publicas(self):
        self.assertTrue(self._publica())
        self.assertFalse(self._publica(allow_guest=0))
        self.assertFalse(self._publica(published=0))
        self.assertFalse(self._publica(tags=",Interno"))
        self.assertFalse(self._publica(route="vela/bem-vindo"))

    def test_nota_nunca_publicada(self):
        for antes, depois in (("Published", "Draft"), ("Archived", "Archived"), ("Draft", "Draft")):
            d = N(status=antes)
            C.nunca_publicar(d)
            self.assertEqual(d.status, depois)

    def test_titulo_sem_emoji(self):
        self.assertEqual(C._titulo("❓ Como pago"), "Como pago")
        self.assertEqual(C._titulo("«Área» do cliente"), "«Área» do cliente")
