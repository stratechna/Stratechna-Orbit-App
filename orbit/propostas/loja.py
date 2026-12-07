"""Pedido de orçamento de uma loja → Orçamento em rascunho no Orbit (28-11-2026).

docs/PLANO-FUNIL-UNICO-ORCAMENTOS.md (F2, U5) e docs/PLANO-ORCAMENTOS-PRODUTOS-ORBIT.md.

* `criar(dados)` — chamado pelo portal (`orbit.portal.orcamento_loja`) depois de a IA escolher os produtos:
  negócio ligado ao lead do pedido, Orçamento em RASCUNHO com a marca, os artigos do espelho do catálogo
  (procurados pela chave do importador «<fornecedor>:<ref>» — o código do artigo perde caracteres como o «+»),
  quantidades, a razão de cada escolha como nota da linha e o pedido do cliente como comentário para quem revê.
* `ao_enviar(doc)` — no «Aprovar e enviar» (`versoes.enviar`): manda ao portal os produtos e as quantidades finais;
  o portal actualiza o carrinho, que só a partir daqui abre, e devolve a ligação, que segue no email com o PDF.

Nada daqui envia ao cliente sozinho: o orçamento fica à espera da revisão do responsável (D4).
"""
from __future__ import annotations

import hashlib
import hmac
import json

import frappe
from frappe.utils import add_days, escape_html, flt, nowdate


def _limpo(v):
    v = (v or "").strip() if isinstance(v, str) else v
    return v or None


def _artigo(chave: str):
    """Pela chave «<fornecedor>:<ref>»; o mesmo produto em dois fornecedores é um só artigo no feed (fica a chave do
    fornecedor que ganhou), por isso, sem a chave exacta, procura-se a mesma referência noutro fornecedor."""
    if not chave:
        return None
    a = frappe.db.get_value("Item", {"orbit_chave_importador": chave, "disabled": 0}, "name")
    if a or ":" not in chave:
        return a
    ref = chave.split(":", 1)[1]
    achados = frappe.get_all("Item", filters={"orbit_chave_importador": ["like", f"%:{ref}"], "disabled": 0}, pluck="name", limit=5)
    achados = [x for x in achados if frappe.db.get_value("Item", x, "orbit_chave_importador").split(":", 1)[1] == ref]
    return achados[0] if len(achados) == 1 else None


def criar(dados: dict) -> dict:
    from orbit.portal import _orcamento_portal, criar_deal
    d = dados or {}
    chave = _limpo(d.get("chave"))
    if not chave:
        frappe.throw("Falta a chave do pedido de orçamento.")
    # 07-12-2026: orçamento formal de serviços (candidaturas, entidades públicas, concursos — excepção à U6): as linhas
    # são artigos do catálogo de serviços (`codigo`), sem carrinho; a repetição trava-se no portal (um por email)
    formal = bool(d.get("formal"))
    existente = None if formal else frappe.db.get_value("Quotation", {"orbit_orcamento_loja": chave, "docstatus": ["<", 2]},
                                                       ["name", "orbit_negocio"], as_dict=True)
    if existente:
        return {"orcamento": existente.name, "negocio": existente.orbit_negocio, "repetido": True}

    cli = d.get("cliente") or {}
    nome = " ".join(x for x in [cli.get("nome"), cli.get("apelido")] if x).strip()
    marca = d.get("marca") if d.get("marca") and frappe.db.exists("Brand", d.get("marca")) else None
    linhas, faltam = [], []
    for it in d.get("itens") or []:
        if formal:
            codigo = _limpo(it.get("codigo"))
            codigo = codigo if codigo and frappe.db.get_value("Item", codigo, "disabled") == 0 else None
        else:
            codigo = _artigo(_limpo(it.get("chave_importador")))
        if not codigo:
            faltam.append(it.get("codigo") if formal else it.get("chave_importador"))
            continue
        art = frappe.db.get_value("Item", codigo, ["item_name", "description"], as_dict=True)
        if formal:
            from orbit.propostas.servicos import LISTA
            lista = LISTA
        else:
            lista = frappe.db.get_value("Canal de Venda", {"marca": marca}, "lista_precos") if marca else None
        preco = flt(it.get("preco_sem_iva")) or flt(frappe.db.get_value("Item Price", {"item_code": codigo, "price_list": lista}, "price_list_rate") if lista else 0)
        linhas.append({"codigo": codigo, "nome": art.item_name, "descricao": art.description, "quantidade": flt(it.get("quantidade")) or 1,
                       "preco": preco, "nota": _limpo(it.get("porque"))})
    if not linhas:
        frappe.throw("Nenhum dos serviços escolhidos está no catálogo deste Orbit." if formal
                     else "Nenhum dos produtos escolhidos está no catálogo deste Orbit.")

    dias = int(d.get("validade_dias") or 8)
    negocio = criar_deal({"Deal_Name": f"Pedido de orçamento — {cli.get('empresa') or nome}", "Stage": "Proposta de valor",
                          "Lead": _limpo(d.get("lead")), "Lead_Source": "Email" if d.get("canal") == "email" else "Website",
                          "Contact_Name": _limpo(d.get("contacto")), "marca": marca,
                          "Closing_Date": add_days(nowdate(), dias),
                          "Description": f"Pedido de orçamento em {d.get('origem') or 'loja'}:\n\n{d.get('pedido') or ''}"})["id"]
    r = _orcamento_portal({"Referencia": f"{'OF' if formal else 'OL'}-{chave[:8]}", "Negocio": negocio, "Linhas": linhas,
                           "Closing_Date": add_days(nowdate(), dias)})
    q = frappe.get_doc("Quotation", r["orcamento"])
    q.flags.ignore_permissions = True
    if formal:
        # não é espelho de uma proposta do portal nem tem carrinho: é o orçamento formal que o cliente vai receber
        q.orbit_orcamento_formal = 1
        q.orbit_ref_portal = None
        if q.meta.has_field("orbit_link_portal"):
            q.orbit_link_portal = None
        # o texto de entrada da marca fala de «produtos»; aqui são serviços
        intro = q.get("orbit_texto_intro") or ""
        for a_, b_ in (("os produtos solicitados", "os serviços solicitados"), ("the products requested", "the services requested"),
                       ("los productos solicitados", "los servicios solicitados"), ("les produits demandés", "les services demandés")):
            intro = intro.replace(a_, b_)
        q.orbit_texto_intro = intro
    else:
        q.orbit_orcamento_loja = chave
    if marca and not q.orbit_marca:
        q.orbit_marca = marca
    if _limpo(d.get("carrinho")):
        q.orbit_carrinho = d["carrinho"][:240]
    # 07-12-2026 (PLANO-ORCAMENTO-POR-EMAIL): mensagem do email já escrita (o responsável revê no «Enviar») e língua
    if _limpo(d.get("mensagem")) and q.meta.has_field("orbit_mensagem_envio") and not q.get("orbit_mensagem_envio"):
        q.orbit_mensagem_envio = d["mensagem"]
    if _limpo(d.get("idioma")) and q.meta.has_field("language") and frappe.db.exists("Language", d["idioma"]):
        q.language = d["idioma"]
    q.save()
    # 07-12-2026 (Vítor): o orçamento nasce em nome do responsável (é o nome que o PDF mostra em «De» e na assinatura),
    # nunca do utilizador técnico que o criou pelo portal
    dono = _dono_inicial(negocio)
    if dono and q.owner != dono:
        q.db_set("owner", dono, update_modified=False)
    if d.get("canal") == "email":
        _do_email(d, q, negocio, cli, nome)
    texto = [f"Pedido de orçamento recebido em {d.get('origem') or 'loja'} — por rever antes de enviar.", "",
             f"Cliente: {nome} · {cli.get('empresa') or '—'} · NIF {cli.get('nif') or '—'}",
             f"Email: {cli.get('email') or '—'} · Telefone: {cli.get('telefone') or '—'}", "", "O que pediu:", d.get("pedido") or ""]
    if _limpo(d.get("mensagem")):
        texto += ["", "Mensagem proposta ao cliente (IA):", d["mensagem"]]
    if _limpo(d.get("falta")):
        texto += ["", f"Por cobrir: {d['falta']}"]
    if faltam:
        texto += ["", "Produtos escolhidos que não estão no catálogo deste Orbit: " + ", ".join(str(x) for x in faltam)]
    q.add_comment("Comment", "<br>".join(escape_html(x) for x in texto))
    frappe.db.commit()
    return {"orcamento": q.name, "negocio": negocio}


def _do_email(d: dict, q, negocio: str, cli: dict, nome: str) -> None:
    """Canal email (PLANO-ORCAMENTO-POR-EMAIL): o email do pedido fica no negócio e no orçamento (para a resposta sair no
    mesmo fio, D5), os dados que a IA tirou completam a lead sem apagar nada, e o responsável recebe a tarefa com o prazo."""
    from orbit import orcamento_email as OE
    from orbit.emails_crm import _ligar
    com = _limpo(d.get("comunicacao"))
    if com and frappe.db.exists("Communication", com):
        _ligar(com, [("CRM Deal", negocio), ("Quotation", q.name)])
    lead = _limpo(d.get("lead"))
    if lead and frappe.db.exists("CRM Lead", lead):
        L = frappe.get_doc("CRM Lead", lead)
        muda = {}
        if cli.get("empresa") and not L.get("organization"):
            muda["organization"] = cli["empresa"][:140]
        if cli.get("telefone") and not (L.get("mobile_no") or L.get("phone")):
            muda["mobile_no"] = cli["telefone"][:40]
        for campo in ("orbit_nif", "nif"):
            if cli.get("nif") and L.meta.has_field(campo) and not L.get(campo):
                muda[campo] = cli["nif"]
                break
        if muda:
            frappe.db.set_value("CRM Lead", lead, muda, update_modified=False)
    data = OE.prazo(d.get("prazo"))
    texto = (f"<p>Orçamento <b>{escape_html(q.name)}</b> em rascunho, preparado a partir do email de "
             f"{escape_html(nome or cli.get('email') or '')}. Rever os produtos, as quantidades e os preços e carregar em "
             f"«Aprovar e enviar» — a resposta sai no mesmo fio do email, com o PDF e o carrinho no site.</p>"
             + (f"<p>Prazo pedido pelo cliente: <b>{escape_html(str(d.get('prazo')))}</b>.</p>" if d.get("prazo") else "")
             + ("<p>O pedido tem anexo: confirmar requisitos, prazos e declarações que o orçamento não cobre.</p>"
                if d.get("tem_anexo") else ""))
    OE.tarefa("CRM Deal", negocio, f"Rever e enviar o orçamento {q.name} (pedido por email)", data, texto,
              OE.responsavel(lead))


# ── «Aprovar e enviar» ────────────────────────────────────────────────────────────────────────────────
def _portal(caminho: str, corpo: dict) -> dict:
    base = (frappe.conf.get("orbit_portal_url") or "").rstrip("/")
    if not base and frappe.conf.get("orbit_portal_tempo_url"):   # na Stratechna só há o endereço da ligação do tempo
        from urllib.parse import urlsplit
        u = urlsplit(frappe.conf.get("orbit_portal_tempo_url"))
        base = f"{u.scheme}://{u.netloc}"
    seg = frappe.conf.get("orbit_portal_segredo")
    if not base or not seg:
        frappe.throw("Este Orbit não está ligado ao portal da Stratechna.")
    import requests
    b = json.dumps(corpo, ensure_ascii=False, default=str).encode()
    r = requests.post(f"{base}{caminho}", data=b, timeout=30,
                      headers={"Content-Type": "application/json",
                               "X-Orbit-Assinatura": hmac.new(seg.encode(), b, hashlib.sha256).hexdigest()})
    if r.status_code >= 300:
        try:
            msg = r.json().get("detail")
        except Exception:  # noqa: BLE001
            msg = r.text[:200]
        frappe.throw(f"O portal recusou o envio: {msg}")
    return r.json()


def ao_enviar(doc) -> str | None:
    """Antes de o email sair: o portal recebe os produtos e as quantidades finais e devolve a ligação do carrinho."""
    if not doc.get("orbit_orcamento_loja"):
        return None
    itens = []
    for l in doc.items or []:
        if l.get("orbit_de") or l.get("is_alternative"):
            continue
        chave = frappe.db.get_value("Item", l.item_code, "orbit_chave_importador")
        if chave:
            itens.append({"chave_importador": chave, "quantidade": flt(l.qty), "preco_sem_iva": flt(l.rate), "nome": l.item_name})
    if not itens:
        frappe.throw("Este orçamento não tem produtos da loja para pôr no carrinho.")
    from orbit.portal import site_real
    site = site_real()      # orbit.stratechna.com é um atalho: o portal só conhece o nome verdadeiro
    r = _portal("/api/v1/orbit/orcamento-loja/enviado", {"site": site, "chave": doc.orbit_orcamento_loja,
                                                          "orcamento": doc.name, "valido_ate": str(doc.valid_till or ""),
                                                          "itens": itens})
    url = (r or {}).get("carrinho")
    if url and doc.get("orbit_carrinho") != url:
        frappe.db.set_value("Quotation", doc.name, "orbit_carrinho", url[:240], update_modified=False)
    doc.flags.orbit_proforma = (r or {}).get("proforma")      # «Pedir pró-forma» no email (página do portal)
    return url


def depois_de_enviar(doc):
    """O orçamento da loja enviado ao cliente fica submetido («Aberto»): deixa de mudar sem nova versão e o ERPNext
    dá-o como «Expirado» no dia a seguir à validade (8 dias, D2). O negócio fica na fase «Proposta»."""
    if not doc.get("orbit_orcamento_loja") or doc.docstatus != 0:
        return
    try:
        doc.reload()
        doc.flags.ignore_permissions = True
        doc.submit()
    except Exception:  # noqa: BLE001
        frappe.log_error(title=f"Orbit: submeter o orçamento da loja {doc.name}")


def _do_pedido(chave):
    nome = frappe.db.get_value("Quotation", {"orbit_orcamento_loja": chave, "docstatus": ["<", 2]}, "name",
                               order_by="creation desc")
    if not nome:
        frappe.throw("Não há orçamento no Orbit para este pedido.")
    return frappe.get_doc("Quotation", nome)


def _dono_inicial(negocio):
    """O dono do negócio; senão o responsável da lead (ou o de omissão, D9 do orçamento por email)."""
    from orbit import orcamento_email as OE
    lead = frappe.db.get_value("CRM Deal", negocio, "lead") if negocio else None
    dono = frappe.db.get_value("CRM Deal", negocio, "deal_owner") if negocio else None
    for u in (dono, OE.responsavel(lead)):
        if u and u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled"):
            return u
    return None


def _responsavel(doc):
    neg = doc.get("orbit_negocio")
    dono = frappe.db.get_value("CRM Deal", neg, "deal_owner") if neg else None
    # o orçamento da loja nasce como Administrador (pelo portal): quem o aprovou e enviou fica em modified_by
    for u in (dono, doc.get("modified_by"), doc.owner):
        if u and u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled"):
            return u
    return None


def _tarefa(doc, u, descricao):
    """Uma tarefa por assunto (a atribuição do Frappe só admite uma por pessoa e documento)."""
    if frappe.db.exists("ToDo", {"reference_type": "Quotation", "reference_name": doc.name, "allocated_to": u,
                                 "status": "Open", "description": descricao}):
        return
    frappe.get_doc({"doctype": "ToDo", "allocated_to": u, "reference_type": "Quotation", "reference_name": doc.name,
                    "description": descricao, "priority": "High", "date": nowdate(),
                    "assigned_by": "Administrator"}).insert(ignore_permissions=True)


def _nota(doc, texto):
    doc.add_comment("Comment", texto)
    neg = doc.get("orbit_negocio")
    if neg and frappe.db.exists("CRM Deal", neg):
        frappe.get_doc("CRM Deal", neg).add_comment("Comment", texto)


def encomenda(dados: dict) -> dict:
    """A encomenda feita com o carrinho do orçamento (F2): orçamento «Encomendado» e negócio ganho. Idempotente — a
    loja manda a encomenda de cada vez que muda de estado. Cancelada/reembolsada: só fica registada para o responsável."""
    from orbit.propostas import negocio as N
    d = dados or {}
    doc = _do_pedido(_limpo(d.get("chave")))
    ref = _limpo(d.get("encomenda")) or "?"
    estado = _limpo(d.get("estado")) or ""
    rot = {"processing": "paga", "completed": "concluída", "on-hold": "por pagar", "cancelled": "cancelada",
           "refunded": "reembolsada"}.get(estado, estado)
    marca = f"[encomenda {ref}]"
    ja = frappe.db.exists("Comment", {"reference_doctype": "Quotation", "reference_name": doc.name,
                                      "content": ["like", f"%{marca} {rot}%"]})
    if estado in ("cancelled", "refunded"):
        if not ja:
            _nota(doc, f"{marca} {rot} na loja. O orçamento e o negócio ficam como estão — rever à mão.")
            u = _responsavel(doc)
            if u:
                _tarefa(doc, u, f"A encomenda {ref} do orçamento {doc.name} foi {rot}: rever o orçamento e o negócio.")
        frappe.db.commit()
        return {"orcamento": doc.name, "estado": doc.status}
    if doc.docstatus == 0:
        doc.flags.ignore_permissions = True
        doc.submit()
    if doc.status != "Ordered":
        doc.db_set("status", "Ordered", update_modified=False)
    if not ja:
        total = flt(d.get("total"))
        _nota(doc, f"{marca} {rot} na loja"
              + (f" — {total:,.2f} € com IVA".replace(",", " ").replace(".", ",") if total else "")
              + (f". <a href=\"{escape_html(d['url_admin'])}\" target=\"_blank\">Abrir a encomenda</a>" if d.get("url_admin") else "."))
    N.actualizar(doc.get("orbit_negocio"), "Won")
    frappe.db.commit()
    return {"orcamento": doc.name, "estado": "Ordered", "negocio": doc.get("orbit_negocio")}


def proforma_pedida(dados: dict) -> dict:
    """«Pedir pró-forma» no email (F3): fica no orçamento e no negócio e vai como tarefa ao responsável, que a emite
    pelos ecrãs de emissão (Moloni, D5)."""
    d = dados or {}
    doc = _do_pedido(_limpo(d.get("chave")))
    obs = (_limpo(d.get("observacoes")) or "")[:1000]
    texto = (f"O cliente pediu a <b>pró-forma</b> do orçamento {doc.name}"
             + (f" ({escape_html(d['nif'])})" if d.get("nif") else "")
             + (f":<br>{escape_html(obs)}" if obs else "."))
    _nota(doc, texto)
    u = _responsavel(doc)
    if u:
        _tarefa(doc, u, f"Emitir a pró-forma do orçamento {doc.name} (pedida pelo cliente)" + (f": {obs}" if obs else ""))
    frappe.db.commit()
    return {"orcamento": doc.name, "responsavel": u}
