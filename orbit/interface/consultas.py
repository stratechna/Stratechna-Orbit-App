# Consultas ao estilo do Moloni (L7 do plano docs/PLANO-ORBIT-UI-MOLONI.md, 27-12-2026)
#
# Os 14 relatórios do menu «Consultas» do Moloni, com o mesmo esqueleto: Filtragem (Tipo Listagem, Controlar por,
# Intervalo de datas com «Ou» período, «Segmentar por …», Ordenação), resultados, Resumo e Exportar PDF/CSV.
#   Vendas: Extrato de Vendas · Análise de Vendas · Mapas de IVA · Listagem de pendentes · Histórico de Clientes ·
#           Listagem de documentos
#   Impostos: Mapa de encontro do IVA · Mapa de Retenções
#   Compras: Extrato de Compras · Análise de Compras · Mapas de IVA · Listagem de pendentes · Histórico de
#            Fornecedores · Listagem de documentos
# A fonte são as faturas fechadas do Orbit (Sales Invoice / Purchase Invoice com docstatus 1: faturas, faturas
# simplificadas, faturas-recibo, notas de débito e notas de crédito), com o n.º do programa certificado quando o há.
# As permissões são as de quem consulta (frappe.get_list); o browser nunca escreve SQL.
# Fora (D4): Margens de Lucro e as consultas de Vendedores (inactivas no Moloni da casa), o segmento «Terminal» (POS).
import json
import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from orbit.interface.api import _guarda
from orbit.interface.lista_docs import _desc_com, _numeros, CONF as CONF_LISTA
from orbit.interface.tabelas import _csv, _esc, _pdf

POR_PAGINA = 40
MAX_DOCS = 20000

LADOS = {
    "vendas": {"dt": "Sales Invoice", "itens": "Sales Invoice Item", "taxas": "Sales Taxes and Charges",
               "parte": "customer", "nome": "customer_name", "parte_dt": "Customer", "morada": "customer_address",
               "ref": "po_no", "rot": "Cliente", "rots": "Clientes", "rot_parte": "Dados do Cliente"},
    "compras": {"dt": "Purchase Invoice", "itens": "Purchase Invoice Item", "taxas": "Purchase Taxes and Charges",
                "parte": "supplier", "nome": "supplier_name", "parte_dt": "Supplier", "morada": "supplier_address",
                "ref": "name", "rot": "Fornecedor", "rots": "Fornecedores", "rot_parte": "Dados do Fornecedor"},
}

TIPOS_DOC = {"vendas": ["Fatura", "Fatura simplificada", "Fatura-recibo", "Nota de débito", "Nota de crédito"],
             "compras": ["Fatura", "Fatura simplificada", "Nota de débito", "Nota de crédito"]}

# consulta → (motor, lado, título, subtítulo, segmentos, tipos de listagem, controlar por, período por omissão,
#             exportações PDF, exportações CSV, botão «Exportar ⌄» ao lado do «Filtrar», texto do botão)
_SEG_DOC = ["tipos", "series"]
CONSULTAS = {
    "extrato-vendas": dict(motor="extrato", lado="vendas", titulo="Extrato de Vendas",
                           sub="Nesta secção pode listar, filtrar e exportar um extrato das suas vendas",
                           seg=["partes", "metodos", "docs"], periodo="mes", botao="Filtrar Documentos",
                           pdf=[("listagem", "Listagem de documentos")],
                           csv=[("simples", "Documentos (Simples)"), ("artigos", "Documentos (Com Artigos)"),
                                ("impostos", "Documentos (Com Impostos)")]),
    "analise-vendas": dict(motor="analise", lado="vendas", titulo="Análise de Vendas",
                           sub="Nesta secção pode listar, filtrar e exportar uma análise das suas vendas",
                           listagem=[("data", "Data"), ("dia_hora", "Dia/Hora"), ("artigo", "Artigo"), ("categorias", "Categorias")],
                           seg=["artigos", "categorias", "partes", "zonas", "docs", "ordem"], periodo="mes",
                           pdf=[("listagem", "Listagem")], csv=[("listagem", "Listagem"), ("completa", "Listagem completa")]),
    "mapas-iva-vendas": dict(motor="mapas_iva", lado="vendas", titulo="Mapas de IVA - Vendas",
                             sub="Nesta secção pode listar, filtrar e exportar um mapa das taxas do IVA das suas vendas",
                             seg=["docs"], periodo="trimestre", exportar=True,
                             pdf=[("listagem", "Listagem")], csv=[("listagem", "Listagem")]),
    "pendentes-vendas": dict(motor="pendentes", lado="vendas", titulo="Listagem de pendentes - Clientes",
                             sub="Nesta secção pode listar, filtrar e exportar um extrato dos documentos pendentes dos seus clientes",
                             listagem=[("data", "Data"), ("parte", "Cliente")], listagem_omissao="parte",
                             controlar=[("emissao", "Data Emissão"), ("vencimento", "Data Vencimento")],
                             seg=["partes", "docs", "vencimento", "zonas", "ordem"], periodo="", hoje=True,
                             pdf=[("completa", "Listagem completa"), ("resumida", "Listagem resumida")],
                             csv=[("completa", "Listagem completa"), ("resumida", "Listagem resumida")]),
    "historico-clientes": dict(motor="historico", lado="vendas", titulo="Histórico de Clientes",
                               sub="Nesta secção pode listar, filtrar e exportar um extrato dos movimentos dos seus clientes",
                               seg=["partes", "docs", "ordem"], periodo="mes",
                               pdf=[("completa", "Listagem completa"), ("resumida", "Listagem resumida")],
                               csv=[("completa", "Listagem completa"), ("resumida", "Listagem resumida")]),
    "listagem-vendas": dict(motor="listagem", lado="vendas", titulo="Listagem de documentos - Vendas",
                            sub="Nesta secção pode listar, filtrar e exportar um extrato dos documentos de venda",
                            listagem=[("data", "Data"), ("parte", "Cliente")], controlar=[("emissao", "Data Emissão")],
                            seg=["partes", "docs", "prazo"], periodo="mes", exportar=True,
                            pdf=[("listagem", "Listagem")], csv=[("listagem", "Listagem")]),
    "encontro-iva": dict(motor="encontro_iva", lado="vendas", titulo="Mapa de encontro do IVA",
                         sub="Nesta secção pode listar, filtrar e exportar um mapa de encontro dos valores do IVA (Vendas e Compras)",
                         seg=["docs"], periodo="trimestre", exportar=True,
                         pdf=[("listagem", "Listagem")], csv=[("listagem", "Listagem")]),
    "retencoes": dict(motor="retencoes", lado="vendas", titulo="Mapa de Retenções",
                      sub="Nesta secção pode listar, filtrar e exportar um mapa das retenções dos seus documentos",
                      listagem=[("retencao", "Retenção"), ("parte", "Cliente")], listagem_omissao="retencao",
                      seg=["partes", "docs"], periodo="mes", exportar=True,
                      pdf=[("listagem", "Listagem")], csv=[("listagem", "Listagem")]),
    "extrato-compras": dict(motor="extrato", lado="compras", titulo="Extrato de Compras",
                            sub="Nesta secção pode listar, filtrar e exportar um extrato das suas compras",
                            seg=["partes", "docs"], periodo="mes", botao="Filtrar Documentos",
                            pdf=[("listagem", "Listagem de documentos")],
                            csv=[("simples", "Documentos (Simples)"), ("artigos", "Documentos (Com Artigos)"),
                                 ("impostos", "Documentos (Com Impostos)")]),
    "analise-compras": dict(motor="analise", lado="compras", titulo="Análise de Compras",
                            sub="Nesta secção pode listar, filtrar e exportar uma análise das suas compras",
                            listagem=[("data", "Data"), ("artigo", "Artigo"), ("categorias", "Categorias")],
                            seg=["artigos", "categorias", "partes", "docs", "ordem"], periodo="mes", exportar=True,
                            pdf=[("listagem", "Listagem")], csv=[("listagem", "Listagem"), ("completa", "Listagem completa")]),
    "mapas-iva-compras": dict(motor="mapas_iva", lado="compras", titulo="Mapas de IVA - Compras",
                              sub="Nesta secção pode listar, filtrar e exportar um mapa das taxas do IVA das suas compras",
                              seg=["docs"], periodo="trimestre", exportar=True,
                              pdf=[("listagem", "Listagem")], csv=[("listagem", "Listagem")]),
    "pendentes-compras": dict(motor="pendentes", lado="compras", titulo="Listagem de pendentes - Fornecedores",
                              sub="Nesta secção pode listar, filtrar e exportar um extrato dos documentos pendentes dos seus fornecedores",
                              listagem=[("data", "Data"), ("parte", "Fornecedor")], listagem_omissao="parte",
                              controlar=[("emissao", "Data Emissão"), ("vencimento", "Data Vencimento")],
                              seg=["partes", "docs", "vencimento", "ordem"], periodo="", hoje=True,
                              pdf=[("completa", "Listagem completa"), ("resumida", "Listagem resumida")],
                              csv=[("completa", "Listagem completa")]),
    "historico-fornecedores": dict(motor="historico", lado="compras", titulo="Histórico de Fornecedores",
                                   sub="Nesta secção pode listar, filtrar e exportar um extrato dos movimentos dos seus fornecedores",
                                   seg=["partes", "docs", "ordem"], periodo="mes", exportar=True,
                                   pdf=[("completa", "Listagem completa"), ("resumida", "Listagem resumida")],
                                   csv=[("completa", "Listagem completa"), ("resumida", "Listagem resumida")]),
    "listagem-compras": dict(motor="listagem", lado="compras", titulo="Listagem de documentos - Compras",
                             sub="Nesta secção pode listar, filtrar e exportar um extrato dos documentos de compra",
                             listagem=[("data", "Data"), ("parte", "Fornecedor")], controlar=[("emissao", "Data Emissão")],
                             seg=["partes", "docs"], periodo="mes", exportar=True,
                             pdf=[("listagem", "Listagem")], csv=[("listagem", "Listagem")]),
}

ORDENS = {
    "analise": [("total", "Total (maior primeiro)"), ("qtd", "Quantidade (maior primeiro)"), ("nome", "Designação (A–Z)"), ("data", "Data")],
    "pendentes": [("nome", "Nome (A–Z)"), ("pendente", "Valor pendente (maior primeiro)"), ("atraso", "Atraso (maior primeiro)"), ("data", "Data")],
    "historico": [("nome", "Nome (A–Z)"), ("vendas", "Valor do período (maior primeiro)"), ("saldo", "Saldo total (maior primeiro)")],
}

# Taxas de IVA → designação e zona fiscal (continente, Madeira, Açores)
TAXAS_ZONA = {23: ("IVA Normal", "PT"), 13: ("IVA Intermédio", "PT"), 6: ("IVA Reduzido", "PT"),
              22: ("IVA Normal", "PT-MA"), 12: ("IVA Intermédio", "PT-MA"), 5: ("IVA Reduzido", "PT-MA"),
              16: ("IVA Normal", "PT-AC"), 9: ("IVA Intermédio", "PT-AC"), 4: ("IVA Reduzido", "PT-AC")}
DIAS = ["Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira", "Sábado", "Domingo"]


# ── comuns ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _cons(consulta):
    _guarda()
    c = CONSULTAS.get(consulta)
    if not c:
        frappe.throw(_("Consulta desconhecida."))
    L = LADOS[c["lado"]]
    dts = [L["dt"]] + ([LADOS["compras"]["dt"]] if c["motor"] == "encontro_iva" else [])
    for dt in dts:
        if not frappe.has_permission(dt, "read"):
            frappe.throw(_("Sem acesso a esta consulta."), frappe.PermissionError)
    return c, L


def _f(filtros):
    f = json.loads(filtros) if isinstance(filtros, str) and filtros else (filtros or {})
    return f if isinstance(f, dict) else {}


def _tem(dt, campo):
    return frappe.get_meta(dt).has_field(campo)


def _empresa(f):
    return f.get("empresa") or frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")


def _tipo(d):
    if cint(d.get("is_return")):
        return "Nota de crédito"
    return d.get("orbit_tipo_doc") or "Fatura"


def _cond_tipos(dt, tipos):
    """Os nomes dos documentos dos tipos escolhidos (o tipo vem de is_return e orbit_tipo_doc)."""
    cond = []
    tem = _tem(dt, "orbit_tipo_doc")
    for t in tipos:
        if t == "Nota de crédito":
            cond.append("is_return = 1")
        elif t == "Fatura":
            cond.append("(is_return = 0 and ifnull(orbit_tipo_doc, '') in ('', 'Fatura'))" if tem else "is_return = 0")
        elif tem:
            cond.append("(is_return = 0 and orbit_tipo_doc = %s)" % frappe.db.escape(t))
    if not cond:
        return ["__nenhum__"]
    return frappe.db.sql(f"select name from `tab{dt}` where docstatus = 1 and ({' or '.join(cond)})", pluck=True) or ["__nenhum__"]


def _nomes_com_metodo(L, metodos):
    dt = L["dt"]
    n = set(frappe.db.sql("""select per.reference_name from `tabPayment Entry Reference` per
        join `tabPayment Entry` pe on pe.name = per.parent where pe.docstatus = 1 and per.reference_doctype = %s
        and (pe.mode_of_payment in %s or exists (select 1 from `tabPagamento do Recibo` p where p.parent = pe.name
             and p.metodo in %s))""", (dt, tuple(metodos), tuple(metodos)), pluck=True)) \
        if frappe.db.table_exists("Pagamento do Recibo") else set()
    if dt == "Sales Invoice":
        n |= set(frappe.db.sql("""select p.parent from `tabSales Invoice Payment` p join `tabSales Invoice` si
            on si.name = p.parent where si.is_pos = 1 and p.amount != 0 and p.mode_of_payment in %s""", (tuple(metodos),), pluck=True))
    return list(n) or ["__nenhum__"]


def _nomes_zonas(L, zonas):
    return frappe.db.sql(f"""select d.name from `tab{L['dt']}` d join `tabAddress` a on a.name = d.`{L['morada']}`
        where d.docstatus = 1 and a.state in %s""", (tuple(zonas),), pluck=True) or ["__nenhum__"]


def _docs(L, f, campos=(), pendentes=False, sem_datas=False):
    """As faturas fechadas que passam os filtros, da mais antiga para a mais recente."""
    dt = L["dt"]
    filtros = [["docstatus", "=", 1], ["company", "=", _empresa(f)]]
    campo_data = "due_date" if f.get("controlar") == "vencimento" else "posting_date"
    if not sem_datas:
        if f.get("inicio"):
            filtros.append([campo_data, ">=", f["inicio"]])
        if f.get("fim"):
            filtros.append([campo_data, "<=", f["fim"]])
    if f.get("partes"):
        filtros.append([L["parte"], "in", f["partes"]])
    if f.get("series") and _tem(dt, "orbit_marca"):
        filtros.append(["orbit_marca", "in", f["series"]])
    nomes = None

    def junta(ns):
        nonlocal nomes
        nomes = set(ns) if nomes is None else nomes & set(ns)
    if f.get("tipos"):
        junta(_cond_tipos(dt, f["tipos"]))
    if f.get("zonas"):
        junta(_nomes_zonas(L, f["zonas"]))
    if f.get("metodos"):
        junta(_nomes_com_metodo(L, f["metodos"]))
    hoje = nowdate()
    venc = f.get("vencimento") or []
    if pendentes:
        filtros.append(["outstanding_amount", "!=", 0])
        if "vencidos" in venc and "por_vencer" not in venc:
            filtros.append(["due_date", "<", hoje])
        elif "por_vencer" in venc and "vencidos" not in venc:
            filtros.append(["due_date", ">=", hoje])
        liq = [x for x in venc if x in ("sem", "parcial")]
        if len(liq) == 1:
            cond = "outstanding_amount = grand_total" if liq[0] == "sem" else "(outstanding_amount != grand_total)"
            junta(frappe.db.sql(f"select name from `tab{dt}` where docstatus = 1 and outstanding_amount != 0 and {cond}", pluck=True) or ["__nenhum__"])
    prazo = f.get("prazo") or []
    if len(prazo) == 1:
        filtros.append(["due_date", "<" if prazo[0] == "vencidos" else ">=", hoje])
    if nomes is not None:
        filtros.append(["name", "in", list(nomes) or ["__nenhum__"]])
    base = ["name", "posting_date", "due_date", L["parte"], L["nome"], "is_return", "grand_total", "net_total", "total",
            "discount_amount", "total_taxes_and_charges", "outstanding_amount", L["morada"], L["ref"], "currency", "owner"]
    for x in ("orbit_tipo_doc", "orbit_marca", "tax_id", "posting_time", "is_pos"):
        if _tem(dt, x):
            base.append(x)
    return frappe.get_list(dt, filters=filtros, fields=list(dict.fromkeys(base + list(campos))),
                           order_by="posting_date asc, posting_time asc, name asc" if _tem(dt, "posting_time") else "posting_date asc, name asc",
                           limit_page_length=MAX_DOCS)


def _num_docs(L, docs):
    """N.º a mostrar: o do programa certificado; nas compras o n.º do fornecedor; senão o do Orbit."""
    nums = _numeros(L["dt"], [d.name for d in docs])
    out = {}
    for d in docs:
        n = (nums.get(d.name) or ("",))[0]
        if L["dt"] == "Purchase Invoice":
            n = d.get("bill_no") or n
        out[d.name] = n or d.name
    return out


def _moradas(L, docs):
    ns = list({d.get(L["morada"]) for d in docs if d.get(L["morada"])})
    if not ns:
        return {}
    return {a.name: a for a in frappe.get_all("Address", filters={"name": ["in", ns]}, fields=["name", "state", "country"])}


def _nifs_partes(L, docs):
    if docs and docs[0].get("tax_id") is not None and _tem(L["dt"], "tax_id"):
        falta = list({d.get(L["parte"]) for d in docs if not d.get("tax_id")})
    else:
        falta = list({d.get(L["parte"]) for d in docs})
    t = {x.name: x.tax_id for x in frappe.get_all(L["parte_dt"], filters={"name": ["in", falta]}, fields=["name", "tax_id"])} if falta else {}
    return {d.name: (d.get("tax_id") or t.get(d.get(L["parte"])) or "") for d in docs}


def _taxas_doc(L, nomes):
    """{doc: (impostos, retenções)}: as linhas de retenção (conta 2421… ou «Retenção») contam à parte."""
    if not nomes:
        return {}
    dt_t = L["taxas"]
    campo_sinal = ", add_deduct_tax" if dt_t == "Purchase Taxes and Charges" else ""
    out = {}
    for t in frappe.db.sql(f"""select parent, account_head, description, tax_amount{campo_sinal} from `tab{dt_t}`
            where parenttype = %s and parent in %s""", (L["dt"], tuple(nomes)), as_dict=True):
        v = flt(t.tax_amount) * (-1 if t.get("add_deduct_tax") == "Deduct" else 1)
        imp, ret = out.get(t.parent, (0.0, 0.0))
        if _e_retencao(t):
            ret += -v
        else:
            imp += v
        out[t.parent] = (imp, ret)
    return out


def _e_retencao(t):
    conta = (t.get("account_head") or "")
    return conta.startswith("2421") or "reten" in (t.get("description") or "").lower() or "reten" in conta.lower()


def _metodos(L, docs):
    """{doc: ({método: valor}, desconto financeiro)} pelas linhas de pagamento dos recibos e pelos pagamentos POS."""
    nomes = [d.name for d in docs]
    out = {n: ({}, 0.0) for n in nomes}
    if not nomes:
        return out
    refs = frappe.db.sql("""select per.reference_name doc, per.allocated_amount alocado, pe.name pe, pe.mode_of_payment modo,
            ifnull(pe.orbit_desconto_financeiro, 0) desconto from `tabPayment Entry Reference` per
        join `tabPayment Entry` pe on pe.name = per.parent where pe.docstatus = 1 and per.reference_doctype = %s
        and per.reference_name in %s""", (L["dt"], tuple(nomes)), as_dict=True) \
        if _tem("Payment Entry", "orbit_desconto_financeiro") else \
        frappe.db.sql("""select per.reference_name doc, per.allocated_amount alocado, pe.name pe, pe.mode_of_payment modo,
            0 desconto from `tabPayment Entry Reference` per join `tabPayment Entry` pe on pe.name = per.parent
        where pe.docstatus = 1 and per.reference_doctype = %s and per.reference_name in %s""", (L["dt"], tuple(nomes)), as_dict=True)
    pes = list({r.pe for r in refs})
    tot_pe, linhas_pe = {}, {}
    if pes:
        for r in frappe.db.sql("""select parent, sum(allocated_amount) s from `tabPayment Entry Reference`
                where parent in %s group by parent""", (tuple(pes),), as_dict=True):
            tot_pe[r.parent] = flt(r.s)
        if frappe.db.table_exists("Pagamento do Recibo"):
            for r in frappe.db.sql("""select parent, metodo, valor from `tabPagamento do Recibo` where parent in %s""", (tuple(pes),), as_dict=True):
                linhas_pe.setdefault(r.parent, []).append(r)
    for r in refs:
        m, dfin = out[r.doc]
        parte = flt(r.alocado) / tot_pe[r.pe] if tot_pe.get(r.pe) else 1
        desc = flt(r.desconto) * parte
        pago = flt(r.alocado) - desc
        ls = linhas_pe.get(r.pe)
        if ls:
            soma = sum(flt(x.valor) for x in ls) or 1
            for x in ls:
                m[x.metodo] = m.get(x.metodo, 0) + pago * flt(x.valor) / soma
        else:
            m[r.modo or "Não indicado"] = m.get(r.modo or "Não indicado", 0) + pago
        out[r.doc] = (m, dfin + desc)
    if L["dt"] == "Sales Invoice":
        pos = [d.name for d in docs if cint(d.get("is_pos"))]
        if pos:
            for r in frappe.db.sql("""select parent, mode_of_payment, amount from `tabSales Invoice Payment`
                    where parent in %s and amount != 0""", (tuple(pos),), as_dict=True):
                m, dfin = out[r.parent]
                m[r.mode_of_payment] = m.get(r.mode_of_payment, 0) + flt(r.amount)
    return out


ROT_METODO = {"Cash": "Numerário", "Wire Transfer": "Transferência bancária", "Cheque": "Cheque",
              "Credit Card": "Cartão de crédito", "Bank Draft": "Transferência"}


def _txt_metodos(m):
    return ", ".join(f"{ROT_METODO.get(k, k)}: {_eur(v)}" for k, v in m.items() if abs(v) >= 0.005)


def _eur(v):
    s = f"{flt(v):,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return s + "€"


def _base_linha(L, d, nums, nifs, moradas):
    a = moradas.get(d.get(L["morada"])) or {}
    return {"name": d.name, "doctype": L["dt"], "tipo": _tipo(d), "numero": nums.get(d.name, d.name),
            "ref": d.get(L["ref"]) or "", "data": str(d.posting_date or ""), "venc": str(d.due_date or ""),
            "parte": d.get(L["nome"]) or d.get(L["parte"]) or "", "parte_id": d.get(L["parte"]) or "",
            "pais": a.get("country") or "", "nif": nifs.get(d.name, ""), "zona": a.get("state") or "",
            "serie": d.get("orbit_marca") or ""}


def _pagina(linhas, pagina, por=POR_PAGINA):
    p = max(cint(pagina) or 1, 1)
    return linhas[(p - 1) * por: p * por]


def _resumo_docs(linhas, dfin_total, ret_total):
    return [("Qtd. Docs.", len(linhas), "n"), ("Ilíquido", sum(l["iliquido"] for l in linhas), "e"),
            ("Descontos", sum(l["desc"] for l in linhas), "e"), ("Total Liq.", sum(l["liquido"] for l in linhas), "e"),
            ("Impostos", sum(l["impostos"] for l in linhas), "e"), ("Retenções", ret_total, "e"),
            ("Desc. Financeiro", dfin_total, "e"), ("Total", sum(l["total"] for l in linhas), "e")]


# ── definição de cada consulta (o que o ecrã mostra na Filtragem) ────────────────────────────────────────────────────
@frappe.whitelist()
def definicao(consulta: str):
    c, L = _cons(consulta)
    dt = L["dt"]
    emp = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
    empresas = frappe.get_all("Company", pluck="name", order_by="name asc")
    seg = []
    nomes = {"partes": "Segmentar por <b>%s</b>" % L["rots"], "metodos": "Segmentar por <b>Métodos de Pagamento</b>",
             "docs": "Segmentar por <b>Documentos e Séries</b>", "artigos": "Segmentar por <b>Artigos</b>",
             "categorias": "Segmentar por <b>Categorias</b>", "zonas": "Segmentar por <b>Zonas Geográficas</b>",
             "vencimento": "Segmentar por <b>Vencimento / Liquidação</b>", "prazo": "Segmentar por <b>Prazo de Vencimento</b>",
             "ordem": "<b>Ordenação</b>"}
    for s in c["seg"]:
        seg.append({"k": s, "r": nomes[s], "opcoes": _opcoes_seg(c, L, s), "pesquisa": s in ("partes", "artigos")})
    return {"consulta": consulta, "motor": c["motor"], "lado": c["lado"], "titulo": c["titulo"], "sub": c["sub"],
            "listagem": [{"v": v, "r": r} for v, r in c.get("listagem", [])],
            "listagem_omissao": c.get("listagem_omissao") or (c.get("listagem") or [("", "")])[0][0],
            "controlar": [{"v": v, "r": r} for v, r in c.get("controlar", [])], "periodo": c.get("periodo", ""),
            "hoje": bool(c.get("hoje")), "botao": c.get("botao") or "Filtrar", "exportar": bool(c.get("exportar")),
            "pdf": [{"v": v, "r": r} for v, r in c["pdf"]], "csv": [{"v": v, "r": r} for v, r in c["csv"]],
            "segmentos": seg, "empresa": emp, "empresas": empresas if len(empresas) > 1 else [],
            "parte_rot": L["rot"], "variantes": [{"v": v, "r": r} for v, r in VARIANTES] if c["motor"] == "mapas_iva" else []}


def _opcoes_seg(c, L, s):
    dt = L["dt"]
    if s == "partes":
        r = frappe.db.sql(f"""select distinct `{L['parte']}` v, `{L['nome']}` r from `tab{dt}` where docstatus = 1
            order by 2 limit 2000""", as_dict=True)
        return [{"v": x.v, "r": x.r or x.v} for x in r if x.v]
    if s == "metodos":
        return [{"v": m, "r": ROT_METODO.get(m, m)} for m in frappe.get_all("Mode of Payment", filters={"enabled": 1}, pluck="name", order_by="name asc")]
    if s == "docs":
        out = [{"v": "t:" + t, "r": t, "g": "Documentos"} for t in TIPOS_DOC[c["lado"]]]
        if _tem(dt, "orbit_marca"):
            out += [{"v": "s:" + x, "r": x, "g": "Séries (marcas)"} for x in
                    frappe.get_all(dt, filters={"orbit_marca": ["is", "set"], "docstatus": 1}, distinct=True, pluck="orbit_marca", order_by="orbit_marca asc") if x]
        return out
    if s == "artigos":
        r = frappe.db.sql(f"""select distinct i.item_code v, i.item_name r from `tab{L['itens']}` i join `tab{dt}` d
            on d.name = i.parent where d.docstatus = 1 order by 2 limit 3000""", as_dict=True)
        return [{"v": x.v, "r": f"{x.r} ({x.v})" if x.r and x.r != x.v else x.v} for x in r if x.v]
    if s == "categorias":
        r = frappe.db.sql(f"""select distinct i.item_group from `tab{L['itens']}` i join `tab{dt}` d on d.name = i.parent
            where d.docstatus = 1 order by 1""", pluck=True)
        return [{"v": x, "r": x} for x in r if x]
    if s == "zonas":
        r = frappe.db.sql(f"""select distinct a.state from `tab{dt}` d join `tabAddress` a on a.name = d.`{L['morada']}`
            where d.docstatus = 1 and ifnull(a.state, '') != '' order by 1""", pluck=True)
        return [{"v": x, "r": x} for x in r]
    if s == "vencimento":
        return [{"v": "vencidos", "r": "Vencidos", "g": "Vencimento"}, {"v": "por_vencer", "r": "Por vencer", "g": "Vencimento"},
                {"v": "sem", "r": "Sem pagamento", "g": "Liquidação"}, {"v": "parcial", "r": "Pagamento parcial", "g": "Liquidação"}]
    if s == "prazo":
        return [{"v": "vencidos", "r": "Vencidos"}, {"v": "por_vencer", "r": "Dentro do prazo"}]
    if s == "ordem":
        return [{"v": v, "r": r} for v, r in ORDENS.get(c["motor"], [])]
    return []


def _norm(f):
    """«Documentos e Séries» chega como lista de «t:…»/«s:…»."""
    docs = f.pop("docs", None) or []
    if docs:
        f["tipos"] = [x[2:] for x in docs if x.startswith("t:")] or f.get("tipos")
        f["series"] = [x[2:] for x in docs if x.startswith("s:")] or f.get("series")
    return f


@frappe.whitelist()
def consultar(consulta: str, filtros: str = None, pagina: int = 1):
    c, L = _cons(consulta)
    f = _norm(_f(filtros))
    return MOTORES[c["motor"]](c, L, f, pagina)


# ── Extrato ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _extrato_linhas(L, f):
    docs = _docs(L, f, campos=("bill_no",) if L["dt"] == "Purchase Invoice" else ())
    nomes = [d.name for d in docs]
    nums, nifs, mor = _num_docs(L, docs), _nifs_partes(L, docs), _moradas(L, docs)
    dcom = _desc_com(CONF_LISTA[L["dt"]], nomes) if L["dt"] == "Sales Invoice" else {}
    tx, met = _taxas_doc(L, nomes), _metodos(L, docs)
    linhas, acum, dfin_t, ret_t = [], 0.0, 0.0, 0.0
    for d in docs:
        l = _base_linha(L, d, nums, nifs, mor)
        dc = dcom.get(d.name, 0) * (-1 if cint(d.is_return) else 1)
        imp, ret = tx.get(d.name, (flt(d.total_taxes_and_charges), 0.0))
        m, dfin = met.get(d.name, ({}, 0.0))
        acum += flt(d.grand_total)
        dfin_t += dfin
        ret_t += ret
        l.update({"iliquido": flt(d.total) + dc, "desc": dc + flt(d.discount_amount), "liquido": flt(d.net_total),
                  "impostos": imp, "retencoes": ret, "desc_fin": dfin, "total": flt(d.grand_total), "acumulado": acum,
                  "metodos": _txt_metodos(m), "divida": flt(d.outstanding_amount)})
        linhas.append(l)
    return linhas, dfin_t, ret_t


COLS_EXTRATO = [("tipo", "Tipo Doc.", "t"), ("numero", "N.º Doc.", "doc"), ("ref", "Ref.ª", "t"), ("data", "Data de Emissão", "d"),
                ("parte", "", "parte"), ("nif", "Contribuinte", "t"), ("zona", "Zona geográfica", "t"),
                ("metodos", "Métodos de Pagamento", "t"), ("iliquido", "Total Ilíq.", "e"), ("desc", "Desc.", "e"),
                ("liquido", "Total Liq.", "e"), ("impostos", "Impostos", "e"), ("desc_fin", "Desc. Financeiro", "e"),
                ("total", "Total", "e"), ("acumulado", "Acumulado", "e")]


def _cols(cols, L):
    out = []
    for k, r, t in cols:
        if k == "ref":
            r = "Ref.ª Cliente" if L["dt"] == "Sales Invoice" else "Ref.ª Interna"
        if k == "parte" and not r:
            r = L["rot_parte"]
        out.append({"k": k, "r": r or L["rot"], "t": t})
    return out


def _m_extrato(c, L, f, pagina):
    linhas, dfin_t, ret_t = _extrato_linhas(L, f)
    cols = _cols(COLS_EXTRATO, L)
    if L["dt"] == "Purchase Invoice":
        cols = [x for x in cols if x["k"] not in ("zona", "metodos")]
    tot = {k: sum(l[k] for l in linhas) for k in ("iliquido", "desc", "liquido", "impostos", "desc_fin", "total")}
    return {"modo": "tabela", "colunas": cols, "linhas": _pagina(linhas, pagina), "total": len(linhas),
            "por": POR_PAGINA, "totais": tot, "resumo": _resumo_docs(linhas, dfin_t, ret_t), "acoes": True}


# ── Análise ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _linhas_artigos(L, f, docs=None):
    """As linhas de artigo dos documentos filtrados, com o total com IVA de cada linha."""
    docs = docs if docs is not None else _docs(L, f)
    if not docs:
        return docs, []
    por = {d.name: d for d in docs}
    cond, vals = "", {"nomes": tuple(por)}
    if f.get("artigos"):
        cond += " and i.item_code in %(artigos)s"
        vals["artigos"] = tuple(f["artigos"])
    if f.get("categorias"):
        cond += " and i.item_group in %(cats)s"
        vals["cats"] = tuple(f["categorias"])
    linhas = frappe.db.sql(f"""select i.name, i.parent, i.item_code, i.item_name, i.item_group, i.qty, i.uom, i.stock_uom,
            i.net_amount, i.amount, i.rate from `tab{L['itens']}` i where i.parent in %(nomes)s {cond} order by i.idx""",
                           vals, as_dict=True)
    imp = {}
    if frappe.db.table_exists("Item Wise Tax Detail") and linhas:
        ret_rows = set(frappe.db.sql(f"""select name from `tab{L['taxas']}` where parent in %(nomes)s and
            (account_head like '2421%%' or lower(description) like '%%reten%%')""", vals, pluck=True))
        for r in frappe.db.sql("""select item_row, tax_row, amount from `tabItem Wise Tax Detail` where parent in %(nomes)s""", vals, as_dict=True):
            if r.tax_row not in ret_rows:
                imp[r.item_row] = imp.get(r.item_row, 0) + flt(r.amount)
    for x in linhas:
        d = por[x.parent]
        x.data = str(d.posting_date)
        x.hora = str(d.get("posting_time") or "")
        x.parte = d.get(L["parte"])
        x.total_iva = flt(x.net_amount) + imp.get(x.name, 0)
    return docs, linhas


def _eans(codigos):
    if not codigos:
        return {}
    out = {}
    for r in frappe.get_all("Item Barcode", filters={"parent": ["in", list(codigos)]}, fields=["parent", "barcode"], order_by="idx asc"):
        out.setdefault(r.parent, r.barcode)
    return out


def _m_analise(c, L, f, pagina, tudo=False):
    docs, linhas = _linhas_artigos(L, f)
    modo = f.get("listagem") or "data"
    grupos = {}
    for x in linhas:
        if modo == "artigo":
            k = (x.item_code,)
        elif modo == "categorias":
            k = (x.item_group or "Sem categoria",)
        elif modo == "dia_hora":
            dia = getdate(x.data).weekday()
            k = (dia, (x.hora or "00")[:2].zfill(2) if ":" in (x.hora or "") else "00")
        else:
            k = (x.data, x.item_code)
        g = grupos.setdefault(k, {"qtd": 0.0, "liq": 0.0, "tot": 0.0, "x": x})
        g["qtd"] += flt(x.qty)
        g["liq"] += flt(x.net_amount)
        g["tot"] += flt(x.total_iva)
    eans = _eans({g["x"].item_code for g in grupos.values()}) if modo in ("data", "artigo") else {}
    out = []
    for k, g in grupos.items():
        x = g["x"]
        if modo == "categorias":
            tit, sub, data = k[0], "", ""
        elif modo == "dia_hora":
            tit, sub, data = f"{DIAS[k[0]]}, {k[1]}h", "", ""
        else:
            tit, sub = x.item_name or x.item_code, (f"EAN: {eans[x.item_code]}" if eans.get(x.item_code) else f"Ref.: {x.item_code}")
            data = x.data if modo == "data" else ""
        out.append({"data": data, "titulo": tit, "sub": sub, "item": x.item_code if modo in ("data", "artigo") else "",
                    "medio": g["liq"] / g["qtd"] if g["qtd"] else 0, "qtd": g["qtd"], "un": x.uom or x.stock_uom or "Uni.",
                    "total": g["tot"], "ordem_k": k})
    ordem = f.get("ordem") or ("data" if modo == "data" else "total")
    if ordem == "total":
        out.sort(key=lambda r: -r["total"])
    elif ordem == "qtd":
        out.sort(key=lambda r: -r["qtd"])
    elif ordem == "nome":
        out.sort(key=lambda r: str(r["titulo"]).lower())
    else:
        out.sort(key=lambda r: (str(r["data"]), str(r["ordem_k"])))
    for r in out:
        r.pop("ordem_k", None)
    tx = _taxas_doc(L, [d.name for d in docs])
    met = _metodos(L, docs)
    dcom = _desc_com(CONF_LISTA[L["dt"]], [d.name for d in docs]) if L["dt"] == "Sales Invoice" else {}
    il = sum(flt(d.total) + dcom.get(d.name, 0) * (-1 if cint(d.is_return) else 1) for d in docs)
    desc = sum(dcom.get(d.name, 0) * (-1 if cint(d.is_return) else 1) + flt(d.discount_amount) for d in docs)
    resumo = [("Qtd. Docs.", len(docs), "n"), ("Qtd. Artigos Únicos", len({x.item_code for x in linhas}), "n"),
              (f"Qtd. {L['rots']}", len({d.get(L['parte']) for d in docs}), "n"), ("Ilíquido", il, "e"), ("Descontos", desc, "e"),
              ("Total Líquido", sum(flt(d.net_total) for d in docs), "e"),
              ("Impostos", sum(tx.get(d.name, (flt(d.total_taxes_and_charges), 0))[0] for d in docs), "e"),
              ("Retenções", sum(tx.get(d.name, (0, 0))[1] for d in docs), "e"),
              ("Desc. Financeiro", sum(met.get(d.name, ({}, 0))[1] for d in docs), "e"),
              ("Total", sum(flt(d.grand_total) for d in docs), "e")]
    if tudo:
        return out, linhas, resumo
    return {"modo": "cartoes", "linhas": _pagina(out, pagina), "total": len(out), "por": POR_PAGINA, "resumo": resumo,
            "listagem": modo}


# ── Mapas de IVA ───────────────────────────────────────────────────────────────────────────────────────────────────
VARIANTES = [("global", "Global"), ("tipo_artigo", "Por tipo de artigo"), ("tipo_doc", "Tipo de Documento"),
             ("serie", "Séries de Documentos"), ("zona", "Zona geográfica"), ("exterior", "Vendas para o Exterior")]


def _designacao(rate, motivo):
    rate = flt(rate)
    if rate:
        d, z = TAXAS_ZONA.get(round(rate), ("IVA", "PT"))
        return d, z
    from orbit.faturacao.base import MOTIVOS_ISENCAO
    return (MOTIVOS_ISENCAO.get(motivo) or "Isento"), "---"


def _iva_linhas(L, f, docs=None):
    """[(doc, linha, designação, taxa, zona fiscal, incidência, imposto)] — uma por linha de artigo e taxa."""
    docs = docs if docs is not None else _docs(L, f)
    if not docs:
        return docs, []
    nomes = tuple(d.name for d in docs)
    por = {d.name: d for d in docs}
    itens = frappe.db.sql(f"""select i.name, i.parent, i.item_code, i.net_amount, i.item_tax_template
            {', i.orbit_motivo_isencao' if _tem(L['itens'], 'orbit_motivo_isencao') else ''}
        from `tab{L['itens']}` i where i.parent in %s""", (nomes,), as_dict=True)
    taxas = {t.name: t for t in frappe.db.sql(f"""select name, parent, account_head, description
            {', add_deduct_tax' if L['taxas'] == 'Purchase Taxes and Charges' else ''}
        from `tab{L['taxas']}` where parent in %s""", (nomes,), as_dict=True)}
    det = {}
    if frappe.db.table_exists("Item Wise Tax Detail"):
        for r in frappe.db.sql("""select item_row, tax_row, rate, amount, taxable_amount from `tabItem Wise Tax Detail`
                where parent in %s""", (nomes,), as_dict=True):
            t = taxas.get(r.tax_row)
            if not t or _e_retencao(t):
                continue
            s = -1 if t.get("add_deduct_tax") == "Deduct" else 1
            if round(flt(r.rate)) not in TAXAS_ZONA and flt(r.rate) and abs(flt(r.amount)) < 0.005:
                continue   # linhas de imposto a zero que não são IVA (ex.: ecovalor por linha)
            det.setdefault(r.item_row, []).append((flt(r.rate), flt(r.taxable_amount), s * flt(r.amount),
                                                   t.description or t.account_head or ""))
    motivos_itt = {}
    if frappe.get_meta("Item Tax Template").has_field("orbit_motivo_isencao"):
        motivos_itt = dict(frappe.db.sql("select name, orbit_motivo_isencao from `tabItem Tax Template`"))
    from orbit.faturacao.base import codigo_motivo
    out = []
    for i in itens:
        ds = det.get(i.name) or []
        com = [x for x in ds if x[0]]
        if com:
            for rate, base, val, desc in com:
                des, z = _designacao(rate, "") if round(rate) in TAXAS_ZONA else ((desc or "Imposto").split(" - ")[0], "---")
                out.append((por[i.parent], i, des, rate, z, base or flt(i.net_amount), val))
        else:
            mot = codigo_motivo(i.get("orbit_motivo_isencao")) or codigo_motivo(motivos_itt.get(i.item_tax_template))
            des, z = _designacao(0, mot)
            out.append((por[i.parent], i, des, 0.0, z, flt(i.net_amount), 0.0))
    return docs, out


def _agrupar_iva(rows):
    g = {}
    for _d, _i, des, rate, z, base, val in rows:
        k = (des, rate, z)
        x = g.setdefault(k, [0.0, 0.0])
        x[0] += base
        x[1] += val
    linhas, acum = [], 0.0
    for (des, rate, z), (base, val) in sorted(g.items(), key=lambda kv: (-kv[0][1], kv[0][0])):
        acum += val
        linhas.append({"designacao": des, "valor": f"{rate:g}%".replace(".", ","), "zona_fiscal": z, "incidencia": base, "total": val, "acumulado": acum})
    return linhas


COLS_IVA = [{"k": "designacao", "r": "Designação", "t": "t"}, {"k": "valor", "r": "Valor", "t": "num"},
            {"k": "zona_fiscal", "r": "Zona Fiscal", "t": "t"}, {"k": "incidencia", "r": "Incidência", "t": "e"},
            {"k": "total", "r": "Total", "t": "e"}, {"k": "acumulado", "r": "Acumulado", "t": "e"}]


def _m_mapas_iva(c, L, f, pagina):
    docs, rows = _iva_linhas(L, f)
    var = f.get("variante") or "global"
    chave = None
    if var == "tipo_artigo":
        stock = dict(frappe.db.sql("select name, is_stock_item from `tabItem` where name in %s",
                                   (tuple({r[1].item_code for r in rows if r[1].item_code}) or ("",),)))
        chave = lambda r: "Produtos" if cint(stock.get(r[1].item_code)) else "Serviços"  # noqa: E731
    elif var == "tipo_doc":
        chave = lambda r: _tipo(r[0])  # noqa: E731
    elif var == "serie":
        chave = lambda r: r[0].get("orbit_marca") or "Sem série"  # noqa: E731
    elif var in ("zona", "exterior"):
        mor = _moradas(L, docs)
        if var == "zona":
            chave = lambda r: (mor.get(r[0].get(L["morada"])) or {}).get("state") or "Sem zona"  # noqa: E731
        else:
            rows = [r for r in rows if ((mor.get(r[0].get(L["morada"])) or {}).get("country") or "Portugal") != "Portugal"]
            chave = lambda r: (mor.get(r[0].get(L["morada"])) or {}).get("country")  # noqa: E731
    if chave is None:
        grupos = [{"titulo": "", "linhas": _agrupar_iva(rows)}]
    else:
        por = {}
        for r in rows:
            por.setdefault(chave(r), []).append(r)
        grupos = [{"titulo": k, "linhas": _agrupar_iva(v)} for k, v in sorted(por.items(), key=lambda kv: str(kv[0]))]
    for g in grupos:
        g["totais"] = {"incidencia": sum(l["incidencia"] for l in g["linhas"]), "total": sum(l["total"] for l in g["linhas"])}
    return {"modo": "grupos", "colunas": COLS_IVA, "grupos": grupos, "variante": var,
            "totais": {"incidencia": sum(r[5] for r in rows), "total": sum(r[6] for r in rows)}}


def _m_encontro_iva(c, L, f, pagina):
    _docs_v, v = _iva_linhas(LADOS["vendas"], f)
    fc = dict(f)
    fc.pop("partes", None)
    _docs_c, cpr = _iva_linhas(LADOS["compras"], fc)
    g = {}
    for r in v:
        if r[3] and round(r[3]) in TAXAS_ZONA:
            g.setdefault((r[2], r[3], r[4]), [0.0, 0.0])[0] += r[6]
    for r in cpr:
        if r[3] and round(r[3]) in TAXAS_ZONA:
            g.setdefault((r[2], r[3], r[4]), [0.0, 0.0])[1] += r[6]
    linhas, acum = [], 0.0
    for (des, rate, z), (vv, cc) in sorted(g.items(), key=lambda kv: (-kv[0][1], kv[0][0])):
        acum += vv - cc
        linhas.append({"designacao": des, "valor": f"{rate:g}%".replace(".", ","), "zona_fiscal": z, "vendas": vv, "compras": cc,
                       "total": vv - cc, "acumulado": acum})
    cols = [COLS_IVA[0], COLS_IVA[1], COLS_IVA[2], {"k": "total", "r": "Total", "t": "e"}, {"k": "acumulado", "r": "Acumulado", "t": "e"}]
    return {"modo": "grupos", "colunas": cols, "grupos": [{"titulo": "", "linhas": linhas, "totais": {"total": acum}}],
            "totais": {"total": acum}, "nota": "Total = IVA liquidado nas vendas − IVA dedutível nas compras."}


# ── Pendentes ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _pend_linhas(L, f):
    docs = _docs(L, f, campos=("bill_no",) if L["dt"] == "Purchase Invoice" else (), pendentes=True)
    nums, nifs, mor = _num_docs(L, docs), _nifs_partes(L, docs), _moradas(L, docs)
    hoje = getdate(nowdate())
    out = []
    for d in docs:
        l = _base_linha(L, d, nums, nifs, mor)
        tot, pend = flt(d.grand_total), flt(d.outstanding_amount)
        atraso = max((hoje - getdate(d.due_date)).days, 0) if d.due_date and pend > 0 else 0
        l.update({"total": tot, "pago": tot - pend, "pendente": pend, "pct": round(100 * pend / tot, 2) if tot else 0, "atraso": atraso})
        out.append(l)
    return out


def _por_parte(linhas):
    g = {}
    for l in linhas:
        p = g.setdefault(l["parte_id"], {"parte_id": l["parte_id"], "parte": l["parte"], "nif": l["nif"], "zona": l["zona"],
                                         "qtd": 0, "total": 0.0, "pago": 0.0, "pendente": 0.0, "atrasos": [], "docs": []})
        p["qtd"] += 1
        p["total"] += l["total"]
        p["pago"] += l["pago"]
        p["pendente"] += l["pendente"]
        p["atrasos"].append(l["atraso"])
        p["docs"].append(l)
        if l["zona"] and not p["zona"]:
            p["zona"] = l["zona"]
    for p in g.values():
        p["pct"] = round(100 * p["pendente"] / p["total"], 2) if p["total"] else 0
        p["atraso"] = round(sum(p["atrasos"]) / len(p["atrasos"])) if p["atrasos"] else 0
        p.pop("atrasos")
    return list(g.values())


def _resumo_pend(linhas):
    tot = sum(l["total"] for l in linhas)
    pend = sum(l["pendente"] for l in linhas)
    atrasos = [l["atraso"] for l in linhas]
    return [("Qtd. Docs.", len(linhas), "n"), ("Total", tot, "e"), ("Total Pago", sum(l["pago"] for l in linhas), "e"),
            ("Valor Pendente", pend, "e"), ("Pgto. em Falta", (round(100 * pend / tot, 2) if tot else 0), "p"),
            ("Média de Atraso", (round(sum(atrasos) / len(atrasos), 2) if atrasos else 0), "dias")]


COLS_PEND_DOC = [{"k": "tipo", "r": "Tipo Doc.", "t": "t"}, {"k": "numero", "r": "N.º Doc.", "t": "doc"},
                 {"k": "parte", "r": "", "t": "parte"}, {"k": "data", "r": "Data Emissão", "t": "d"},
                 {"k": "venc", "r": "Data Venc.", "t": "d"}, {"k": "total", "r": "Total", "t": "e"},
                 {"k": "pago", "r": "Pago", "t": "e"}, {"k": "pendente", "r": "Pendente", "t": "e"},
                 {"k": "atraso", "r": "Atraso (Dias)", "t": "dias"}]


def _ordenar_partes(ps, ordem):
    if ordem == "pendente":
        ps.sort(key=lambda p: -p["pendente"])
    elif ordem == "atraso":
        ps.sort(key=lambda p: -p["atraso"])
    elif ordem == "vendas":
        ps.sort(key=lambda p: -p.get("vendas", 0))
    elif ordem == "saldo":
        ps.sort(key=lambda p: -p.get("saldo_total", 0))
    else:
        ps.sort(key=lambda p: str(p["parte"]).lower())


def _m_pendentes(c, L, f, pagina):
    linhas = _pend_linhas(L, f)
    resumo = _resumo_pend(linhas)
    cols = [dict(x, r=x["r"] or L["rot"]) for x in COLS_PEND_DOC]
    if (f.get("listagem") or c.get("listagem_omissao")) == "data":
        if f.get("ordem") == "pendente":
            linhas.sort(key=lambda l: -l["pendente"])
        elif f.get("ordem") == "atraso":
            linhas.sort(key=lambda l: -l["atraso"])
        return {"modo": "tabela", "colunas": cols, "linhas": _pagina(linhas, pagina), "total": len(linhas), "por": POR_PAGINA,
                "totais": {k: sum(l[k] for l in linhas) for k in ("total", "pago", "pendente")}, "resumo": resumo, "acoes": True}
    ps = _por_parte(linhas)
    _ordenar_partes(ps, f.get("ordem") or "nome")
    nums = [{"k": "qtd", "r": "Qtd. Docs.", "t": "n"}, {"k": "zona", "r": "Zona geográfica", "t": "t"},
            {"k": "total", "r": "Total", "t": "e"}, {"k": "pago", "r": "Pago", "t": "e"},
            {"k": "pendente", "r": "Pendente", "t": "pend"}, {"k": "atraso", "r": "Atraso (Dias)", "t": "dias"}]
    if L["dt"] == "Purchase Invoice":
        nums = [x for x in nums if x["k"] != "zona"]
    return {"modo": "partes", "numeros": nums, "linhas": _pagina(ps, pagina), "total": len(ps), "por": POR_PAGINA,
            "resumo": resumo, "colunas_docs": cols, "parte_rot": L["rot"]}


# ── Histórico ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _hist_partes(L, f):
    docs = _docs(L, f, campos=("bill_no",) if L["dt"] == "Purchase Invoice" else ())
    nums, nifs, mor = _num_docs(L, docs), _nifs_partes(L, docs), _moradas(L, docs)
    ps = {}
    for d in docs:
        l = _base_linha(L, d, nums, nifs, mor)
        l.update({"total": flt(d.grand_total), "pago": flt(d.grand_total) - flt(d.outstanding_amount), "saldo": flt(d.outstanding_amount)})
        p = ps.setdefault(d.get(L["parte"]), {"parte_id": d.get(L["parte"]), "parte": l["parte"], "nif": l["nif"],
                                              "vendas": 0.0, "saldo_periodo": 0.0, "saldo_total": 0.0, "qtd": 0, "docs": []})
        p["vendas"] += l["total"]
        p["saldo_periodo"] += l["saldo"]
        p["qtd"] += 1
        p["docs"].append(l)
    if ps:
        cond = {"docstatus": 1, "company": _empresa(f), L["parte"]: ["in", list(ps)]}
        if f.get("fim"):
            cond["posting_date"] = ["<=", f["fim"]]
        for r in frappe.get_list(L["dt"], filters=cond, fields=[L["parte"], "outstanding_amount"], limit_page_length=0):
            ps[r.get(L["parte"])]["saldo_total"] += flt(r.outstanding_amount)
    return list(ps.values()), docs


def _m_historico(c, L, f, pagina):
    ps, docs = _hist_partes(L, f)
    _ordenar_partes(ps, f.get("ordem") or "nome")
    rot = "Vendas Período" if L["dt"] == "Sales Invoice" else "Compras Período"
    nums = [{"k": "vendas", "r": rot, "t": "e"}, {"k": "saldo_periodo", "r": "Saldo Período", "t": "e"},
            {"k": "saldo_total", "r": "Saldo Total", "t": "e"}, {"k": "qtd", "r": "Qtd. Docs.", "t": "n"}]
    cols = [{"k": "tipo", "r": "Tipo Doc.", "t": "t"}, {"k": "numero", "r": "N.º Doc.", "t": "doc"},
            {"k": "data", "r": "Data Emissão", "t": "d"}, {"k": "venc", "r": "Data Venc.", "t": "d"},
            {"k": "total", "r": "Total", "t": "e"}, {"k": "pago", "r": "Conciliado", "t": "e"}, {"k": "saldo", "r": "Saldo", "t": "e"}]
    resumo = [("Qtd. Docs.", len(docs), "n"), (f"Qtd. {L['rots']}", len(ps), "n"), (rot, sum(p["vendas"] for p in ps), "e"),
              ("Saldo Período", sum(p["saldo_periodo"] for p in ps), "e"), ("Saldo Total", sum(p["saldo_total"] for p in ps), "e")]
    return {"modo": "partes", "numeros": nums, "linhas": _pagina(ps, pagina), "total": len(ps), "por": POR_PAGINA,
            "resumo": resumo, "colunas_docs": cols, "parte_rot": L["rot"]}


# ── Listagem de documentos ─────────────────────────────────────────────────────────────────────────────────────────
def _list_linhas(L, f):
    docs = _docs(L, f, campos=("bill_no",) if L["dt"] == "Purchase Invoice" else ())
    nums, nifs, mor, met = _num_docs(L, docs), _nifs_partes(L, docs), _moradas(L, docs), _metodos(L, docs)
    out = []
    for d in docs:
        l = _base_linha(L, d, nums, nifs, mor)
        l.update({"total": flt(d.grand_total), "conciliado": flt(d.grand_total) - flt(d.outstanding_amount),
                  "metodos": _txt_metodos(met.get(d.name, ({}, 0))[0])})
        out.append(l)
    return out


def _m_listagem(c, L, f, pagina):
    linhas = _list_linhas(L, f)
    cols = [{"k": "tipo", "r": "Tipo Doc.", "t": "t"}, {"k": "numero", "r": "N.º Doc.", "t": "doc"},
            {"k": "parte", "r": L["rot"], "t": "parte_cod"}, {"k": "data", "r": "Data Emissão", "t": "d"},
            {"k": "venc", "r": "Data Venc.", "t": "d"}, {"k": "total", "r": "Total", "t": "e"},
            {"k": "metodos", "r": "Métodos de Pagamento", "t": "t"}]
    resumo = [("Qtd. Docs.", len(linhas), "n"), (f"Qtd. {L['rots']}", len({l["parte_id"] for l in linhas}), "n"),
              ("Total Docs.", sum(l["total"] for l in linhas), "e"), ("Total conciliado", sum(l["conciliado"] for l in linhas), "e")]
    if (f.get("listagem") or "data") == "parte":
        linhas.sort(key=lambda l: (str(l["parte"]).lower(), l["data"]))
    return {"modo": "tabela", "colunas": cols, "linhas": _pagina(linhas, pagina), "total": len(linhas), "por": POR_PAGINA,
            "totais": {"total": sum(l["total"] for l in linhas)}, "resumo": resumo, "acoes": True, "mail": True,
            "agrupar": "parte" if (f.get("listagem") or "data") == "parte" else ""}


# ── Retenções ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _ret_linhas(L, f):
    docs = _docs(L, f)
    if not docs:
        return []
    por = {d.name: d for d in docs}
    nifs = _nifs_partes(L, docs)
    out = []
    for t in frappe.db.sql(f"""select parent, account_head, description, rate, tax_amount from `tab{L['taxas']}`
            where parent in %s""", (tuple(por),), as_dict=True):
        if not _e_retencao(t):
            continue
        d = por[t.parent]
        out.append({"retencao": t.description or t.account_head, "taxa": flt(t.rate), "parte": d.get(L["nome"]) or d.get(L["parte"]),
                    "parte_id": d.get(L["parte"]), "nif": nifs.get(d.name, ""), "incidencia": flt(d.net_total), "valor": -flt(t.tax_amount)})
    return out


def _m_retencoes(c, L, f, pagina):
    rs = _ret_linhas(L, f)
    modo = f.get("listagem") or "retencao"
    g = {}
    for r in rs:
        k = (r["retencao"], r["taxa"]) if modo == "retencao" else (r["parte_id"],)
        x = g.setdefault(k, dict(r, incidencia=0.0, valor=0.0, qtd=0))
        x["incidencia"] += r["incidencia"]
        x["valor"] += r["valor"]
        x["qtd"] += 1
    linhas = sorted(g.values(), key=lambda x: str(x["retencao"] if modo == "retencao" else x["parte"]).lower())
    if modo == "retencao":
        cols = [{"k": "retencao", "r": "Designação", "t": "t"}, {"k": "taxa", "r": "Taxa (%)", "t": "num"},
                {"k": "qtd", "r": "Qtd. Docs.", "t": "n"}, {"k": "incidencia", "r": "Incidência", "t": "e"}, {"k": "valor", "r": "Valor", "t": "e"}]
    else:
        cols = [{"k": "parte", "r": "Cliente", "t": "t"}, {"k": "nif", "r": "Contribuinte", "t": "t"},
                {"k": "qtd", "r": "Qtd. Docs.", "t": "n"}, {"k": "incidencia", "r": "Incidência", "t": "e"}, {"k": "valor", "r": "Valor", "t": "e"}]
    return {"modo": "tabela", "colunas": cols, "linhas": linhas, "total": len(linhas), "por": max(len(linhas), 1),
            "totais": {"incidencia": sum(x["incidencia"] for x in linhas), "valor": sum(x["valor"] for x in linhas)}}


MOTORES = {"extrato": _m_extrato, "analise": _m_analise, "mapas_iva": _m_mapas_iva, "encontro_iva": _m_encontro_iva,
           "pendentes": _m_pendentes, "historico": _m_historico, "listagem": _m_listagem, "retencoes": _m_retencoes}


# ── Exportar ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _fmt(v, t):
    if t in ("e", "pend"):
        return f"{flt(v):.2f}".replace(".", ",")
    if t == "d":
        s = str(v or "")
        return f"{s[8:10]}-{s[5:7]}-{s[:4]}" if len(s) >= 10 else s
    if t == "p":
        return f"{flt(v):.2f}%".replace(".", ",")
    if t == "dias":
        return f"{flt(v):g}".replace(".", ",")
    if t in ("n", "num"):
        return f"{flt(v):g}".replace(".", ",") if isinstance(v, (int, float)) else str(v)
    return "" if v is None else str(v)


def _fmt_pdf(v, t):
    if t in ("e", "pend"):
        return _eur(v)
    return _fmt(v, t)


def _intervalo(f):
    i, fi = f.get("inicio"), f.get("fim")
    if not i and not fi:
        return "Todas as datas"
    return f"{_fmt(i, 'd') or '…'} a {_fmt(fi, 'd') or '…'}"


def _tabela_pdf(cab, filas, nums, totais=None):
    h = "<table><tr>" + "".join(f"<th{' class=n' if i in nums else ''}>{_esc(c)}</th>" for i, c in enumerate(cab)) + "</tr>"
    for f in filas:
        h += "<tr>" + "".join(f"<td{' class=n' if i in nums else ''}>{_esc(v)}</td>" for i, v in enumerate(f)) + "</tr>"
    if totais:
        h += "<tr>" + "".join(f"<td{' class=n' if i in nums else ''}><b>{_esc(v)}</b></td>" for i, v in enumerate(totais)) + "</tr>"
    return h + "</table>"


def _resumo_html(resumo):
    if not resumo:
        return ""
    return "<h2>Resumo</h2><table class='ficha'>" + "".join(
        f"<tr><td>{_esc(r)}</td><td>{_esc(_fmt_pdf(v, t))}{' dias' if t == 'dias' else ''}</td></tr>" for r, v, t in resumo) + "</table>"


@frappe.whitelist()
def exportar(consulta: str, formato: str = "csv", variante: str = None, filtros: str = None):
    c, L = _cons(consulta)
    f = _norm(_f(filtros))
    motor = c["motor"]
    nome = consulta + "-" + (f.get("inicio") or "") + "-" + (f.get("fim") or "")
    titulo = c["titulo"]
    sub = f"<p class='sub'>{_esc(_intervalo(f))}</p>"
    if motor == "extrato":
        linhas, dfin, ret = _extrato_linhas(L, f)
        cols = [x for x in _cols(COLS_EXTRATO, L) if not (L["dt"] == "Purchase Invoice" and x["k"] in ("zona", "metodos"))]
        if formato == "csv" and variante == "artigos":
            return _csv_artigos(L, f, linhas, nome)
        if formato == "csv" and variante == "impostos":
            return _csv_impostos(L, f, linhas, nome)
        cab = [x["r"] for x in cols]
        filas = [[_fmt(l[x["k"]], x["t"]) if formato == "csv" else _fmt_pdf(l[x["k"]], x["t"]) for x in cols] for l in linhas]
        if formato == "pdf":
            nums = {i for i, x in enumerate(cols) if x["t"] == "e"}
            tot = ["Total"] + [""] * (len(cols) - 1)
            for i, x in enumerate(cols):
                if x["t"] == "e" and x["k"] != "acumulado":
                    tot[i] = _eur(sum(l[x["k"]] for l in linhas))
            return _pdf(titulo, sub + _tabela_pdf(cab, filas, nums, tot) + _resumo_html(_resumo_docs(linhas, dfin, ret)), nome)
        return _csv(cab, filas, nome)
    if motor == "analise":
        out, linhas_art, resumo = _m_analise(c, L, f, 1, tudo=True)
        if formato == "csv" and variante == "completa":
            cab = ["Data", "Documento", "Referência", "Designação", "Categoria", "Qtd.", "Unidade", "Valor líquido", "Total com IVA"]
            nums = _num_docs(L, _docs(L, f, campos=("bill_no",) if L["dt"] == "Purchase Invoice" else ()))
            return _csv(cab, [[_fmt(x.data, "d"), nums.get(x.parent, x.parent), x.item_code, x.item_name, x.item_group,
                               _fmt(flt(x.qty), "n"), x.uom or "", _fmt(x.net_amount, "e"), _fmt(x.total_iva, "e")] for x in linhas_art], nome)
        cab = ["Data", "Designação", "Referência / EAN", "Preço médio", "Qtd.", "Total"]
        filas = [[_fmt(r["data"], "d"), r["titulo"], r["sub"], (_fmt if formato == "csv" else _fmt_pdf)(r["medio"], "e"),
                  _fmt(r["qtd"], "n"), (_fmt if formato == "csv" else _fmt_pdf)(r["total"], "e")] for r in out]
        if formato == "pdf":
            return _pdf(titulo, sub + _tabela_pdf(cab, filas, {3, 4, 5}) + _resumo_html(resumo), nome)
        return _csv(cab, filas, nome)
    if motor in ("mapas_iva", "encontro_iva"):
        r = MOTORES[motor](c, L, f, 1)
        cols = r["colunas"]
        nums = {i for i, x in enumerate(cols) if x["t"] in ("e", "num")}
        corpo, filas_csv = sub, []
        for g in r["grupos"]:
            filas = [[(_fmt if formato == "csv" else _fmt_pdf)(l.get(x["k"]), x["t"]) for x in cols] for l in g["linhas"]]
            tot = [""] * len(cols)
            for i, x in enumerate(cols):
                if x["k"] in g["totais"]:
                    tot[i] = (_fmt if formato == "csv" else _fmt_pdf)(g["totais"][x["k"]], "e")
            if g["titulo"]:
                corpo += f"<h2>{_esc(g['titulo'])}</h2>"
                filas_csv += [[g["titulo"]] + f for f in filas]
            else:
                filas_csv += [([""] if any(x["titulo"] for x in r["grupos"]) else []) + f for f in filas]
            corpo += _tabela_pdf([x["r"] for x in cols], filas, nums, tot)
        if formato == "pdf":
            return _pdf(titulo, corpo, nome)
        cab = (["Grupo"] if any(x["titulo"] for x in r["grupos"]) else []) + [x["r"] for x in cols]
        return _csv(cab, filas_csv, nome)
    if motor in ("pendentes", "historico"):
        if motor == "pendentes":
            linhas = _pend_linhas(L, f)
            ps = _por_parte(linhas)
            resumo = _resumo_pend(linhas)
            nums_p = [("qtd", "Qtd. Docs.", "n"), ("total", "Total", "e"), ("pago", "Pago", "e"), ("pendente", "Pendente", "e"),
                      ("pct", "Pendente (%)", "p"), ("atraso", "Atraso (Dias)", "dias")]
            cols_d = [("tipo", "Tipo Doc.", "t"), ("numero", "N.º Doc.", "t"), ("data", "Data Emissão", "d"), ("venc", "Data Venc.", "d"),
                      ("total", "Total", "e"), ("pago", "Pago", "e"), ("pendente", "Pendente", "e"), ("atraso", "Atraso (Dias)", "dias")]
        else:
            ps, docs = _hist_partes(L, f)
            resumo = None
            rot = "Vendas Período" if L["dt"] == "Sales Invoice" else "Compras Período"
            nums_p = [("vendas", rot, "e"), ("saldo_periodo", "Saldo Período", "e"), ("saldo_total", "Saldo Total", "e"), ("qtd", "Qtd. Docs.", "n")]
            cols_d = [("tipo", "Tipo Doc.", "t"), ("numero", "N.º Doc.", "t"), ("data", "Data Emissão", "d"), ("venc", "Data Venc.", "d"),
                      ("total", "Total", "e"), ("pago", "Conciliado", "e"), ("saldo", "Saldo", "e")]
        _ordenar_partes(ps, f.get("ordem") or "nome")
        fm = _fmt if formato == "csv" else _fmt_pdf
        if variante == "resumida":
            cab = [L["rot"], "Código", "Contribuinte"] + [r for _k, r, _t in nums_p]
            filas = [[p["parte"], p["parte_id"], p["nif"]] + [fm(p[k], t) for k, _r, t in nums_p] for p in ps]
            if formato == "pdf":
                return _pdf(titulo, sub + _tabela_pdf(cab, filas, set(range(3, 3 + len(nums_p)))) + _resumo_html(resumo), nome)
            return _csv(cab, filas, nome)
        if formato == "pdf":
            corpo = sub
            for p in ps:
                corpo += f"<h2>{_esc(p['parte'])} <span style='font-weight:normal;color:#5b6470'>· {_esc(p['parte_id'])} · {_esc(p['nif'])}</span></h2>"
                corpo += _tabela_pdf([r for _k, r, _t in cols_d], [[fm(l[k], t) for k, _r, t in cols_d] for l in p["docs"]],
                                     {i for i, x in enumerate(cols_d) if x[2] in ("e", "dias")},
                                     ["Total"] + [""] * 3 + [fm(p[k], t) if k in p and t == "e" else "" for k, _r, t in cols_d[4:]])
            return _pdf(titulo, corpo + _resumo_html(resumo), nome)
        cab = [L["rot"], "Código", "Contribuinte"] + [r for _k, r, _t in cols_d]
        filas = [[p["parte"], p["parte_id"], p["nif"]] + [fm(l[k], t) for k, _r, t in cols_d] for p in ps for l in p["docs"]]
        return _csv(cab, filas, nome)
    if motor == "listagem":
        linhas = _list_linhas(L, f)
        if (f.get("listagem") or "data") == "parte":
            linhas.sort(key=lambda l: (str(l["parte"]).lower(), l["data"]))
        cols = [("tipo", "Tipo Doc.", "t"), ("numero", "N.º Doc.", "t"), ("parte", L["rot"], "t"), ("parte_id", "Código", "t"),
                ("nif", "Contribuinte", "t"), ("data", "Data Emissão", "d"), ("venc", "Data Venc.", "d"), ("total", "Total", "e"),
                ("metodos", "Métodos de Pagamento", "t")]
        fm = _fmt if formato == "csv" else _fmt_pdf
        filas = [[fm(l[k], t) for k, _r, t in cols] for l in linhas]
        if formato == "pdf":
            r = _m_listagem(c, L, f, 1)
            return _pdf(titulo, sub + _tabela_pdf([x[1] for x in cols], filas, {7}, [""] * 7 + [_eur(sum(l["total"] for l in linhas)), ""])
                        + _resumo_html(r["resumo"]), nome)
        return _csv([x[1] for x in cols], filas, nome)
    if motor == "retencoes":
        r = _m_retencoes(c, L, f, 1)
        cols = r["colunas"]
        fm = _fmt if formato == "csv" else _fmt_pdf
        filas = [[fm(l.get(x["k"]), x["t"]) for x in cols] for l in r["linhas"]]
        if formato == "pdf":
            return _pdf(titulo, sub + (_tabela_pdf([x["r"] for x in cols], filas, {2, 3, 4}) if filas else "<p>Não há informação para apresentar.</p>"), nome)
        return _csv([x["r"] for x in cols], filas, nome)
    frappe.throw(_("Exportação desconhecida."))


def _csv_artigos(L, f, linhas, nome):
    docs = {l["name"]: l for l in linhas}
    _d, arts = _linhas_artigos(L, {}, docs=_docs(L, f))
    cab = ["Tipo Doc.", "N.º Doc.", "Data de Emissão", L["rot"], "Contribuinte", "Referência", "Designação", "Qtd.",
           "Preço unitário", "Valor líquido", "Total com IVA"]
    filas = []
    for x in arts:
        l = docs.get(x.parent)
        if not l:
            continue
        filas.append([l["tipo"], l["numero"], _fmt(l["data"], "d"), l["parte"], l["nif"], x.item_code, x.item_name,
                      _fmt(flt(x.qty), "n"), _fmt(x.rate, "e"), _fmt(x.net_amount, "e"), _fmt(x.total_iva, "e")])
    return _csv(cab, filas, nome + "-artigos")


def _csv_impostos(L, f, linhas, nome):
    docs = {l["name"]: l for l in linhas}
    _d, rows = _iva_linhas(L, f)
    g = {}
    for d, _i, des, rate, z, base, val in rows:
        x = g.setdefault((d.name, des, rate, z), [0.0, 0.0])
        x[0] += base
        x[1] += val
    cab = ["Tipo Doc.", "N.º Doc.", "Data de Emissão", L["rot"], "Contribuinte", "Imposto", "Taxa", "Zona Fiscal", "Incidência", "Valor"]
    filas = []
    for (dn, des, rate, z), (base, val) in g.items():
        l = docs.get(dn)
        if l:
            filas.append([l["tipo"], l["numero"], _fmt(l["data"], "d"), l["parte"], l["nif"], des, f"{rate:g}%".replace(".", ","), z, _fmt(base, "e"), _fmt(val, "e")])
    return _csv(cab, filas, nome + "-impostos")
