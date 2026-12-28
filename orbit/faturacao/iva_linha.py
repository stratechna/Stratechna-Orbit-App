"""IVA escolhido linha a linha nos documentos de venda (23-12-2026, pedido do Vítor).

Como no Moloni: cada linha mostra a taxa de IVA e pode mudá-la pontualmente; a 0 % pede o motivo de isenção.

- A taxa da linha é um modelo de IVA por artigo (Item Tax Template) «IVA venda 23 % / 13 % / 6 % / isento», criado
  em cada empresa sobre as contas de IVA dos modelos de venda dela (as mesmas que o modelo «IVA 0 % — margem M13»).
  Sem modelo na linha vale o IVA do documento («Portugal Tax»), como até aqui.
- O motivo da linha é o campo `orbit_motivo_isencao` das linhas (orçamento, encomenda, guia, fatura); a emissão
  lê-o primeiro (`isencao_artigo.motivo_da_linha`), depois o do modelo do artigo, depois o do documento.
"""
import frappe
from frappe.utils import cint

from orbit.faturacao.base import MOTIVOS_ISENCAO, OPCOES_MOTIVO, codigo_motivo
from orbit.faturacao.isencao_artigo import ITT, contas_iva

LINHAS = ("Quotation Item", "Sales Order Item", "Delivery Note Item", "Sales Invoice Item")
TAXAS = (23, 13, 6, 0)


def titulo(t) -> str:
    return f"IVA venda {t} %" if t else "IVA venda isento"


def garantir():
    """after_migrate: o motivo nas linhas e os modelos de IVA de venda em cada empresa."""
    if not frappe.db.exists("DocType", "Sales Invoice"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    for dt in LINHAS:
        if not frappe.db.get_value("Custom Field", {"dt": dt, "fieldname": "orbit_motivo_isencao"}):
            create_custom_field(dt, {"fieldname": "orbit_motivo_isencao", "fieldtype": "Select", "module": "Orbit",
                                     "label": "Motivo de isenção de IVA", "insert_after": "item_tax_template",
                                     "options": "\n" + "\n".join(OPCOES_MOTIVO),
                                     "description": "Só nas linhas sem IVA; vai para o programa certificado."})
            frappe.clear_cache(doctype=dt)
        pai = dt[:-5]   # 28-12-2026: o modelo isento que pôs as linhas a 0 % (emissao._linhas_seguem_o_modelo)
        if not frappe.db.get_value("Custom Field", {"dt": pai, "fieldname": "orbit_iva_isento_por"}):
            create_custom_field(pai, {"fieldname": "orbit_iva_isento_por", "fieldtype": "Data", "module": "Orbit",
                                      "label": "IVA isento pelo modelo", "insert_after": "taxes_and_charges",
                                      "hidden": 1, "print_hide": 1, "read_only": 1})
            frappe.clear_cache(doctype=pai)
    for empresa in frappe.get_all("Company", pluck="name"):
        for t in TAXAS:
            garantir_modelo(empresa, t)


def garantir_modelo(empresa, t):
    nome = frappe.db.get_value(ITT, {"company": empresa, "title": titulo(t)})
    if nome:
        return nome
    contas = contas_iva(empresa)
    if not contas:
        return None
    doc = frappe.new_doc(ITT)
    doc.title, doc.company = titulo(t), empresa
    for c in contas:
        doc.append("taxes", {"tax_type": c, "tax_rate": t})
    doc.flags.ignore_permissions = True
    doc.insert()
    return doc.name


@frappe.whitelist()
def opcoes(empresa: str = None, compra: int = 0):
    """As taxas que a linha pode escolher nesta empresa e a lista dos motivos de isenção.
    compra=1 (L4, 26-12-2026): os modelos «IVA compras …» dos documentos de fornecedor (orbit/compras/preparar.py)."""
    empresa = empresa or frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
    modelos = []
    if cint(compra):
        if empresa and frappe.db.exists("DocType", ITT):
            for t in TAXAS:
                n = frappe.db.get_value(ITT, {"company": empresa, "title": f"IVA compras {t} %" if t else "IVA compras isento", "disabled": 0})
                if n:
                    modelos.append({"modelo": n, "taxa": t, "rotulo": f"{t} %" if t else "Isento (0 %)", "motivo": ""})
        return {"modelos": modelos, "motivos": [{"codigo": c, "texto": t} for c, t in MOTIVOS_ISENCAO.items()]}
    if empresa and frappe.db.exists("DocType", ITT):
        for t in TAXAS:
            n = garantir_modelo(empresa, t)
            if n:
                modelos.append({"modelo": n, "taxa": t, "rotulo": f"{t} %" if t else "Isento (0 %)", "motivo": ""})
        tem = frappe.get_meta(ITT).has_field("orbit_motivo_isencao")
        if tem:   # modelos com motivo próprio (ex.: «IVA 0 % — margem M13»)
            for m in frappe.get_all(ITT, filters={"company": empresa, "orbit_motivo_isencao": ["is", "set"], "disabled": 0},
                                    fields=["name", "title", "orbit_motivo_isencao"]):
                modelos.append({"modelo": m.name, "taxa": 0, "rotulo": "0 % · " + codigo_motivo(m.orbit_motivo_isencao),
                                "motivo": codigo_motivo(m.orbit_motivo_isencao)})
    return {"modelos": modelos, "motivos": [{"codigo": c, "texto": t} for c, t in MOTIVOS_ISENCAO.items()]}
