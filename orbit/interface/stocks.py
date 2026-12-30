"""Stocks ao estilo do Moloni (L6 de docs/PLANO-ORBIT-UI-MOLONI.md, 26-12-2026).

- Controlo de stocks: artigos com Custo valorizado, Preço venda unit., Valor existências, Valor realizável e Stock;
  cada linha abre os «Movimentos — <artigo>» (lidos do livro de stock do ERPNext, com o stock acumulado de todos os
  armazéns, como o «GLOBAL» do Moloni) e «Adicionar movimento»; Resumo (valor de existências e valor realizável com
  «Atualizar valores»); «Movimentos em massa» (Inserção manual / Histórico de movimentos); Exportar.
- Notas de quebra, Entradas de inventário e Saídas de inventário: documentos próprios (Stock Entry com
  `orbit_tipo_doc`) com lista, pesquisa, Adicionar, rascunho, finalizar, anular e PDF.
- Contagens de existências: lista com filtragem (intervalo de datas, operador, estado, título) e exportação; a
  contagem nova parte do stock do armazém e, ao finalizar, acerta o stock (Stock Reconciliation).

Os movimentos são os do ERPNext: nada se duplica. O valor é sempre o do método de custeio do Orbit (FIFO na JF);
o valor realizável é a quantidade ao preço de venda (sem IVA).
"""
import unicodedata
import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime, nowdate

from orbit.interface.api import _guarda
from orbit.interface.tabelas import _csv, _esc, _pdf, _precos
from orbit.interface.listagens import _marcas_do_negocio

SE = "Stock Entry"
SR = "Stock Reconciliation"
# tipo → (nome do documento, tipo de movimento do ERPNext, título da lista)
TIPOS = {
    "quebra": ("Nota de quebra", "Material Issue", "Notas de quebra"),
    "entrada": ("Entrada de inventário", "Material Receipt", "Entradas de inventário"),
    "saida": ("Saída de inventário", "Material Issue", "Saídas de inventário"),
    "movimento": ("Movimento manual", None, "Histórico de movimentos"),
}
ESTADOS = {0: "Rascunho", 1: "Fechado", 2: "Anulado"}
LINHA_DOC = {"Delivery Note": ("Delivery Note Item", "rate"), "Sales Invoice": ("Sales Invoice Item", "rate"),
             "Purchase Receipt": ("Purchase Receipt Item", "rate"), "Purchase Invoice": ("Purchase Invoice Item", "rate"),
             "Stock Entry": ("Stock Entry Detail", "basic_rate"), "Stock Reconciliation": ("Stock Reconciliation Item", "valuation_rate")}
ROTULO_DOC = {"Delivery Note": "Guia", "Sales Invoice": "Fatura", "Purchase Receipt": "Receção",
              "Purchase Invoice": "Fatura de fornecedor", "Stock Reconciliation": "Contagem de existências"}
PARTE_DOC = {"Delivery Note": "customer_name", "Sales Invoice": "customer_name", "Purchase Receipt": "supplier_name",
             "Purchase Invoice": "supplier_name"}

CAMPOS = {
    SE: [{"fieldname": "orbit_tipo_doc", "label": "Tipo de documento (Orbit)", "fieldtype": "Select",
          "options": "\nMovimento manual\nNota de quebra\nEntrada de inventário\nSaída de inventário",
          "insert_after": "stock_entry_type", "in_standard_filter": 1},
         {"fieldname": "orbit_motivo", "label": "Motivo", "fieldtype": "Small Text", "insert_after": "orbit_tipo_doc",
          "depends_on": "eval:doc.orbit_tipo_doc=='Nota de quebra'"}],
    SR: [{"fieldname": "orbit_titulo", "label": "Título da contagem", "fieldtype": "Data", "insert_after": "purpose",
          "in_standard_filter": 1}],
}


def garantir():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    if not frappe.db.exists("DocType", SE):
        return
    create_custom_fields(CAMPOS, ignore_validate=True, update=True)


# ── utilidades ──────────────────────────────────────────────────────────────────────────────────────────────
def _ler(dt):
    _guarda()
    if not frappe.has_permission(dt, "read"):
        frappe.throw(_("Sem acesso."), frappe.PermissionError)


def _armazens():
    """Armazéns onde se pode mexer, os próprios primeiro (os «(fornecedor)» são o stock dos fornecedores)."""
    ws = frappe.get_all("Warehouse", filters={"is_group": 0, "disabled": 0}, fields=["name", "warehouse_name", "company"])
    ws.sort(key=lambda w: ("(fornecedor)" in w.name, w.company or "", w.name))
    return ws


def _armazem_omissao():
    # o armazém próprio com mais artigos em stock (o ERPNext 16 já não tem armazém por omissão nas definições)
    r = frappe.db.sql("""select b.warehouse from tabBin b join tabWarehouse w on w.name = b.warehouse
        where w.disabled = 0 and w.is_group = 0 and b.warehouse not like '%%(fornecedor)%%' and b.actual_qty > 0
        group by b.warehouse order by count(*) desc limit 1""")
    if r:
        return r[0][0]
    empresa = frappe.defaults.get_user_default("Company")
    for x in _armazens():
        if "(fornecedor)" not in x.name and (not empresa or x.company == empresa):
            return x.name
    return (_armazens() or [{}])[0].get("name")


def _custo(item, warehouse=None):
    """Custo de valorização do artigo: o do armazém, senão o de qualquer armazém, senão o último de compra."""
    if warehouse:
        v = frappe.db.get_value("Bin", {"item_code": item, "warehouse": warehouse}, "valuation_rate")
        if flt(v):
            return flt(v)
    v = frappe.db.sql("select max(valuation_rate) from tabBin where item_code=%s", item)
    if v and flt(v[0][0]):
        return flt(v[0][0])
    return flt(frappe.db.get_value("Item", item, "valuation_rate")) or flt(frappe.db.get_value("Item", item, "last_purchase_rate"))


def _eans(nomes):
    if not nomes:
        return {}
    out = {}
    for r in frappe.db.sql("select parent, barcode from `tabItem Barcode` where parent in %s order by idx", (tuple(nomes),)):
        out.setdefault(r[0], r[1])
    return out


def _nomes_utilizadores(us):
    us = [u for u in set(us) if u]
    if not us:
        return {}
    return {u.name: u.full_name or u.name for u in frappe.get_all("User", filters={"name": ["in", us]}, fields=["name", "full_name"])}


# ── Controlo de stocks ──────────────────────────────────────────────────────────────────────────────────────
FILTROS = {"todos": "Todos os artigos", "com_stock": "Com stock", "sem_stock": "Sem stock",
           "negativo": "Stock negativo", "com_mov": "Com movimentos"}
ORDENS = {"item_name": "i.item_name", "-item_name": "i.item_name desc", "stock": "qty", "-stock": "qty desc",
          "valor": "valor", "-valor": "valor desc", "referencia": "i.name", "-referencia": "i.name desc"}


def _controlo_sql(q, filtro, grupo, armazem, marca=None):
    cond, vals = ["i.is_stock_item = 1", "i.disabled = 0", "i.has_variants = 0"], {}
    junta_bin = "left join tabBin b on b.item_code = i.name"
    if armazem:
        junta_bin += " and b.warehouse = %(armazem)s"
        vals["armazem"] = armazem
    if q:
        cond.append("""(i.name like %(q)s or i.item_name like %(q)s or exists (select 1 from `tabItem Barcode` ib
            where ib.parent = i.name and ib.barcode like %(q)s))""")
        vals["q"] = f"%{q}%"
    if grupo:
        lr = frappe.db.get_value("Item Group", grupo, ["lft", "rgt"])
        if lr:
            cond.append("i.item_group in (select name from `tabItem Group` where lft >= %(lft)s and rgt <= %(rgt)s)")
            vals.update(lft=lr[0], rgt=lr[1])
    if marca:
        cond.append("i.brand = %(marca)s")
        vals["marca"] = marca
    # 30-12-2026: com um armazém escolhido só entram os artigos que lá passaram (antes vinham todos, com stock 0)
    having = {"todos": "nb > 0" if armazem else None, "com_stock": "qty > 0", "sem_stock": "qty = 0", "negativo": "qty < 0", "com_mov": "nb > 0"}.get(filtro)
    sql = f"""select i.name, i.item_name, i.item_group, i.stock_uom, i.image, coalesce(sum(b.actual_qty), 0) qty,
        coalesce(sum(b.stock_value), 0) valor, max(b.valuation_rate) vr, count(b.name) nb
        from tabItem i {junta_bin} where {' and '.join(cond)} group by i.name"""
    if having:
        sql += f" having {having}"
    return sql, vals


@frappe.whitelist()
def controlo(q: str = None, filtro: str = "todos", grupo: str = None, armazem: str = None, pagina: int = 1,
             por_pagina: int = 30, ordem: str = "referencia", marca: str = None):
    _ler("Item")
    sql, vals = _controlo_sql(q, filtro, grupo, armazem, marca)
    total = frappe.db.sql(f"select count(*) from ({sql}) t", vals)[0][0]
    por = max(10, min(cint(por_pagina) or 30, 200))
    pag = max(1, cint(pagina))
    linhas = frappe.db.sql(f"{sql} order by {ORDENS.get(ordem, 'i.name')}, i.name limit {por} offset {(pag - 1) * por}",
                           vals, as_dict=True)
    nomes = [l.name for l in linhas]
    precos, eans = _precos(nomes), _eans(nomes)
    out = []
    for l in linhas:
        qty, valor = flt(l.qty), flt(l.valor, 2)
        preco = (precos.get(l.name) or (0.0, ""))[0]
        out.append({"name": l.name, "designacao": l.item_name, "referencia": l.name, "categoria": l.item_group,
                    "ean": eans.get(l.name, ""), "imagem": l.image or "", "unidade": l.stock_uom or "",
                    "custo": flt(valor / qty, 4) if qty else flt(l.vr, 4), "preco": preco, "valor": valor,
                    "realizavel": flt(qty * preco, 2) if qty > 0 else 0.0, "stock": qty})
    return {"linhas": out, "total": total, "pagina": pag, "por_pagina": por, "filtros": FILTROS,
            "marcas": [m for m in _marcas_do_negocio() if m],
            "armazens": [{"v": w.name, "r": w.warehouse_name} for w in _armazens()]}


def _resumo_calcular(marca=None, armazem=None):
    cond, v = "1=1", {"m": marca, "a": armazem}
    if marca:
        cond += " and item_code in (select name from tabItem where brand = %(m)s)"
    if armazem:
        cond += " and warehouse = %(a)s"
    valor = flt(frappe.db.sql(f"select sum(stock_value) from tabBin where {cond}", v)[0][0], 2)
    linhas = frappe.db.sql(f"select item_code, sum(actual_qty) q from tabBin where {cond} group by item_code having q > 0", v)
    realizavel = 0.0
    for i in range(0, len(linhas), 500):
        bloco = linhas[i:i + 500]
        precos = _precos([x[0] for x in bloco])
        realizavel += sum(flt(x[1]) * (precos.get(x[0]) or (0.0, ""))[0] for x in bloco)
    r = {"valor": valor, "realizavel": flt(realizavel, 2), "quando": str(now_datetime())[:19]}
    if not (marca or armazem):
        frappe.cache().set_value("orbit:stocks:resumo", r, expires_in_sec=86400)
    return r


@frappe.whitelist()
def resumo(atualizar: int = 0, marca: str = None, armazem: str = None):
    """O valor das existências, do todo ou só da marca e do armazém escolhidos."""
    _ler("Bin")
    if marca or armazem:
        return _resumo_calcular(marca, armazem)
    r = None if cint(atualizar) else frappe.cache().get_value("orbit:stocks:resumo")
    return r or _resumo_calcular()


def _todos_movimentos(item):
    r = frappe.db.sql("""select name, posting_date, posting_time, voucher_type, voucher_no, voucher_detail_no, warehouse,
        actual_qty, valuation_rate, stock_value_difference, owner, modified, creation
        from `tabStock Ledger Entry` where item_code = %s and is_cancelled = 0
        order by posting_date, posting_time, creation""", item, as_dict=True)
    acum = 0.0
    for x in r:
        acum = flt(acum + flt(x.actual_qty), 6)
        x.acumulado = acum
    return r


def _detalhe_movimentos(linhas):
    """Tipo (com o n.º do programa certificado e a parte), observações e valor unitário do documento."""
    from orbit.interface.lista_docs import _numeros
    por_tipo = {}
    for x in linhas:
        por_tipo.setdefault(x.voucher_type, set()).add(x.voucher_no)
    info, nums, precos = {}, {}, {}
    for vt, vns in por_tipo.items():
        vns = list(vns)
        campos = ["name"]
        meta = frappe.get_meta(vt)
        for c in ("remarks", "orbit_tipo_doc", "stock_entry_type", "is_return", "orbit_titulo"):
            if meta.has_field(c):
                campos.append(c)
        if PARTE_DOC.get(vt):
            campos.append(PARTE_DOC[vt])
        for d in frappe.get_all(vt, filters={"name": ["in", vns]}, fields=campos):
            info[(vt, d.name)] = d
        try:
            nums.update({(vt, k): v[0] for k, v in (_numeros(vt, vns) or {}).items() if v and v[0]})
        except Exception:
            pass
        lin = LINHA_DOC.get(vt)
        if lin:
            dets = [x.voucher_detail_no for x in linhas if x.voucher_type == vt and x.voucher_detail_no]
            if dets:
                for d in frappe.get_all(lin[0], filters={"name": ["in", dets]}, fields=["name", lin[1] + " as p"]):
                    precos[d.name] = flt(d.p)
    utilizadores = _nomes_utilizadores([x.owner for x in linhas])
    out = []
    for x in linhas:
        d = info.get((x.voucher_type, x.voucher_no)) or frappe._dict()
        if x.voucher_type == SE:
            tipo = d.get("orbit_tipo_doc") or ("Entrada de stock" if flt(x.actual_qty) > 0 else "Saída de stock")
        elif x.voucher_type == SR:
            tipo = "Contagem de existências" + (f" — {d.orbit_titulo}" if d.get("orbit_titulo") else "")
        else:
            tipo = ROTULO_DOC.get(x.voucher_type, _(x.voucher_type))
            if cint(d.get("is_return")):
                tipo = "Nota de crédito" if x.voucher_type == "Sales Invoice" else "Devolução"
        unit = precos.get(x.voucher_detail_no, flt(x.valuation_rate))
        qty = flt(x.actual_qty)
        out.append({"data": f"{x.posting_date} {str(x.posting_time)[:5]}", "tipo": tipo, "doctype": x.voucher_type,
                    "name": x.voucher_no, "numero": nums.get((x.voucher_type, x.voucher_no)) or x.voucher_no,
                    "parte": d.get(PARTE_DOC.get(x.voucher_type) or "-") or "",
                    "ordem": "Entrada" if qty > 0 else "Saída", "armazem": x.warehouse,
                    "obs": (d.get("remarks") or "")[:140] if x.voucher_type in (SE, SR) else "",
                    "utilizador": utilizadores.get(x.owner, x.owner), "alterado": str(x.modified)[:16],
                    "custo": flt(x.valuation_rate, 4), "unit": flt(unit, 4), "qtd": qty,
                    "total": flt(abs(qty) * unit, 2), "acumulado": flt(x.acumulado)})
    return out


@frappe.whitelist()
def movimentos(item: str, pagina: int = 1, por_pagina: int = 10):
    _ler("Stock Ledger Entry")
    todos = _todos_movimentos(item)[::-1]   # o mais recente primeiro, como no Moloni
    por = max(5, min(cint(por_pagina) or 10, 200))
    pag = max(1, cint(pagina))
    fatia = todos[(pag - 1) * por: pag * por]
    return {"linhas": _detalhe_movimentos(fatia), "total": len(todos), "pagina": pag, "por_pagina": por,
            "designacao": frappe.db.get_value("Item", item, "item_name"), "unidade": frappe.db.get_value("Item", item, "stock_uom")}


@frappe.whitelist()
def movimentos_exportar(item: str, formato: str = "csv"):
    _ler("Stock Ledger Entry")
    linhas = _detalhe_movimentos(_todos_movimentos(item)[::-1])
    nome = frappe.db.get_value("Item", item, "item_name") or item
    cab = ["Data", "Tipo", "N.º", "Ordem", "Armazém", "Observações", "Utilizador", "Valor custo", "Valor unit.", "Qtd.",
           "Valor total", "Stock acumulado"]
    fila = lambda l: [l["data"], l["tipo"] + (f" — {l['parte']}" if l["parte"] else ""), l["numero"], l["ordem"],
                      l["armazem"], l["obs"], l["utilizador"], l["custo"], l["unit"], l["qtd"], l["total"], l["acumulado"]]
    if formato == "pdf":
        corpo = "<table><tr>" + "".join(f"<th{' class=n' if i > 6 else ''}>{_esc(c)}</th>" for i, c in enumerate(cab)) + "</tr>"
        for l in linhas:
            corpo += "<tr>" + "".join(f"<td{' class=n' if i > 6 else ''}>{_esc(v)}</td>" for i, v in enumerate(fila(l))) + "</tr>"
        return _pdf(f"Movimentos — {nome}", corpo + "</table>", f"movimentos-{item}")
    return _csv(cab, [fila(l) for l in linhas], f"movimentos-{item}")


# 30-12-2026 (Vítor): colunas à escolha e resumo no PDF. chave: (rótulo, tipo, peso) — o molde das Listagens
CONTROLO_CAMPOS = {
    "referencia": ("Referência", "t", 11), "designacao": ("Designação", "t", 36), "categoria": ("Categoria", "t", 16),
    "ean": ("Código EAN", "t", 13), "stock": ("Stock", "n", 8), "unidade": ("Unidade", "t", 8),
    "custo": ("Preço de custo", "m", 11), "valor": ("Valor existências", "m", 12),
    "preco": ("Preço de venda", "m", 11), "realizavel": ("Valor realizável", "m", 12)}


@frappe.whitelist()
def controlo_exportar(formato: str = "csv", q: str = None, filtro: str = "todos", grupo: str = None, armazem: str = None,
                      marca: str = None, colunas: str = None, resumo: int = 1, ordem: str = "referencia"):
    """`ordem`: qualquer campo de CONTROLO_CAMPOS, com «-» à frente para decrescente. Por defeito, a referência."""
    from orbit.interface import listagens as LI
    _ler("Item")
    pedidas = [k for k in (colunas or "").split(",") if k]
    campos = [k for k in CONTROLO_CAMPOS if k in pedidas] or list(CONTROLO_CAMPOS)
    sql, vals = _controlo_sql(q, filtro, grupo, armazem, marca)
    linhas = frappe.db.sql(f"{sql} order by i.name limit 20000", vals, as_dict=True)
    if formato == "pdf" and len(linhas) > LI.MAX_PDF:
        frappe.throw(_("A listagem tem {0} artigos e o PDF vai até {1}. Use o Excel ou aperte os filtros.").format(len(linhas), LI.MAX_PDF))
    precos, eans = {}, {}
    for i in range(0, len(linhas), 500):
        nomes = [l.name for l in linhas[i:i + 500]]
        precos.update(_precos(nomes)); eans.update(_eans(nomes))
    regs = []
    for l in linhas:
        qty, valor = flt(l.qty), flt(l.valor, 2)
        p = (precos.get(l.name) or (0.0, ""))[0]
        regs.append({"referencia": l.name, "designacao": l.item_name, "categoria": l.item_group, "ean": eans.get(l.name, ""),
                     "stock": qty, "unidade": "Un" if (l.stock_uom or "").lower() in ("nos", "unit", "unidade", "un") else l.stock_uom,
                     "custo": flt(valor / qty, 4) if qty else flt(l.vr, 4), "valor": valor,
                     "preco": p, "realizavel": flt(qty * p, 2) if qty > 0 else 0.0})
    chave, desce = (ordem or "").lstrip("-"), (ordem or "").startswith("-")
    chave = chave if chave in CONTROLO_CAMPOS else "referencia"
    if CONTROLO_CAMPOS[chave][1] == "t":
        # sem distinguir maiúsculas nem acentos; os vazios ficam sempre no fim
        limpo = lambda r: "".join(c for c in unicodedata.normalize("NFD", str(r[chave] or "")) if unicodedata.category(c) != "Mn").casefold().strip()
        regs = sorted((r for r in regs if limpo(r)), key=limpo, reverse=desce) + [r for r in regs if not limpo(r)]
    else:
        regs.sort(key=lambda r: flt(r[chave]), reverse=desce)
    if formato not in ("pdf", "xlsx"):
        return _csv([CONTROLO_CAMPOS[k][0] for k in campos], [[r[k] for k in campos] for r in regs], "controlo-stocks")
    soma = {k: sum(flt(r[k]) for r in regs) for k in ("stock", "valor", "realizavel")}
    totais = None
    if cint(resumo):
        # só o que diz respeito às colunas escolhidas: uma listagem ao custo não mostra valores de venda, nem o contrário
        totais = [("Artigos", LI.texto(len(regs), "n")), ("Unidades em stock", LI.texto(soma["stock"], "n"))]
        if {"custo", "valor"} & set(campos):
            totais.append(("Valor das existências (ao custo)", LI.texto(soma["valor"], "m")))
        if {"preco", "realizavel"} & set(campos):
            totais.append(("Valor realizável (à venda, sem IVA)", LI.texto(soma["realizavel"], "m")))
    sub = " · ".join(x for x in (f"Marca: {marca}" if marca else "",
                                 "Armazém: " + (frappe.db.get_value("Warehouse", armazem, "warehouse_name") or armazem) if armazem else "Todos os armazéns",
                                 f"Categoria: {grupo}" if grupo else "", FILTROS.get(filtro, "") if filtro != "todos" else "",
                                 f"Pesquisa: «{q}»" if q else "",
                                 f"Ordenado por: {CONTROLO_CAMPOS[chave][0].lower()}{' (decrescente)' if desce else ''}") if x)
    c = {"campos": campos, "logo": marca or frappe.defaults.get_global_default("company") or "", "titulo": "Controlo de stocks", "orientacao": "auto"}
    rodape = {k: soma[k] for k in soma if k in campos}
    frappe.local.response.filename = f"controlo-stocks-{now_datetime().strftime('%Y%m%d-%H%M')}.{formato}"
    frappe.local.response.filecontent = (LI._pdf if formato == "pdf" else LI._xlsx)("artigos", c, regs, CONTROLO_CAMPOS, sub, totais, rodape)
    frappe.local.response.type = "download"


@frappe.whitelist()
def artigo_linha(item: str, armazem: str = None):
    """Os dados para uma linha de documento de stock: designação, unidade, custo e stock no armazém."""
    _ler("Item")
    i = frappe.db.get_value("Item", item, ["item_name", "stock_uom", "is_stock_item", "has_serial_no"], as_dict=True)
    if not i:
        frappe.throw(_("Artigo não encontrado."))
    stock = flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": armazem}, "actual_qty")) if armazem else \
        flt(frappe.db.sql("select sum(actual_qty) from tabBin where item_code=%s", item)[0][0])
    disp = frappe.get_all("Serial No", filters={"item_code": item, "warehouse": armazem, "status": "Active"},
                          pluck="name", order_by="name", limit=1000) if i.has_serial_no and armazem else []
    return {"item": item, "designacao": i.item_name, "unidade": i.stock_uom, "custo": _custo(item, armazem),
            "stock": stock, "de_stock": cint(i.is_stock_item), "serie": cint(i.has_serial_no), "series_disp": disp}


def _series_linha(l):
    """Os números de série de uma linha: os do conjunto de série/lote (depois de fechado) ou os escritos na linha."""
    if l.get("serial_and_batch_bundle"):
        return frappe.get_all("Serial and Batch Entry", filters={"parent": l.serial_and_batch_bundle}, pluck="serial_no",
                              order_by="idx")
    return [x.strip() for x in (l.get("serial_no") or "").split("\n") if x.strip()]


def _series(v):
    if isinstance(v, str):
        v = v.replace(",", "\n").split("\n")
    return [x.strip() for x in (v or []) if x and x.strip()]


@frappe.whitelist()
def procurar_artigos(q: str = "", limite: int = 20):
    _ler("Item")
    cond, vals = "is_stock_item = 1 and disabled = 0 and has_variants = 0", {"q": f"%{q or ''}%"}
    r = frappe.db.sql(f"""select name, item_name, stock_uom from tabItem where {cond} and (name like %(q)s or item_name like %(q)s
        or name in (select parent from `tabItem Barcode` where barcode like %(q)s)) order by item_name limit {max(5, min(cint(limite) or 20, 50))}""",
                      vals, as_dict=True)
    return [{"v": x.name, "r": x.item_name, "d": x.stock_uom} for x in r]


# ── documentos de stock: notas de quebra, entradas e saídas de inventário, movimentos manuais ────────────────
def _tipo(tipo):
    if tipo not in TIPOS:
        frappe.throw(_("Tipo de documento desconhecido."))
    return TIPOS[tipo]


def _filtro_tipo(tipo):
    nome = TIPOS[tipo][0]
    if tipo == "movimento":
        return [["orbit_tipo_doc", "not in", ["Nota de quebra", "Entrada de inventário", "Saída de inventário"]],
                ["stock_entry_type", "in", ["Material Receipt", "Material Issue"]]]
    return [["orbit_tipo_doc", "=", nome]]


@frappe.whitelist()
def docs(tipo: str, q: str = None, inicio: str = None, fim: str = None, estados: str = None, pagina: int = 1,
         por_pagina: int = 40):
    _ler(SE)
    _tipo(tipo)
    filtros = _filtro_tipo(tipo)
    if inicio:
        filtros.append(["posting_date", ">=", getdate(inicio)])
    if fim:
        filtros.append(["posting_date", "<=", getdate(fim)])
    est = [cint(e) for e in (json.loads(estados) if estados else []) if str(e) != ""]
    if est:
        filtros.append(["docstatus", "in", est])
    ou = None
    if q:
        ou = [["name", "like", f"%{q}%"], ["remarks", "like", f"%{q}%"], ["orbit_motivo", "like", f"%{q}%"]]
        itens = frappe.db.sql("""select distinct parent from `tabStock Entry Detail` where item_code like %s or item_name like %s
            limit 500""", (f"%{q}%", f"%{q}%"))
        if itens:
            ou.append(["name", "in", [x[0] for x in itens]])
    por = max(10, min(cint(por_pagina) or 40, 200))
    pag = max(1, cint(pagina))
    campos = ["name", "posting_date", "stock_entry_type", "remarks", "orbit_motivo", "docstatus", "owner",
              "total_incoming_value", "total_outgoing_value", "from_warehouse", "to_warehouse", "orbit_do_programa"]
    total = len(frappe.get_list(SE, filters=filtros, or_filters=ou, pluck="name", limit_page_length=0))
    r = frappe.get_list(SE, filters=filtros, or_filters=ou, fields=campos, order_by="posting_date desc, creation desc",
                        limit_start=(pag - 1) * por, limit_page_length=por)
    nomes = [x.name for x in r]
    linhas = {}
    if nomes:
        for d in frappe.db.sql("""select parent, count(*) n, max(coalesce(s_warehouse, t_warehouse)) w, sum(amount) v
            from `tabStock Entry Detail` where parent in %s group by parent""", (tuple(nomes),), as_dict=True):
            linhas[d.parent] = d
    us = _nomes_utilizadores([x.owner for x in r])
    out = []
    for x in r:
        l = linhas.get(x.name) or frappe._dict()
        entrada = x.stock_entry_type == "Material Receipt"
        out.append({"name": x.name, "data": str(x.posting_date), "ordem": "Entrada" if entrada else "Saída",
                    "armazem": (x.to_warehouse if entrada else x.from_warehouse) or l.w or "", "artigos": cint(l.n),
                    "obs": (x.orbit_motivo or x.remarks or "")[:160], "total": flt(l.v, 2),
                    "estado": ESTADOS.get(x.docstatus), "docstatus": x.docstatus, "utilizador": us.get(x.owner, x.owner),
                    "do_programa": cint(x.orbit_do_programa)})
    return {"linhas": out, "total": total, "pagina": pag, "por_pagina": por, "titulo": TIPOS[tipo][2], "nome": TIPOS[tipo][0]}


@frappe.whitelist()
def doc(tipo: str, name: str = None):
    _ler(SE)
    nome_doc, se_tipo, titulo = _tipo(tipo)
    base = {"tipo": tipo, "nome_doc": nome_doc, "titulo": titulo, "armazens": [{"v": w.name, "r": w.warehouse_name} for w in _armazens()]}
    if not name:
        return dict(base, name=None, data=nowdate(), armazem=_armazem_omissao(), ordem="Saída" if se_tipo == "Material Issue" else "Entrada",
                    obs="", motivo="", linhas=[], docstatus=0, pode_escrever=frappe.has_permission(SE, "create"))
    d = frappe.get_doc(SE, name)
    d.check_permission("read")
    entrada = d.stock_entry_type == "Material Receipt"
    us = _nomes_utilizadores([d.owner, d.modified_by])
    return dict(base, name=d.name, data=str(d.posting_date), ordem="Entrada" if entrada else "Saída",
                armazem=(d.to_warehouse if entrada else d.from_warehouse) or ((d.items[0].t_warehouse if entrada else d.items[0].s_warehouse) if d.items else ""),
                obs=d.remarks or "", motivo=d.get("orbit_motivo") or "", docstatus=d.docstatus, estado=ESTADOS.get(d.docstatus),
                do_programa=cint(d.get("orbit_do_programa")), criado=f"{us.get(d.owner, d.owner)} · {str(d.creation)[:16]}",
                alterado=f"{us.get(d.modified_by, d.modified_by)} · {str(d.modified)[:16]}",
                pode_escrever=d.docstatus == 0 and frappe.has_permission(SE, "write", d.name),
                pode_anular=d.docstatus == 1 and frappe.has_permission(SE, "cancel", d.name),
                linhas=[{"item": l.item_code, "designacao": l.item_name, "unidade": l.stock_uom or l.uom, "qtd": flt(l.qty),
                         "custo": flt(l.basic_rate, 4), "total": flt(l.amount or l.basic_amount, 2),
                         "serie": cint(frappe.db.get_value("Item", l.item_code, "has_serial_no")), "series": _series_linha(l),
                         "armazem": (l.t_warehouse if entrada else l.s_warehouse)} for l in d.items])


@frappe.whitelist(methods=["POST"])
def gravar_doc(tipo: str, dados: str, finalizar: int = 0):
    _guarda()
    nome_doc, se_tipo, _t = _tipo(tipo)
    d = json.loads(dados) if isinstance(dados, str) else dados
    ordem = d.get("ordem") or ("Saída" if se_tipo == "Material Issue" else "Entrada")
    if tipo != "movimento":
        ordem = "Saída" if se_tipo == "Material Issue" else "Entrada"
    entrada = ordem == "Entrada"
    armazem = d.get("armazem") or _armazem_omissao()
    if not armazem or not frappe.db.exists("Warehouse", armazem):
        frappe.throw(_("Escolha o armazém."))
    linhas = [l for l in (d.get("linhas") or []) if l.get("item")]
    if not linhas:
        frappe.throw(_("Acrescente pelo menos um artigo."))
    if tipo == "quebra" and not (d.get("motivo") or "").strip():
        frappe.throw(_("Indique o motivo da quebra."))
    empresa = frappe.db.get_value("Warehouse", armazem, "company")
    if d.get("name"):
        doc_ = frappe.get_doc(SE, d["name"])
        if doc_.docstatus != 0:
            frappe.throw(_("Este documento já está fechado."))
        doc_.set("items", [])
    else:
        doc_ = frappe.new_doc(SE)
    doc_.update({"company": empresa, "stock_entry_type": "Material Receipt" if entrada else "Material Issue",
                 "purpose": "Material Receipt" if entrada else "Material Issue", "orbit_tipo_doc": nome_doc,
                 "posting_date": getdate(d.get("data") or nowdate()), "set_posting_time": 1,
                 "remarks": (d.get("obs") or "").strip(), "orbit_motivo": (d.get("motivo") or "").strip() if tipo == "quebra" else None,
                 "to_warehouse": armazem if entrada else None, "from_warehouse": None if entrada else armazem})
    for l in linhas:
        qtd = flt(l.get("qtd"))
        if qtd <= 0:
            frappe.throw(_("A quantidade de {0} tem de ser maior que zero.").format(l["item"]))
        w = l.get("armazem") or armazem
        custo = flt(l.get("custo")) if l.get("custo") not in (None, "") else _custo(l["item"], w)
        linha = {"item_code": l["item"], "qty": qtd, "uom": frappe.db.get_value("Item", l["item"], "stock_uom"),
                 "conversion_factor": 1, "t_warehouse": w if entrada else None, "s_warehouse": None if entrada else w}
        if cint(frappe.db.get_value("Item", l["item"], "has_serial_no")):
            series = _series(l.get("series"))
            if len(series) != qtd or len(set(series)) != len(series):
                frappe.throw(_("{0} tem número de série: indique {1} número(s) de série diferentes (tem {2}).").format(
                    l["item"], int(qtd), len(set(series))))
            for sn in series:
                est = frappe.db.get_value("Serial No", sn, ["item_code", "warehouse", "status"], as_dict=True)
                if entrada and est and est.status == "Active" and est.warehouse:
                    frappe.throw(_("O número de série {0} já está em stock no armazém {1}.").format(sn, est.warehouse))
                if not entrada and (not est or est.item_code != l["item"] or est.warehouse != w):
                    frappe.throw(_("O número de série {0} não está em stock de {1} no armazém {2}.").format(sn, l["item"], w))
            linha.update({"use_serial_batch_fields": 1, "serial_no": "\n".join(series)})
        if entrada:
            linha.update({"basic_rate": custo, "set_basic_rate_manually": 1, "allow_zero_valuation_rate": 0 if custo else 1})
        doc_.append("items", linha)
    doc_.save()
    if cint(finalizar):
        doc_.submit()
    return {"name": doc_.name, "docstatus": doc_.docstatus}


@frappe.whitelist(methods=["POST"])
def anular_doc(name: str):
    _guarda()
    d = frappe.get_doc(SE, name)
    if d.docstatus != 1:
        frappe.throw(_("Só se anula um documento fechado."))
    d.cancel()
    return {"name": d.name, "docstatus": d.docstatus}


@frappe.whitelist(methods=["POST"])
def eliminar_docs(nomes: str, doctype: str = SE):
    _guarda()
    if doctype not in (SE, SR):
        frappe.throw(_("Não permitido."))
    feitos, ficaram = [], []
    for n in json.loads(nomes):
        if frappe.db.get_value(doctype, n, "docstatus") == 0:
            frappe.delete_doc(doctype, n)
            feitos.append(n)
        else:
            ficaram.append(n)
    return {"eliminados": feitos, "ficaram": ficaram}


@frappe.whitelist()
def doc_pdf(name: str):
    _ler(SE)
    d = frappe.get_doc(SE, name)
    d.check_permission("read")
    entrada = d.stock_entry_type == "Material Receipt"
    nome_doc = d.get("orbit_tipo_doc") or ("Entrada de stock" if entrada else "Saída de stock")
    cab = f"""<table class="ficha"><tr><td>Documento</td><td>{_esc(nome_doc)} {_esc(d.name)}</td></tr>
        <tr><td>Data</td><td>{getdate(d.posting_date).strftime('%d-%m-%Y')}</td></tr>
        <tr><td>Estado</td><td>{ESTADOS.get(d.docstatus)}</td></tr>
        {f'<tr><td>Motivo</td><td>{_esc(d.orbit_motivo)}</td></tr>' if d.get('orbit_motivo') else ''}
        {f'<tr><td>Observações</td><td>{_esc(d.remarks)}</td></tr>' if d.remarks else ''}</table>"""
    corpo = cab + "<h2>Artigos</h2><table><tr><th>Referência</th><th>Designação</th><th>Armazém</th><th class=n>Qtd.</th><th class=n>Custo unit.</th><th class=n>Total</th></tr>"
    total = 0.0
    for l in d.items:
        v = flt(l.amount or l.basic_amount, 2)
        total += v
        sn = _series_linha(l)
        corpo += (f"<tr><td>{_esc(l.item_code)}</td><td>{_esc(l.item_name)}"
                  f"{'<br><small>N.º de série: ' + _esc(', '.join(sn)) + '</small>' if sn else ''}</td>"
                  f"<td>{_esc(l.t_warehouse if entrada else l.s_warehouse)}</td>"
                  f"<td class=n>{flt(l.qty):g} {_esc(l.stock_uom)}</td><td class=n>{flt(l.basic_rate, 2):.2f} €</td><td class=n>{v:.2f} €</td></tr>")
    corpo += f"<tr><td colspan=5 class=n><b>Total ao custo</b></td><td class=n><b>{total:.2f} €</b></td></tr></table>"
    return _pdf(f"{nome_doc} {d.name}", corpo, d.name)


# ── Contagens de existências ────────────────────────────────────────────────────────────────────────────────
def _contagens_filtros(inicio, fim, operadores, estados, titulos):
    f = [["purpose", "=", "Stock Reconciliation"]]
    if inicio:
        f.append(["posting_date", ">=", getdate(inicio)])
    if fim:
        f.append(["posting_date", "<=", getdate(fim)])
    for campo, v in (("owner", operadores), ("docstatus", estados), ("orbit_titulo", titulos)):
        v = json.loads(v) if isinstance(v, str) and v else (v or [])
        if v:
            f.append([campo, "in", [cint(x) for x in v] if campo == "docstatus" else v])
    return f


def _contagens_linhas(r):
    nomes = [x.name for x in r]
    det = {}
    if nomes:
        for d in frappe.db.sql("""select parent, count(*) n, group_concat(distinct warehouse separator ', ') w,
            sum(quantity_difference) dq, sum(amount_difference) dv from `tabStock Reconciliation Item` where parent in %s
            group by parent""", (tuple(nomes),), as_dict=True):
            det[d.parent] = d
    us = _nomes_utilizadores([x.owner for x in r])
    out = []
    for x in r:
        d = det.get(x.name) or frappe._dict()
        out.append({"name": x.name, "titulo": x.orbit_titulo or "", "data": str(x.posting_date), "operador": us.get(x.owner, x.owner),
                    "estado": ESTADOS.get(x.docstatus), "docstatus": x.docstatus, "armazens": d.w or "", "artigos": cint(d.n),
                    "dif_qtd": flt(d.dq), "dif_valor": flt(d.dv, 2)})
    return out


@frappe.whitelist()
def contagens(inicio: str = None, fim: str = None, operadores: str = None, estados: str = None, titulos: str = None,
              pagina: int = 1, por_pagina: int = 40):
    _ler(SR)
    f = _contagens_filtros(inicio, fim, operadores, estados, titulos)
    por = max(10, min(cint(por_pagina) or 40, 200))
    pag = max(1, cint(pagina))
    total = len(frappe.get_list(SR, filters=f, pluck="name", limit_page_length=0))
    r = frappe.get_list(SR, filters=f, fields=["name", "posting_date", "owner", "docstatus", "orbit_titulo"],
                        order_by="posting_date desc, creation desc", limit_start=(pag - 1) * por, limit_page_length=por)
    todos = frappe.get_list(SR, filters={"purpose": "Stock Reconciliation"}, fields=["owner", "orbit_titulo"], limit_page_length=0)
    us = _nomes_utilizadores([x.owner for x in todos])
    return {"linhas": _contagens_linhas(r), "total": total, "pagina": pag, "por_pagina": por,
            "operadores": [{"v": u, "r": us.get(u, u)} for u in sorted({x.owner for x in todos})],
            "titulos": sorted({x.orbit_titulo for x in todos if x.orbit_titulo}),
            "armazens": [{"v": w.name, "r": w.warehouse_name} for w in _armazens()],
            "pode_criar": frappe.has_permission(SR, "create")}


@frappe.whitelist()
def contagens_exportar(formato: str = "csv", inicio: str = None, fim: str = None, operadores: str = None,
                       estados: str = None, titulos: str = None):
    _ler(SR)
    r = frappe.get_list(SR, filters=_contagens_filtros(inicio, fim, operadores, estados, titulos),
                        fields=["name", "posting_date", "owner", "docstatus", "orbit_titulo"], order_by="posting_date desc", limit_page_length=0)
    linhas = _contagens_linhas(r)
    cab = ["N.º", "Título", "Data", "Operador", "Armazéns", "Artigos", "Diferença (qtd.)", "Diferença (valor)", "Estado"]
    filas = [[l["name"], l["titulo"], l["data"], l["operador"], l["armazens"], l["artigos"], l["dif_qtd"], l["dif_valor"], l["estado"]] for l in linhas]
    if formato == "pdf":
        corpo = "<table><tr>" + "".join(f"<th{' class=n' if 4 < i < 8 else ''}>{_esc(c)}</th>" for i, c in enumerate(cab)) + "</tr>"
        for f in filas:
            corpo += "<tr>" + "".join(f"<td{' class=n' if 4 < i < 8 else ''}>{_esc(v)}</td>" for i, v in enumerate(f)) + "</tr>"
        return _pdf("Listagem de contagens", corpo + "</table>", "contagens")
    return _csv(cab, filas, "contagens")


@frappe.whitelist()
def contagem(name: str = None, armazem: str = None, com_zeros: int = 0):
    """Uma contagem: a gravada, ou uma nova com os artigos do armazém e o stock de agora (a coluna «Contado» vazia).
    Os artigos com número de série ficam de fora: acertam-se pela ficha completa do ERP, número a número."""
    _ler(SR)
    if name:
        d = frappe.get_doc(SR, name)
        d.check_permission("read")
        us = _nomes_utilizadores([d.owner])
        return {"name": d.name, "titulo": d.get("orbit_titulo") or "", "data": str(d.posting_date), "docstatus": d.docstatus,
                "estado": ESTADOS.get(d.docstatus), "operador": us.get(d.owner, d.owner), "obs": "",
                "armazem": d.items[0].warehouse if d.items else "",
                "pode_escrever": d.docstatus == 0 and frappe.has_permission(SR, "write", d.name),
                "pode_anular": d.docstatus == 1 and frappe.has_permission(SR, "cancel", d.name),
                "linhas": [{"item": l.item_code, "designacao": l.item_name, "armazem": l.warehouse, "atual": flt(l.current_qty),
                            "contado": flt(l.qty), "custo": flt(l.valuation_rate, 4), "dif": flt(l.quantity_difference),
                            "dif_valor": flt(l.amount_difference, 2)} for l in d.items]}
    armazem = armazem or _armazem_omissao()
    cond = "" if cint(com_zeros) else " and b.actual_qty <> 0"
    r = frappe.db.sql(f"""select b.item_code, i.item_name, b.actual_qty, b.valuation_rate, i.stock_uom from tabBin b
        join tabItem i on i.name = b.item_code where b.warehouse = %s and i.has_serial_no = 0 and i.has_batch_no = 0
        and i.disabled = 0{cond} order by i.item_name""", armazem, as_dict=True)
    series = frappe.db.sql("""select count(*) from tabBin b join tabItem i on i.name = b.item_code where b.warehouse = %s
        and (i.has_serial_no = 1 or i.has_batch_no = 1) and b.actual_qty <> 0""", armazem)[0][0]
    return {"name": None, "titulo": "", "data": nowdate(), "docstatus": 0, "armazem": armazem, "pode_escrever": frappe.has_permission(SR, "create"),
            "com_serie_fora": cint(series),
            "linhas": [{"item": x.item_code, "designacao": x.item_name, "armazem": armazem, "atual": flt(x.actual_qty),
                        "contado": None, "custo": flt(x.valuation_rate, 4) or _custo(x.item_code, armazem)} for x in r]}


@frappe.whitelist(methods=["POST"])
def gravar_contagem(dados: str, finalizar: int = 0):
    """Grava a contagem (rascunho). Ao finalizar, só as linhas contadas com diferença acertam o stock."""
    _guarda()
    d = json.loads(dados) if isinstance(dados, str) else dados
    contadas = [l for l in (d.get("linhas") or []) if l.get("item") and l.get("contado") not in (None, "")]
    if not contadas:
        frappe.throw(_("Preencha a quantidade contada de pelo menos um artigo."))
    if cint(finalizar):
        contadas = [l for l in contadas if abs(flt(l["contado"]) - flt(l.get("atual"))) > 1e-9]
        if not contadas:
            frappe.throw(_("A contagem bate certo com o stock: não há nada a acertar."))
    armazem0 = d.get("armazem") or contadas[0].get("armazem")
    empresa = frappe.db.get_value("Warehouse", armazem0, "company")
    if d.get("name"):
        doc_ = frappe.get_doc(SR, d["name"])
        if doc_.docstatus != 0:
            frappe.throw(_("Esta contagem já está fechada."))
        doc_.set("items", [])
    else:
        doc_ = frappe.new_doc(SR)
    doc_.update({"company": empresa, "purpose": "Stock Reconciliation", "orbit_titulo": (d.get("titulo") or "").strip(),
                 "posting_date": getdate(d.get("data") or nowdate()), "set_posting_time": 1})
    for l in contadas:
        w = l.get("armazem") or armazem0
        custo = flt(l.get("custo")) or _custo(l["item"], w)
        doc_.append("items", {"item_code": l["item"], "warehouse": w, "qty": flt(l["contado"]), "valuation_rate": custo,
                              "allow_zero_valuation_rate": 0 if custo else 1})
    doc_.save()
    if cint(finalizar):
        doc_.submit()
    return {"name": doc_.name, "docstatus": doc_.docstatus}


@frappe.whitelist(methods=["POST"])
def anular_contagem(name: str):
    _guarda()
    d = frappe.get_doc(SR, name)
    if d.docstatus != 1:
        frappe.throw(_("Só se anula uma contagem fechada."))
    d.cancel()
    return {"name": d.name, "docstatus": d.docstatus}
