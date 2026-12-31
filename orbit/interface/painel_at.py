"""Painel Principal e A. Tributária ao estilo do Moloni (L8, 27-12-2026).

Painel: os quatro gráficos (Controlo de Tesouraria, Diário de Faturação, Montante em Dívida, Produtos mais vendidos) e os
blocos Configuração, Uso da Conta e Ligação AT. A. Tributária: o relatório de comunicação — no Orbit quem comunica à AT é o
programa certificado, por isso a lista é a dos «Documentos Certificados» com o estado do envio ao programa —, o estado da
ligação e as exportações (SAF-T pedido ao programa certificado, D5; inventário de existências pelo ficheiro do Orbit).
"""
import frappe
from frappe import _
from frappe.utils import add_months, cint, flt, get_first_day, getdate, nowdate

from orbit.enderecos import para
from orbit.interface.api import _guarda

DC = "Documento Certificado"
MESES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
TIPOS_AT = {"fatura": "Fatura", "fatura_recibo": "Fatura-recibo", "fatura_simplificada": "Fatura simplificada",
            "nota_debito": "Nota de débito", "nota_credito": "Nota de crédito", "recibo": "Recibo", "guia": "Guia de transporte",
            "guia_remessa": "Guia de remessa", "proforma": "Fatura pró-forma"}
# o estado do registo → o «Estado de envio» do Moloni (cor: ok / esp / erro / neutro)
ENVIO = {"Emitido": ("Comunicado", "ok"), "Por emitir": ("Por enviar", "esp"), "Erro": ("Erro", "erro"),
         "Rascunho (ensaio)": ("Ensaio", "neutro"), "Ensaio concluído": ("Ensaio", "neutro"), "Anulado": ("Anulado", "neutro")}
PROGRAMAS = {"moloni": ("Moloni", "https://www.moloni.pt/")}


def _empresa(empresa=None):
    return empresa or frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company") \
        or (frappe.get_all("Company", pluck="name", limit=1) or [None])[0]


def _pode_vendas():
    if not frappe.has_permission("Sales Invoice", "read"):
        frappe.throw(_("Sem acesso às faturas."), frappe.PermissionError)


def _ligacao(empresa):
    if not frappe.db.table_exists("Ligacao Faturacao"):
        return None
    n = frappe.db.get_value("Ligacao Faturacao", {"company": empresa}, "name")
    return frappe.get_doc("Ligacao Faturacao", n) if n else None


# ── Painel Principal ─────────────────────────────────────────────────────────

def _meses(inicio, fim):
    d, out = get_first_day(inicio), []
    while d <= fim and len(out) < 36:
        out.append(d)
        d = add_months(d, 1)
    return out


@frappe.whitelist()
def painel(grafico: str = "tesouraria", inicio: str = "", fim: str = "", com_iva: int = 1, empresa: str = ""):
    _guarda()
    _pode_vendas()
    empresa = _empresa(empresa)
    fim = getdate(fim or nowdate())
    inicio = getdate(inicio or add_months(get_first_day(fim), -5))
    if inicio > fim:
        inicio, fim = fim, inicio
    p = {"e": empresa, "i": inicio, "f": fim}
    campo = "base_grand_total" if cint(com_iva) else "base_net_total"
    meses = _meses(inicio, fim)
    rot = [f"{MESES[m.month - 1]} {m.year}" for m in meses]
    chave = lambda d: (d.year, d.month)  # noqa: E731
    out = {"grafico": grafico, "inicio": str(inicio), "fim": str(fim), "com_iva": cint(com_iva), "empresa": empresa}
    if grafico in ("tesouraria", "diario"):
        fat = {(r.a, r.m): flt(r.v) for r in frappe.db.sql(f"""select year(posting_date) a, month(posting_date) m, sum({campo}) v
            from `tabSales Invoice` where docstatus=1 and company=%(e)s and posting_date between %(i)s and %(f)s
            group by 1, 2""", p, as_dict=True)}
        series = [{"name": "Total faturado", "values": [round(fat.get(chave(m), 0), 2) for m in meses]}]
        if grafico == "tesouraria":
            rec = {(r.a, r.m): flt(r.v) for r in frappe.db.sql("""select year(posting_date) a, month(posting_date) m,
                sum(base_received_amount) v from `tabPayment Entry` where docstatus=1 and company=%(e)s and payment_type='Receive'
                and party_type='Customer' and posting_date between %(i)s and %(f)s group by 1, 2""", p, as_dict=True)}
            # faturas-recibo e simplificadas pagas no acto (POS / is_paid) também são valor recebido
            for r in frappe.db.sql("""select year(posting_date) a, month(posting_date) m, sum(base_paid_amount - base_change_amount) v
                from `tabSales Invoice` where docstatus=1 and company=%(e)s and is_pos=1 and posting_date between %(i)s and %(f)s
                group by 1, 2""", p, as_dict=True):
                rec[(r.a, r.m)] = rec.get((r.a, r.m), 0) + flt(r.v)
            series = [{"name": "Valor recebido", "values": [round(rec.get(chave(m), 0), 2) for m in meses]}] + series
            out.update(titulo="Controlo de Tesouraria",
                       sub="Lista os valores dos documentos que estão marcados como pagos e o valor total faturado.")
        else:
            out.update(titulo="Diário de Faturação", sub="Lista o volume de faturação.")
        out.update(tipo="linhas", labels=rot, series=series,
                   total=round(sum(series[-1]["values"]), 2), recebido=round(sum(series[0]["values"]), 2) if grafico == "tesouraria" else None)
    elif grafico == "divida":
        hoje = getdate(nowdate())
        # as notas de crédito por conciliar (valor negativo) ficam à parte: abatem ao total, não ao «fora do prazo»
        r = frappe.db.sql("""select coalesce(sum(case when outstanding_amount > 0 and due_date >= %(h)s then outstanding_amount else 0 end), 0) dentro,
            coalesce(sum(case when outstanding_amount > 0 and due_date < %(h)s then outstanding_amount else 0 end), 0) fora,
            coalesce(sum(case when outstanding_amount < 0 then outstanding_amount else 0 end), 0) creditos, count(*) n
            from `tabSales Invoice` where docstatus=1 and company=%(e)s and abs(outstanding_amount) > 0.005
            and posting_date <= %(f)s""", {**p, "h": hoje}, as_dict=True)[0]
        out.update(tipo="divida", titulo="Montante em Dívida", sub="Lista o montante de faturação por receber dentro e fora do prazo.",
                   dentro=round(flt(r.dentro), 2), fora=round(flt(r.fora), 2), creditos=round(flt(r.creditos), 2),
                   total=round(flt(r.dentro) + flt(r.fora) + flt(r.creditos), 2), n=cint(r.n))
    elif grafico == "produtos":
        linhas = frappe.db.sql("""select i.item_code c, max(i.item_name) n, sum(i.base_net_amount) v, sum(i.stock_qty) q
            from `tabSales Invoice Item` i join `tabSales Invoice` s on s.name=i.parent
            where s.docstatus=1 and s.company=%(e)s and s.posting_date between %(i)s and %(f)s
            group by i.item_code order by v desc""", p, as_dict=True)
        top = [{"codigo": x.c, "nome": x.n or x.c, "valor": round(flt(x.v), 2), "qtd": flt(x.q)} for x in linhas[:5] if flt(x.v) > 0]
        resto = sum(flt(x.v) for x in linhas[5:])
        if resto > 0.005:
            top.append({"codigo": "", "nome": "Outros", "valor": round(resto, 2), "qtd": sum(flt(x.q) for x in linhas[5:])})
        out.update(tipo="circular", titulo="Produtos mais vendidos", sub="Lista os produtos mais vendidos", itens=top,
                   total=round(sum(x["valor"] for x in top), 2))
    else:
        frappe.throw(_("Gráfico desconhecido."))
    return out


def _configuracao(empresa):
    c = frappe.get_doc("Company", empresa)
    lig = _ligacao(empresa)
    tem = lambda dt, f: bool(frappe.get_all(dt, filters=f, limit=1))  # noqa: E731
    # 27-12-2026: o IBAN e o logótipo vivem nas marcas da empresa (Definições › Marcas), não só na Company
    mb = frappe.get_meta("Brand")
    campos = ["name", "image"] + [x for x in ("orbit_iban", "orbit_empresa") if mb.has_field(x)]
    marcas = [m for m in frappe.get_all("Brand", fields=campos) if not m.get("orbit_empresa") or m.get("orbit_empresa") == empresa]
    morada = bool(frappe.db.sql("""select 1 from `tabDynamic Link` dl join `tabAddress` a on a.name=dl.parent
        where dl.link_doctype='Company' and dl.link_name=%s and dl.parenttype='Address' and ifnull(a.address_line1,'')!='' limit 1""", empresa))
    itens = [
        ("Contribuinte (NIF) da empresa", bool((c.tax_id or "").strip()), "/orbit#/definicoes/empresas"),
        ("Morada da empresa", morada, "/orbit#/definicoes/empresas"),
        ("E-mail ou telefone da empresa", bool(c.email or c.phone_no), "/orbit#/definicoes/empresas"),
        ("Dados bancários (IBAN)", tem("Bank Account", {"company": empresa, "is_company_account": 1, "iban": ["is", "set"]})
         or any((m.get("orbit_iban") or "").strip() for m in marcas), "/orbit#/definicoes/empresas"),
        ("Logótipo", bool(c.get("company_logo")) or any(m.get("image") for m in marcas), "/orbit#/definicoes/empresas"),
        ("Ligação ao programa certificado ativa", bool(lig and lig.activa), para("Ligacao Faturacao")),
        ("Ligação em modo Real", bool(lig and lig.activa and lig.modo == "Real"), para("Ligacao Faturacao")),
        ("Séries do programa certificado", bool(lig and (lig.serie_fatura or (lig.get("series_marca") or []))), para("Ligacao Faturacao")),
    ]
    ok = sum(1 for x in itens if x[1])
    return {"pct": round(ok * 100 / len(itens)), "falta": [{"r": r, "url": u} for r, v, u in itens if not v]}


def _ligacao_resumo(empresa):
    lig = _ligacao(empresa)
    if not lig:
        return {"existe": False}
    cont = {r.estado: r.n for r in frappe.db.sql(f"select estado, count(*) n from `tab{DC}` where company=%s group by estado",
                                                    empresa, as_dict=True)}
    desde = frappe.db.sql(f"""select min(data) from `tab{DC}` where company=%s and estado='Emitido' and modo='Real'""", empresa)[0][0]
    guias = frappe.db.count(DC, {"company": empresa, "tipo": ["in", ["guia", "guia_remessa"]], "estado": "Emitido"})
    prog = PROGRAMAS.get(lig.programa, (lig.programa or "", ""))
    return {"existe": True, "nome": lig.name, "programa": prog[0], "url_programa": prog[1], "activa": cint(lig.activa), "modo": lig.modo,
            "desde": str(desde) if desde else "", "emitidos": cint(cont.get("Emitido")), "por_enviar": cint(cont.get("Por emitir")),
            "erros": cint(cont.get("Erro")), "anulados": cint(cont.get("Anulado")), "guias": guias,
            # 31-12-2026: as séries das guias podem estar só por marca (Arnox → ARX…), não na ligação; em Ensaio não se emite
            "series_guia": lig.modo == "Real" and bool(lig.get("serie_guia") or any(m.get("serie_guia") for m in (lig.get("series_marca") or []))),
            "ultimo_erro": (lig.get("ultimo_erro") or "")[:300]}


@frappe.whitelist()
def blocos(empresa: str = ""):
    _guarda()
    _pode_vendas()
    empresa = _empresa(empresa)
    vendas = sum(frappe.db.count(dt, {"docstatus": 1, "company": empresa}) for dt in ("Sales Invoice", "Delivery Note")) \
        + frappe.db.count("Payment Entry", {"docstatus": 1, "company": empresa, "payment_type": "Receive"})
    uso = [{"r": "Documentos", "n": vendas, "url": "#/erp/Sales Invoice"},
           {"r": "Clientes", "n": frappe.db.count("Customer", {"disabled": 0}), "url": "#/erp/Customer"},
           {"r": "Artigos", "n": frappe.db.count("Item", {"disabled": 0}), "url": "#/categorias"},
           {"r": "Fornecedores", "n": frappe.db.count("Supplier", {"disabled": 0}), "url": "#/erp/Supplier"}]
    return {"empresa": empresa, "empresas": frappe.get_all("Company", pluck="name", order_by="name"),
            "configuracao": _configuracao(empresa), "uso": uso, "ligacao": _ligacao_resumo(empresa)}


# ── A. Tributária: relatório de comunicação ──────────────────────────────────

def _parte(dt, nome):
    campos = {"Sales Invoice": ("customer", "customer_name"), "Delivery Note": ("customer", "customer_name"),
              "Payment Entry": ("party", "party_name")}.get(dt)
    if not campos or not nome:
        return "", ""
    v = frappe.db.get_value(dt, nome, list(campos) + ["docstatus"], as_dict=True) or {}
    return v.get(campos[1]) or v.get(campos[0]) or "", v.get("docstatus")


@frappe.whitelist()
def comunicacao(filtros: str = "{}", pagina: int = 1):
    _guarda()
    _pode_vendas()
    f = frappe.parse_json(filtros or "{}") or {}
    empresa = _empresa(f.get("empresa"))
    flt_ = {"company": empresa}
    if f.get("tipos"):
        flt_["tipo"] = ["in", f["tipos"]]
    if f.get("estados"):
        est = [e for e, v in ENVIO.items() if v[0] in f["estados"]]
        flt_["estado"] = ["in", est or ["-"]]
    datas = []
    if f.get("inicio"):
        datas.append(["data", ">=", f["inicio"]])
    if f.get("fim"):
        datas.append(["data", "<=", f["fim"]])
    ou = None
    q = (f.get("q") or "").strip()
    if q:
        ou = [["numero", "like", f"%{q}%"], ["documento", "like", f"%{q}%"], ["atcud", "like", f"%{q}%"]]
    total = len(frappe.get_all(DC, filters=[[DC, k, *(v if isinstance(v, list) else ["=", v])] for k, v in flt_.items()] + datas,
                               or_filters=ou, pluck="name"))
    por = 40
    pagina = max(1, cint(pagina))
    regs = frappe.get_all(DC, filters=[[DC, k, *(v if isinstance(v, list) else ["=", v])] for k, v in flt_.items()] + datas,
                          or_filters=ou, fields=["name", "documento_tipo", "documento", "tipo", "estado", "modo", "numero", "atcud",
                                                 "data", "total", "erro", "tentativas", "creation"],
                          order_by="data desc, creation desc", start=(pagina - 1) * por, page_length=por)
    linhas = []
    for r in regs:
        parte, ds = _parte(r.documento_tipo, r.documento)
        envio = ENVIO.get(r.estado, (r.estado, "neutro"))
        if r.estado == "Emitido":
            msg = f"ATCUD {r.atcud}" if r.atcud else "Emitido no programa certificado"
        elif r.estado == "Por emitir":
            msg = f"Nova tentativa em menos de 15 min ({cint(r.tentativas)} feitas)" if r.tentativas else "Na fila de envio"
        elif r.estado == "Rascunho (ensaio)":
            msg = "Ligação em modo Ensaio: rascunho no programa, sem valor fiscal (apaga-se ao cancelar no Orbit)"
        elif r.estado == "Ensaio concluído":
            msg = "Ligação em modo Ensaio: rascunho criado e apagado no programa"
        else:
            msg = (r.erro or "")[:300]
        linhas.append({"name": r.name, "doctype": r.documento_tipo, "documento": r.documento, "tipo": TIPOS_AT.get(r.tipo, r.tipo),
                       "numero": r.numero or "", "data": str(r.data or getdate(r.creation)), "parte": parte,
                       "estado_doc": "Anulado" if r.estado == "Anulado" or ds == 2 else ("Fechado" if ds == 1 else "Rascunho"),
                       "comunicacao": "Webservice (programa certificado)" if r.modo == "Real" else "Ensaio",
                       "envio": envio[0], "cor": envio[1], "mensagem": msg, "total": flt(r.total),
                       "pode_tentar": r.estado == "Erro"})
    cont = {}
    for r in frappe.db.sql(f"select estado, count(*) n from `tab{DC}` where company=%s group by estado", empresa, as_dict=True):
        k = ENVIO.get(r.estado, (r.estado,))[0]
        cont[k] = cont.get(k, 0) + cint(r.n)
    tipos = [{"v": t, "r": TIPOS_AT.get(t, t)} for t in frappe.get_all(DC, filters={"company": empresa}, pluck="tipo", distinct=True)]
    return {"linhas": linhas, "total": total, "por": por, "contagens": cont, "tipos": tipos,
            "estados": sorted({v[0] for v in ENVIO.values()}), "ligacao": _ligacao_resumo(empresa), "empresa": empresa,
            "empresas": frappe.get_all("Company", pluck="name", order_by="name")}


@frappe.whitelist(methods=["POST"])
def tentar_de_novo(nome: str):
    """Um documento que ficou em «Erro» volta à fila: o trabalho envia-o já ao programa certificado (com o que estiver
    corrigido entretanto — cliente, artigo, série)."""
    _guarda()
    if not (frappe.has_permission(DC, "write") or "Accounts Manager" in frappe.get_roles()):
        frappe.throw(_("Só quem gere a faturação pode voltar a enviar."), frappe.PermissionError)
    dc = frappe.get_doc(DC, nome)
    if dc.estado != "Erro":
        frappe.throw(_("Só os documentos com erro voltam a ser enviados."))
    dc.db_set({"estado": "Por emitir", "tentativas": 0, "erro": ""}, update_modified=True)
    frappe.enqueue("orbit.faturacao.emissao.emitir", queue="short", documento=dc.name, enqueue_after_commit=True)
    return {"ok": True}


@frappe.whitelist()
def exportacoes(empresa: str = ""):
    """O separador Ferramentas › Exportações: o SAF-T é do programa certificado (D5) — a API do Moloni não o exporta,
    por isso o ecrã leva ao programa; o inventário de existências sai do Orbit (orbit.interface.erp.inventario_at)."""
    _guarda()
    empresa = _empresa(empresa)
    lig = _ligacao_resumo(empresa)
    hoje = getdate(nowdate())
    metodo = frappe.db.get_single_value("Stock Settings", "valuation_method") or "FIFO"
    return {"empresa": empresa, "empresas": [{"nome": c.name, "nif": c.tax_id or ""} for c in
                                             frappe.get_all("Company", fields=["name", "tax_id"], order_by="name")],
            "ligacao": lig, "metodo": "FIFO" if metodo == "FIFO" else "CMP",
            "fim_ano": f"{hoje.year - (1 if hoje.month == 1 else 0)}-12-31",
            "stock": bool(frappe.has_permission("Stock Ledger Entry", "read"))}
