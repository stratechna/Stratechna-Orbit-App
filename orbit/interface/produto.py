"""Ficha «Produto» do /orbit (07-12-2026, docs/PLANO-BACKEND-LOJA-ORBIT.md §12, aprovada pelo Vítor:
«Sim, implementa tudo o que sugeriste»).

Em vez do formulário em bruto do ERPNext, a ficha de um artigo mostra 7 secções pela ordem do importador — Resumo, Loja
online, Preço e stock, Envio, Fornecedor, Vendas e histórico — e o formulário completo do ERPNext em «Avançado»
(recolhido, só administradores; regra «nada do ecrã antigo falta»).

Três tipos de artigo:
* **loja** — vem do importador (`orbit_chave_importador`): o que se muda aqui vai ao importador como edição manual
  (correcoes_importador.py, D16) e daí à loja; «Devolver ao importador» desfaz campo a campo;
* **servico** — espelho do catálogo de serviços do portal (`orbit_servico_portal`): só leitura, «Abrir no portal»;
* **compra** — artigo sem feed nem loja: sem «Loja online» nem diferenças; grava-se só no Orbit.

Só as lojas do próprio tenant (Canal de Venda activo deste site) aparecem.
"""
from __future__ import annotations

import json

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from orbit.interface.api import _guarda
from orbit.inventario.manuais import CAMPOS as CAMPOS_MANUAIS, _norm, lista

# o que a ficha deixa mudar (campos do Item) — o resto muda-se no «Avançado» como sempre
EDITAVEIS = ["item_name", "description", "orbit_descricao_curta", "orbit_tags_loja", "orbit_fabricante",
             "weight_per_unit", "orbit_comprimento", "orbit_largura", "orbit_altura", "orbit_imagens"]
ROTULOS = {"item_name": "Nome", "description": "Descrição", "orbit_descricao_curta": "Descrição curta",
           "orbit_categorias_loja": "Categoria", "orbit_tags_loja": "Etiquetas", "orbit_fabricante": "Marca",
           "orbit_imagens": "Imagens", "weight_per_unit": "Peso (kg)", "orbit_comprimento": "Comprimento (cm)",
           "orbit_largura": "Largura (cm)", "orbit_altura": "Altura (cm)"}
# campo da ficha → chave no produto do feed (orbit_dados_loja)
DO_FEED = {"item_name": "titulo", "description": "descricao", "orbit_descricao_curta": "descricao_curta",
           "orbit_categorias_loja": "categorias_loja", "orbit_tags_loja": "tags_loja", "orbit_fabricante": "marca",
           "weight_per_unit": "peso", "orbit_comprimento": "comprimento", "orbit_largura": "largura",
           "orbit_altura": "altura", "orbit_imagens": "imagens"}
CASA = ("stratechna.orbit.stratechna.com", "orbit.stratechna.com")
ESTADOS_STOCK = {"instock": "Em stock", "em_stock": "Em stock", "outofstock": "Esgotado", "esgotado": "Esgotado",
                 "onbackorder": "Sob encomenda", "sob_encomenda": "Sob encomenda", "brevemente": "Brevemente"}


def _feed(doc) -> dict:
    try:
        return json.loads(doc.get("orbit_dados_loja") or "{}") or {}
    except ValueError:
        return {}


def _tipo(doc) -> str:
    if doc.get("orbit_servico_portal"):
        return "servico"
    return "loja" if doc.get("orbit_chave_importador") else "compra"


def _valor_feed(campo: str, feed: dict):
    k = DO_FEED[campo]
    if k == "imagens":
        return "\n".join(u for u in [feed.get("imagem_url")] + list(feed.get("imagens_secundarias") or []) if u)
    v = feed.get(k)
    return "\n".join(v) if isinstance(v, list) else v


def _imagens(doc) -> list:
    locais = {}
    for l in (doc.get("orbit_imagens_locais") or "").splitlines():
        u, _, f = l.partition("\t")
        if f and f != "-":
            locais[u.strip()] = f.strip()
    out = []
    for u in (doc.get("orbit_imagens") or "").splitlines():
        u = u.strip()
        if u:
            out.append({"url": u, "ver": locais.get(u) or u})
    if not out and doc.image:
        out.append({"url": doc.image, "ver": doc.image})
    return out


def _lojas(doc, feed: dict, portal: dict) -> list:
    """As lojas deste tenant (Canal de Venda activo) com o estado do produto em cada uma."""
    if not frappe.db.exists("DocType", "Canal de Venda"):
        return []
    from urllib.parse import quote
    canais = frappe.get_all("Canal de Venda", filters={"activo": 1}, fields=["name", "nome", "url", "tipo", "marca"])
    site = (portal.get("site_url") or "").rstrip("/")
    if site and any((c.url or "").rstrip("/") == site for c in canais):   # só a loja onde o produto está
        canais = [c for c in canais if (c.url or "").rstrip("/") == site]
    else:
        # 21-12-2026: sem confirmação do portal, só as lojas da marca do artigo — um N da Arnox
        # aparecia como «shopinox.eu · Publicado» sem lá estar.
        from orbit.inventario.sync3 import da_loja
        canais = [c for c in canais if da_loja(doc.get("brand"), c.marca)]
    out = []
    for c in canais:
        url = (c.url or "").rstrip("/")
        if url and url == site and portal.get("wp_post_id"):
            ver, estado = f"{url}/?post_type=product&p={portal['wp_post_id']}", portal.get("estado") or "publicado"
        else:
            ver = f"{url}/?s={quote(doc.item_code)}&post_type=product" if url else ""
            estado = feed.get("estado_publicacao") or ("rascunho" if doc.disabled else "publicado")
        out.append({"canal": c.name, "nome": c.nome or c.name, "url": url, "marca": c.marca, "ver": ver,
                    "estado": estado, "tipo": c.tipo})
    return out


def _portal(doc) -> dict:
    if not doc.get("orbit_chave_importador"):
        return {}
    from orbit.inventario.correcoes_importador import enviar
    try:
        r = enviar(doc.orbit_chave_importador, rota="produto")
        return r if r.get("ok") else {}
    except Exception:
        return {}


# campos que mudam em cada volta do espelho e nada dizem a quem lê o histórico
TECNICOS = {"orbit_dados_loja", "orbit_hash_espelho", "orbit_actualizado_feed", "orbit_imagens_locais", "modified",
            "orbit_pendente_ia", "orbit_campos_manuais"}


def _rotulo(meta, campo: str) -> str:
    if campo in ROTULOS:
        return ROTULOS[campo]
    f = meta.get_field(campo)
    return frappe._(f.label) if f and f.label else campo


def _vendas(item: str) -> dict:
    desde = add_days(nowdate(), -90)
    q = lambda sql, *a: frappe.db.sql(sql, a, as_dict=True)
    n = q("""select count(distinct so.name) n, coalesce(sum(i.qty),0) qtd, coalesce(sum(i.base_net_amount),0) valor
             from `tabSales Order Item` i join `tabSales Order` so on so.name=i.parent
             where i.item_code=%s and so.docstatus=1 and so.transaction_date>=%s""", item, desde)[0]
    listas = {
        "encomendas": q("""select so.name, so.transaction_date data, so.customer_name quem, i.qty, so.status estado
                           from `tabSales Order Item` i join `tabSales Order` so on so.name=i.parent
                           where i.item_code=%s and so.docstatus<2 order by so.transaction_date desc, so.creation desc limit 8""", item),
        "orcamentos": q("""select qu.name, qu.transaction_date data, qu.customer_name quem, i.qty, qu.status estado
                           from `tabQuotation Item` i join `tabQuotation` qu on qu.name=i.parent
                           where i.item_code=%s and qu.docstatus<2 order by qu.transaction_date desc, qu.creation desc limit 8""", item),
        "compras": q("""select po.name, po.transaction_date data, po.supplier_name quem, i.qty, po.status estado
                        from `tabPurchase Order Item` i join `tabPurchase Order` po on po.name=i.parent
                        where i.item_code=%s and po.docstatus<2 order by po.transaction_date desc, po.creation desc limit 8""", item),
        "movimentos": q("""select voucher_type tipo, voucher_no name, posting_date data, warehouse armazem, actual_qty qty,
                           qty_after_transaction saldo from `tabStock Ledger Entry`
                           where item_code=%s and is_cancelled=0 order by posting_date desc, posting_time desc, creation desc limit 10""", item),
    }
    nq = q("""select count(distinct qu.name) n from `tabQuotation Item` i join `tabQuotation` qu on qu.name=i.parent
              where i.item_code=%s and qu.docstatus<2 and qu.transaction_date>=%s""", item, desde)[0]
    alteracoes = []
    meta = frappe.get_meta("Item")
    for v in frappe.get_all("Version", filters={"ref_doctype": "Item", "docname": item},
                            fields=["owner", "creation", "data"], order_by="creation desc", limit=10):
        try:
            mud = [c[0] for c in (json.loads(v.data or "{}").get("changed") or [])]
        except ValueError:
            mud = []
        mud = [c for c in mud if c not in TECNICOS]
        if mud:
            alteracoes.append({"quem": frappe.utils.get_fullname(v.owner) if v.owner != "Administrator" else "Sistema",
                               "em": str(v.creation), "campos": list(dict.fromkeys(_rotulo(meta, c) for c in mud))[:8]})
    return {"encomendas_90": n.n, "unidades_90": flt(n.qtd), "valor_90": flt(n.valor), "orcamentos_90": nq.n,
            **listas, "alteracoes": alteracoes}


@frappe.whitelist()
def ficha(name: str) -> dict:
    _guarda()
    doc = frappe.get_doc("Item", name)
    doc.check_permission("read")
    tipo = _tipo(doc)
    feed = _feed(doc) if tipo == "loja" else {}
    portal = _portal(doc) if tipo == "loja" else {}
    manuais = lista(doc)
    # diferenças feed ↔ Orbit, campo a campo (só o que a ficha conhece)
    diferencas = []
    if tipo == "loja" and feed:
        for c in DO_FEED:
            vf, vo = _valor_feed(c, feed), doc.get(c)
            if c == "orbit_imagens":
                vo = doc.get(c) or ""
            if c in manuais or _norm(c, vf) != _norm(c, vo):
                diferencas.append({"campo": c, "rotulo": ROTULOS.get(c, c), "feed": vf, "orbit": vo,
                                   "manual": c in manuais, "devolver": c in manuais and c in CAMPOS_MANUAIS,
                                   "edicao": (portal.get("edicoes") or {}).get(DO_FEED[c]) or None})
    bins = frappe.get_all("Bin", filters={"item_code": name}, fields=["warehouse", "actual_qty", "reserved_qty", "projected_qty"])
    if doc.get("has_serial_no"):   # 22-12-2026: os números em cada armazém, para o «Acertar stock…» os trazer
        for b in bins:
            b["series"] = frappe.get_all("Serial No", filters={"item_code": name, "warehouse": b.warehouse, "status": "Active"},
                                         pluck="name", order_by="name asc", limit_page_length=5000)
    ofertas = frappe.get_all("Oferta do Fornecedor", filters={"item_code": name},
                             fields=["name", "supplier", "ref_fornecedor", "activa", "pode_vender", "estado_stock", "quantidade",
                                     "quantidade_conhecida", "lida_em", "prazo_entrega", "data_reposicao", "custo",
                                     "preco_base_venda", "pvr", "ausente_desde", "tipo_fornecimento"]) \
        if frappe.db.exists("DocType", "Oferta do Fornecedor") else []
    for o in ofertas:
        o["estado_pt"] = ESTADOS_STOCK.get((o.estado_stock or "").lower(), o.estado_stock or "")
        o["fornecedor_nome"] = frappe.db.get_value("Supplier", o.supplier, "supplier_name") or o.supplier
    precos = frappe.get_all("Item Price", filters={"item_code": name},
                            fields=["name", "price_list", "price_list_rate", "currency", "selling", "buying", "valid_from", "valid_upto"],
                            order_by="selling desc, price_list")
    custo = flt(doc.get("orbit_custo")) or next((flt(p.price_list_rate) for p in precos if p.buying), 0) or flt(doc.valuation_rate)
    venda = flt(doc.get("orbit_preco_regular")) or next((flt(p.price_list_rate) for p in precos if p.selling), 0) or flt(doc.standard_rate)
    imposto = [{"modelo": t.item_tax_template, "categoria": t.tax_category} for t in doc.get("taxes") or []]
    fornecedores = [{"supplier": s.supplier, "nome": frappe.db.get_value("Supplier", s.supplier, "supplier_name") or s.supplier,
                     "ref": s.supplier_part_no} for s in doc.get("supplier_items") or []]
    pers = feed.get("campos_personalizados") if isinstance(feed.get("campos_personalizados"), dict) else {}
    servico = {}
    if tipo == "servico":
        portal_url = (frappe.conf.get("orbit_portal_url") or "https://portal.stratechna.com").rstrip("/")
        servico = {"familia": doc.item_group, "ciclo": doc.get("orbit_ciclo"), "abrir": f"{portal_url}/admin/catalogo-subscricoes",
                   "orcamentos": frappe.db.sql("""select count(distinct parent) from `tabQuotation Item` where item_code=%s""", name)[0][0]}
    portal_url = (frappe.conf.get("orbit_portal_url") or "https://portal.stratechna.com").rstrip("/")
    return {
        "tipo": tipo, "name": doc.name, "item_code": doc.item_code, "disabled": doc.disabled, "modified": str(doc.modified),
        "pode_gravar": tipo != "servico" and frappe.has_permission("Item", "write", doc),
        "admin": "System Manager" in frappe.get_roles(),
        "pode_acertar": bool(frappe.has_permission("Stock Reconciliation", "create")),
        "chave": doc.get("orbit_chave_importador"), "manuais": sorted(manuais),
        "resumo": {"item_name": doc.item_name, "description": doc.description, "orbit_descricao_curta": doc.get("orbit_descricao_curta"),
                   "imagens": _imagens(doc), "orbit_imagens": doc.get("orbit_imagens") or "", "item_group": doc.item_group,
                   "brand": doc.brand, "stock_uom": doc.stock_uom, "is_stock_item": doc.is_stock_item, "is_sales_item": doc.is_sales_item,
                   "fornecedor_feed": doc.get("orbit_fornecedor_feed") or feed.get("fornecedor_nome")},
        "lojas": _lojas(doc, feed, portal) if tipo == "loja" else [],
        "loja": {"orbit_categorias_loja": doc.get("orbit_categorias_loja") or "", "orbit_tags_loja": doc.get("orbit_tags_loja") or "",
                 "orbit_fabricante": doc.get("orbit_fabricante") or "",
                 "categoria_manual": portal.get("categoria_manual"),
                 "atributos": feed.get("atributos") or {}, "atributos_locais": feed.get("atributos_locais") or {},
                 "atributos_variacao": feed.get("atributos_variacao") or {}, "pai": feed.get("produto_pai_ref"),
                 "variantes": frappe.get_all("Item", filters={"orbit_pai_ref": feed.get("ref")}, fields=["name", "item_name", "item_code"], limit=50)
                 if feed.get("ref") and frappe.db.has_column("Item", "orbit_pai_ref") else [],
                 "cross_sell": feed.get("cross_sell_refs") or [], "upsell": feed.get("upsell_refs") or [],
                 # o SEO é um serviço do portal; a ligação ao ecrã do serviço só serve na casa (os clientes não entram no admin)
                 "seo": f"{portal_url}/admin/seo" if frappe.local.site in CASA else ""},
        "preco": {"custo": custo, "venda": venda, "margem": round((venda - custo) / venda * 100, 1) if venda and custo else None,
                  "pvp": flt(feed.get("preco_pvp")) or None, "promocional": flt(feed.get("preco_promocional")) or None,
                  "congelado": bool(feed.get("preco_congelado")), "sob_consulta": bool(feed.get("preco_sob_consulta")),
                  "sku": doc.item_code, "ean": doc.get("orbit_ean") or feed.get("ean"), "precos": precos, "imposto": imposto,
                  "stock": bins, "ofertas": ofertas, "estado_stock": ESTADOS_STOCK.get(str(feed.get("estado_stock") or "").lower(), feed.get("estado_stock")),
                  "prazo": feed.get("prazo_entrega_com_preco") or feed.get("prazo_entrega"), "reposicao": feed.get("data_reposicao")},
        "envio": {"weight_per_unit": doc.weight_per_unit, "weight_uom": doc.weight_uom, "orbit_comprimento": doc.get("orbit_comprimento"),
                  "orbit_largura": doc.get("orbit_largura"), "orbit_altura": doc.get("orbit_altura"),
                  "medidas_rever": feed.get("medidas_rever") or [], "transporte": feed.get("transporte"),
                  "gradeamento": pers.get("gradeamento"), "rota": pers.get("transporte_rota"),
                  "peso_origem": pers.get("peso_origem"), "medidas_origem": pers.get("medidas_origem")},
        "fornecedor": {"nome": feed.get("fornecedor_nome"), "ref": feed.get("ref"), "ean": feed.get("ean"), "mpn": feed.get("mpn"),
                       "actualizado": feed.get("actualizado_em"), "dados_actualizado": feed.get("dados_actualizado_em"),
                       "fornecedores": fornecedores, "diferencas": diferencas},
        "vendas": _vendas(name),
        "servico": servico,
    }


def _fabricante(nome: str) -> str | None:
    nome = (nome or "").strip()[:140]
    if nome and not frappe.db.exists("Manufacturer", nome):
        frappe.get_doc({"doctype": "Manufacturer", "short_name": nome}).insert(ignore_permissions=True)
    return nome or None


@frappe.whitelist(methods=["POST"])
def gravar(name: str, dados: str | dict) -> dict:
    """Grava os campos da ficha. Num artigo do importador, cada campo mudado fica «Editado à mão no Orbit» e vai ao
    importador (manuais.antes_de_validar + correcoes_importador.depois_de_gravar)."""
    _guarda()
    doc = frappe.get_doc("Item", name)
    doc.check_permission("write")
    if _tipo(doc) == "servico":
        frappe.throw("Este serviço é do catálogo do portal: muda-se no portal.")
    d = json.loads(dados) if isinstance(dados, str) else dados
    for campo, v in (d or {}).items():
        if campo not in EDITAVEIS:
            continue
        if campo == "orbit_fabricante":
            v = _fabricante(v)
        elif campo in ("weight_per_unit", "orbit_comprimento", "orbit_largura", "orbit_altura"):
            v = flt(v) or 0
            if campo == "weight_per_unit" and v and not doc.weight_uom and frappe.db.exists("UOM", "Kg"):
                doc.weight_uom = "Kg"
        elif campo == "orbit_imagens":
            urls = [u.strip() for u in (v if isinstance(v, list) else str(v or "").splitlines()) if str(u).strip()]
            urls = [frappe.utils.get_url(u) if u.startswith("/files/") else u for u in urls][:30]
            v = "\n".join(urls)
            if urls:   # a principal passa a ser a 1.ª (a cópia local, se já existir)
                local = {l.split("\t")[0]: l.split("\t")[1] for l in (doc.get("orbit_imagens_locais") or "").splitlines()
                         if "\t" in l and l.split("\t")[1] not in ("", "-")}
                base = frappe.utils.get_url()
                doc.image = local.get(urls[0]) or (urls[0][len(base):] if urls[0].startswith(base + "/files/") else urls[0])
        if not doc.meta.has_field(campo):
            continue
        doc.set(campo, v)
    doc.save()
    return {"ok": True, "modified": str(doc.modified)}


@frappe.whitelist(methods=["POST"])
def devolver(name: str, campos: str | list) -> dict:
    _guarda()
    from orbit.inventario.correcoes_importador import devolver_ao_importador
    return devolver_ao_importador(name, campos)


@frappe.whitelist(methods=["POST"])
def categoria(name: str, id: int, nome: str) -> dict:
    _guarda()
    from orbit.inventario.correcoes_importador import mudar_categoria
    return mudar_categoria(name, id, nome)


@frappe.whitelist()
def categorias(name: str) -> list:
    """As categorias da loja da conta (ao vivo, pelo portal) para escolher."""
    _guarda()
    doc = frappe.get_doc("Item", name)
    doc.check_permission("read")
    from orbit.inventario.correcoes_importador import enviar
    r = enviar(doc.get("orbit_chave_importador") or "0:x", rota="categorias")
    if r.get("ok") is False:
        frappe.throw(r.get("motivo") or "O portal não respondeu.")
    return r.get("categorias") or []
