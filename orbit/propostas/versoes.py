"""Versões de uma proposta e procura de produtos no ERP (24-11-2026, layout novo da proposta).

Decisão do Vítor (24-11): as alternativas deixam de estar DENTRO da proposta (enviesavam o total) — «Criar proposta
alternativa» copia a proposta para uma versão nova (ORC-SHX-2026-0007-B), com o seu próprio total. A original fica
como versão A; todas apontam para a primeira em `orbit_proposta_base`.
"""
import re

import frappe
from frappe.utils import cint, flt

from orbit.propostas.caracteristicas import do_artigo

_LETRAS = "BCDEFGHIJKLMNOPQRSTUVWXYZ"
_SERVICOS = ("TRANSPORTE", "MONTAGEM", "GASTO-DOCS")


def _principal(name: str) -> str:
    l = frappe.db.sql("""select item_name from `tabQuotation Item` where parent=%s and ifnull(orbit_de,'')=''
                         and item_code not in %s order by idx limit 1""", (name, _SERVICOS))
    return l[0][0] if l else ""


@frappe.whitelist()
def versoes(name: str):
    frappe.has_permission("Quotation", "read", throw=True)
    base = frappe.db.get_value("Quotation", name, "orbit_proposta_base") or name
    linhas = frappe.get_list("Quotation", filters=[["name", "=", base]], fields=["name", "orbit_versao", "grand_total",
                             "docstatus", "status"]) + \
        frappe.get_list("Quotation", filters={"orbit_proposta_base": base}, fields=["name", "orbit_versao", "grand_total",
                        "docstatus", "status"], order_by="orbit_versao asc")
    if len(linhas) < 2:
        return []
    return [{"name": l.name, "versao": l.orbit_versao or "A", "total": flt(l.grand_total), "docstatus": l.docstatus,
             "estado": l.status, "principal": _principal(l.name)} for l in linhas]


@frappe.whitelist(methods=["POST"])
def criar_alternativa(name: str):
    """Copia a proposta para a versão seguinte (B, C…). Devolve o nome da nova."""
    o = frappe.get_doc("Quotation", name)
    o.check_permission("read")
    frappe.has_permission("Quotation", "create", throw=True)
    base = o.get("orbit_proposta_base") or o.name
    if base == o.name and not o.get("orbit_versao"):
        o.db_set("orbit_versao", "A", update_modified=False)
    usadas = set(frappe.get_all("Quotation", filters={"orbit_proposta_base": base}, pluck="orbit_versao")) | {"A"}
    letra = next((c for c in _LETRAS if c not in usadas), None)
    if not letra:
        frappe.throw("Esta proposta já tem demasiadas versões.")
    n = frappe.copy_doc(o)
    n.docstatus = 0
    for l in n.items or []:
        l.docstatus = 0
    n.orbit_proposta_base = base
    n.orbit_versao = letra
    n.status = "Draft"
    n.insert(set_name=f"{base}-{letra}")
    return {"name": n.name}


# ── procurar no ERP ──────────────────────────────────────────────────────────
def _lista_da_marca(marca: str | None) -> str | None:
    if marca and frappe.db.exists("DocType", "Canal de Venda"):
        lista = frappe.db.get_value("Canal de Venda", {"marca": marca}, "lista_precos")
        if lista:
            return lista
    return frappe.db.get_single_value("Selling Settings", "selling_price_list")


def _preco(item_code: str, lista: str | None) -> float | None:
    if lista:
        v = frappe.db.get_value("Item Price", {"item_code": item_code, "price_list": lista, "selling": 1}, "price_list_rate")
        if v:
            return flt(v)
    v = frappe.db.get_value("Item Price", {"item_code": item_code, "selling": 1}, "price_list_rate")
    return flt(v) if v else (flt(frappe.db.get_value("Item", item_code, "standard_rate")) or None)


@frappe.whitelist()
def sugestoes(txt: str, marca: str | None = None):
    """Artigos do ERP pela referência (nossa ou do fornecedor), EAN, ou palavras do nome. Até 10."""
    frappe.has_permission("Quotation", "create", throw=True)
    txt = (txt or "").strip()
    if len(txt) < 2:
        return []
    # 27-11-2026: na JF (13 370 artigos, tabela de 106 MB) as procuras por campos sem índice liam a tabela toda — 2 a 4,5 s.
    # Cada consulta usa agora um índice (name, orbit_ref_feed, orbit_ean, orbit_mpn, item_name); nada de upper()/OR que
    # obrigue a ler a tabela. As palavras do nome procuram-se só no índice de item_name.
    achados = []
    # 04-12-2026 (Vítor): no orçamento de uma marca só aparecem os artigos dessa marca (Item.brand). Só filtra quando a
    # conta separa os artigos por marca — num tenant sem artigos com marca a procura ficaria sempre vazia.
    so = marca if marca and frappe.db.sql("select 1 from tabItem where brand=%s limit 1", (marca,)) else None
    def _da_marca(codigos):
        if not so or not codigos:
            return codigos
        bons = {r[0] for r in frappe.db.sql("select name from tabItem where brand=%s and name in %s", (so, tuple(codigos)))}
        return [c for c in codigos if c in bons]
    for sql, args in (
        ("select name from tabItem where name=%s", (txt,)),
        ("select parent from `tabItem Supplier` where parenttype='Item' and supplier_part_no=%s", (txt,)),
        ("select parent from `tabItem Barcode` where barcode=%s", (txt,)),
        ("select name from tabItem where orbit_ref_feed=%s", (txt,)),
        ("select name from tabItem where orbit_ean=%s", (txt,)),
        ("select name from tabItem where orbit_mpn=%s", (txt,)),
        ("select name from tabItem where name like %s" + (" and brand=%s" if so else "") + " limit 10", (txt + "%",) + ((so,) if so else ())),
        ("select name from tabItem where orbit_ref_feed like %s" + (" and brand=%s" if so else "") + " limit 10", (txt + "%",) + ((so,) if so else ())),
    ):
        try:
            achados += _da_marca([r[0] for r in frappe.db.sql(sql, args)])
        except Exception:
            pass   # tenant sem os campos do importador
        if len(set(achados)) >= 10:
            break
    palavras = [p for p in re.split(r"\s+", txt) if len(p) >= 2][:5]
    if len(set(achados)) < 10 and palavras:
        cond = " and ".join(["item_name like %s"] * len(palavras)) + (" and brand=%s" if so else "")
        args = tuple(f"%{p}%" for p in palavras) + ((so,) if so else ())
        try:
            linhas = frappe.db.sql(f"select name from tabItem force index (item_name) where {cond} limit 40", args)
        except Exception:
            linhas = frappe.db.sql(f"select name from tabItem where {cond} limit 40", args)
        achados += [r[0] for r in linhas]
    vistos, out = set(), []
    lista = _lista_da_marca(marca)
    for codigo in achados:
        if codigo in vistos or codigo in _SERVICOS:
            continue
        vistos.add(codigo)
        it = frappe.db.get_value("Item", codigo, ["name", "item_name", "image", "brand", "stock_uom", "disabled",
                                                  "orbit_caracteristicas", "orbit_atributos", "orbit_atributos_locais",
                                                  "orbit_fabricante"] if frappe.get_meta("Item").has_field("orbit_atributos")
                                 else ["name", "item_name", "image", "brand", "stock_uom", "disabled"], as_dict=True)
        if not it or (cint(it.disabled) and codigo != txt):
            continue   # desactivados só aparecem pela referência exacta
        caract = do_artigo(it)
        out.append({"item_code": it.name, "item_name": it.item_name, "image": it.image, "marca": it.brand,
                    "fabricante": it.get("orbit_fabricante"), "uom": it.stock_uom, "inactivo": cint(it.disabled),
                    "preco": _preco(it.name, lista), "caracteristicas": caract,
                    "n_caracteristicas": len([l for l in caract.splitlines() if l.strip()])})
        if len(out) >= 10:
            break
    return out


@frappe.whitelist()
def caracteristicas(item_code: str):
    frappe.has_permission("Quotation", "read", throw=True)
    return do_artigo(item_code)


# ── ecrã da proposta (interface /orbit) ─────────────────────────────────────
@frappe.whitelist()
def marcas():
    frappe.has_permission("Quotation", "read", throw=True)
    campos = ["name", "image"] + [c for c in ("orbit_cor", "orbit_serie", "orbit_texto_intro") if frappe.get_meta("Brand").has_field(c)]
    return frappe.get_all("Brand", fields=campos, order_by="name asc", limit=50)


def _remetente(d):
    """28-11-2026: a caixa da marca para as propostas (`orbit_email_envio`), se for uma conta do Orbit com envio ligado;
    senão a conta por omissão (o servidor de correio recusa enviar em nome de uma caixa sem a conta dela)."""
    marca = d.get("orbit_marca")
    email = frappe.db.get_value("Brand", marca, "orbit_email_envio") if marca and frappe.get_meta("Brand").has_field("orbit_email_envio") else None
    if not email:
        return None
    conta = frappe.db.get_value("Email Account", {"email_id": email, "enable_outgoing": 1}, ["name", "email_account_name"], as_dict=True)
    if not conta:
        return None
    nome = frappe.db.get_value("Brand", marca, "name") or ""
    return f"{nome} <{email}>" if nome else email


def _sem_remetente_da_marca(d) -> str | None:
    """06-12-2026 (regra do Vítor): a proposta de uma marca nunca sai pela caixa de outra. Sem «Enviar as propostas
    a partir de» na Marca, só serve a conta por omissão se for do domínio do site da marca; senão, o aviso."""
    marca = d.get("orbit_marca")
    if not marca or _remetente(d):
        return None
    site = (frappe.db.get_value("Brand", marca, "orbit_site") if frappe.get_meta("Brand").has_field("orbit_site") else "") or ""
    dominio = site.lower().strip().removeprefix("https://").removeprefix("http://").split("/")[0].removeprefix("www.")
    omissao = (frappe.db.get_value("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "email_id") or "").lower()
    if dominio and omissao.endswith("@" + dominio):
        return None
    return (f"A marca {marca} não tem caixa de envio para as propostas. Na Marca, indique «Enviar as propostas a partir "
            "de» com uma caixa da marca ligada ao Orbit com envio.")


_CARRINHO = {
    "pt": {"titulo": "Como encomendar", "botao": "Comprar em {site} — carrinho já preenchido",
           "texto": "Os produtos deste orçamento adquirem-se exclusivamente através do nosso site, {site}. O carrinho já tem "
                    "os produtos e as quantidades deste orçamento e os seus dados de faturação: basta abri-lo, confirmar e "
                    "concluir a encomenda.",
           "nota": "Antes de concluir, pode ajustar as quantidades.",
           "proforma": "Precisa de uma fatura pró-forma para aprovar a despesa antes de comprar no site?",
           "proforma_botao": "Pedir a pró-forma"},
    "en": {"titulo": "How to order", "botao": "Buy at {site} — cart already filled in",
           "texto": "The products in this quote are purchased exclusively through our website, {site}. The cart already "
                    "holds the products and quantities of this quote and your billing details: just open it, confirm and "
                    "complete the order.",
           "nota": "You may adjust the quantities before completing the order.",
           "proforma": "Do you need a pro forma invoice to approve the expense before buying on the website?",
           "proforma_botao": "Request the pro forma"},
    "es": {"titulo": "Cómo hacer el pedido", "botao": "Comprar en {site} — carrito ya preparado",
           "texto": "Los productos de este presupuesto se adquieren exclusivamente a través de nuestra web, {site}. El "
                    "carrito ya contiene los productos y las cantidades de este presupuesto y sus datos de facturación: solo "
                    "tiene que abrirlo, confirmar y completar el pedido.",
           "nota": "Antes de completar el pedido puede ajustar las cantidades.",
           "proforma": "¿Necesita una factura proforma para aprobar el gasto antes de comprar en la web?",
           "proforma_botao": "Pedir la proforma"},
    "fr": {"titulo": "Comment commander", "botao": "Acheter sur {site} — panier déjà rempli",
           "texto": "Les produits de ce devis s’achètent exclusivement sur notre site, {site}. Le panier contient déjà les "
                    "produits et les quantités de ce devis ainsi que vos coordonnées de facturation : il suffit de l’ouvrir, "
                    "de confirmer et de finaliser la commande.",
           "nota": "Vous pouvez ajuster les quantités avant de commander.",
           "proforma": "Avez-vous besoin d’une facture pro forma pour approuver la dépense avant d’acheter sur le site ?",
           "proforma_botao": "Demander la pro forma"},
}


def _textos_carrinho(lingua):
    return _CARRINHO.get((lingua or "pt")[:2].lower()) or _CARRINHO["pt"]


def _email_do_cliente(d):
    """30-11-2026: o último email recebido do cliente sobre este orçamento (do lead ou do negócio), para a proposta
    seguir como resposta a ele (In-Reply-To) e não como conversa nova."""
    alvos = []
    neg = d.get("orbit_negocio")
    if neg and frappe.db.exists("CRM Deal", neg):
        alvos.append(("CRM Deal", neg))
        lead = frappe.db.get_value("CRM Deal", neg, "lead")
        if lead:
            alvos.append(("CRM Lead", lead))
    alvos.append(("Quotation", d.name))
    nomes = set()
    for dt, dn in alvos:
        nomes.update(frappe.get_all("Communication", filters={"reference_doctype": dt, "reference_name": dn,
                                                              "sent_or_received": "Received", "communication_medium": "Email"}, pluck="name"))
        nomes.update(frappe.get_all("Communication Link", filters={"link_doctype": dt, "link_name": dn}, pluck="parent"))
    if not nomes:
        return None
    filtros = {"name": ["in", list(nomes)], "sent_or_received": "Received", "communication_medium": "Email",
               "message_id": ["is", "set"]}
    email = (d.get("contact_email") or "").strip()
    linhas = frappe.get_all("Communication", filters=filtros, fields=["name", "subject", "sender", "communication_date"],
                            order_by="communication_date desc", limit=20)
    if email:
        linhas = [l for l in linhas if email.lower() in (l.sender or "").lower()] or linhas
    return linhas[0] if linhas else None


@frappe.whitelist()
def envio_sugerido(name: str):
    """O que o diálogo «Enviar» mostra: de que caixa sai, a que email responde e a mensagem já revista (se houver)."""
    d = frappe.get_doc("Quotation", name)
    d.check_permission("read")
    orig = _email_do_cliente(d)
    assunto = None
    if orig and orig.subject:
        assunto = orig.subject if orig.subject.lower().startswith(("re:", "re :")) else f"Re: {orig.subject}"
    # 07-12-2026: orçamento que nasceu de um email — sem contacto escolhido, propõe-se o email de quem pediu
    para = d.get("contact_email") or ""
    if not para and orig and orig.sender:
        from email.utils import parseaddr
        para = parseaddr(orig.sender)[1] or ""
    quem = frappe.db.get_value("User", frappe.session.user, "full_name") or ""
    if frappe.session.user in ("Administrator", "Guest"):
        quem = ""
    return {"de": _remetente(d) or "", "aviso_remetente": _sem_remetente_da_marca(d), "para": para,
            "quem": quem, "marca": d.get("orbit_marca") or "",
            "mensagem": d.get("orbit_mensagem_envio") or "",
            "resposta": {"name": orig.name, "assunto": orig.subject, "de": orig.sender,
                         "data": str(orig.communication_date)[:16]} if orig else None,
            "assunto": assunto}


@frappe.whitelist(methods=["POST"])
def enviar(name: str, para: str, assunto: str, mensagem: str = "", em_resposta_a: str = None, enviar_em: str = None):
    """Envia a proposta em PDF (modelo «Proposta Orbit») pela caixa de saída do Orbit; fica na cronologia."""
    d = frappe.get_doc("Quotation", name)
    d.check_permission("read")
    para = ",".join(e.strip() for e in (para or "").replace(";", ",").split(",") if "@" in e)
    if not para:
        frappe.throw("Indique o email do cliente.")
    from frappe.core.doctype.communication.email import make
    from frappe.utils import escape_html
    # 28-11-2026 (PLANO-FUNIL-UNICO-ORCAMENTOS U6): os serviços do portal aceitam-se pela proposta do portal
    from orbit.propostas.servicos import recusar_envio_com_servicos
    recusar_envio_com_servicos(d)
    aviso = _sem_remetente_da_marca(d)   # 06-12: nunca pela caixa de outra marca
    if aviso:
        frappe.throw(aviso)
    linhas_msg = (mensagem or "").splitlines()
    marca_carrinho = next((i for i, l in enumerate(linhas_msg) if l.strip().lower() == "[carrinho]"), None)
    if marca_carrinho is not None:
        antes, depois = linhas_msg[:marca_carrinho], linhas_msg[marca_carrinho + 1:]
    else:
        antes, depois = linhas_msg, []
    corpo = "<br>".join(escape_html(l) for l in antes)
    # 28-11-2026: orçamento vindo de uma loja — o carrinho com estes produtos abre a partir de agora (orbit.propostas.loja)
    from orbit.propostas.loja import ao_enviar
    carrinho = ao_enviar(d)
    if carrinho:
        # 07-12-2026 (Vítor: «o orçamento deve ser acompanhado de um link para o site com o carrinho já preenchido e a
        # clara menção de que deve ser adquirido pelo site»): o aviso vem antes do botão, em destaque, na língua do cliente.
        T = _textos_carrinho(d.get("language"))
        from urllib.parse import urlsplit
        site = urlsplit(carrinho).netloc.removeprefix("www.") or "site"
        corpo += (f'<div style="margin:18px 0 8px;padding:12px 14px;border-left:4px solid #880000;background:#f7f2f2">'
                  f'<b>{escape_html(T["titulo"])}</b><br>{escape_html(T["texto"].format(site=site))}</div>'
                  f'<p style="margin:12px 0 18px"><a href="{escape_html(carrinho)}" style="background:#880000;color:#fff;'
                  f'padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:bold">{escape_html(T["botao"].format(site=site))}</a></p>'
                  f'<p style="color:#555;font-size:13px">{escape_html(T["nota"])}</p>')
        if d.flags.get("orbit_proforma"):
            corpo += (f'<p style="color:#555;font-size:13px">{escape_html(T["proforma"])} '
                      f'<a href="{escape_html(d.flags.orbit_proforma)}" style="color:#880000;font-weight:bold">{escape_html(T["proforma_botao"])}</a></p>')
    if depois:
        corpo += "<br>".join(escape_html(l) for l in depois)
    # 30-11-2026: resposta ao email do cliente (In-Reply-To) — só a um email recebido e ligado a este orçamento
    resposta = None
    if em_resposta_a:
        orig = _email_do_cliente(d)
        if orig and orig.name == em_resposta_a:
            resposta = em_resposta_a
    # 01-12-2026: envio agendado — o email fica na fila do Orbit até à hora escolhida (hora do Orbit, send_after do Frappe)
    quando = None
    if enviar_em:
        from frappe.utils import get_datetime, now_datetime
        quando = get_datetime(str(enviar_em).replace("T", " "))
        if quando <= now_datetime():
            frappe.throw("A hora do envio agendado já passou.")
    make(doctype="Quotation", name=name, recipients=para, subject=(assunto or f"Proposta {name}")[:140], content=corpo,
         send_email=1, print_format="Proposta Orbit", attach_document_print=1, print_letterhead=0, sender=_remetente(d),
         in_reply_to=resposta, send_after=quando)
    if carrinho:
        from orbit.propostas.loja import depois_de_enviar
        depois_de_enviar(d)
    return {"ok": True, "agendado": str(quando) if quando else None}


def garantir_indices():
    """Índices para a procura de artigos nas propostas (after_migrate). Sem eles a procura lia a tabela toda."""
    meta = frappe.get_meta("Item")
    for campo in ("orbit_ean", "orbit_mpn", "orbit_ref_feed"):
        if meta.has_field(campo):
            try:
                frappe.db.add_index("Item", [campo])
            except Exception:  # noqa: BLE001
                frappe.log_error(title=f"Orbit: índice de {campo}")
