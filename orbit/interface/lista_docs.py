# Listas de documentos ao estilo do Moloni (L0 do plano docs/PLANO-ORBIT-UI-MOLONI.md, 23-12-2026)
#
# As listas de Faturas, Notas de crédito, Guias, Recibos, Encomendas, Orçamentos e documentos de fornecedor com as
# colunas do Moloni (N.º, Data, Cliente, Contribuinte, Ilíquido, Desc. Com., Desc. Glob., Impostos, Total Liq.,
# Data Venc., Estado, Dívida %), a pesquisa simples com «Pesquisar em…», a pesquisa avançada (intervalo de datas,
# clientes, utilizadores, estado, conciliação, séries) e, por linha, o n.º do programa certificado e os envios por
# e-mail. As permissões são as de quem usa (frappe.get_list); o browser nunca escreve SQL.
import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from orbit.interface.api import _guarda

DC = "Documento Certificado"
POR_PAGINA = 40

# doctype → onde estão a parte, as datas, o total e a dívida
CONF = {
    "Sales Invoice": {"parte": "customer", "nome": "customer_name", "data": "posting_date", "venc": "due_date",
                      "divida": "outstanding_amount", "itens": "Sales Invoice Item", "parte_dt": "Customer"},
    "Delivery Note": {"parte": "customer", "nome": "customer_name", "data": "posting_date", "venc": None,
                      "divida": None, "itens": "Delivery Note Item", "parte_dt": "Customer"},
    "Sales Order": {"parte": "customer", "nome": "customer_name", "data": "transaction_date", "venc": "delivery_date",
                    "divida": None, "itens": "Sales Order Item", "parte_dt": "Customer"},
    "Quotation": {"parte": "party_name", "nome": "customer_name", "data": "transaction_date", "venc": "valid_till",
                  "divida": None, "itens": "Quotation Item", "parte_dt": None},
    "Payment Entry": {"parte": "party", "nome": "party_name", "data": "posting_date", "venc": None, "divida": None,
                      "itens": None, "parte_dt": None, "total": "paid_amount"},
    "Purchase Invoice": {"parte": "supplier", "nome": "supplier_name", "data": "posting_date", "venc": "due_date",
                         "divida": "outstanding_amount", "itens": "Purchase Invoice Item", "parte_dt": "Supplier",
                         "origem": "bill_no"},
    "Purchase Order": {"parte": "supplier", "nome": "supplier_name", "data": "transaction_date", "venc": "schedule_date",
                       "divida": None, "itens": "Purchase Order Item", "parte_dt": "Supplier"},
    "Purchase Receipt": {"parte": "supplier", "nome": "supplier_name", "data": "posting_date", "venc": None,
                         "divida": None, "itens": "Purchase Receipt Item", "parte_dt": "Supplier"},
}

# as colunas que se podem escolher (painel «Escolha as colunas que deseja ver na listagem»)
COLUNAS = {
    "origem": "Série/Número de origem", "numero": "N.º", "ref_cliente": "Ref.ª Cliente", "data": "Data",
    "parte": "Cliente", "morada": "Morada", "contactos": "Contactos", "nif": "Contribuinte", "iliquido": "Ilíquido",
    "desc_com": "Desc. Com.", "desc_glob": "Desc. Glob.", "impostos": "Impostos", "total": "Total Liq.",
    "venc": "Data Venc.", "estado": "Estado", "pago": "Pago", "divida": "Dívida", "serie": "Série",
    "modificado": "Data de Modificação",
}
PADRAO = {
    "Sales Invoice": ["numero", "data", "parte", "nif", "iliquido", "desc_com", "desc_glob", "impostos", "total",
                      "venc", "estado", "divida"],
    "Sales Invoice/devolucao": ["numero", "data", "parte", "nif", "iliquido", "impostos", "total", "estado"],
    "Delivery Note": ["numero", "data", "parte", "nif", "iliquido", "impostos", "total", "estado"],
    "Delivery Note/devolucao": ["numero", "data", "parte", "nif", "iliquido", "impostos", "total", "estado"],
    "Sales Order": ["numero", "data", "parte", "nif", "iliquido", "impostos", "total", "venc", "estado"],
    "Quotation": ["numero", "data", "parte", "nif", "iliquido", "impostos", "total", "venc", "estado"],
    "Payment Entry": ["numero", "data", "parte", "nif", "total", "estado"],
    "Purchase Invoice": ["origem", "numero", "data", "parte", "nif", "iliquido", "desc_com", "impostos", "total",
                         "venc", "estado", "divida"],
    "Purchase Invoice/devolucao": ["origem", "numero", "data", "parte", "nif", "iliquido", "impostos", "total", "estado"],
    "Purchase Order": ["numero", "data", "parte", "nif", "iliquido", "impostos", "total", "venc", "estado"],
    "Purchase Receipt": ["numero", "data", "parte", "nif", "iliquido", "impostos", "total", "estado"],
    "Purchase Receipt/devolucao": ["numero", "data", "parte", "nif", "iliquido", "impostos", "total", "estado"],
}
ESTADOS = {0: "Rascunho", 1: "Fechado", 2: "Anulado"}
TIPO = {"Quotation": "Orçamento", "Sales Order": "Encomenda", "Delivery Note": "Guia de transporte", "Sales Invoice": "Fatura",
        "Payment Entry": "Recibo", "Material Request": "Pedido de material", "Supplier Quotation": "Cotação de fornecedor",
        "Purchase Order": "Encomenda a fornecedor", "Purchase Receipt": "Receção", "Purchase Invoice": "Fatura de fornecedor"}
# os campos de «Pesquisar em documentos» → campo do documento
PESQ_DOC = {"numero": "N.º / Série", "parte": "Nome", "nif": "Contribuinte", "morada": "Morada", "email": "E-mail",
            "ref_cliente": "Referência do cliente", "observacoes": "Observações", "total": "Total líquido"}
PESQ_ART = {"art_ref": "Referência do artigo", "art_nome": "Designação"}


def _conf(doctype):
    _guarda()
    if doctype not in CONF or not frappe.has_permission(doctype, "read"):
        frappe.throw(_("Sem acesso a esta lista."), frappe.PermissionError)
    return CONF[doctype]


def _tem(doctype, campo):
    return bool(campo) and frappe.get_meta(doctype).has_field(campo)


def _parte_rotulo(doctype, devolucao, payment_type):
    if doctype.startswith("Purchase") or payment_type == "Pay":
        return "Fornecedor"
    return "Cliente"


@frappe.whitelist()
def opcoes(doctype: str, devolucao: int = 0, payment_type: str = None):
    """As colunas, os campos de pesquisa e as listas da pesquisa avançada (séries e utilizadores)."""
    c = _conf(doctype)
    m = frappe.get_meta(doctype)
    chave = doctype + ("/devolucao" if cint(devolucao) else "")
    cols = [k for k in COLUNAS if _coluna_possivel(doctype, k)]
    series = []
    if m.has_field("orbit_marca"):
        series = [x for x in frappe.get_all(doctype, distinct=True, pluck="orbit_marca", filters={"orbit_marca": ["is", "set"]},
                                            order_by="orbit_marca asc") if x]
    utilizadores = frappe.get_all(doctype, distinct=True, pluck="owner", order_by="owner asc", limit=50)
    nomes = {u.name: u.full_name for u in frappe.get_all("User", filters={"name": ["in", utilizadores]},
                                                          fields=["name", "full_name"])}
    rot = dict(COLUNAS)
    rot["parte"] = _parte_rotulo(doctype, devolucao, payment_type)
    if doctype == "Sales Order":
        rot["venc"] = "Data de entrega"
    elif doctype == "Quotation":
        rot["venc"] = "Válido até"
    elif doctype == "Purchase Order":
        rot["venc"] = "Data prevista"
    return {"colunas": [{"k": k, "r": rot[k]} for k in cols], "padrao": [k for k in PADRAO.get(chave, PADRAO.get(doctype, [])) if k in cols],
            "pesq_doc": [{"k": k, "r": v} for k, v in PESQ_DOC.items() if _pesq_possivel(doctype, k)],
            "pesq_art": [{"k": k, "r": v} for k, v in PESQ_ART.items()] if c.get("itens") else [],
            "series": series, "utilizadores": [{"v": u, "r": nomes.get(u) or u} for u in utilizadores],
            "tem_divida": bool(c.get("divida")), "parte_rotulo": rot["parte"],
            "pode": {"criar": frappe.has_permission(doctype, "create"), "apagar": frappe.has_permission(doctype, "delete")}}


def _coluna_possivel(doctype, k):
    c = CONF[doctype]
    if k == "origem":
        return bool(c.get("origem"))
    if k in ("divida", "pago"):
        return bool(c.get("divida"))
    if k == "venc":
        return bool(c.get("venc"))
    if k in ("iliquido", "desc_com", "desc_glob", "impostos"):
        return doctype != "Payment Entry"
    if k == "ref_cliente":
        return _tem(doctype, "po_no")
    if k == "morada":
        return _tem(doctype, "address_display")
    if k == "contactos":
        return _tem(doctype, "contact_email")
    if k == "serie":
        return _tem(doctype, "orbit_marca")
    return True


def _pesq_possivel(doctype, k):
    return {"morada": _tem(doctype, "address_display"), "email": _tem(doctype, "contact_email"),
            "ref_cliente": _tem(doctype, "po_no"), "observacoes": _tem(doctype, "remarks"),
            "nif": doctype != "Payment Entry" and _tem(doctype, "tax_id") or bool(CONF[doctype].get("parte_dt"))}.get(k, True)


def _numeros(doctype, nomes) -> dict:
    """{documento: (número no programa certificado, estado do envio)}."""
    if not nomes or not frappe.db.table_exists(DC):
        return {}
    out = {}
    for r in frappe.get_all(DC, filters={"documento_tipo": doctype, "documento": ["in", nomes]},
                            fields=["documento", "numero", "estado", "tipo"], order_by="creation asc", ignore_permissions=True):
        if r.tipo == "proforma":
            continue
        out[r.documento] = (r.numero or "", r.estado or "")
    return out


def _docs_por_numero(doctype, q) -> list:
    if not frappe.db.table_exists(DC):
        return []
    return frappe.get_all(DC, filters={"documento_tipo": doctype, "numero": ["like", f"%{q}%"]}, pluck="documento",
                          ignore_permissions=True, limit=200)


def _nifs(doctype, c, linhas) -> dict:
    if doctype == "Payment Entry":
        out = {}
        for pt in ("Customer", "Supplier"):
            ps = list({l.party for l in linhas if l.party_type == pt and l.party})
            if ps:
                out.update({(pt, x.name): x.tax_id for x in frappe.get_all(pt, filters={"name": ["in", ps]}, fields=["name", "tax_id"])})
        return {l.name: out.get((l.party_type, l.party)) or "" for l in linhas}
    if _tem(doctype, "tax_id"):
        return {l.name: l.get("tax_id") or "" for l in linhas}
    pdt = c.get("parte_dt")
    if not pdt:   # orçamento: cliente ou lead
        cl = list({l.get(c["parte"]) for l in linhas if l.get("quotation_to") == "Customer" and l.get(c["parte"])})
        t = {x.name: x.tax_id for x in frappe.get_all("Customer", filters={"name": ["in", cl]}, fields=["name", "tax_id"])} if cl else {}
        return {l.name: t.get(l.get(c["parte"])) or "" for l in linhas}
    ps = list({l.get(c["parte"]) for l in linhas if l.get(c["parte"])})
    t = {x.name: x.tax_id for x in frappe.get_all(pdt, filters={"name": ["in", ps]}, fields=["name", "tax_id"])} if ps else {}
    return {l.name: t.get(l.get(c["parte"])) or "" for l in linhas}


def _desc_com(c, nomes) -> dict:
    """Desconto comercial das linhas. Só nas vendas: nas compras o «preço de tabela» do ERPNext é o último preço de
    compra do artigo (ex.: GASTO-DOCS a 187,60 €), e a diferença para o preço da fatura não é desconto nenhum."""
    if not c.get("itens") or not nomes or c["itens"].startswith("Purchase"):
        return {}
    m = frappe.get_meta(c["itens"])
    if not m.has_field("discount_amount"):
        return {}
    out = {}
    for r in frappe.get_all(c["itens"], filters={"parent": ["in", nomes], "discount_percentage": [">", 0]},
                            fields=["parent", "qty", "discount_amount"], ignore_permissions=True):
        out[r.parent] = out.get(r.parent, 0) + abs(flt(r.qty)) * flt(r.discount_amount)
    return out


def _envios(doctype, nomes) -> dict:
    if not nomes:
        return {}
    out = {}
    for r in frappe.get_all("Communication", filters={"reference_doctype": doctype, "reference_name": ["in", nomes],
                                                      "communication_medium": "Email", "sent_or_received": "Sent"},
                            fields=["reference_name"], ignore_permissions=True):
        out[r.reference_name] = out.get(r.reference_name, 0) + 1
    return out


def _filtros(doctype, c, base, pesquisa, campos_doc, campos_art, avancada):
    filtros = [list(f) for f in (base or [])]
    ou = []
    q = (pesquisa or "").strip()
    if q:
        campos_doc = campos_doc or list(PESQ_DOC)
        mapa = {"parte": [c["nome"], c["parte"]], "nif": ["tax_id"] if _tem(doctype, "tax_id") else [],
                "morada": ["address_display"], "email": ["contact_email"], "ref_cliente": ["po_no"],
                "observacoes": ["remarks"], "numero": ["name"] + ([c["origem"]] if c.get("origem") else [])}
        for k in campos_doc:
            for f in mapa.get(k, []):
                if _tem(doctype, f) or f in ("name",):
                    ou.append([doctype, f, "like", f"%{q}%"])
        if "total" in campos_doc:
            try:
                v = flt(q.replace("€", "").replace(".", "").replace(",", ".").strip())
                if v:
                    ou.append([doctype, c.get("total") or "grand_total", "=", v])
            except Exception:  # noqa: BLE001
                pass
        nomes = []
        if "numero" in campos_doc:
            nomes += _docs_por_numero(doctype, q)
        if "nif" in campos_doc and c.get("parte_dt") and not _tem(doctype, "tax_id"):
            ps = frappe.get_all(c["parte_dt"], filters={"tax_id": ["like", f"%{q}%"]}, pluck="name", limit=200)
            if ps:
                ou.append([doctype, c["parte"], "in", ps])
        if c.get("itens") and campos_art:
            fa = [[c["itens"], {"art_ref": "item_code", "art_nome": "item_name"}[k], "like", f"%{q}%"] for k in campos_art
                  if k in ("art_ref", "art_nome")]
            for f in fa:
                nomes += frappe.get_all(c["itens"], filters=[f], pluck="parent", ignore_permissions=True, limit=500)
        if nomes:
            ou.append([doctype, "name", "in", list(set(nomes))])
        if not ou:
            ou.append([doctype, "name", "like", f"%{q}%"])
    a = avancada or {}
    campo_data = {"criacao": "creation", "modificacao": "modified"}.get(a.get("controlar"), c["data"])
    if a.get("de"):
        filtros.append([campo_data, ">=", a["de"] + (" 00:00:00" if campo_data in ("creation", "modified") else "")])
    if a.get("ate"):
        filtros.append([campo_data, "<=", a["ate"] + (" 23:59:59" if campo_data in ("creation", "modified") else "")])
    if a.get("partes"):
        filtros.append([c["parte"], "in", a["partes"]])
    if a.get("utilizadores"):
        filtros.append(["owner", "in", a["utilizadores"]])
    est = [int(x) for x in (a.get("estados") or []) if str(x) in ("0", "1", "2")]
    if est:
        filtros.append(["docstatus", "in", est])
    if a.get("series") and _tem(doctype, "orbit_marca"):
        filtros.append(["orbit_marca", "in", a["series"]])
    conc = a.get("conciliado") or []
    if conc and c.get("divida") and len(conc) < 3:
        g, o = "grand_total", c["divida"]
        cond = []
        if "sem" in conc:
            cond.append(f"`tab{doctype}`.`{o}` = `tab{doctype}`.`{g}`")
        if "parcial" in conc:
            cond.append(f"(`tab{doctype}`.`{o}` > 0 and `tab{doctype}`.`{o}` < `tab{doctype}`.`{g}`)")
        if "total" in conc:
            cond.append(f"`tab{doctype}`.`{o}` <= 0")
        nomes = frappe.db.sql(f"select name from `tab{doctype}` where docstatus = 1 and ({' or '.join(cond)})", pluck=True)
        filtros.append(["name", "in", nomes or ["__nenhum__"]])
    return filtros, ou


@frappe.whitelist()
def lista(doctype: str, base: str = None, pesquisa: str = None, campos_doc: str = None, campos_art: str = None,
          avancada: str = None, ordem: str = None, pagina: int = 0, por: int = POR_PAGINA):
    c = _conf(doctype)
    base = json.loads(base) if isinstance(base, str) and base else (base or [])
    campos_doc = json.loads(campos_doc) if isinstance(campos_doc, str) and campos_doc else campos_doc
    campos_art = json.loads(campos_art) if isinstance(campos_art, str) and campos_art else campos_art
    avancada = json.loads(avancada) if isinstance(avancada, str) and avancada else (avancada or {})
    filtros, ou = _filtros(doctype, c, base, pesquisa, campos_doc, campos_art, avancada)
    ordens = {"numero": "name", "data": c["data"], "parte": c["nome"], "total": c.get("total") or "grand_total",
              "venc": c.get("venc") or c["data"], "modificado": "modified"}
    k, _s, sentido = (ordem or "data desc").partition(" ")
    order_by = f"{ordens.get(k, c['data'])} {'asc' if sentido == 'asc' else 'desc'}, creation desc"
    total_campo = c.get("total") or "grand_total"
    campos = ["name", "docstatus", "owner", "modified", c["parte"], c["nome"], c["data"], total_campo]
    for f in ("is_return", "status", "tax_id", "po_no", "address_display", "contact_email", "contact_mobile", "orbit_marca",
              "total", "discount_amount", "total_taxes_and_charges", "grand_total", "currency", "quotation_to",
              "party_type", "payment_type", c.get("venc"), c.get("divida"), c.get("origem"), "return_against"):
        if f and f not in campos and (_tem(doctype, f) or f in ("status",)) and frappe.get_meta(doctype).has_field(f):
            campos.append(f)
    por = max(1, min(cint(por) or POR_PAGINA, 200))
    todos = frappe.get_list(doctype, filters=filtros, or_filters=ou or None, pluck="name", limit_page_length=0)
    linhas = frappe.get_list(doctype, filters=filtros, or_filters=ou or None, fields=campos, order_by=order_by,
                             limit_start=cint(pagina) * por, limit_page_length=por)
    nomes = [l.name for l in linhas]
    nums, nifs, dcom, env = _numeros(doctype, nomes), _nifs(doctype, c, linhas), _desc_com(c, nomes), _envios(doctype, nomes)
    out = []
    for l in linhas:
        n, est_envio = nums.get(l.name, ("", ""))
        tot = flt(l.get(total_campo))
        div = flt(l.get(c["divida"])) if c.get("divida") else None
        dc = dcom.get(l.name, 0)
        out.append({
            "name": l.name, "numero": n, "envio": est_envio, "docstatus": l.docstatus,
            "estado": ESTADOS.get(l.docstatus, ""), "estado_erp": l.get("status") or "",
            "data": str(l.get(c["data"]) or ""), "parte": l.get(c["nome"]) or l.get(c["parte"]) or "",
            "parte_id": l.get(c["parte"]) or "", "nif": nifs.get(l.name, ""),
            "iliquido": flt(l.get("total")) + dc if l.get("total") is not None else None, "desc_com": dc,
            "desc_glob": flt(l.get("discount_amount")), "impostos": flt(l.get("total_taxes_and_charges")),
            "total": tot, "venc": str(l.get(c["venc"]) or "") if c.get("venc") else "",
            "divida": (round(100 * div / tot) if tot else 0) if div is not None and l.docstatus == 1 and not cint(l.get("is_return")) else None,
            "pago": (tot - div) if div is not None else None,
            "origem": l.get(c["origem"]) or "" if c.get("origem") else "", "ref_cliente": l.get("po_no") or "",
            "morada": (l.get("address_display") or "").replace("<br>", "\n"),
            "contactos": " · ".join(x for x in (l.get("contact_email"), l.get("contact_mobile")) if x),
            "serie": l.get("orbit_marca") or "", "modificado": str(l.modified)[:16], "moeda": l.get("currency") or "EUR",
            "envios": env.get(l.name, 0), "devolucao": cint(l.get("is_return")),
            "converte": l.docstatus == 1 and not cint(l.get("is_return")) or (doctype == "Quotation" and l.docstatus == 0),
        })
    return {"linhas": out, "total": len(todos), "pagina": cint(pagina), "por": por}


@frappe.whitelist()
def relacionados(doctype: str, name: str):
    """Os documentos que deram origem a este e os que nasceram dele (modal «Documentos relacionados»)."""
    _conf(doctype)
    from orbit.interface.emitir import associados
    ordem = ["Quotation", "Sales Order", "Delivery Note", "Sales Invoice", "Payment Entry"]
    compras = ["Material Request", "Supplier Quotation", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Payment Entry"]
    try:
        lista_ = associados(doctype, name) if doctype in ordem else []
    except Exception:  # noqa: BLE001
        lista_ = []
    d = frappe.get_doc(doctype, name)
    seq = compras if doctype.startswith("Purchase") else ordem
    pos = seq.index(doctype) if doctype in seq else 0
    origem, destino = [], []
    nums = {}
    for x in lista_:
        nums.setdefault(x["doctype"], []).append(x["name"])
    num = {}
    for dt, ns in nums.items():
        num.update({(dt, k): v[0] for k, v in _numeros(dt, ns).items()})
    for x in lista_:
        x["numero"] = num.get((x["doctype"], x["name"]), "")
        x["tipo"] = TIPO.get(x["doctype"], x.get("tipo"))
        i = seq.index(x["doctype"]) if x["doctype"] in seq else 9
        if d.get("return_against") == x["name"] or (i < pos):
            origem.append(x)
        else:
            destino.append(x)
    if d.get("return_against") and not any(x["name"] == d.return_against for x in origem):
        origem.append({"doctype": doctype, "name": d.return_against, "tipo": TIPO.get(doctype, _(doctype)), "numero":
                       _numeros(doctype, [d.return_against]).get(d.return_against, ("",))[0]})
    for r in frappe.get_all(doctype, filters={"return_against": name, "docstatus": ["<", 2]}, pluck="name") if _tem(doctype, "return_against") else []:
        if not any(x["name"] == r for x in destino):
            destino.append({"doctype": doctype, "name": r, "tipo": "Devolução / nota de crédito",
                            "numero": _numeros(doctype, [r]).get(r, ("",))[0]})
    titulo = _numeros(doctype, [name]).get(name, (name,))[0] or name
    return {"titulo": titulo, "origem": origem, "destino": destino}


@frappe.whitelist(methods=["POST"])
def eliminar(doctype: str, nomes: str):
    """«Eliminar» da lista: só rascunhos (como no Moloni)."""
    _conf(doctype)
    nomes = json.loads(nomes) if isinstance(nomes, str) else nomes
    feitos, recusados = [], []
    for n in nomes[:100]:
        if frappe.db.get_value(doctype, n, "docstatus") != 0:
            recusados.append(n)
            continue
        frappe.delete_doc(doctype, n)
        feitos.append(n)
    return {"apagados": feitos, "recusados": recusados}
