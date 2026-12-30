"""Listagens parametrizáveis (pedido do Vítor, 30-12-2026): artigos, clientes e fornecedores.

Escolhem-se os campos e a sua ordem, os filtros (marca, categoria, stock, preço, entradas em stock de A a B…) e o
logótipo; sai em PDF — com o logótipo, o título e o cabeçalho das colunas em todas as páginas — ou em Excel. Cada
configuração pode guardar-se como modelo, só da pessoa ou para a equipa.

O stock é o próprio (armazéns do Orbit); a disponibilidade dos fornecedores não conta. As entradas vêm dos movimentos
de stock: recepções, faturas de fornecedor, entradas de inventário e acertos positivos — nunca transferências entre
armazéns nem devoluções de clientes.
"""
import base64
import io
import json
import mimetypes

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime

from orbit.interface.api import _guarda
from orbit.interface.erp_listas import _ler_v
from orbit.interface.tabelas import ZONAS, _contactos, _dividas, _esc, _moradas, _precos, _taxas_iva

DT = {"artigos": "Item", "clientes": "Customer", "fornecedores": "Supplier"}
TITULO = {"artigos": "Listagem de artigos", "clientes": "Listagem de clientes", "fornecedores": "Listagem de fornecedores"}
MAX_PDF = 5000   # acima disto o PDF demora mais do que um pedido aguenta: Excel, ou filtrar

# chave: (rótulo, tipo, peso da coluna no PDF). Tipos: t texto · n quantidade · m moeda · p percentagem · d data
CAMPOS = {
    "artigos": {
        "referencia": ("Referência", "t", 10), "designacao": ("Designação", "t", 34), "marca": ("Marca", "t", 9),
        "fabricante": ("Fabricante", "t", 11), "modelo": ("Modelo", "t", 11), "medidas": ("Medidas (mm)", "t", 14),
        "categoria": ("Categoria", "t", 15), "ean": ("Código EAN", "t", 13), "ref_forn": ("Ref.ª fornecedor", "t", 12),
        "fornecedor": ("Fornecedor", "t", 14), "unidade": ("Unidade", "t", 8), "preco": ("Preço sem IVA", "m", 11),
        "iva": ("IVA", "p", 6), "pvp": ("PVP com IVA", "m", 11), "stock": ("Stock", "n", 7),
        "armazens": ("Armazém", "t", 14), "entrada_data": ("Última entrada", "d", 10), "entrada_qtd": ("Qtd. entrada", "n", 9),
        "custo": ("Custo", "m", 10), "valor_stock": ("Valor do stock (custo)", "m", 12),
        "descricao": ("Descrição", "t", 38), "criado": ("Criado em", "d", 10),
    },
    "clientes": {
        "codigo": ("Código", "t", 12), "nome": ("Nome", "t", 28), "nif": ("Contribuinte", "t", 11), "morada": ("Morada", "t", 28),
        "cp": ("Código postal", "t", 9), "localidade": ("Localidade", "t", 13), "distrito": ("Distrito", "t", 11), "pais": ("País", "t", 9),
        "email": ("E-mail", "t", 22), "telefone": ("Telefone", "t", 12), "contacto": ("Pessoa de contacto", "t", 16),
        "contacto_email": ("E-mail do contacto", "t", 22), "contacto_tel": ("Telefone do contacto", "t", 12),
        "website": ("Website", "t", 15), "grupo": ("Grupo", "t", 12), "vendedor": ("Vendedor", "t", 14),
        "prazo": ("Prazo de pagamento", "t", 13), "metodo": ("Método de pagamento", "t", 13), "limite": ("Limite de crédito", "m", 11),
        "faturado": ("Total faturado (c/ IVA)", "m", 12), "divida": ("Dívida", "m", 10), "ultima_fatura": ("Última fatura", "d", 10),
        "obs": ("Observações", "t", 26), "criado": ("Criado em", "d", 10),
    },
}
CAMPOS["fornecedores"] = {k: v for k, v in CAMPOS["clientes"].items() if k != "vendedor"}
OMISSAO = {"artigos": ["referencia", "designacao", "pvp"], "clientes": ["nome", "nif", "localidade", "telefone", "email"],
           "fornecedores": ["nome", "nif", "localidade", "telefone", "email"]}
RESERVADOS = ("custo", "valor_stock")   # só a quem vê as compras
ESCOLHAS = {"stock": ("todos", "com", "sem"), "preco": ("todos", "com", "sem"), "divida": ("todos", "com", "sem"),
            "orientacao": ("auto", "vertical", "compacta", "horizontal")}
# entradas a sério: recepções, compras com stock, entradas de inventário e acertos positivos
ENTRADAS = """from `tabStock Ledger Entry` s left join `tabStock Entry` e on s.voucher_type='Stock Entry' and e.name=s.voucher_no
    where s.is_cancelled=0 and s.actual_qty>0 and (s.voucher_type in ('Purchase Receipt','Purchase Invoice','Stock Reconciliation')
    or (s.voucher_type='Stock Entry' and e.purpose in ('Material Receipt','Manufacture','Repack')))"""


def _tipo(tipo):
    if tipo not in DT:
        frappe.throw(_("Listagem desconhecida."))
    frappe.has_permission(DT[tipo], "read", throw=True)
    return DT[tipo]


def _ve_custos():
    return frappe.has_permission("Purchase Invoice", "read")


def _campos(tipo):
    return {k: v for k, v in CAMPOS[tipo].items() if k not in RESERVADOS or _ve_custos()}


def _marcas():
    return frappe.get_all("Brand", filters={"name": ["in", _marcas_do_negocio()]}, fields=["name", "image", "orbit_cor"], order_by="name")


def _marcas_do_negocio():
    """As marcas do negócio têm logótipo ou série próprios (o fabricante vive noutro campo)."""
    return [b.name for b in frappe.get_all("Brand", fields=["name", "image", "orbit_serie"], limit=0) if b.image or b.orbit_serie] or [""]


def _lista(v):
    return [str(x) for x in v if isinstance(x, (str, int))][:200] if isinstance(v, list) else []


def _data(v):
    try:
        return str(getdate(v)) if v else ""
    except Exception:  # noqa: BLE001 — data escrita à mão e inválida
        frappe.throw(_("Data inválida."))


def configurar(tipo, config) -> dict:
    """A configuração limpa: só campos, filtros e valores conhecidos."""
    c = json.loads(config or "{}") if isinstance(config, str) else dict(config or {})
    existentes = _campos(tipo)
    campos = [x for x in dict.fromkeys(_lista(c.get("campos"))) if x in existentes] or OMISSAO[tipo]
    out = {"campos": campos, "titulo": str(c.get("titulo") or "").strip()[:120], "logo": str(c.get("logo") or "")[:140],
           "q": str(c.get("q") or "").strip()[:80], "marcas": _lista(c.get("marcas")), "categoria": str(c.get("categoria") or "")[:140],
           "armazem": str(c.get("armazem") or "")[:140], "zonas": [z for z in _lista(c.get("zonas")) if z in ZONAS],
           "inativos": cint(c.get("inativos")), "de": _data(c.get("de")), "ate": _data(c.get("ate")),
           "ordem": c.get("ordem") if c.get("ordem") in existentes else campos[0], "desc": cint(c.get("desc"))}
    for k, op in ESCOLHAS.items():
        out[k] = c.get(k) if c.get(k) in op else op[0]
    if out["de"] and out["ate"] and out["de"] > out["ate"]:
        frappe.throw(_("A data inicial é posterior à data final."))
    return out


def _blocos(nomes, n=1000):
    for i in range(0, len(nomes), n):
        yield nomes[i:i + n]


def _mapa(func, nomes):
    out = {}
    for b in _blocos(nomes):
        out.update(func(b))
    return out


# ── linhas ──────────────────────────────────────────────────────────────────────────────────────────────────
def _artigos(c):
    cond, v = ["i.disabled=%(inat)s", "ifnull(i.has_variants,0)=0"], {"inat": c["inativos"]}
    if c["q"]:
        v["q"] = f"%{c['q']}%"
        cond.append("(i.name like %(q)s or i.item_name like %(q)s)")
    if c["marcas"]:
        v["marcas"] = tuple(c["marcas"])
        cond.append("i.brand in %(marcas)s")
    if c["categoria"]:
        g = frappe.db.get_value("Item Group", c["categoria"], ["lft", "rgt"], as_dict=True)
        if not g:
            frappe.throw(_("Categoria desconhecida."))
        v.update(lft=g.lft, rgt=g.rgt)
        cond.append("i.item_group in (select name from `tabItem Group` where lft>=%(lft)s and rgt<=%(rgt)s)")
    arm_b = arm_s = ""
    if c["armazem"]:
        a = frappe.db.get_value("Warehouse", c["armazem"], ["lft", "rgt"], as_dict=True)
        if not a:
            frappe.throw(_("Armazém desconhecido."))
        v.update(alft=a.lft, argt=a.rgt)
        sub = "(select name from `tabWarehouse` where lft>=%(alft)s and rgt<=%(argt)s)"
        arm_b, arm_s = f" and b.warehouse in {sub}", f" and s.warehouse in {sub}"
    periodo = ""
    if c["de"]:
        v["de"] = c["de"]
        periodo += " and s.posting_date>=%(de)s"
    if c["ate"]:
        v["ate"] = c["ate"]
        periodo += " and s.posting_date<=%(ate)s"
    tem = {f.fieldname for f in frappe.get_meta("Item").fields}
    extra = [x for x in ("orbit_fabricante", "orbit_ficha_marca", "orbit_ficha_modelo", "orbit_mpn", "orbit_ficha_medidas", "orbit_largura",
                         "orbit_comprimento", "orbit_altura", "orbit_ean", "orbit_custo", "orbit_ficha_fornecedor") if x in tem]
    itens = frappe.db.sql(f"""select i.name, i.item_name, i.brand, i.item_group, i.stock_uom, i.description, i.creation
        {''.join(', i.`' + x + '`' for x in extra)} from tabItem i where {' and '.join(cond)}""", v, as_dict=True)
    stock = {x.item_code: x for x in frappe.db.sql(f"""select b.item_code, sum(b.actual_qty) q, sum(b.stock_value) val,
        group_concat(if(b.actual_qty<>0, w.warehouse_name, null) order by w.warehouse_name separator ', ') arm
        from tabBin b join tabWarehouse w on w.name=b.warehouse where 1=1{arm_b} group by b.item_code""", v, as_dict=True)}
    if c["stock"] != "todos":
        com = c["stock"] == "com"
        itens = [i for i in itens if (flt((stock.get(i.name) or {}).get("q")) > 0) == com]
    entradas = {}
    if periodo or {"entrada_data", "entrada_qtd"} & set(c["campos"]):
        entradas = {x.item_code: x for x in frappe.db.sql(f"""select s.item_code, max(s.posting_date) d, sum(s.actual_qty) q
            {ENTRADAS}{arm_s}{periodo} group by s.item_code""", v, as_dict=True)}
        if periodo:
            itens = [i for i in itens if i.name in entradas]
    nomes = [i.name for i in itens]
    precos = {k: x[0] for k, x in _mapa(_precos, nomes).items()}
    if c["preco"] != "todos":
        com = c["preco"] == "com"
        itens = [i for i in itens if (flt(precos.get(i.name)) > 0) == com]
        nomes = [i.name for i in itens]
    pede = set(c["campos"])
    iva = _mapa(_taxas_iva, nomes) if pede & {"iva", "pvp"} else {}
    eans, forn = {}, {}
    if "ean" in pede:
        for b in _blocos(nomes):
            for x in frappe.db.sql("select parent, barcode from `tabItem Barcode` where parent in %s order by idx", (tuple(b),), as_dict=True):
                eans.setdefault(x.parent, x.barcode)
    if pede & {"fornecedor", "ref_forn"}:
        for b in _blocos(nomes):
            for x in frappe.db.sql("""select t.parent, t.supplier_part_no, s.supplier_name from `tabItem Supplier` t
                    left join tabSupplier s on s.name=t.supplier where t.parent in %s order by t.idx""", (tuple(b),), as_dict=True):
                forn.setdefault(x.parent, x)
    custos = {}
    if "custo" in pede:
        for b in _blocos(nomes):
            custos.update(dict(frappe.db.sql("""select p.item_code, max(p.price_list_rate) from `tabItem Price` p join `tabPrice List` l
                on l.name=p.price_list where l.buying=1 and l.enabled=1 and p.item_code in %s group by p.item_code""", (tuple(b),))))
    out = []
    for i in itens:
        s, e, f = stock.get(i.name) or {}, entradas.get(i.name) or {}, forn.get(i.name) or {}
        preco = flt(precos.get(i.name)) or None
        taxa = flt(iva.get(i.name)) if iva else 0
        med = (i.get("orbit_ficha_medidas") or "").strip()
        if not med:
            cm = [flt(i.get(x)) for x in ("orbit_largura", "orbit_comprimento", "orbit_altura")]
            med = " x ".join(f"{round(x * 10):d}" for x in cm) if all(x > 0 for x in cm) else ""
        out.append({
            "referencia": i.name, "designacao": i.item_name, "marca": i.brand or "", "categoria": i.item_group,
            "fabricante": i.get("orbit_ficha_marca") or i.get("orbit_fabricante") or "",
            "modelo": i.get("orbit_ficha_modelo") or i.get("orbit_mpn") or "", "medidas": med,
            "ean": eans.get(i.name) or i.get("orbit_ean") or "", "ref_forn": f.get("supplier_part_no") or "",
            "fornecedor": f.get("supplier_name") or i.get("orbit_ficha_fornecedor") or "", "unidade": _(i.stock_uom or ""), "preco": preco,
            "iva": taxa, "pvp": flt(preco * (1 + taxa / 100), 2) if preco else None, "stock": flt(s.get("q")),
            "armazens": s.get("arm") or "", "entrada_data": e.get("d"), "entrada_qtd": flt(e.get("q")) if e else None,
            "custo": flt(custos.get(i.name)) or flt(i.get("orbit_custo")) or None, "valor_stock": flt(s.get("val"), 2),
            "descricao": " ".join(frappe.utils.strip_html(i.description or "").split())[:400] if "descricao" in pede else "",
            "criado": getdate(i.creation)})
    return out


def _entidades(tipo, c):
    dt = DT[tipo]
    cli = dt == "Customer"
    nome_c, pm, pc = ("customer_name", "customer_primary_address", "customer_primary_contact") if cli else \
        ("supplier_name", "supplier_primary_address", "supplier_primary_contact")
    cond, v = ["ifnull(e.disabled,0)=%(inat)s"], {"inat": c["inativos"]}
    if c["q"]:
        v["q"] = f"%{c['q']}%"
        cond.append(f"(e.name like %(q)s or e.`{nome_c}` like %(q)s or e.tax_id like %(q)s)")
    if c["de"]:
        v["de"] = c["de"]
        cond.append("date(e.creation)>=%(de)s")
    if c["ate"]:
        v["ate"] = c["ate"]
        cond.append("date(e.creation)<=%(ate)s")
    tem = {f.fieldname for f in frappe.get_meta(dt).fields}
    extra = [x for x in ("orbit_metodo_pagamento", "orbit_limite_credito", "orbit_obs", "account_manager") if x in tem]
    grupo = "customer_group" if cli else "supplier_group"
    ents = frappe.db.sql(f"""select e.name, e.`{nome_c}` nome, e.tax_id, e.website, e.payment_terms, e.`{grupo}` grupo, e.creation,
        e.`{pm}` pm, e.`{pc}` pc {''.join(', e.`' + x + '`' for x in extra)} from `tab{dt}` e where {' and '.join(cond)}""", v, as_dict=True)
    nomes = [e.name for e in ents]
    pms, pcs = {e.name: e.pm for e in ents}, {e.name: e.pc for e in ents}
    mor = _mapa(lambda b: _moradas(dt, b, pms), nomes)
    if c["zonas"]:
        ents = [e for e in ents if (mor.get(e.name) or {}).get("state") in c["zonas"]]
        nomes = [e.name for e in ents]
    div = _mapa(lambda b: _dividas(dt, b), nomes)
    if c["divida"] != "todos":
        com = c["divida"] == "com"
        ents = [e for e in ents if (flt(div.get(e.name)) > 0) == com]
        nomes = [e.name for e in ents]
    con = _mapa(lambda b: _contactos(dt, b, pcs), nomes)
    fat, parte = ("Sales Invoice", "customer") if cli else ("Purchase Invoice", "supplier")
    tot = {}
    if {"faturado", "ultima_fatura"} & set(c["campos"]):
        for b in _blocos(nomes):
            for x in frappe.db.sql(f"""select `{parte}` p, sum(base_grand_total) t, max(posting_date) d from `tab{fat}`
                    where docstatus=1 and `{parte}` in %s group by `{parte}`""", (tuple(b),), as_dict=True):
                tot[x.p] = x
    vend = dict(frappe.get_all("User", fields=["name", "full_name"], as_list=True, limit=0)) if "vendedor" in c["campos"] else {}
    out = []
    for e in ents:
        a, k, t = mor.get(e.name) or {}, con.get(e.name) or {}, tot.get(e.name) or {}
        out.append({
            "codigo": e.name, "nome": e.nome, "nif": e.tax_id or "", "morada": " ".join(x for x in (a.get("address_line1"), a.get("address_line2")) if x),
            "cp": a.get("pincode") or "", "localidade": a.get("city") or "", "distrito": a.get("state") or "", "pais": _(a.get("country") or ""),
            "email": a.get("email_id") or k.get("email_id") or "", "telefone": a.get("phone") or k.get("phone") or k.get("mobile_no") or "",
            "contacto": k.get("full_name") or " ".join(x for x in (k.get("first_name"), k.get("last_name")) if x),
            "contacto_email": k.get("email_id") or "", "contacto_tel": k.get("phone") or k.get("mobile_no") or "", "website": e.website or "",
            "grupo": _(e.grupo or ""), "vendedor": vend.get(e.get("account_manager")) or e.get("account_manager") or "",
            "prazo": e.payment_terms or "", "metodo": e.get("orbit_metodo_pagamento") or "", "limite": flt(e.get("orbit_limite_credito")) or None,
            "faturado": flt(t.get("t"), 2), "divida": flt(div.get(e.name), 2), "ultima_fatura": t.get("d"), "obs": e.get("orbit_obs") or "",
            "criado": getdate(e.creation)})
    return out


def linhas(tipo, c):
    r = _artigos(c) if tipo == "artigos" else _entidades(tipo, c)
    t = CAMPOS[tipo][c["ordem"]][1]
    vazio = [x for x in r if x[c["ordem"]] in (None, "")]
    cheio = [x for x in r if x[c["ordem"]] not in (None, "")]
    cheio.sort(key=(lambda x: str(x[c["ordem"]]).casefold()) if t == "t" else (lambda x: x[c["ordem"]]), reverse=bool(c["desc"]))
    return cheio + vazio   # sem valor, sempre no fim


# ── apresentação ────────────────────────────────────────────────────────────────────────────────────────────
def _num(v, casas=2):
    return f"{flt(v):,.{casas}f}".replace(",", " ").replace(".", ",")


def texto(v, t):
    if v is None or v == "":
        return ""
    if t == "m":
        return _num(v) + " €"
    if t == "p":
        return (_num(v, 0) if flt(v) == int(flt(v)) else _num(v)) + " %"
    if t == "n":
        return _num(v, 0) if flt(v) == int(flt(v)) else _num(v)
    if t == "d":
        return getdate(v).strftime("%d-%m-%Y")
    return str(v)


def resumo_filtros(tipo, c) -> str:
    d = lambda x: getdate(x).strftime("%d-%m-%Y")   # noqa: E731
    p = []
    if c["marcas"]:
        p.append("Marca: " + ", ".join(c["marcas"]))
    if c["categoria"]:
        p.append("Categoria: " + c["categoria"])
    if c["armazem"]:
        p.append("Armazém: " + (frappe.db.get_value("Warehouse", c["armazem"], "warehouse_name") or c["armazem"]))
    if tipo == "artigos":
        p += {"com": ["Só com stock"], "sem": ["Só sem stock"]}.get(c["stock"], [])
        p += {"com": ["Só com preço"], "sem": ["Só sem preço"]}.get(c["preco"], [])
    else:
        p += {"com": ["Só com dívida"], "sem": ["Só sem dívida"]}.get(c["divida"], [])
        if c["zonas"]:
            p.append("Zona: " + ", ".join(c["zonas"]))
    if c["de"] or c["ate"]:
        rot = "Entrados em stock" if tipo == "artigos" else "Criados"
        p.append(rot + (f" de {d(c['de'])}" if c["de"] else "") + (f" até {d(c['ate'])}" if c["ate"] else ""))
    if c["inativos"]:
        p.append("Inativos")
    if c["q"]:
        p.append(f"Pesquisa: «{c['q']}»")
    return " · ".join(p)


def _logo(marca):
    """(bytes, tipo) do logótipo da marca, do ficheiro do próprio Orbit; None se não houver."""
    url = marca and frappe.db.get_value("Brand", marca, "image")
    if not url or not url.startswith(("/files/", "/private/files/")):
        return None
    f = frappe.db.get_value("File", {"file_url": url}, "name")
    try:
        dados = frappe.get_doc("File", f).get_content() if f else open(frappe.get_site_path("public", url.lstrip("/")), "rb").read()
    except Exception:  # noqa: BLE001 — sem o ficheiro, sai o nome da marca em texto
        return None
    return (dados.encode() if isinstance(dados, str) else dados), (mimetypes.guess_type(url)[0] or "image/png")


def _larguras(cs, regs):
    """A largura de cada coluna pelo que lá está escrito, em caracteres: os números cabem numa linha, os textos podem
    partir-se entre palavras, e uma coluna com poucos dados não rouba espaço às outras."""
    out = {}
    for k, x in cs.items():
        vs = [texto(r[k], x[1]) for r in regs]
        cab = max(len(p) for p in x[0].split()) + 1
        if x[1] in "nmpd":
            out[k] = max([cab] + [len(v) for v in vs])
            continue
        ls = sorted(len(v) for v in vs if v)
        palavra = sorted(max(len(p) for p in v.split()) for v in vs if v.strip())
        tipico = ls[int(len(ls) * 0.9)] if ls else 0
        out[k] = max(cab, palavra[int(len(palavra) * 0.98)] if palavra else 0, min(tipico, 46))
    return {k: v + 2 for k, v in out.items()}


def _pdf(tipo, c, regs, colunas=None, sub=None, totais=None, rodape=None):
    """`colunas`, `sub`, `totais` e `rodape` servem outras listagens com o mesmo aspecto (o Controlo de stocks): os campos
    delas, a linha dos filtros, os cartões do resumo [(rótulo, valor)] e a linha do total {campo: valor}."""
    from frappe.utils.pdf import get_pdf
    cs = {k: (colunas or CAMPOS[tipo])[k] for k in c["campos"]}
    larg = _larguras(cs, regs + ([{**{k: None for k in cs}, **rodape}] if rodape else []))
    peso = sum(larg.values())
    deitado = c["orientacao"] == "horizontal" or (c["orientacao"] == "auto" and peso > 150)
    letra, folga = (7.4, "2px 3px") if c["orientacao"] == "compacta" else (9, "4px")
    cor = (frappe.db.get_value("Brand", c["logo"], "orbit_cor") if c["logo"] else "") or "#1f2328"
    lg = _logo(c["logo"])
    logo = f'<img src="data:{lg[1]};base64,{base64.b64encode(lg[0]).decode()}" style="max-height:44px;max-width:190px">' if lg else \
        f'<b style="font-size:17px">{_esc(c["logo"])}</b>'
    alinha = lambda t: ' class="n"' if t in "nmp" else ""   # noqa: E731
    cab = "".join(f'<th style="width:{larg[k] * 100 / peso:.1f}%"{alinha(x[1])}>{_esc(x[0])}</th>' for k, x in cs.items())
    corpo = "".join("<tr>" + "".join(f"<td{alinha(x[1])}>{_esc(texto(r[k], x[1]))}</td>" for k, x in cs.items()) + "</tr>" for r in regs)
    if rodape:
        pri = next(iter(cs))
        corpo += '<tr class="tot">' + "".join(f"<td{alinha(x[1])}>{_esc(texto(rodape[k], x[1]) if k in rodape else ('Total' if k == pri else ''))}</td>" for k, x in cs.items()) + "</tr>"
    cartoes = ('<table class="r"><tr>' + "".join(f"<td><span>{_esc(a)}</span><br><b>{_esc(b)}</b></td>" for a, b in totais) + "</tr></table>") if totais else ""
    base = "font-family:'DejaVu Sans',sans-serif;color:#1f2328;"
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
    body{{{base}font-size:{letra}px;margin:0}} table.l{{width:100%;border-collapse:collapse;table-layout:fixed}}
    table.l thead{{display:table-header-group}} table.l tr{{page-break-inside:avoid}}
    table.l th{{text-align:left;font-size:{letra - 0.4}px;background:#f1f3f6;border-bottom:1.5px solid {_esc(cor)};padding:5px 4px;vertical-align:bottom}}
    table.l td{{border-bottom:1px solid #e3e7ec;padding:{folga};vertical-align:top;word-wrap:break-word;overflow-wrap:break-word}}
    table.l tbody tr:nth-child(even) td{{background:#f3f5f7}}
    table.l td.n,table.l th.n{{text-align:right}} table.l td.n{{white-space:nowrap}}
    table.l tr.tot td{{font-weight:bold;border-top:1.5px solid {_esc(cor)};background:#fff!important}}
    table.r{{width:100%;border-collapse:separate;border-spacing:6px 0;margin:0 -6px 10px;table-layout:fixed}}
    table.r td{{border:1px solid #dfe3e8;border-radius:4px;padding:7px 9px;font-size:8.5px;color:#5b6470}} table.r b{{font-size:13px;color:#1f2328}}
    </style></head><body>
    <div id="header-html"><table style="width:100%;border-collapse:collapse;{base}"><tr>
      <td style="vertical-align:middle;width:36%">{logo}</td>
      <td style="vertical-align:middle;text-align:right"><div style="font-size:14px;font-weight:bold">{_esc(c['titulo'] or TITULO[tipo])}</div>
      <div style="font-size:8.5px;color:#5b6470;margin-top:3px">{_esc(resumo_filtros(tipo, c) if sub is None else sub)}</div>
      <div style="font-size:8.5px;color:#5b6470;margin-top:2px">{len(regs)} registo(s) · {now_datetime().strftime('%d-%m-%Y %H:%M')}</div></td></tr></table>
      <div style="border-bottom:2px solid {_esc(cor)};margin-top:6px"></div></div>
    {cartoes}<table class="l"><thead><tr>{cab}</tr></thead><tbody>{corpo or f'<tr><td colspan="{len(cs)}">Sem registos para estes filtros.</td></tr>'}</tbody></table>
    </body></html>"""
    return get_pdf(html, {"page-size": "A4", "orientation": "Landscape" if deitado else "Portrait", "margin-top": "32mm", "header-spacing": "4",
                          "margin-bottom": "14mm", "margin-left": "11mm", "margin-right": "11mm", "footer-right": "[page] / [topage]",
                          "footer-font-size": "8", "footer-font-name": "DejaVu Sans"})


def _xlsx(tipo, c, regs, colunas=None, sub=None, totais=None, rodape=None):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    cs = [(colunas or CAMPOS[tipo])[k] for k in c["campos"]]
    wb = Workbook()
    ws = wb.active
    ws.title = tipo.capitalize()
    lg = _logo(c["logo"])
    if lg:
        try:
            im = Image(io.BytesIO(lg[0]))
            f = min(170 / im.width, 44 / im.height)
            im.width, im.height = im.width * f, im.height * f
            ws.add_image(im, "A1")
        except Exception:  # noqa: BLE001 — SVG não entra no Excel
            lg = None
    if not lg:
        ws["A1"] = c["logo"]
    ws.row_dimensions[1].height = 38
    ws["A2"], ws["A3"] = c["titulo"] or TITULO[tipo], " · ".join(x for x in (resumo_filtros(tipo, c) if sub is None else sub, f"{len(regs)} registo(s)", now_datetime().strftime("%d-%m-%Y %H:%M")) if x)
    ws["A2"].font, ws["A3"].font = Font(name="Arial", size=13, bold=True), Font(name="Arial", size=9, color="5B6470")
    fmt = {"m": '#,##0.00 "€"', "n": "#,##0.##", "p": '0.## "%"', "d": "dd-mm-yyyy"}
    for j, x in enumerate(cs, 1):
        h = ws.cell(5, j, x[0])
        h.font, h.fill = Font(name="Arial", size=10, bold=True), PatternFill("solid", fgColor="F1F3F6")
        h.alignment = Alignment(horizontal="right" if x[1] in "nmp" else "left", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(j)].width = max(10, min(x[2] * 1.5, 60))
    letra = Font(name="Arial", size=10)
    for i, r in enumerate(regs, 6):
        for j, k in enumerate(c["campos"], 1):
            t, val = cs[j - 1][1], r[k]
            cel = ws.cell(i, j)
            cel.font = letra
            if t == "t":
                cel.value, cel.data_type = str(val or ""), "s"   # um texto começado por «=» nunca vira fórmula
            else:
                cel.value, cel.number_format = val, fmt[t]
    fim = get_column_letter(len(cs))
    if totais:
        ws["A4"] = " · ".join(f"{a}: {b}" for a, b in totais)
        ws["A4"].font = Font(name="Arial", size=10, bold=True)
    if rodape and regs:
        n = len(regs) + 6
        for j, k in enumerate(c["campos"], 1):
            cel = ws.cell(n, j, f"=SUM({get_column_letter(j)}6:{get_column_letter(j)}{n - 1})" if k in rodape else ("Total" if j == 1 else None))
            cel.font = Font(name="Arial", size=10, bold=True)
            if k in rodape:
                cel.number_format = fmt[cs[j - 1][1]]
    if regs:   # linha sim, linha não a cinza; por formatação condicional, para não se baralhar ao ordenar
        ws.conditional_formatting.add(f"A6:{fim}{len(regs) + 5}", FormulaRule(formula=["MOD(ROW(),2)=1"], fill=PatternFill("solid", bgColor="F3F5F7")))
    ws.freeze_panes, ws.auto_filter.ref = "A6", f"A5:{fim}{max(5, len(regs) + 5)}"
    ws.print_title_rows = "1:5"
    ws.page_setup.orientation = "landscape" if sum(x[2] for x in cs) > 95 else "portrait"
    ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 9, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.oddFooter.right.text = "&P / &N"
    f = io.BytesIO()
    wb.save(f)
    return f.getvalue()


# ── pontos de entrada ───────────────────────────────────────────────────────────────────────────────────────
@frappe.whitelist()
def opcoes(tipo: str):
    _guarda()
    _tipo(tipo)
    ms = _marcas()
    r = {"campos": [{"k": k, "r": v[0]} for k, v in _campos(tipo).items()], "omissao": OMISSAO[tipo],
         "marcas": [m.name for m in ms], "logos": [m.name for m in ms if m.image], "zonas": ZONAS, "modelos": modelos(tipo), "max_pdf": MAX_PDF,
         "ultima": _ultima(tipo)}
    if tipo == "artigos":
        r["armazens"] = [{"v": w.name, "r": w.warehouse_name} for w in frappe.get_all("Warehouse", filters={"disabled": 0, "is_group": 0, "name": ["in", frappe.get_all("Bin", pluck="warehouse", distinct=True) or [""]]},
                                                                                     fields=["name", "warehouse_name"], order_by="warehouse_name")]
        p = frappe.db.sql(f"select min(s.posting_date), max(s.posting_date) {ENTRADAS}")[0]
        r["entradas"] = [str(x) if x else "" for x in p]
    return r


@frappe.whitelist()
def previa(tipo: str, config: str = None):
    _guarda()
    _tipo(tipo)
    c = configurar(tipo, config)
    regs = linhas(tipo, c)
    cs = [(k, *CAMPOS[tipo][k]) for k in c["campos"]]
    return {"total": len(regs), "filtros": resumo_filtros(tipo, c), "colunas": [{"k": k, "r": r, "num": t in "nmp"} for k, r, t, _p in cs],
            "linhas": [[texto(x[k], t) for k, _r, t, _p in cs] for x in regs[:30]]}


@frappe.whitelist()
def gerar(tipo: str, config: str = None, formato: str = "pdf"):
    _guarda()
    _tipo(tipo)
    c = configurar(tipo, config)
    regs = linhas(tipo, c)
    if formato == "pdf" and len(regs) > MAX_PDF:
        frappe.throw(_("A listagem tem {0} registos e o PDF vai até {1}. Use o Excel ou aperte os filtros.").format(len(regs), MAX_PDF))
    frappe.local.response.filename = f"{tipo}-{now_datetime().strftime('%Y%m%d-%H%M')}.{'pdf' if formato == 'pdf' else 'xlsx'}"
    frappe.local.response.filecontent = _pdf(tipo, c, regs) if formato == "pdf" else _xlsx(tipo, c, regs)
    frappe.local.response.type = "download"


# ── modelos guardados ───────────────────────────────────────────────────────────────────────────────────────
def _chave(tipo, equipa):
    return f"orbit_listagens_{'eq_' if equipa else ''}{tipo}"


def _guardar(tipo, equipa, lst):
    (frappe.defaults.set_global_default if equipa else frappe.defaults.set_user_default)(_chave(tipo, equipa), json.dumps(lst[-40:]))


def modelos(tipo):
    return [{**m, "equipa": eq} for eq in (False, True) for m in _ler_v(_chave(tipo, eq), eq)]


def _ultima(tipo):
    """As últimas escolhas desta pessoa neste tipo de listagem, para o ecrã abrir como o deixou."""
    v = _ler_v(f"orbit_listagens_ultima_{tipo}")
    return configurar(tipo, v) if isinstance(v, dict) else None


@frappe.whitelist(methods=["POST"])
def lembrar(tipo: str, config: str):
    _guarda()
    _tipo(tipo)
    frappe.defaults.set_user_default(f"orbit_listagens_ultima_{tipo}", json.dumps(configurar(tipo, config)))


@frappe.whitelist()
def guardadas():
    """Todas as listagens guardadas que a pessoa pode ver, dos três tipos."""
    _guarda()
    out = []
    for tipo, dt in DT.items():
        if not frappe.has_permission(dt, "read"):
            continue
        for m in modelos(tipo):
            c = configurar(tipo, m.get("config"))
            out.append({"tipo": tipo, "nome": m["nome"], "equipa": m["equipa"], "config": c, "filtros": resumo_filtros(tipo, c),
                        "campos": ", ".join(CAMPOS[tipo][k][0] for k in c["campos"])})
    return sorted(out, key=lambda x: x["nome"].casefold())


@frappe.whitelist(methods=["POST"])
def modelo_gravar(tipo: str, nome: str, config: str, equipa: int = 0):
    _guarda()
    dt, eq, nome = _tipo(tipo), bool(cint(equipa)), (nome or "").strip()[:60]
    if not nome:
        frappe.throw(_("Dê um nome ao modelo."))
    if eq and not frappe.has_permission(dt, "write"):
        frappe.throw(_("Sem permissão para partilhar modelos com a equipa."), frappe.PermissionError)
    lst = [m for m in _ler_v(_chave(tipo, eq), eq) if m.get("nome") != nome]
    _guardar(tipo, eq, lst + [{"nome": nome, "config": configurar(tipo, config)}])
    return modelos(tipo)


@frappe.whitelist(methods=["POST"])
def modelo_apagar(tipo: str, nome: str, equipa: int = 0):
    _guarda()
    dt, eq = _tipo(tipo), bool(cint(equipa))
    if eq and not frappe.has_permission(dt, "write"):
        frappe.throw(_("Sem permissão."), frappe.PermissionError)
    _guardar(tipo, eq, [m for m in _ler_v(_chave(tipo, eq), eq) if m.get("nome") != nome])
    return modelos(tipo)
