"""Receita atribuída ao email marketing (04-12-2026, E6 do docs/PLANO-ESTATISTICAS-EMAIL-MARKETING.md).

Fonte: o espelho «Encomenda da Loja» (lido de cada loja pela Suite, com a origem do Order Attribution do WooCommerce).
D6: a encomenda liga-se à campanha (ou automação) pela ligação do próprio email — `utm_source=orbit` e
`utm_campaign=<campanha>`, que ganha sempre — ou, sem isso, ao último clique de uma pessoa (não automático) num
email de marketing nos 7 dias antes da compra, pelo email da faturação.
Conta só o que entrou: encomendas pagas ou em processamento/concluídas, sem as anuladas; o valor é o total sem IVA
menos a parte reembolsada.
"""

import frappe
from frappe.utils import add_days, cint, flt, get_datetime

DT = "Encomenda da Loja"
JANELA_DIAS = 7
ANULADAS = ("cancelled", "failed", "refunded", "checkout-draft", "trash")
VALIDA = f"""e.estado NOT IN ({", ".join(repr(x) for x in ANULADAS)})
    AND (e.estado IN ('processing', 'completed') OR e.paga_em IS NOT NULL)"""


def _existe() -> bool:
    return bool(frappe.db.exists("DocType", DT)) and frappe.db.has_column(DT, "mkt_campanha")


def valor(e: dict) -> float:
    """Total sem IVA menos a parte reembolsada (o reembolso vem com IVA: tira-se em proporção)."""
    estado = (e.get("estado") or "").lower()
    if estado in ANULADAS or not (estado in ("processing", "completed") or e.get("paga_em")):
        return 0.0
    total, sem_iva, reemb = flt(e.get("total")), flt(e.get("total_sem_iva")), flt(e.get("reembolsado"))
    if total > 0 and reemb > 0:
        sem_iva = sem_iva * max(0.0, 1 - reemb / total)
    return round(sem_iva, 2)


def atribuir(e: dict) -> dict:
    """Os campos mkt_* de uma encomenda (dicionário com os valores do espelho). Não grava."""
    out = {"mkt_campanha": None, "mkt_automacao": None, "mkt_atribuicao": "", "mkt_valor": 0.0}
    fonte = (e.get("utm_source") or "").strip().lower()
    camp = (e.get("utm_campaign") or "").strip()
    if fonte == "orbit" and camp:
        if frappe.db.exists("Campanha de Marketing", camp):
            out.update(mkt_campanha=camp, mkt_atribuicao="Ligação da campanha")
        elif frappe.db.exists("Automacao de Marketing", camp):
            out.update(mkt_automacao=camp, mkt_atribuicao="Ligação da campanha")
    email = (e.get("cliente_email") or "").strip().lower()
    criada = get_datetime(e.get("criada")) if e.get("criada") else None
    if not out["mkt_atribuicao"] and email and criada:
        r = frappe.db.sql("""SELECT campanha, automacao FROM `tabEvento de Marketing`
            WHERE tipo = 'Clique' AND COALESCE(automatico, 0) = 0 AND LOWER(email) = %s
              AND quando <= %s AND quando >= %s AND (campanha IS NOT NULL OR automacao IS NOT NULL)
            ORDER BY quando DESC LIMIT 1""", (email, criada, add_days(criada, -JANELA_DIAS)), as_dict=True)
        if r:
            out.update(mkt_campanha=r[0].campanha or None, mkt_automacao=None if r[0].campanha else r[0].automacao,
                       mkt_atribuicao="Clique nos 7 dias")
    if out["mkt_atribuicao"]:
        out["mkt_valor"] = valor(e)
    return out


def atribuir_todas(desde: str | None = None) -> int:
    """Refaz a atribuição de todas as encomendas (ou desde uma data). Corre de noite, porque um clique pode
    chegar ao Orbit depois de a encomenda ter sido lida."""
    if not _existe():
        return 0
    filtros = {"criada": [">=", desde]} if desde else {}
    campos = ["name", "estado", "paga_em", "total", "total_sem_iva", "reembolsado", "cliente_email", "criada",
              "utm_source", "utm_campaign", "mkt_campanha", "mkt_automacao", "mkt_atribuicao", "mkt_valor"]
    mudadas = 0
    for e in frappe.get_all(DT, filters=filtros or None, fields=campos):
        novo = atribuir(e)
        if any((e.get(k) or None) != (v or None) for k, v in novo.items() if k != "mkt_valor") \
                or flt(e.get("mkt_valor")) != flt(novo["mkt_valor"]):
            frappe.db.set_value(DT, e.name, novo, update_modified=False)
            mudadas += 1
    frappe.db.commit()
    return mudadas


def de_noite() -> None:
    """Os últimos 60 dias (a janela é de 7, mas reembolsos e pagamentos tardios mudam o valor)."""
    atribuir_todas(str(add_days(frappe.utils.today(), -60)))


def da_campanha(campanha: str) -> dict:
    """Encomendas e receita de uma campanha, para os «Resultados»."""
    if not _existe():
        return {"encomendas": 0, "valor": 0.0, "lista": [], "ligada": False}
    lista = frappe.db.sql(f"""SELECT e.name, e.canal, e.numero, e.criada, e.cliente_nome, e.cliente_email,
            e.estado_nome, e.mkt_valor AS valor, e.mkt_atribuicao AS atribuicao
        FROM `tab{DT}` e WHERE e.mkt_campanha = %s AND {VALIDA} ORDER BY e.criada DESC LIMIT 200""",
                          campanha, as_dict=True)
    return {"encomendas": len(lista), "valor": round(sum(flt(x.valor) for x in lista), 2), "lista": lista,
            "ligada": _lojas_ligadas()}


def _lojas_ligadas() -> bool:
    return bool(frappe.db.has_column("Canal de Venda", "encomendas_ligadas")
                and frappe.db.count("Canal de Venda", {"activo": 1, "encomendas_ligadas": 1}))


def _marca(marca: str | None) -> tuple[str, tuple]:
    if not marca:
        return "", ()
    return " AND (c.marca = %s OR a.marca = %s)", (marca, marca)


_JUNTA = f"""FROM `tab{DT}` e
    LEFT JOIN `tabCampanha de Marketing` c ON c.name = e.mkt_campanha
    LEFT JOIN `tabAutomacao de Marketing` a ON a.name = e.mkt_automacao
    WHERE COALESCE(e.mkt_atribuicao, '') != '' AND {VALIDA}"""


def periodo(desde, ate=None, marca: str | None = None) -> dict:
    if not _existe():
        return {"encomendas": 0, "valor": 0.0}
    f, a = _marca(marca)
    r = frappe.db.sql(f"""SELECT COUNT(*) AS n, COALESCE(SUM(e.mkt_valor), 0) AS v {_JUNTA}
        AND e.criada >= %s{" AND e.criada < %s" if ate else ""}{f}""",
                      ((desde, ate) if ate else (desde,)) + a, as_dict=True)[0]
    return {"encomendas": cint(r.n), "valor": round(flt(r.v), 2)}


def por_mes(desde, marca: str | None = None) -> dict:
    if not _existe():
        return {}
    f, a = _marca(marca)
    return {x.mes: {"encomendas": cint(x.n), "valor": round(flt(x.v), 2)} for x in frappe.db.sql(
        f"""SELECT DATE_FORMAT(e.criada, '%%Y-%%m') AS mes, COUNT(*) AS n, SUM(e.mkt_valor) AS v {_JUNTA}
        AND e.criada >= %s{f} GROUP BY mes""", (desde,) + a, as_dict=True)}


def por_origem(campo: str, desde=None, ate=None) -> dict:
    """Receita por campanha (campo='mkt_campanha') ou por automação (campo='mkt_automacao'); sem datas, desde
    sempre; com `desde`/`ate`, só as encomendas feitas nesse período (relatório mensal do portal)."""
    if not _existe() or campo not in ("mkt_campanha", "mkt_automacao"):
        return {}
    datas, args = "", ()
    if desde:
        datas, args = " AND e.criada >= %s", (desde,)
    if ate:
        datas, args = datas + " AND e.criada < %s", args + (ate,)
    return {x.k: {"encomendas": cint(x.n), "valor": round(flt(x.v), 2)} for x in frappe.db.sql(
        f"""SELECT e.{campo} AS k, COUNT(*) AS n, SUM(e.mkt_valor) AS v FROM `tab{DT}` e
        WHERE e.{campo} IS NOT NULL AND {VALIDA}{datas} GROUP BY e.{campo}""", args, as_dict=True)}
