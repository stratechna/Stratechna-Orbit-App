"""Stock › Alteração de preços em massa (pedido do Vítor a 09-12-2026).

Uma folha à maneira de uma folha de cálculo com os artigos: Código, SKU, Imagem principal, Título, Marca, Fabricante, Descrição e os quatro
preços (custo, PVP, preço de venda, preço de venda promocional). Só os preços se editam; cada célula grava-se logo.

Filtros como no Excel: em cada coluna, a lista dos valores (com os outros filtros aplicados) para marcar os que ficam.

Fórmulas: uma célula que começa por «=» calcula-se a partir dos preços da MESMA linha — letras das colunas (H custo,
I PVP, J venda, K promocional) ou nomes entre parêntesis rectos ([Custo], [PVP], [Venda], [Promo]), números com vírgula
ou ponto, + − * / ( ), % e as funções ARRED(x; casas), MIN(…), MAX(…). Grava-se o VALOR que dá (decisão de 09-12: o
preço não muda sozinho mais tarde). A mesma fórmula pode aplicar-se a todas as linhas filtradas.

Para onde vai cada preço: o importador é o centro (D16, 07-12). Um artigo que vem do importador (`orbit_chave_importador`)
manda o preço ao portal como preço fixado por produto (`/api/v1/orbit/importador/precos` → excepção «=valor» que nenhuma
sincronização repõe); o portal recalcula o produto e devolve os preços em vigor, que ficam logo na ficha e nas listas
de preços do Orbit (venda = lista do canal; custo = lista de compra). Um artigo só do Orbit grava-se só no Orbit.
Apagar uma célula de um artigo do importador = devolver esse preço à fórmula do fornecedor.
"""
from __future__ import annotations

import json
import re

import frappe
from frappe.utils import cint, flt, strip_html

from orbit.interface.api import _guarda

# chave → (campo do Item, rótulo, letra, editável, nome do preço no importador)
COLUNAS = [
    ("codigo", "name", "Código", "A", False, None),
    ("sku", "orbit_ref_feed", "SKU", "B", False, None),
    ("imagem", "image", "Imagem principal", "C", False, None),
    ("titulo", "item_name", "Título", "D", False, None),
    ("marca", "brand", "Marca", "E", False, None),
    ("fabricante", "orbit_fabricante", "Fabricante", "F", False, None),
    ("descricao", "description", "Descrição", "G", False, None),
    ("custo", "orbit_custo", "Preço de custo", "H", True, "custo"),
    ("pvp", "orbit_preco_pvp", "PVP", "I", True, "pvp"),
    ("venda", "orbit_preco_regular", "Preço de venda", "J", True, "regular"),
    ("promo", "orbit_preco_promocional", "Preço de venda promocional", "K", True, "promocional"),
]
COL = {c[0]: c for c in COLUNAS}
PRECOS = [c[0] for c in COLUNAS if c[4]]
NOMES = {"custo": "custo", "pvp": "pvp", "venda": "venda", "regular": "venda", "promo": "promo",
         "promocional": "promo", "precodecusto": "custo", "precodevenda": "venda"}
POR_PAGINA = 100
MAX_LOTE = 2000
VAZIO = "(vazio)"


def _pode_ler():
    _guarda()
    if not frappe.has_permission("Item", "read"):
        frappe.throw("Sem acesso aos artigos.", frappe.PermissionError)


def _pode_escrever():
    _pode_ler()
    if not frappe.has_permission("Item", "write"):
        frappe.throw("Sem permissão para mudar preços de artigos (precisa de «Gestor de artigos»).", frappe.PermissionError)


def _tem(campo):
    return campo == "name" or frappe.db.has_column("Item", campo)


def _expr_coluna(chave):
    campo = COL[chave][1]
    if chave == "imagem":
        return "IF(IFNULL(`image`, '') = '', 'Sem imagem', 'Com imagem')"
    if chave == "descricao":
        return "LEFT(IFNULL(`description`, ''), 400)"
    if not _tem(campo):
        return "NULL"
    return f"`{campo}`"


def _onde(filtros: dict, q: str | None, sem: str | None = None):
    """WHERE e valores. `sem` = a coluna cujo filtro se ignora (para a lista de valores dessa coluna, como no Excel)."""
    cond, vals = ["`disabled` IN (0, 1)"], {}
    if frappe.db.has_column("Item", "orbit_servico_portal"):
        cond.append("IFNULL(`orbit_servico_portal`, 0) = 0")   # serviços do portal: só leitura (F4 do funil único)
    for k, sel in (filtros or {}).items():
        if k not in COL or k == sem or not isinstance(sel, list):
            continue
        e = _expr_coluna(k)
        partes, n = [], 0
        reais = [v for v in sel if v != VAZIO]
        if reais:
            if k in PRECOS:
                nums = [flt(v) for v in reais]
                ph = []
                for v in nums:
                    n += 1; vals[f"f_{k}_{n}"] = v; ph.append(f"ROUND(IFNULL({e}, 0), 2) = ROUND(%(f_{k}_{n})s, 2)")
                partes.append("(" + " OR ".join(ph) + ")")
            else:
                n += 1; vals[f"f_{k}_{n}"] = tuple(reais); partes.append(f"{e} IN %(f_{k}_{n})s")
        if VAZIO in sel:
            partes.append(f"(IFNULL({e}, 0) = 0)" if k in PRECOS else f"IFNULL({e}, '') = ''")
        cond.append("(" + (" OR ".join(partes) or "1=0") + ")")
    if q:
        vals["q"] = f"%{q.strip()}%"
        alvo = ["`name`", "`item_name`"] + (["`orbit_ref_feed`"] if _tem("orbit_ref_feed") else [])
        cond.append("(" + " OR ".join(f"{c} LIKE %(q)s" for c in alvo) + ")")
    return " AND ".join(cond), vals


def _json(v, padrao):
    if not v:
        return padrao
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except ValueError:
        return padrao


def _num(v):
    return None if v in (None, "") or not flt(v) else round(flt(v), 4)


def _linha(r) -> dict:
    return {"name": r.name, "codigo": r.name, "sku": r.get("sku") or "", "imagem": r.get("image") or "",
            "titulo": r.item_name or "", "marca": r.get("marca") or "", "fabricante": r.get("fabricante") or "", "descricao": re.sub(r"\s+", " ", strip_html(r.get("description") or "")).strip()[:240],
            "custo": _num(r.get("custo")), "pvp": _num(r.get("pvp")), "venda": _num(r.get("venda")), "promo": _num(r.get("promo")),
            "importador": bool(r.get("chave")), "congelado": bool(cint(r.get("congelado"))), "desativado": bool(cint(r.disabled))}


def _selecionar(onde, vals, ordem="", limite=""):
    extra = {"sku": "orbit_ref_feed", "marca": "brand", "fabricante": "orbit_fabricante", "custo": "orbit_custo", "pvp": "orbit_preco_pvp", "venda": "orbit_preco_regular",
             "promo": "orbit_preco_promocional", "chave": "orbit_chave_importador", "congelado": "orbit_preco_congelado"}
    sel = ", ".join(f"`{c}` AS `{k}`" if _tem(c) else f"NULL AS `{k}`" for k, c in extra.items())
    return frappe.db.sql(f"""SELECT `name`, `item_name`, `image`, `description`, `disabled`, {sel}
                             FROM `tabItem` WHERE {onde} {ordem} {limite}""", vals, as_dict=True)


@frappe.whitelist()
def colunas():
    _pode_ler()
    return {"colunas": [{"chave": c[0], "rotulo": c[2], "letra": c[3], "editavel": c[4]} for c in COLUNAS],
            "pode_escrever": bool(frappe.has_permission("Item", "write")), "por_pagina": POR_PAGINA}


@frappe.whitelist()
def linhas(filtros=None, q=None, ordem=None, pagina=0):
    _pode_ler()
    filtros = _json(filtros, {})
    onde, vals = _onde(filtros, q)
    o = _json(ordem, {}) if ordem else {}
    col, desc = (o.get("coluna") or "codigo"), bool(o.get("desc"))
    expr = _expr_coluna(col) if col in COL else "`name`"
    por_ordem = f"ORDER BY {expr} IS NULL, {expr} {'DESC' if desc else 'ASC'}, `name`"
    total = frappe.db.sql(f"SELECT COUNT(*) FROM `tabItem` WHERE {onde}", vals)[0][0]
    p = max(0, cint(pagina))
    rs = _selecionar(onde, vals, por_ordem, f"LIMIT {POR_PAGINA} OFFSET {p * POR_PAGINA}")
    return {"total": total, "pagina": p, "linhas": [_linha(r) for r in rs]}


@frappe.whitelist()
def valores(coluna, filtros=None, q=None, procura=None):
    """Os valores da coluna (com os filtros das OUTRAS colunas), para marcar — no máximo 500."""
    _pode_ler()
    if coluna not in COL:
        frappe.throw("Coluna desconhecida.")
    onde, vals = _onde(_json(filtros, {}), q, sem=coluna)
    e = _expr_coluna(coluna)
    if coluna in PRECOS:
        e = f"ROUND(IFNULL({e}, 0), 2)"
    if procura:
        vals["procura"] = f"%{procura.strip()}%"
        onde += f" AND CAST({e} AS CHAR) LIKE %(procura)s"
    rs = frappe.db.sql(f"""SELECT {e} AS v, COUNT(*) AS n FROM `tabItem` WHERE {onde}
                           GROUP BY v ORDER BY v LIMIT 501""", vals, as_dict=True)
    out = []
    for r in rs[:500]:
        v = r.v
        vazio = v in (None, "") or (coluna in PRECOS and not flt(v))
        rot = VAZIO if vazio else (f"{flt(v):,.2f}".replace(",", " ").replace(".", ",") if coluna in PRECOS else
                                   (re.sub(r"\s+", " ", strip_html(str(v))).strip()[:120] if coluna == "descricao" else str(v)))
        out.append({"v": VAZIO if vazio else (f"{flt(v):.2f}" if coluna in PRECOS else str(v)), "rotulo": rot, "n": r.n})
    return {"valores": out, "mais": len(rs) > 500}


# ── fórmulas ────────────────────────────────────────────────────────────────────────────────────────────────────
_TOK = re.compile(r"\s*(?:(\d+(?:[.,]\d+)?)|\[([^\]]+)\]|([A-Za-zÀ-ÿ_]+)|(.))")


def _avaliar(formula: str, linha: dict) -> float:
    """Avaliador próprio (sem eval): + − * / ( ), %, números, colunas de preço da linha e ARRED/MIN/MAX."""
    texto = formula.strip()
    if texto.startswith("="):
        texto = texto[1:]
    toks = []
    for num, nome, pal, outro in _TOK.findall(texto):
        if num:
            toks.append(("n", float(num.replace(",", "."))))
        elif nome:
            chave = NOMES.get(re.sub(r"[^a-z]", "", nome.lower().replace("ç", "c").replace("ã", "a")))
            if not chave:
                raise ValueError(f"Coluna desconhecida: [{nome}]")
            toks.append(("n", flt(linha.get(chave))))
        elif pal:
            p = pal.upper()
            letra = {c[3]: c[0] for c in COLUNAS if c[4]}
            if p in letra:
                toks.append(("n", flt(linha.get(letra[p]))))
            elif p in ("ARRED", "ROUND", "ARREDONDAR", "MIN", "MAX"):
                toks.append(("f", {"ROUND": "ARRED", "ARREDONDAR": "ARRED"}.get(p, p)))
            else:
                raise ValueError(f"Não percebi «{pal}» — use as letras H, I, J, K ou [Custo], [PVP], [Venda], [Promo].")
        elif outro.strip():
            if outro not in "+-*/()%;":
                raise ValueError(f"Símbolo inválido: {outro}")
            toks.append(("o", outro))
    pos = [0]

    def ver():
        return toks[pos[0]] if pos[0] < len(toks) else (None, None)

    def tomar():
        t = ver(); pos[0] += 1; return t

    def expr():
        v = termo()
        while ver() in (("o", "+"), ("o", "-")):
            op = tomar()[1]; d = termo(); v = v + d if op == "+" else v - d
        return v

    def termo():
        v = fator()
        while ver() in (("o", "*"), ("o", "/")):
            op = tomar()[1]; d = fator()
            if op == "/" and d == 0:
                raise ValueError("Divisão por zero.")
            v = v * d if op == "*" else v / d
        return v

    def fator():
        t = tomar()
        if t == ("o", "-"):
            return -fator()
        if t == ("o", "+"):
            return fator()
        if t[0] == "n":
            v = t[1]
        elif t == ("o", "("):
            v = expr()
            if tomar() != ("o", ")"):
                raise ValueError("Falta fechar um parêntesis.")
        elif t[0] == "f":
            if tomar() != ("o", "("):
                raise ValueError(f"{t[1]} precisa de parêntesis.")
            args = [expr()]
            while ver() == ("o", ";"):
                tomar(); args.append(expr())
            if tomar() != ("o", ")"):
                raise ValueError("Falta fechar um parêntesis.")
            v = round(args[0], int(args[1]) if len(args) > 1 else 2) if t[1] == "ARRED" else (min(args) if t[1] == "MIN" else max(args))
        else:
            raise ValueError("Fórmula incompleta.")
        while ver() == ("o", "%"):
            tomar(); v = v / 100
        return v

    if not toks:
        raise ValueError("Fórmula vazia.")
    v = expr()
    if pos[0] != len(toks):
        raise ValueError("Fórmula com sobras — verifique os operadores.")
    return v


def _valor(entrada, linha):
    """«12,5» → 12.5; «=H*1,3» → fórmula; vazio → None (artigo do importador: volta à fórmula do fornecedor)."""
    if entrada is None:
        return None
    t = str(entrada).strip().replace("€", "").replace(" ", "")
    if not t:
        return None
    if t.startswith("="):
        v = _avaliar(t, linha)
    else:
        if "," in t:
            t = t.replace(".", "").replace(",", ".")
        try:
            v = float(t)
        except ValueError:
            raise ValueError(f"«{entrada}» não é um preço nem uma fórmula (comece por =).")
    if v < 0:
        raise ValueError("O preço não pode ser negativo.")
    return round(v, 2)


# ── gravar ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _listas_venda(item):
    canais = frappe.get_all("Canal de Venda", pluck="lista_precos") if frappe.db.exists("DocType", "Canal de Venda") else []
    listas = set(l for l in canais if l)
    listas |= set(frappe.get_all("Item Price", filters={"item_code": item, "selling": 1}, pluck="price_list"))
    return [l for l in listas if l and frappe.db.get_value("Price List", l, "selling")]


def _gravar_no_orbit(item: str, precos: dict):
    """Ficha e listas de preços do Orbit (sem passar pelo espelho, que só reescreve com o feed)."""
    campos = {COL[k][1]: (v or 0) for k, v in precos.items() if _tem(COL[k][1])}
    if campos:
        frappe.db.set_value("Item", item, campos, update_modified=True)
    from orbit.inventario.espelho import _preco, _lista_compra
    if "venda" in precos and precos["venda"]:
        for l in _listas_venda(item):
            _preco(l, item, precos["venda"])
    if "custo" in precos and precos["custo"]:
        _preco(_lista_compra(), item, precos["custo"])


@frappe.whitelist(methods=["POST"])
def gravar(alteracoes=None, ensaio=0):
    """alteracoes = [{"name", "coluna", "entrada"}] — entrada = número, fórmula «=…» ou vazio.
    Devolve, por artigo, os preços em vigor (os do importador depois de recalcular) ou o erro."""
    _pode_escrever()
    alts = _json(alteracoes, [])
    if not isinstance(alts, list) or not alts:
        frappe.throw("Nada para gravar.")
    if len(alts) > MAX_LOTE:
        frappe.throw(f"No máximo {MAX_LOTE} células de cada vez.")
    nomes = list({a.get("name") for a in alts if a.get("name")})
    atuais = {r.name: r for r in _selecionar("`name` IN %(n)s", {"n": tuple(nomes)})} if nomes else {}
    por_item, erros = {}, {}
    for a in alts:
        n, c = a.get("name"), a.get("coluna")
        if n not in atuais:
            erros[n] = "Artigo não encontrado."; continue
        if c not in PRECOS:
            erros[n] = "Só os preços se editam."; continue
        linha = {k: flt(atuais[n].get(k)) for k in PRECOS}
        linha.update({k: v for k, v in (por_item.get(n) or {}).items() if v is not None})
        try:
            por_item.setdefault(n, {})[c] = _valor(a.get("entrada"), linha)
        except ValueError as e:
            erros[n] = str(e)
    for n in erros:
        por_item.pop(n, None)
    resultado = {n: {"erro": e} for n, e in erros.items()}
    # artigos do importador → portal em lotes de 500; os outros só no Orbit
    do_imp = {n: p for n, p in por_item.items() if atuais[n].get("chave")}
    locais = {n: p for n, p in por_item.items() if n not in do_imp}
    from orbit.inventario.correcoes_importador import enviar_precos
    nomes_imp = list(do_imp)
    for i in range(0, len(nomes_imp), 500):
        bloco = nomes_imp[i:i + 500]
        itens = [{"chave": atuais[n].chave, "precos": {COL[k][5]: v for k, v in do_imp[n].items()}} for n in bloco]
        try:
            r = enviar_precos(itens, ensaio=bool(cint(ensaio)))
        except Exception as e:
            for n in bloco:
                resultado[n] = {"erro": f"O importador não respondeu: {str(e)[:200]}"}
            continue
        if r.get("ok") is False:
            for n in bloco:
                resultado[n] = {"erro": r.get("motivo") or "O importador recusou."}
            continue
        for n, res in zip(bloco, r.get("itens") or []):
            if res.get("erro"):
                resultado[n] = {"erro": res["erro"]}
                continue
            vigor = {"custo": res.get("custo"), "pvp": res.get("pvp"), "venda": res.get("regular"), "promo": res.get("promocional")}
            if not res.get("congelado") and not cint(ensaio):
                _gravar_no_orbit(n, vigor)
            elif not cint(ensaio):
                _gravar_no_orbit(n, {"custo": vigor["custo"]})
            resultado[n] = {"precos": vigor, "fixados": res.get("fixados") or [], "ensaio": bool(cint(ensaio))}
    for n, p in locais.items():
        if not cint(ensaio):
            _gravar_no_orbit(n, p)
        resultado[n] = {"precos": {**{k: _num(atuais[n].get(k)) for k in PRECOS}, **p}, "so_orbit": True}
    if cint(ensaio):
        frappe.db.rollback()
    return {"resultado": resultado}


@frappe.whitelist(methods=["POST"])
def aplicar_formula(coluna, formula, filtros=None, q=None, ensaio=0):
    """A mesma fórmula (ou valor) em todas as linhas filtradas — até 2 000 de cada vez."""
    _pode_escrever()
    if coluna not in PRECOS:
        frappe.throw("Só os preços se editam.")
    onde, vals = _onde(_json(filtros, {}), q)
    total = frappe.db.sql(f"SELECT COUNT(*) FROM `tabItem` WHERE {onde}", vals)[0][0]
    if total > MAX_LOTE:
        frappe.throw(f"São {total} artigos — filtre até {MAX_LOTE} para aplicar de uma vez.")
    nomes = [r.name for r in frappe.db.sql(f"SELECT `name` FROM `tabItem` WHERE {onde}", vals, as_dict=True)]
    if not nomes:
        return {"resultado": {}, "total": 0}
    r = gravar(json.dumps([{"name": n, "coluna": coluna, "entrada": formula} for n in nomes]), ensaio)
    r["total"] = len(nomes)
    return r
