"""Configurações como no Moloni (L9 da interface, 27-12-2026).

Cada tabela de configuração do Moloni lida sobre o que o Orbit já usa: os doctypes do ERPNext (prazos = Payment Term,
métodos de pagamento = Mode of Payment, unidades = UOM, zonas = Territory, impostos = Item Tax Template + Taxa
Ambiental, retenções = Tax Withholding Category, mensagens = Email Template, dados bancários = Bank Account + IBAN das
marcas, séries = Ligação Faturação + séries por marca, templates de identificação = marcas) e duas listas da empresa
(viaturas = `Company.orbit_matriculas`, já usadas nas guias; métodos de expedição = `Company.orbit_metodos_expedicao`).
A ficha «Empresa» junta os dados da Company, da morada e as opções do ERPNext que correspondem às do Moloni.
O registo das séries na AT, a comunicação e o IVA de caixa vivem no programa certificado (D5).
"""
import frappe
from frappe import _
from frappe.utils import cint, flt

PRAZOS_BASE = [("Pronto pagamento", 0), ("08 dias", 8), ("15 dias", 15), ("30 dias", 30), ("60 dias", 60), ("90 dias", 90)]
PROGRAMAS = {"moloni": ("Moloni", "https://www.moloni.pt/?aff_id=F6qmeB9r3L"), "facturalusa": ("Facturalusa", None),
             "invoicexpress": ("InvoiceXpress", None), "toconline": ("TOConline", None)}


def _programa(p):
    return (PROGRAMAS.get((p or "").lower()) or (p or "", None))

CAMPOS_EMPRESA = [
    {"fieldname": "orbit_sec_moloni", "fieldtype": "Section Break", "label": "Dados legais e preferências", "collapsible": 1},
    {"fieldname": "orbit_capital_social", "fieldtype": "Currency", "label": "Capital social"},
    {"fieldname": "orbit_registo_comercial", "fieldtype": "Data", "label": "Número de registo comercial"},
    {"fieldname": "orbit_conservatoria", "fieldtype": "Data", "label": "Conservatória"},
    {"fieldname": "orbit_cae_codigo", "fieldtype": "Data", "label": "CAE (código)"},
    {"fieldname": "orbit_cae_designacao", "fieldtype": "Data", "label": "CAE (designação)"},
    {"fieldname": "orbit_retalhista", "fieldtype": "Check", "label": "Retalhista ou vendedor ambulante"},
    {"fieldname": "orbit_prazo_omissao", "fieldtype": "Data", "label": "Prazo de vencimento por defeito"},
    {"fieldname": "orbit_pagamento_omissao", "fieldtype": "Link", "options": "Mode of Payment", "label": "Método de pagamento por defeito"},
    {"fieldname": "orbit_expedicao_omissao", "fieldtype": "Data", "label": "Método de expedição por defeito"},
    {"fieldname": "orbit_metodos_expedicao", "fieldtype": "Small Text", "label": "Métodos de expedição (um por linha)"},
]


def garantir():
    """after_migrate: os campos da empresa e da zona, o prazo da fatura como texto e os prazos de base."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    if not frappe.db.exists("DocType", "Company"):
        return
    try:
        lista, anterior = [], "registration_details"
        for c in CAMPOS_EMPRESA:
            c = dict(c, insert_after=anterior, module="Orbit")
            lista.append(c)
            anterior = c["fieldname"]
        create_custom_fields({"Company": lista,
                              "Territory": [{"fieldname": "orbit_abreviatura", "fieldtype": "Data", "label": "Abreviatura",
                                             "insert_after": "territory_name", "module": "Orbit"}]}, update=True)
        # o prazo de vencimento deixa de ser uma lista fixa: segue a tabela «Prazos de vencimento»
        cf = frappe.db.get_value("Custom Field", {"dt": "Sales Invoice", "fieldname": "orbit_prazo_vencimento"}, ["name", "fieldtype"], as_dict=True)
        if cf and cf.fieldtype == "Select":
            frappe.db.set_value("Custom Field", cf.name, {"fieldtype": "Data", "options": ""})
            frappe.clear_cache(doctype="Sales Invoice")
        if frappe.db.exists("DocType", "Payment Term") and not frappe.db.count("Payment Term"):
            for nome, dias in PRAZOS_BASE:
                frappe.get_doc({"doctype": "Payment Term", "payment_term_name": nome, "invoice_portion": 100,
                                "due_date_based_on": "Day(s) after invoice date", "credit_days": dias}).insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        frappe.log_error(title="orbit.interface.configuracoes.garantir")


# ── utilitários ───────────────────────────────────────────────────────────────────────────────────────
def _empresa(empresa=None) -> str:
    if empresa and frappe.db.exists("Company", empresa):
        return empresa
    return frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company") \
        or (frappe.get_all("Company", pluck="name", limit=1) or [None])[0]


def _pode(dt, p="read") -> bool:
    try:
        return bool(frappe.db.exists("DocType", dt)) and frappe.has_permission(dt, p)
    except Exception:
        return False


def _gestor() -> bool:
    r = set(frappe.get_roles())
    return bool(r & {"System Manager", "Accounts Manager", "Administrator"})


def _href(dt, name=None):
    return "#/erp/" + dt + "/" + (name if name else "novo")


def _linhas_texto(empresa, campo) -> list:
    if not empresa or not frappe.get_meta("Company").has_field(campo):
        return []
    out = []
    for l in (frappe.db.get_value("Company", empresa, campo) or "").splitlines():
        l = l.strip()
        if l and l not in out:
            out.append(l)
    return out


def prazos_lista() -> list:
    """[[designação, dias]] pela tabela «Prazos de vencimento»; sem nenhum, os de base."""
    if frappe.db.exists("DocType", "Payment Term"):
        r = frappe.get_all("Payment Term", fields=["name", "credit_days", "credit_months"], order_by="credit_days asc, name asc")
        if r:
            return [[x.name, cint(x.credit_days) + 30 * cint(x.credit_months)] for x in r]
    return [list(x) for x in PRAZOS_BASE]


@frappe.whitelist()
def prazos(empresa=None):
    """Para o formulário dos documentos: os prazos e o prazo por defeito da empresa."""
    e = _empresa(empresa)
    om = frappe.db.get_value("Company", e, "orbit_prazo_omissao") if e and frappe.get_meta("Company").has_field("orbit_prazo_omissao") else ""
    return {"lista": prazos_lista(), "omissao": om or ""}


# ── as tabelas ────────────────────────────────────────────────────────────────────────────────────────
TABELAS = [
    # chave, título, texto, botão
    ("series", "Séries de Documentos", "Nesta secção pode consultar as séries usadas na emissão dos documentos.", None),
    ("templates", "Templates de Identificação", "Nesta secção pode administrar os dados do emitente de cada série (as marcas).", "Adicionar Template"),
    ("impostos", "Impostos e taxas", "Nesta secção pode administrar os impostos e as taxas aplicados aos artigos.", "Adicionar imposto"),
    ("retencoes", "Retenções", "Nesta secção pode administrar as retenções na fonte.", "Adicionar Retenção"),
    ("pagamento", "Métodos de Pagamento", "Nesta secção pode administrar os métodos de pagamento.", "Adicionar Método de Pagamento"),
    ("prazos", "Prazos de Vencimento", "Nesta secção pode administrar os prazos de vencimento dos documentos.", "Adicionar Prazo de Vencimento"),
    ("expedicao", "Métodos de Expedição", "Nesta secção pode administrar os métodos de expedição.", "Adicionar Método de Expedição"),
    ("unidades", "Unidades", "Nesta secção pode administrar as unidades de medida dos artigos.", "Adicionar Unidade"),
    ("zonas", "Zonas Geográficas", "Nesta secção pode administrar as zonas geográficas dos clientes.", "Adicionar Zona Geográfica"),
    ("viaturas", "Viaturas", "Nesta secção pode administrar as viaturas da empresa usadas nos documentos de transporte.", "Adicionar Viatura"),
    ("bancarios", "Dados Bancários", "Nesta secção pode administrar os dados bancários da empresa e das marcas.", "Adicionar"),
    ("mensagens", "Mensagens de E-mail", "Nesta secção pode administrar os textos escolhidos no envio dos documentos por e-mail.", "Adicionar Mensagens de E-mail"),
]
DOCTYPE = {"templates": "Brand", "impostos": "Item Tax Template", "retencoes": "Tax Withholding Category",
           "pagamento": "Mode of Payment", "prazos": "Payment Term", "unidades": "UOM", "zonas": "Territory",
           "bancarios": "Bank Account", "mensagens": "Email Template"}
INLINE = {"expedicao": "orbit_metodos_expedicao", "viaturas": "orbit_matriculas"}


def _contagem(chave, empresa):
    try:
        if chave in INLINE:
            return len(_linhas_texto(empresa, INLINE[chave]))
        if chave == "series":
            return len(_series(empresa))
        dt = DOCTYPE[chave]
        if not _pode(dt):
            return None
        if chave == "zonas":
            return frappe.db.count(dt, {"is_group": 0})
        if chave == "bancarios":
            return frappe.db.count(dt, {"is_company_account": 1})
        if chave == "impostos":
            n = frappe.db.count(dt, {"company": empresa})
            if frappe.db.exists("DocType", "Taxa Ambiental"):
                n += frappe.db.count("Taxa Ambiental")
            return n
        return frappe.db.count(dt)
    except Exception:
        return None


@frappe.whitelist()
def indice(empresa=None):
    e = _empresa(empresa)
    tab = [{"chave": c, "titulo": t, "texto": x, "n": _contagem(c, e)} for c, t, x, _b in TABELAS]
    return {"empresa": e, "empresas": frappe.get_all("Company", pluck="name"), "tabelas": tab, "gestor": _gestor()}


def _series(empresa):
    """Uma linha por série e tipo de documento: as séries gerais da ligação e as de cada marca."""
    if not frappe.db.exists("DocType", "Ligacao Faturacao"):
        return []
    tipos = [("serie_fatura", "Fatura"), ("serie_fatura_recibo", "Fatura-recibo"), ("serie_nota_credito", "Nota de crédito"),
             ("serie_recibo", "Recibo"), ("serie_guia", "Guias de transporte e remessa"), ("serie_proforma", "Fatura pró-forma"),
             ("serie_fatura_compra", "Fatura de fornecedor"), ("serie_encomenda_compra", "Nota de encomenda a fornecedor")]
    out = []
    for lig in frappe.get_all("Ligacao Faturacao", filters={"company": empresa} if empresa else {}, pluck="name"):
        d = frappe.get_doc("Ligacao Faturacao", lig)
        for campo, rot in tipos:
            v = d.get(campo) if d.meta.has_field(campo) else None
            if v:
                out.append({"name": lig + "·" + campo, "serie": v, "tipo": rot, "template": "Empresa", "omissao": "Sim",
                            "programa": _programa(d.programa)[0], "editar": _href("Ligacao Faturacao", lig)})
        for s in d.get("series_marca") or []:
            for campo, rot in tipos:
                v = s.get(campo) if s.meta.has_field(campo) else None
                if v:
                    out.append({"name": lig + "·" + (s.marca or "") + "·" + campo, "serie": v, "tipo": rot, "template": s.marca or "",
                                "omissao": "Não", "programa": _programa(d.programa)[0], "editar": _href("Ligacao Faturacao", lig)})
    return out


def _taxas_item_tax():
    """As taxas de cada Item Tax Template (a 1.ª linha) e os modelos postos por defeito no grupo de artigos de topo."""
    taxa = {}
    for r in frappe.get_all("Item Tax Template Detail", fields=["parent", "tax_rate"], order_by="idx asc"):
        taxa[r.parent] = max(taxa.get(r.parent, 0), flt(r.tax_rate))   # a taxa do modelo (as outras linhas ficam a 0)
    omissao = set()
    try:
        raiz = frappe.get_all("Item Group", filters={"is_group": 1, "parent_item_group": ["in", ["", None]]}, pluck="name") or ["All Item Groups"]
        omissao = set(frappe.get_all("Item Tax", filters={"parenttype": "Item Group", "parent": ["in", raiz]}, pluck="item_tax_template"))
    except Exception:
        pass
    return taxa, omissao


TIPO_PAG = {"Cash": "Numerário", "Bank": "Banco", "General": "Geral", "Phone": "Telefone"}


def _t(dt, nome):
    """O nome em português: a tradução do Orbit (configuracao_pt), senão a do Frappe."""
    m = getattr(frappe.local, "orbit_cfg_mapa", None)   # por pedido: os sufixos das contas são de cada tenant
    if m is None:
        try:
            from orbit.configuracao_pt import mapa
            m = mapa()
        except Exception:
            m = {}
        frappe.local.orbit_cfg_mapa = m
    return (m.get(dt) or {}).get(nome) or _(nome or "")


def _num(v):
    return ("%g" % flt(v)).replace(".", ",")


def _linhas(chave, empresa):
    if chave == "series":
        cols = [("serie", "Nome"), ("tipo", "Tipo de documento"), ("template", "Template de Identificação"),
                ("omissao", "Por defeito"), ("programa", "Registo AT")]
        linhas = [dict(x, programa=("No " + x["programa"]) if x["programa"] else "—", pode_eliminar=False) for x in _series(empresa)]
        return cols, linhas
    if chave in INLINE:
        rot = "Matrícula" if chave == "viaturas" else "Designação"
        return [("designacao", rot)], [{"name": v, "designacao": v, "pode_eliminar": True} for v in _linhas_texto(empresa, INLINE[chave])]
    dt = DOCTYPE[chave]
    if chave == "templates":
        cols = [("nome", "Nome"), ("empresa", "Empresa"), ("nif", "Contribuinte"), ("serie", "Série dos orçamentos")]
        f = ["name"] + [c for c in ("orbit_empresa", "orbit_nif", "orbit_serie") if frappe.get_meta(dt).has_field(c)]
        r = frappe.get_all(dt, fields=f, order_by="name asc")
        return cols, [{"name": x.name, "nome": x.name, "empresa": x.get("orbit_empresa") or "Todas", "nif": x.get("orbit_nif") or "",
                       "serie": x.get("orbit_serie") or ""} for x in r]
    if chave == "impostos":
        taxa, omissao = _taxas_item_tax()
        cols = [("titulo", "Título"), ("tipo", "Tipo"), ("valor", "Valor"), ("predefinido", "Predefinido"), ("zona", "Zona Fiscal"), ("visivel", "Visibilidade")]
        zona = frappe.db.get_value("Ligacao Faturacao", {"company": empresa}, "zona_fiscal") if frappe.db.exists("DocType", "Ligacao Faturacao") else None
        r = frappe.get_all(dt, filters={"company": empresa}, fields=["name", "title", "disabled"], order_by="title asc")
        out = [{"name": x.name, "titulo": x.title, "tipo": "Percentagem", "valor": _num(taxa.get(x.name, 0)) + " %",
                "predefinido": "Sim" if x.name in omissao else "Não", "zona": zona or "PT", "visivel": not cint(x.disabled)} for x in r]
        if frappe.db.exists("DocType", "Taxa Ambiental") and _pode("Taxa Ambiental"):
            for x in frappe.get_all("Taxa Ambiental", fields=["name", "nome", "desactivada", "fluxo"], order_by="nome asc"):
                out.append({"name": x.name, "titulo": x.nome, "tipo": "Ecovalor" + (" · " + x.fluxo if x.fluxo else ""), "valor": "por artigo",
                            "predefinido": "Não", "zona": "---", "visivel": not cint(x.desactivada), "dt": "Taxa Ambiental"})
        return cols, out
    if chave == "retencoes":
        cols = [("nome", "Nome"), ("taxa", "Taxa"), ("base", "Base")]
        taxa = {}
        for x in frappe.get_all("Tax Withholding Rate", fields=["parent", "tax_withholding_rate"], order_by="idx asc"):
            taxa.setdefault(x.parent, x.tax_withholding_rate)
        r = frappe.get_all(dt, fields=["name", "category_name", "tax_deduction_basis"], order_by="name asc")
        return cols, [{"name": x.name, "nome": x.category_name or x.name, "taxa": _num(taxa.get(x.name, 0)) + " %",
                       "base": _(x.tax_deduction_basis or "")} for x in r]
    if chave == "pagamento":
        cols = [("designacao", "Designação"), ("numerario", "Numerário"), ("tipo", "Tipo"), ("programa", "No programa"), ("ativo", "Ativo")]
        f = ["name", "type", "enabled"] + (["orbit_metodo_programa"] if frappe.get_meta(dt).has_field("orbit_metodo_programa") else [])
        r = frappe.get_all(dt, fields=f, order_by="name asc")
        return cols, [{"name": x.name, "designacao": _t(dt, x.name), "numerario": "Sim" if x.type == "Cash" else "Não", "tipo": TIPO_PAG.get(x.type) or _(x.type or ""),
                       "programa": x.get("orbit_metodo_programa") or "", "ativo": "Sim" if cint(x.enabled) else "Não"} for x in r]
    if chave == "prazos":
        cols = [("designacao", "Designação"), ("dias", "Dias"), ("desconto", "Desconto")]
        r = frappe.get_all(dt, fields=["name", "credit_days", "credit_months", "discount", "discount_type"], order_by="credit_days asc, name asc")
        return cols, [{"name": x.name, "designacao": x.name, "dias": cint(x.credit_days) + 30 * cint(x.credit_months),
                       "desconto": (_num(x.discount) + (" %" if x.discount_type == "Percentage" else " €")) if flt(x.discount) else "0"} for x in r]
    if chave == "unidades":
        cols = [("designacao", "Designação"), ("abreviatura", "Abreviatura"), ("codigo", "Código UNECERec20"), ("ativo", "Ativa")]
        r = frappe.get_all(dt, fields=["name", "uom_name", "symbol", "common_code", "enabled"], order_by="uom_name asc")
        return cols, [{"name": x.name, "designacao": _t(dt, x.name), "abreviatura": x.symbol or "", "codigo": x.common_code or "",
                       "ativo": "Sim" if cint(x.enabled) else "Não", "inativo": not cint(x.enabled)} for x in r]
    if chave == "zonas":
        cols = [("designacao", "Designação"), ("abreviatura", "Abreviatura"), ("grupo", "Pertence a")]
        f = ["name", "parent_territory"] + (["orbit_abreviatura"] if frappe.get_meta(dt).has_field("orbit_abreviatura") else [])
        r = frappe.get_all(dt, filters={"is_group": 0}, fields=f, order_by="name asc")
        return cols, [{"name": x.name, "designacao": _t(dt, x.name), "abreviatura": x.get("orbit_abreviatura") or "", "grupo": _t(dt, x.parent_territory or "")} for x in r]
    if chave == "bancarios":
        cols = [("nome", "Nome"), ("valor", "Valor"), ("predefinido", "Predefinido")]
        r = frappe.get_all(dt, filters={"is_company_account": 1, "company": empresa}, fields=["name", "account_name", "bank", "iban", "bank_account_no", "is_default"], order_by="is_default desc, name asc")
        out = [{"name": x.name, "nome": x.account_name + (" (" + x.bank + ")" if x.bank else ""), "valor": x.iban or x.bank_account_no or "",
                "predefinido": "Empresa" if cint(x.is_default) else ""} for x in r]
        if frappe.get_meta("Brand").has_field("orbit_iban"):
            tem_emp = frappe.get_meta("Brand").has_field("orbit_empresa")
            for b in frappe.get_all("Brand", filters={"orbit_iban": ["is", "set"]},
                                    fields=["name", "orbit_iban"] + (["orbit_empresa"] if tem_emp else []), order_by="name asc"):
                if tem_emp and b.get("orbit_empresa") and b.orbit_empresa != empresa:
                    continue
                out.append({"name": "marca:" + b.name, "nome": "IBAN da marca " + b.name, "valor": b.orbit_iban, "predefinido": b.name,
                            "editar": _href("Brand", b.name), "pode_eliminar": False})
        return cols, out
    if chave == "mensagens":
        cols = [("titulo", "Título"), ("assunto", "Assunto"), ("mensagem", "Mensagem")]
        r = frappe.get_all(dt, fields=["name", "subject", "response", "response_html", "use_html"], order_by="name asc")
        def curto(x):
            t = frappe.utils.strip_html(x.response_html if cint(x.use_html) else (x.response or "")) or ""
            t = " ".join(t.split())
            return t[:180] + ("…" if len(t) > 180 else "")
        return cols, [{"name": x.name, "titulo": _t(dt, x.name), "assunto": x.subject or "", "mensagem": curto(x)} for x in r]
    return [], []


@frappe.whitelist()
def listar(chave, empresa=None):
    nomes = {c: (t, x, b) for c, t, x, b in TABELAS}
    if chave not in nomes:
        frappe.throw(_("Tabela desconhecida."))
    e = _empresa(empresa)
    dt = DOCTYPE.get(chave)
    if dt and not _pode(dt):
        frappe.throw(_("Sem permissão para ver esta tabela."), frappe.PermissionError)
    cols, linhas = _linhas(chave, e)
    if chave in ("pagamento", "unidades", "zonas", "mensagens") and cols:   # pela ordem do nome em português
        k = cols[0][0]
        linhas.sort(key=lambda l: frappe.utils.cstr(l.get(k)).casefold())
    titulo, texto, botao = nomes[chave]
    pode_criar = (chave in INLINE and _pode("Company", "write")) or (bool(dt) and _pode(dt, "create"))
    pode_eliminar = (chave in INLINE and _pode("Company", "write")) or (bool(dt) and _pode(dt, "delete"))
    for l in linhas:
        if chave not in INLINE and "editar" not in l and chave != "series":
            l["editar"] = _href(l.get("dt") or dt, l["name"])
        l.setdefault("pode_eliminar", pode_eliminar)
        if not pode_eliminar:
            l["pode_eliminar"] = False
    ajuda = {
        "series": "O registo das séries na AT e a comunicação dos documentos fazem-se no programa certificado. "
                  "Aqui escolhe qual série do programa o Orbit usa para cada tipo de documento e marca.",
        "templates": "Cada marca é um template de identificação: nome, contribuinte, morada, logótipo e IBAN que aparecem nos documentos.",
        "impostos": "As taxas de IVA de venda e de compra da empresa e os ecovalores. A taxa predefinida é a do grupo de artigos de topo.",
        "viaturas": "As matrículas aparecem como sugestão nos documentos de transporte; as usadas num documento ficam guardadas aqui.",
        "expedicao": "Os métodos de expedição aparecem como sugestão nos clientes e nos documentos.",
        "prazos": "Os prazos aparecem no formulário dos documentos e calculam a data de vencimento.",
        "zonas": "As zonas servem para agrupar os clientes nas pesquisas e nas consultas.",
    }.get(chave, "")
    return {"chave": chave, "titulo": titulo, "texto": texto, "botao": botao, "ajuda": ajuda, "empresa": e,
            "colunas": [{"k": k, "rot": r} for k, r in cols], "linhas": linhas, "inline": chave in INLINE,
            "adicionar": (None if (chave in INLINE or chave == "series" or not pode_criar) else _href(dt)),
            "pode_criar": bool(pode_criar) and chave != "series", "pode_eliminar": bool(pode_eliminar) and chave != "series",
            "ligacao": _href("Ligacao Faturacao", frappe.db.get_value("Ligacao Faturacao", {"company": e}, "name"))
            if chave == "series" and frappe.db.exists("DocType", "Ligacao Faturacao") and frappe.db.get_value("Ligacao Faturacao", {"company": e}, "name") else None}


def _gravar_texto(empresa, campo, lista):
    if not _pode("Company", "write"):
        frappe.throw(_("Sem permissão para alterar a empresa."), frappe.PermissionError)
    frappe.db.set_value("Company", empresa, campo, "\n".join(lista))


@frappe.whitelist(methods=["POST"])
def adicionar(chave, valor, empresa=None):
    """Só para as listas da empresa (viaturas e métodos de expedição)."""
    if chave not in INLINE:
        frappe.throw(_("Esta tabela acrescenta-se pela ficha."))
    e = _empresa(empresa)
    v = " ".join((valor or "").split())
    if chave == "viaturas":
        from orbit.faturacao.transporte import matricula
        v = matricula(v) or ""
        if not v:
            frappe.throw(_("A matrícula não é válida."))
    if not v:
        frappe.throw(_("Indique a designação."))
    lista = _linhas_texto(e, INLINE[chave])
    if v in lista:
        frappe.throw(_("Já existe."))
    _gravar_texto(e, INLINE[chave], lista + [v])
    return listar(chave, e)


@frappe.whitelist(methods=["POST"])
def eliminar(chave, nomes, empresa=None):
    """Apaga os registos marcados; os que estão em uso ficam e dizem porquê."""
    nomes = frappe.parse_json(nomes) if isinstance(nomes, str) else (nomes or [])
    e = _empresa(empresa)
    res = []
    if chave in INLINE:
        lista = _linhas_texto(e, INLINE[chave])
        _gravar_texto(e, INLINE[chave], [x for x in lista if x not in nomes])
        return {"resultado": [{"name": n, "ok": True} for n in nomes]}
    if chave in ("series",):
        frappe.throw(_("As séries alteram-se na ligação ao programa certificado."))
    dt = DOCTYPE[chave]
    for n in nomes:
        alvo = dt
        if chave == "impostos" and frappe.db.exists("Taxa Ambiental", n) and not frappe.db.exists(dt, n):
            alvo = "Taxa Ambiental"
        if str(n).startswith("marca:"):
            res.append({"name": n, "ok": False, "motivo": "O IBAN da marca altera-se na ficha da marca."})
            continue
        try:
            frappe.delete_doc(alvo, n)
            frappe.db.commit()
            res.append({"name": n, "ok": True})
        except frappe.LinkExistsError:
            frappe.db.rollback()
            res.append({"name": n, "ok": False, "motivo": "Em uso noutros registos."})
        except frappe.PermissionError:
            frappe.db.rollback()
            res.append({"name": n, "ok": False, "motivo": "Sem permissão."})
        except Exception as ex:
            frappe.db.rollback()
            res.append({"name": n, "ok": False, "motivo": frappe.utils.strip_html(str(ex))[:200] or "Não foi possível apagar."})
    return {"resultado": res}


# ── a ficha «Empresa» ─────────────────────────────────────────────────────────────────────────────────
OPCOES = [
    # (separador, secção, rótulo, doctype single, campo, invertido)
    ("documentos", "1. Mensagens de alertas", "Alerta na venda abaixo do preço de custo", "Selling Settings", "validate_selling_price", False),
    ("documentos", "2. Criação/edição de documentos", "Atualizar o vencimento pelo prazo do cliente automaticamente", "Accounts Settings", "automatically_fetch_payment_terms", False),
    ("documentos", "2. Criação/edição de documentos", "Altera os preços de compra ao inserir faturas de fornecedor", "Stock Settings", "update_existing_price_list_rate", False),
    ("documentos", "2. Criação/edição de documentos", "Arredondamento à linha (desligado = ao documento)", "Accounts Settings", "round_row_wise_tax", False),
    ("documentos", "3. Exportação PDF", "Mostrar os impostos em tabela", "Accounts Settings", "show_taxes_as_table_in_print", False),
    ("documentos", "3. Exportação PDF", "Mostrar o plano de pagamentos", "Accounts Settings", "show_payment_schedule_in_print", False),
    ("documentos", "4. Stocks", "Bloquear a faturação com stock a zero ou negativo", "Stock Settings", "allow_negative_stock", True),
]
CASAS = ["", "2", "3", "4", "5", "6", "7", "8", "9"]


def _morada(empresa):
    nome = frappe.get_all("Dynamic Link", filters={"link_doctype": "Company", "link_name": empresa, "parenttype": "Address"},
                          pluck="parent", limit=1)
    if not nome:
        return {"name": None}
    a = frappe.db.get_value("Address", nome[0], ["name", "address_line1", "address_line2", "pincode", "city", "county", "state", "country"], as_dict=True)
    return a or {"name": None}


@frappe.whitelist()
def empresa_ler(empresa=None):
    e = _empresa(empresa)
    if not e or not _pode("Company"):
        frappe.throw(_("Sem permissão."), frappe.PermissionError)
    c = frappe.get_doc("Company", e)
    meta = c.meta
    g = lambda f: c.get(f) if meta.has_field(f) else None
    lig = frappe.db.get_value("Ligacao Faturacao", {"company": e}, ["name", "programa", "activa", "modo", "zona_fiscal"], as_dict=True) \
        if frappe.db.exists("DocType", "Ligacao Faturacao") else None
    opcoes = []
    for sep, sec, rot, dt, campo, inv in OPCOES:
        if frappe.db.exists("DocType", dt) and frappe.get_meta(dt).has_field(campo):
            v = cint(frappe.db.get_single_value(dt, campo))
            opcoes.append({"sep": sep, "sec": sec, "rot": rot, "chave": dt + "." + campo, "valor": (not v) if inv else bool(v)})
    bm = frappe.get_meta("Brand")
    marcas = [m for m in frappe.get_all("Brand", fields=["name"] + [f for f in ("orbit_empresa", "orbit_email_envio", "orbit_email", "orbit_aspecto", "orbit_papel_timbrado") if bm.has_field(f)], order_by="name asc")
              if not m.get("orbit_empresa") or m.orbit_empresa == e]   # sem empresa = de todas
    ult = frappe.db.get_value("Company", e, ["modified", "modified_by"], as_dict=True)
    return {
        "empresa": e, "empresas": frappe.get_all("Company", pluck="name"),
        "pode_escrever": _pode("Company", "write"), "gestor": _gestor(),
        "ultima": {"quem": frappe.utils.get_fullname(ult.modified_by), "quando": str(ult.modified)[:16]},
        "geral": {"company_name": c.company_name, "tax_id": c.tax_id or "", "orbit_capital_social": g("orbit_capital_social") or 0,
                  "orbit_registo_comercial": g("orbit_registo_comercial") or "", "orbit_conservatoria": g("orbit_conservatoria") or "",
                  "company_logo": c.company_logo or "", "phone_no": c.phone_no or "", "fax": c.fax or "", "email": c.email or "",
                  "website": c.website or "", "date_of_incorporation": str(c.date_of_incorporation or "")},
        "morada": _morada(e),
        "faturacao": {"default_currency": c.default_currency, "country": c.country, "zona_fiscal": (lig or {}).get("zona_fiscal") or "PT",
                      "orbit_retalhista": cint(g("orbit_retalhista")), "orbit_cae_codigo": g("orbit_cae_codigo") or "",
                      "orbit_cae_designacao": g("orbit_cae_designacao") or ""},
        "casas": {"valor": frappe.db.get_single_value("System Settings", "float_precision") or "", "opcoes": CASAS},
        "opcoes": opcoes,
        "ligacao": ({"name": lig.name, "programa": _programa(lig.programa)[0], "activa": cint(lig.activa), "modo": lig.modo,
                     "url": _programa(lig.programa)[1], "href": _href("Ligacao Faturacao", lig.name)} if lig else None),
        "marcas": [{"name": m.name, "remetente": m.get("orbit_email_envio") or m.get("orbit_email") or "",
                    "aspecto": m.get("orbit_aspecto") or "", "timbre": bool(m.get("orbit_papel_timbrado")), "href": _href("Brand", m.name)} for m in marcas],
        "preferencias": {"orbit_prazo_omissao": g("orbit_prazo_omissao") or "", "orbit_pagamento_omissao": g("orbit_pagamento_omissao") or "",
                         "orbit_expedicao_omissao": g("orbit_expedicao_omissao") or "",
                         "prazos": [p[0] for p in prazos_lista()],
                         "pagamentos": [{"v": n, "r": _t("Mode of Payment", n)} for n in frappe.get_all("Mode of Payment", filters={"enabled": 1}, pluck="name", order_by="name asc")],
                         "expedicoes": _linhas_texto(e, "orbit_metodos_expedicao")},
    }


@frappe.whitelist(methods=["POST"])
def empresa_guardar(empresa, dados):
    e = _empresa(empresa)
    if not _pode("Company", "write"):
        frappe.throw(_("Sem permissão para alterar a empresa."), frappe.PermissionError)
    d = frappe.parse_json(dados) if isinstance(dados, str) else (dados or {})
    c = frappe.get_doc("Company", e)
    livres = ["orbit_capital_social", "orbit_registo_comercial", "orbit_conservatoria", "phone_no", "fax", "email", "website",
              "orbit_retalhista", "orbit_cae_codigo", "orbit_cae_designacao", "orbit_prazo_omissao", "orbit_pagamento_omissao",
              "orbit_expedicao_omissao"]
    for bloco in ("geral", "faturacao", "preferencias"):
        for k, v in (d.get(bloco) or {}).items():
            if k in livres and c.meta.has_field(k):
                c.set(k, v)
    c.save()
    m = d.get("morada") or {}
    if m and any(m.get(k) for k in ("address_line1", "city", "pincode")):
        if m.get("name") and frappe.db.exists("Address", m["name"]):
            a = frappe.get_doc("Address", m["name"])
        else:
            a = frappe.get_doc({"doctype": "Address", "address_title": c.company_name, "address_type": "Billing",
                                "is_your_company_address": 1, "links": [{"link_doctype": "Company", "link_name": e}]})
        for k in ("address_line1", "address_line2", "pincode", "city", "county", "country"):
            if k in m:
                a.set(k, m.get(k) or "")
        if not a.country:
            a.country = c.country or "Portugal"
        a.save()
    if _gestor():
        for x in d.get("opcoes") or []:
            dt, _s, campo = (x.get("chave") or "").partition(".")
            linha = next((o for o in OPCOES if o[3] == dt and o[4] == campo), None)
            if not linha:
                continue
            v = bool(x.get("valor"))
            frappe.db.set_single_value(dt, campo, int((not v) if linha[5] else v))
        if "casas" in d and d["casas"] in CASAS:
            frappe.db.set_single_value("System Settings", "float_precision", d["casas"])
    frappe.db.commit()
    return empresa_ler(e)
