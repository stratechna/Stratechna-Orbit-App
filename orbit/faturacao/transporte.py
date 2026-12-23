"""Entrega e transporte na fatura e na guia, como no Moloni (23-12-2026, pedido do Vítor).

A fatura também pode ser documento de transporte (acompanha a mercadoria): marca-se «Documento de transporte» e
preenche-se o mesmo bloco da guia — início do transporte, expedição, viatura (matrícula), local de carga e local de
descarga. As matrículas usadas ficam gravadas no cliente (`Customer.orbit_matriculas`, uma por linha) para se
escolherem da próxima vez.

Ao programa certificado vão os locais escritos no documento; sem eles, como até aqui, a carga é a morada do armazém
(ou da empresa) e a descarga a morada de entrega (ou a do cliente).
"""
import frappe
from frappe.utils import cstr

EXPEDICAO = ("Viatura própria", "Viatura do cliente", "Transportadora")

_BLOCO = [
    {"fieldname": "orbit_expedicao", "fieldtype": "Select", "label": "Expedição", "options": "\n" + "\n".join(EXPEDICAO)},
    {"fieldname": "orbit_carga_morada", "fieldtype": "Small Text", "label": "Local de carga — morada"},
    {"fieldname": "orbit_carga_cp", "fieldtype": "Data", "label": "Local de carga — código postal"},
    {"fieldname": "orbit_carga_localidade", "fieldtype": "Data", "label": "Local de carga — localidade"},
    {"fieldname": "orbit_carga_pais", "fieldtype": "Link", "options": "Country", "label": "Local de carga — país"},
    {"fieldname": "orbit_descarga_morada", "fieldtype": "Small Text", "label": "Local de descarga — morada"},
    {"fieldname": "orbit_descarga_cp", "fieldtype": "Data", "label": "Local de descarga — código postal"},
    {"fieldname": "orbit_descarga_localidade", "fieldtype": "Data", "label": "Local de descarga — localidade"},
    {"fieldname": "orbit_descarga_pais", "fieldtype": "Link", "options": "Country", "label": "Local de descarga — país"},
]
CAMPOS = {
    "Sales Invoice": [
        {"fieldname": "orbit_transporte_sec", "fieldtype": "Section Break", "label": "Entrega e transporte", "collapsible": 1},
        {"fieldname": "orbit_transporte", "fieldtype": "Check", "label": "Documento de transporte",
         "description": "A fatura acompanha a mercadoria: leva os dados de carga, descarga e viatura."},
        {"fieldname": "orbit_inicio_transporte", "fieldtype": "Datetime", "label": "Início do transporte",
         "depends_on": "orbit_transporte"},
        {"fieldname": "orbit_matricula", "fieldtype": "Data", "label": "Matrícula", "depends_on": "orbit_transporte"},
    ] + [{**c, "depends_on": "orbit_transporte"} for c in _BLOCO],
    "Delivery Note": [{"fieldname": "orbit_transporte_sec", "fieldtype": "Section Break", "label": "Entrega e transporte",
                       "collapsible": 1}] + _BLOCO,
    "Customer": [{"fieldname": "orbit_matriculas", "fieldtype": "Small Text", "label": "Matrículas",
                  "description": "Viaturas usadas nas guias e faturas deste cliente, uma por linha."}],
}
ULTIMO = {"Sales Invoice": "orbit_proforma_id", "Delivery Note": "orbit_documento_certificado", "Customer": "tax_id"}


def garantir():
    if not frappe.db.exists("DocType", "Sales Invoice"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    for dt, campos in CAMPOS.items():
        antes = ULTIMO[dt]
        if not frappe.get_meta(dt).has_field(antes):
            antes = None
        for c in campos:
            if not frappe.db.get_value("Custom Field", {"dt": dt, "fieldname": c["fieldname"]}):
                create_custom_field(dt, {**c, "module": "Orbit", **({"insert_after": antes} if antes else {})})
            antes = c["fieldname"]
        frappe.clear_cache(doctype=dt)


def matricula(m) -> str:
    return cstr(m).strip().upper().replace(" ", "-")


def matricula_do_doc(doc) -> str:
    return matricula(doc.get("vehicle_no") if doc.doctype == "Delivery Note" else doc.get("orbit_matricula"))


def _morada_address(nome) -> dict:
    if not nome or not frappe.db.exists("Address", nome):
        return {}
    a = frappe.db.get_value("Address", nome, ["address_line1", "address_line2", "pincode", "city", "country"], as_dict=True)
    return {"morada": "\n".join(x for x in (a.address_line1, a.address_line2) if x), "cp": a.pincode or "",
            "localidade": a.city or "", "pais": a.country or ""}


def morada_empresa(empresa, armazem=None) -> dict:
    if armazem:
        w = frappe.db.get_value("Warehouse", armazem, ["address_line_1", "address_line_2", "pin", "city"], as_dict=True)
        if w and w.address_line_1:
            return {"morada": "\n".join(x for x in (w.address_line_1, w.address_line_2) if x), "cp": w.pin or "",
                    "localidade": w.city or "", "pais": "Portugal"}
    nome = frappe.db.get_value("Dynamic Link", {"link_doctype": "Company", "link_name": empresa, "parenttype": "Address"},
                               "parent") if empresa else None
    return _morada_address(nome)


def morada_cliente(cliente, endereco=None) -> dict:
    if endereco:
        return _morada_address(endereco)
    if not cliente:
        return {}
    nomes = frappe.get_all("Dynamic Link", filters={"link_doctype": "Customer", "link_name": cliente, "parenttype": "Address"},
                           pluck="parent")
    if not nomes:
        return {}
    prefer = frappe.get_all("Address", filters={"name": ["in", nomes], "is_shipping_address": 1}, pluck="name", limit=1) or \
        frappe.get_all("Address", filters={"name": ["in", nomes], "is_primary_address": 1}, pluck="name", limit=1) or nomes[:1]
    return _morada_address(prefer[0])


def matriculas_do_cliente(cliente) -> list:
    if not cliente or not frappe.get_meta("Customer").has_field("orbit_matriculas"):
        return []
    t = frappe.db.get_value("Customer", cliente, "orbit_matriculas") or ""
    return [x for x in (matricula(l) for l in t.splitlines()) if x]


@frappe.whitelist()
def dados(cliente: str = None, empresa: str = None, armazem: str = None, endereco: str = None):
    """Para os botões «Preencher com os dados da sua empresa / do cliente» e a lista de viaturas."""
    from orbit.interface.api import _guarda
    _guarda()
    c = frappe.db.get_value("Customer", cliente, ["tax_id", "mobile_no", "email_id", "orbit_codigo_moloni"] if frappe.get_meta("Customer").has_field("orbit_codigo_moloni") else ["tax_id", "mobile_no", "email_id"], as_dict=True) if cliente else None
    c = c or {}
    return {"nif": c.get("tax_id") or "", "telefone": c.get("mobile_no") or "", "email": c.get("email_id") or "",
            "codigo": c.get("orbit_codigo_moloni") or "",
            "empresa": morada_empresa(empresa, armazem), "cliente": morada_cliente(cliente, endereco),
            "matriculas": matriculas_do_cliente(cliente), "expedicao": list(EXPEDICAO)}


def ao_validar(doc, method=None):
    """Matrícula em maiúsculas e guardada no cliente para a próxima vez."""
    campo = "vehicle_no" if doc.doctype == "Delivery Note" else "orbit_matricula"
    if not doc.meta.has_field(campo):
        return
    m = matricula(doc.get(campo))
    if doc.get(campo) and m != doc.get(campo):
        doc.set(campo, m)
    if m and doc.get("customer") and frappe.get_meta("Customer").has_field("orbit_matriculas"):
        lista = matriculas_do_cliente(doc.customer)
        if m not in lista:
            frappe.db.set_value("Customer", doc.customer, "orbit_matriculas", "\n".join(lista + [m]), update_modified=False)


def tem_transporte(doc) -> bool:
    return doc.doctype == "Delivery Note" or bool(doc.get("orbit_transporte"))


def para_o_programa(doc) -> dict:
    """O dicionário `transporte` do pedido ao programa certificado (guia, ou fatura que é documento de transporte)."""
    from orbit.faturacao.base import ErroFaturacao
    armazem = next((it.warehouse for it in doc.items if it.warehouse), None)
    carga = {"morada": doc.get("orbit_carga_morada"), "cp": doc.get("orbit_carga_cp"),
             "localidade": doc.get("orbit_carga_localidade"), "pais": doc.get("orbit_carga_pais")}
    if not carga["morada"]:
        carga = morada_empresa(doc.company, armazem)
    desc = {"morada": doc.get("orbit_descarga_morada"), "cp": doc.get("orbit_descarga_cp"),
            "localidade": doc.get("orbit_descarga_localidade"), "pais": doc.get("orbit_descarga_pais")}
    if not desc["morada"]:
        desc = morada_cliente(doc.customer, doc.get("shipping_address_name") or doc.get("customer_address"))
    faltam = [n for n, v in (("local de carga", carga.get("morada")), ("local de descarga", desc.get("morada"))) if not v]
    if faltam:
        raise ErroFaturacao(f"o documento de transporte não tem {' nem '.join(faltam)} — a AT exige os dois. Preencha-os "
                            "em «Entrega e transporte».", permanente=True)

    def pais(p):
        return ((frappe.db.get_value("Country", p, "code") or "pt").upper() if p else "PT")

    inicio = doc.get("orbit_inicio_transporte") or f"{doc.posting_date} {doc.get('posting_time') or '09:00:00'}"
    return {"inicio": str(inicio)[:19], "matricula": matricula_do_doc(doc), "expedicao": doc.get("orbit_expedicao") or "",
            "carga_morada": cstr(carga.get("morada")).replace("\n", " "), "carga_cidade": carga.get("localidade") or "",
            "carga_cp": carga.get("cp") or "", "carga_pais": pais(carga.get("pais")),
            "descarga_morada": cstr(desc.get("morada")).replace("\n", " "), "descarga_cidade": desc.get("localidade") or "",
            "descarga_cp": desc.get("cp") or "", "descarga_pais": pais(desc.get("pais"))}
