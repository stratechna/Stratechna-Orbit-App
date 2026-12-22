"""Ecovalor REEE (ECORAEE) nos documentos de venda (22-12-2026, pedido do Vítor).

Como no Moloni (ensaio na Empresa Demonstração, 22-12): o ecovalor é um IMPOSTO DA LINHA, com valor fixo por unidade,
e o IVA incide sobre o preço MAIS o ecovalor. Nunca é uma linha solta.

No ERPNext:
- o artigo tem `orbit_ecovalor` (€ por unidade de stock, sem IVA);
- quando um documento tem artigos com ecovalor, junta-se no topo dos impostos a linha «Ecovalor REEE»
  («On Item Quantity», conta própria da empresa) e o valor de cada artigo vai no mapa de impostos da linha;
- as linhas de IVA «On Net Total» passam a «On Previous Row Total» sobre a linha do ecovalor — o IVA de cada artigo
  incide sobre preço + ecovalor, com a taxa do artigo (23/13/6 %);
- sem artigos com ecovalor, tudo volta ao modelo de imposto normal.

O mapa de impostos da linha (`item_tax_rate`) é refeito pelo ERPNext a cada cálculo a partir do modelo do artigo; por
isso o acerto entra logo a seguir a `update_item_tax_map` (ver `instalar_calculo`).
"""
from __future__ import annotations

import json

import frappe
from frappe.utils import flt

ROTULO = "Ecovalor REEE"
DOCTYPES = ("Quotation", "Sales Order", "Sales Invoice", "Delivery Note", "POS Invoice")


def _valores(codigos) -> dict:
    if not frappe.db.has_column("Item", "orbit_ecovalor"):
        return {}
    cache = frappe.local.__dict__.setdefault("orbit_ecovalor", {})
    falta = [c for c in codigos if c and c not in cache]
    if falta:
        for r in frappe.get_all("Item", filters={"name": ["in", falta]}, fields=["name", "orbit_ecovalor"]):
            cache[r.name] = flt(r.orbit_ecovalor)
        for c in falta:
            cache.setdefault(c, 0.0)
    return {c: cache.get(c, 0.0) for c in codigos if c}


def conta(empresa: str, criar: bool = True) -> str | None:
    """A conta «Ecovalor REEE» da empresa (ao lado das contas de IVA)."""
    abbr = frappe.get_cached_value("Company", empresa, "abbr")
    nome = f"{ROTULO} - {abbr}"
    if frappe.db.exists("Account", nome):
        return nome
    if not criar:
        return None
    pai = frappe.db.get_value("Account", {"company": empresa, "account_type": "Tax", "is_group": 0}, "parent_account") \
        or frappe.db.get_value("Account", {"company": empresa, "root_type": "Liability", "is_group": 1}, "name")
    a = frappe.get_doc({"doctype": "Account", "account_name": ROTULO, "company": empresa, "parent_account": pai,
                        "account_type": "Tax", "is_group": 0})
    a.flags.ignore_permissions = True
    a.insert()
    return a.name


def _e_iva(row) -> bool:
    return row.charge_type == "On Net Total" and frappe.get_cached_value("Account", row.account_head, "account_type") == "Tax"


def aplicar(doc):
    """Acerta a linha do ecovalor, o IVA sobre ela e o mapa de impostos de cada linha. Chamado dentro do cálculo."""
    if doc.doctype not in DOCTYPES or not doc.get("company") or doc.meta.get_field("taxes") is None:
        return
    vals = _valores({it.item_code for it in doc.items})
    tem = any(vals.get(it.item_code) for it in doc.items)
    acc = conta(doc.company, criar=tem)
    if not acc:
        return
    taxes = list(doc.get("taxes") or [])
    eco = next((t for t in taxes if t.account_head == acc), None)
    if not tem:
        if eco:   # o último artigo com ecovalor saiu: volta tudo ao normal
            pos = taxes.index(eco) + 1
            taxes.remove(eco)
            for t in taxes:
                if t.charge_type == "On Previous Row Total" and str(t.row_id) == str(pos):
                    t.charge_type, t.row_id = "On Net Total", None
                elif t.row_id and int(t.row_id) > pos:
                    t.row_id = str(int(t.row_id) - 1)
            _renumerar(doc, taxes)
        return
    if not eco:
        eco = doc.append("taxes", {"charge_type": "On Item Quantity", "account_head": acc, "description": ROTULO,
                                   "rate": 0, "cost_center": (taxes[0].cost_center if taxes else None)})
        for t in taxes:
            if t.row_id:
                t.row_id = str(int(t.row_id) + 1)
        taxes.insert(0, eco)
        _renumerar(doc, taxes)
    eco.charge_type, eco.rate, eco.included_in_print_rate = "On Item Quantity", 0, 0
    pos = str(taxes.index(eco) + 1)
    for t in taxes[taxes.index(eco) + 1:]:
        if _e_iva(t):
            t.charge_type, t.row_id = "On Previous Row Total", pos
    for it in doc.items:
        v = vals.get(it.item_code) or 0
        mapa = json.loads(it.item_tax_rate or "{}") if isinstance(it.item_tax_rate, str) else dict(it.item_tax_rate or {})
        if v:
            mapa[acc] = round(v * (flt(it.get("conversion_factor")) or 1), 4)
        else:
            mapa.pop(acc, None)
        it.item_tax_rate = json.dumps(mapa)


def _renumerar(doc, taxes):
    doc.set("taxes", taxes)
    for i, t in enumerate(doc.taxes, 1):
        t.idx = i


def da_linha(doc, it) -> float:
    """O ecovalor por unidade da linha (para o programa certificado), lido do mapa de impostos do documento."""
    acc = conta(doc.company, criar=False) if doc.get("company") else None
    if not acc or not any(t.account_head == acc for t in (doc.get("taxes") or [])):
        return 0.0
    try:
        mapa = json.loads(it.item_tax_rate or "{}")
    except (TypeError, ValueError):
        return 0.0
    return abs(flt(mapa.get(acc)))   # já por unidade da linha (ecovalor do stock × fator de conversão)


def instalar_calculo():
    """Liga o acerto ao cálculo de impostos do ERPNext (uma vez por processo)."""
    try:
        from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals as C
    except Exception:   # noqa: BLE001 — tenant sem ERPNext
        return
    if getattr(C.update_item_tax_map, "_orbit_ecovalor", False):
        return
    original = C.update_item_tax_map

    def update_item_tax_map(self):
        original(self)
        try:
            aplicar(self.doc)
        except Exception:   # noqa: BLE001 — o ecovalor nunca impede o cálculo; regista e segue
            frappe.log_error(frappe.get_traceback(), "Orbit — ecovalor")

    update_item_tax_map._orbit_ecovalor = True
    C.update_item_tax_map = update_item_tax_map
