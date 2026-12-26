"""Tabelas ao estilo do Moloni (L5 de docs/PLANO-ORBIT-UI-MOLONI.md, 26-12-2026).

- Clientes e Fornecedores: lista (Código, Nome e morada, Contactos, Contribuinte, Vendedor, Dívida, Eliminar só sem
  documentos), pesquisa simples e por zonas geográficas, Exportar CSV/PDF, Ver inativos; ficha em separadores Geral ·
  Contactos · Moradas alternativas · Configurações de faturação · Número de cópias · Documentos (conta-corrente) · RGPD.
  A morada e os contactos gerais vivem na morada principal (Address), a pessoa de contacto no contacto principal
  (Contact) — os mesmos registos que o CRM e os documentos já usam; nada é duplicado.
- Categorias & Artigos: categorias (Item Group) nível a nível com Admin. Categorias / Admin. Artigos e contadores,
  artigos de uma categoria com preço sem/com IVA, stock, Duplicar, Eliminar. A Ficha de Artigo não muda.
- Importações: Artigos, Categorias, Clientes, Fornecedores a partir de CSV/XLSX, e SAF-T PT (clientes, fornecedores,
  artigos e taxas de IVA). Os documentos e as séries do SAF-T não entram: no Orbit quem emite e numera é o programa
  certificado (DP8) e lançar faturas antigas mexeria na contabilidade.
"""
import csv
import io
import json
import re
import unicodedata

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime

from orbit.interface.api import _guarda

ENT = {"cliente": "Customer", "fornecedor": "Supplier"}
NOME = {"Customer": "customer_name", "Supplier": "supplier_name"}
PRINCIPAL_MORADA = {"Customer": "customer_primary_address", "Supplier": "supplier_primary_address"}
PRINCIPAL_CONTACTO = {"Customer": "customer_primary_contact", "Supplier": "supplier_primary_contact"}
DOCS_PARTE = {
    "Customer": [("Sales Invoice", "customer"), ("Sales Order", "customer"), ("Delivery Note", "customer"),
                 ("Quotation", "party_name"), ("Payment Entry", "party"), ("GL Entry", "party")],
    "Supplier": [("Purchase Invoice", "supplier"), ("Purchase Order", "supplier"), ("Purchase Receipt", "supplier"),
                 ("Supplier Quotation", "supplier"), ("Payment Entry", "party"), ("GL Entry", "party")],
}
FATURA = {"Customer": "Sales Invoice", "Supplier": "Purchase Invoice"}
PARTE_DOC = {"Customer": "customer", "Supplier": "supplier"}
ZONAS = ["Aveiro", "Beja", "Braga", "Bragança", "Castelo Branco", "Coimbra", "Évora", "Faro", "Guarda", "Leiria",
         "Lisboa", "Portalegre", "Porto", "Santarém", "Setúbal", "Viana do Castelo", "Vila Real", "Viseu",
         "Região Autónoma dos Açores", "Região Autónoma da Madeira"]
# os tipos de documento do separador «Número de cópias» (os que o Orbit usa)
COPIAS = ["Fatura", "Fatura simplificada", "Fatura-recibo", "Nota de crédito", "Nota de débito", "Recibo",
          "Guia de remessa", "Guia de transporte", "Guia de devolução", "Nota de encomenda", "Orçamento",
          "Fatura pró-forma", "Fatura de fornecedor", "Fatura simplificada de fornecedor",
          "Nota de crédito de fornecedor", "Nota de encomenda a fornecedor"]

CAMPOS = [
    {"fieldname": "orbit_sec_faturacao", "fieldtype": "Section Break", "label": "Configurações de faturação",
     "collapsible": 1},
    {"fieldname": "orbit_iva_caixa", "fieldtype": "Check", "label": "Regime de IVA de caixa ativo"},
    {"fieldname": "orbit_imposto", "fieldtype": "Link", "options": "Item Tax Template", "label": "Imposto por defeito"},
    {"fieldname": "orbit_dia_pagamento", "fieldtype": "Int", "label": "Dia de pagamento"},
    {"fieldname": "orbit_desc_global", "fieldtype": "Float", "label": "Desconto global (%)"},
    {"fieldname": "orbit_desc_comercial", "fieldtype": "Float", "label": "Desconto comercial (%)"},
    {"fieldname": "orbit_limite_credito", "fieldtype": "Currency", "label": "Limite de crédito"},
    {"fieldname": "orbit_metodo_pagamento", "fieldtype": "Link", "options": "Mode of Payment", "label": "Método de pagamento"},
    {"fieldname": "orbit_metodo_expedicao", "fieldtype": "Data", "label": "Método de expedição"},
    {"fieldname": "orbit_obs", "fieldtype": "Small Text", "label": "Observações"},
    {"fieldname": "orbit_obs_docs", "fieldtype": "Check", "label": "Imprime as observações nos documentos"},
    {"fieldname": "orbit_obs_contacto", "fieldtype": "Small Text", "label": "Observações do contacto"},
    {"fieldname": "orbit_copias", "fieldtype": "Code", "options": "JSON", "label": "Número de cópias", "hidden": 1},
    {"fieldname": "orbit_obs_rgpd", "fieldtype": "Small Text", "label": "Observações RGPD"},
]


def garantir():
    """Os campos das Configurações de faturação, das cópias e do RGPD no cliente e no fornecedor."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    if not frappe.db.exists("DocType", "Customer"):
        return
    campos = {}
    for dt in ("Customer", "Supplier"):
        anterior, lista = None, []
        for c in CAMPOS:
            c = dict(c)
            if anterior:
                c["insert_after"] = anterior
            anterior = c["fieldname"]
            lista.append(c)
        campos[dt] = lista
    create_custom_fields(campos, ignore_validate=True, update=True)


# ── utilidades ──────────────────────────────────────────────────────────────────────────────────────────────
def _dt(tipo):
    dt = ENT.get(tipo) or (tipo if tipo in NOME else None)
    if not dt:
        frappe.throw(_("Tabela desconhecida."))
    return dt


def _esc(v):
    return frappe.utils.escape_html(str(v if v is not None else ""))


def _sem_acentos(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _pdf(titulo, corpo_html, nome):
    from frappe.utils.pdf import get_pdf
    empresa = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name") or ""
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
    body{{font-family:'DejaVu Sans',sans-serif;font-size:9.5px;color:#1f2328}} h1{{font-size:15px;margin:0 0 2px}}
    .sub{{color:#5b6470;margin-bottom:10px}} table{{width:100%;border-collapse:collapse}}
    th{{text-align:left;font-size:8.5px;color:#5b6470;border-bottom:1px solid #c9ced4;padding:4px}}
    td{{border-bottom:1px solid #e3e7ec;padding:4px;vertical-align:top}} td.n,th.n{{text-align:right}}
    h2{{font-size:11.5px;margin:12px 0 4px}} .ficha td:first-child{{width:32%;color:#5b6470}}
    </style></head><body><h1>{_esc(titulo)}</h1><div class="sub">{_esc(empresa)} · {now_datetime().strftime('%d-%m-%Y %H:%M')}</div>
    {corpo_html}</body></html>"""
    pdf = get_pdf(html, {"page-size": "A4", "margin-top": "12mm", "margin-bottom": "14mm", "margin-left": "11mm",
                         "margin-right": "11mm", "footer-right": "[page] / [topage]", "footer-font-size": "8",
                         "footer-font-name": "DejaVu Sans"})
    frappe.local.response.filename = nome + ".pdf"
    frappe.local.response.filecontent = pdf
    frappe.local.response.type = "download"


def _csv(cab, linhas, nome):
    f = io.StringIO()
    w = csv.writer(f, delimiter=";")
    w.writerow(cab)
    for l in linhas:
        w.writerow(l)
    frappe.local.response.filename = nome + ".csv"
    frappe.local.response.filecontent = ("﻿" + f.getvalue()).encode("utf-8")
    frappe.local.response.type = "download"


def _moradas(dt, nomes, principais):
    """Morada principal de cada entidade: a escolhida na ficha ou a primeira de faturação."""
    if not nomes:
        return {}
    ligs = frappe.db.sql("""select dl.link_name, a.name, a.address_type, a.is_primary_address, a.address_line1,
            a.address_line2, a.pincode, a.city, a.country, a.state, a.email_id, a.phone, a.fax
        from `tabDynamic Link` dl join `tabAddress` a on a.name = dl.parent
        where dl.parenttype='Address' and dl.link_doctype=%s and dl.link_name in %s and ifnull(a.disabled,0)=0
        order by a.is_primary_address desc, (a.address_type='Billing') desc, a.creation""", (dt, tuple(nomes)), as_dict=True)
    out = {}
    for a in ligs:
        p = principais.get(a.link_name)
        if a.link_name not in out or (p and a.name == p):
            out[a.link_name] = a
    return out


def _contactos(dt, nomes, principais):
    if not nomes:
        return {}
    ligs = frappe.db.sql("""select dl.link_name, c.name, c.full_name, c.first_name, c.last_name, c.email_id,
            c.phone, c.mobile_no, c.is_primary_contact
        from `tabDynamic Link` dl join `tabContact` c on c.name = dl.parent
        where dl.parenttype='Contact' and dl.link_doctype=%s and dl.link_name in %s
        order by c.is_primary_contact desc, c.creation""", (dt, tuple(nomes)), as_dict=True)
    out = {}
    for c in ligs:
        p = principais.get(c.link_name)
        if c.link_name not in out or (p and c.name == p):
            out[c.link_name] = c
    return out


def _com_documentos(dt, nomes):
    """As entidades que já têm documentos (não se eliminam nem se muda o contribuinte)."""
    if not nomes:
        return set()
    com = set()
    for doc, campo in DOCS_PARTE[dt]:
        if not frappe.db.exists("DocType", doc):
            continue
        filtro = {campo: ["in", list(nomes)]}
        if doc in ("Payment Entry", "GL Entry"):
            filtro["party_type"] = dt
        if doc == "Quotation":
            filtro["quotation_to"] = dt
        com.update(frappe.get_all(doc, filters=filtro, pluck=campo, distinct=True))
    return com


def _dividas(dt, nomes):
    if not nomes:
        return {}
    fat, campo = FATURA[dt], PARTE_DOC[dt]
    r = frappe.db.sql(f"""select `{campo}` p, sum(outstanding_amount) v from `tab{fat}`
        where docstatus=1 and `{campo}` in %s group by `{campo}`""", (tuple(nomes),), as_dict=True)
    return {x.p: flt(x.v, 2) for x in r}


def _filtrar(dt, q, zonas, inativos):
    cond, vals = ["ifnull(e.disabled,0)=%(inativo)s"], {"inativo": 1 if cint(inativos) else 0}
    if q:
        vals["q"] = f"%{q.strip()}%"
        cond.append(f"(e.name like %(q)s or e.`{NOME[dt]}` like %(q)s or e.tax_id like %(q)s)")
    zonas = json.loads(zonas) if isinstance(zonas, str) and zonas else (zonas or [])
    if zonas:
        vals["zonas"] = tuple(zonas)
        cond.append(f"""e.name in (select dl.link_name from `tabDynamic Link` dl join `tabAddress` a on a.name=dl.parent
            where dl.parenttype='Address' and dl.link_doctype='{dt}' and a.state in %(zonas)s)""")
    return " and ".join(cond), vals


# ── Clientes / Fornecedores: lista ──────────────────────────────────────────────────────────────────────────
@frappe.whitelist()
def lista(tipo: str, q: str = None, zonas: str = None, inativos: int = 0, pagina: int = 1, por_pagina: int = 30,
          ordem: str = "codigo"):
    _guarda()
    dt = _dt(tipo)
    frappe.has_permission(dt, "read", throw=True)
    cond, vals = _filtrar(dt, q, zonas, inativos)
    total = frappe.db.sql(f"select count(*) from `tab{dt}` e where {cond}", vals)[0][0]
    por = max(5, min(cint(por_pagina) or 30, 200))
    pag = max(1, cint(pagina))
    ord_sql = {"codigo": "e.name", "nome": f"e.`{NOME[dt]}`", "nif": "e.tax_id",
               "vendedor": "e.account_manager" if dt == "Customer" else "e.name"}.get((ordem or "codigo").split()[0], "e.name")
    sentido = "desc" if (ordem or "").endswith(" desc") else "asc"
    extra = ", e.account_manager" if dt == "Customer" else ""
    linhas = frappe.db.sql(f"""select e.name, e.`{NOME[dt]}` nome, e.tax_id, e.website, e.`{PRINCIPAL_MORADA[dt]}` pm,
            e.`{PRINCIPAL_CONTACTO[dt]}` pc {extra}
        from `tab{dt}` e where {cond} order by {ord_sql} {sentido} limit %(lim)s offset %(off)s""",
                           dict(vals, lim=por, off=(pag - 1) * por), as_dict=True)
    nomes = [l.name for l in linhas]
    mor = _moradas(dt, nomes, {l.name: l.pm for l in linhas})
    con = _contactos(dt, nomes, {l.name: l.pc for l in linhas})
    div = _dividas(dt, nomes)
    docs = _com_documentos(dt, nomes)
    vend = {}
    if dt == "Customer":
        us = {l.account_manager for l in linhas if l.get("account_manager")}
        if us:
            vend = dict(frappe.get_all("User", filters={"name": ["in", list(us)]}, fields=["name", "full_name"], as_list=True))
    out = []
    for l in linhas:
        a, c = mor.get(l.name) or {}, con.get(l.name) or {}
        out.append({
            "name": l.name, "nome": l.nome, "nif": l.tax_id or "",
            "morada": [x for x in (a.get("address_line1"), a.get("address_line2")) if x],
            "cp": a.get("pincode") or "", "localidade": a.get("city") or "", "pais": a.get("country") or "",
            "email": a.get("email_id") or "", "telefone": a.get("phone") or "",
            "contacto": (c.get("full_name") or " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x)) if c else "",
            "contacto_email": c.get("email_id") or "", "contacto_tel": c.get("phone") or c.get("mobile_no") or "",
            "vendedor": vend.get(l.get("account_manager")) or l.get("account_manager") or "",
            "divida": div.get(l.name, 0.0), "eliminavel": l.name not in docs,
        })
    return {"linhas": out, "total": total, "pagina": pag, "por_pagina": por, "zonas": ZONAS,
            "pode": {"criar": frappe.has_permission(dt, "create"), "apagar": frappe.has_permission(dt, "delete")}}


@frappe.whitelist()
def exportar(tipo: str, formato: str = "csv", q: str = None, zonas: str = None, inativos: int = 0):
    dt = _dt(tipo)
    r = lista(tipo, q, zonas, inativos, 1, 200)
    linhas = list(r["linhas"])
    p = 2
    while len(linhas) < r["total"] and p < 200:
        linhas += lista(tipo, q, zonas, inativos, p, 200)["linhas"]
        p += 1
    titulo = "Clientes" if dt == "Customer" else "Fornecedores"
    cab = ["Código", "Nome", "Morada", "Código postal", "Localidade", "País", "E-mail", "Telefone", "Contacto",
           "Contribuinte"] + (["Vendedor"] if dt == "Customer" else []) + ["Dívida"]
    def fila(l):
        return [l["name"], l["nome"], " ".join(l["morada"]), l["cp"], l["localidade"], l["pais"], l["email"],
                l["telefone"], l["contacto"], l["nif"]] + ([l["vendedor"]] if dt == "Customer" else []) + [l["divida"]]
    nome = titulo.lower() + "-" + now_datetime().strftime("%Y%m%d")
    if formato == "pdf":
        corpo = "<table><tr>" + "".join(f"<th{' class=n' if c == 'Dívida' else ''}>{_esc(c)}</th>" for c in cab if c not in ("Código postal", "Localidade", "País")) + "</tr>"
        for l in linhas:
            mor = "<br>".join(_esc(x) for x in l["morada"] + [f"{l['cp']} {l['localidade']}".strip(), l["pais"]] if x)
            corpo += (f"<tr><td>{_esc(l['name'])}</td><td><b>{_esc(l['nome'])}</b></td><td>{mor}</td><td>{_esc(l['email'])}</td>"
                      f"<td>{_esc(l['telefone'])}</td><td>{_esc(l['contacto'])}</td><td>{_esc(l['nif'])}</td>"
                      + (f"<td>{_esc(l['vendedor'])}</td>" if dt == "Customer" else "")
                      + f"<td class=n>{frappe.format_value(l['divida'], {'fieldtype': 'Currency'})}</td></tr>")
        corpo += "</table>"
        return _pdf(titulo, corpo, nome)
    return _csv(cab, [fila(l) for l in linhas], nome)


@frappe.whitelist(methods=["POST"])
def eliminar(tipo: str, nomes: str):
    _guarda()
    dt = _dt(tipo)
    nomes = json.loads(nomes) if isinstance(nomes, str) else nomes
    com = _com_documentos(dt, nomes)
    feitos, ficaram = [], []
    for n in nomes:
        if n in com:
            ficaram.append(n)
            continue
        frappe.delete_doc(dt, n)
        feitos.append(n)
    return {"eliminados": feitos, "com_documentos": ficaram}


# ── ficha ────────────────────────────────────────────────────────────────────────────────────────────────────
def _morada_dict(a):
    if not a:
        return {"name": "", "titulo": "", "morada": "", "cp": "", "localidade": "", "pais": "Portugal", "zona": "",
                "email": "", "telefone": "", "fax": ""}
    return {"name": a.name, "titulo": a.get("address_title") or "",
            "morada": "\n".join(x for x in (a.address_line1, a.address_line2) if x and x != "Desconhecido") if a.address_line1 != "Desconhecido" else "Desconhecido",
            "cp": a.pincode or "", "localidade": a.city or "", "pais": a.country or "", "zona": a.state or "",
            "email": a.get("email_id") or "", "telefone": a.get("phone") or "", "fax": a.get("fax") or ""}


@frappe.whitelist()
def ficha(tipo: str, nome: str = None):
    _guarda()
    dt = _dt(tipo)
    if not nome or nome == "novo":
        frappe.has_permission(dt, "create", throw=True)
        ultimo = frappe.get_all(dt, order_by="creation desc", limit=1, pluck="name")
        return {"novo": 1, "ultimo_codigo": ultimo[0] if ultimo else "", "zonas": ZONAS, "copias_tipos": COPIAS,
                "morada": _morada_dict(None), "contacto": {}, "moradas": [], "faturacao": {"language": "pt"},
                "copias": {}, "obs_rgpd": "", "divida": 0, "com_documentos": 0}
    frappe.has_permission(dt, "read", nome, throw=True)
    d = frappe.get_doc(dt, nome)
    todas = frappe.db.sql("""select a.* from `tabDynamic Link` dl join `tabAddress` a on a.name=dl.parent
        where dl.parenttype='Address' and dl.link_doctype=%s and dl.link_name=%s and ifnull(a.disabled,0)=0
        order by a.is_primary_address desc, (a.address_type='Billing') desc, a.creation""", (dt, nome), as_dict=True)
    pm = d.get(PRINCIPAL_MORADA[dt])
    principal = next((a for a in todas if a.name == pm), None) or (todas[0] if todas else None)
    c = _contactos(dt, [nome], {nome: d.get(PRINCIPAL_CONTACTO[dt])}).get(nome)
    fat = {k: d.get(k) for k in ("language", "payment_terms", "orbit_iva_caixa", "orbit_imposto", "orbit_dia_pagamento",
                                 "orbit_desc_global", "orbit_desc_comercial", "orbit_metodo_pagamento",
                                 "orbit_metodo_expedicao", "orbit_obs", "orbit_obs_docs", "orbit_limite_credito")}
    fat["disabled"] = cint(d.disabled)
    if dt == "Customer":
        fat["account_manager"] = d.get("account_manager")
        lim = [x.credit_limit for x in (d.get("credit_limits") or [])]
        if lim and not fat.get("orbit_limite_credito"):
            fat["orbit_limite_credito"] = lim[0]
    try:
        copias = json.loads(d.get("orbit_copias") or "{}")
    except Exception:
        copias = {}
    return {
        "novo": 0, "name": d.name, "nome": d.get(NOME[dt]), "nif": d.tax_id or "", "website": d.get("website") or "",
        "ultima": {"quem": frappe.db.get_value("User", d.modified_by, "full_name") or d.modified_by,
                   "quando": d.modified.strftime("%d-%m-%Y às %H:%M") if d.modified else ""},
        "morada": _morada_dict(principal),
        "contacto": {"name": c.name, "nome": c.full_name or c.first_name or "", "email": c.email_id or "",
                     "telefone": c.phone or c.mobile_no or "", "obs": d.get("orbit_obs_contacto") or ""} if c
                    else {"obs": d.get("orbit_obs_contacto") or ""},
        "moradas": [_morada_dict(a) for a in todas if not principal or a.name != principal.name],
        "faturacao": fat, "copias": copias, "copias_tipos": COPIAS, "obs_rgpd": d.get("orbit_obs_rgpd") or "",
        "zonas": ZONAS, "divida": _dividas(dt, [nome]).get(nome, 0.0),
        "com_documentos": 1 if _com_documentos(dt, [nome]) else 0,
        "pode": {"gravar": frappe.has_permission(dt, "write", nome), "apagar": frappe.has_permission(dt, "delete", nome)},
    }


def _linhas_morada(texto):
    ls = [x.strip() for x in str(texto or "").splitlines() if x.strip()] or ["Desconhecido"]
    return ls[0][:140], ", ".join(ls[1:])[:140]


def _gravar_morada(dt, nome, titulo, m, tipo_morada, principal):
    a = frappe.get_doc("Address", m["name"]) if m.get("name") and frappe.db.exists("Address", m["name"]) else frappe.new_doc("Address")
    if a.is_new():
        a.address_title = (m.get("titulo") or titulo)[:140]
        a.address_type = tipo_morada
        a.append("links", {"link_doctype": dt, "link_name": nome})
    elif m.get("titulo"):
        a.address_title = m["titulo"][:140]
    a.address_line1, a.address_line2 = _linhas_morada(m.get("morada"))
    a.pincode = (m.get("cp") or "")[:20]
    a.city = (m.get("localidade") or "Desconhecido")[:140]
    a.country = m.get("pais") or "Portugal"
    a.state = m.get("zona") or ""
    if "email" in m:
        a.email_id = (m.get("email") or "").strip()
    if "telefone" in m:
        a.phone = m.get("telefone") or ""
    if "fax" in m:
        a.fax = m.get("fax") or ""
    a.is_primary_address = 1 if principal else 0
    if principal:
        a.address_type = "Billing"
    a.flags.ignore_permissions = False
    a.save()
    return a.name


def _gravar_contacto(dt, nome, d, c):
    tem = c.get("name") and frappe.db.exists("Contact", c["name"])
    if not tem and not (c.get("nome") or c.get("email") or c.get("telefone")):
        return None
    ct = frappe.get_doc("Contact", c["name"]) if tem else frappe.new_doc("Contact")
    partes = (c.get("nome") or d.get(NOME[dt]) or "").strip().split(" ", 1)
    ct.first_name = partes[0] or "Contacto"
    ct.last_name = partes[1] if len(partes) > 1 else ""
    if ct.is_new():
        ct.append("links", {"link_doctype": dt, "link_name": nome})
        ct.is_primary_contact = 1
    email = (c.get("email") or "").strip()
    if email:
        ja = next((e for e in ct.email_ids if e.email_id == email), None)
        if not ja:
            for e in ct.email_ids:
                e.is_primary = 0
            ct.append("email_ids", {"email_id": email, "is_primary": 1})
        else:
            for e in ct.email_ids:
                e.is_primary = 1 if e is ja else 0
    tel = (c.get("telefone") or "").strip()
    if tel:
        ja = next((p for p in ct.phone_nos if p.phone == tel), None)
        if not ja:
            for p in ct.phone_nos:
                p.is_primary_phone = 0
            ct.append("phone_nos", {"phone": tel, "is_primary_phone": 1})
    ct.save()
    return ct.name


@frappe.whitelist(methods=["POST"])
def gravar(tipo: str, dados: str):
    """Insere ou atualiza o cliente/fornecedor com a morada principal, o contacto, as moradas alternativas, as
    configurações de faturação, as cópias e o RGPD — numa só transação."""
    _guarda()
    dt = _dt(tipo)
    p = json.loads(dados) if isinstance(dados, str) else dados
    nome_ent = (p.get("nome") or "").strip()
    if not nome_ent:
        frappe.throw(_("Indique o nome."))
    nif = re.sub(r"\s", "", p.get("nif") or "")
    novo = not p.get("name")
    d = frappe.new_doc(dt) if novo else frappe.get_doc(dt, p["name"])
    if not novo:
        d.check_permission("write")
        if (d.tax_id or "") != nif and _com_documentos(dt, [d.name]):
            frappe.throw(_("Não pode alterar o contribuinte porque já existem documentos emitidos em seu nome."))
    if nif and nif not in ("999999990",):
        outro = frappe.db.get_value(dt, {"tax_id": nif, "name": ["!=", d.name or ""]}, "name")
        if outro:
            frappe.throw(_("O contribuinte {0} já está no {1} {2}: deve ser um valor único.").format(
                nif, "cliente" if dt == "Customer" else "fornecedor", outro))
    d.set(NOME[dt], nome_ent[:140])
    d.tax_id = nif
    d.website = (p.get("website") or "").strip()
    f = p.get("faturacao") or {}
    d.disabled = cint(f.get("disabled"))
    if f.get("language"):
        d.language = f["language"]
    for k in ("orbit_iva_caixa", "orbit_obs_docs", "orbit_dia_pagamento"):
        d.set(k, cint(f.get(k)))
    for k in ("orbit_desc_global", "orbit_desc_comercial", "orbit_limite_credito"):
        d.set(k, flt(f.get(k)))
    for k in ("orbit_imposto", "payment_terms", "orbit_metodo_pagamento"):
        d.set(k, f.get(k) or None)
    d.orbit_metodo_expedicao = f.get("orbit_metodo_expedicao") or ""
    d.orbit_obs = f.get("orbit_obs") or ""
    d.orbit_obs_contacto = (p.get("contacto") or {}).get("obs") or ""
    d.orbit_copias = json.dumps({k: cint(v) for k, v in (p.get("copias") or {}).items() if cint(v)}, ensure_ascii=False)
    d.orbit_obs_rgpd = p.get("obs_rgpd") or ""
    if dt == "Customer":
        d.account_manager = f.get("account_manager") or None
        empresa = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
        lim = flt(f.get("orbit_limite_credito"))
        linha = next((x for x in (d.get("credit_limits") or []) if x.company == empresa), None)
        if lim and empresa:
            if linha:
                linha.credit_limit = lim
            else:
                d.append("credit_limits", {"company": empresa, "credit_limit": lim})
        elif linha:
            d.remove(linha)
        if novo:
            d.customer_group = d.customer_group or frappe.db.get_single_value("Selling Settings", "customer_group") or \
                frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
            d.territory = d.territory or frappe.db.get_single_value("Selling Settings", "territory") or \
                frappe.db.get_value("Territory", {"is_group": 0}, "name")
            d.customer_type = "Company" if nif[:1] in "5689" and nif else "Individual"
    elif novo:
        d.supplier_group = d.supplier_group or frappe.db.get_single_value("Buying Settings", "supplier_group") or \
            frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
    codigo = (p.get("codigo") or "").strip()
    if novo:
        d.insert(set_name=codigo or None)
    else:
        d.save()
    m = p.get("morada") or {}
    pm = _gravar_morada(dt, d.name, nome_ent, m, "Billing", True)
    for a in p.get("moradas") or []:
        if a.get("apagar"):
            if a.get("name") and frappe.db.exists("Address", a["name"]):
                try:
                    frappe.delete_doc("Address", a["name"])
                except frappe.LinkExistsError:
                    frappe.db.set_value("Address", a["name"], "disabled", 1)
            continue
        _gravar_morada(dt, d.name, nome_ent, a, "Shipping", False)
    pc = _gravar_contacto(dt, d.name, d, p.get("contacto") or {})
    upd = {PRINCIPAL_MORADA[dt]: pm}
    if pc:
        upd[PRINCIPAL_CONTACTO[dt]] = pc
    frappe.db.set_value(dt, d.name, upd, update_modified=False)
    return {"name": d.name}


@frappe.whitelist()
def padroes(tipo: str, nome: str):
    """As configurações de faturação do cliente/fornecedor que o formulário dos documentos aplica."""
    dt = _dt(tipo)
    if not nome or not frappe.db.exists(dt, nome):
        return {}
    frappe.has_permission(dt, "read", nome, throw=True)
    v = frappe.db.get_value(dt, nome, ["orbit_desc_global", "orbit_desc_comercial", "orbit_imposto", "orbit_obs",
                                       "orbit_obs_docs", "orbit_metodo_pagamento", "payment_terms"], as_dict=True) or {}
    return {"desc_global": flt(v.get("orbit_desc_global")), "desc_comercial": flt(v.get("orbit_desc_comercial")),
            "imposto": v.get("orbit_imposto") or "", "obs": v.get("orbit_obs") if cint(v.get("orbit_obs_docs")) else "",
            "metodo_pagamento": v.get("orbit_metodo_pagamento") or "", "prazo": v.get("payment_terms") or ""}


@frappe.whitelist()
def opcoes_ficha(tipo: str = "cliente"):
    """As listas dos seletores da ficha (Idioma, Imposto, Prazo, Método de pagamento, Vendedor)."""
    _guarda()
    impostos = frappe.get_all("Item Tax Template", filters={"disabled": 0} if frappe.get_meta("Item Tax Template").has_field("disabled") else {},
                              pluck="name", order_by="name")
    impostos = [i for i in impostos if ("compra" in i.lower()) == (tipo == "fornecedor")]
    linguas = frappe.get_all("Language", filters={"enabled": 1} if frappe.get_meta("Language").has_field("enabled") else {},
                             fields=["name", "language_name"], order_by="language_name")
    pref = ["pt", "pt-PT", "en", "es", "fr"]
    linguas.sort(key=lambda x: (pref.index(x.name) if x.name in pref else 99, x.language_name or x.name))
    vendedores = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
                                fields=["name", "full_name"], order_by="full_name") if tipo == "cliente" else []
    return {"impostos": impostos, "prazos": frappe.get_all("Payment Terms Template", pluck="name", order_by="name"),
            "metodos": frappe.get_all("Mode of Payment", filters={"enabled": 1}, pluck="name", order_by="name"),
            "linguas": [{"v": l.name, "r": l.language_name or l.name} for l in linguas[:60]],
            "vendedores": [{"v": u.name, "r": u.full_name or u.name} for u in vendedores], "zonas": ZONAS,
            "paises": frappe.get_all("Country", pluck="name", order_by="name")}


@frappe.whitelist()
def verificar_vies(nif: str, pais: str = "Portugal"):
    """«Compreendi e quero verificar!»: consulta o VIES e devolve nome e morada para preencher."""
    from orbit.interface import fiscal
    _guarda()
    codigo = (frappe.db.get_value("Country", pais, "code") or "pt").upper()
    n = re.sub(r"[^0-9A-Za-z]", "", nif or "")
    if n[:2].upper() == codigo:
        n = n[2:]
    if codigo == "GR":
        codigo = "EL"
    r = fiscal.vies(codigo, n)
    if r is None:
        return {"estado": "indisponivel"}
    out = {"estado": "valido" if r["valido"] else "invalido", "nome": r.get("nome") or ""}
    if r.get("morada"):
        m = fiscal.partir_morada(r["morada"])
        out.update({"morada": m.get("address_line1") or r["morada"].split("\n")[0], "cp": m.get("pincode") or "",
                    "localidade": m.get("city") or ""})
    return out


# ── conta-corrente ───────────────────────────────────────────────────────────────────────────────────────────
def _rot_doc(vt, vn):
    if vt == "Payment Entry":
        return "Recibo"
    if vt == "Journal Entry":
        return "Lançamento"
    if vt in ("Sales Invoice", "Purchase Invoice"):
        v = frappe.db.get_value(vt, vn, ["is_return", "orbit_tipo_doc"] if frappe.get_meta(vt).has_field("orbit_tipo_doc") else ["is_return"], as_dict=True) or {}
        forn = vt == "Purchase Invoice"
        if cint(v.get("is_return")):
            return "Nota de crédito" + (" de fornecedor" if forn else "")
        return (v.get("orbit_tipo_doc") or "Fatura") + (" de fornecedor" if forn else "")
    return _(vt)


def _movimentos(dt, parte):
    r = frappe.db.sql("""select voucher_type vt, voucher_no vn, min(posting_date) data, sum(debit) d, sum(credit) c
        from `tabGL Entry` where party_type=%s and party=%s and is_cancelled=0
        group by voucher_type, voucher_no order by min(posting_date), min(creation)""", (dt, parte), as_dict=True)
    saldo, out = 0.0, []
    try:
        from orbit.interface.lista_docs import _numeros
    except Exception:
        _numeros = None
    nums = {}
    for vt in {x.vt for x in r}:
        if _numeros:
            try:
                nums.update({(vt, k): v for k, v in (_numeros(vt, [x.vn for x in r if x.vt == vt]) or {}).items()})
            except Exception:
                pass
    for x in r:
        d, c = flt(x.d, 2), flt(x.c, 2)
        if dt == "Supplier":
            d, c = c, d   # no fornecedor o que devemos fica no crédito da conta; mostra-se como no Moloni
        saldo = flt(saldo + d - c, 2)
        venc, ref = None, ""
        if x.vt in ("Sales Invoice", "Purchase Invoice"):
            campos = ["due_date", "po_no" if x.vt == "Sales Invoice" else "bill_no"]
            venc, ref = frappe.db.get_value(x.vt, x.vn, campos) or (None, "")
        elif x.vt == "Payment Entry":
            ref = frappe.db.get_value("Payment Entry", x.vn, "reference_no") or ""
        num = nums.get((x.vt, x.vn))
        if isinstance(num, (list, tuple)):
            num = num[0] if num else None
        out.append({"tipo": _rot_doc(x.vt, x.vn), "doctype": x.vt, "name": x.vn, "numero": num or x.vn,
                    "referencia": ref or "", "data": str(x.data), "venc": str(venc) if venc else "",
                    "debito": d, "credito": c, "saldo": saldo})
    return out


@frappe.whitelist()
def conta_corrente(tipo: str, parte: str, pagina: int = 1, qtd: int = 10):
    _guarda()
    dt = _dt(tipo)
    frappe.has_permission(dt, "read", parte, throw=True)
    todos = _movimentos(dt, parte)
    qtd = max(5, min(cint(qtd) or 10, 200))
    pag = max(1, cint(pagina))
    return {"linhas": todos[(pag - 1) * qtd: pag * qtd], "total": len(todos), "pagina": pag, "qtd": qtd,
            "saldo": todos[-1]["saldo"] if todos else 0.0}


@frappe.whitelist()
def conta_corrente_exportar(tipo: str, parte: str, formato: str = "csv"):
    _guarda()
    dt = _dt(tipo)
    frappe.has_permission(dt, "read", parte, throw=True)
    todos = _movimentos(dt, parte)
    nome_ent = frappe.db.get_value(dt, parte, NOME[dt]) or parte
    nome = "conta-corrente-" + frappe.scrub(nome_ent).replace("_", "-")[:40]
    data = lambda s: "-".join(reversed(s.split("-"))) if s else ""
    cab = ["Tipo de documento", "N.º doc.", "Referência", "Data de emissão", "Data de vencimento", "Débito", "Crédito", "Saldo"]
    if formato == "pdf":
        moeda = lambda v: frappe.format_value(v, {"fieldtype": "Currency"}) if v else "—"
        corpo = "<table><tr>" + "".join(f"<th{' class=n' if c in ('Débito', 'Crédito', 'Saldo') else ''}>{c}</th>" for c in cab) + "</tr>"
        for l in todos:
            corpo += (f"<tr><td>{_esc(l['tipo'])}</td><td>{_esc(l['numero'])}</td><td>{_esc(l['referencia'])}</td>"
                      f"<td>{data(l['data'])}</td><td>{data(l['venc'])}</td><td class=n>{moeda(l['debito'])}</td>"
                      f"<td class=n>{moeda(l['credito'])}</td><td class=n><b>{moeda(l['saldo'])}</b></td></tr>")
        return _pdf(f"Conta-corrente — {nome_ent}", corpo + "</table>", nome)
    return _csv(cab, [[l["tipo"], l["numero"], l["referencia"], data(l["data"]), data(l["venc"]), l["debito"],
                       l["credito"], l["saldo"]] for l in todos], nome)


# ── ficha em PDF e RGPD ──────────────────────────────────────────────────────────────────────────────────────
def _ficha_html(dt, nome, rgpd=False):
    f = ficha("cliente" if dt == "Customer" else "fornecedor", nome)
    m, c, fat = f["morada"], f["contacto"], f["faturacao"]
    def linhas(pares):
        return "<table class=ficha>" + "".join(f"<tr><td>{_esc(k)}</td><td>{_esc(v) if v not in (None, '') else '—'}</td></tr>"
                                                for k, v in pares) + "</table>"
    h = "<h2>Informação geral</h2>" + linhas([("Código", f["name"]), ("Nome", f["nome"]), ("Contribuinte", f["nif"]),
                                               ("Morada", m["morada"].replace("\n", ", ")), ("Código postal", m["cp"]),
                                               ("Localidade", m["localidade"]), ("País", m["pais"]), ("Zona geográfica", m["zona"]),
                                               ("E-mail", m["email"])])
    h += "<h2>Contactos</h2>" + linhas([("Telefone", m["telefone"]), ("Fax", m["fax"]), ("Site", f["website"]),
                                        ("Pessoa de contacto", c.get("nome")), ("E-mail do contacto", c.get("email")),
                                        ("Telefone do contacto", c.get("telefone")), ("Observações do contacto", c.get("obs"))])
    for i, a in enumerate(f["moradas"], 1):
        h += f"<h2>Morada alternativa {i}</h2>" + linhas([("Designação", a["titulo"]), ("Morada", a["morada"].replace("\n", ", ")),
                                                          ("Código postal", a["cp"]), ("Localidade", a["localidade"]), ("País", a["pais"])])
    if not rgpd:
        h += "<h2>Configurações de faturação</h2>" + linhas([
            ("Visibilidade", "Inativo" if fat.get("disabled") else "Visível"), ("Idioma", fat.get("language")),
            ("Regime de IVA de caixa", "Sim" if fat.get("orbit_iva_caixa") else "Não"), ("Imposto por defeito", fat.get("orbit_imposto")),
            ("Prazo de vencimento", fat.get("payment_terms")), ("Dia de pagamento", fat.get("orbit_dia_pagamento") or ""),
            ("Desconto global", f"{flt(fat.get('orbit_desc_global'))} %"), ("Desconto comercial", f"{flt(fat.get('orbit_desc_comercial'))} %"),
            ("Limite de crédito", frappe.format_value(flt(fat.get("orbit_limite_credito")), {"fieldtype": "Currency"})),
            ("Método de pagamento", fat.get("orbit_metodo_pagamento")), ("Método de expedição", fat.get("orbit_metodo_expedicao")),
            ("Observações", fat.get("orbit_obs"))])
    else:
        h += "<h2>Observações</h2>" + linhas([("Observações", fat.get("orbit_obs")), ("Observações RGPD", f["obs_rgpd"])])
        h += ("<p style='margin-top:14px;color:#5b6470'>Estes são todos os dados pessoais guardados nesta ficha. "
              "Os documentos fiscais emitidos guardam-se pelo prazo legal.</p>")
    return f, h


@frappe.whitelist()
def exportar_ficha(tipo: str, nome: str, rgpd: int = 0):
    _guarda()
    dt = _dt(tipo)
    f, h = _ficha_html(dt, nome, cint(rgpd))
    titulo = ("Ficha de dados pessoais — " if cint(rgpd) else ("Ficha de cliente — " if dt == "Customer" else "Ficha de fornecedor — ")) + f["nome"]
    return _pdf(titulo, h, ("dados-pessoais-" if cint(rgpd) else "ficha-") + frappe.scrub(f["nome"]).replace("_", "-")[:40])


def _email_entidade(dt, nome):
    f = ficha("cliente" if dt == "Customer" else "fornecedor", nome)
    return f, (f["morada"].get("email") or f["contacto"].get("email") or "").strip()


@frappe.whitelist(methods=["POST"])
def rgpd_enviar(tipo: str, nome: str, qual: str):
    """«Envio de dados pessoais por e-mail» (com a ficha em PDF) ou «Envio do consentimento para tratamento dos dados
    por email». Envia para o e-mail geral da ficha (ou o do contacto) a partir da conta de saída do Orbit."""
    _guarda()
    dt = _dt(tipo)
    frappe.has_permission(dt, "write", nome, throw=True)
    f, email = _email_entidade(dt, nome)
    if not email:
        frappe.throw(_("A ficha não tem e-mail: preencha o e-mail geral ou o do contacto."))
    empresa = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name") or ""
    anexos = []
    if qual == "dados":
        from frappe.utils.pdf import get_pdf
        _f, h = _ficha_html(dt, nome, True)
        html = f"<html><head><meta charset='utf-8'></head><body style=\"font-family:'DejaVu Sans';font-size:10px\"><h1>Ficha de dados pessoais — {_esc(f['nome'])}</h1>{h}</body></html>"
        anexos = [{"fname": "dados-pessoais.pdf", "fcontent": get_pdf(html)}]
        assunto = f"Os seus dados pessoais em {empresa}"
        corpo = (f"<p>Bom dia,</p><p>Em resposta ao seu direito de acesso (RGPD), seguem em anexo os dados pessoais que "
                 f"{_esc(empresa)} guarda sobre {_esc(f['nome'])}.</p><p>Para corrigir ou apagar algum dado, basta responder a este e-mail.</p>"
                 f"<p>Com os melhores cumprimentos,<br>{_esc(empresa)}</p>")
    elif qual == "consentimento":
        assunto = f"Consentimento para o tratamento dos seus dados — {empresa}"
        corpo = (f"<p>Bom dia,</p><p>{_esc(empresa)} guarda os dados de {_esc(f['nome'])} (nome, contribuinte, morada e contactos) "
                 f"para emitir documentos, prestar o serviço e comunicar consigo.</p>"
                 f"<p>Pedimos que confirme, respondendo a este e-mail, que autoriza este tratamento. Pode retirar a autorização "
                 f"em qualquer momento, também respondendo a este e-mail.</p><p>Com os melhores cumprimentos,<br>{_esc(empresa)}</p>")
    else:
        frappe.throw(_("Envio desconhecido."))
    frappe.sendmail(recipients=[email], subject=assunto, message=corpo, attachments=anexos,
                    reference_doctype=dt, reference_name=nome, now=True)
    d = frappe.get_doc(dt, nome)
    d.add_comment("Info", f"RGPD: {'dados pessoais enviados' if qual == 'dados' else 'pedido de consentimento enviado'} para {email}")
    return {"email": email}


# ── Categorias & Artigos ─────────────────────────────────────────────────────────────────────────────────────
def _raiz():
    return frappe.db.get_value("Item Group", {"parent_item_group": ["in", ["", None]]}, "name") or "All Item Groups"


@frappe.whitelist()
def categorias(pai: str = None, q: str = None, pagina: int = 1, por_pagina: int = 10):
    _guarda()
    frappe.has_permission("Item Group", "read", throw=True)
    raiz = _raiz()
    pai = pai or raiz
    filtros = {"name": ["like", f"%{q.strip()}%"]} if q else {"parent_item_group": pai}
    todas = frappe.get_all("Item Group", filters=filtros, fields=["name", "is_group", "parent_item_group"], order_by="name")
    if q:
        todas = [c for c in todas if c.name != raiz]
    total = len(todas)
    por = max(5, min(cint(por_pagina) or 10, 200))
    pag = max(1, cint(pagina))
    pagina_l = todas[(pag - 1) * por: pag * por]
    nomes = [c.name for c in pagina_l]
    subs, arts, todos_arts = {}, {}, {}
    if nomes:
        subs = dict(frappe.db.sql("select parent_item_group, count(*) from `tabItem Group` where parent_item_group in %s group by parent_item_group", (tuple(nomes),)))
        arts = dict(frappe.db.sql("select item_group, count(*) from `tabItem` where disabled=0 and item_group in %s group by item_group", (tuple(nomes),)))
        todos_arts = dict(frappe.db.sql("select item_group, count(*) from `tabItem` where item_group in %s group by item_group", (tuple(nomes),)))
    caminho, x = [], pai
    while x and x != raiz and len(caminho) < 12:
        caminho.insert(0, x)
        x = frappe.db.get_value("Item Group", x, "parent_item_group")
    return {"linhas": [{"name": c.name, "pai": c.parent_item_group, "subs": cint(subs.get(c.name)), "artigos": cint(arts.get(c.name)),
                        "eliminavel": not subs.get(c.name) and not todos_arts.get(c.name)} for c in pagina_l],
            "total": total, "pagina": pag, "por_pagina": por, "pai": pai, "raiz": raiz, "caminho": caminho,
            "pode": {"criar": frappe.has_permission("Item Group", "create"), "apagar": frappe.has_permission("Item Group", "delete"),
                     "criar_artigo": frappe.has_permission("Item", "create")}}


@frappe.whitelist(methods=["POST"])
def gravar_categoria(nome: str, pai: str = None, antigo: str = None):
    _guarda()
    nome = (nome or "").strip()
    if not nome:
        frappe.throw(_("Indique o nome da categoria."))
    pai = pai or _raiz()
    if pai and not cint(frappe.db.get_value("Item Group", pai, "is_group")):
        frappe.db.set_value("Item Group", pai, "is_group", 1)
    if antigo:
        frappe.has_permission("Item Group", "write", antigo, throw=True)
        if antigo != nome:
            frappe.rename_doc("Item Group", antigo, nome)
        if frappe.db.get_value("Item Group", nome, "parent_item_group") != pai and pai != nome:
            g = frappe.get_doc("Item Group", nome)
            g.parent_item_group = pai
            g.save()
        return {"name": nome}
    g = frappe.new_doc("Item Group")
    g.item_group_name = nome
    g.parent_item_group = pai
    g.is_group = 0
    g.insert()
    return {"name": g.name}


@frappe.whitelist(methods=["POST"])
def eliminar_categorias(nomes: str):
    _guarda()
    nomes = json.loads(nomes) if isinstance(nomes, str) else nomes
    feitos, ficaram = [], []
    for n in nomes:
        if frappe.db.exists("Item Group", {"parent_item_group": n}) or frappe.db.exists("Item", {"item_group": n}):
            ficaram.append(n)
            continue
        frappe.delete_doc("Item Group", n)
        feitos.append(n)
    return {"eliminados": feitos, "ficaram": ficaram}


def _lista_precos():
    return frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"


def _precos(nomes):
    """Preço de venda de cada artigo: o da lista por omissão; sem ele, o da primeira lista de venda que o tenha
    (no Orbit há listas por marca e por loja, o Moloni só tem um preço)."""
    if not nomes:
        return {}
    pl = _lista_precos()
    r = frappe.db.sql("""select ip.item_code, ip.price_list, ip.price_list_rate from `tabItem Price` ip
        join `tabPrice List` p on p.name = ip.price_list where p.selling = 1 and p.enabled = 1 and ip.item_code in %s
        order by (ip.price_list = %s) desc, ip.price_list, ip.valid_from desc""", (tuple(nomes), pl), as_dict=True)
    out = {}
    for x in r:
        out.setdefault(x.item_code, (flt(x.price_list_rate), x.price_list))
    return out


def _taxas_iva(nomes):
    """Taxa de IVA de cada artigo pelo modelo de imposto da linha (o primeiro, como no formulário)."""
    if not nomes:
        return {}
    r = frappe.db.sql("""select it.parent, it.item_tax_template from `tabItem Tax` it where it.parenttype='Item'
        and it.parent in %s order by it.idx""", (tuple(nomes),), as_dict=True)
    modelos = {x.item_tax_template for x in r if x.item_tax_template}
    taxa_m = {}
    if modelos:
        for m in frappe.db.sql("""select parent, max(tax_rate) t from `tabItem Tax Template Detail` where parent in %s
                group by parent""", (tuple(modelos),), as_dict=True):
            taxa_m[m.parent] = flt(m.t)
    out = {}
    for x in r:
        if x.parent not in out and x.item_tax_template:
            out[x.parent] = taxa_m.get(x.item_tax_template, 0.0)
    omissao = _taxa_omissao()
    return {n: out.get(n, omissao) for n in nomes}


def _taxa_omissao():
    """Artigo sem modelo de IVA próprio: vale o modelo de impostos de venda por omissão da empresa."""
    empresa = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
    t = frappe.db.get_value("Sales Taxes and Charges Template", {"company": empresa, "is_default": 1, "disabled": 0}, "name")
    if not t:
        return 0.0
    r = frappe.db.sql("""select max(rate) from `tabSales Taxes and Charges` where parent=%s and parenttype='Sales Taxes and Charges Template'
        and charge_type='On Net Total'""", (t,))
    return flt(r[0][0]) if r and r[0][0] else 0.0


@frappe.whitelist()
def artigos(grupo: str, q: str = None, inativos: int = 0, pagina: int = 1, por_pagina: int = 10, ordem: str = "item_name"):
    _guarda()
    frappe.has_permission("Item", "read", throw=True)
    filtros = [["item_group", "=", grupo], ["disabled", "=", 1 if cint(inativos) else 0]]
    ou = [["item_code", "like", f"%{q}%"], ["item_name", "like", f"%{q}%"]] if q else None
    total = len(frappe.get_all("Item", filters=filtros, or_filters=ou, pluck="name"))
    por = max(5, min(cint(por_pagina) or 10, 200))
    pag = max(1, cint(pagina))
    campo_ord = {"item_name": "item_name", "item_code": "item_code", "stock": "item_code", "preco": "item_name"}.get((ordem or "").split()[0], "item_name")
    linhas = frappe.get_all("Item", filters=filtros, or_filters=ou,
                            fields=["name", "item_code", "item_name", "stock_uom", "is_stock_item", "disabled"],
                            order_by=f"{campo_ord} {'desc' if (ordem or '').endswith(' desc') else 'asc'}",
                            start=(pag - 1) * por, page_length=por)
    nomes = [l.name for l in linhas]
    precos, eans, refs, stock, usados = {}, {}, {}, {}, set()
    if nomes:
        t = tuple(nomes)
        precos = _precos(nomes)
        for x in frappe.db.sql("select parent, barcode from `tabItem Barcode` where parent in %s order by idx", (t,)):
            eans.setdefault(x[0], x[1])
        for x in frappe.db.sql("select parent, supplier_part_no from `tabItem Supplier` where parent in %s and ifnull(supplier_part_no,'')!='' order by idx", (t,)):
            refs.setdefault(x[0], x[1])
        stock = dict(frappe.db.sql("select item_code, sum(actual_qty) from `tabBin` where item_code in %s group by item_code", (t,)))
        for dt in ("Sales Invoice Item", "Purchase Invoice Item", "Delivery Note Item", "Stock Ledger Entry", "Sales Order Item",
                   "Purchase Order Item", "Quotation Item"):
            usados.update(frappe.get_all(dt, filters={"item_code": ["in", nomes]}, pluck="item_code", distinct=True))
    iva = _taxas_iva(nomes)
    out = []
    for l in linhas:
        p, lista_p = precos.get(l.name) or (0.0, "")
        t = iva.get(l.name, 0.0)
        out.append({"name": l.name, "designacao": l.item_name, "referencia": l.item_code, "ref_forn": refs.get(l.name, ""),
                    "ean": eans.get(l.name, ""), "preco": p, "valor_iva": flt(p * t / 100, 3), "preco_iva": flt(p * (1 + t / 100), 2),
                    "taxa": t, "lista": lista_p, "stock": flt(stock.get(l.name)) if l.is_stock_item else None, "unidade": l.stock_uom,
                    "eliminavel": l.name not in usados})
    return {"linhas": out, "total": total, "pagina": pag, "por_pagina": por, "grupo": grupo,
            "pode": {"criar": frappe.has_permission("Item", "create"), "apagar": frappe.has_permission("Item", "delete")}}


@frappe.whitelist(methods=["POST"])
def duplicar_artigo(nome: str):
    """«Duplicar»: cópia do artigo com a referência «<ref>-C» (ou -C2, -C3…), aberta a seguir na Ficha de Artigo."""
    _guarda()
    frappe.has_permission("Item", "create", throw=True)
    orig = frappe.get_doc("Item", nome)
    novo = frappe.copy_doc(orig)
    base, i = f"{orig.item_code}-C", 1
    cod = base
    while frappe.db.exists("Item", cod):
        i += 1
        cod = f"{base}{i}"
    novo.item_code = cod
    novo.barcodes = []
    novo.insert()
    pl = _lista_precos()
    preco = frappe.db.get_value("Item Price", {"item_code": nome, "price_list": pl}, "price_list_rate")
    if preco is not None:
        frappe.get_doc({"doctype": "Item Price", "item_code": cod, "price_list": pl, "price_list_rate": preco}).insert()
    return {"name": novo.name}


@frappe.whitelist(methods=["POST"])
def eliminar_artigos(nomes: str):
    _guarda()
    nomes = json.loads(nomes) if isinstance(nomes, str) else nomes
    feitos, ficaram = [], []
    for n in nomes:
        try:
            frappe.delete_doc("Item", n)
            feitos.append(n)
        except (frappe.LinkExistsError, frappe.ValidationError):
            frappe.clear_last_message()
            ficaram.append(n)
    return {"eliminados": feitos, "ficaram": ficaram}


@frappe.whitelist()
def exportar_artigos(o_que: str = "artigos", formato: str = "csv", grupo: str = None):
    """«Exportar Listagem»: categorias ou artigos (de uma categoria ou de todas), em PDF ou CSV; «fichas» = as
    fichas de artigos em PDF (designação, referência, preço, resumo)."""
    _guarda()
    if o_que == "categorias":
        cs = [c for c in frappe.get_all("Item Group", fields=["name", "parent_item_group"], order_by="lft") if c.parent_item_group]
        n_art = dict(frappe.db.sql("select item_group, count(*) from tabItem where disabled=0 group by item_group"))
        cab = ["Categoria", "Categoria-mãe", "Artigos"]
        linhas = [[c.name, c.parent_item_group or "", cint(n_art.get(c.name))] for c in cs]
        if formato == "pdf":
            corpo = "<table><tr><th>Categoria</th><th>Categoria-mãe</th><th class=n>Artigos</th></tr>" + "".join(
                f"<tr><td>{_esc(a)}</td><td>{_esc(b)}</td><td class=n>{c}</td></tr>" for a, b, c in linhas) + "</table>"
            return _pdf("Categorias de artigos", corpo, "categorias")
        return _csv(cab, linhas, "categorias")
    filtros = {"disabled": 0}
    if grupo:
        filtros["item_group"] = grupo
    itens = frappe.get_all("Item", filters=filtros, fields=["name", "item_name", "item_group", "stock_uom", "description"],
                           order_by="item_group, item_name", limit=20000)
    nomes = [i.name for i in itens]
    precos, iva = {}, {}
    for k in range(0, len(nomes), 1000):
        bloco = tuple(nomes[k:k + 1000])
        if bloco:
            precos.update({k: v[0] for k, v in _precos(list(bloco)).items()})
            iva.update(_taxas_iva(list(bloco)))
    titulo = "Artigos" + (f" de {grupo}" if grupo else "")
    nome = "artigos" + ("-" + frappe.scrub(grupo).replace("_", "-")[:30] if grupo else "")
    if o_que == "fichas":
        corpo = ""
        for i in itens:
            p = flt(precos.get(i.name))
            corpo += (f"<div style='page-break-inside:avoid;border-bottom:1px solid #e3e7ec;padding:8px 0'><b>{_esc(i.item_name)}</b>"
                      f"<div class=sub style='margin:2px 0'>Ref.ª {_esc(i.name)} · {_esc(i.item_group)} · {_esc(i.stock_uom)}</div>"
                      f"<div>Preço sem IVA: {frappe.format_value(p, {'fieldtype': 'Currency'})} · IVA {flt(iva.get(i.name))} % · "
                      f"Preço com IVA: {frappe.format_value(flt(p * (1 + flt(iva.get(i.name)) / 100), 2), {'fieldtype': 'Currency'})}</div>"
                      f"<div style='color:#5b6470'>{frappe.utils.strip_html(i.description or '')[:600]}</div></div>")
        return _pdf("Fichas de artigos" + (f" — {grupo}" if grupo else ""), corpo, "fichas-" + nome)
    cab = ["Referência", "Designação", "Categoria", "Unidade", "Preço sem IVA", "IVA (%)", "Preço com IVA"]
    linhas = [[i.name, i.item_name, i.item_group, i.stock_uom, flt(precos.get(i.name)), flt(iva.get(i.name)),
               flt(flt(precos.get(i.name)) * (1 + flt(iva.get(i.name)) / 100), 2)] for i in itens]
    if formato == "pdf":
        corpo = "<table><tr>" + "".join(f"<th{' class=n' if 'Preço' in c or 'IVA' in c else ''}>{c}</th>" for c in cab) + "</tr>"
        for l in linhas:
            corpo += "<tr>" + "".join(f"<td{' class=n' if k >= 4 else ''}>{_esc(v)}</td>" for k, v in enumerate(l)) + "</tr>"
        return _pdf(titulo, corpo + "</table>", nome)
    return _csv(cab, linhas, nome)


# ── Importações ──────────────────────────────────────────────────────────────────────────────────────────────
COLUNAS = {
    "artigos": ["Referência", "Designação", "Categoria", "Tipo", "Unidade", "Preço sem IVA", "IVA (%)", "EAN", "Resumo"],
    "categorias": ["Categoria", "Categoria-mãe"],
    "clientes": ["Código", "Nome", "Contribuinte", "Morada", "Código postal", "Localidade", "País", "E-mail", "Telefone",
                 "Site", "Pessoa de contacto", "Observações"],
}
COLUNAS["fornecedores"] = COLUNAS["clientes"]
SINONIMOS = {
    "referencia": ["referencia", "ref", "ref.", "codigo", "codigo do artigo", "sku", "reference"],
    "designacao": ["designacao", "nome", "descricao", "name", "artigo"],
    "categoria": ["categoria", "category", "familia", "grupo"],
    "categoria-mae": ["categoria-mae", "categoria mae", "mae", "pai", "categoria pai"],
    "tipo": ["tipo", "type"], "unidade": ["unidade", "unidade de medida", "un", "unit"],
    "preco sem iva": ["preco sem iva", "preco", "pvp sem iva", "price", "preco unitario"],
    "iva (%)": ["iva (%)", "iva", "taxa", "taxa de iva", "vat"], "ean": ["ean", "codigo de barras", "barcode", "gtin"],
    "resumo": ["resumo", "observacoes", "notas"],
    "codigo": ["codigo", "numero", "n.o", "id"], "nome": ["nome", "designacao", "empresa", "name"],
    "contribuinte": ["contribuinte", "nif", "nipc", "vat", "tax id"], "morada": ["morada", "endereco", "address"],
    "codigo postal": ["codigo postal", "cp", "zip"], "localidade": ["localidade", "cidade", "city"], "pais": ["pais", "country"],
    "e-mail": ["e-mail", "email", "mail"], "telefone": ["telefone", "telemovel", "phone", "tel"], "site": ["site", "website", "url"],
    "pessoa de contacto": ["pessoa de contacto", "contacto"], "observacoes": ["observacoes", "notas"],
}


def _ler_tabela(url):
    f = frappe.get_doc("File", {"file_url": url})
    conteudo = f.get_content()
    nome = (f.file_name or url).lower()
    if nome.endswith((".xlsx", ".xls")):
        from frappe.utils.xlsxutils import read_xls_file_from_attached_file, read_xlsx_file_from_attached_file
        filas = read_xlsx_file_from_attached_file(fcontent=conteudo) if nome.endswith(".xlsx") else read_xls_file_from_attached_file(conteudo)
    else:
        texto = conteudo.decode("utf-8-sig", errors="replace") if isinstance(conteudo, bytes) else conteudo
        sep = ";" if texto.split("\n", 1)[0].count(";") >= texto.split("\n", 1)[0].count(",") else ","
        filas = list(csv.reader(io.StringIO(texto), delimiter=sep))
    filas = [r for r in filas if any(str(x or "").strip() for x in r)]
    if not filas:
        frappe.throw(_("O ficheiro está vazio."))
    cab = [_sem_acentos(x) for x in filas[0]]
    return cab, filas[1:]


def _col(cab, chave):
    for s in SINONIMOS.get(chave, [chave]):
        if s in cab:
            return cab.index(s)
    return None


def _num(v):
    s = str(v or "").strip().replace("€", "").replace("%", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _modelo_iva(taxa, empresa=None):
    """O modelo de IVA de venda com esta taxa (o mesmo que o formulário propõe por linha)."""
    from orbit.faturacao.iva_linha import opcoes
    empresa = empresa or frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
    try:
        for m in opcoes(empresa).get("modelos") or []:
            if abs(flt(m.get("taxa")) - flt(taxa)) < 0.01:
                return m.get("modelo")
    except Exception:
        pass
    return None


def _importar_artigo(r, criar_cat=True):
    ref = str(r.get("referencia") or "").strip()
    nome = str(r.get("designacao") or "").strip()
    if not ref:
        raise frappe.ValidationError("sem referência")
    cat = str(r.get("categoria") or "").strip() or None
    if cat and not frappe.db.exists("Item Group", cat):
        if not criar_cat:
            raise frappe.ValidationError(f"categoria «{cat}» não existe")
        gravar_categoria(cat)
    existe = frappe.db.exists("Item", ref)
    it = frappe.get_doc("Item", ref) if existe else frappe.new_doc("Item")
    if not existe:
        it.item_code = ref
        it.item_group = cat or _raiz()
        it.is_stock_item = 0 if _sem_acentos(r.get("tipo")).startswith("serv") else 1
        it.stock_uom = r.get("unidade") or "Nos"
    elif cat:
        it.item_group = cat
    it.item_name = (nome or it.item_name or ref)[:140]
    if r.get("resumo"):
        it.description = r["resumo"]
    if r.get("ean"):
        e = str(r["ean"]).strip()
        if e and not any(b.barcode == e for b in it.barcodes) and not frappe.db.exists("Item Barcode", {"barcode": e}):
            it.append("barcodes", {"barcode": e})
    if r.get("iva (%)") not in (None, ""):
        m = _modelo_iva(_num(r["iva (%)"]))
        if m:
            it.set("taxes", [{"item_tax_template": m}])
    it.save() if existe else it.insert()
    if r.get("preco sem iva") not in (None, ""):
        pl = _lista_precos()
        ip = frappe.db.get_value("Item Price", {"item_code": ref, "price_list": pl}, "name")
        if ip:
            frappe.db.set_value("Item Price", ip, "price_list_rate", _num(r["preco sem iva"]))
        else:
            frappe.get_doc({"doctype": "Item Price", "item_code": ref, "price_list": pl,
                            "price_list_rate": _num(r["preco sem iva"])}).insert()
    return "atualizado" if existe else "criado"


def _importar_entidade(dt, r):
    nome = str(r.get("nome") or "").strip()
    if not nome:
        raise frappe.ValidationError("sem nome")
    nif = re.sub(r"\D", "", str(r.get("contribuinte") or "")) if str(r.get("contribuinte") or "").strip()[:2].isdigit() \
        else re.sub(r"\s", "", str(r.get("contribuinte") or ""))
    nome_reg = None
    if nif and nif != "999999990":
        nome_reg = frappe.db.get_value(dt, {"tax_id": nif}, "name")
    cod = str(r.get("codigo") or "").strip()
    if not nome_reg and cod and frappe.db.exists(dt, cod):
        nome_reg = cod
    if nif == "999999990":
        return "ignorado"
    dados = {"name": nome_reg, "nome": nome, "nif": nif, "website": r.get("site") or "",
             "morada": {"morada": r.get("morada") or "Desconhecido", "cp": r.get("codigo postal") or "",
                        "localidade": r.get("localidade") or "Desconhecido", "pais": _pais(r.get("pais")),
                        "email": r.get("e-mail") or "", "telefone": r.get("telefone") or ""},
             "contacto": {"nome": r.get("pessoa de contacto") or ""},
             "faturacao": {"orbit_obs": r.get("observacoes") or "", "language": "pt"}}
    if nome_reg:
        atual = ficha("cliente" if dt == "Customer" else "fornecedor", nome_reg)
        for k, v in atual["morada"].items():
            if not dados["morada"].get(k) or (k in ("morada", "localidade") and dados["morada"][k] == "Desconhecido" and v):
                dados["morada"][k] = v
        dados["nif"] = dados["nif"] or atual["nif"]
        dados["website"] = dados["website"] or atual["website"]
        dados["contacto"]["name"] = atual["contacto"].get("name")
        fat = dict(atual["faturacao"])
        if r.get("observacoes"):
            fat["orbit_obs"] = r["observacoes"]
        dados["faturacao"] = fat
        dados["copias"], dados["obs_rgpd"] = atual["copias"], atual["obs_rgpd"]
        if not dados["contacto"]["nome"]:
            dados["contacto"] = atual["contacto"]
    elif cod:
        dados["codigo"] = cod
    gravar("cliente" if dt == "Customer" else "fornecedor", json.dumps(dados))
    return "atualizado" if nome_reg else "criado"


def _pais(v):
    v = str(v or "").strip()
    if not v:
        return "Portugal"
    if len(v) == 2:
        return frappe.db.get_value("Country", {"code": v.lower()}, "name") or "Portugal"
    return frappe.db.get_value("Country", v, "name") or frappe.db.get_value("Country", {"name": ["like", v]}, "name") or "Portugal"


@frappe.whitelist()
def modelo(tabela: str):
    """O modelo em CSV de cada tabela (o «Clique aqui para aceder» do Moloni)."""
    if tabela not in COLUNAS:
        frappe.throw(_("Tabela desconhecida."))
    exemplo = {"artigos": ["ABC-001", "Cadeira de escritório", "Mobiliário", "Produto", "Nos", "89,90", "23", "5601234567890", ""],
               "categorias": ["Mobiliário", ""],
               "clientes": ["", "Empresa Exemplo, Lda", "500000000", "Rua de Exemplo, 1", "1000-001", "Lisboa", "Portugal",
                            "geral@exemplo.pt", "210000000", "exemplo.pt", "Ana Silva", ""]}
    exemplo["fornecedores"] = exemplo["clientes"]
    return _csv(COLUNAS[tabela], [exemplo[tabela]], "modelo-" + tabela)


def _chave_trab(utilizador):
    return f"orbit:importacao:{utilizador}"


@frappe.whitelist(methods=["POST"])
def importar(tabela: str, ficheiro: str):
    """Lê o ficheiro já carregado (File) e importa em segundo plano; o estado lê-se em `estado_importacao`."""
    _guarda()
    dt = {"artigos": "Item", "categorias": "Item Group", "clientes": "Customer", "fornecedores": "Supplier"}.get(tabela)
    if not dt:
        frappe.throw(_("Tabela desconhecida."))
    frappe.has_permission(dt, "create", throw=True)
    cab, filas = _ler_tabela(ficheiro)
    chaves = {"artigos": ["referencia", "designacao", "categoria", "tipo", "unidade", "preco sem iva", "iva (%)", "ean", "resumo"],
              "categorias": ["categoria", "categoria-mae"],
              "clientes": ["codigo", "nome", "contribuinte", "morada", "codigo postal", "localidade", "pais", "e-mail",
                           "telefone", "site", "pessoa de contacto", "observacoes"]}
    chaves["fornecedores"] = chaves["clientes"]
    pos = {k: _col(cab, k) for k in chaves[tabela]}
    obrig = {"artigos": "referencia", "categorias": "categoria", "clientes": "nome", "fornecedores": "nome"}[tabela]
    if pos[obrig] is None:
        frappe.throw(_("Falta a coluna «{0}» na primeira linha do ficheiro (veja o modelo).").format(
            next(c for c in COLUNAS[tabela] if _sem_acentos(c) == obrig)))
    regs = [{k: (str(f[i]).strip() if i is not None and i < len(f) and f[i] is not None else "") for k, i in pos.items()} for f in filas]
    estado = {"tabela": tabela, "total": len(regs), "feitos": 0, "criados": 0, "atualizados": 0, "erros": [], "fim": 0}
    frappe.cache().set_value(_chave_trab(frappe.session.user), estado, expires_in_sec=86400)
    frappe.enqueue("orbit.interface.tabelas._correr_importacao", queue="long", timeout=7200, tabela=tabela, regs=regs,
                   utilizador=frappe.session.user, enqueue_after_commit=True)
    return estado


def _correr_importacao(tabela, regs, utilizador, saft=False):
    frappe.set_user(utilizador)
    chave = _chave_trab(utilizador)
    estado = frappe.cache().get_value(chave) or {"total": len(regs), "feitos": 0, "criados": 0, "atualizados": 0, "erros": []}
    dt = {"clientes": "Customer", "fornecedores": "Supplier"}.get(tabela)
    for i, r in enumerate(regs, 1):
        try:
            if tabela == "artigos":
                res = _importar_artigo(r)
            elif tabela == "categorias":
                nome = r.get("categoria") or ""
                if frappe.db.exists("Item Group", nome):
                    res = "atualizado"
                else:
                    mae = r.get("categoria-mae") or None
                    if mae and not frappe.db.exists("Item Group", mae):
                        gravar_categoria(mae)
                    gravar_categoria(nome, mae)
                    res = "criado"
            else:
                res = _importar_entidade(dt, r)
            frappe.db.commit()
            if res == "criado":
                estado["criados"] += 1
            elif res == "atualizado":
                estado["atualizados"] += 1
        except Exception as e:
            frappe.db.rollback()
            frappe.clear_messages()
            if len(estado["erros"]) < 200:
                estado["erros"].append({"linha": r.get("_linha") or (i + 1), "erro": str(e)[:200].replace("\n", " ")})
        estado["feitos"] = i
        if i % 20 == 0:
            frappe.cache().set_value(chave, estado, expires_in_sec=86400)
    if not saft:
        estado["fim"] = 1
    frappe.cache().set_value(chave, estado, expires_in_sec=86400)
    return estado


@frappe.whitelist()
def estado_importacao():
    return frappe.cache().get_value(_chave_trab(frappe.session.user)) or {}


# SAF-T PT ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _saft_registos(url, partes):
    import xml.etree.ElementTree as ET
    f = frappe.get_doc("File", {"file_url": url})
    conteudo = f.get_content()
    raiz = ET.fromstring(conteudo if isinstance(conteudo, bytes) else conteudo.encode("utf-8"))
    def tag(e):
        return e.tag.split("}", 1)[-1]
    def filho(e, nome):
        for c in e:
            if tag(c) == nome:
                return c
        return None
    def txt(e, *caminho):
        for n in caminho:
            if e is None:
                return ""
            e = filho(e, n)
        return (e.text or "").strip() if e is not None else ""
    master = next((c for c in raiz if tag(c) == "MasterFiles"), None)
    if master is None:
        frappe.throw(_("O ficheiro não é um SAF-T PT (falta MasterFiles)."))
    out = {"clientes": [], "fornecedores": [], "artigos": [], "impostos": []}
    for e in master:
        t = tag(e)
        if t in ("Customer", "Supplier") and (("clientes" if t == "Customer" else "fornecedores") in partes):
            nif = txt(e, "CustomerTaxID" if t == "Customer" else "SupplierTaxID")
            if nif == "999999990":
                continue
            mor = filho(e, "BillingAddress")
            out["clientes" if t == "Customer" else "fornecedores"].append({
                "codigo": "", "nome": txt(e, "CompanyName"), "contribuinte": nif,
                "morada": txt(mor, "AddressDetail") if mor is not None else "", "codigo postal": txt(mor, "PostalCode") if mor is not None else "",
                "localidade": txt(mor, "City") if mor is not None else "", "pais": txt(mor, "Country") if mor is not None else "",
                "telefone": txt(e, "Telephone"), "e-mail": txt(e, "Email"), "site": txt(e, "Website")})
        elif t == "Product" and "artigos" in partes:
            out["artigos"].append({"referencia": txt(e, "ProductCode"), "designacao": txt(e, "ProductDescription"),
                                   "categoria": txt(e, "ProductGroup"), "tipo": "servico" if txt(e, "ProductType") == "S" else "produto",
                                   "ean": txt(e, "ProductNumberCode") if txt(e, "ProductNumberCode") != txt(e, "ProductCode") else ""})
        elif t == "TaxTable" and "impostos" in partes:
            for te in e:
                if txt(te, "TaxType") == "IVA":
                    out["impostos"].append({"regiao": txt(te, "TaxCountryRegion"), "codigo": txt(te, "TaxCode"),
                                            "taxa": txt(te, "TaxPercentage"), "descricao": txt(te, "Description")})
    return out


@frappe.whitelist(methods=["POST"])
def importar_saft(ficheiro: str, partes: str):
    _guarda()
    partes = json.loads(partes) if isinstance(partes, str) else partes
    regs = _saft_registos(ficheiro, partes)
    impostos = []
    for i in regs["impostos"]:
        m = _modelo_iva(_num(i["taxa"])) if i["taxa"] else None
        impostos.append({"taxa": i["taxa"], "regiao": i["regiao"], "existe": bool(m), "modelo": m or ""})
    total = sum(len(regs[k]) for k in ("clientes", "fornecedores", "artigos"))
    estado = {"tabela": "saft", "total": total, "feitos": 0, "criados": 0, "atualizados": 0, "erros": [], "fim": 0,
              "impostos": impostos, "partes": {k: len(regs[k]) for k in ("clientes", "fornecedores", "artigos")}}
    frappe.cache().set_value(_chave_trab(frappe.session.user), estado, expires_in_sec=86400)
    frappe.enqueue("orbit.interface.tabelas._correr_saft", queue="long", timeout=7200, regs=regs,
                   utilizador=frappe.session.user, enqueue_after_commit=True)
    return estado


def _correr_saft(regs, utilizador):
    chave = _chave_trab(utilizador)
    feitos = 0
    for tabela in ("clientes", "fornecedores", "artigos"):
        if not regs.get(tabela):
            continue
        estado = frappe.cache().get_value(chave) or {}
        base = feitos
        _correr_importacao(tabela, regs[tabela], utilizador, saft=True)
        estado = frappe.cache().get_value(chave) or {}
        feitos = base + len(regs[tabela])
        estado["feitos"] = feitos
        frappe.cache().set_value(chave, estado, expires_in_sec=86400)
    estado = frappe.cache().get_value(chave) or {}
    estado["fim"] = 1
    estado["feitos"] = estado.get("total", feitos)
    frappe.cache().set_value(chave, estado, expires_in_sec=86400)
