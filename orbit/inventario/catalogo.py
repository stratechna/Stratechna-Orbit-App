"""Produtos de um site em modo catálogo, a partir das fichas do Orbit (29-12-2026, docs/PLANO-WEBSITE-ARNOX.md W3).

Serve marcas que não têm feed do importador (a Arnox): o produto monta-se com o texto do artigo da marca e com as
medidas, características e imagem do artigo do fabricante (`orbit_ficha_origem`). Segue para a loja por pedidos
assinados (encomendas_loja.pedir), sem passar pelo portal nem pela chave do importador.

Regras:
- só artigos da marca do canal (comparação exacta: um artigo sem marca NÃO entra);
- nunca leva preços, custos, quantidades, fornecedores nem o artigo de origem;
- «Por rever» → rascunho; «Aprovada» → publicado; sem estado → não vai;
- um valor igual em mais de metade das fichas do mesmo fabricante é tratado como valor por omissão e não segue.
"""
import hashlib
import json
import re
from collections import Counter

import frappe
from frappe.utils import flt, now_datetime

ESTADOS = ("Por rever", "Aprovada")
LOTE = 8
REPETIDO_MIN, REPETIDO_PARTE = 20, 0.5
NOMES = {"pa_peso": "Peso", "pa_potencia": "Potência", "pa_kcal_h": "Potência térmica (kcal/h)"}
CODIGO = re.compile(r"\b\d{1,3}\.\d{5,8}\b")          # «43.000464»: prefixo do fornecedor + número interno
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
    return {c for c, n in conta.items() if n >= REPETIDO_MIN and n > REPETIDO_PARTE * total[c[0]]}


def ficha(a: dict, o: dict, em_armazem: bool, suspeitos: set, base: str) -> tuple:
    """(produto para o site, o que falta rever)."""
    rever, fab = [], o.get("orbit_fabricante") or ""
    med = [int(round(flt(o.get(c)) * 10)) for c in ("orbit_largura", "orbit_comprimento", "orbit_altura")]
    if not all(med):
        rever.append("faltam medidas do fabricante")
    m = DIMENSAO.search(" ".join(linhas(a.get("orbit_descricao_curta"))))
    if m and all(med) and sorted(map(int, m.groups())) != sorted(med):
        rever.append(f"medidas do artigo ({'×'.join(m.groups())}) diferentes das do fabricante ({'×'.join(map(str, med))})")
    ats = {}
    for k, v in {**atributos(o.get("orbit_atributos")), **atributos(o.get("orbit_atributos_locais"))}.items():
        if (fab, k, v) in suspeitos:
            rever.append(f"{NOMES.get(k, k)} «{v}» repetido em quase todas as fichas do fabricante: não enviado")
        elif not k.lower().startswith("dimens") and k != "pa_peso":
            ats[NOMES.get(k, k.replace("pa_", "").replace("_", " ").capitalize() if k.startswith("pa_") else k)] = v
    peso = flt(o.get("weight_per_unit"))
    if (fab, "weight_per_unit", peso) in suspeitos:
        peso = 0
    titulo = re.sub(r"\s+", " ", CODIGO.sub("", a.get("item_name") or "")).strip(" -–")
    curta, longa = limpar(a.get("orbit_descricao_curta")), limpar(a.get("description"))
    if not longa or longa == [titulo]:
        rever.append("falta a descrição")
    img = o.get("image") or ""
    if not img.startswith("/files/"):
        img = ""
        rever.append("falta a imagem do fabricante")
    return ({"ref": a["name"], "titulo": titulo, "marca": fab, "categoria": o.get("item_group") or "",
             "curta": curta[:8], "descricao": longa[:20], "largura": med[0], "profundidade": med[1], "altura": med[2],
             "peso": peso, "atributos": ats, "imagem": base + img if img else "", "em_armazem": bool(em_armazem),
             "aprovada": a.get("orbit_ficha_estado") == "Aprovada"}, rever)


def assinatura(p: dict) -> str:
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]


def montar(canal) -> tuple:
    """(produtos, {artigo: a rever}) do canal. Só lê."""
    if not canal.marca:
        frappe.throw("O canal em modo catálogo precisa de uma marca.")
    artigos = frappe.get_all("Item", filters={"brand": canal.marca, "disabled": 0, "orbit_ficha_estado": ["in", ESTADOS]},
                             fields=["name", "brand", "item_name", "description", "orbit_descricao_curta",
                                     "orbit_ficha_estado", "orbit_ficha_origem"], order_by="name")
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
        p, r = ficha(a, origem.get(a.orbit_ficha_origem) or {}, a.name in com_stock, suspeitos, base)
        if not a.orbit_ficha_origem:
            r.insert(0, "sem artigo do fabricante associado")
        produtos.append(p)
        rever[a.name] = "\n".join(dict.fromkeys(r))
    return produtos, rever


def enviar(nome: str) -> dict:
    """Leva ao site só o que mudou; o que deixou de ir passa a rascunho. Travão: não retira mais de 10 % de uma vez."""
    from orbit.inventario.encomendas_loja import pedir
    canal = frappe.get_doc("Canal de Venda", nome)
    if not canal.catalogo_ligado:
        return {"ok": False, "erro": "o canal não está em modo catálogo"}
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
