"""Campos próprios da faturação certificada (after_migrate). Só onde o ERPNext está instalado."""
import frappe

from orbit.faturacao.base import OPCOES_MOTIVO

# 02-12-2026 (auditoria #3/#4): o motivo de isenção também no orçamento, na encomenda e na guia (o ERPNext passa-o de
# um documento para o seguinte por ter o mesmo nome) e no modelo de imposto (escolher o modelo preenche-o)
MOTIVO = {"fieldname": "orbit_motivo_isencao", "fieldtype": "Select", "label": "Motivo de isenção de IVA",
          "options": "\n" + "\n".join(OPCOES_MOTIVO), "insert_after": "taxes_and_charges",
          "description": "Obrigatório nas linhas sem IVA quando a fatura é emitida num programa certificado."}

CAMPOS = {
    "Customer": [
        {"fieldname": "orbit_fat_ids", "fieldtype": "Code", "label": "Ids nos programas de faturação",
         "options": "JSON", "read_only": 1, "hidden": 1, "no_copy": 1, "insert_after": "tax_id"},
    ],
    "Item": [
        {"fieldname": "orbit_fat_ids", "fieldtype": "Code", "label": "Ids nos programas de faturação",
         "options": "JSON", "read_only": 1, "hidden": 1, "no_copy": 1, "insert_after": "item_code"},
        # 22-12-2026 (Vítor): ecovalor REEE por artigo — imposto da linha, como a «ecotaxa» do Moloni (orbit/faturacao/ecovalor.py)
        {"fieldname": "orbit_ecovalor", "fieldtype": "Currency", "label": "Ecovalor REEE (€ por unidade, sem IVA)",
         "insert_after": "taxes", "non_negative": 1,
         "description": "Equipamentos elétricos e eletrónicos: o valor da tabela da entidade gestora para o escalão do "
                        "artigo. Entra em cada documento como imposto da linha, com IVA por cima."},
    ],
    "Sales Invoice": [
        MOTIVO,
        {"fieldname": "orbit_motivo_nc", "fieldtype": "Small Text", "label": "Motivo da nota de crédito",
         "depends_on": "is_return", "insert_after": "orbit_motivo_isencao"},
        {"fieldname": "orbit_documento_certificado", "fieldtype": "Link", "options": "Documento Certificado",
         "label": "Documento certificado", "read_only": 1, "no_copy": 1, "allow_on_submit": 1,
         "insert_after": "orbit_motivo_nc"},
        {"fieldname": "orbit_numero_certificado", "fieldtype": "Data", "label": "N.º no programa certificado",
         "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "in_list_view": 1,
         "insert_after": "orbit_documento_certificado"},
        {"fieldname": "orbit_atcud", "fieldtype": "Data", "label": "ATCUD", "read_only": 1, "no_copy": 1,
         "allow_on_submit": 1, "insert_after": "orbit_numero_certificado"},   # 21-12-2026 (L5)
    ],
    "Quotation": [MOTIVO],
    "Sales Order": [MOTIVO],
    "Delivery Note": [MOTIVO],
    "Sales Taxes and Charges Template": [
        {**MOTIVO, "insert_after": "tax_category",
         "description": "Os documentos com este modelo ficam com este motivo (linhas a 0 %)."},
    ],
    "Payment Entry": [
        {"fieldname": "orbit_documento_certificado", "fieldtype": "Link", "options": "Documento Certificado",
         "label": "Recibo certificado", "read_only": 1, "no_copy": 1, "allow_on_submit": 1,
         "insert_after": "reference_date"},
    ],
}


def garantir():
    if not frappe.db.exists("DocType", "Sales Invoice"):
        return   # tenant sem ERPNext
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    for dt, campos in CAMPOS.items():
        for c in campos:
            nome = frappe.db.get_value("Custom Field", {"dt": dt, "fieldname": c["fieldname"]})
            if not nome:
                create_custom_field(dt, {**c, "module": "Orbit"})
            elif c.get("fieldtype") == "Select" and frappe.db.get_value("Custom Field", nome, "options") != c["options"]:
                frappe.db.set_value("Custom Field", nome, "options", c["options"])   # tabela da AT actualizada
                frappe.clear_cache(doctype=dt)
