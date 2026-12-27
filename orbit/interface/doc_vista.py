"""Vista do documento e ajudas do formulário, como no Moloni (L2 do plano docs/PLANO-ORBIT-UI-MOLONI.md, 24-12-2026).

Vista (fatura, nota de crédito, guia emitidas): separadores Detalhes · Documentos relacionados · Histórico do
documento, Anterior/Seguinte e o painel direito (Última atualização, Atalhos, Exportar — PDF, novo PDF, 2.ª via —,
EDI em UBL 2.1 / CIUS-PT, Converter). O PDF que vale continua a ser o do programa certificado: a 2.ª via é esse
mesmo PDF com a menção «2.ª via», e «Gerar novo PDF» volta a pedi-lo ao programa.

Formulário: importação múltipla de artigos («ref(qtd)(preço); …»), pesquisa avançada em árvore de categorias,
criação rápida de artigo e o prazo de vencimento.
"""
import io
import json
import re
from xml.sax.saxutils import escape

import frappe
from frappe.utils import add_days, cint, flt, getdate

DOCS = ("Sales Invoice", "Delivery Note", "Sales Order",   # 24-12-2026 (L3): + nota de encomenda
        "Purchase Invoice", "Purchase Order", "Purchase Receipt")   # 26-12-2026 (L4): documentos de fornecedor
COMPRAS = ("Purchase Invoice", "Purchase Order", "Purchase Receipt")
PRAZOS = {"Pronto pagamento": 0, "08 dias": 8, "15 dias": 15, "30 dias": 30, "60 dias": 60, "90 dias": 90}
# 27-12-2026 (L9): texto — os prazos seguem a tabela «Prazos de vencimento» (Payment Term), ver configuracoes.py
CAMPO_PRAZO = {"fieldname": "orbit_prazo_vencimento", "label": "Prazo de vencimento", "fieldtype": "Data",
               "insert_after": "due_date", "module": "Orbit"}


def garantir():
    """after_migrate: o prazo de vencimento da fatura (seletor do Moloni)."""
    if not frappe.db.exists("DocType", "Sales Invoice"):
        return
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_field
        if not frappe.db.exists("Custom Field", {"dt": "Sales Invoice", "fieldname": CAMPO_PRAZO["fieldname"]}):
            create_custom_field("Sales Invoice", CAMPO_PRAZO)
        frappe.db.commit()
    except Exception:
        frappe.log_error(title="orbit.interface.doc_vista.garantir")


def _ler(doctype, name):
    if doctype not in DOCS:
        frappe.throw("Tipo de documento sem esta vista.")
    frappe.has_permission(doctype, "read", name, throw=True)
    return frappe.get_doc(doctype, name)


def _nome_utilizador(u):
    return frappe.db.get_value("User", u, "full_name") or u


def _morada(parent_dt, parent, nome=None):
    nome = nome or frappe.db.get_value("Dynamic Link", {"link_doctype": parent_dt, "link_name": parent, "parenttype": "Address"},
                                       "parent")
    if not nome or not frappe.db.exists("Address", nome):
        return {}
    a = frappe.db.get_value("Address", nome, ["address_line1", "address_line2", "pincode", "city", "country"], as_dict=True)
    return {"morada": "\n".join(x for x in (a.address_line1, a.address_line2) if x), "cp": a.pincode or "",
            "localidade": a.city or "", "pais": a.country or ""}


def _taxa(doc, it):
    from orbit.faturacao.emissao import _taxa as taxa
    return taxa(doc, it)


def _codigo_motivo(doc, it):
    m = re.search(r"M\d\d", (it.get("orbit_motivo_isencao") or doc.get("orbit_motivo_isencao") or ""))
    return m.group(0) if m else ""


def _resumo_impostos(doc):
    """Designação · Valor · Incidência · Total, por taxa de IVA (e por motivo de isenção a 0 %)."""
    grupos = {}
    for it in doc.items:
        t = _taxa(doc, it)
        chave = (t, _codigo_motivo(doc, it) if not t else "")
        g = grupos.setdefault(chave, {"taxa": t, "motivo": chave[1], "incidencia": 0.0})
        g["incidencia"] += flt(it.net_amount if it.get("net_amount") is not None else it.amount)
    out = []
    for (t, m), g in sorted(grupos.items(), key=lambda x: -x[0][0]):
        out.append({"designacao": f"IVA {t:g}%" if t else ("Isento" + (f" ({m})" if m else "")), "valor": t,
                    "incidencia": round(g["incidencia"], 2), "total": round(g["incidencia"] * t / 100, 2)})
    return out


@frappe.whitelist()
def vista(doctype: str, name: str):
    d = _ler(doctype, name)
    forn = doctype in COMPRAS   # 26-12-2026 (L4): o mesmo ecrã para os documentos de fornecedor
    fatura = doctype in ("Sales Invoice", "Purchase Invoice")
    pdt, pid = ("Supplier", d.supplier) if forn else ("Customer", d.customer)
    pnome = "supplier_name" if forn else "customer_name"
    cli = frappe.db.get_value(pdt, pid, [pnome + " as customer_name", "tax_id", "orbit_codigo" if frappe.get_meta(pdt).has_field("orbit_codigo") else "name"],
                              as_dict=True) or {}
    morada = _morada(pdt, pid, d.get("supplier_address") if forn else d.get("customer_address"))
    from orbit.interface.lista_docs import relacionados
    linhas = [{"ref": it.item_code, "ean": frappe.db.get_value("Item Barcode", {"parent": it.item_code}, "barcode") or "",
               "designacao": it.item_name, "resumo": "" if (it.description or "").strip() in ("", it.item_name) else frappe.utils.strip_html(it.description or ""),
               "qtd": it.qty, "unidade": "Un" if it.uom in ("Nos", "Unit") else it.uom, "preco": it.rate if not it.get("discount_percentage") else it.price_list_rate or it.rate,
               "desconto": flt(it.get("discount_percentage")), "imposto": (f"IVA {_taxa(d, it):g}%" if _taxa(d, it) else "Isento" + (f" ({_codigo_motivo(d, it)})" if _codigo_motivo(d, it) else "")),
               "total": it.amount} for it in d.items]
    if cint(d.get("is_return")):   # como no Moloni, a nota de crédito mostra-se com valores positivos
        for l in linhas:
            l["qtd"], l["total"] = abs(flt(l["qtd"])), abs(flt(l["total"]))
    desc_com = round(sum(flt(it.get("discount_amount")) * flt(it.qty) for it in d.items), 2) if fatura else 0
    r = {
        "name": d.name, "numero": d.get("orbit_numero_certificado") or "", "atcud": d.get("orbit_atcud") or "",
        "codigo_at": d.get("orbit_codigo_at") or "", "docstatus": d.docstatus, "estado": d.get("status") or "",
        "devolucao": cint(d.get("is_return")), "return_against": d.get("return_against") or "",
        # 24-12-2026 (L3): o tipo do Moloni e os pagamentos da fatura-recibo/simplificada
        "tipo_doc": d.get("orbit_tipo_doc") or "",
        "pagamentos": [{"metodo": p.metodo, "data": str(p.data or ""), "valor": flt(p.valor), "observacoes": p.observacoes or ""}
                       for p in (d.get("orbit_pagamentos") or [])] if fatura else [],
        "fornecedor": 1 if forn else 0, "origem": d.get("bill_no") or "",
        "data": str(d.get("posting_date") or d.get("transaction_date")), "entrega": str(d.get("delivery_date") or ""),
        "serie": d.get("orbit_marca") or "", "empresa": d.company,
        "cliente": {"id": pid, "codigo": cli.get("orbit_codigo") or pid, "nome": d.get("orbit_cf_nome") or cli.get("customer_name") or d.get(pnome),
                    "nif": cli.get("tax_id") or "", **(morada if not d.get("orbit_cf_morada") else
                    {"morada": d.orbit_cf_morada, "cp": d.get("orbit_cf_cp") or "", "localidade": d.get("orbit_cf_localidade") or "", "pais": "Portugal"})},
        "financeiros": {"ref_cliente": (d.get("bill_no") if forn else d.get("po_no")) or "", "prazo": d.get("orbit_prazo_vencimento") or "",
                        "vencimento": str(d.get("due_date") or "") if fatura else "", "desc_global": flt(d.get("additional_discount_percentage")),
                        "moeda": d.currency, "cambio": flt(d.get("conversion_rate")) if d.currency != frappe.db.get_value("Company", d.company, "default_currency") else 0},
        "linhas": linhas, "impostos": [{**x, "incidencia": abs(x["incidencia"]), "total": abs(x["total"])} for x in _resumo_impostos(d)],
        "totais": {"iliquido": round(sum(flt(it.price_list_rate or it.rate) * flt(it.qty) for it in d.items), 2) if desc_com else d.net_total,
                   "desc_com": desc_com, "desc_global": flt(d.get("discount_amount")), "liquido": d.net_total,
                   "impostos": [{"d": t.description, "v": t.tax_amount} for t in d.get("taxes") or []],
                   "total": d.grand_total, "divida": flt(d.get("outstanding_amount")) if fatura else None},
        "observacoes": d.get("remarks") or "" if d.get("remarks") != "No Remarks" else "",
        "transporte": {k: d.get(k) or "" for k in ("orbit_inicio_transporte", "orbit_expedicao", "orbit_matricula", "vehicle_no",
                                                   "orbit_carga_morada", "orbit_carga_cp", "orbit_carga_localidade",
                                                   "orbit_descarga_morada", "orbit_descarga_cp", "orbit_descarga_localidade")},
        "ultima": {"data": str(d.modified)[:19], "autor": _nome_utilizador(d.modified_by)},
        "relacionados": relacionados(doctype, name),
        "vizinhos": vizinhos(doctype, name),
        "certificado": bool(d.get("orbit_documento_certificado")),
    }
    if r["devolucao"]:
        t = r["totais"]
        for k in ("iliquido", "desc_com", "desc_global", "liquido", "total"):
            t[k] = abs(flt(t[k]))
        t["impostos"] = [{"d": x["d"], "v": abs(flt(x["v"]))} for x in t["impostos"]]
    return r


def vizinhos(doctype, name):
    """Anterior / Seguinte: o documento do mesmo tipo (fatura ou nota de crédito) emitido antes e depois."""
    meta = frappe.get_meta(doctype)
    tem_tipo = meta.has_field("orbit_tipo_doc")
    dcol = "posting_date" if meta.has_field("posting_date") else "transaction_date"
    ret = meta.has_field("is_return")
    d = frappe.db.get_value(doctype, name, [f"{dcol} as posting_date", "creation"] + (["is_return"] if ret else [])
                            + (["orbit_tipo_doc"] if tem_tipo else []), as_dict=True)
    # 24-12-2026 (L3): só entre documentos do mesmo tipo (faturas com faturas, faturas-recibo com faturas-recibo…)
    tipo = "and ifnull(orbit_tipo_doc, '') = %(t)s" if tem_tipo and not cint(d.get("is_return")) else ""
    base_t = "Guia de transporte" if doctype == "Delivery Note" else "Fatura"
    if tipo and (d.get("orbit_tipo_doc") or "") in ("", base_t):
        d["orbit_tipo_doc"] = base_t
        tipo = "and ifnull(orbit_tipo_doc, '') in ('', %(t)s)"

    def um(op, ordem):
        cr = "and is_return = %(r)s" if ret else ""
        r = [x for x in frappe.db.sql(f"""select name from `tab{doctype}` where docstatus != 0 {cr} and name != %(n)s {tipo}
                and ({dcol} {op} %(p)s or ({dcol} = %(p)s and creation {op} %(c)s))
                order by {dcol} {ordem}, creation {ordem} limit 1""", {"r": cint(d.get("is_return")), "n": name, "p": d.posting_date, "c": d.creation,
                                                                            "t": d.get("orbit_tipo_doc") or ""}, pluck=True)]
        return r[0] if r else None
    return {"anterior": um("<", "desc"), "seguinte": um(">", "asc")}


@frappe.whitelist()
def historico(doctype: str, name: str):
    """O histórico de eventos do documento: inserido, alterado, finalizado, anulado, enviado por email, PDF
    descarregado, emitido no programa certificado — com os detalhes de cada um."""
    d = _ler(doctype, name)
    ev = [{"tipo": "Inserir documento", "data": str(d.creation)[:19], "autor": _nome_utilizador(d.owner), "detalhes": []}]
    meta = frappe.get_meta(doctype)
    for v in frappe.get_all("Version", filters={"ref_doctype": doctype, "docname": name}, fields=["data", "owner", "creation"],
                            order_by="creation asc", limit=200):
        try:
            x = json.loads(v.data or "{}")
        except ValueError:
            continue
        mud = [m for m in (x.get("changed") or []) if m and m[0] not in ("modified", "modified_by")]
        tipo = "Atualizar documento"
        dets = []
        for c, antes, depois in mud:
            if c == "docstatus":
                tipo = {1: "Finalizar documento", 2: "Anular documento"}.get(cint(depois), tipo)
                continue
            rot = (meta.get_label(c) or c)
            dets.append(f"{rot}: {antes if antes not in (None, '') else '—'} → {depois if depois not in (None, '') else '—'}")
        if x.get("added"):
            dets.append(f"{len(x['added'])} linha(s) acrescentada(s)")
        if x.get("removed"):
            dets.append(f"{len(x['removed'])} linha(s) retirada(s)")
        if x.get("row_changed"):
            dets.append(f"{len(x['row_changed'])} linha(s) alterada(s)")
        if not dets and tipo == "Atualizar documento":
            continue
        ev.append({"tipo": tipo, "data": str(v.creation)[:19], "autor": _nome_utilizador(v.owner), "detalhes": dets})
    for c in frappe.get_all("Communication", filters={"reference_doctype": doctype, "reference_name": name, "communication_type": "Communication",
                                                      "sent_or_received": "Sent"},
                            fields=["recipients", "cc", "subject", "creation", "owner"], limit=100):
        ev.append({"tipo": "Envio de documento por e-mail", "data": str(c.creation)[:19], "autor": _nome_utilizador(c.owner),
                   "detalhes": [f"E-mail de destino: {c.recipients}"] + ([f"CC: {c.cc}"] if c.cc else []) + [f"Assunto: {c.subject}"]})
    for a in frappe.get_all("Access Log", filters={"export_from": doctype, "reference_document": name},
                            fields=["method", "file_type", "timestamp", "user"], limit=100):
        ev.append({"tipo": f"{a.method or 'Descarregar'} {_rot(doctype, d)}", "data": str(a.timestamp)[:19], "autor": _nome_utilizador(a.user),
                   "detalhes": [f"Formato: {a.file_type}"] if a.file_type else []})
    if frappe.db.exists("DocType", "Documento Certificado"):
        for c in frappe.get_all("Documento Certificado", filters={"documento_tipo": doctype, "documento": name},
                                fields=["estado", "programa", "numero", "modified", "erro"],
                                limit=20):
            ev.append({"tipo": f"Emissão no programa certificado — {c.estado}", "data": str(c.modified)[:19], "autor": "Sistema",
                       "detalhes": [x for x in (f"Programa: {c.programa}" if c.programa else "", f"Número: {c.numero}" if c.numero else "",
                                                 f"Erro: {c.erro}" if c.erro and c.estado == "Erro" else "") if x]})
    ev.sort(key=lambda e: e["data"], reverse=True)
    return ev


def _rot(doctype, d):
    if doctype == "Sales Order":
        t = "Nota de encomenda"
    elif doctype == "Sales Invoice":
        t = "Nota de crédito" if d.get("is_return") else (d.get("orbit_tipo_doc") or "Fatura")
    else:
        t = "Guia de devolução" if d.get("is_return") else (d.get("orbit_tipo_doc") or "Guia de transporte")
    return f"{t} {d.get('orbit_numero_certificado') or d.name}"


def registar_descarga(doctype, name, metodo="Descarregar", formato="PDF"):
    try:
        frappe.get_doc({"doctype": "Access Log", "export_from": doctype, "reference_document": name, "file_type": formato,
                        "method": metodo, "user": frappe.session.user, "timestamp": frappe.utils.now()}).insert(ignore_permissions=True)
    except Exception:
        pass


def _pdf_do_programa(doctype, name, novo=False):
    from orbit.faturacao import pdf as P
    c = P.certificado_de(doctype, name)
    if not c:
        frappe.throw("Este documento ainda não foi emitido no programa certificado.")
    dc = frappe.get_doc(P.DC, c.name)
    if novo and (dc.pdf_url or "").startswith(P.LOCAL):
        antigo = frappe.db.get_value("File", {"file_url": dc.pdf_url}, "name")
        dc.db_set("pdf_url", "", update_modified=False)
        dc.pdf_url = ""
        if antigo:
            frappe.delete_doc("File", antigo, ignore_permissions=True, force=True)
    url = dc.pdf_url if (dc.pdf_url or "").startswith(P.LOCAL) else None
    if not url:
        from orbit.faturacao.ligacao import adaptador_de, da_empresa
        lig = da_empresa(dc.company)
        url = P.anexar(dc, adaptador_de(lig)) if lig else None
        frappe.db.commit()
    if not url:
        frappe.throw("O programa certificado ainda não deu o PDF; tente daqui a uns minutos.")
    return frappe.get_doc("File", {"file_url": url})


@frappe.whitelist()
def novo_pdf(doctype: str, name: str):
    """«Gerar novo PDF»: volta a pedir o PDF ao programa certificado (o antigo é substituído)."""
    _ler(doctype, name)
    f = _pdf_do_programa(doctype, name, novo=True)
    registar_descarga(doctype, name, "Gerar novo PDF")
    return {"ok": True, "ficheiro": f.file_name}


def _carimbo(pdf: bytes, texto: str) -> bytes:
    """Escreve «2.ª via» no canto superior direito de cada página (Helvetica, WinAnsi)."""
    from pypdf import PdfReader, PdfWriter, PageObject
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    leitor = PdfReader(io.BytesIO(pdf))
    w = PdfWriter()
    letra = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                              NameObject("/BaseFont"): NameObject("/Helvetica-Bold"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
    txt = texto.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    for p in leitor.pages:
        larg, alt = float(p.mediabox.width), float(p.mediabox.height)
        ov = PageObject.create_blank_page(width=larg, height=alt)
        ov[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/FOrb"): letra})})
        s = DecodedStreamObject()
        x, y = larg - 30 - 6.6 * len(texto), alt - 22
        s.set_data(b"q 0.12 0.15 0.18 rg BT /FOrb 12 Tf %.1f %.1f Td (" % (x, y) + txt + b") Tj ET Q")
        ov[NameObject("/Contents")] = w._add_object(s)
        p.merge_page(ov)
        w.add_page(p)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


@frappe.whitelist()
def segunda_via(doctype: str, name: str):
    """«Gerar 2.ª via»: o PDF do programa certificado com a menção «2.ª via»."""
    d = _ler(doctype, name)
    f = _pdf_do_programa(doctype, name)
    conteudo = _carimbo(f.get_content(), "2.ª via")
    registar_descarga(doctype, name, "Gerar 2.ª via")
    frappe.local.response.filename = re.sub(r"\.pdf$", "", f.file_name or (d.get("orbit_numero_certificado") or d.name)) + " (2.ª via).pdf"
    frappe.local.response.filecontent = conteudo
    frappe.local.response.type = "pdf"


@frappe.whitelist()
def copiar(doctype: str, name: str, destino: str):
    """«Copiar documento»: o cliente, os artigos e as observações para um documento novo de outro tipo, por
    gravar (como o Moloni). Não fica associado ao de origem — para isso há o ↻ Converter."""
    if destino not in ("Quotation", "Sales Order", "Sales Invoice", "Delivery Note"):
        frappe.throw("Tipo de documento de destino desconhecido.")
    origem = frappe.get_doc(doctype, name)
    frappe.has_permission(doctype, "read", name, throw=True)
    frappe.has_permission(destino, "create", throw=True)
    novo = frappe.new_doc(destino)
    if destino == "Quotation":
        novo.quotation_to = "Customer"
        novo.party_name = origem.customer
    else:
        novo.customer = origem.customer
    novo.company = origem.company
    for c in ("orbit_marca", "currency", "selling_price_list", "taxes_and_charges", "additional_discount_percentage", "po_no"):
        if origem.get(c) and novo.meta.has_field(c):
            novo.set(c, origem.get(c))
    if novo.meta.has_field("remarks") and origem.get("remarks") and origem.remarks != "No Remarks":
        novo.remarks = origem.remarks
    hoje = frappe.utils.today()
    for c in ("posting_date", "transaction_date"):
        if novo.meta.has_field(c):
            novo.set(c, hoje)
    if destino == "Sales Order":
        novo.delivery_date = hoje
    for it in origem.items:
        l = {k: it.get(k) for k in ("item_code", "item_name", "description", "uom", "conversion_factor", "rate", "price_list_rate",
                                    "discount_percentage", "item_tax_template", "orbit_motivo_isencao") if it.get(k) is not None}
        l["qty"] = abs(flt(it.qty))
        if destino == "Sales Order":
            l["delivery_date"] = hoje
        novo.append("items", l)
    novo.run_method("set_missing_values")
    d = novo.as_dict(convert_dates_to_str=True)
    d.pop("name", None)
    return {"doctype": destino, "doc": d}


# ── EDI: UBL 2.1 e CIUS-PT ────────────────────────────────────────────────────────────────────────────────────────

def _pais(nome):
    return (frappe.db.get_value("Country", nome, "code") or "pt").upper() if nome else "PT"


def _nif_limpo(n):
    return re.sub(r"[^0-9A-Za-z]", "", n or "").upper()


def _parte(tag, nome, nif, m):
    pais = _pais(m.get("pais"))
    nif = _nif_limpo(nif)
    if nif and not nif[:2].isalpha():
        nif = pais + nif
    return f"""<cac:{tag}><cac:Party>
  <cac:PartyName><cbc:Name>{escape(nome or '')}</cbc:Name></cac:PartyName>
  <cac:PostalAddress><cbc:StreetName>{escape((m.get('morada') or '').replace(chr(10), ', '))}</cbc:StreetName><cbc:CityName>{escape(m.get('localidade') or '')}</cbc:CityName><cbc:PostalZone>{escape(m.get('cp') or '')}</cbc:PostalZone><cac:Country><cbc:IdentificationCode>{pais}</cbc:IdentificationCode></cac:Country></cac:PostalAddress>
  {f'<cac:PartyTaxScheme><cbc:CompanyID>{escape(nif)}</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>' if nif else ''}
  <cac:PartyLegalEntity><cbc:RegistrationName>{escape(nome or '')}</cbc:RegistrationName></cac:PartyLegalEntity>
</cac:Party></cac:{tag}>"""


@frappe.whitelist()
def edi(doctype: str, name: str, norma: str = "CIUS-PT"):
    """A fatura ou nota de crédito emitida em UBL 2.1 (EN 16931) ou na CIUS-PT (UBL 2.1), em XML."""
    if doctype != "Sales Invoice":
        frappe.throw("Só faturas e notas de crédito têm EDI.")
    d = _ler(doctype, name)
    if d.docstatus != 1 or not d.get("orbit_numero_certificado"):
        frappe.throw("O EDI sai depois de o documento ter número do programa certificado.")
    nc = cint(d.is_return)
    raiz = "CreditNote" if nc else "Invoice"
    custom = ("urn:cen.eu:en16931:2017#compliant#urn:feap.gov.pt:CIUS-PT:2.1.1" if norma == "CIUS-PT"
              else "urn:cen.eu:en16931:2017")
    moeda = d.currency
    emp = frappe.db.get_value("Company", d.company, ["company_name", "tax_id"], as_dict=True)
    cli_nif = frappe.db.get_value("Customer", d.customer, "tax_id")
    m_emp = _morada("Company", d.company)
    m_cli = _morada("Customer", d.customer, d.get("customer_address"))
    sinal = -1 if nc else 1
    grupos = {}
    linhas = []
    for i, it in enumerate(d.items, 1):
        t = _taxa(d, it)
        mot = _codigo_motivo(d, it) if not t else ""
        cat = "S" if t else "E"
        liq = round(sinal * flt(it.net_amount if it.get("net_amount") is not None else it.amount), 2)
        g = grupos.setdefault((cat, t, mot), 0.0)
        grupos[(cat, t, mot)] = g + liq
        qtag = "CreditedQuantity" if nc else "InvoicedQuantity"
        linhas.append(f"""<cac:{raiz}Line><cbc:ID>{i}</cbc:ID><cbc:{qtag} unitCode="C62">{abs(flt(it.qty)):g}</cbc:{qtag}>
  <cbc:LineExtensionAmount currencyID="{moeda}">{liq:.2f}</cbc:LineExtensionAmount>
  <cac:Item><cbc:Name>{escape(it.item_name or it.item_code)}</cbc:Name><cac:SellersItemIdentification><cbc:ID>{escape(it.item_code)}</cbc:ID></cac:SellersItemIdentification>
    <cac:ClassifiedTaxCategory><cbc:ID>{cat}</cbc:ID><cbc:Percent>{t:g}</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item>
  <cac:Price><cbc:PriceAmount currencyID="{moeda}">{abs(flt(it.net_rate or it.rate)):.4f}</cbc:PriceAmount></cac:Price>
</cac:{raiz}Line>""")
    subt = []
    total_iva = 0.0
    for (cat, t, mot), base in grupos.items():
        iva = round(base * t / 100, 2)
        total_iva += iva
        isencao = f"<cbc:TaxExemptionReasonCode>{mot}</cbc:TaxExemptionReasonCode>" if cat == "E" and mot else ""
        subt.append(f"""<cac:TaxSubtotal><cbc:TaxableAmount currencyID="{moeda}">{base:.2f}</cbc:TaxableAmount><cbc:TaxAmount currencyID="{moeda}">{iva:.2f}</cbc:TaxAmount>
  <cac:TaxCategory><cbc:ID>{cat}</cbc:ID><cbc:Percent>{t:g}</cbc:Percent>{isencao}<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal>""")
    liquido = round(sum(grupos.values()), 2)
    total = round(liquido + total_iva, 2)
    tipo = "381" if nc else "380"
    ref_original = (f"<cac:BillingReference><cac:InvoiceDocumentReference><cbc:ID>{escape(frappe.db.get_value('Sales Invoice', d.return_against, 'orbit_numero_certificado') or d.return_against)}</cbc:ID></cac:InvoiceDocumentReference></cac:BillingReference>"
                    if nc and d.get("return_against") else "")
    ns = f"urn:oasis:names:specification:ubl:schema:xsd:{raiz}-2"
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<{raiz} xmlns="{ns}" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
<cbc:CustomizationID>{custom}</cbc:CustomizationID>
<cbc:ProfileID>urn:fdc:peppol.eu:2017:poacc:billing:01:1.0</cbc:ProfileID>
<cbc:ID>{escape(d.orbit_numero_certificado)}</cbc:ID>
<cbc:IssueDate>{d.posting_date}</cbc:IssueDate>
{f'<cbc:DueDate>{d.due_date}</cbc:DueDate>' if d.get('due_date') and not nc else ''}
<cbc:{'CreditNoteTypeCode' if nc else 'InvoiceTypeCode'}>{tipo}</cbc:{'CreditNoteTypeCode' if nc else 'InvoiceTypeCode'}>
{f'<cbc:Note>{escape(d.remarks)}</cbc:Note>' if d.get('remarks') and d.remarks != 'No Remarks' else ''}
<cbc:DocumentCurrencyCode>{moeda}</cbc:DocumentCurrencyCode>
{f'<cbc:BuyerReference>{escape(d.po_no)}</cbc:BuyerReference>' if d.get('po_no') else ''}
{f'<cac:OrderReference><cbc:ID>{escape(d.po_no)}</cbc:ID></cac:OrderReference>' if d.get('po_no') else ''}
{ref_original}
{f'<cac:AdditionalDocumentReference><cbc:ID>{escape(d.orbit_atcud)}</cbc:ID><cbc:DocumentDescription>ATCUD</cbc:DocumentDescription></cac:AdditionalDocumentReference>' if d.get('orbit_atcud') else ''}
{_parte('AccountingSupplierParty', emp.company_name, emp.tax_id, m_emp)}
{_parte('AccountingCustomerParty', d.get('orbit_cf_nome') or d.customer_name, cli_nif, m_cli)}
<cac:TaxTotal><cbc:TaxAmount currencyID="{moeda}">{total_iva:.2f}</cbc:TaxAmount>
{''.join(subt)}
</cac:TaxTotal>
<cac:LegalMonetaryTotal><cbc:LineExtensionAmount currencyID="{moeda}">{liquido:.2f}</cbc:LineExtensionAmount><cbc:TaxExclusiveAmount currencyID="{moeda}">{liquido:.2f}</cbc:TaxExclusiveAmount><cbc:TaxInclusiveAmount currencyID="{moeda}">{total:.2f}</cbc:TaxInclusiveAmount><cbc:PayableAmount currencyID="{moeda}">{total:.2f}</cbc:PayableAmount></cac:LegalMonetaryTotal>
{''.join(linhas)}
</{raiz}>"""
    xml = "\n".join(l for l in xml.split("\n") if l.strip())
    registar_descarga(doctype, name, "Exportar EDI", "XML " + ("CIUS-PT" if norma == "CIUS-PT" else "UBL 2.1"))
    frappe.local.response.filename = f"{re.sub(r'[^0-9A-Za-z_-]+', '_', d.orbit_numero_certificado)}_{'CIUS-PT' if norma == 'CIUS-PT' else 'UBL21'}.xml"
    frappe.local.response.filecontent = xml.encode("utf-8")
    frappe.local.response.type = "download"


# ── Formulário: artigos ────────────────────────────────────────────────────────────────────────────────────────────

def _item_por_ref(ref):
    ref = (ref or "").strip()
    if not ref:
        return None
    if frappe.db.exists("Item", ref):
        return ref
    for campo in ("item_code", "orbit_ref_feed") if frappe.get_meta("Item").has_field("orbit_ref_feed") else ("item_code",):
        x = frappe.db.get_value("Item", {campo: ref, "disabled": 0}, "name")
        if x:
            return x
    return frappe.db.get_value("Item Barcode", {"barcode": ref}, "parent")


@frappe.whitelist()
def artigos_por_ref(texto: str):
    """«Importação múltipla de artigos»: «xpto1(3)(5,00); xpto2; xpto3(8)(2,00)» → artigos, quantidades e preços."""
    out, falta = [], []
    for parte in re.split(r"[;\n]+", texto or ""):
        parte = parte.strip()
        if not parte:
            continue
        m = re.match(r"^(.+?)(?:\(([\d.,]+)\))?(?:\(([\d.,]+)\))?$", parte)
        ref, q, p = (m.group(1).strip(), m.group(2), m.group(3)) if m else (parte, None, None)
        cod = _item_por_ref(ref)
        if not cod:
            falta.append(ref)
            continue
        num = lambda s: flt(s.replace(".", "").replace(",", ".")) if s and "," in s else flt(s)
        out.append({"item_code": cod, "qty": num(q) if q else 1, "rate": num(p) if p else None})
    return {"artigos": out, "nao_encontrados": falta}


@frappe.whitelist()
def arvore_artigos(grupo: str = None, q: str = None, lista_precos: str = None):
    """Pesquisa avançada em árvore: as categorias de um nível (com o n.º de subcategorias e de artigos) e os
    artigos da categoria; com palavras, os artigos que as têm."""
    raiz = grupo or frappe.db.get_value("Item Group", {"parent_item_group": ["in", ["", None]]}, "name") or "All Item Groups"
    artigos_f = {"disabled": 0, "is_sales_item": 1}
    if q:
        palavras = [p for p in q.split() if p]
        cond = " and ".join(["(i.item_name like %s or i.item_code like %s or i.description like %s)"] * len(palavras))
        args = [x for p in palavras for x in (f"%{p}%",) * 3]
        nomes = frappe.db.sql(f"select i.name from `tabItem` i where i.disabled = 0 and i.is_sales_item = 1 and {cond} limit 60", args, pluck=True)
        cats = []
    else:
        cats = []
        for g in frappe.get_all("Item Group", filters={"parent_item_group": raiz}, fields=["name", "is_group"], order_by="name", limit=500):
            cats.append({"nome": g.name, "categorias": frappe.db.count("Item Group", {"parent_item_group": g.name}),
                         "artigos": frappe.db.count("Item", {"item_group": g.name, **artigos_f})})
        nomes = frappe.get_all("Item", filters={"item_group": raiz, **artigos_f}, pluck="name", order_by="item_name", limit=200)
    artigos = []
    if nomes:
        lp = lista_precos or frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"
        precos = dict(frappe.get_all("Item Price", filters={"item_code": ["in", nomes], "price_list": lp}, fields=["item_code", "price_list_rate"], as_list=True))
        for i in frappe.get_all("Item", filters={"name": ["in", nomes]}, fields=["name", "item_name", "description", "image", "standard_rate"], order_by="item_name"):
            artigos.append({"codigo": i.name, "nome": i.item_name, "resumo": frappe.utils.strip_html(i.description or "")[:160] if (i.description or "") != i.item_name else "",
                            "imagem": i.image or "", "preco": flt(precos.get(i.name, i.standard_rate))})
    return {"grupo": raiz, "pai": frappe.db.get_value("Item Group", raiz, "parent_item_group") if grupo else None, "categorias": cats, "artigos": artigos}


@frappe.whitelist()
def opcoes_artigo():
    """Para «Criar artigo»: categorias, unidades, impostos e a referência seguinte."""
    from orbit.faturacao.iva_linha import opcoes as iva_opcoes
    emp = frappe.defaults.get_user_default("Company") or frappe.get_all("Company", pluck="name", limit=1)[0]
    ultimo = frappe.db.sql("select name from `tabItem` order by creation desc limit 1", pluck=True)
    sug = ""
    if ultimo:
        m = re.match(r"^(.*?)(\d+)$", ultimo[0])
        if m:
            sug = m.group(1) + str(int(m.group(2)) + 1).zfill(len(m.group(2)))
    return {"categorias": frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", order_by="name", limit=2000),
            "unidades": [{"v": u, "r": {"Nos": "Unidade (Uni.)", "Unit": "Unidade (Uni.)", "Hour": "Horas (Hrs)", "Kg": "Quilograma (Kg)",
                                         "Litre": "Litro (Lts.)", "Meter": "Metro Linear (m)", "Square Meter": "Metro Quadrado (m2)",
                                         "Cubic Meter": "Metro Cúbico (m3)"}.get(u, u)}
                         for u in ("Nos", "Hour", "Kg", "Litre", "Meter", "Square Meter", "Cubic Meter") if frappe.db.exists("UOM", u)],
            "impostos": (iva_opcoes(emp) or {}).get("modelos", []), "ultimo": ultimo[0] if ultimo else "", "sugestao": sug}


@frappe.whitelist(methods=["POST"])
def criar_artigo(categoria: str, tipo: str, referencia: str, designacao: str, preco: float, unidade: str = "Nos",
                 imposto: str = None, ean: str = None):
    """«Criar artigo» no próprio documento (como o Moloni): Produto = com stock; Serviço, Impostos/taxas e Outro = sem."""
    frappe.has_permission("Item", "create", throw=True)
    referencia = (referencia or "").strip()
    if not referencia or not designacao:
        frappe.throw("Indique a referência e a designação.")
    if frappe.db.exists("Item", referencia):
        frappe.throw(f"Já existe um artigo com a referência {referencia}.")
    it = frappe.get_doc({"doctype": "Item", "item_code": referencia, "item_name": designacao[:140], "description": designacao,
                         "item_group": categoria, "stock_uom": unidade or "Nos", "is_stock_item": 1 if tipo == "Produto" else 0,
                         "is_sales_item": 1, "include_item_in_manufacturing": 0, "standard_rate": flt(preco)})
    if ean:
        it.append("barcodes", {"barcode": ean.strip()})
    if imposto:
        it.append("taxes", {"item_tax_template": imposto})
    it.insert()
    return {"item_code": it.name}


@frappe.whitelist()
def dados_fornecedor(fornecedor: str):
    """Bloco «Fornecedor» do formulário (L4): código, contribuinte, morada, telefone e email."""
    if not fornecedor or not frappe.db.exists("Supplier", fornecedor):
        return {}
    frappe.has_permission("Supplier", "read", fornecedor, throw=True)
    f = frappe.db.get_value("Supplier", fornecedor, ["supplier_name", "tax_id"] + (["orbit_codigo"] if frappe.get_meta("Supplier").has_field("orbit_codigo") else []),
                            as_dict=True)
    c = frappe.db.get_value("Dynamic Link", {"link_doctype": "Supplier", "link_name": fornecedor, "parenttype": "Contact"}, "parent")
    tel, mail = ("", "")
    if c:
        tel, mail = frappe.db.get_value("Contact", c, ["phone", "email_id"]) or ("", "")
        tel = tel or frappe.db.get_value("Contact", c, "mobile_no") or ""
    return {"codigo": f.get("orbit_codigo") or fornecedor, "nif": f.tax_id or "", "nome": f.supplier_name, "morada": _morada("Supplier", fornecedor),
            "telefone": tel or "", "email": mail or ""}
