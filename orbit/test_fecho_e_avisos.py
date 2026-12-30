import unittest

import frappe

from orbit import avisos_apagar, hooks, todos_fecho


class TestFechoEAvisos(unittest.TestCase):
    def test_regra_do_desk_com_condicao_de_fecho(self):
        for tipo, antes, depois in (("HD Ticket", "", todos_fecho.FECHO_TICKET), ("HD Ticket", None, todos_fecho.FECHO_TICKET),
                                    ("HD Ticket", "status == 'X'", "status == 'X'"), ("CRM Lead", "", "")):
            d = frappe._dict(document_type=tipo, close_condition=antes)
            todos_fecho.regra_antes(d)
            self.assertEqual(d.close_condition, depois)

    def test_ganchos_ligados(self):
        self.assertIn("orbit.avisos_apagar.ao_apagar", hooks.doc_events["CRM Lead"]["on_trash"])
        self.assertIn("orbit.emails_crm.lead_apagada", hooks.doc_events["CRM Lead"]["on_trash"])
        self.assertIn("orbit.todos_fecho.garantir", hooks.after_migrate)

    def test_lead_com_aviso_apaga_se(self):
        lead = frappe.get_doc({"doctype": "CRM Lead", "first_name": "Ensaio Aviso", "email": "aviso@exemplo.pt"}).insert(ignore_permissions=True)
        frappe.get_doc({"doctype": "CRM Notification", "type": "Assignment", "to_user": "Administrator", "from_user": "Administrator",
                        "reference_doctype": "CRM Lead", "reference_name": lead.name, "notification_type_doctype": "CRM Lead",
                        "notification_type_doc": lead.name}).insert(ignore_permissions=True)
        frappe.delete_doc("CRM Lead", lead.name)
        self.assertFalse(frappe.db.exists("CRM Lead", lead.name))
        self.assertFalse(frappe.db.exists("CRM Notification", {"reference_name": lead.name}))
