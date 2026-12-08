"""Subscrições apresentadas no orçamento (08-12-2026, pedido do Vítor; S1 do docs/PLANO-SERVICOS-SUBSCRICAO-NO-ORBIT.md).

Um artigo pode ser de «Pagamento único» (o de sempre) ou «Subscrição» com um ciclo (mensal, trimestral, semestral,
anual), um compromisso em meses e meses incluídos sem custo (ex.: o Business Web traz os 6 primeiros na criação).
A linha do orçamento herda-os do artigo e podem mudar-se nela; quantidade 1 = uma unidade por ciclo (nunca «× 12»).

Só apresentação: nada se cobra pelo Orbit. O orçamento sem linhas de subscrição fica exactamente como antes.
O orçamento com subscrições mostra «Pagamento único» e o valor por ciclo, e os totais Hoje / Por ciclo / Total do
compromisso; o valor do negócio passa a ser o do compromisso (único + ciclos pagos durante o compromisso).
"""
from __future__ import annotations

import json
import math

import frappe
from frappe.utils import cint, flt

CICLOS = {"Mensal": 1, "Trimestral": 3, "Semestral": 6, "Anual": 12}
POR = {"Mensal": "mês", "Trimestral": "trimestre", "Semestral": "semestre", "Anual": "ano"}
POR_CICLO = {"Mensal": "Por mês", "Trimestral": "Por trimestre", "Semestral": "Por semestre", "Anual": "Por ano"}
_OPCOES = "\n" + "\n".join(CICLOS)

CAMPOS = {
    "Item": [
        {"fieldname": "orbit_sec_subscricao", "fieldtype": "Section Break", "label": "Pagamento e subscrição",
         "insert_after": "orbit_ciclo", "collapsible": 1},
        {"fieldname": "orbit_tipo_preco", "fieldtype": "Select", "label": "Tipo de pagamento",
         "options": "Pagamento único\nSubscrição", "default": "Pagamento único", "insert_after": "orbit_sec_subscricao",
         "description": "«Subscrição»: o orçamento mostra o valor por ciclo e o total do compromisso."},
        {"fieldname": "orbit_periodicidade", "fieldtype": "Select", "label": "Ciclo", "options": _OPCOES,
         "insert_after": "orbit_tipo_preco", "depends_on": "eval:doc.orbit_tipo_preco=='Subscrição'"},
        {"fieldname": "orbit_col_subscricao", "fieldtype": "Column Break", "insert_after": "orbit_periodicidade"},
        {"fieldname": "orbit_compromisso", "fieldtype": "Int", "label": "Compromisso (meses)", "default": "12",
         "insert_after": "orbit_col_subscricao", "depends_on": "eval:doc.orbit_tipo_preco=='Subscrição'"},
        {"fieldname": "orbit_meses_incluidos", "fieldtype": "Int", "label": "Meses incluídos sem custo",
         "insert_after": "orbit_compromisso", "depends_on": "eval:doc.orbit_tipo_preco=='Subscrição'",
         "description": "Ex.: o plano Business Web traz os 6 primeiros meses na criação do site."},
        {"fieldname": "orbit_precos_ciclo", "fieldtype": "Small Text", "label": "Preço por ciclo", "read_only": 1,
         "insert_after": "orbit_meses_incluidos", "depends_on": "orbit_precos_ciclo",
         "description": "Do catálogo do portal: muda o ciclo na linha e o preço acompanha."},
        {"fieldname": "orbit_descricao_longa", "fieldtype": "Text Editor", "label": "Descrição completa (ficha técnica)",
         "insert_after": "description", "description": "Sai na ficha técnica do orçamento. Vazia: usa-se a descrição."},
    ],
    "Quotation Item": [
        {"fieldname": "orbit_periodicidade", "fieldtype": "Select", "label": "Ciclo (subscrição)", "options": _OPCOES,
         "insert_after": "rate", "description": "Vazio = pagamento único."},
        {"fieldname": "orbit_compromisso", "fieldtype": "Int", "label": "Compromisso (meses)",
         "insert_after": "orbit_periodicidade", "depends_on": "orbit_periodicidade"},
        {"fieldname": "orbit_meses_incluidos", "fieldtype": "Int", "label": "Meses incluídos sem custo",
         "insert_after": "orbit_compromisso", "depends_on": "orbit_periodicidade"},
    ],
}


def garantir():
    if not frappe.db.exists("DocType", "Quotation"):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    for dt, campos in CAMPOS.items():
        for c in campos:
            if not frappe.db.exists("Custom Field", {"dt": dt, "fieldname": c["fieldname"]}):
                create_custom_field(dt, {**c, "module": "Orbit"})
    frappe.db.commit()


def _tem(dt, campo):
    return frappe.get_meta(dt).has_field(campo)


def do_artigo(codigo) -> dict:
    """{periodicidade, compromisso, meses_incluidos, precos} do artigo, ou {} se for de pagamento único."""
    if not codigo or not _tem("Item", "orbit_tipo_preco"):
        return {}
    a = frappe.db.get_value("Item", codigo, ["orbit_tipo_preco", "orbit_periodicidade", "orbit_compromisso",
                                             "orbit_meses_incluidos", "orbit_precos_ciclo"], as_dict=True)
    if not a or a.orbit_tipo_preco != "Subscrição" or a.orbit_periodicidade not in CICLOS:
        return {}
    try:
        precos = json.loads(a.orbit_precos_ciclo or "{}") or {}
    except ValueError:
        precos = {}
    return {"periodicidade": a.orbit_periodicidade, "compromisso": cint(a.orbit_compromisso) or 12,
            "meses_incluidos": cint(a.orbit_meses_incluidos), "precos": precos}


@frappe.whitelist()
def artigo(codigo):
    """Para o editor do /orbit: o ciclo do artigo e o preço de cada ciclo."""
    return do_artigo(codigo)


def antes_de_validar(doc, method=None):
    """Quotation.before_validate: linha nova de um artigo de subscrição herda o ciclo; valor do negócio = compromisso."""
    if not _tem("Quotation Item", "orbit_periodicidade"):
        return
    if doc.get("orbit_ref_portal"):
        return                             # espelho de uma proposta do portal: é o portal que diz o ciclo de cada linha
    for l in doc.get("items") or []:
        if l.get("orbit_periodicidade") or l.get("orbit_de"):
            continue
        if l.name and frappe.db.exists("Quotation Item", l.name):
            continue                       # linha já gravada: o vazio é escolha de quem edita
        s = do_artigo(l.item_code)
        if s:
            l.orbit_periodicidade = s["periodicidade"]
            l.orbit_compromisso = s["compromisso"]
            l.orbit_meses_incluidos = s["meses_incluidos"]


def valor_negocio(doc, method=None):
    """Quotation.validate (depois dos totais do ERPNext): valor do negócio = total do compromisso.
    08-12-2026 (Vítor): também no espelho de uma proposta do portal — as linhas trazem do portal o ciclo, o compromisso
    e os meses incluídos, e o «12 × mensal + único» que o portal manda fica só para o orçamento sem subscrições."""
    if not _tem("Quotation", "orbit_valor_negocio"):
        return
    r = resumo(doc)
    if r["tem"]:
        doc.orbit_valor_negocio = r["total_compromisso"]


def _periodos(l) -> int:
    meses = CICLOS[l.orbit_periodicidade]
    comp = cint(l.get("orbit_compromisso")) or 12
    return max(0, math.ceil((comp - cint(l.get("orbit_meses_incluidos"))) / meses))


def resumo(doc, calcular=True) -> dict:
    """Totais do orçamento com subscrições (valores sem IVA; *_iva com a taxa média do documento)."""
    unico = 0.0
    ciclos: dict[str, dict] = {}
    hoje = 0.0
    comp_total = 0.0
    comp_meses = 0
    tem = False
    for l in doc.get("items") or []:
        if l.get("is_alternative"):
            continue
        v = flt(l.amount) if l.amount is not None else flt(l.qty) * flt(l.rate)
        per = l.get("orbit_periodicidade") if not l.get("orbit_de") else None
        if per in CICLOS:
            tem = True
            c = ciclos.setdefault(per, {"valor": 0.0, "incluidos": set()})
            c["valor"] += v
            c["incluidos"].add(cint(l.get("orbit_meses_incluidos")))
            n = _periodos(l)
            comp_total += v * n
            comp_meses = max(comp_meses, cint(l.get("orbit_compromisso")) or 12)
            if not cint(l.get("orbit_meses_incluidos")):
                hoje += v
        else:
            unico += v
            hoje += v
            comp_total += v
    desconto = flt(doc.get("discount_amount"))
    if desconto:
        unico -= desconto; hoje -= desconto; comp_total -= desconto
    net = flt(doc.get("net_total"))
    taxa = (flt(doc.get("total_taxes_and_charges")) / net) if net else 0.0
    lista = []
    for per in CICLOS:
        if per in ciclos:
            inc = ciclos[per]["incluidos"]
            desde = ""
            if len(inc) == 1 and max(inc) > 0:
                desde = f"a partir do {max(inc) + 1}.º mês"
            lista.append({"ciclo": per, "rotulo": POR_CICLO[per], "por": POR[per], "valor": round(ciclos[per]["valor"], 2),
                          "desde": desde})
    return {"tem": tem, "unico": round(unico, 2), "ciclos": lista, "hoje": round(hoje, 2),
            "compromisso_meses": comp_meses or 12, "total_compromisso": round(comp_total, 2),
            "taxa": taxa, "total_compromisso_iva": round(comp_total * (1 + taxa), 2),
            "hoje_iva": round(hoje * (1 + taxa), 2)}
