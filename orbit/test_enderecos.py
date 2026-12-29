"""Endereços do Orbit (orbit/enderecos.py, 29-12-2026): o antigo cai no ecrã novo, o que é para ficar fica, e num Orbit sem
a interface nova nada muda. Corre com `bench run-tests --module orbit.test_enderecos`."""
import re
import unittest
from unittest.mock import patch

from orbit import enderecos as E

_TIPOS_REAL = E._tipos
TIPOS = {"hd-ticket": "HD Ticket", "crm-lead": "CRM Lead", "contact": "Contact", "todo": "ToDo", "event": "Event",
         "sales-invoice": "Sales Invoice", "item": "Item", "campanha-de-marketing": "Campanha de Marketing",
         "hd-customer": "HD Customer"}
MODULOS = {"Sales Invoice": "gestao", "Item": "operacoes", "HD Customer": "desk", "FCRM Note": "crm", "CRM Call Log": "crm"}

NOVOS = {
    # Desk — o caso do ticket #0205
    "/helpdesk/tickets/0205": "/orbit?app=desk#/ticket/0205",
    "/helpdesk/tickets": "/orbit?app=desk#/tickets",
    "/helpdesk/tickets/view/list": "/orbit?app=desk#/tickets",
    "/helpdesk": "/orbit?app=desk#/tickets",
    "/helpdesk/home": "/orbit?app=desk#/tickets",
    "/helpdesk/tickets/new": "/orbit?app=desk#/tickets/novo",
    "/helpdesk/tickets/new/Default": "/orbit?app=desk#/tickets/novo",
    "/helpdesk/customers/Empresa%20X": "/orbit?app=desk#/erp/HD%20Customer/Empresa%20X",
    "/helpdesk/contacts/Ana": "/orbit?app=crm#/contacto/Ana",
    "/helpdesk/kb": "/orbit?app=desk#/desk-kb",
    "/helpdesk/dashboard": "/orbit?app=desk#/desk-painel",
    # CRM
    "/crm": "/orbit?app=crm#/inicio",
    "/crm/leads/CRM-LEAD-2026-00001": "/orbit?app=crm#/lead/CRM-LEAD-2026-00001",
    "/crm/deals/CRM-DEAL-1": "/orbit?app=crm#/negocio/CRM-DEAL-1",
    "/crm/deals/view/list": "/orbit?app=crm#/negocios",
    "/crm/contacts/Jo%C3%A3o%20A": "/orbit?app=crm#/contacto/Jo%C3%A3o%20A",
    "/crm/organizations/A%2FB": "/orbit?app=crm#/empresa/A%2FB",
    "/crm/notes": "/orbit?app=crm#/erp/FCRM%20Note",
    "/crm/tasks/view/list": "/orbit?app=crm#/tarefas",
    # Secretária
    "/app/hd-ticket/12": "/orbit?app=desk#/ticket/12",
    "/desk/crm-lead/CRM-LEAD-1": "/orbit?app=crm#/lead/CRM-LEAD-1",
    "/desk/sales-invoice/FT 2026/7": "/orbit?app=gestao#/erp/Sales%20Invoice/FT%202026%2F7",
    "/app/item": "/orbit?app=operacoes#/erp/Item",
    "/app/item/view/list": "/orbit?app=operacoes#/erp/Item",
    "/app/item/new": "/orbit?app=operacoes#/erp/Item/novo",
    "/app/item/new-item-abc": "/orbit?app=operacoes#/erp/Item/novo",
    "/app/todo": "/orbit?app=crm#/tarefas",
    "/app/event/new": "/orbit?app=crm#/calendario/nova",
    "/app/campanha-de-marketing": "/orbit?app=marketing",
}
FICAM = ["/helpdesk/my-tickets", "/helpdesk/my-tickets/0205", "/helpdesk/kb-public/articles/1", "/app", "/desk", "/desk/user/a@b.pt",
         "/desk/customize-form", "/desk/item/view/report", "/desk/print/Item/X", "/desk/crm", "/orbit", "/wiki", "/"]


class TestEnderecos(unittest.TestCase):
    def setUp(self):
        self.ligada = True
        for alvo, valor in (("ligada", lambda: self.ligada), ("_tipos", lambda: TIPOS), ("base", lambda: "https://x.pt"),
                            ("_app", lambda dt: E.ECRAS[dt][0] if dt in E.ECRAS else MODULOS.get(dt))):
            p = patch.object(E, alvo, valor)
            p.start()
            self.addCleanup(p.stop)

    def test_antigo_cai_no_novo(self):
        for antigo, novo in NOVOS.items():
            self.assertEqual(E.traduzir(antigo), novo, antigo)

    def test_o_que_fica(self):
        for c in FICAM:
            self.assertIsNone(E.traduzir(c), c)
        self.assertIsNone(E.traduzir("/app/item/new", {"item_name": "x"}))   # campos preenchidos no endereço

    def test_formularios_preenchidos(self):
        self.assertEqual(E.traduzir("/desk/hd-ticket/new", {"subject": "A & B", "raised_by": "a@b.pt", "x": "1"}),
                         "/orbit?app=desk#/tickets/novo?subject=A%20%26%20B&raised_by=a%40b.pt")
        self.assertEqual(E.traduzir("/desk/todo/new", {"description": "<p>x</p>"}),
                         "/orbit?app=crm#/tarefas/novo?description=%3Cp%3Ex%3C%2Fp%3E")

    def test_sem_interface_nova(self):
        self.ligada = False
        self.assertEqual(E.para("HD Ticket", "0205", True), "https://x.pt/helpdesk/tickets/0205")
        self.assertEqual(E.para("CRM Deal", "D1"), "/crm/deals/D1")
        self.assertEqual(E.para("Sales Invoice", "FT 1"), "/app/sales-invoice/FT%201")
        self.assertEqual(E.novo_ticket(True), "https://x.pt/desk/hd-ticket/new")

    def test_tipos_lidos_da_base(self):
        """Sem dublês: a lista de documentos vem da base e da cache, e deixa de fora tabelas, definições e sistema."""
        import frappe
        if not getattr(frappe.local, "db", None):
            self.skipTest("sem site")
        frappe.cache.delete_value("orbit_enderecos_tipos")
        for _ in range(2):   # a 1.ª lê a base, a 2.ª a cache
            t = _TIPOS_REAL()
            self.assertEqual((t.get("contact"), t.get("todo"), t.get("crm-lead")), ("Contact", "ToDo", "CRM Lead"))
            for fora in ("user", "doctype", "customize-form", "crm-settings"):
                self.assertNotIn(fora, t)

    def test_whatsapp_le_as_duas_formas(self):
        from orbit import whatsapp as W
        for dt, n in (("CRM Lead", "CRM-LEAD-2026-00001"), ("CRM Deal", "CRM-DEAL-1"), ("Contact", "Ana")):
            for ligada in (True, False):
                self.ligada = ligada
                texto = f"[Abrir a ficha]({E.para(dt, n, True)})"
                self.assertEqual([(W._DT_URL[a], b) for a, b in W._RE_FICHA.findall(texto)], [(dt, n)], texto)

    def test_ninguem_escreve_enderecos_antigos_a_mao(self):
        """Uma ligação nova a um ecrã antigo, escrita à mão no código, volta a abrir o ecrã antigo."""
        import os
        raiz = os.path.dirname(__file__)
        livres = {"enderecos.py", "test_enderecos.py", "marca.py", "barra.py", "entrada_unica.py", "test_marketing.py"}
        padrao = re.compile(r"""f?["'][^"'\n]*/(?:crm/(?:leads|deals|contacts|organizations)|helpdesk/tickets|app/[a-z-]+)/\{""")
        maus = []
        for pasta, _s, fs in os.walk(raiz):
            for f in fs:
                if f.endswith(".py") and f not in livres:
                    for i, linha in enumerate(open(os.path.join(pasta, f), encoding="utf-8"), 1):
                        if padrao.search(linha) and '"classico"' not in linha and not linha.lstrip().startswith("#"):
                            maus.append(f"{f}:{i} {linha.strip()[:90]}")
        self.assertEqual(maus, [])
