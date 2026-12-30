"""Produtos de um site em modo catálogo, a partir das fichas do Orbit (29-12-2026, docs/PLANO-WEBSITE-ARNOX.md W3).

Serve marcas que não têm feed do importador (a Arnox): o produto monta-se com o texto do artigo da marca e com as
medidas, características e imagem do artigo do fabricante (`orbit_ficha_origem`). Segue para a loja por pedidos
assinados (encomendas_loja.pedir), sem passar pelo portal nem pela chave do importador.

Regras:
- só artigos da marca do canal (comparação exacta: um artigo sem marca NÃO entra);
- nunca leva preços, custos, quantidades, fornecedores nem o artigo de origem;
- «Por rever» → rascunho; «Aprovada» → publicado; sem estado → não vai;
- com «Descrição no site» preenchida, a ficha sai só dos campos «no site» do artigo; sem ela, monta-se com o texto do
  artigo e os dados do artigo do fabricante;
- um valor igual em mais de metade das fichas do mesmo fabricante é tratado como valor por omissão e não segue.
"""
import hashlib
import json
import re
import time
from collections import Counter

import frappe
from frappe.utils import flt, now_datetime

ESTADOS = ("Por rever", "Aprovada")
LOTE = 8
MAX_IMAGENS = 9                                       # além da principal
LIMITE_S = 200                                        # o trabalho de hora a hora pára aqui; o que faltar segue na passagem seguinte
PREPARADA = ("orbit_ficha_titulo", "orbit_ficha_curta", "orbit_ficha_descricao", "orbit_ficha_caracteristicas",
             "orbit_ficha_medidas", "orbit_ficha_familia", "orbit_ficha_marca", "orbit_ficha_imagem",
             "orbit_ficha_modelo", "orbit_ficha_imagens", "orbit_ficha_pesquisa")   # orbit_ficha_fornecedor fica de propósito de fora
REPETIDO_MIN, REPETIDO_PARTE = 20, 0.5
NOMES = {"pa_peso": "Peso", "pa_potencia": "Potência", "pa_kcal_h": "Potência térmica (kcal/h)"}
MEDIDAS_IGUAIS = 8                                    # as mesmas três medidas em tantas fichas, e diferentes das do artigo → não se usam
CODIGO = re.compile(r"\b\d{1,3}\.(?:\d{5,8}|[A-Z][A-Z0-9/-]{3,})\b")   # «43.000464», «43.FT7506E»: prefixo do fornecedor
CARACTERISTICA = re.compile(r"^([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ ]{2,28}):\s*(\S.{0,90})$")
DIMENSAO = re.compile(r"(\d{2,5})\s*[x×*]\s*(\d{2,5})\s*[x×*]\s*(\d{2,5})\s*mm", re.I)


def linhas(html: str) -> list:
    """O texto em linhas, sem marcação."""
    t = re.sub(r"(?i)<\s*(br|/p|/li|/div|/h\d)[^>]*>", "\n", html or "")
    t = re.sub(r"<[^>]+>", "", t).replace("&nbsp;", " ").replace("&amp;", "&")
    return [re.sub(r"\s+", " ", x).strip() for x in t.splitlines() if x.strip()]


def limpar(html: str) -> list:
    """Linhas que podem ir para o site: sem códigos internos nem a linha das medidas (vão nos campos próprios)."""
    out = []
    for x in linhas(html):
        x = CODIGO.sub("", x).strip(" -–:·")
        if x and not re.match(r"(?i)dim(ens[õo]es|\.)?\s*[:(]", x):
            out.append(x)
    return out


def atributos(texto: str) -> dict:
    d = {}
    for x in (texto or "").splitlines():
        k, sep, v = x.partition(":")
        if sep and k.strip() and v.strip():
            d[k.strip()] = v.strip()
    return d


def repetidos(fichas: list) -> set:
    """{(fabricante, campo, valor)} que aparecem em mais de metade das fichas do fabricante."""
    total, conta = Counter(), Counter()
    for f in fichas:
        fab = f.get("orbit_fabricante")
        total[fab] += 1
        for k, v in {**atributos(f.get("orbit_atributos")), **atributos(f.get("orbit_atributos_locais"))}.items():
            conta[(fab, k, v)] += 1
        if flt(f.get("weight_per_unit")):
            conta[(fab, "weight_per_unit", flt(f.get("weight_per_unit")))] += 1
    iguais = Counter((f.get("orbit_fabricante"), "medidas", medidas(f)) for f in fichas if all(medidas(f)))
    return {c for c, n in conta.items() if n >= REPETIDO_MIN and n > REPETIDO_PARTE * total[c[0]]} \
        | {c for c, n in iguais.items() if n >= MEDIDAS_IGUAIS}


def medidas(f: dict) -> tuple:
    """(largura, profundidade, altura) em mm."""
    return tuple(int(round(flt(f.get(c)) * 10)) for c in ("orbit_largura", "orbit_comprimento", "orbit_altura"))


def ficha(a: dict, o: dict, em_armazem: bool, suspeitos: set, base: str) -> tuple:
    """(produto para o site, o que falta rever)."""
    rever, fab, med = [], o.get("orbit_fabricante") or "", medidas(o)
    m = DIMENSAO.search(" ".join(linhas(a.get("orbit_descricao_curta"))))
    do_artigo = tuple(map(int, m.groups())) if m else ()
    if do_artigo and sorted(do_artigo) != sorted(med):
        if not all(med) or (fab, "medidas", med) in suspeitos:   # a ficha do fabricante está por preencher ou com o valor de origem
            rever.append(f"medidas do artigo ({'×'.join(map(str, do_artigo))}): as do fabricante faltam ou repetem-se noutras fichas")
            med = do_artigo
        else:
            rever.append(f"medidas do artigo ({'×'.join(map(str, do_artigo))}) diferentes das do fabricante ({'×'.join(map(str, med))})")
    elif not all(med):
        rever.append("faltam as medidas")
    ats, fora = {}, []
    for k, v in {**atributos(o.get("orbit_atributos")), **atributos(o.get("orbit_atributos_locais"))}.items():
        nome = NOMES.get(k, k.replace("pa_", "").replace("_", " ").capitalize() if k.startswith("pa_") else k)
        if (fab, k, v) in suspeitos:
            fora.append(f"{nome} {v}")
        elif not re.match(r"(?i)(dimens|largura|altura|profundidade|comprimento|peso)", nome):
            ats[nome] = v
    peso = flt(o.get("weight_per_unit"))
    if (fab, "weight_per_unit", peso) in suspeitos:
        peso = 0
    if fora:
        rever.append("valores iguais em quase todas as fichas do fabricante, não enviados: " + "; ".join(fora))
    titulo = re.sub(r"\s+", " ", CODIGO.sub("", a.get("item_name") or "")).strip(" -–")
    texto = []
    for x in dict.fromkeys(limpar(a.get("orbit_descricao_curta")) + limpar(a.get("description"))):
        c = CARACTERISTICA.match(x)
        if c:
            ats[c.group(1).strip()] = c.group(2).strip()   # «Potência: 9 kW» do artigo vale mais do que o atributo do feed
        elif x.casefold() != titulo.casefold():
            texto.append(x)
    if not texto:
        rever.append("falta a descrição")
    img = o.get("image") or ""
    if not img.startswith("/files/"):
        img = ""
        rever.append("falta a imagem do fabricante")
    return ({"ref": ref_site(a), "titulo": titulo, "marca": fab, "categoria": o.get("item_group") or "",
             "curta": texto[:1], "descricao": texto[1:20], "largura": med[0], "profundidade": med[1], "altura": med[2],
             "peso": peso, "atributos": ats, "imagem": base + img if img else "", "em_armazem": bool(em_armazem),
             "aprovada": a.get("orbit_ficha_estado") == "Aprovada"}, rever)


def preparada(a: dict, em_armazem: bool, base: str) -> dict:
    """O produto a partir dos campos «no site», já revistos no artigo."""
    m = [int(x) for x in re.findall(r"\d+", a.get("orbit_ficha_medidas") or "")][:3]
    med = m if len(m) == 3 else [0, 0, 0]
    fam = [x.strip() for x in (a.get("orbit_ficha_familia") or "").split(">") if x.strip()][:2]
    ats = atributos(a.get("orbit_ficha_caracteristicas"))
    peso = re.match(r"([\d.,]+)\s*kg$", ats.pop("Peso", "") or "")
    img = a.get("orbit_ficha_imagem") or ""
    outras = [x.strip() for x in (a.get("orbit_ficha_imagens") or "").splitlines() if x.strip().startswith("/files/")]
    return {"ref": ref_site(a), "modelo": a.get("orbit_ficha_modelo") or "", "pesquisa": a.get("orbit_ficha_pesquisa") or "",
            "imagens": [base + x for x in dict.fromkeys(outras) if x != img][:MAX_IMAGENS], "titulo": (a.get("orbit_ficha_titulo") or a.get("item_name") or "").strip(), "marca": a.get("orbit_ficha_marca") or "",
            "categoria": "", "familia": fam, "curta": linhas(a.get("orbit_ficha_curta"))[:2], "descricao": linhas(a.get("orbit_ficha_descricao"))[:20],
            "largura": med[0], "profundidade": med[1], "altura": med[2], "peso": flt(peso.group(1).replace(",", ".")) if peso else 0,
            "atributos": ats, "imagem": base + img if img.startswith("/files/") else "", "em_armazem": bool(em_armazem),
            "aprovada": a.get("orbit_ficha_estado") == "Aprovada"}


def ref_site(a: dict) -> str:
    """O código com que o artigo vai para o site: o «Código no site» (37.000340) ou, sem ele, o do artigo."""
    return (a.get("orbit_codigo_site") or "").strip() or a["name"]


def assinatura(p: dict) -> str:
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]


def montar(canal) -> tuple:
    """(produtos, {artigo: a rever}) do canal. Só lê."""
    if not canal.marca:
        frappe.throw("O canal em modo catálogo precisa de uma marca.")
    artigos = frappe.get_all("Item", filters={"brand": canal.marca, "disabled": 0, "orbit_ficha_estado": ["in", ESTADOS]},
                             fields=["name", "brand", "item_name", "description", "orbit_descricao_curta",
                                     "orbit_ficha_estado", "orbit_ficha_origem", *PREPARADA,
                                     *(["orbit_codigo_site"] if frappe.db.has_column("Item", "orbit_codigo_site") else [])], order_by="name")
    artigos = [a for a in artigos if a.brand == canal.marca]
    campos = ["name", "item_group", "image", "orbit_fabricante", "weight_per_unit", "orbit_largura", "orbit_comprimento",
              "orbit_altura", "orbit_atributos", "orbit_atributos_locais"]
    origem = {o.name: o for o in frappe.get_all("Item", filters={"name": ["in", [a.orbit_ficha_origem for a in artigos if a.orbit_ficha_origem] or [""]]}, fields=campos)}
    fabs = {o.orbit_fabricante for o in origem.values() if o.orbit_fabricante}
    suspeitos = repetidos(frappe.get_all("Item", filters={"orbit_fabricante": ["in", list(fabs) or [""]]}, fields=campos))
    armazens = [x.warehouse for x in canal.armazens]
    com_stock = set(frappe.db.sql_list("""select item_code from `tabBin` where warehouse in %s group by item_code
                                          having sum(actual_qty - reserved_qty) > 0""", (tuple(armazens),))) if armazens else set()
    base, produtos, rever = f"https://{frappe.local.site}", [], {}
    for a in artigos:
        if a.orbit_ficha_descricao:      # as dúvidas foram escritas ao preparar a ficha: não se tocam
            produtos.append(preparada(a, a.name in com_stock, base))
            continue
        p, r = ficha(a, origem.get(a.orbit_ficha_origem) or {}, a.name in com_stock, suspeitos, base)
        if not a.orbit_ficha_origem:
            r.insert(0, "sem artigo do fabricante associado")
        produtos.append(p)
        rever[a.name] = "\n".join(dict.fromkeys(r))
    return produtos, rever


def enviar(nome: str) -> dict:
    """Leva ao site só o que mudou; o que deixou de ir passa a rascunho. Travão: não retira mais de 10 % de uma vez."""
    canal = frappe.get_doc("Canal de Venda", nome)
    if not canal.get("catalogo_ligado"):
        return {"ok": False, "erro": "o canal não está em modo catálogo"}
    return enviar_canal(canal)


def enviar_canal(canal, limite: int = LIMITE_S) -> dict:
    from orbit.inventario.encomendas_loja import pedir
    inicio = time.monotonic()
    produtos, rever = montar(canal)
    actuais = dict(frappe.get_all("Item", filters={"name": ["in", list(rever) or [""]]}, fields=["name", "orbit_ficha_rever"], as_list=True))
    for n, t in rever.items():
        if (actuais.get(n) or "") != t:
            frappe.db.set_value("Item", n, "orbit_ficha_rever", t, update_modified=False)
    r = {"ok": True, "produtos": len(produtos), "criados": 0, "actualizados": 0, "exemplos": 0, "retirados": 0, "erros": []}
    cod, la = pedir(canal, "GET", "/orbit/catalogo")
    if cod != 200:
        r.update(ok=False, erros=[f"HTTP {cod}: {str(la.get('message'))[:200]}"])
        return _fechar(canal, r)
    no_site = la.get("produtos") or {}
    if isinstance(no_site, list):
        no_site = {}
    mudaram = [{**p, "assinatura": s} for p in produtos if no_site.get(p["ref"]) != (s := assinatura(p))]
    for i in range(0, len(mudaram), LOTE):
        if time.monotonic() - inicio > limite:
            r["por_enviar"] = len(mudaram) - i
            break
        cod, j = pedir(canal, "POST", "/orbit/catalogo", {"produtos": mudaram[i:i + LOTE]}, timeout=120)
        if cod != 200:
            r["erros"].append(f"lote {i // LOTE + 1}: HTTP {cod} {str(j.get('message'))[:160]}")
            if len(r["erros"]) >= 3:
                break
            continue
        for k in ("criados", "actualizados", "exemplos"):
            r[k] += int(j.get(k) or 0)
        r["erros"] += [str(e)[:200] for e in j.get("erros") or []]
    fora = sorted(set(no_site) - {p["ref"] for p in produtos})
    if fora and len(fora) > max(5, 0.1 * len(no_site)):
        r["erros"].append(f"{len(fora)} produtos deixaram de vir de uma vez: nenhum retirado, confirmar")
    elif fora:
        cod, j = pedir(canal, "POST", "/orbit/catalogo", {"retirar": fora}, timeout=60)
        r["retirados"] = int(j.get("retirados") or 0) if cod == 200 else 0
    r["ok"] = not r["erros"]
    return _fechar(canal, r)


def _fechar(canal, r: dict) -> dict:
    texto = "; ".join(f"{k}: {v}" for k, v in r.items() if k not in ("ok", "erros")) + ("; erros: " + " | ".join(r["erros"][:5]) if r["erros"] else "")
    if frappe.db.has_column("Canal de Venda", "catalogo_resumo"):
        frappe.db.set_value("Canal de Venda", canal.name, {"catalogo_ultimo_envio": now_datetime(), "catalogo_resumo": texto[:900]}, update_modified=False)
    frappe.db.commit()
    return r


def periodico():
    if not frappe.db.exists("DocType", "Canal de Venda") or not frappe.db.has_column("Canal de Venda", "catalogo_ligado"):
        return
    for nome in frappe.get_all("Canal de Venda", filters={"catalogo_ligado": 1}, pluck="name"):
        try:
            enviar(nome)
        except Exception:
            frappe.db.rollback()
            frappe.log_error(title=f"orbit.inventario.catalogo {nome}")
