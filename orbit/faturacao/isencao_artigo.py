"""IVA por artigo com motivo de isenção (04-12-2026, pedido do Vítor).

Uma proposta da JFusados pode juntar usados comprados sem IVA (regime da margem de lucro, M13: vendem-se sem IVA
discriminado) e artigos com IVA a 23 %. O modelo de IVA do documento («Portugal Tax») fica para os que levam IVA e os
usados levam, no próprio artigo, um modelo de IVA por artigo a 0 % que guarda o motivo:

- `Item Tax Template.orbit_motivo_isencao` (campo próprio);
- «IVA 0 % — margem M13» criado em cada empresa, a 0 % nas contas de IVA dos modelos de venda dessa empresa;
- a fatura e a guia mandam ao programa certificado o motivo da linha (o do modelo do artigo) e só na falta dele o do
  documento ou o da ligação; a proposta escreve «regime da margem» nessas linhas e a nota no fim.
"""
import frappe

from orbit.faturacao.base import MOTIVOS_ISENCAO, codigo_motivo, opcao_motivo

ITT = "Item Tax Template"
# 23-12-2026 (Vítor): só as quatro taxas (isento, 6, 13, 23 %) por empresa; o motivo vai na linha ou no ARTIGO
# (`Item.orbit_motivo_isencao`), nunca num modelo próprio. O «IVA 0 % — margem M13» deixa de se criar e os que
# existem ficam desactivados (orbit/faturacao/iva_omissao.py passa os artigos para «IVA venda isento» + M13).
MODELOS = {}


def garantir():
    """after_migrate: o campo no modelo de IVA por artigo e o modelo «IVA 0 % — margem M13» em cada empresa."""
    if not frappe.db.exists("DocType", "Sales Invoice"):
        return
    from orbit.faturacao.instalar import MOTIVO
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    if not frappe.db.get_value("Custom Field", {"dt": ITT, "fieldname": "orbit_motivo_isencao"}):
        create_custom_field(ITT, {**MOTIVO, "insert_after": "company", "module": "Orbit",
                                  "description": "As linhas com este modelo saem sem IVA com este motivo (ex.: bens em "
                                                 "segunda mão no regime da margem, M13)."})
        frappe.clear_cache(doctype=ITT)
    if frappe.db.exists("DocType", "Item") and not frappe.db.get_value("Custom Field", {"dt": "Item", "fieldname": "orbit_motivo_isencao"}):
        create_custom_field("Item", {**MOTIVO, "insert_after": "taxes", "module": "Orbit",
                                     "description": "Só nos artigos sem IVA (ex.: bens em segunda mão — M13); vai para as "
                                                    "linhas e para o programa certificado."})
        frappe.clear_cache(doctype="Item")
    for empresa in frappe.get_all("Company", pluck="name"):
        for codigo, titulo in MODELOS.items():
            garantir_modelo(empresa, codigo, titulo)


def contas_iva(empresa) -> list[str]:
    """As contas de IVA dos modelos de venda da empresa (as linhas sobre o total líquido com taxa)."""
    modelos = frappe.get_all("Sales Taxes and Charges Template", filters={"company": empresa}, pluck="name")
    if not modelos:
        return []
    return sorted(set(frappe.get_all("Sales Taxes and Charges",
                                     filters={"parenttype": "Sales Taxes and Charges Template", "parent": ["in", modelos],
                                              "charge_type": "On Net Total", "rate": [">", 0]},
                                     pluck="account_head")))


def garantir_modelo(empresa, codigo, titulo):
    contas = contas_iva(empresa)
    if not contas:
        return None
    nome = frappe.db.get_value(ITT, {"company": empresa, "title": titulo})
    doc = frappe.get_doc(ITT, nome) if nome else frappe.new_doc(ITT)
    mudou = not nome
    if not nome:
        doc.title, doc.company = titulo, empresa
    ja = {t.tax_type for t in doc.get("taxes") or []}
    for c in contas:
        if c not in ja:
            doc.append("taxes", {"tax_type": c, "tax_rate": 0})
            mudou = True
    if codigo_motivo(doc.get("orbit_motivo_isencao")) != codigo:
        doc.orbit_motivo_isencao = opcao_motivo(codigo)
        mudou = True
    if mudou:
        doc.flags.ignore_permissions = True
        doc.save()
    return doc.name


def motivo_da_linha(linha) -> str:
    """O código do motivo da linha: o escolhido na própria linha (23-12-2026), senão o do modelo de IVA do artigo
    («M13»), ou «»."""
    proprio = codigo_motivo(linha.get("orbit_motivo_isencao"))
    if proprio:
        return proprio
    # 23-12-2026: o motivo da ficha do artigo (ex.: usados M13, deslocações M07)
    if linha.get("item_code") and frappe.get_meta("Item").has_field("orbit_motivo_isencao"):
        do_artigo = codigo_motivo(frappe.db.get_value("Item", linha.get("item_code"), "orbit_motivo_isencao"))
        if do_artigo:
            return do_artigo
    modelo = linha.get("item_tax_template")
    if not modelo or not frappe.get_meta(ITT).has_field("orbit_motivo_isencao"):
        return ""
    return codigo_motivo(frappe.db.get_value(ITT, modelo, "orbit_motivo_isencao"))


def texto_motivo(codigo) -> str:
    return MOTIVOS_ISENCAO.get(codigo, "")
