"""Taxas ambientais nos documentos de venda — ecovalor REEE, pneus, óleos, pilhas, embalagens… (22/23-12-2026, Vítor).

Base: UNILEX (DL 152-D/2017, republicado pelo DL 102-D/2020): o ecovalor de cada fluxo discrimina-se numa linha
própria da fatura, nunca somado com o de outro fluxo; nos pneus também ao consumidor final.

Como no Moloni (ensaio na Empresa Demonstração, 22-12): cada taxa é um IMPOSTO DA LINHA, com valor fixo por unidade,
e o IVA incide sobre o preço MAIS as taxas. Nunca é uma linha solta.

No ERPNext:
- a lista «Taxa Ambiental» (Definições) diz as taxas que existem (fluxo, entidade gestora, texto na fatura);
- o artigo tem a tabela «Taxas ambientais» (`orbit_taxas_ambientais`: taxa, categoria, valor por unidade de stock);
  o antigo campo único `orbit_ecovalor` passou para a tabela como «Ecovalor REEE» e fica escondido;
- num documento com artigos com taxas, junta-se no topo dos impostos uma linha por taxa («On Item Quantity», conta
  própria da empresa «<taxa> - <abrev>»), e o valor de cada artigo vai no mapa de impostos da linha;
- as linhas de IVA «On Net Total» passam a «On Previous Row Total» sobre a última linha das taxas — o IVA de cada
  artigo incide sobre preço + taxas, com a taxa do artigo (23/13/6 %);
- sem artigos com taxas, tudo volta ao modelo de imposto normal.

O mapa de impostos da linha (`item_tax_rate`) é refeito pelo ERPNext a cada cálculo a partir do modelo do artigo; por
isso o acerto entra logo a seguir a `update_item_tax_map` (ver `instalar_calculo`).
"""
from __future__ import annotations

import json

import frappe
from frappe.utils import flt

ROTULO = "Ecovalor REEE"
DOCTYPES = ("Quotation", "Sales Order", "Sales Invoice", "Delivery Note", "POS Invoice")


DT_TAXA = "Taxa Ambiental"
CAMPO_ARTIGO = "orbit_taxas_ambientais"

# As que nascem em cada Orbit (o admin acrescenta outras em Definições › Taxas ambientais)
INICIAIS = [
    {"nome": "Ecovalor REEE", "fluxo": "REEE", "entidade_gestora": "", "consumidor_final": 0},
    {"nome": "Ecovalor Pneus", "fluxo": "Pneus", "entidade_gestora": "Valorpneu", "consumidor_final": 1},
    {"nome": "Ecovalor Óleos", "fluxo": "Óleos lubrificantes", "entidade_gestora": "Sogilub", "consumidor_final": 0},
    {"nome": "Ecovalor Pilhas e acumuladores", "fluxo": "Pilhas e acumuladores", "entidade_gestora": "",
     "consumidor_final": 0},
    {"nome": "Ecovalor Embalagens", "fluxo": "Embalagens", "entidade_gestora": "", "consumidor_final": 0},
]


def garantir():
    """after_migrate: a tabela no artigo, as taxas iniciais e a passagem do campo antigo para a tabela."""
    if not frappe.db.exists("DocType", "Sales Invoice") or not frappe.db.exists("DocType", DT_TAXA):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    if not frappe.db.get_value("Custom Field", {"dt": "Item", "fieldname": CAMPO_ARTIGO}):
        create_custom_field("Item", {"fieldname": CAMPO_ARTIGO, "fieldtype": "Table", "options": "Taxa Ambiental do Artigo",
                                     "label": "Taxas ambientais (ecovalor)", "insert_after": "taxes", "module": "Orbit",
                                     "description": "Ecovalor REEE, pneus, óleos, pilhas, embalagens… — cada uma entra nos "
                                                    "documentos como imposto da linha, com IVA por cima."})
    antigo = frappe.db.get_value("Custom Field", {"dt": "Item", "fieldname": "orbit_ecovalor"})
    if antigo and not frappe.db.get_value("Custom Field", antigo, "hidden"):
        frappe.db.set_value("Custom Field", antigo, {"hidden": 1, "label": "Ecovalor REEE (antigo — ver Taxas ambientais)"})
    frappe.clear_cache(doctype="Item")
    for t in INICIAIS:
        if not frappe.db.exists(DT_TAXA, t["nome"]):
            d = frappe.get_doc({"doctype": DT_TAXA, **t})
            d.flags.ignore_permissions = True
            d.insert()
    # o campo único de 22-12 passa para a tabela (uma vez; o campo fica escondido)
    if frappe.db.has_column("Item", "orbit_ecovalor"):
        for r in frappe.get_all("Item", filters={"orbit_ecovalor": [">", 0]}, fields=["name", "orbit_ecovalor"]):
            if not frappe.db.exists("Taxa Ambiental do Artigo", {"parenttype": "Item", "parent": r.name,
                                                                 "taxa": "Ecovalor REEE"}):
                idx = (frappe.db.sql("""select max(idx) from `tabTaxa Ambiental do Artigo` where parenttype='Item'
                                        and parent=%s""", r.name)[0][0] or 0) + 1
                frappe.get_doc({"doctype": "Taxa Ambiental do Artigo", "parenttype": "Item", "parentfield": CAMPO_ARTIGO,
                                "parent": r.name, "taxa": "Ecovalor REEE", "valor": r.orbit_ecovalor, "idx": idx}).db_insert()


def taxas_ativas() -> list[str]:
    if not frappe.db.exists("DocType", DT_TAXA):
        return [ROTULO]
    return frappe.get_all(DT_TAXA, filters={"desactivada": 0}, pluck="name", order_by="nome") or []


def _valores(codigos) -> dict:
    """{artigo: {taxa: € por unidade de stock}} — só as taxas activas e com valor."""
    codigos = [c for c in codigos if c]
    out: dict = {}
    if not codigos:
        return out
    ativas = set(taxas_ativas())
    if frappe.db.exists("DocType", "Taxa Ambiental do Artigo"):
        for r in frappe.get_all("Taxa Ambiental do Artigo", filters={"parenttype": "Item", "parent": ["in", codigos],
                                                                     "valor": [">", 0]},
                                fields=["parent", "taxa", "valor"], ignore_permissions=True):
            if r.taxa in ativas:
                out.setdefault(r.parent, {})[r.taxa] = out.get(r.parent, {}).get(r.taxa, 0) + flt(r.valor)
    if frappe.db.has_column("Item", "orbit_ecovalor"):   # artigos ainda só com o campo antigo
        for r in frappe.get_all("Item", filters={"name": ["in", codigos], "orbit_ecovalor": [">", 0]},
                                fields=["name", "orbit_ecovalor"]):
            out.setdefault(r.name, {}).setdefault(ROTULO, flt(r.orbit_ecovalor))
    return out


def conta(empresa: str, taxa: str = ROTULO, criar: bool = True) -> str | None:
    """A conta «<taxa>» da empresa (ao lado das contas de IVA)."""
    abbr = frappe.get_cached_value("Company", empresa, "abbr")
    nome = f"{taxa} - {abbr}"
    if frappe.db.exists("Account", nome):
        return nome
    if not criar:
        return None
    pai = frappe.db.get_value("Account", {"company": empresa, "account_type": "Tax", "is_group": 0}, "parent_account") \
        or frappe.db.get_value("Account", {"company": empresa, "root_type": "Liability", "is_group": 1}, "name")
    a = frappe.get_doc({"doctype": "Account", "account_name": taxa, "company": empresa, "parent_account": pai,
                        "account_type": "Tax", "is_group": 0})
    a.flags.ignore_permissions = True
    a.insert()
    return a.name


def contas(empresa: str) -> dict:
    """{conta: taxa} de todas as taxas ambientais desta empresa que já têm conta (para as separar do IVA)."""
    nomes = set(taxas_ativas()) | {ROTULO}
    if frappe.db.exists("DocType", DT_TAXA):
        nomes |= set(frappe.get_all(DT_TAXA, pluck="name"))
    out = {}
    for n in nomes:
        c = conta(empresa, n, criar=False)
        if c:
            out[c] = n
    return out


def _e_iva(row) -> bool:
    return frappe.get_cached_value("Account", row.account_head, "account_type") == "Tax"


def aplicar(doc):
    """Acerta as linhas das taxas ambientais, o IVA sobre elas e o mapa de impostos de cada linha. Dentro do cálculo."""
    if doc.doctype not in DOCTYPES or not doc.get("company") or doc.meta.get_field("taxes") is None:
        return
    vals = _valores({it.item_code for it in doc.items})
    usadas = sorted({t for it in doc.items for t, v in (vals.get(it.item_code) or {}).items() if v})
    eco_contas = contas(doc.company)
    precisas = {t: conta(doc.company, t, criar=True) for t in usadas}
    taxes = list(doc.get("taxes") or [])
    if not usadas and not any(t.account_head in eco_contas for t in taxes):
        return
    antigas = {id(t): i + 1 for i, t in enumerate(taxes)}          # idx antigo de cada linha
    eco_antigas = {t.account_head: t for t in taxes if t.account_head in eco_contas}
    outras = [t for t in taxes if t.account_head not in eco_contas]
    cc = taxes[0].cost_center if taxes else None
    eco_novas = []
    for t in usadas:
        row = eco_antigas.get(precisas[t])
        if not row:
            row = doc.append("taxes", {"charge_type": "On Item Quantity", "account_head": precisas[t], "description": t,
                                       "rate": 0, "cost_center": cc})
        row.charge_type, row.rate, row.included_in_print_rate, row.row_id = "On Item Quantity", 0, 0, None
        eco_novas.append(row)
    n_eco = len(eco_novas)
    nova_pos = {}
    for i, t in enumerate(outras):
        nova_pos[antigas.get(id(t))] = n_eco + i + 1
    eco_idx_antigos = {antigas.get(id(t)) for t in eco_antigas.values()}
    for t in outras:
        rid = int(t.row_id) if t.get("row_id") and str(t.row_id).isdigit() else None
        if t.charge_type == "On Previous Row Total" and rid in eco_idx_antigos:
            if n_eco:
                t.row_id = str(n_eco)
            else:
                t.charge_type, t.row_id = "On Net Total", None
        elif rid:
            t.row_id = str(nova_pos.get(rid, rid))
        if n_eco and t.charge_type == "On Net Total" and _e_iva(t):
            t.charge_type, t.row_id = "On Previous Row Total", str(n_eco)
    _renumerar(doc, eco_novas + outras)
    for it in doc.items:
        v = vals.get(it.item_code) or {}
        mapa = json.loads(it.item_tax_rate or "{}") if isinstance(it.item_tax_rate, str) else dict(it.item_tax_rate or {})
        for acc in eco_contas:
            mapa.pop(acc, None)
        for t in usadas:
            if v.get(t):
                mapa[precisas[t]] = round(v[t] * (flt(it.get("conversion_factor")) or 1), 4)
        it.item_tax_rate = json.dumps(mapa)


def _renumerar(doc, taxes):
    doc.set("taxes", taxes)
    for i, t in enumerate(doc.taxes, 1):
        t.idx = i


def da_linha(doc, it) -> dict:
    """{taxa: € por unidade da linha} (para o programa certificado), lido do mapa de impostos do documento."""
    if not doc.get("company"):
        return {}
    eco = contas(doc.company)
    nas_linhas = {t.account_head for t in (doc.get("taxes") or [])}
    try:
        mapa = json.loads(it.item_tax_rate or "{}")
    except (TypeError, ValueError):
        return {}
    return {eco[acc]: abs(flt(v)) for acc, v in mapa.items() if acc in eco and acc in nas_linhas and flt(v)}


def textos(doc) -> str:
    """Os textos obrigatórios das taxas usadas no documento (para as observações da fatura)."""
    if not doc.get("company") or not frappe.db.exists("DocType", DT_TAXA):
        return ""
    eco = contas(doc.company)
    usadas = [eco[t.account_head] for t in (doc.get("taxes") or []) if t.account_head in eco]
    out = [frappe.db.get_value(DT_TAXA, n, "texto_fatura") for n in usadas]
    return "\n".join(x.strip() for x in out if x and x.strip())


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
