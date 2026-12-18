# Produto a partir de um endereço colado na proposta (pedido do Vítor a 26-11): «se colo uma url é para que possam ser
# gerados os dados do produto automaticamente e pode haver a pergunta se deve ser criado o produto».
#
# 1.º sem custos: lê a página e tira o que ela já declara (JSON-LD Product, Open Graph, microdados, título, tabela
# de especificações). 2.º só a pedido: a IA da conta lê a página (créditos), pelo mesmo caminho do portal que a
# procura na internet. Nada é criado aqui — a pessoa revê e escolhe «Criar o artigo e acrescentar».
import html as H
import json
import re

import frappe
from frappe.utils import flt

from orbit.propostas.referencia import _CABECALHOS, _TEMPO, _portal

_TAG = re.compile(r"<[^>]+>")


def _limpo(t):
    return re.sub(r"\s+", " ", H.unescape(_TAG.sub(" ", t or ""))).strip()


def _jsonld(pagina):
    for bloco in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', pagina, re.S | re.I):
        try:
            d = json.loads(bloco.strip())
        except ValueError:
            continue
        for x in (d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []):
            if isinstance(x, dict) and ("Product" in str(x.get("@type"))):
                return x
    return None


# 18-12-2026: aceita atributos sem aspas (HTML minificado, ex.: olitrem.com: <meta name=description content=...>)
_VAL = r'(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'>]+))'


def _meta(pagina, prop):
    p = r'["\']?' + re.escape(prop) + r'["\']?(?=[\s>/])'
    m = re.search(r'<meta[^>]+(?:property|name)=' + p + r'[^>]*?\scontent=' + _VAL, pagina, re.I) or \
        re.search(r'<meta[^>]+\scontent=' + _VAL + r'[^>]*?(?:property|name)=' + p, pagina, re.I)
    return H.unescape(next((g for g in m.groups() if g is not None), "")).strip() if m else ""


def _visivel(pagina):
    """O texto do corpo da página, sem scripts nem estilos (para procurar a referência)."""
    corpo = pagina[pagina.lower().find("<body"):] if "<body" in pagina.lower() else pagina
    return _limpo(re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", corpo, flags=re.S | re.I))


def _descricao_loja(pagina):
    """Descrição curta das lojas WooCommerce (e temas que a copiam): parágrafos e pontos da lista."""
    m = re.search(r'<div[^>]+class=["\']?[^>]*short-description[^>]*>(.*?)</div>', pagina, re.S | re.I) or \
        re.search(r'<div[^>]+itemprop=["\']?description[^>]*>(.*?)</div>', pagina, re.S | re.I)
    if not m:
        return ""
    itens = [_limpo(x) for x in re.findall(r"<li[^>]*>(.*?)</li>", m.group(1), re.S | re.I)]
    itens = [x for x in itens if x]
    return ("; ".join(itens) + ".") if itens else _limpo(m.group(1))


def _imagens_loja(pagina):
    """Galeria WooCommerce: data-large_image / ligação da imagem da galeria (sem os modelos {{...}})."""
    out = []
    for u in re.findall(r'data-large_image=' + _VAL, pagina, re.I) + \
            re.findall(r'woocommerce-product-gallery__image[^>]*>\s*<a[^>]+href=' + _VAL, pagina, re.I):
        u = next((g for g in u if g), "")
        if u and "{{" not in u and u not in out:
            out.append(H.unescape(u))
    return out


def _especificacoes(pagina):
    """Pares «nome: valor» de tabelas e listas de definições (fichas técnicas)."""
    out = []
    for a, b in re.findall(r"<tr[^>]*>\s*<t[hd][^>]*>(.*?)</t[hd]>\s*<td[^>]*>(.*?)</td>", pagina, re.S | re.I)[:40]:
        a, b = _limpo(a), _limpo(b)
        if a and b and len(a) < 60 and len(b) < 200:
            out.append([a.rstrip(":"), b])
    if not out:
        for a, b in re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", pagina, re.S | re.I)[:40]:
            a, b = _limpo(a), _limpo(b)
            if a and b:
                out.append([a.rstrip(":"), b])
    if not out:
        # 18-12-2026: fichas em parágrafos ou listas «<strong>Largura | mm:</strong> 1200» (ex.: olitrem.com)
        for a, b in re.findall(r"<(?:p|li)[^>]*>\s*<(?:strong|b)[^>]*>(.*?)</(?:strong|b)>(.*?)</(?:p|li)>", pagina, re.S | re.I)[:60]:
            a, b = _limpo(a), _limpo(b)
            if a.endswith(":") and b and len(a) < 60 and len(b) < 200:
                out.append([a.rstrip(":").strip(), b])
    return out[:30]


@frappe.whitelist()
def ler(url: str):
    """Os dados do produto que a página declara. Sem custos."""
    frappe.has_permission("Quotation", "create", throw=True)
    url = (url or "").strip()
    if not re.match(r"^https?://", url):
        frappe.throw("Isso não é um endereço (deve começar por https://).")
    import requests
    try:
        r = requests.get(url, headers={**_CABECALHOS, "Accept-Language": "pt-PT,pt;q=0.9,es;q=0.8,en;q=0.7"}, timeout=_TEMPO)
        pagina = r.text if r.ok else ""
    except Exception:
        pagina = ""
    if not pagina:
        return {"url": url, "lido": False, "falta": ["a página não abriu (pode bloquear robôs)"]}
    p = _jsonld(pagina) or {}
    oferta = p.get("offers") or {}
    if isinstance(oferta, list):
        oferta = oferta[0] if oferta else {}
    marca = p.get("brand")
    marca = marca.get("name") if isinstance(marca, dict) else marca
    imagens = p.get("image") or []
    imagens = [imagens] if isinstance(imagens, str) else [i.get("url") if isinstance(i, dict) else i for i in imagens]
    og_img = _meta(pagina, "og:image")
    if og_img and og_img not in imagens:
        imagens.append(og_img)
    for i in _imagens_loja(pagina):
        if i not in imagens:
            imagens.append(i)
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", pagina, re.S | re.I)
    titulo = p.get("name") or _meta(pagina, "og:title") or (_limpo(h1.group(1)) if h1 else "")
    descricao = _limpo(p.get("description") or _descricao_loja(pagina) or _meta(pagina, "og:description") or _meta(pagina, "description"))
    caract = [[x.get("name", ""), str(x.get("value", ""))] for x in (p.get("additionalProperty") or []) if isinstance(x, dict)] or _especificacoes(pagina)
    preco = flt(oferta.get("price") or oferta.get("lowPrice") or _meta(pagina, "product:price:amount")) or None
    ref = p.get("sku") or p.get("mpn") or ""
    if not ref:   # 18-12-2026: primeiro a ficha técnica («Código», «Referência», «SKU»)
        ref = next((v for n, v in caract if re.fullmatch(r"(?:Ref(?:er[eê]ncia)?|SKU|C[oó]d(?:igo)?|Código do artigo)\.?", n.strip(), re.I)), "")
    if not ref:   # só o texto visível: os estilos e scripts traziam «cod…» de outros sítios
        m = re.search(r"(?:Ref(?:er[eê]ncia)?|SKU|C[oó]d(?:igo)?)\.?\s*[:#]?\s*([A-Z0-9][A-Z0-9._/-]{2,30})", _visivel(pagina), re.I)
        ref = m.group(1) if m else ""
    from urllib.parse import urljoin
    imagens = [urljoin(url, i) for i in imagens if i][:6]
    res = {"url": url, "lido": True, "titulo": (titulo or "").strip()[:140], "descricao": descricao[:2000], "caracteristicas": caract,
           "imagens": imagens, "preco": preco, "moeda": oferta.get("priceCurrency"), "referencia": str(ref).strip()[:60],
           "ean": p.get("gtin13") or p.get("gtin") or "", "fabricante": marca or "", "fonte": "página do produto — " + url}
    res["falta"] = [n for n, v in (("título", res["titulo"]), ("referência", res["referencia"]), ("imagem", res["imagens"]),
                                   ("características", res["caracteristicas"])) if not v]
    from orbit.propostas.referencia import _artigo_existente
    res["existente"] = _artigo_existente(res["referencia"]) if res["referencia"] else None
    return res


# 27-11-2026 (Vítor): o produto que vem de fora (página, EAN e marca, internet) chega sempre em português de Portugal
PT = (" Responde sempre em português de Portugal (Acordo Ortográfico): traduz o título, a descrição e os nomes e valores"
      " das características; mantém a referência, o EAN, a marca, os modelos e as medidas tal como estão.")
_PT_PALAVRAS = {"com", "não", "aço", "em", "uma", "um", "porta", "portas", "madeira", "largura", "altura", "profundidade",
                "cadeira", "prateleiras", "prateleira", "do", "da", "dos", "das", "ao", "às", "pela", "pelo", "potência",
                "capacidade", "gaveta", "gavetas", "frigorífico", "forno", "bancada", "também", "você"}
# palavras próprias do castelhano, inglês, francês e alemão (nunca «de», que é comum)
_OUTRAS = {"con", "y", "el", "la", "los", "las", "del", "sin", "silla", "madera", "ancho", "fondo", "alto", "acero", "inoxidable",
           "puerta", "puertas", "cajón", "cajones", "potencia", "capacidad", "nevera", "horno", "encimera", "estante", "estantes",
           "the", "with", "and", "of", "width", "height", "depth", "weight", "stainless", "steel", "door", "doors", "drawer",
           "avec", "et", "le", "les", "largeur", "hauteur", "profondeur", "poids", "porte", "mit", "und", "der", "die", "das_",
           "breite", "höhe", "tiefe", "gewicht"}


def _em_portugues(*textos):
    t = " ".join(x for x in textos if x).lower()
    if not t.strip():
        return True
    palavras = re.findall(r"[a-zà-ÿ]+", t)
    pt = sum(1 for w in palavras if w in _PT_PALAVRAS) + len(re.findall(r"ção|ções|ões|ã|õ", t))
    fora = sum(1 for w in palavras if w in _OUTRAS) + len(re.findall(r"ñ|ción|ciones", t))
    return pt > fora or (pt == fora == 0)


def traduzir(p: dict, marca: str = None) -> dict:
    """Traduz título, descrição e características pela IA da conta (créditos), sem pesquisar nem inventar."""
    dados = {"titulo": p.get("titulo") or "", "descricao": p.get("descricao") or "",
             "caracteristicas": [list(x) if isinstance(x, (list, tuple)) else ["", x] for x in (p.get("caracteristicas") or [])]}
    t = _portal("internet", "Não pesquises na internet: traduz apenas os dados deste produto e devolve-os no mesmo formato."
                + PT + " Dados: " + json.dumps(dados, ensure_ascii=False), marca) or {}
    if t.get("titulo") or t.get("descricao"):
        p = dict(p)
        for k in ("titulo", "descricao", "caracteristicas"):
            if t.get(k):
                p[k] = t[k]
        p["traduzido"] = 1
    return p


@frappe.whitelist()
def ler_traduzido(url: str, marca: str = None):
    """Lê a página (sem custos) e, se não estiver em português, traduz pela IA da conta."""
    p = ler(url)
    if p.get("lido") and not _em_portugues(p.get("titulo"), p.get("descricao"),
                                            " ".join(" ".join(map(str, x)) if isinstance(x, (list, tuple)) else str(x) for x in p.get("caracteristicas") or [])):
        try:
            p = traduzir(p, marca)
        except Exception as e:  # noqa: BLE001 — sem créditos ou falha: fica no original, com aviso
            frappe.local.message_log = []   # o aviso vai no resultado, não como erro
            p["aviso_traducao"] = "a conta não tem créditos de IA" if "crédito" in str(e) else (str(e)[:200] or "falha da IA")
    return p


@frappe.whitelist()
def ler_com_ia(url: str, marca: str = None):
    """A IA da conta lê a página (créditos de IA), para o que a página não declara."""
    frappe.has_permission("Quotation", "create", throw=True)
    p = _portal("internet", f"Lê esta página de produto e tira os dados: {url}." + PT, marca) or {}
    if not p:
        return {"url": url, "lido": False, "falta": ["a IA não conseguiu ler a página"]}
    return {"url": url, "lido": True, "titulo": p.get("titulo") or "", "descricao": p.get("descricao") or "",
            "caracteristicas": p.get("caracteristicas") or [], "imagens": p.get("imagens") or [], "preco": p.get("preco"),
            "referencia": p.get("referencia") or "", "fabricante": p.get("fabricante") or "", "fonte": "IA — " + url, "falta": [], "ia": True}
