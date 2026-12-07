"""Espelho do importador do portal no inventário do Orbit (21-11-2026, docs/PLANO-INVENTARIO-IMPORTADOR-ORBIT.md F1).

O portal continua a ser quem manda nas lojas. Em cada volta manda para aqui, em lotes, o mesmo feed (já
fundido) que a Sync3 leva à loja; aqui fica em artigos, preços e ofertas de fornecedor, só para comparar.
Nada daqui volta à loja enquanto o canal estiver com «A loja recebe do» = Portal.

| Feed | Orbit |
|---|---|
| produto (fornecedor, ref) | **Item** pela `orbit_chave_importador`; código = o SKU público da loja |
| marca do fabricante | `orbit_fabricante` → **Manufacturer** (a Brand do artigo é a marca do negócio, do canal) |
| 1.ª categoria da loja | **Item Group** dentro de «Loja online» |
| EAN | **Item Barcode** (se ainda não for de outro artigo) |
| preço regular | **Item Price** na lista do canal |
| custo | **Item Price** na lista de compra por omissão |
| fornecedor, quantidade, estado, prazo, custo | **Oferta do Fornecedor** (não mexe no livro de stock) |
| saiu do feed (volta final) | oferta com «Fora do fornecedor desde»; o artigo fica (como na loja: rascunho, nunca apagado) |

Chega pela ponte do Apps02 (`inventario-espelho <slug>`, dados no stdin): é entrada, não instrução — só estes
campos, com tamanhos limitados.
"""
import gzip
import json
import re

import frappe
from frappe.utils import cint, flt, getdate, now_datetime

RAIZ_GRUPO = "Loja online"
ESTADOS = {"instock": "Em stock", "outofstock": "Esgotado", "onbackorder": "Sob encomenda", "em_stock": "Em stock", "disponivel": "Em stock", "sob_encomenda": "Sob encomenda",
           "esgotado": "Esgotado", "sem_stock": "Esgotado"}


def _l(v, n=140) -> str:
    return (str(v) if v is not None else "").strip()[:n]


def _num(v):
    try:
        return float(str(v).replace(",", ".")) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


# ── referências que se criam quando faltam ─────────────────────────────────────────────────────────────────
def _raiz_grupos() -> str:
    raiz = frappe.db.get_value("Item Group", {"lft": 1}, "name") or frappe.db.get_value(
        "Item Group", {"parent_item_group": ["in", ["", None]], "is_group": 1}, "name")
    if not frappe.db.exists("Item Group", RAIZ_GRUPO):
        frappe.get_doc({"doctype": "Item Group", "item_group_name": RAIZ_GRUPO, "parent_item_group": raiz,
                        "is_group": 1}).insert(ignore_permissions=True)
    return RAIZ_GRUPO


def _grupo(categoria: str, cache: dict) -> str:
    """Uma folha dentro de «Loja online» (o ERPNext não aceita artigos num grupo de grupos)."""
    categoria = _l(categoria, 140) or f"{RAIZ_GRUPO} · sem categoria"
    if categoria not in cache:
        nome = categoria
        if frappe.db.exists("Item Group", nome) and frappe.db.get_value("Item Group", nome, "is_group"):
            nome = f"{categoria} · artigos"
        if not frappe.db.exists("Item Group", nome):
            frappe.get_doc({"doctype": "Item Group", "item_group_name": nome,
                            "parent_item_group": _raiz_grupos(), "is_group": 0}).insert(ignore_permissions=True)
        cache[categoria] = nome
    return cache[categoria]


def _fabricante(marca: str, cache: dict):
    marca = _l(marca, 140)
    if not marca:
        return None
    if marca not in cache:
        if not frappe.db.exists("Manufacturer", marca):
            frappe.get_doc({"doctype": "Manufacturer", "short_name": marca}).insert(ignore_permissions=True)
        cache[marca] = marca
    return cache[marca]


def _fornecedor(fid: int, nome: str, cache: dict) -> str:
    if fid not in cache:
        s = frappe.db.get_value("Supplier", {"orbit_importador_id": fid}, "name")
        if not s:
            nome = _l(nome, 120) or f"Fornecedor {fid}"
            if frappe.db.exists("Supplier", nome):
                nome = f"{nome} ({fid})"
            grupo = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or \
                frappe.db.get_value("Supplier Group", {}, "name")
            s = frappe.get_doc({"doctype": "Supplier", "supplier_name": nome, "supplier_group": grupo,
                                "orbit_importador_id": fid}).insert(ignore_permissions=True).name
        cache[fid] = s
    return cache[fid]


def _lista_compra() -> str:
    return frappe.db.get_single_value("Buying Settings", "buying_price_list") or "Standard Buying"


def _canal(c: dict) -> "frappe.model.document.Document":
    nome = _l(c.get("nome"), 140)
    if not nome:
        frappe.throw("o canal não tem nome")
    if frappe.db.exists("Canal de Venda", nome):
        doc = frappe.get_doc("Canal de Venda", nome)
    else:
        from orbit.empresas import da_marca
        company = da_marca(_l(c.get("marca"), 140) if _l(c.get("marca"), 140) and frappe.db.exists("Brand", _l(c.get("marca"), 140)) else None)
        lista = f"Loja · {nome}"
        if not frappe.db.exists("Price List", lista):
            frappe.get_doc({"doctype": "Price List", "price_list_name": lista, "selling": 1, "buying": 0,
                            "currency": "EUR", "enabled": 1}).insert(ignore_permissions=True)
        marca = _l(c.get("marca"), 140)
        doc = frappe.get_doc({"doctype": "Canal de Venda", "nome": nome, "activo": 1, "company": company,
                              "url": _l(c.get("url"), 200), "lista_precos": lista,
                              "marca": marca if marca and frappe.db.exists("Brand", marca) else None,
                              "fonte_sync3": "Portal"}).insert(ignore_permissions=True)
    if c.get("conta") and doc.conta_importador != _l(c["conta"], 40):
        doc.db_set("conta_importador", _l(c["conta"], 40), update_modified=False)
    if c.get("fonte_sync3") in ("Portal", "Orbit") and doc.fonte_sync3 != c["fonte_sync3"]:
        doc.db_set("fonte_sync3", c["fonte_sync3"], update_modified=False)   # o interruptor está no portal (F3)
    return doc


# ── um produto do feed ─────────────────────────────────────────────────────────────────────────────────────
def _codigo_livre(sku: str, chave: str) -> str:
    sku = re.sub(r"[^\w.\-/ ]", "", _l(sku, 120)).strip() or chave.replace(":", "-")
    dono = frappe.db.get_value("Item", sku, "orbit_chave_importador") if frappe.db.exists("Item", sku) else False
    if dono is False or dono == chave:
        return sku
    return f"{sku}-{chave.split(':')[0]}"   # o código já é de outro artigo (da casa ou de outro fornecedor)


def _preco(lista: str, item_code: str, valor) -> None:
    valor = _num(valor)
    if not lista or valor is None or valor <= 0:
        return
    nome = frappe.db.get_value("Item Price", {"price_list": lista, "item_code": item_code}, "name")
    if nome:
        if flt(frappe.db.get_value("Item Price", nome, "price_list_rate")) != flt(valor):
            frappe.db.set_value("Item Price", nome, "price_list_rate", valor)
    else:
        frappe.get_doc({"doctype": "Item Price", "price_list": lista, "item_code": item_code,
                        "price_list_rate": valor}).insert(ignore_permissions=True)


# 03-12-2026 (pedido do Vítor): as descrições da Arnox começam pelo código antigo do catálogo
# («<p><strong>26.000160</strong></p>», «37.000346<br>…», «17.2088.745A»), que aparecia nos orçamentos.
# O artigo já tem o código próprio (N000160); a referência sai do início da descrição.
_REF_INICIAL = re.compile(
    r"^(\s*)(<p>\s*)?(<strong>\s*)?\d{2}\.[0-9A-Z]{3,}(?:\s*[-/.]\s*[0-9A-Z]+)*\s*(</strong>\s*)?"
    r"(</p>\s*|<br\s*/?>\s*|\n\s*|$)", re.I)


def sem_ref_inicial(html):
    """A descrição sem o código de catálogo no início (vazia se só tinha o código)."""
    if not html:
        return html
    m = _REF_INICIAL.match(html)
    if not m:
        return html
    resto = html[m.end():]
    if m.group(2) and not m.group(5).lower().startswith("</p>"):
        resto = "<p>" + resto   # «<p>27.000346<br>texto…</p>»: o parágrafo continua
    return resto.lstrip()


def _artigo(p: dict, canal, caches: dict) -> str:
    chave = _l(p.get("chave"), 200)
    nome = frappe.db.get_value("Item", {"orbit_chave_importador": chave}, "name")
    doc = frappe.get_doc("Item", nome) if nome else frappe.new_doc("Item")
    if nome and doc.get("orbit_hash_espelho") == p.get("hash") and (doc.get("orbit_dados_loja") or not p.get("loja")):
        return nome   # nada mudou desde a última volta
    if not nome:
        doc.item_code = _codigo_livre(p.get("sku"), chave)
        doc.stock_uom = frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos"
        doc.is_stock_item = 1
        doc.include_item_in_manufacturing = 0
        doc.orbit_chave_importador = chave
    from orbit.inventario.manuais import lista as _manuais
    manuais = _manuais(doc) if nome else set()   # 27-11: o que se mudou à mão no Orbit não se escreve por cima
    if "item_name" not in manuais:
        doc.item_name = _l(p.get("titulo"), 140) or doc.item_code
    if "description" not in manuais:
        doc.description = (sem_ref_inicial(p.get("descricao")) or p.get("titulo") or "")[:60000]
    doc.item_group = _grupo((p.get("categorias") or [""])[0], caches["grupos"])
    if canal.marca:
        doc.brand = canal.marca
    if "orbit_fabricante" not in manuais:
        doc.orbit_fabricante = _fabricante(p.get("marca"), caches["fabricantes"])
    doc.orbit_pai_ref = _l(p.get("pai"), 140)
    doc.orbit_origem_stock = _l(p.get("origem_stock"), 140)
    if "orbit_categorias_loja" not in manuais:
        doc.orbit_categorias_loja = "\n".join(_l(c, 140) for c in (p.get("categorias") or [])[:20])
    # 07-12-2026 (D15): imagens, peso e medidas mudados à mão no Orbit também não se escrevem por cima
    if "orbit_imagens" not in manuais:
        imagens = [_l(u, 500) for u in (p.get("imagens") or []) if u][:30]
        doc.orbit_imagens = "\n".join(imagens)
        if imagens and not (doc.image or "").startswith("/files/"):
            doc.image = imagens[0]
    for campo, k in (("orbit_comprimento", "c"), ("orbit_largura", "l"), ("orbit_altura", "a")):
        if campo not in manuais:
            doc.set(campo, _num(p.get(k)))
    peso = _num(p.get("peso"))
    if peso and "weight_per_unit" not in manuais:
        doc.weight_per_unit = peso
        if frappe.db.exists("UOM", "Kg"):
            doc.weight_uom = "Kg"
    ean = re.sub(r"\D", "", _l(p.get("ean"), 20))
    if len(ean) in (8, 12, 13, 14) and not any(b.barcode == ean for b in doc.get("barcodes") or []):
        dono = frappe.db.get_value("Item Barcode", {"barcode": ean}, "parent")
        if not dono or dono == doc.name:
            doc.append("barcodes", {"barcode": ean})
    doc.disabled = 0 if p.get("publicacao") in (None, "", "publicado") else 1
    if isinstance(p.get("loja"), dict):
        doc.orbit_dados_loja = json.dumps(p["loja"], ensure_ascii=False, default=str)
        preencher_loja(doc, p["loja"])
    doc.orbit_hash_espelho = _l(p.get("hash"), 64)
    doc.flags.ignore_permissions = True
    doc.flags.orbit_espelho = True
    doc.save() if nome else doc.insert()
    _preco(canal.lista_precos, doc.name, p.get("preco_venda"))
    _preco(caches["lista_compra"], doc.name, p.get("custo"))
    return doc.name


def _oferta(p: dict, item_code: str, caches: dict, agora) -> None:
    chave = _l(p.get("chave"), 200)
    sup = _fornecedor(cint(p.get("fid")), p.get("fornecedor"), caches["fornecedores"])
    qtd = _num(p.get("stock_qtd"))
    valores = {
        "item_code": item_code, "supplier": sup, "ref_fornecedor": _l(p.get("ref"), 140) or chave,
        "activa": 1, "estado_stock": ESTADOS.get(_l(p.get("estado"), 40).lower(), ""),
        "quantidade": qtd, "quantidade_conhecida": 0 if qtd is None else 1, "lida_em": agora,
        "tipo_fornecimento": _l(p.get("tipo_fornecimento"), 140), "prazo_entrega": _l(p.get("prazo"), 140),
        "data_reposicao": getdate(p["reposicao"]) if p.get("reposicao") else None,
        "custo": _num(p.get("custo")), "preco_base_venda": _num(p.get("preco_base_venda")),
        "pvr": _num(p.get("pvr")), "ausente_desde": None,
    }
    for k in ("quantidade", "custo", "preco_base_venda", "pvr"):
        if valores[k] is None:
            valores[k] = 0   # as colunas numéricas do Frappe não aceitam nulo; «quantidade_conhecida» diz se é real
    nome = frappe.db.get_value("Oferta do Fornecedor", {"chave": chave}, "name")
    if nome:
        frappe.db.set_value("Oferta do Fornecedor", nome, valores, update_modified=False)
    else:
        frappe.get_doc({"doctype": "Oferta do Fornecedor", "chave": chave, **valores}).insert(ignore_permissions=True)
    # referência do fornecedor ↔ artigo para as faturas de compra do Docs (F0, docs/PLANO-DOCS-FATURA-COMPRA-ERP.md)
    from orbit.compras.preparar import ligar_oferta
    if "item_supplier" not in caches:
        caches["item_supplier"] = {(r[0], r[1]) for r in frappe.db.sql(
            "select parent, supplier from `tabItem Supplier` where parenttype='Item' and ifnull(supplier_part_no,'')!=''")}
    ligar_oferta(item_code, sup, valores["ref_fornecedor"], caches["item_supplier"])


# ── entrada ────────────────────────────────────────────────────────────────────────────────────────────────
def _fornecedores_importacao(lista: list, caches: dict) -> int:
    """F5.0: cópia só de leitura da configuração e das categorias de cada fornecedor do importador."""
    n = 0
    for f in lista[:500]:
        fid = cint(f.get("id"))
        if not fid:
            continue
        valores = {"nome": _l(f.get("nome"), 140), "supplier": _fornecedor(fid, f.get("nome"), caches["fornecedores"]),
                   "tipo_ligacao": _l(f.get("tipo_ligacao"), 40), "estado": _l(f.get("estado"), 40),
                   "na_loja": 1 if f.get("na_loja") else 0, "prioridade": cint(f.get("prioridade")),
                   "frequencia_sync": _l(f.get("frequencia_sync"), 40),
                   "frequencia_sync_rapido": _l(f.get("frequencia_sync_rapido"), 40),
                   "config": json.dumps(f.get("config") or {}, ensure_ascii=False, indent=1, default=str),
                   "categorias": json.dumps(f.get("categorias") or [], ensure_ascii=False, indent=1, default=str),
                   "recebido_em": now_datetime()}
        if frappe.db.exists("Fornecedor de Importacao", fid):
            frappe.db.set_value("Fornecedor de Importacao", fid, valores, update_modified=False)
        else:
            frappe.get_doc({"doctype": "Fornecedor de Importacao", "importador_id": fid, **valores}).insert(ignore_permissions=True)
        n += 1
    return n


def receber(dados: dict) -> dict:
    """Um lote: {"canal": {nome, url, conta, marca}, "itens": [...], "fim": bool, "chaves": [...],
    "fornecedores": [...] (F5.0, na volta final)}."""
    frappe.set_user("Administrator")
    canal = _canal(dados.get("canal") or {})
    caches = {"grupos": {}, "fabricantes": {}, "fornecedores": {}, "lista_compra": _lista_compra()}
    agora = now_datetime()
    ok, erros, falhadas = 0, [], []
    for p in (dados.get("itens") or [])[:1000]:
        if not p.get("chave"):
            continue
        frappe.db.savepoint("orbit_espelho")
        try:
            codigo = _artigo(p, canal, caches)
            _oferta(p, codigo, caches, agora)
            ok += 1
        except Exception as e:  # noqa: BLE001 — um produto mau não pára o lote
            frappe.db.rollback(save_point="orbit_espelho")
            erros.append(f"{p.get('chave')} → {str(e)[:200]}")
            falhadas.append(p.get("chave"))
    frappe.db.commit()
    out = {"ok": True, "gravados": ok, "erros": len(erros), "amostra_erros": erros[:5], "chaves_com_erro": falhadas}
    if dados.get("fornecedores"):
        out["fornecedores_importacao"] = _fornecedores_importacao(dados["fornecedores"], caches)
        frappe.db.commit()
    if dados.get("lidos"):
        out["lidos"] = _lidos(dados["lidos"])
        frappe.db.commit()
    if dados.get("fim"):
        out.update(_fechar(canal, set(dados.get("chaves") or []), agora))
    return out


def _quando(v):
    """Hora de leitura do portal (ISO com fuso, em UTC) → hora do sistema sem fuso, como as outras datas do Frappe."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    try:
        d = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if not d.tzinfo:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(ZoneInfo(frappe.utils.get_system_timezone())).replace(tzinfo=None)


def _lidos(lidos: dict) -> int:
    """07-12-2026 (docs/PLANO-BACKEND-LOJA-ORBIT.md §11.1): a hora da última leitura de CADA produto no fornecedor.

    Só seguem para aqui os produtos que mudaram, por isso o `lida_em` da oferta ficava parado num produto que o
    fornecedor continuava a ter sem mudanças; ao fim de `orbit_frescura_horas` contava como stock antigo e o feed
    do canal dava-o como esgotado (shopinox.eu, 22-11 → 07-12). Na volta final o portal manda a hora real de leitura
    de todos os produtos do feed (`actualizado_em`, que muda a cada Sync1) e aqui só se avança o `lida_em`, nunca recua.
    """
    grupos: dict = {}
    for chave, v in list((lidos or {}).items())[:200000]:
        d = _quando(v)
        if d and chave:
            grupos.setdefault(d, []).append(_l(chave, 200))
    n = 0
    for d, chaves in grupos.items():
        for i in range(0, len(chaves), 1000):
            parte = tuple(chaves[i:i + 1000])
            frappe.db.sql("""update `tabOferta do Fornecedor` set lida_em = %s
                             where chave in %s and (lida_em is null or lida_em < %s)""", (d, parte, d))
            n += len(parte)
    return n


def _fechar(canal, chaves: set, agora) -> dict:
    """Volta final: o que já não está no feed fica «fora do fornecedor» (o artigo não se apaga)."""
    saiu = 0
    if chaves:
        for o in frappe.get_all("Oferta do Fornecedor", filters={"ausente_desde": ["is", "not set"]}, fields=["name", "chave"]):
            if o.chave and o.chave not in chaves:
                frappe.db.set_value("Oferta do Fornecedor", o.name, "ausente_desde", agora, update_modified=False)
                saiu += 1
    resumo = resumo_canal(canal.name)
    resumo["fora_do_feed_nesta_volta"] = saiu
    canal.db_set({"ultimo_espelho": agora, "resumo_espelho": json.dumps(resumo, ensure_ascii=False)},
                 update_modified=False)
    frappe.db.commit()
    return {"resumo": resumo}


def resumo_canal(canal: str) -> dict:
    return {
        "artigos": frappe.db.count("Item", {"orbit_chave_importador": ["is", "set"]}),
        "artigos_inactivos": frappe.db.count("Item", {"orbit_chave_importador": ["is", "set"], "disabled": 1}),
        "ofertas": frappe.db.count("Oferta do Fornecedor", {"ausente_desde": ["is", "not set"]}),
        "ofertas_fora": frappe.db.count("Oferta do Fornecedor", {"ausente_desde": ["is", "set"]}),
        "fornecedores": frappe.db.count("Supplier", {"orbit_importador_id": [">", 0]}),
        "precos_canal": frappe.db.count("Item Price", {"price_list": frappe.db.get_value("Canal de Venda", canal, "lista_precos")}),
    }


def receber_ficheiro(caminho: str) -> dict:
    """Para a ponte: o lote chega num ficheiro gzip de JSON (o caminho é o do contentor, em /tmp)."""
    if not re.fullmatch(r"/tmp/orbit-espelho-[A-Za-z0-9_-]+\.json\.gz", caminho or ""):
        return {"ok": False, "erro": "caminho inválido"}
    with gzip.open(caminho, "rt", encoding="utf-8") as f:
        dados = json.load(f)
    return receber(dados)



# ── 23-11-2026: os campos do produto da loja na ficha do artigo (campos.py ITEM_LOJA) ─────────────────────────────────
def _texto(v) -> str:
    """Lista/dicionário do feed → texto legível, uma entrada por linha («nome: valor»)."""
    if v is None or v == "" or v == [] or v == {}:
        return ""
    if isinstance(v, dict):
        return "\n".join(f"{k}: {_texto(x) if isinstance(x, (list, dict)) else x}" for k, x in v.items() if x not in (None, "", [], {}))
    if isinstance(v, list):
        out = []
        for x in v:
            if isinstance(x, dict):
                nome = x.get("nome") or x.get("name") or x.get("titulo") or x.get("label") or x.get("chave")
                valor = x.get("valor") or x.get("value") or x.get("url") or x.get("ficheiro")
                out.append(f"{nome}: {valor}" if nome and valor else (str(nome or valor) if (nome or valor) else json.dumps(x, ensure_ascii=False)))
            else:
                out.append(str(x))
        return "\n".join(out)
    return str(v)


def _dinheiro(v):
    try:
        return float(v) if v not in (None, "") else 0
    except (TypeError, ValueError):
        return 0


MAPA_LOJA = {   # campo da ficha ← campo do produto do feed
    "orbit_ref_feed": "ref", "orbit_ean": "ean", "orbit_mpn": "mpn", "orbit_estado_publicacao": "estado_publicacao",
    "orbit_tipo_fornecimento": "tipo_fornecimento", "orbit_transporte": "transporte", "orbit_tags_loja": "tags_loja",
    "orbit_descricao_curta": "descricao_curta", "orbit_stock_feed": "stock", "orbit_estado_stock": "estado_stock",
    "orbit_estado_stock_com_preco": "estado_stock_com_preco", "orbit_prazo_entrega": "prazo_entrega",
    "orbit_prazo_entrega_com_preco": "prazo_entrega_com_preco", "orbit_data_reposicao": "data_reposicao",
    "orbit_atributos": "atributos", "orbit_atributos_locais": "atributos_locais", "orbit_atributos_variacao": "atributos_variacao",
    "orbit_especificacoes": "especificacoes", "orbit_o_que_vem_na_caixa": "o_que_vem_na_caixa",
    "orbit_campos_personalizados": "campos_personalizados", "orbit_documentos": "documentos", "orbit_medidas_rever": "medidas_rever",
    "orbit_cross_sell": "cross_sell_refs", "orbit_upsell": "upsell_refs", "orbit_fornecedor_feed": "fornecedor_nome",
    "orbit_actualizado_feed": "actualizado_em", "orbit_pendente_ia": "pendente_ia",
}
DINHEIRO = {"orbit_custo": "custo", "orbit_preco_base": "preco_base", "orbit_preco_base_venda": "preco_base_venda",
            "orbit_preco_pvp": "preco_pvp", "orbit_preco_regular": "preco_regular", "orbit_preco_promocional": "preco_promocional"}
SIM_NAO = {"orbit_preco_congelado": "preco_congelado", "orbit_preco_sob_consulta": "preco_sob_consulta",
           "orbit_categoria_confirmada_ia": "categoria_confirmada_ia"}


def preencher_loja(doc, loja: dict) -> None:
    if not doc.meta.has_field("orbit_ref_feed"):
        return
    from orbit.inventario.manuais import lista as _manuais
    manuais = _manuais(doc)
    for campo, k in MAPA_LOJA.items():
        if campo in manuais:
            continue
        v = _texto(loja.get(k))
        doc.set(campo, v[:140] if doc.meta.get_field(campo).fieldtype == "Data" else v[:60000])
    for campo, k in DINHEIRO.items():
        doc.set(campo, _dinheiro(loja.get(k)))
    for campo, k in SIM_NAO.items():
        doc.set(campo, 1 if loja.get(k) else 0)


def preencher_todos(lote: int = 500) -> dict:
    """Uma vez (e sempre que se queira): enche os campos novos a partir do produto já guardado, sem mexer no resto."""
    feitos = 0
    for nome in frappe.get_all("Item", filters={"orbit_dados_loja": ["is", "set"]}, pluck="name"):
        try:
            d = frappe.get_doc("Item", nome)
            preencher_loja(d, json.loads(d.orbit_dados_loja or "{}"))
            valores = {c: d.get(c) for c in list(MAPA_LOJA) + list(DINHEIRO) + list(SIM_NAO)}
            frappe.db.set_value("Item", nome, valores, update_modified=False)
            feitos += 1
            if feitos % lote == 0:
                frappe.db.commit()
        except Exception:  # noqa: BLE001
            frappe.log_error(title=f"Orbit inventário: campos da loja de {nome}")
    frappe.db.commit()
    return {"artigos": feitos}
