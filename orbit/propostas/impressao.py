"""O que o modelo de impressão precisa, já arrumado (hooks.jinja → `orbit_proposta(doc)`).

O Jinja fica só com a forma; as contas e as regras (numeração 1, 1A, 2…; transporte por linha; IVA por taxa)
vivem aqui, onde se testam.
"""
import re

import frappe
from frappe.utils import cint, flt, formatdate

from orbit.faturacao.isencao_artigo import motivo_da_linha, texto_motivo
from orbit.propostas.regras import taxa_iva

_COR = "#22303d"


def _eur(v) -> str:
    """1 234,50 € — à portuguesa, com espaço inseparável nos milhares (o WebKit do PDF não tem o espaço fino)."""
    s = f"{flt(v):,.2f}".replace(",", " ").replace(".", ",").replace(" ", "\u00a0")
    return f"{s} €"


def _taxa(v) -> str:
    v = flt(v)
    return (f"{v:.0f}" if v == int(v) else f"{v:.1f}".replace(".", ",")) + " %"


# 28-11-2026: o espelho do importador traz atributos que são do fornecedor e não do produto («Local de entrega: 4011»)
# e unidades vazias («2.26 kg ()»). Nunca aparecem ao cliente (regra do fornecedor invisível); valores enormes cortam-se.
_INTERNAS = ("local de entrega", "armazem", "armazém", "fornecedor", "codigo do fornecedor", "código do fornecedor",
             "referencia do fornecedor", "referência do fornecedor", "stock", "prazo de entrega do fornecedor",
             "descricao do produto", "descrição do produto")


def _caract_ok(k: str, v: str):
    k = (k or "").strip()
    v = re.sub(r"\s*\(\s*\)", "", v or "").strip()
    if not v or k.lower() in _INTERNAS:
        return None
    # 07-12-2026 (Vítor): nada se corta na proposta — o valor vai até ao fim
    return k, v


def _caracteristicas(texto):
    linhas = []
    for bruto in (texto or "").splitlines():
        bruto = bruto.strip().lstrip("•-– ").strip()
        if not bruto:
            continue
        if ":" in bruto:
            k, v = bruto.split(":", 1)
            par = _caract_ok(k, v)
            if par:
                linhas.append(par)
        else:
            par = _caract_ok("", bruto)
            if par:
                linhas.append(par)
    return linhas


def _resumo(html, nome, maximo=350):
    """A descrição da loja é longa (e repete as características): na proposta só as primeiras frases que cabem em
    ~350 caracteres. 07-12-2026 (Vítor: «na proposta deve escrever até ao fim»): nunca se corta a meio de uma frase
    nem se põe «…» — se a primeira frase for mais longa, vai inteira."""
    t = " ".join(frappe.utils.strip_html(html or "").split())
    if not t or t == (nome or "").strip():
        return ""
    if len(t) <= maximo:
        return t
    frases = re.split(r"(?<=[.!?;])\s+", t)
    out = frases[0]
    for f in frases[1:]:
        if len(out) + 1 + len(f) > maximo:
            break
        out += " " + f
    return out


def _blocos(html_txt):
    """08-12-2026 (Vítor: fichas com a descrição completa): HTML ou texto → [{"p": "…"} | {"ul": [...]}], sem cortes."""
    t = html_txt or ""
    if "<" not in t:
        t = re.sub(r"(?m)^\s*[-•–]\s+(.*)$", r"<li>\1</li>", t)
        t = "\n".join(f"<p>{x}</p>" if x.strip() and "<li>" not in x else x for x in t.split("\n\n"))
    t = re.sub(r"(?i)<\s*br\s*/?>", "\n", t)
    t = re.sub(r"(?i)<\s*li[^>]*>", "\u0001", t)
    t = re.sub(r"(?i)</\s*li\s*>", "\u0002", t)
    t = re.sub(r"(?i)</\s*(p|div|h[1-6]|ul|ol|table|tr)\s*>", "\n\n", t)
    t = frappe.utils.strip_html(t)
    import html as _h
    t = _h.unescape(t)
    out = []
    for parte in re.split(r"(\u0001[^\u0002]*\u0002?)", t):
        if parte.startswith("\u0001"):
            item = " ".join(parte.strip("\u0001\u0002").split())
            if item:
                if out and "ul" in out[-1]:
                    out[-1]["ul"].append(item)
                else:
                    out.append({"ul": [item]})
            continue
        for par in re.split(r"\n\s*\n", parte):
            par = " ".join(par.split())
            if par:
                out.append({"p": par})
    return out


def _lista_html(html_txt):
    itens = []
    for b in _blocos(html_txt):
        itens += b.get("ul") or ([b["p"]] if b.get("p") else [])
    return itens


_INTERNO = re.compile(r"fornecedor|supplier|armaz|stock|custo|margem|entrega|categoria|^pa_|_", re.I)
# 08-12: atributos técnicos do importador («pa_…», nomes com «_», local de entrega, categorias) nunca saem na ficha.


def _ficha(l, sub):
    """Ficha técnica completa a partir do artigo: descrição completa, destaques/«inclui», especificações por grupo,
    o que vem na caixa e identificação. O que se escreveu na linha (descrição, características) também entra."""
    import json
    a = frappe._dict()
    if l.item_code and frappe.db.exists("Item", l.item_code):
        meta = frappe.get_meta("Item")
        campos = [c for c in ("description", "orbit_descricao_longa", "orbit_descricao_curta", "orbit_especificacoes",
                              "orbit_o_que_vem_na_caixa", "orbit_atributos_locais", "orbit_fabricante", "orbit_mpn",
                              "orbit_ean", "orbit_servico_portal") if c == "description" or meta.has_field(c)]
        a = frappe._dict(frappe.db.get_value("Item", l.item_code, campos, as_dict=True) or {})
    longa = a.get("orbit_descricao_longa") or a.get("description") or ""
    linha = l.description or ""
    if len(frappe.utils.strip_html(linha)) > len(frappe.utils.strip_html(longa)):
        longa = linha
    texto = _blocos(longa)
    if texto and texto[0].get("p") and texto[0]["p"].strip() == (l.item_name or "").strip():
        texto = texto[1:]
    destaques = [x for x in _lista_html(a.get("orbit_descricao_curta")) if x]
    # não repetir na descrição os pontos que já vão nos destaques
    if destaques:
        texto = [b for b in texto if not (b.get("ul") and set(b["ul"]) <= set(destaques))]
    grupos = []
    vistos = set()
    for bruto in (a.get("orbit_especificacoes") or "").splitlines():
        try:
            g = json.loads(bruto)
        except ValueError:
            continue
        itens = []
        for it in g.get("itens") or []:
            par = _caract_ok(it.get("nome"), str(it.get("valor") or "").replace(" ¦ ", "; "))
            if par and not _INTERNO.search(par[0]):
                itens.append(par); vistos.add(par[0].lower())
        if itens:
            grupos.append({"grupo": g.get("grupo") or "", "itens": itens})
    extra = [p for p in _caracteristicas(l.get("orbit_caracteristicas")) + _caracteristicas(a.get("orbit_atributos_locais"))
             if p[0].lower() not in vistos and not _INTERNO.search(p[0])]
    unicos = []
    for k, v in extra:
        if k.lower() not in vistos:
            vistos.add(k.lower()); unicos.append((k, v))
    if unicos:
        grupos.append({"grupo": "Características" if grupos else "", "itens": unicos})
    ident = []
    if a.get("orbit_fabricante"):
        ident.append(("Marca", a.orbit_fabricante))
    if a.get("orbit_mpn") and a.orbit_mpn != l.item_code:
        ident.append(("Referência do fabricante", a.orbit_mpn))
    if a.get("orbit_ean"):
        ident.append(("EAN", a.orbit_ean))
    if sub:
        ident.append(("Pagamento", sub))
    if ident:
        grupos.append({"grupo": "Identificação" if not sub else "Condições", "itens": ident})
    caixa = _lista_html(a.get("orbit_o_que_vem_na_caixa"))
    return frappe._dict(texto=texto, destaques=destaques, rotulo_destaques="Inclui" if a.get("orbit_servico_portal") else "Destaques",
                        grupos=grupos, caixa=caixa)


def _nome_completo(l):
    """07-12-2026: o ERP guarda o nome do artigo até 140 caracteres; o nome inteiro está nos dados da loja
    (`orbit_dados_loja.titulo`). Na proposta vai sempre inteiro, se a linha ainda tiver o nome do artigo."""
    nome = l.item_name or ""
    if len(nome) < 135 or not l.item_code or not frappe.get_meta("Item").has_field("orbit_dados_loja"):
        return nome
    try:
        import json
        titulo = (json.loads(frappe.db.get_value("Item", l.item_code, "orbit_dados_loja") or "{}") or {}).get("titulo") or ""
    except (ValueError, TypeError, AttributeError):
        return nome
    titulo = " ".join(str(titulo).split())
    return titulo if len(titulo) > len(nome) and titulo.startswith(" ".join(nome.split())[:120]) else nome


def _imagem(url):
    if not url:
        return None
    if re.search(r"\.webp(?:$|\?)", url, re.I):
        return _webp_em_jpeg(url)
    if url.startswith("/"):
        return frappe.utils.get_url(url)
    return url if _responde(url) else None


def _webp_em_jpeg(url):
    """18-12-2026: o wkhtmltopdf não desenha WebP (a caixa da imagem saía vazia). Ficheiro do Orbit ou de fora,
    converte-se para JPEG e vai embutido; a conversão fica 1 dia em cache."""
    import base64
    import hashlib
    c = frappe.cache()
    chave = "orbit:pdf-webp:" + hashlib.sha1(url.encode()).hexdigest()
    feito = c.get_value(chave)
    if feito:
        return feito
    try:
        if url.startswith("/files/"):
            with open(frappe.get_site_path("public", url.split("?")[0].lstrip("/")), "rb") as f:
                dados = f.read()
        elif url.startswith("/"):
            return None   # privados não vão para o PDF
        else:
            if not _responde(url):
                return None
            import requests
            r = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0 (compatible; StratechnaOrbit/1.0)"})
            if not r.ok:
                return None
            dados = r.content
        from orbit.inventario.imagens import webp_para_jpeg
        uri = "data:image/jpeg;base64," + base64.b64encode(webp_para_jpeg(dados)).decode()
    except Exception:
        frappe.log_error(title="orbit.propostas.imagem-webp")
        return None
    c.set_value(chave, uri, expires_in_sec=86400)
    return uri


def _responde(url) -> bool:
    """04-12-2026: o gerador do PDF esperava sem fim por imagens de sites pendurados (arnox.jfusados.com) e a
    pré-visualização caía. Uma imagem de fora só entra se o site responder em 4 s; a resposta fica 1 h em cache,
    e um site em baixo (também o marcado pela cópia das imagens, orbit/inventario/imagens.py) sai de todas."""
    from urllib.parse import urlparse
    import requests
    host = urlparse(url).netloc
    c = frappe.cache()
    if c.get_value(f"orbit:img-site-falha:{host}"):
        return False
    chave = "orbit:pdf-img:" + url[:300]
    guardado = c.get_value(chave)
    if guardado is not None:
        return guardado == "1"
    try:
        r = requests.get(url, timeout=(4, 4), stream=True, headers={"User-Agent": "Mozilla/5.0 (Orbit; PDF)"})
        ok = r.status_code < 400
        r.close()
    except (requests.ConnectionError, requests.Timeout):
        c.set_value(f"orbit:img-site-falha:{host}", "pdf", expires_in_sec=3600)
        return False
    except Exception:
        ok = False
    c.set_value(chave, "1" if ok else "0", expires_in_sec=3600)
    return ok


def _luz(cor: str) -> float:
    """Luminância relativa (0 escuro … 1 claro) de #rrggbb."""
    try:
        r, g, b = (int(cor.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (ValueError, IndexError):
        return 0.0
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _escurecer(cor: str, fator: float = 0.62) -> str:
    try:
        r, g, b = (int(cor.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        return _COR
    return "#%02x%02x%02x" % (int(r * fator), int(g * fator), int(b * fator))


def _digitos(numero):
    """9 dígitos portugueses passam a +351; devolve só os algarismos com o indicativo."""
    d = re.sub(r"\D", "", numero or "")
    if len(d) == 9 and d[0] in "923":
        d = "351" + d
    return d


def _fone(numero):
    d = _digitos(numero)
    if d.startswith("351") and len(d) == 12:
        return f"+351 {d[3:6]} {d[6:9]} {d[9:]}"
    return (numero or "").strip()


def _contactos(m, email, site, morada):
    """27-11-2026 (Vítor): no rodapé todos os dados com ligação e o WhatsApp da marca à parte."""
    wa = _digitos(m.get("orbit_whatsapp")) if m else ""
    tels = []
    for t in re.split(r"[·,;/|]+", (m.get("orbit_telefones") if m else None) or ""):
        d = _digitos(t)
        if len(d) >= 9 and d != wa and d not in [x["d"] for x in tels]:
            tels.append({"d": d, "texto": _fone(t), "href": "tel:+" + d})
    s = (site or "").strip()
    return {
        "tels": tels,
        "whatsapp": {"texto": _fone(wa), "href": "https://wa.me/" + wa} if wa else None,
        "email_href": ("mailto:" + email) if email else "",
        "site_href": (s if s.startswith("http") else "https://" + s) if s else "",
        "site_texto": re.sub(r"^https?://(www\.)?", "", s).rstrip("/"),
        # 04-12-2026: sem codificar — o wkhtmltopdf codifica o endereço outra vez («%2C» saía «%252C» no mapa)
        "morada_href": _mapa(morada),
    }


# 04-12-2026 (Vítor): ícones de telefone, WhatsApp, email e site antes de cada contacto (Material Icons, Apache 2.0;
# WhatsApp do Simple Icons, CC0), na cor do texto onde aparecem. SVG em data URI — o wkhtmltopdf desenha-o nítido.
_ICONES = {
    "tel": "M6.62 10.79c1.44 2.83 3.76 5.14 6.59 6.59l2.2-2.2c.27-.27.67-.36 1.02-.24 1.12.37 2.33.57 3.57.57.55 0 1 .45 1 1V20c0 .55-.45 1-1 1-9.39 0-17-7.61-17-17 0-.55.45-1 1-1h3.5c.55 0 1 .45 1 1 0 1.25.2 2.45.57 3.57.11.35.03.74-.25 1.02l-2.2 2.2z",
    "whatsapp": "M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z",
    "email": "M20 4H4c-1.1 0-1.99.9-1.99 2L2 18c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 4l-8 5-8-5V6l8 5 8-5v2z",
    "morada": "M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7zm0 9.5c-1.38 0-2.5-1.12-2.5-2.5s1.12-2.5 2.5-2.5 2.5 1.12 2.5 2.5-1.12 2.5-2.5 2.5z",
    "site": "M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zm6.93 6h-2.95c-.32-1.25-.78-2.45-1.38-3.56 1.84.63 3.37 1.91 4.33 3.56zM12 4.04c.83 1.2 1.48 2.53 1.91 3.96h-3.82c.43-1.43 1.08-2.76 1.91-3.96zM4.26 14C4.1 13.36 4 12.69 4 12s.1-1.36.26-2h3.38c-.08.66-.14 1.32-.14 2 0 .68.06 1.34.14 2H4.26zm.82 2h2.95c.32 1.25.78 2.45 1.38 3.56-1.84-.63-3.37-1.9-4.33-3.56zm2.95-8H5.08c.96-1.66 2.49-2.93 4.33-3.56C8.81 5.55 8.35 6.75 8.03 8zM12 19.96c-.83-1.2-1.48-2.53-1.91-3.96h3.82c-.43 1.43-1.08 2.76-1.91 3.96zM14.34 14H9.66c-.09-.66-.16-1.32-.16-2 0-.68.07-1.35.16-2h4.68c.09.65.16 1.32.16 2 0 .68-.07 1.34-.16 2zm.25 5.56c.6-1.11 1.06-2.31 1.38-3.56h2.95c-.96 1.65-2.49 2.93-4.33 3.56zM16.36 14c.08-.66.14-1.32.14-2 0-.68-.06-1.34-.14-2h3.38c.16.64.26 1.31.26 2s-.1 1.36-.26 2h-3.38z",
}


def _icones(cor):
    import base64
    return {k: "data:image/svg+xml;base64," + base64.b64encode(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24"><path fill="{cor}" d="{d}"/></svg>'.encode()).decode()
        for k, d in _ICONES.items()}


def _mapa(morada):
    """Ligação ao Google Maps. Sem codificar — o wkhtmltopdf codifica o endereço outra vez («%2C» saía «%252C»)."""
    texto = re.sub(r"<[^>]+>", " ", re.sub(r"<br\s*/?>", ", ", morada or ""))
    palavras = re.sub(r"[,;()/]", " ", texto).split()
    return ("https://www.google.com/maps/search/?api=1&query=" + "+".join(palavras)) if palavras else ""


def _um_tel(numero):
    d = _digitos(numero)
    return [{"d": d, "texto": _fone(numero), "href": "tel:+" + d}] if len(d) >= 9 else []


def _colunas(html):
    """27-11-2026 (Vítor): condições em letra pequena, numa só página, em duas colunas — divididas aqui pelas secções
    (<h4>), equilibradas pelo tamanho do texto (o wkhtmltopdf não faz colunas de texto de forma fiável)."""
    if not html:
        return ["", ""]
    partes = [x for x in re.split(r"(?=<h4)", html) if x.strip()]
    if len(partes) < 2:
        return [html, ""]
    tam = [len(re.sub(r"<[^>]+>", "", x)) for x in partes]
    total, soma, corte = sum(tam), 0, len(partes)
    for i, t in enumerate(tam):
        if soma + t / 2 > total / 2:
            corte = max(1, i)
            break
        soma += t
    return ["".join(partes[:corte]), "".join(partes[corte:])]


def _timbre(m):
    """Papel timbrado da marca (28-11-2026, U3): ficheiro no disco do site e margens da área livre, ou None.
    O PDF sai sem faixas; `orbit.propostas.timbre` assenta depois cada página sobre a imagem."""
    if not m or m.get("orbit_aspecto") != "Papel timbrado" or not m.get("orbit_papel_timbrado"):
        return None
    url = m.orbit_papel_timbrado
    if url.startswith("/private/files/"):
        caminho = frappe.get_site_path(url.lstrip("/"))
    elif url.startswith("/files/"):
        caminho = frappe.get_site_path("public", url.lstrip("/"))
    else:
        caminho = None
    if not caminho or not __import__("os").path.exists(caminho):
        return None
    num = [flt(x) for x in re.findall(r"\d+(?:\.\d+)?", m.get("orbit_timbre_margens") or "")][:4]
    topo, direita, fundo, esquerda = num + [52, 16, 32, 24][len(num):]
    return frappe._dict({"ficheiro": caminho, "topo": topo, "direita": direita, "fundo": fundo, "esquerda": esquerda})


def _marca(doc):
    nome = doc.get("orbit_marca")
    m = frappe.get_cached_doc("Brand", nome) if nome and frappe.db.exists("Brand", nome) else None
    empresa = frappe.get_cached_doc("Company", doc.company) if doc.company else None
    cor = (m.get("orbit_cor") if m else None) or _COR
    clara = _luz(cor) > 0.35   # laranja, amarelo…: texto branco por cima não se lê
    cor_texto = "#1d2329" if clara else "#ffffff"
    d = frappe._dict({
        "nome": (m.name if m else (empresa.company_name if empresa else "")),
        "cor_texto": cor_texto,
        "cor_letra": _escurecer(cor) if clara else cor,   # títulos pequenos e referências sobre o branco
        "logo": _imagem(m.image) if m and m.image else None,
        "cor": cor,
        "morada": (m.get("orbit_morada") if m else None) or "",
        "nif": (m.get("orbit_nif") if m else None) or (empresa.tax_id if empresa else ""),
        "empresa": empresa.company_name if empresa else "",
        "telefones": (m.get("orbit_telefones") if m else None) or "",
        "email": (m.get("orbit_email") if m else None) or (empresa.email if empresa else ""),
        "site": (m.get("orbit_site") if m else None) or "",
        "iban": (m.get("orbit_iban") if m else None) or "",
        "condicoes": (m.get("orbit_condicoes") if m else None) or "",
        "condicoes_colunas": _colunas((m.get("orbit_condicoes") if m else None) or ""),
        "timbre": _timbre(m),
        "disposicao": (m.get("orbit_disposicao") if m else None) or "Produto a produto",
        "sem_montagem": bool(m and cint(m.get("orbit_sem_montagem"))),
        "portes_regra": bool(m and (flt(m.get("orbit_portes_gratis_acima")) > 0 or flt(m.get("orbit_portes_valor")) > 0)),
        "portes_minimo": _eur(m.get("orbit_portes_gratis_acima")) if m and flt(m.get("orbit_portes_gratis_acima")) else "",
        "portes_zona": (m.get("orbit_portes_zona") if m else None) or "",
        "ligacoes": _contactos(m, (m.get("orbit_email") if m else None) or (empresa.email if empresa else ""),
                               (m.get("orbit_site") if m else None) or "", (m.get("orbit_morada") if m else None) or ""),
    })
    d.ligacoes["ic_rodape"] = _icones(cor_texto)      # sobre a faixa da cor da marca
    d.ligacoes["ic"] = _icones(d.cor_letra)           # sobre o branco (caixa «DE», nota das condições)
    return d


def proposta(doc):
    from orbit.propostas import subscricao as S
    marca = _marca(doc)
    modo = doc.get("orbit_transporte_modo") or "Por produto"
    linhas, n, letra = [], 0, 0
    motivos_linhas = {}   # 04-12-2026: motivos das linhas isentas pelo modelo de IVA do artigo
    for l in doc.items or []:
        if l.get("orbit_de"):
            continue
        if l.is_alternative:
            letra += 1
            numero = f"{n}{chr(64 + letra)}"
        else:
            n, letra = n + 1, 0
            numero = str(n)
        extras = []
        if modo == "Por produto":
            for rotulo, v in (("Transporte", l.get("orbit_transporte")), ("Montagem", l.get("orbit_montagem"))):
                if (rotulo == "Montagem" and marca.sem_montagem) or (rotulo == "Transporte" and marca.portes_regra):
                    continue
                if flt(v) > 0:
                    extras.append(frappe._dict(rotulo=rotulo, valor=_eur(v)))
        taxa = taxa_iva(doc, l)
        motivo_l = motivo_da_linha(l) if not flt(taxa) else ""
        if motivo_l:
            motivos_linhas.setdefault(motivo_l, texto_motivo(motivo_l))
        # 08-12-2026 (Vítor): desconto por linha — mostra o preço de tabela e o desconto; o total já vem com ele
        desc = flt(l.get("discount_percentage"))
        base = flt(l.rate)
        if 0 < desc < 100:
            base = flt(l.price_list_rate) if flt(l.price_list_rate) and abs(flt(l.price_list_rate) * (1 - desc / 100) - flt(l.rate)) < 0.011 \
                else flt(l.rate) / (1 - desc / 100)
        elif desc >= 100:
            base = flt(l.price_list_rate)
        per = l.get("orbit_periodicidade") if l.get("orbit_periodicidade") in S.CICLOS else ""
        sub_txt = ""
        if per:
            comp, inc = cint(l.get("orbit_compromisso")) or 12, cint(l.get("orbit_meses_incluidos"))
            sub_txt = f"{per.lower()}, compromisso de {comp} meses" + (f", os primeiros {inc} meses incluídos" if inc else "")
        linhas.append(frappe._dict({
            "ciclo": per, "por": S.POR.get(per, ""), "subscricao": sub_txt,
            "desde": f"a partir do {cint(l.get('orbit_meses_incluidos')) + 1}.º mês" if per and cint(l.get("orbit_meses_incluidos")) else "",
            "ficha": _ficha(l, sub_txt.capitalize() if sub_txt else ""),
            "desconto": (f"{desc:g}".replace(".", ",") + " %") if desc > 0 else "",
            "preco_tabela": _eur(base),
            "numero": numero, "alternativa": bool(l.is_alternative), "de": str(n),
            "imagem": _imagem(l.image), "referencia": l.item_code, "nome": _nome_completo(l),
            "descricao": _resumo(l.description, l.item_name),
            "caracteristicas": _caracteristicas(l.get("orbit_caracteristicas")),
            "qtd": (f"{flt(l.qty):g}".replace(".", ",")), "unidade": l.uom,
            "preco": _eur(l.rate), "total": _eur(l.amount), "iva": _taxa(taxa),
            # 04-12-2026: linha isenta pelo modelo de IVA do artigo (ex.: usado no regime da margem, M13); por baixo do
            # preço sempre «Isento IVA» (Vítor) — a menção do regime fica na nota do fim (notas_iva)
            "motivo": motivo_l, "iva_rotulo": "Isento IVA" if motivo_l
            else "IVA " + _taxa(taxa),
            "observacoes": l.get("orbit_observacoes") or "", "extras": extras,
            "resumo": (l.get("orbit_resumo") or "").strip() or _resumo(l.description, l.item_name, 110),
            "servico": not l.image and not (l.get("orbit_caracteristicas") or "").strip(),
            "fabricante": frappe.db.get_value("Item", l.item_code, "orbit_fabricante")
            if l.item_code and frappe.get_meta("Item").has_field("orbit_fabricante") else "",
        }))

    soma = lambda f: sum(flt(l.amount) for l in doc.items or [] if f(l) and not l.is_alternative)
    equipamentos = soma(lambda l: not l.get("orbit_de"))
    transporte = soma(lambda l: l.get("orbit_de") and l.item_code == "TRANSPORTE")
    montagem = soma(lambda l: l.get("orbit_de") and l.item_code == "MONTAGEM")
    ivas = []
    for t in doc.get("taxes") or []:
        if flt(t.tax_amount):
            rotulo = f"IVA {_taxa(t.rate)}" if t.charge_type == "On Net Total" and flt(t.rate) else (t.description or "")
            ivas.append(frappe._dict(rotulo=rotulo, valor=_eur(t.tax_amount)))
    from orbit.propostas import textos_servicos as TS
    servicos = TS.so_servicos(doc)       # 07-12-2026: orçamento formal só de serviços
    if servicos:
        marca = frappe._dict(marca)
        marca.condicoes = TS.CONDICOES
        marca.condicoes_colunas = _colunas(TS.CONDICOES)
    portes = None
    if marca.portes_regra and modo != "Não incluir" and not servicos:
        incluidos = not transporte
        portes = frappe._dict({
            "nome": "Portes de envio" + (f" — {marca.portes_zona}" if marca.portes_zona else ""),
            "sub": (f"Incluídos em encomendas a partir de {marca.portes_minimo} (com IVA)" if marca.portes_minimo
                    else ""),
            "valor": "incluídos" if incluidos else _eur(transporte),
        })
    total_com = doc.rounded_total if flt(doc.rounded_total) and not cint(doc.disable_rounded_total) else doc.grand_total
    validade = ""
    if doc.valid_till and doc.transaction_date:
        dias = (frappe.utils.getdate(doc.valid_till) - frappe.utils.getdate(doc.transaction_date)).days
        validade = f"{dias} dias, até {formatdate(doc.valid_till, 'dd-MM-yyyy')}"

    sr = S.resumo(doc)
    subs = None
    if sr["tem"]:
        subs = frappe._dict({
            "unico": _eur(sr["unico"]), "ha_unico": bool(sr["unico"]), "hoje": _eur(sr["hoje"]),
            "hoje_iva": _eur(sr["hoje_iva"]),
            "ciclos": [frappe._dict(c, valor=_eur(c["valor"])) for c in sr["ciclos"]],
            "meses": sr["compromisso_meses"], "total": _eur(sr["total_compromisso"]),
            "total_iva": _eur(sr["total_compromisso_iva"]), "iva": _eur(sr["total_compromisso_iva"] - sr["total_compromisso"]),
        })
    return frappe._dict({
        "subs": subs,
        "marca": marca, "linhas": linhas, "modo": modo, "ha_desconto": any(x.desconto for x in linhas), "ha_imagens": any(x.imagem for x in linhas),
        "equipamentos": _eur(equipamentos), "transporte": _eur(transporte), "montagem": _eur(montagem),
        "tem_transporte": modo != "Não incluir" and (transporte or montagem),
        "desconto": _eur(doc.discount_amount) if flt(doc.discount_amount) else None,
        "sem_iva": _eur(doc.net_total), "ivas": ivas,
        # 04-12-2026: só linhas isentas (ex.: todas no regime da margem) — não há IVA a acrescentar, o total é final
        "rotulo_total": "Total" if motivos_linhas and not flt(doc.total_taxes_and_charges) else "Total sem IVA",
        "notas_iva": [f"{c} — {t}" + (": preço final, sem IVA discriminado." if c == "M13" else ".")
                      for c, t in motivos_linhas.items()], "com_iva": _eur(total_com),
        "mostrar_iva": cint(doc.get("orbit_mostrar_iva")) == 1,
        "data": formatdate(doc.transaction_date, "dd-MM-yyyy"), "validade": validade,
        "comercial": frappe.db.get_value("User", doc.owner, "full_name") if doc.owner else "",
        "anexar": cint(doc.get("orbit_anexar_condicoes")) == 1 and bool(frappe.utils.strip_html(marca.condicoes).strip()),
        # 24-11-2026: layout novo
        "imprimir_total": doc.get("orbit_imprimir_total") is None or cint(doc.get("orbit_imprimir_total")) == 1,
        "versao": doc.get("orbit_versao") or "",
        "outras": _outras_versoes(doc),
        "valido_ate": formatdate(doc.valid_till, "dd-MM-yyyy") if doc.valid_till else "",
        "telefone_comercial": frappe.db.get_value("User", doc.owner, "mobile_no") if doc.owner else "",
        # 04-12-2026 (Vítor): também os contactos do cliente com ligação (telemóvel; o fixo só se não houver telemóvel)
        "cliente_morada_href": _mapa(doc.get("address_display")),
        "cliente_tels": _um_tel(doc.get("contact_mobile") or doc.get("contact_phone") or ""),
        "tels_comercial": _um_tel(frappe.db.get_value("User", doc.owner, "mobile_no") if doc.owner else ""),
        "email_comercial": doc.owner if doc.owner and "@" in doc.owner and doc.owner != "Administrator" else "",
        # 30-11-2026: disposição «Resumo e fichas em anexo» (maqueta v2)
        "resumo": marca.disposicao == "Resumo e fichas em anexo",
        "assunto": (doc.get("orbit_assunto") or "").strip(),
        "portes": portes,
        "rotulo_prazo": "PRAZO DE EXECUÇÃO" if servicos else "PRAZO DE ENTREGA",
        "titulo_condicoes": "Condições gerais" if servicos else "Condições gerais de venda",
        "ha_transporte": bool(transporte) and modo != "Não incluir",
        "tem_montagem": bool(montagem) and not marca.sem_montagem,
        "ao_cuidado": _ao_cuidado(doc),
        "pedido": (doc.get("orbit_pedido") or "").strip(),
        "resposta": _resposta(doc),
        "nao_incluido": [x.strip().lstrip("•-– ").strip() for x in (doc.get("orbit_nao_incluido") or "").splitlines()
                         if x.strip()],
        "fichas": [l for l in linhas if not l.servico],
    })


_SELOS = {"Cumpre": "ok", "Equivalente": "ok", "A confirmar": "conf", "Não incluído": "nao"}


def _resposta(doc):
    """Linhas da resposta à listagem, já com os títulos de grupo intercalados."""
    out, grupo = [], None
    for r in doc.get("orbit_resposta") or []:
        g = (r.get("grupo") or "").strip()
        if g and g != grupo:
            out.append(frappe._dict(titulo=g))
            grupo = g
        out.append(frappe._dict(pedido=r.pedido or "", proposta=(r.proposta or "").strip() or "—",
                                situacao=r.situacao or "", selo=_SELOS.get(r.situacao, "nao")))
    return out


def _ao_cuidado(doc):
    """«Exma. Senhora Ilda Neves — Serviços Administrativos»: o tratamento, o nome do contacto e o cargo dele.
    18-12-2026 (Vítor): «A/C Exmo. Senhor/a», como na saudação; o nome também vem do contacto quando o ecrã
    novo não preencheu o contact_display (ORC-ARX-2026-00002 saía sem ninguém ao cuidado)."""
    nome = (doc.get("contact_display") or "").strip()
    if not nome and doc.get("contact_person") and frappe.db.exists("Contact", doc.contact_person):
        nome = " ".join(x for x in frappe.db.get_value("Contact", doc.contact_person, ["first_name", "last_name"]) or [] if x).strip()
    if not nome or nome == (doc.customer_name or doc.party_name) or "@" in nome:
        return ""
    try:
        from orbit.propostas.versoes import _caixa_que_envia, _do_portal
        g = _do_portal(nome.split()[0], _caixa_que_envia(doc)).get("genero")
    except Exception:  # noqa: BLE001
        g = None
    nome = {"m": "Exmo. Senhor ", "f": "Exma. Senhora "}.get(g, "Exmo(a). Senhor(a) ") + nome
    if doc.get("contact_person"):
        cargo = frappe.db.get_value("Contact", doc.contact_person, "designation")
        if cargo and cargo not in nome:
            nome = f"{nome} — {cargo}"
    return nome


def _outras_versoes(doc):
    """As outras versões desta proposta (para a introdução dizer que também seguem, para comparação)."""
    base = doc.get("orbit_proposta_base") or doc.name
    if not doc.get("orbit_versao"):
        return []
    nomes = [base] + frappe.get_all("Quotation", filters={"orbit_proposta_base": base, "docstatus": ["<", 2]},
                                    pluck="name", order_by="orbit_versao asc")
    out = []
    for n in nomes:
        if n == doc.name:
            continue
        v = frappe.db.get_value("Quotation", n, "orbit_versao") or "A"
        out.append(frappe._dict(nome=n, versao=v))
    return out


def orbit_proposta(doc):
    """O nome que o modelo de impressão usa (hooks.jinja exporta a função pelo nome dela)."""
    return proposta(doc)
