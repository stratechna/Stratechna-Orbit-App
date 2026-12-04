"""Os produtos que um bloco de email vai buscar à loja da marca (F1b do editor de newsletters, 03-12-2026;
docs/PLANO-EDITOR-NEWSLETTERS-ARRASTAR.md §4.4 e §10.3).

Porquê a loja e não o espelho do inventário: o espelho não guarda o endereço do produto na loja, as imagens dele
são as do fornecedor (um email não pode mostrar o fornecedor) e o preço promocional não está lá. A loja dá tudo
isso, na hora, pela API Store pública do WooCommerce (`/wp-json/wc/store/v1/products`): só o que está publicado e
à venda, com as imagens da própria loja.

Cada bloco «Produtos» / «Produto em destaque» escolhe a origem (`produtos_fonte`):
  Montra da campanha — a tabela de produtos da campanha (como até aqui; o que o portal manda);
  Escolher à mão     — os produtos indicados, pela ordem (`produtos_ids`);
  Novidades / Em promoção / Mais vendidos / Categoria — uma regra lida na loja.
Só entram produtos em stock ou sob encomenda; esgotados nunca (D12).

O preço e o stock confirmam-se ao aprovar e outra vez antes de sair (D11): `fixar()` grava em cada bloco o que a
loja deu (`produtos_fixados`). Depois de fixados, o email e os cliques seguem essa lista — um clique registado
aponta sempre para o produto que estava no email.

Só lê a loja. Nada aqui escreve na loja.
"""

import html as _html
import json
import re

import frappe

FONTES_DA_LOJA = ("Escolher à mão", "Novidades", "Em promoção", "Mais vendidos", "Categoria", "Para cada pessoa")
POR_PESSOA = "Para cada pessoa"
TIPOS = ("Produtos", "Produto em destaque")
MAXIMO = 6            # mais do que isto e o email aproxima-se dos 102 KB em que o Gmail corta (F0, §10.2)
VALIDADE = 600        # segundos em cache: um envio de milhares de destinatários faz uma leitura à loja
ESTADOS_FIXOS = ("Aprovada", "A enviar", "Pausada", "Enviada", "Cancelada")


def _limpo(t, n: int | None = None) -> str:
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _html.unescape(t or ""))).strip()
    return (t[: n - 1].rstrip() + "…") if n and len(t) > n else t


def _preco(valor, casas: int) -> str:
    n = int(valor or 0) / 10 ** casas
    inteiro, dec = f"{n:,.2f}".split(".")
    return f"{inteiro.replace(',', ' ')},{dec} €"


def normalizar(p: dict) -> dict | None:
    """Um produto da API Store na forma que os blocos do email usam."""
    if not p.get("images") or not p.get("permalink"):
        return None
    pr = p.get("prices") or {}
    casas = int(pr.get("currency_minor_unit") or 2)
    regular, venda = int(pr.get("regular_price") or 0), int(pr.get("price") or 0)
    if not venda:
        return None
    promo = bool(p.get("on_sale")) and regular > venda
    return {
        "id": p.get("id"), "nome": _limpo(p.get("name"), 90), "url": p["permalink"],
        "imagem": p["images"][0].get("src"), "preco": _preco(venda, casas),
        "preco_antigo": _preco(regular, casas) if promo else None,
        "etiqueta": f"−{round(100 - 100 * venda / regular)}%" if promo else None,
        "descricao": _limpo(p.get("short_description"), 140) or None,
    }


def _ler(base: str, params: list) -> list:
    """GET à API Store da loja, com cache. Falha calada: sem loja, o bloco sai vazio e o editor avisa."""
    from urllib.parse import urlencode
    url = base.rstrip("/") + "/wp-json/wc/store/v1/products?" + urlencode(params)
    chave = "orbit-mkt-loja:" + url
    em_cache = frappe.cache().get_value(chave)
    if em_cache is not None:
        return em_cache
    import requests
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Stratechna Orbit (email marketing)"})
        r.raise_for_status()
        dados = r.json() if isinstance(r.json(), list) else []
    except Exception:
        frappe.log_error(title="Marketing: a loja não respondeu", message=url)
        return []
    frappe.cache().set_value(chave, dados, expires_in_sec=VALIDADE)
    return dados


def canal(b: dict, marca: str | None) -> dict | None:
    """A loja do bloco: a escolhida, senão a da marca da campanha, senão a única que houver."""
    if not frappe.db.exists("DocType", "Canal de Venda"):
        return None
    campos = ["name", "url", "marca"]
    if b.get("loja"):
        return frappe.db.get_value("Canal de Venda", b["loja"], campos, as_dict=True)
    lojas = frappe.get_all("Canal de Venda", filters={"activo": 1, "url": ("is", "set")}, fields=campos)
    if marca:
        da_marca = [c for c in lojas if c.marca == marca]
        if da_marca:
            return da_marca[0]
    return lojas[0] if len(lojas) == 1 else None


def _params(b: dict) -> list | None:
    fonte = b.get("produtos_fonte")
    quantos = 1 if b.get("tipo") == "Produto em destaque" else min(int(b.get("maximo") or MAXIMO), MAXIMO)
    # pede-se mais do que o preciso: os sem imagem e os já mostrados mais acima saem depois
    p = [("per_page", min(quantos + 6, 24)), ("stock_status[]", "instock"), ("stock_status[]", "onbackorder")]
    if fonte == "Escolher à mão":
        ids = [x for x in re.split(r"[,\s]+", b.get("produtos_ids") or "") if x.isdigit()]
        if not ids:
            return None
        return p + [("include", ",".join(ids)), ("orderby", "include")]
    if fonte == "Novidades":
        return p + [("orderby", "date"), ("order", "desc")]
    if fonte == "Em promoção":
        return p + [("on_sale", "true"), ("orderby", "date"), ("order", "desc")]
    if fonte in ("Mais vendidos", POR_PESSOA):   # «Para cada pessoa» sem pessoa (aprovação, quem nunca comprou)
        return p + [("orderby", "popularity"), ("order", "desc")]
    if fonte == "Categoria":
        cat = (b.get("produtos_categoria") or "").strip()
        return p + [("category", cat), ("orderby", "popularity"), ("order", "desc")] if cat else None
    return None


def da_loja(b: dict, marca: str | None) -> list:
    """Os produtos da regra do bloco, lidos agora (ou há menos de 10 min) na loja."""
    c = canal(b, marca)
    params = _params(b)
    if not c or not params:
        return []
    produtos = [x for x in (normalizar(p) for p in _ler(c.url, params)) if x]
    return produtos


def do_bloco(b: dict, marca: str | None, estado: str | None) -> list | None:
    """O que o bloco mostra: None quando segue a montra da campanha (o comportamento de sempre)."""
    if b.get("tipo") not in TIPOS or b.get("produtos_fonte") not in FONTES_DA_LOJA:
        return None
    if estado in ESTADOS_FIXOS and b.get("produtos_fixados"):
        try:
            return json.loads(b["produtos_fixados"])
        except ValueError:
            pass
    return da_loja(b, marca)


def fixar(doc) -> list[str]:
    """Ao aprovar e antes de sair: lê outra vez a loja e grava o que cada bloco vai mostrar. Devolve avisos
    (blocos que ficaram vazios), que o ciclo da campanha regista."""
    avisos = []
    for b in doc.get("blocos") or []:
        if b.tipo not in TIPOS or b.produtos_fonte not in FONTES_DA_LOJA:
            continue
        lista = da_loja(b.as_dict(), doc.get("marca"))
        b.db_set("produtos_fixados", json.dumps(lista, ensure_ascii=False), update_modified=False)
        b.produtos_fixados = json.dumps(lista, ensure_ascii=False)
        if not lista:
            avisos.append(f"O bloco {b.idx} («{b.tipo}», {b.produtos_fonte}) ficou sem produtos na loja e não aparece.")
    return avisos


# ── Para o editor ─────────────────────────────────────────────────────────────────────────────

@frappe.whitelist()
def lojas() -> list:
    frappe.has_permission("Campanha de Marketing", "read", throw=True)
    if not frappe.db.exists("DocType", "Canal de Venda"):
        return []
    return frappe.get_all("Canal de Venda", filters={"activo": 1, "url": ("is", "set")},
                          fields=["name", "nome", "url", "marca"], order_by="nome")


def _canal_da_loja(loja: str | None, marca: str | None):
    return canal({"loja": loja} if loja else {}, marca)


@frappe.whitelist()
def pesquisar(loja: str | None = None, marca: str | None = None, texto: str = "", ids: str = "") -> list:
    """Para escolher à mão no editor: pesquisa por nome/referência na loja, ou os produtos já escolhidos."""
    frappe.has_permission("Campanha de Marketing", "read", throw=True)
    c = _canal_da_loja(loja, marca)
    if not c:
        return []
    base = [("per_page", 20), ("stock_status[]", "instock"), ("stock_status[]", "onbackorder")]
    if ids:
        lista = [x for x in re.split(r"[,\s]+", ids) if x.isdigit()]
        params = base + [("include", ",".join(lista)), ("orderby", "include")] if lista else None
    else:
        params = base + ([("search", texto.strip()[:80])] if texto.strip() else [("orderby", "date"), ("order", "desc")])
    return [x for x in (normalizar(p) for p in _ler(c.url, params or base)) if x] if params else []


@frappe.whitelist()
def categorias(loja: str | None = None, marca: str | None = None) -> list:
    frappe.has_permission("Campanha de Marketing", "read", throw=True)
    c = _canal_da_loja(loja, marca)
    if not c:
        return []
    chave = "orbit-mkt-cat:" + c.url
    em_cache = frappe.cache().get_value(chave)
    if em_cache is not None:
        return em_cache
    import requests
    saida = []
    try:
        for pagina in range(1, 6):
            r = requests.get(c.url.rstrip("/") + f"/wp-json/wc/store/v1/products/categories?per_page=100&page={pagina}",
                             timeout=15, headers={"User-Agent": "Stratechna Orbit (email marketing)"})
            r.raise_for_status()
            lote = r.json()
            saida += [{"id": x["id"], "nome": _limpo(x["name"]), "n": x.get("count", 0)} for x in lote if x.get("count")]
            if len(lote) < 100:
                break
    except Exception:
        frappe.log_error(title="Marketing: categorias da loja", message=c.url)
    saida.sort(key=lambda x: x["nome"])
    frappe.cache().set_value(chave, saida, expires_in_sec=3600)
    return saida


# ── F5 do editor (04-12-2026): «Para cada pessoa» ────────────────────────────────────────────────────────────────
def para_a_pessoa(b: dict, marca: str | None, email: str | None) -> list:
    """Produtos da mesma categoria do que a pessoa comprou nesta loja (as últimas 3 encomendas), sem os que já
    comprou; quem nunca comprou — ou se a loja não tiver nada dessas categorias — vê os mais vendidos."""
    c = canal(b, marca)
    if not c:
        return []
    quantos = 1 if b.get("tipo") == "Produto em destaque" else min(int(b.get("maximo") or MAXIMO), MAXIMO)
    skus = []
    if email and frappe.db.exists("DocType", "Encomenda da Loja"):
        for a in frappe.get_all("Encomenda da Loja", filters={"canal": c.name, "cliente_email": email},
                                fields=["artigos"], order_by="criada desc", limit=3):
            try:
                skus += [str(x.get("sku")) for x in json.loads(a.artigos or "[]") if x.get("sku")]
            except ValueError:
                pass
    escolha, vistos = [], set()
    if skus:
        comprados = _ler(c.url, [("sku", ",".join(dict.fromkeys(skus[:20]))), ("per_page", 20)])
        vistos = {p.get("id") for p in comprados}
        cats = list(dict.fromkeys(cat.get("id") for p in comprados for cat in (p.get("categories") or []) if cat.get("id")))
        base = [("per_page", min(quantos + 8, 24)), ("stock_status[]", "instock"), ("stock_status[]", "onbackorder"),
                ("orderby", "popularity"), ("order", "desc")]
        for cat in cats[:3]:
            for p in _ler(c.url, base + [("category", str(cat))]):
                if p.get("id") in vistos:
                    continue
                n = normalizar(p)
                if n:
                    vistos.add(p.get("id"))
                    escolha.append(n)
            if len(escolha) >= quantos:
                break
    if len(escolha) < quantos:
        for n in da_loja({**b, "produtos_fonte": "Mais vendidos"}, marca):
            if n["id"] not in vistos and len(escolha) < quantos:
                vistos.add(n["id"])
                escolha.append(n)
    return escolha[:quantos]
