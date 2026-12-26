"""Tipos de documento do Moloni sobre os doctypes do ERPNext (L3, 24-12-2026; docs/PLANO-ORBIT-UI-MOLONI.md §4).

O campo «Tipo de documento» (`orbit_tipo_doc`) diz o que o documento é no programa certificado:
- Sales Invoice: Fatura · Fatura-recibo · Fatura simplificada · Nota de débito (a nota de crédito continua a ser a
  devolução, `is_return`);
- Delivery Note: Guia de transporte · Guia de remessa (a guia de devolução continua a ser a devolução).

A fatura-recibo e a fatura simplificada trazem os pagamentos no próprio documento (tabela «Pagamento do Recibo» em
`orbit_pagamentos`): ao finalizar, o Orbit regista-os num pagamento ligado à fatura — que não segue para o programa
como recibo, porque a fatura-recibo já é o recibo. A nota de débito acrescenta a uma fatura emitida (`return_against`,
`is_debit_note`), como no Moloni, onde o documento associado é obrigatório.

L4 (26-12-2026) — documentos de fornecedor, no mesmo campo da Purchase Invoice: Fatura · Fatura simplificada · Nota
de débito (a nota de crédito do fornecedor continua a ser a devolução, `is_return`). A fatura simplificada de
fornecedor traz os pagamentos como a de venda e, ao finalizar, nasce o pagamento ao fornecedor ligado a ela. Estes
documentos são registos do que o fornecedor emitiu: nada sai para a AT por aqui.
"""
import frappe
from frappe import _
from frappe.utils import cint, flt

TIPOS_FATURA = {"": "fatura", "Fatura": "fatura", "Fatura-recibo": "fatura_recibo",
                "Fatura simplificada": "fatura_simplificada", "Nota de débito": "nota_debito"}
TIPOS_GUIA = {"": "guia", "Guia de transporte": "guia", "Guia de remessa": "guia_remessa"}
ROTULO = {"fatura": "fatura", "fatura_recibo": "fatura-recibo", "fatura_simplificada": "fatura simplificada",
          "nota_debito": "nota de débito", "nota_credito": "nota de crédito", "guia": "guia de transporte",
          "guia_remessa": "guia de remessa", "recibo": "recibo", "proforma": "pró-forma"}
# a série que serve quando a ligação/marca não tem uma própria para o tipo (no Moloni a série é de todos os tipos)
SERIE_BASE = {"fatura_recibo": "fatura", "fatura_simplificada": "fatura", "nota_debito": "fatura",
              "guia_remessa": "guia"}
COM_PAGAMENTOS = ("fatura_recibo", "fatura_simplificada")
TIPOS_COMPRA = {"": "fatura", "Fatura": "fatura", "Fatura simplificada": "fatura_simplificada", "Nota de débito": "nota_debito"}
ROTULO_COMPRA = {"fatura": "fatura de fornecedor", "fatura_simplificada": "fatura simplificada de fornecedor",
                 "nota_debito": "nota de débito de fornecedor", "nota_credito": "nota de crédito de fornecedor"}
LIMITE_FS = 1000.0          # CIVA art. 40.º n.º 1 a): retalhistas a não sujeitos passivos
LIMITE_FS_EMPRESA = 100.0   # CIVA art. 40.º n.º 1 b): outras transmissões


def tipo_fatura(doc) -> str:
    if cint(doc.get("is_return")):
        return "nota_credito"
    t = (doc.get("orbit_tipo_doc") or "").strip()
    if not t:
        if cint(doc.get("is_debit_note")):
            return "nota_debito"
        if cint(doc.get("is_pos")):
            return "fatura_recibo"
    return TIPOS_FATURA.get(t, "fatura")


def tipo_compra(doc) -> str:
    if cint(doc.get("is_return")):
        return "nota_credito"
    return TIPOS_COMPRA.get((doc.get("orbit_tipo_doc") or "").strip(), "fatura")


def tipo_guia(doc) -> str:
    return TIPOS_GUIA.get((doc.get("orbit_tipo_doc") or "").strip(), "guia")


def serie(lig, marca, tipo) -> str:
    from orbit.faturacao.emissao import series_da_marca
    s = series_da_marca(lig, marca) or {}
    v = s.get(tipo) or lig.get(f"serie_{tipo}")
    if not v and SERIE_BASE.get(tipo):
        b = SERIE_BASE[tipo]
        v = s.get(b) or lig.get(f"serie_{b}")
    return v or ""


def garantir():
    """after_migrate: o campo do tipo, os pagamentos na fatura e as faturas-recibo antigas (is_pos) marcadas."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    if not frappe.db.exists("DocType", "Sales Invoice"):
        return
    campos = {
        "Sales Invoice": [
            {"fieldname": "orbit_tipo_doc", "fieldtype": "Select", "label": "Tipo de documento",
             "options": "\n".join(["", "Fatura", "Fatura-recibo", "Fatura simplificada", "Nota de débito"]),
             "insert_after": "naming_series", "allow_on_submit": 0, "in_standard_filter": 1, "module": "Orbit"},
        ],
        "Delivery Note": [
            {"fieldname": "orbit_tipo_doc", "fieldtype": "Select", "label": "Tipo de documento",
             "options": "\n".join(["", "Guia de transporte", "Guia de remessa"]),
             "insert_after": "naming_series", "in_standard_filter": 1, "module": "Orbit"},
        ],
    }
    if frappe.db.exists("DocType", "Purchase Invoice"):   # L4 (26-12-2026): documentos de fornecedor
        campos["Purchase Invoice"] = [
            {"fieldname": "orbit_tipo_doc", "fieldtype": "Select", "label": "Tipo de documento",
             "options": "\n".join(["", "Fatura", "Fatura simplificada", "Nota de débito"]),
             "insert_after": "naming_series", "in_standard_filter": 1, "module": "Orbit"}]
    if frappe.db.exists("DocType", "Pagamento do Recibo"):
        for dt in [x for x in ("Sales Invoice", "Purchase Invoice") if x in campos]:
            campos[dt].append({"fieldname": "orbit_pagamentos", "fieldtype": "Table", "label": "Pagamentos",
                               "options": "Pagamento do Recibo", "insert_after": "orbit_tipo_doc",
                               "no_copy": 1, "module": "Orbit"})
    create_custom_fields(campos, update=True)
    frappe.db.sql("""update `tabSales Invoice` set orbit_tipo_doc = 'Fatura-recibo'
                     where is_pos = 1 and ifnull(orbit_tipo_doc, '') = ''""")


# ── regras (before_validate / before_submit / on_submit da Sales Invoice) ─────────────────────────────────────
def antes_de_validar(doc, method=None):
    t = (doc.get("orbit_tipo_doc") or "").strip()
    if cint(doc.get("is_return")):
        if t in ("Fatura-recibo", "Fatura simplificada", "Nota de débito"):
            doc.orbit_tipo_doc = ""   # a devolução de uma fatura-recibo é uma nota de crédito
        return
    if t == "Nota de débito":
        doc.is_debit_note = 1
    elif cint(doc.get("is_debit_note")) and not t:
        doc.orbit_tipo_doc = "Nota de débito"
    if t in ("Fatura-recibo", "Fatura simplificada"):
        doc.due_date = doc.posting_date   # pronto pagamento: sem as condições de pagamento do cliente (dariam outro vencimento)
        if doc.meta.has_field("payment_terms_template"):
            doc.payment_terms_template = None
            doc.set("payment_schedule", [])
        for p in doc.get("orbit_pagamentos") or []:
            if not p.data:
                p.data = doc.posting_date
        if doc.meta.has_field("orbit_prazo_vencimento"):
            doc.orbit_prazo_vencimento = "Pronto pagamento"
        if t == "Fatura simplificada" and doc.meta.has_field("orbit_transporte"):
            doc.orbit_transporte = 0      # no Moloni a fatura simplificada não tem Entrega e transporte


def _total(doc) -> float:
    return flt(doc.get("rounded_total") or doc.get("grand_total"))


def _do_programa(doc) -> bool:
    return bool(doc.get("orbit_do_programa") or doc.flags.get("orbit_do_programa"))


def antes_de_submeter(doc, method=None):
    if _do_programa(doc):
        return   # veio do programa certificado, já emitida lá
    tipo = tipo_fatura(doc)
    if tipo in COM_PAGAMENTOS:
        pago = round(sum(flt(p.valor) for p in (doc.get("orbit_pagamentos") or [])), 2)
        total = round(_total(doc), 2)
        if not doc.get("orbit_pagamentos"):
            frappe.throw(_("Insira os pagamentos da {0} (método, data e valor).").format(ROTULO[tipo]))
        if abs(pago - total) > 0.01:
            frappe.throw(_("Os pagamentos somam {0} e a {1} tem {2}: têm de ser iguais.").format(
                frappe.format_value(pago, "Currency"), ROTULO[tipo], frappe.format_value(total, "Currency")))
    if tipo == "fatura_simplificada":
        total = _total(doc)
        from orbit.faturacao.base import CONSUMIDOR_FINAL, limpar_nif
        nif = limpar_nif(frappe.db.get_value("Customer", doc.customer, "tax_id") or "", "PT")
        empresa = bool(nif) and nif != CONSUMIDOR_FINAL
        if total > LIMITE_FS + 0.004:
            frappe.throw(_("A fatura simplificada só serve até 1.000 € (art. 40.º do CIVA). Emita uma fatura ou fatura-recibo."))
        if empresa and total > LIMITE_FS_EMPRESA + 0.004:
            frappe.throw(_("Para um cliente com contribuinte, a fatura simplificada só serve até 100 € (art. 40.º do CIVA). "
                           "Emita uma fatura ou fatura-recibo."))
    if tipo == "nota_debito":
        if not doc.get("return_against"):
            frappe.throw(_("A nota de débito tem de estar associada a uma fatura (Documentos relacionados)."))
        o = frappe.db.get_value("Sales Invoice", doc.return_against, ["docstatus", "customer", "is_return"], as_dict=True)
        if not o or o.docstatus != 1 or cint(o.is_return) or o.customer != doc.customer:
            frappe.throw(_("A fatura {0} não está emitida ou não é deste cliente.").format(doc.return_against))
        # no Moloni cada linha da nota de débito liga-se à linha do mesmo artigo na fatura (related_id)
        da_fatura = set(frappe.get_all("Sales Invoice Item", filters={"parent": doc.return_against}, pluck="item_code"))
        fora = [it.item_name or it.item_code for it in doc.items if it.item_code not in da_fatura]
        if fora:
            frappe.throw(_("Na nota de débito só entram artigos da fatura {0} (o programa certificado liga cada linha à "
                           "linha da fatura). Fora da fatura: {1}.").format(doc.return_against, ", ".join(fora[:5])))


def ao_submeter(doc, method=None):
    """Fatura-recibo / simplificada: os pagamentos do documento ficam registados num pagamento ligado à fatura."""
    if _do_programa(doc) or tipo_fatura(doc) not in COM_PAGAMENTOS or not doc.get("orbit_pagamentos"):
        return
    aberto = flt(frappe.db.get_value("Sales Invoice", doc.name, "outstanding_amount"))
    if aberto <= 0.004:
        return
    from orbit.faturacao import recibos
    pagamentos = [{"metodo": p.metodo, "data": str(p.data or doc.posting_date), "valor": flt(p.valor),
                   "observacoes": p.observacoes or ""} for p in doc.orbit_pagamentos]
    pago = round(sum(p["valor"] for p in pagamentos), 2)
    frappe.flags.orbit_pagamento_da_fatura = doc.name
    try:
        recibos.gravar("cliente", doc.customer, str(doc.posting_date), [{"name": doc.name, "valor": min(aberto, pago)}],
                       pagamentos, 0, observacoes=f"Pagamento da {ROTULO[tipo_fatura(doc)]} {doc.name}", submeter=1)
    finally:
        frappe.flags.orbit_pagamento_da_fatura = None


def pagamentos_do_documento(si) -> list:
    """Os pagamentos da fatura-recibo/simplificada para o adaptador, como os do recibo."""
    from orbit.faturacao.recibos import _rotulo_modo
    return [{"metodo": p.metodo, "rotulo": _rotulo_modo(p.metodo),
             "id": frappe.db.get_value("Mode of Payment", p.metodo, "orbit_metodo_programa") or "",
             "data": str(p.data or si.posting_date), "valor": flt(p.valor), "observacoes": p.observacoes or ""}
            for p in (si.get("orbit_pagamentos") or [])]


# ── documentos de fornecedor (L4, 26-12-2026): before_validate / before_submit / on_submit da Purchase Invoice ──
def antes_de_validar_compra(doc, method=None):
    t = (doc.get("orbit_tipo_doc") or "").strip()
    if cint(doc.get("is_return")):
        if t:
            doc.orbit_tipo_doc = ""   # a devolução é a nota de crédito do fornecedor
        return
    if t == "Fatura simplificada":
        doc.due_date = doc.posting_date
        if doc.meta.has_field("payment_terms_template"):
            doc.payment_terms_template = None
            doc.set("payment_schedule", [])
        for p in doc.get("orbit_pagamentos") or []:
            if not p.data:
                p.data = doc.posting_date
    elif doc.get("orbit_pagamentos"):
        doc.set("orbit_pagamentos", [])   # só a simplificada traz os pagamentos no documento


def antes_de_submeter_compra(doc, method=None):
    if _do_programa(doc) or tipo_compra(doc) != "fatura_simplificada":
        return
    pago = round(sum(flt(p.valor) for p in (doc.get("orbit_pagamentos") or [])), 2)
    total = round(_total(doc), 2)
    if not doc.get("orbit_pagamentos"):
        frappe.throw(_("Insira os pagamentos da fatura simplificada de fornecedor (método, data e valor)."))
    if abs(pago - total) > 0.01:
        frappe.throw(_("Os pagamentos somam {0} e a fatura simplificada de fornecedor tem {1}: têm de ser iguais.").format(
            frappe.format_value(pago, "Currency"), frappe.format_value(total, "Currency")))


def ao_finalizar_compra(doc, method=None):
    """Fatura simplificada de fornecedor: os pagamentos ficam num pagamento ao fornecedor ligado a ela."""
    if _do_programa(doc) or tipo_compra(doc) != "fatura_simplificada" or not doc.get("orbit_pagamentos"):
        return
    aberto = flt(frappe.db.get_value("Purchase Invoice", doc.name, "outstanding_amount"))
    if aberto <= 0.004:
        return
    from orbit.faturacao import recibos
    pagamentos = [{"metodo": p.metodo, "data": str(p.data or doc.posting_date), "valor": flt(p.valor),
                   "observacoes": p.observacoes or ""} for p in doc.orbit_pagamentos]
    pago = round(sum(p["valor"] for p in pagamentos), 2)
    recibos.gravar("fornecedor", doc.supplier, str(doc.posting_date), [{"name": doc.name, "valor": min(aberto, pago)}],
                   pagamentos, 0, observacoes=f"Pagamento da fatura simplificada de fornecedor {doc.bill_no or doc.name}",
                   submeter=1)
