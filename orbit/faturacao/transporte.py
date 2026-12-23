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
CONSUMIDOR_FINAL = "999999990"
MARGEM_MINUTOS = 5   # o início do transporte nunca antes de agora + 5 min (a AT recusa no SAF-T um início já passado)

# 23-12-2026 (Vítor): o Consumidor Final tem nome e morada em cada documento (o cliente é sempre o mesmo, 999999990)
_CF = [
    {"fieldname": "orbit_cf_nome", "fieldtype": "Data", "label": "Consumidor final — nome"},
    {"fieldname": "orbit_cf_morada", "fieldtype": "Small Text", "label": "Consumidor final — morada"},
    {"fieldname": "orbit_cf_cp", "fieldtype": "Data", "label": "Consumidor final — código postal"},
    {"fieldname": "orbit_cf_localidade", "fieldtype": "Data", "label": "Consumidor final — localidade"},
]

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
    ] + [{**c, "depends_on": "orbit_transporte"} for c in _BLOCO] + _CF,
    "Delivery Note": [{"fieldname": "orbit_transporte_sec", "fieldtype": "Section Break", "label": "Entrega e transporte",
                       "collapsible": 1}] + _BLOCO + _CF,
    "Customer": [{"fieldname": "orbit_matriculas", "fieldtype": "Small Text", "label": "Matrículas",
                  "description": "Viaturas do cliente usadas nas guias e faturas, uma por linha."}],
    "Company": [{"fieldname": "orbit_matriculas", "fieldtype": "Small Text", "label": "Matrículas das viaturas da empresa",
                 "description": "Viaturas próprias usadas nas guias e faturas, uma por linha."}],
}
ULTIMO = {"Sales Invoice": "orbit_proforma_id", "Delivery Note": "orbit_documento_certificado", "Customer": "tax_id",
          "Company": "tax_id"}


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
    garantir_consumidor_final()


def consumidor_final() -> str | None:
    """O cliente «Consumidor Final» (NIF 999999990, como no Moloni e na AT)."""
    return frappe.db.get_value("Customer", {"tax_id": CONSUMIDOR_FINAL}, "name")


def e_consumidor_final(cliente) -> bool:
    return bool(cliente) and frappe.db.get_value("Customer", cliente, "tax_id") == CONSUMIDOR_FINAL


def garantir_consumidor_final():
    if consumidor_final() or not frappe.db.exists("DocType", "Customer"):
        return
    grupo = frappe.db.get_value("Customer Group", {"is_group": 0}, "name", order_by="creation asc")
    terr = frappe.db.get_value("Territory", {"name": "Portugal"}) or frappe.db.get_value("Territory", {"is_group": 0}, "name")
    c = frappe.get_doc({"doctype": "Customer", "customer_name": "Consumidor Final", "customer_type": "Individual",
                        "tax_id": CONSUMIDOR_FINAL, "customer_group": grupo, "territory": terr})
    c.flags.ignore_permissions = True
    c.flags.orbit_sem_crm = True
    c.insert()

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


def _matriculas(dt, nome) -> list:
    if not nome or not frappe.get_meta(dt).has_field("orbit_matriculas"):
        return []
    t = frappe.db.get_value(dt, nome, "orbit_matriculas") or ""
    out = []
    for x in (matricula(l) for l in t.splitlines()):
        if x and x not in out:
            out.append(x)
    return out


def matriculas_do_cliente(cliente) -> list:
    return [] if e_consumidor_final(cliente) else _matriculas("Customer", cliente)


def matriculas_da_empresa(empresa) -> list:
    return _matriculas("Company", empresa)


def _guardar_matricula(dt, nome, m):
    lista = _matriculas(dt, nome)
    if m and nome and m not in lista and frappe.get_meta(dt).has_field("orbit_matriculas"):
        frappe.db.set_value(dt, nome, "orbit_matriculas", "\n".join(lista + [m]), update_modified=False)


def moradas_descarga(cliente) -> list:
    """As moradas de entrega do cliente (as de descarga gravadas e as outras ligadas), para escolher."""
    if not cliente or e_consumidor_final(cliente):
        return []
    nomes = frappe.get_all("Dynamic Link", filters={"link_doctype": "Customer", "link_name": cliente, "parenttype": "Address"},
                           pluck="parent")
    if not nomes:
        return []
    out = []
    for a in frappe.get_all("Address", filters={"name": ["in", nomes], "disabled": 0},
                            fields=["name", "address_title", "address_type", "is_shipping_address", "is_primary_address"],
                            order_by="is_shipping_address desc, modified desc"):
        m = _morada_address(a.name)
        if m.get("morada"):
            out.append({"nome": a.name, "tipo": a.address_type, **m})
    return out


def _chave(m) -> str:
    return " ".join(cstr(m).lower().replace(",", " ").split())


def _guardar_descarga(doc):
    """A morada de descarga escrita fica gravada como morada de entrega do cliente (uma vez; Address «Shipping»)."""
    if not doc.get("customer") or e_consumidor_final(doc.customer) or not doc.get("orbit_descarga_morada"):
        return
    linhas = [x.strip() for x in cstr(doc.orbit_descarga_morada).splitlines() if x.strip()]
    if not linhas:
        return
    for m in moradas_descarga(doc.customer):
        if _chave(m["morada"]) == _chave("\n".join(linhas)) and (m.get("cp") or "") == (doc.get("orbit_descarga_cp") or ""):
            return
    titulo = frappe.db.get_value("Customer", doc.customer, "customer_name") or doc.customer
    a = frappe.get_doc({"doctype": "Address", "address_title": titulo, "address_type": "Shipping", "is_shipping_address": 1,
                        "address_line1": linhas[0][:140], "address_line2": " ".join(linhas[1:])[:140],
                        "pincode": doc.get("orbit_descarga_cp") or "", "city": doc.get("orbit_descarga_localidade") or "—",
                        "country": doc.get("orbit_descarga_pais") or "Portugal",
                        "links": [{"link_doctype": "Customer", "link_name": doc.customer}]})
    org = frappe.db.get_value("CRM Organization", {"customer": doc.customer}, "name") \
        if frappe.db.exists("DocType", "CRM Organization") and frappe.get_meta("CRM Organization").has_field("customer") else None
    if org:
        a.append("links", {"link_doctype": "CRM Organization", "link_name": org})
    a.flags.ignore_permissions = True
    a.insert()


def inicio_minimo():
    from frappe.utils import add_to_date, now_datetime
    return add_to_date(now_datetime(), minutes=MARGEM_MINUTOS)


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
            "matriculas": matriculas_do_cliente(cliente), "matriculas_empresa": matriculas_da_empresa(empresa),
            "moradas": moradas_descarga(cliente), "consumidor_final": e_consumidor_final(cliente),
            "agora_mais": str(inicio_minimo())[:16], "expedicao": list(EXPEDICAO)}


def ao_validar(doc, method=None):
    """Matrícula em maiúsculas e guardada para a próxima vez — na empresa se a viatura é própria, no cliente se é dele;
    a morada de descarga fica gravada como morada de entrega do cliente (23-12-2026)."""
    campo = "vehicle_no" if doc.doctype == "Delivery Note" else "orbit_matricula"
    if not doc.meta.has_field(campo):
        return
    if doc.get("customer") and e_consumidor_final(doc.customer) and doc.meta.has_field("orbit_cf_nome"):
        if doc.get("orbit_cf_nome"):
            doc.customer_name = doc.orbit_cf_nome
    m = matricula(doc.get(campo))
    if doc.get(campo) and m != doc.get(campo):
        doc.set(campo, m)
    if m:
        exp = doc.get("orbit_expedicao") or ""
        if exp == "Viatura própria":
            _guardar_matricula("Company", doc.company, m)
        elif exp != "Transportadora" and doc.get("customer") and not e_consumidor_final(doc.customer):
            _guardar_matricula("Customer", doc.customer, m)
    if tem_transporte(doc):
        _guardar_descarga(doc)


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
    if not desc["morada"] and doc.get("orbit_cf_morada"):
        desc = {"morada": doc.orbit_cf_morada, "cp": doc.get("orbit_cf_cp"), "localidade": doc.get("orbit_cf_localidade"),
                "pais": "Portugal"}
    if not desc["morada"]:
        desc = morada_cliente(doc.customer, doc.get("shipping_address_name") or doc.get("customer_address"))
    faltam = [n for n, v in (("local de carga", carga.get("morada")), ("local de descarga", desc.get("morada"))) if not v]
    if faltam:
        raise ErroFaturacao(f"o documento de transporte não tem {' nem '.join(faltam)} — a AT exige os dois. Preencha-os "
                            "em «Entrega e transporte».", permanente=True)

    def pais(p):
        return ((frappe.db.get_value("Country", p, "code") or "pt").upper() if p else "PT")

    # o início nunca no passado: a AT recusa-o no SAF-T; se já passou (ou não foi escrito), agora + 5 min
    from frappe.utils import get_datetime
    inicio = doc.get("orbit_inicio_transporte")
    from frappe.utils import now_datetime
    if not inicio or get_datetime(inicio) < now_datetime():
        inicio = str(inicio_minimo())[:19]
        if doc.meta.has_field("orbit_inicio_transporte") and doc.get("name") and not doc.is_new():
            frappe.db.set_value(doc.doctype, doc.name, "orbit_inicio_transporte", inicio, update_modified=False)
    return {"inicio": str(inicio)[:19], "matricula": matricula_do_doc(doc), "expedicao": doc.get("orbit_expedicao") or "",
            "carga_morada": cstr(carga.get("morada")).replace("\n", " "), "carga_cidade": carga.get("localidade") or "",
            "carga_cp": carga.get("cp") or "", "carga_pais": pais(carga.get("pais")),
            "descarga_morada": cstr(desc.get("morada")).replace("\n", " "), "descarga_cidade": desc.get("localidade") or "",
            "descarga_cp": desc.get("cp") or "", "descarga_pais": pais(desc.get("pais"))}
