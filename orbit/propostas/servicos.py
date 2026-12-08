"""Catálogo de serviços do portal no ERP e passagem dos serviços à proposta do portal (28-11-2026).

docs/PLANO-FUNIL-UNICO-ORCAMENTOS.md, F4 (D6 e U6):

* **Espelho só de leitura.** O portal manda o catálogo de serviços (artigos W…/M… do Moloni: planos, complementos e
  avulsos) de 6 em 6 horas (`orbit.portal.servicos_espelho` → `aplicar`). Cada serviço é um artigo sem stock, no grupo
  «Serviços Stratechna › <família>», com o preço na lista «Stratechna — serviços» e a marca `orbit_servico_portal`.
  O nome, a descrição, o grupo e o preço mudam-se no portal; no Orbit uma pessoa não os consegue gravar
  (`antes_de_validar_artigo`, `antes_de_validar_preco`). O que sai do catálogo fica desactivado, nunca apagado.
* **Os serviços fecham-se pela proposta do portal (U6).** Num orçamento do Orbit com linhas destes serviços, «Passar os
  serviços à proposta do portal» (`criar_proposta`) cria no portal uma proposta em rascunho, no mesmo negócio, com
  esses serviços; o admin revê-a e envia-a no portal. As linhas de serviço saem do orçamento (senão o negócio contava
  o valor duas vezes) e o orçamento fica com a referência e a ligação da proposta. «Aprovar e enviar» recusa um
  orçamento que ainda tenha linhas destes serviços.
"""
from __future__ import annotations

import json
import re

import html

import frappe
from frappe.utils import flt

GRUPO = "Serviços Stratechna"
LISTA = "Stratechna — serviços"
MARCA = "orbit_servico_portal"

CAMPOS = {
    "Item": [
        {"fieldname": MARCA, "fieldtype": "Check", "label": "Serviço do catálogo do portal", "read_only": 1,
         "insert_after": "item_group", "no_copy": 1,
         "description": "Espelho do catálogo de serviços do portal: o nome, a descrição e o preço mudam-se no portal."},
        {"fieldname": "orbit_ciclo", "fieldtype": "Data", "label": "Ciclo", "read_only": 1, "no_copy": 1,
         "insert_after": MARCA, "depends_on": MARCA},
    ],
    "Quotation": [
        {"fieldname": "orbit_proposta_servicos", "fieldtype": "Data", "label": "Serviços na proposta do portal",
         "read_only": 1, "no_copy": 1, "insert_after": "orbit_link_portal", "depends_on": "orbit_proposta_servicos"},
        {"fieldname": "orbit_proposta_servicos_link", "fieldtype": "Data", "label": "Endereço da proposta dos serviços",
         "options": "URL", "read_only": 1, "no_copy": 1, "insert_after": "orbit_proposta_servicos",
         "depends_on": "orbit_proposta_servicos"},
        # 07-12-2026 (excepção à U6, aprovada pelo Vítor): pedidos que exigem um documento formal — candidaturas a
        # fundos, entidades públicas, concursos, valor de referência — seguem como orçamento com os serviços
        {"fieldname": "orbit_orcamento_formal", "fieldtype": "Check", "label": "Orçamento formal (serviços)",
         "insert_after": "orbit_proposta_servicos_link",
         "description": "Candidaturas a fundos, entidades públicas, concursos ou pedidos com valor de referência: o "
                        "orçamento segue com os serviços discriminados. Se o cliente aceitar, «Passar os serviços à "
                        "proposta do portal» trata do contrato e da subscrição."},
    ],
}

# emojis e símbolos que o tipo de letra do PDF não tem (saíam como um quadrado)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE0F\U0000200D\U00002B00-\U00002BFF]")


def sem_emoji(t) -> str:
    return re.sub(r"\s{2,}", " ", _EMOJI.sub("", str(t or ""))).strip()


def garantir():
    """after_migrate: os campos (só onde há ERPNext)."""
    if not frappe.db.exists("DocType", "Quotation"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    for dt, campos in CAMPOS.items():
        for c in campos:
            if not frappe.db.exists("Custom Field", {"dt": dt, "fieldname": c["fieldname"]}):
                create_custom_field(dt, {**c, "module": "Orbit"})
    # o artigo genérico ficou com o nome da 1.ª linha que o criou («Secções Extra na Home Page»)
    if frappe.db.exists("Item", "SERVICO-PORTAL"):
        frappe.db.set_value("Item", "SERVICO-PORTAL", {"item_name": "Serviço da proposta do portal",
                                                       "description": "Serviço da proposta do portal"}, update_modified=False)
    frappe.db.commit()


def e_servico(item_code) -> bool:
    return bool(item_code) and bool(frappe.db.get_value("Item", item_code, MARCA))


# ── Espelho ──────────────────────────────────────────────────────────────────────────────────────────
def _grupo(familia: str | None) -> str:
    if not frappe.db.exists("Item Group", GRUPO):
        raiz = frappe.db.get_value("Item Group", {"is_group": 1, "parent_item_group": ["in", ["", None]]}, "name") \
            or "All Item Groups"
        frappe.get_doc({"doctype": "Item Group", "item_group_name": GRUPO, "is_group": 1,
                        "parent_item_group": raiz}).insert(ignore_permissions=True)
    nome = sem_emoji(familia)[:120] if familia else ""
    if not nome:
        return GRUPO
    if not frappe.db.exists("Item Group", nome):
        frappe.get_doc({"doctype": "Item Group", "item_group_name": nome, "is_group": 0,
                        "parent_item_group": GRUPO}).insert(ignore_permissions=True)
    return nome


def _lista():
    if not frappe.db.exists("Price List", LISTA):
        frappe.get_doc({"doctype": "Price List", "price_list_name": LISTA, "selling": 1, "buying": 0, "enabled": 1,
                        "currency": "EUR"}).insert(ignore_permissions=True)


def _preco(codigo: str, valor: float, uom: str):
    nome = frappe.db.get_value("Item Price", {"item_code": codigo, "price_list": LISTA}, "name")
    if nome:
        if flt(frappe.db.get_value("Item Price", nome, "price_list_rate")) != flt(valor):
            p = frappe.get_doc("Item Price", nome)
            p.price_list_rate = flt(valor)
            p.flags.orbit_espelho = True
            p.save(ignore_permissions=True)
        return
    p = frappe.get_doc({"doctype": "Item Price", "item_code": codigo, "price_list": LISTA, "uom": uom,
                        "price_list_rate": flt(valor), "currency": "EUR"})
    p.flags.orbit_espelho = True
    p.insert(ignore_permissions=True)


def _extras(s: dict) -> dict:
    """08-12-2026: ficha técnica completa e subscrição (orbit/propostas/subscricao.py) a partir do catálogo do portal."""
    meta = frappe.get_meta("Item")
    out = {}
    if meta.has_field("orbit_tipo_preco"):
        ciclo = (s.get("ciclo") or "").strip()
        from orbit.propostas.subscricao import CICLOS
        if ciclo in CICLOS:
            precos = {k: flt(v) for k, v in (s.get("precos_ciclo") or {}).items() if k in CICLOS and v is not None}
            out.update({"orbit_tipo_preco": "Subscrição", "orbit_periodicidade": ciclo,
                        "orbit_compromisso": int(s.get("compromisso") or 12),
                        "orbit_meses_incluidos": int(s.get("meses_incluidos") or 0),
                        "orbit_precos_ciclo": json.dumps(precos, ensure_ascii=False, sort_keys=True) if precos else ""})
        else:
            out.update({"orbit_tipo_preco": "Pagamento único", "orbit_periodicidade": "", "orbit_precos_ciclo": ""})
    if meta.has_field("orbit_descricao_longa") and s.get("descricao_longa"):
        out["orbit_descricao_longa"] = sem_emoji(s["descricao_longa"])
    if meta.has_field("orbit_descricao_curta") and s.get("inclui"):
        out["orbit_descricao_curta"] = "<ul>" + "".join(f"<li>{html.escape(sem_emoji(x))}</li>" for x in s["inclui"] if x) + "</ul>"
    return out


def _imagem(codigo: str, url: str | None):
    """08-12-2026: a imagem do serviço (produto da loja stratechna.com ou cartão no mesmo desenho) — o portal manda o
    endereço; o Orbit guarda uma cópia em /files (orbit.inventario.imagens). Uma cópia local de outra imagem (o nome
    do ficheiro guarda o da origem) é substituída quando o portal muda a imagem. Os orçamentos em rascunho com a
    linha sem imagem também a recebem."""
    if not url or not url.startswith("https://"):
        return
    atual = frappe.db.get_value("Item", codigo, "image") or ""
    origem = re.sub(r"[^A-Za-z0-9._-]+", "-", url.rsplit("/", 1)[-1].split("?")[0].rsplit(".", 1)[0])[:60].strip("-.")
    if atual == url or (atual.startswith("/files/") and origem and origem in atual):
        return
    frappe.db.set_value("Item", codigo, "image", url, update_modified=False)
    frappe.db.sql("""update `tabQuotation Item` qi join tabQuotation q on q.name = qi.parent
                     set qi.image = %s where qi.item_code = %s and q.docstatus = 0 and ifnull(qi.image, '') = ''""",
                  (url, codigo))
    frappe.enqueue("orbit.inventario.imagens.localizar_artigo", queue="short", enqueue_after_commit=True,
                   codigo=codigo, url=url)


def aplicar(servicos: list, todos: list | None = None) -> dict:
    """Cria ou actualiza os artigos dos serviços. `todos`: as referências do catálogo inteiro — os serviços do espelho
    que lá não estão ficam desactivados (o portal manda o catálogo em lotes e a lista completa à parte)."""
    if not frappe.db.exists("DocType", "Quotation") or not frappe.db.get_value("Company", {}, "name"):
        return {"ignorado": "sem ERPNext"}
    garantir()
    _lista()
    uom = frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos"
    feitos = {"novos": 0, "mudados": 0, "iguais": 0, "desactivados": 0, "erros": []}
    vistos = set()
    for s in servicos or []:
        codigo = (s.get("ref") or "").strip()[:140]
        if not codigo:
            continue
        vistos.add(codigo)
        try:
            nome = sem_emoji(s.get("nome")) or codigo
            desc = sem_emoji(s.get("descricao")) or nome
            valores = {"item_name": nome[:140], "description": desc, "item_group": _grupo(s.get("familia")),
                       "disabled": 0, MARCA: 1, "orbit_ciclo": (s.get("ciclo") or "")[:40]}
            valores.update(_extras(s))
            if frappe.db.exists("Item", codigo):
                doc = frappe.get_doc("Item", codigo)
                if any(html.unescape(str(doc.get(k) or "")) != html.unescape(str(v or "")) for k, v in valores.items()):
                    doc.update(valores)
                    doc.flags.orbit_espelho = True
                    doc.save(ignore_permissions=True)
                    feitos["mudados"] += 1
                else:
                    feitos["iguais"] += 1
            else:
                doc = frappe.get_doc({"doctype": "Item", "item_code": codigo, "stock_uom": uom, "is_stock_item": 0,
                                      "include_item_in_manufacturing": 0, "is_sales_item": 1, "is_purchase_item": 0,
                                      **valores})
                doc.flags.orbit_espelho = True
                doc.insert(ignore_permissions=True)
                feitos["novos"] += 1
            if s.get("preco") is not None:
                _preco(codigo, flt(s.get("preco")), doc.stock_uom or uom)
            _imagem(codigo, s.get("imagem"))
        except Exception as e:  # noqa: BLE001
            frappe.db.rollback()
            feitos["erros"].append(f"{codigo}: {str(e)[:120]}")
            continue
        frappe.db.commit()
    if todos:
        for codigo in frappe.get_all("Item", filters={MARCA: 1, "disabled": 0, "name": ["not in", list(todos)]},
                                     pluck="name"):
            frappe.db.set_value("Item", codigo, "disabled", 1, update_modified=False)
            feitos["desactivados"] += 1
        frappe.db.commit()
    feitos["erros"] = feitos["erros"][:20]
    return feitos


# ── Só leitura ───────────────────────────────────────────────────────────────────────────────────────
_GUARDADOS = ("item_name", "description", "item_group", "disabled", MARCA, "orbit_ciclo")


def antes_de_validar_artigo(doc, method=None):
    """Item.before_validate: um serviço do portal não se muda no Orbit (nem se tira a marca)."""
    if doc.flags.get("orbit_espelho") or doc.is_new():
        return
    antes = doc.get_doc_before_save()
    if not antes or not antes.get(MARCA):
        return
    mudou = [c for c in _GUARDADOS if str(doc.get(c) or "") != str(antes.get(c) or "")]
    if mudou:
        frappe.throw("Este serviço vem do catálogo do portal da Stratechna: o nome, a descrição, o grupo e o preço "
                     "mudam-se no portal (Catálogo) e chegam aqui sozinhos.", title="Serviço do portal")


def antes_de_validar_preco(doc, method=None):
    """Item Price.before_validate: a lista «Stratechna — serviços» é do portal."""
    if doc.flags.get("orbit_espelho") or doc.price_list != LISTA:
        return
    if doc.is_new() or flt(doc.price_list_rate) != flt((doc.get_doc_before_save() or {}).get("price_list_rate")):
        frappe.throw(f"A lista «{LISTA}» é o espelho dos preços do portal: mude o preço no portal.",
                     title="Serviço do portal")


# ── U6: os serviços fecham-se pela proposta do portal ────────────────────────────────────────────────
def linhas_de_servico(doc) -> list:
    return [l for l in doc.get("items") or [] if e_servico(l.item_code)]


def recusar_envio_com_servicos(doc):
    """«Aprovar e enviar»: um orçamento do Orbit com serviços do portal não segue (U6), salvo o orçamento formal."""
    if doc.get("orbit_ref_portal") or doc.get("orbit_orcamento_formal"):
        return
    linhas = linhas_de_servico(doc)
    if linhas:
        nomes = ", ".join(sorted({l.item_name or l.item_code for l in linhas}))[:300]
        frappe.throw(f"Os serviços ({nomes}) aceitam-se pela proposta do portal. Use «Passar os serviços à proposta "
                     f"do portal» e envie o orçamento só com os produtos.", title="Serviços no orçamento")


def _cliente(doc) -> dict:
    out = {"empresa": None, "nome": None, "apelido": None, "email": None, "telemovel": None, "nif": None,
           "crm_account_id": None, "contacto": doc.get("contact_person")}
    if doc.get("contact_person"):
        c = frappe.db.get_value("Contact", doc.contact_person, ["first_name", "last_name", "email_id", "mobile_no", "phone"],
                                as_dict=True) or {}
        out.update({"nome": c.get("first_name"), "apelido": c.get("last_name"), "email": c.get("email_id"),
                    "telemovel": c.get("mobile_no") or c.get("phone")})
    out["email"] = out["email"] or doc.get("contact_email")
    if doc.quotation_to == "Customer" and doc.party_name:
        cu = frappe.db.get_value("Customer", doc.party_name, ["customer_name", "tax_id"], as_dict=True) or {}
        out["empresa"], out["nif"] = cu.get("customer_name"), cu.get("tax_id")
    elif doc.party_name:
        out["empresa"] = doc.get("customer_name") or doc.party_name
    neg = doc.get("orbit_negocio")
    if neg and frappe.db.exists("CRM Deal", neg):
        org = frappe.db.get_value("CRM Deal", neg, "organization")
        if org:
            o = frappe.db.get_value("CRM Organization", org, ["organization_name", "crm_account_id"], as_dict=True) or {}
            out["empresa"] = out["empresa"] or o.get("organization_name")
            out["crm_account_id"] = o.get("crm_account_id")
            if not out["nif"] and frappe.get_meta("CRM Organization").has_field("orbit_nif"):
                out["nif"] = frappe.db.get_value("CRM Organization", org, "orbit_nif")
    return out


@frappe.whitelist()
def criar_proposta(name: str):
    """«Passar os serviços à proposta do portal»: proposta em rascunho no portal, no mesmo negócio (U6)."""
    doc = frappe.get_doc("Quotation", name)
    doc.check_permission("write")
    if doc.get("orbit_ref_portal"):
        frappe.throw("Este orçamento já é o espelho de uma proposta do portal.")
    if doc.get("orbit_proposta_servicos"):
        return {"ref": doc.orbit_proposta_servicos, "url": doc.get("orbit_proposta_servicos_link"), "ja_existia": True}
    linhas = linhas_de_servico(doc)
    if not linhas:
        frappe.throw("Este orçamento não tem serviços do catálogo do portal.")
    cli = _cliente(doc)
    if not cli.get("email"):
        frappe.throw("Indique a pessoa de contacto (com email) antes de passar os serviços à proposta do portal.")
    from orbit.propostas.loja import _portal
    import os
    site = os.path.basename(os.path.realpath(frappe.get_site_path()))
    r = _portal("/api/v1/orbit/proposta-de-orcamento", {
        "site": site, "orcamento": doc.name, "negocio": doc.get("orbit_negocio"), "marca": doc.get("orbit_marca"),
        "utilizador": frappe.session.user, "cliente": cli,
        "linhas": [{"ref": l.item_code, "nome": l.item_name, "quantidade": flt(l.qty) or 1, "preco": flt(l.rate),
                    "nota": l.get("orbit_observacoes")} for l in linhas]})
    ref, url = r.get("referencia"), r.get("url_admin") or r.get("url")
    if not ref:
        frappe.throw("O portal não devolveu a proposta.")
    url = (url or "")[:140]
    neg = doc.get("orbit_negocio")
    if doc.get("orbit_orcamento_formal"):
        # 07-12-2026: o orçamento formal é o documento que o cliente recebeu e aceitou — fica como está, com a
        # referência da proposta; o valor do negócio passa a contar pela proposta do portal (negocio.valor)
        doc.db_set({"orbit_proposta_servicos": ref, "orbit_proposta_servicos_link": url})
        doc.add_comment("Comment", f"Orçamento formal aceite: serviços passados à proposta do portal {ref} "
                                   "(rascunho; o admin revê e envia no portal o contrato e a subscrição).")
        frappe.db.commit()
        if neg:
            from orbit.propostas import negocio as N
            N.actualizar(neg)
            frappe.db.commit()
        return {"ref": ref, "url": url, "orcamento": doc.name, "negocio": neg}
    if doc.docstatus == 0 and len(linhas) == len(doc.items):
        # só havia serviços: o rascunho deixa de fazer sentido (contaria o valor duas vezes no negócio) — sai, e a
        # proposta do portal fica no mesmo negócio com o seu orçamento espelho
        nome = doc.name
        frappe.delete_doc("Quotation", nome, ignore_permissions=True)
        if neg and frappe.db.exists("CRM Deal", neg):
            frappe.get_doc("CRM Deal", neg).add_comment(
                "Comment", f"Orçamento {nome} (só serviços) passado à proposta do portal {ref}; o admin revê e envia no portal.")
            from orbit.propostas import negocio as N
            N.actualizar(neg)
        frappe.db.commit()
        return {"ref": ref, "url": url, "apagado": nome, "negocio": neg}
    if doc.docstatus == 0:
        tirar = {l.name for l in linhas}
        doc.set("items", [l for l in doc.items if l.name not in tirar])
        doc.orbit_proposta_servicos, doc.orbit_proposta_servicos_link = ref, url
        doc.flags.ignore_permissions = True
        doc.save()
    else:
        doc.db_set({"orbit_proposta_servicos": ref, "orbit_proposta_servicos_link": url})
    doc.add_comment("Comment", f"Serviços passados à proposta do portal {ref} (rascunho; o admin revê e envia no portal).")
    frappe.db.commit()
    if neg:
        # o rascunho perdeu as linhas de serviço (gravar um rascunho não refaz as contas do negócio)
        from orbit.propostas import negocio as N
        N.actualizar(neg)
        frappe.db.commit()
    return {"ref": ref, "url": url, "orcamento": doc.name, "negocio": neg}


@frappe.whitelist()
def no_orcamento(codigos=None):
    """Para o ecrã do orçamento: quais destes artigos são serviços do portal (e se este Orbit tem o espelho)."""
    import json as _j
    lst = _j.loads(codigos) if isinstance(codigos, str) else (codigos or [])
    lst = [c for c in lst if c][:200]
    if not lst or not frappe.get_meta("Item").has_field(MARCA):
        return []
    return frappe.get_all("Item", filters={"name": ["in", lst], MARCA: 1}, pluck="name")
