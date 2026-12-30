"""O ERP inteiro na interface do Orbit (21-11-2026, docs/PLANO-ORBIT-INTERFACE-UNICA.md §14 — U1 e U2).

Em vez de refazer centenas de ecrãs do ERPNext, a interface lê a definição de cada tipo de documento (a mesma que
o ERPNext usa: campos, secções, separadores, tabelas, ligações, obrigatórios) e desenha uma lista e uma ficha
genéricas. O motor continua a ser o do ERPNext: tudo é lido e gravado pelo próprio Frappe (`get_list`,
`get_doc().save()`), com as permissões da pessoa — nenhuma regra, validação ou lançamento é refeito aqui.

| Função | Para quê |
|---|---|
| `modulos` | os módulos do ERP e do RH a que a pessoa tem acesso (os mesmos ícones da secretária) |
| `menu` | as entradas de um módulo (Workspace Sidebar do Frappe 16): documentos, relatórios, páginas, por secções |
| `meta` | a definição de um tipo de documento, já traduzida, com as tabelas-filhas e o que a pessoa pode fazer |
| `lista` | uma página da lista, com pesquisa e filtros simples |
| `documento` / `gravar` / `apagar` / `submeter` / `cancelar` | o registo |
| `procurar` | a pesquisa de um campo de ligação (a mesma do ERPNext: `search_link`) |
"""
import json

import frappe
from frappe import _

from orbit.interface.api import _guarda

# Títulos de secção que o ERPNext não traduz para pt.
_SECOES = {"Tools": "Ferramentas", "Setup": "Definições", "Reports": "Relatórios", "Settings": "Definições",
           "Masters": "Dados mestre", "Transactions": "Transações", "Other Reports": "Outros relatórios",
           "Key Reports": "Relatórios principais", "Payments": "Pagamentos", "Taxes": "Impostos"}


def _tr(t: str) -> str:
    if t in _SECOES:            # #18 (02-12-2026): as nossas secções ganham à tradução do Frappe («Setup» → «Definições»)
        return _marca(_SECOES[t])
    x = _(t or "")
    return _marca(_SECOES.get(x, x) if x == t else x)


# O cliente vê «Orbit», nunca os nomes dos programas por baixo (24-11-2026, pedido do Vítor)
_MARCAS = [(r"ERPNext CRM", "CRM e vendas"), (r"Frappe CRM", "CRM"), (r"Frappe HR", "RH"), (r"Helpdesk", "Desk"),
           (r"ERPNext", "ERP"), (r"Frappe", "Orbit")]


def _marca(t: str) -> str:
    import re as _re
    for a, b in _MARCAS:
        t = _re.sub(a, b, t or "")
    return t


# Tipos de campo de estrutura. 25-11-2026 (regra do Vítor): nenhum campo que o ecrã antigo mostra pode faltar
# na interface — a ficha desenha todos os tipos; só o «Fold» (antigo, sem efeito no Frappe 16) fica de fora.
_ESTRUTURA = {"Section Break", "Column Break", "Tab Break"}
_SEM_UI = {"Fold"}
# Tipos sem valor próprio (não se gravam): texto, títulos, botões, imagem de outro campo.
_SEM_VALOR = {"HTML", "Button", "Heading", "Image", "Fold"}
_FILHAS = ("Table", "Table MultiSelect")
# Opções mal traduzidas pela tradução do Frappe/ERPNext por serem a mesma palavra noutro módulo.
_OPCOES_TR = {("Email Account", "auth_method", "Basic"): "Básica"}   # «Vencimento base» é o salário do RH
# Opções que a interface não oferece (só aparecem se já estiverem escolhidas).
_OPCOES_OCULTAS = {("Email Account", "service"): {"Frappe Mail"}}   # produto da Frappe Cloud, não o Orbit Mail
_PADRAO = {"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx", "parent", "parentfield",
           "parenttype", "doctype", "_user_tags", "_comments", "_assign", "_liked_by", "_seen"}
_PROPS = ("fieldname", "fieldtype", "options", "reqd", "read_only", "hidden", "depends_on", "mandatory_depends_on",
          "read_only_depends_on", "in_list_view", "in_standard_filter", "default", "collapsible", "bold",
          "fetch_from", "no_copy", "allow_on_submit", "precision", "length", "non_negative")


def _ler(doctype: str) -> None:
    if not frappe.db.exists("DocType", doctype):
        frappe.throw(_("Tipo de documento desconhecido."), frappe.DoesNotExistError)
    if not frappe.has_permission(doctype, "read"):
        frappe.throw(_("Sem acesso a {0}.").format(_(doctype)), frappe.PermissionError)


# ── U1: módulos e menus ────────────────────────────────────────────────────────────────────────────────
@frappe.whitelist()
def modulos():
    """Os módulos (grupo, nome, barra lateral) — a mesma escolha do contexto, mas a apontar para o /orbit."""
    _guarda()
    from orbit.interface.api import _modulos
    out = []
    for m in _modulos():
        barra = m.get("barra")
        if barra and frappe.db.exists("Workspace Sidebar", barra):
            out.append({"nome": m["nome"], "grupo": m["grupo"], "barra": barra})
    return out


# Relatórios que dão lugar a um ecrã próprio no menu dos módulos (25-11-2026)
CONTAS_NATIVAS = {"Accounts Receivable": "receber", "Accounts Payable": "pagar"}


@frappe.whitelist()
def menu(barra: str):
    """As entradas de um módulo, por secções. Documentos abrem na interface; o resto (relatórios, páginas,
    painéis) ainda abre o ecrã do ERPNext dentro do Orbit (U5)."""
    _guarda()
    if not frappe.db.exists("Workspace Sidebar", barra):
        frappe.throw(_("Módulo desconhecido."), frappe.DoesNotExistError)
    s = frappe.get_doc("Workspace Sidebar", barra)
    secoes, atual = [], {"titulo": "", "itens": []}
    # 25-11-2026: contabilidade desligada (a opção inicial) — fora do menu o plano de contas, lançamentos e relatórios
    from orbit import empresas as _E
    sem_contab = not _E.contabilidade_ligada()
    for i in s.items:
        if i.type == "Section Break":
            if atual["itens"]:
                secoes.append(atual)
            atual = {"titulo": _tr(i.label or ""), "itens": []}
            continue
        if i.type != "Link" or not i.link_to:
            continue
        # 25-11-2026: contabilidade desligada — fora o plano de contas, lançamentos, relatórios e painéis contabilísticos
        if sem_contab and ((i.link_type == "DocType" and i.link_to in _E.DOCTYPES_CONTAB)
                           or (i.link_type == "Report" and i.link_to in _E.RELATORIOS_CONTAB)
                           or (i.link_type in ("Workspace", "Workspace Sidebar") and i.link_to in _E.MODULOS_CONTAB)
                           or (i.link_type == "Dashboard" and i.link_to in _E.PAINEIS_CONTAB)):
            continue
        # 25-11-2026: o que o ecrã antigo mostra e a interface deixava de fora — painéis e ligações a outro módulo
        # 25-11-2026 (Vítor): nenhuma entrada abre a secretária antiga — o painel tem ecrã próprio (#/erp-painel/<nome>)
        if i.link_type == "Dashboard":
            if frappe.db.exists("Dashboard", i.link_to):
                atual["itens"].append({"tipo": "painel", "rotulo": _marca(_(i.label or i.link_to)) if (i.label or "") != "Dashboard" else _("Painel"),
                                       "painel": i.link_to, "icone": i.icon})
            continue
        # «A receber» / «A pagar»: o que cada cliente deve e o que se deve a cada fornecedor (orbit/interface/contas.py),
        # em vez da lista de clientes e do relatório cru. Funciona com a contabilidade desligada.
        if i.link_type == "Report" and i.link_to in CONTAS_NATIVAS:
            lado = CONTAS_NATIVAS[i.link_to]
            if frappe.has_permission("Sales Invoice" if lado == "receber" else "Purchase Invoice", "read"):
                atual["itens"].insert(0, {"tipo": "nativo", "rotulo": _("Em dívida por cliente") if lado == "receber" else _("Em dívida a fornecedores"),
                                          "rota": "contas/" + lado, "icone": i.icon})
                atual.setdefault("resumos", []).append(lado)
            continue
        if i.link_type == "Workspace":
            if i.link_to != barra and frappe.db.exists("Workspace Sidebar", i.link_to):   # o «Home» é o próprio módulo
                atual["itens"].append({"tipo": "mod", "rotulo": _marca(_(i.label or i.link_to)), "barra": i.link_to, "icone": i.icon})
            continue
        if i.link_type == "DocType":
            if not frappe.db.exists("DocType", i.link_to) or not frappe.has_permission(i.link_to, "read"):
                continue
            item = {"tipo": "doc", "rotulo": _marca(_(i.label or i.link_to)), "doctype": i.link_to,
                    "single": frappe.get_meta(i.link_to).issingle, "icone": i.icon}
            # 25-11-2026: «Nota de crédito/débito» abria a lista de todas as faturas — passa a abrir só as devoluções
            if (i.label or "") in ("Credit Note", "Debit Note") and frappe.get_meta(i.link_to).has_field("is_return"):
                item["filtros"] = [["is_return", "=", 1]]
            atual["itens"].append(item)
        elif i.link_type == "Report":
            # U5 (21-11): os relatórios abrem na interface (#/erp-rel/<nome>)
            if frappe.db.exists("Report", i.link_to) and frappe.has_permission("Report", "read"):
                atual["itens"].append({"tipo": "rel", "rotulo": _marca(_(i.label or i.link_to)), "relatorio": i.link_to, "icone": i.icon})
        # Páginas e endereços do /desk (POS, funil de vendas, organograma, gestor de permissões, construtor de
        # impressão, cópias de segurança…) ficam fora: abriam a secretária antiga. Razões em
        # docs/PLANO-ORBIT-OPCOES-DOS-ORIGINAIS.md §4 — voltam quando tiverem ecrã próprio.
    if atual["itens"]:
        secoes.append(atual)
    return {"titulo": _(s.title or barra), "secoes": secoes}


# ── U2: definição, lista e registo ─────────────────────────────────────────────────────────────────────
def _campos(meta) -> list:
    out = []
    for f in meta.fields:
        if f.fieldtype in _SEM_UI and f.fieldtype not in _ESTRUTURA:
            continue
        d = {k: f.get(k) for k in _PROPS if f.get(k) not in (None, "", 0) or k in ("fieldname", "fieldtype")}
        # 23-11-2026: campo sem rótulo mostrava o nome técnico (ASSIGN_CONDITION) — passa a texto traduzível
        d["label"] = _marca(_(f.label) if f.label else (_(frappe.unscrub(f.fieldname)) if f.fieldtype not in _ESTRUTURA else ""))
        if f.fieldtype == "Select" and f.options:
            ocultas = _OPCOES_OCULTAS.get((meta.name, f.fieldname), set())
            d["opcoes"] = [{"v": o, "r": _OPCOES_TR.get((meta.name, f.fieldname, o)) or (_marca(_(o)) if o else ""),
                            **({"oculta": 1} if o in ocultas else {})} for o in f.options.split("\n")]
        if f.description:
            d["descricao"] = _marca(_(f.description))
        out.append(d)
    return out


def _item_separador_loja(cs: list) -> list:
    """09-12-2026 (Vítor: «não vejo galeria nenhuma»): os campos do importador e da loja (orbit_*) são acrescentados
    depois da «description» e o ERPNext põe-nos no separador «Contabilidade». Aqui, só na interface, passam a um
    separador próprio «Loja e importador» logo a seguir a «Detalhes»; a galeria vai para o topo de «Detalhes»
    (app.js), por isso o campo das miniaturas deixa de aparecer no meio dos outros."""
    i = next((k for k, c in enumerate(cs) if c.get("fieldname") == "accounting" and c.get("fieldtype") == "Tab Break"), None)
    if i is None:
        return cs
    j = i + 1
    while j < len(cs) and str(cs[j].get("fieldname") or "").startswith("orbit_"):
        j += 1
    if j == i + 1:
        return cs
    for c in cs[i + 1:j]:
        if c.get("fieldname") == "orbit_imagens":
            c["hidden"] = 1
    tab = {"fieldname": "orbit_tab_loja", "fieldtype": "Tab Break", "label": "Loja e importador"}
    return cs[:i] + [tab] + cs[i + 1:j] + [cs[i]] + cs[j:]


@frappe.whitelist()
def meta(doctype: str):
    _guarda()
    _ler(doctype)
    m = frappe.get_meta(doctype)
    filhas = {}
    for f in m.fields:
        if f.fieldtype in _FILHAS and f.options and frappe.db.exists("DocType", f.options):
            fm = frappe.get_meta(f.options)
            filhas[f.options] = {"campos": _campos(fm)}
    pode = {p: bool(frappe.has_permission(doctype, p)) for p in ("create", "write", "delete")}
    pode.update({p: bool(m.is_submittable and frappe.has_permission(doctype, p)) for p in ("submit", "cancel")})
    return {
        "doctype": doctype, "rotulo": _marca(_(doctype)), "single": m.issingle, "submetivel": m.is_submittable,
        "titulo": m.title_field or ("item_name" if doctype == "Item" else None), "imagem": m.image_field,
        "pesquisa": [c.strip() for c in (m.search_fields or "").split(",") if c.strip()],
        "nomeacao": m.autoname or "", "campos": _item_separador_loja(_campos(m)) if doctype == "Item" else _campos(m), "filhas": filhas, "pode": pode,
        "desk": "/desk/" + frappe.scrub(doctype).replace("_", "-"),   # o ecrã antigo, para os botões que só lá correm
        "transacao": doctype in TRANSACOES,
        "lista": [f.fieldname for f in m.fields if f.in_list_view and f.fieldtype not in _ESTRUTURA and f.fieldtype not in _SEM_VALOR][:6],
        "filtros": [{"fieldname": f.fieldname, "label": _(f.label or f.fieldname), "fieldtype": f.fieldtype,
                     "options": f.options} for f in m.fields if f.in_standard_filter][:8],
    }


@frappe.whitelist()
def lista(doctype: str, q: str = None, filtros: str = None, pagina: int = 0, ordem: str = None):
    _guarda()
    _ler(doctype)
    m = frappe.get_meta(doctype)
    titulo = m.title_field if m.title_field and m.has_field(m.title_field) else None
    colunas = [f.fieldname for f in m.fields if f.in_list_view and f.fieldtype not in _ESTRUTURA and f.fieldtype not in _FILHAS and f.fieldtype not in _SEM_VALOR
               and f.fieldname != titulo][:6]   # o título não se repete como coluna
    campos = ["name", "modified"] + ([titulo] if titulo else []) + colunas
    if m.is_submittable:
        campos.append("docstatus")
    if m.has_field("status") and "status" not in campos:
        campos.append("status")
    f = []
    for c, op, v in json.loads(filtros or "[]")[:10]:
        if m.has_field(c) or c == "name":
            f.append([doctype, c, op if op in ("=", "!=", "like", ">", "<", ">=", "<=", "is") else "=", v])
    ou = None
    if q and q.strip():
        alvo = f"%{q.strip()}%"
        ou = [[doctype, "name", "like", alvo]] + [[doctype, c, "like", alvo] for c in
                                                   ([titulo] if titulo else []) + [s.strip() for s in (m.search_fields or "").split(",") if s.strip() and m.has_field(s.strip())]]
    por = 50
    ordem = ordem if ordem and ordem.split(" ")[0] in campos and ordem.split(" ")[-1] in ("asc", "desc") else "modified desc"
    linhas = frappe.get_list(doctype, fields=list(dict.fromkeys(campos)), filters=f, or_filters=ou,
                             order_by=ordem, start=int(pagina) * por, page_length=por + 1)
    return {"linhas": linhas[:por], "mais": len(linhas) > por, "colunas": colunas, "titulo": titulo}


@frappe.whitelist()
def documento(doctype: str, name: str = None):
    _guarda()
    _ler(doctype)
    m = frappe.get_meta(doctype)
    if m.issingle:
        name = doctype
    if not name:   # novo: os valores por omissão do ERPNext
        d = frappe.new_doc(doctype)
        return {"doc": d.as_dict(), "novo": True}
    d = frappe.get_doc(doctype, name)
    d.check_permission("read")
    return {"doc": d.as_dict(), "novo": False, "pode_gravar": bool(d.has_permission("write"))}


def _aplicar(d, dados: dict) -> None:
    """Só os campos que a definição permite editar; as tabelas-filhas são substituídas linha a linha."""
    m = d.meta
    for f in m.fields:
        if f.fieldname not in dados or f.fieldtype in _ESTRUTURA or f.fieldtype in _SEM_VALOR:
            continue
        if f.read_only and f.fieldtype not in _FILHAS:
            continue
        if d.docstatus == 1 and not f.allow_on_submit:
            continue
        if f.fieldtype in _FILHAS:
            linhas = []
            for r in dados.get(f.fieldname) or []:
                limpa = {k: v for k, v in r.items() if k not in _PADRAO or k == "name"}
                if not str(limpa.get("name") or "").strip() or str(limpa.get("name")).startswith("novo-"):
                    limpa.pop("name", None)
                linhas.append(limpa)
            d.set(f.fieldname, linhas)
        else:
            d.set(f.fieldname, dados[f.fieldname])


@frappe.whitelist(methods=["POST"])
def gravar(doctype: str, dados: str):
    _guarda()
    _ler(doctype)
    dados = json.loads(dados) if isinstance(dados, str) else dados
    # 27-11-2026 (Vítor): uma proposta tem sempre marca (logótipo, série, condições, rodapé) quando há marcas
    if doctype == "Quotation" and not dados.get("orbit_marca") and frappe.db.count("Brand", {"orbit_serie": ["is", "set"]}):
        frappe.throw(_("Escolha a marca da proposta antes de gravar."))
    m = frappe.get_meta(doctype)
    nome = doctype if m.issingle else dados.get("name")
    existe = m.issingle or bool(nome and not str(nome).startswith("novo-") and frappe.db.exists(doctype, nome))
    if existe:
        d = frappe.get_doc(doctype, nome)
        d.check_permission("write")
        _aplicar(d, dados)
        d.save()
    else:
        if not frappe.has_permission(doctype, "create"):
            frappe.throw(_("Sem permissão para criar {0}.").format(_(doctype)), frappe.PermissionError)
        d = frappe.new_doc(doctype)
        _aplicar(d, dados)
        if dados.get("__nome") and (not m.autoname or m.autoname.lower() == "prompt"):
            d.name = dados.get("__nome")
        d.insert()
    return {"doc": d.as_dict()}


@frappe.whitelist(methods=["POST"])
def apagar(doctype: str, name: str):
    _guarda()
    _ler(doctype)
    frappe.delete_doc(doctype, name)   # o Frappe confirma a permissão e as ligações
    return {"ok": True}


@frappe.whitelist(methods=["POST"])
def submeter(doctype: str, name: str):
    _guarda()
    d = frappe.get_doc(doctype, name)
    d.check_permission("submit")
    from orbit.inventario.series_falta import exigir
    exigir(d)   # 30-12-2026: os números de série em falta pedem-se antes de emitir
    d.submit()
    return {"doc": d.as_dict()}


@frappe.whitelist(methods=["POST"])
def cancelar(doctype: str, name: str):
    _guarda()
    d = frappe.get_doc(doctype, name)
    d.check_permission("cancel")
    d.cancel()
    return {"doc": d.as_dict()}


@frappe.whitelist()
def traducoes():
    """Os nomes das listas de configuração em PT-PT (orbit/configuracao_pt.py), para a interface mostrar."""
    _guarda()
    from orbit.configuracao_pt import mapa
    return mapa()


@frappe.whitelist()
def procurar(doctype: str, txt: str = "", filtros: str = None, limite: int = 12, parte: str = None):
    """A pesquisa de um campo de ligação, a mesma do ERPNext (respeita as permissões e os filtros por omissão).

    23-12-2026 (Vítor): `parte` = {"doctype", "name"} — numa morada ou num contacto só aparecem os ligados a esse
    cliente/fornecedor/empresa (o que os set_query do ERPNext fazem no ecrã antigo). Sem nome → nenhum."""
    _guarda()
    if not frappe.db.exists("DocType", doctype):
        return []
    f = json.loads(filtros) if filtros else None
    if parte and doctype in ("Address", "Contact"):
        p = json.loads(parte) if isinstance(parte, str) else parte
        nomes = frappe.get_all("Dynamic Link", filters={"parenttype": doctype, "link_doctype": p.get("doctype"),
                                                       "link_name": p.get("name") or "__nenhum__"},
                               pluck="parent", distinct=True) if p.get("doctype") else []
        if not nomes:
            return []
        if isinstance(f, list):
            f = f + [[doctype, "name", "in", nomes]]
        else:
            f = dict(f or {}); f["name"] = ["in", nomes]
    from frappe.desk.search import search_link
    r = search_link(doctype, txt or "", filters=f, page_length=min(max(int(limite or 12), 1), 50))
    return [{"v": x.get("value"), "r": x.get("label") or x.get("value"), "d": x.get("description") or ""} for x in (r or [])]


# ── U3: documentos de venda e compra (21-11-2026) ──────────────────────────────────────────────────────
# Os cálculos são os do ERPNext: o documento por gravar vai ao servidor, que preenche o que o ERPNext
# preencheria (preço da lista, nome, unidade, impostos do modelo) e calcula os totais — sem gravar nada.
TRANSACOES = {"Quotation", "Sales Order", "Sales Invoice", "Delivery Note", "Purchase Order", "Purchase Invoice",
              "Purchase Receipt", "Material Request", "Supplier Quotation", "Request for Quotation",
              # U4 (21-11): stock e RH
              "Stock Entry", "Stock Reconciliation", "Timesheet", "Leave Application", "Expense Claim"}

# Criar o documento seguinte a partir de um submetido (as mesmas funções dos botões «Criar» do ERPNext).
CRIAR = {
    "Quotation": [("Sales Order", "erpnext.selling.doctype.quotation.quotation.make_sales_order")],
    "Sales Order": [("Delivery Note", "erpnext.selling.doctype.sales_order.sales_order.make_delivery_note"),
                    ("Sales Invoice", "erpnext.selling.doctype.sales_order.sales_order.make_sales_invoice")],
    "Delivery Note": [("Sales Invoice", "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_invoice")],
    "Purchase Order": [("Purchase Receipt", "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_receipt"),
                       ("Purchase Invoice", "erpnext.buying.doctype.purchase_order.purchase_order.make_purchase_invoice")],
    "Purchase Receipt": [("Purchase Invoice", "erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_invoice")],
    "Material Request": [("Purchase Order", "erpnext.stock.doctype.material_request.material_request.make_purchase_order")],
    "Supplier Quotation": [("Purchase Order", "erpnext.buying.doctype.supplier_quotation.supplier_quotation.make_purchase_order")],
}
# 25-11-2026 (lote 5 das opções dos originais): os «Criar →» do ERPNext que faltavam. Cada entrada: (destino, método,
# rótulo, chave); a chave distingue dois destinos iguais (fatura → nota de crédito também é uma Sales Invoice);
# «pe» = método com (dt, dn) como o get_payment_entry.
_PE = "erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry"
CRIAR_MAIS = {
    "Quotation": [("Sales Invoice", "erpnext.selling.doctype.quotation.quotation.make_sales_invoice", "Fatura", "Sales Invoice")],
    "Sales Order": [("Payment Entry", _PE, "Pagamento (adiantamento)", "pe"),
                    ("Material Request", "erpnext.selling.doctype.sales_order.sales_order.make_material_request", "Pedido de material", "Material Request"),
                    ("Purchase Order", "erpnext.selling.doctype.sales_order.sales_order.make_purchase_order", "Encomenda a fornecedor", "Purchase Order"),
                    ("Project", "erpnext.selling.doctype.sales_order.sales_order.make_project", "Projeto", "Project"),
                    ("Work Order", "erpnext.selling.doctype.sales_order.sales_order.make_work_orders", "Ordem de produção", "-")],
    "Sales Invoice": [("Payment Entry", _PE, "Pagamento", "pe"),
                      ("Sales Invoice", "erpnext.accounts.doctype.sales_invoice.sales_invoice.make_sales_return", "Nota de crédito", "devolucao"),
                      ("Delivery Note", "erpnext.accounts.doctype.sales_invoice.sales_invoice.make_delivery_note", "Guia de transporte", "Delivery Note")],
    "Delivery Note": [("Delivery Note", "erpnext.stock.doctype.delivery_note.delivery_note.make_sales_return", "Devolução", "devolucao")],
    "Purchase Order": [("Payment Entry", _PE, "Pagamento (adiantamento)", "pe")],
    "Purchase Invoice": [("Payment Entry", _PE, "Pagamento", "pe"),
                         ("Purchase Invoice", "erpnext.accounts.doctype.purchase_invoice.purchase_invoice.make_debit_note", "Nota de débito", "devolucao")],
    "Purchase Receipt": [("Purchase Receipt", "erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_return", "Devolução ao fornecedor", "devolucao")],
    "Material Request": [("Request for Quotation", "erpnext.stock.doctype.material_request.material_request.make_request_for_quotation", "Pedido de cotação", "Request for Quotation"),
                         ("Supplier Quotation", "erpnext.stock.doctype.material_request.material_request.make_supplier_quotation", "Cotação de fornecedor", "Supplier Quotation"),
                         ("Stock Entry", "erpnext.stock.doctype.material_request.material_request.make_stock_entry", "Movimento de stock", "Stock Entry")],
    "Request for Quotation": [("Supplier Quotation", "erpnext.buying.doctype.request_for_quotation.request_for_quotation.make_supplier_quotation_from_rfq", "Cotação de fornecedor", "Supplier Quotation")],
}


def _opcoes(doctype):
    out = [{"doctype": dt, "metodo": m, "rotulo": _marca(_(dt)), "chave": dt} for dt, m in CRIAR.get(doctype, [])]
    for dt, m, rot, chave in CRIAR_MAIS.get(doctype, []):
        if chave == "-":
            continue
        out.append({"doctype": dt, "metodo": m, "rotulo": _(rot), "chave": chave})
    return out


_TABELAS = ("items", "taxes", "time_logs", "expenses")


def _artigo_basico(r) -> None:
    """Nome, unidade e conversão de uma linha de artigo, como o ecrã do ERPNext preenche ao escolher o artigo."""
    if not r.item_code or r.item_name:
        return
    i = frappe.db.get_value("Item", r.item_code, ["item_name", "stock_uom", "description"], as_dict=True) or {}
    r.item_name = i.get("item_name")
    r.description = r.description or i.get("description")
    r.stock_uom = i.get("stock_uom")
    r.uom = r.uom or i.get("stock_uom")
    r.conversion_factor = r.conversion_factor or 1


def _calc_movimento(d) -> None:
    for r in d.items:
        _artigo_basico(r)
        r.transfer_qty = (r.qty or 0) * (r.conversion_factor or 1)
    d.set_actual_qty()
    d.calculate_rate_and_amount(raise_error_if_no_rate=False)


def _calc_inventario(d) -> None:
    from erpnext.stock.doctype.stock_reconciliation.stock_reconciliation import get_stock_balance_for
    for r in d.items:
        if not (r.item_code and r.warehouse):
            continue
        if not r.item_name:
            r.item_name = frappe.db.get_value("Item", r.item_code, "item_name")
        b = get_stock_balance_for(r.item_code, r.warehouse, d.posting_date, d.posting_time, company=d.company) or {}
        r.current_qty = b.get("qty") or 0
        r.current_valuation_rate = b.get("rate") or 0
        if r.qty is None or r.qty == "":
            r.qty = r.current_qty
        if not r.valuation_rate:
            r.valuation_rate = r.current_valuation_rate
        r.amount = (r.qty or 0) * (r.valuation_rate or 0)
        r.current_amount = r.current_qty * r.current_valuation_rate
        r.quantity_difference = (r.qty or 0) - r.current_qty
        r.amount_difference = r.amount - r.current_amount


def _calc_horas(d) -> None:
    d.calculate_hours() if hasattr(d, "calculate_hours") else None
    d.calculate_total_amounts()


def _calc_ausencia(d) -> None:
    from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on, get_number_of_leave_days
    if d.employee and d.leave_type and d.from_date and d.to_date:
        d.total_leave_days = get_number_of_leave_days(d.employee, d.leave_type, d.from_date, d.to_date,
                                                      d.half_day, d.half_day_date)
        saldo = get_leave_balance_on(d.employee, d.leave_type, d.from_date, d.to_date,
                                     consider_all_leaves_in_the_allocation_period=True, for_consumption=True)
        d.leave_balance = saldo.get("leave_balance") if isinstance(saldo, dict) else saldo


def _calc_despesas(d) -> None:
    d.calculate_total_amount()
    if hasattr(d, "calculate_taxes"):
        d.calculate_taxes()


_CALCULO_U4 = {"Stock Entry": _calc_movimento, "Stock Reconciliation": _calc_inventario, "Timesheet": _calc_horas,
               "Leave Application": _calc_ausencia, "Expense Claim": _calc_despesas}


@frappe.whitelist(methods=["POST"])
def recalcular(doctype: str, dados: str):
    """O documento como ficaria: valores em falta preenchidos e totais calculados. Nunca grava."""
    _guarda()
    _ler(doctype)
    if doctype not in TRANSACOES:
        frappe.throw(_("Este documento não tem cálculo de totais."))
    dados = json.loads(dados) if isinstance(dados, str) else dados
    dados["doctype"] = doctype
    nomes = {}   # as linhas novas da interface («novo-…») voltam com o mesmo nome, pela posição
    for t in _TABELAS:
        nomes[t] = [r.get("name") for r in dados.get(t) or []]
        for r in dados.get(t) or []:
            if str(r.get("name") or "").startswith("novo-"):
                r.pop("name")
    d = frappe.get_doc(dados)
    try:
        if doctype in _CALCULO_U4:
            _CALCULO_U4[doctype](d)
        else:
            if hasattr(d, "set_missing_values"):
                d.set_missing_values(for_validate=True)
            # 23-12-2026: sem impostos, o IVA vem dos artigos (Accounts Settings «add_taxes_from_item_tax_template»),
            # como faz o ERPNext ao gravar — sem isto o ecrã mostrava 0 % até gravar
            if hasattr(d, "set_taxes_and_charges") and not d.get("taxes"):
                d.set_taxes_and_charges()
            if doctype == "Quotation":   # propostas: características, transporte e montagem como ao gravar
                from orbit.propostas.regras import antes_de_validar
                antes_de_validar(d)
                d.set_missing_values(for_validate=True)
            if d.meta.has_field("orbit_motivo_isencao"):   # #3/#4: impostos e motivo seguem o modelo, como ao gravar
                from orbit.faturacao.emissao import motivo_do_modelo
                motivo_do_modelo(d)
            if hasattr(d, "calculate_taxes_and_totals"):
                d.calculate_taxes_and_totals()
    except frappe.ValidationError as e:
        return {"doc": None, "aviso": str(e)[:300]}
    finally:
        frappe.db.rollback()   # nada do que o ERPNext tenha tocado fica gravado
    out = d.as_dict()
    for t in _TABELAS:
        for i, r in enumerate(out.get(t) or []):
            if i < len(nomes.get(t, [])) and str(nomes[t][i] or "").startswith("novo-"):
                r["name"] = nomes[t][i]
    return {"doc": out}


@frappe.whitelist()
def criar_opcoes(doctype: str, name: str = None):
    _guarda()
    out = []
    for o in _opcoes(doctype):
        if not frappe.has_permission(o["doctype"], "create") or not frappe.db.exists("DocType", o["doctype"]):
            continue
        try:
            frappe.get_attr(o["metodo"])
        except Exception:  # noqa: BLE001 — método que esta versão do ERPNext não tem
            continue
        out.append({"doctype": o["doctype"], "rotulo": o["rotulo"], "chave": o["chave"]})
    if name and doctype in ("Sales Invoice", "Purchase Invoice"):
        # sem nada em dívida, «Pagamento» não faz sentido
        if not frappe.db.get_value(doctype, name, "outstanding_amount"):
            out = [o for o in out if o["chave"] != "pe"]
    return out


@frappe.whitelist(methods=["POST"])
def criar_de(doctype: str, name: str, destino: str):
    """O documento seguinte por gravar (ex.: encomenda → fatura), como o botão «Criar» do ERPNext."""
    _guarda()
    # destino pode ser a chave (lote 5: «devolucao», «pe») ou o doctype (compatível com o que já havia)
    op = next((o for o in _opcoes(doctype) if o["chave"] == destino), None) or next((o for o in _opcoes(doctype) if o["doctype"] == destino), None)
    if not op:
        frappe.throw(_("Não se cria {0} a partir de {1}.").format(_(destino), _(doctype)))
    origem = frappe.get_doc(doctype, name)
    origem.check_permission("read")
    if not frappe.has_permission(op["doctype"], "create"):
        frappe.throw(_("Sem permissão para criar {0}.").format(_(op["doctype"])), frappe.PermissionError)
    f = frappe.get_attr(op["metodo"])
    novo = f(doctype, name) if op["chave"] == "pe" else f(name)
    d = novo.as_dict() if hasattr(novo, "as_dict") else novo
    return {"doc": d, "doctype": op["doctype"]}



# ── U4: ecrãs Stock e Pessoas (21-11-2026) ─────────────────────────────────────────────────────────────
@frappe.whitelist()
def stock_artigo(item_code: str):
    """Um artigo: stock por armazém (próprio), últimos movimentos e, se houver, o stock dos fornecedores."""
    _guarda()
    _ler("Item")
    if not frappe.db.exists("Item", item_code):
        frappe.throw(_("Artigo desconhecido."), frappe.DoesNotExistError)
    art = frappe.get_doc("Item", item_code)
    art.check_permission("read")
    bins = frappe.get_list("Bin", filters={"item_code": item_code},
                           fields=["warehouse", "actual_qty", "reserved_qty", "ordered_qty", "projected_qty",
                                   "valuation_rate", "stock_value"], order_by="actual_qty desc") \
        if frappe.has_permission("Bin", "read") else []
    movs = frappe.get_list("Stock Ledger Entry", filters={"item_code": item_code, "is_cancelled": 0},
                           fields=["posting_date", "posting_time", "voucher_type", "voucher_no", "warehouse", "actual_qty",
                                   "qty_after_transaction", "valuation_rate"],
                           order_by="posting_date desc, posting_time desc, creation desc", limit_page_length=20) \
        if frappe.has_permission("Stock Ledger Entry", "read") else []
    ofertas = []
    if frappe.db.exists("DocType", "Oferta do Fornecedor") and frappe.has_permission("Oferta do Fornecedor", "read"):
        ofertas = frappe.get_list("Oferta do Fornecedor", filters={"item_code": item_code},
                                  fields=["supplier", "estado_stock", "quantidade", "quantidade_conhecida", "custo",
                                          "lida_em", "ausente_desde"])
    for m in movs:
        m["voucher_rotulo"] = _(m.voucher_type)
    # 23-11-2026: cada oferta mostrada no armazém virtual do fornecedor (não contabilizado — orbit/inventario/armazens.py)
    try:
        from orbit.inventario.armazens import nome_do_virtual
        for o in ofertas:
            o["armazem"] = nome_do_virtual(o.supplier) or f"{o.supplier} (fornecedor)"
    except Exception:  # noqa: BLE001
        pass
    return {"artigo": {"item_code": art.item_code, "item_name": art.item_name, "stock_uom": art.stock_uom,
                       "image": art.image, "is_stock_item": art.is_stock_item},
            "armazens": bins, "movimentos": movs, "ofertas": ofertas,
            "total": sum((b.actual_qty or 0) for b in bins), "valor": sum((b.stock_value or 0) for b in bins)}


@frappe.whitelist()
def stock_resumo():
    """Valor e quantidade por armazém (só os armazéns que a pessoa vê)."""
    _guarda()
    if not frappe.has_permission("Bin", "read"):
        return []
    acc = {}
    for b in frappe.get_list("Bin", fields=["warehouse", "actual_qty", "stock_value"], filters={"actual_qty": ["!=", 0]},
                             limit_page_length=20000):
        a = acc.setdefault(b.warehouse, {"warehouse": b.warehouse, "artigos": 0, "valor": 0.0})
        a["artigos"] += 1
        a["valor"] += b.stock_value or 0
    return sorted(acc.values(), key=lambda x: -x["valor"])


@frappe.whitelist()
def stock_armazem(warehouse: str, q: str = ""):
    """O inventário de um armazém: artigos com stock, quantidade, custo médio, valor e números de série (27-11-2026)."""
    _guarda()
    frappe.get_doc("Warehouse", warehouse).check_permission("read")
    filtros = {"warehouse": warehouse, "actual_qty": ["!=", 0]}
    bins = frappe.get_list("Bin", fields=["item_code", "actual_qty", "reserved_qty", "valuation_rate", "stock_value"],
                           filters=filtros, limit_page_length=20000)
    codigos = [b.item_code for b in bins]
    artigos = {i.name: i for i in frappe.get_all("Item", filters={"name": ["in", codigos or [""]]},
                                                   fields=["name", "item_name", "brand", "item_group", "stock_uom", "has_serial_no"])}
    series = {}
    if codigos:
        for s in frappe.get_all("Serial No", filters={"warehouse": warehouse, "item_code": ["in", codigos]},
                                fields=["item_code", "name"], limit_page_length=50000):
            series.setdefault(s.item_code, []).append(s.name)
    t = (q or "").strip().lower()
    out = []
    for b in bins:
        i = artigos.get(b.item_code) or frappe._dict()
        sn = sorted(series.get(b.item_code, []))
        if t and t not in (b.item_code + " " + (i.item_name or "") + " " + " ".join(sn)).lower():
            continue
        out.append({"item_code": b.item_code, "item_name": i.item_name, "marca": i.brand, "grupo": i.item_group,
                    "unidade": i.stock_uom, "qtd": b.actual_qty, "reservado": b.reserved_qty,
                    "custo": b.valuation_rate, "valor": b.stock_value, "series": sn})
    out.sort(key=lambda x: x["item_code"])
    return {"armazem": warehouse, "artigos": out, "total_qtd": sum(x["qtd"] for x in out),
            "total_valor": sum(x["valor"] or 0 for x in out)}


def _sem_sigla(armazem: str) -> str:
    """«Armazém Arnox - JFLDA» → «Armazém Arnox»: a sigla da empresa no fim do nome não ajuda quem conta."""
    siglas = frappe.cache().get_value("orbit_siglas_empresa", lambda: [c.abbr for c in frappe.get_all("Company", fields=["abbr"])])
    for s in siglas or []:
        if s and armazem.endswith(" - " + s):
            return armazem[: -len(s) - 3]
    return armazem


def _folha_dados(warehouse: str = "", com_zeros: int = 0, marca: str = "") -> dict:
    """Folha de contagem para conferir o inventário (22-12-2026, pedido do Vítor): uma linha por artigo e por
    armazém — Código, Designação, Quantidade, Armazém — e a coluna Contagem fica em branco para quem conta.
    Por marca do negócio (Item.brand; a JF conta a Arnox à parte). Sem armazém: todos os que a pessoa vê.
    Só artigos com stock, salvo com_zeros (os que já tiveram movimento)."""
    from orbit.inventario.series_falta import provisorio
    _guarda()
    if not frappe.has_permission("Bin", "read"):
        frappe.throw(_("Sem acesso ao stock."), frappe.PermissionError)
    filtros = {}
    if warehouse:
        frappe.get_doc("Warehouse", warehouse).check_permission("read")
        filtros["warehouse"] = warehouse
    if not int(com_zeros or 0):
        filtros["actual_qty"] = ["!=", 0]
    bins = frappe.get_list("Bin", fields=["item_code", "warehouse", "actual_qty"], filters=filtros,
                           limit_page_length=100000)
    codigos = list({b.item_code for b in bins})
    artigos = {}
    for lote in [codigos[i:i + 2000] for i in range(0, len(codigos), 2000)]:
        for it in frappe.get_all("Item", filters={"name": ["in", lote]},
                                 fields=["name", "item_name", "stock_uom", "disabled", "brand", "has_serial_no"]):
            artigos[it.name] = it
    marcas = sorted({it.brand for it in artigos.values() if it.brand})
    if marcas and not marca:
        frappe.throw(_("Escolha a marca."))
    # 22-12-2026: artigos com número de série — uma linha por número (o que está no armazém), para confirmar
    # peça a peça; o que o stock tiver a mais do que os números registados fica numa linha por quantidade.
    series: dict = {}
    com_serie = [c for c, it in artigos.items() if it.has_serial_no]
    for lote in [com_serie[i:i + 2000] for i in range(0, len(com_serie), 2000)]:
        for sn in frappe.get_all("Serial No", filters={"item_code": ["in", lote], "status": "Active",
                                                       "warehouse": ["is", "set"]},
                                 fields=["name", "item_code", "warehouse"], limit_page_length=100000):
            series.setdefault((sn.item_code, sn.warehouse), []).append(sn.name)
    linhas = []
    for b in bins:
        it = artigos.get(b.item_code)
        if not it or (it.disabled and not b.actual_qty) or (marca and (it.brand or "") != marca):
            continue
        unidade = it.stock_uom or ""
        if unidade.lower() in ("nos", "unit", "unidade", "unidades", "un", "uni"):
            unidade = "Un"   # «Nos» é o nome interno do ERPNext para unidades
        base = {"codigo": b.item_code, "designacao": it.item_name or b.item_code, "unidade": unidade,
                "armazem": b.warehouse, "armazem_nome": _sem_sigla(b.warehouse), "serie": ""}
        resto = b.actual_qty
        if it.has_serial_no:
            for sn in sorted(series.get((b.item_code, b.warehouse), [])):
                # 30-12-2026: «SEM-NS-…» é uma marca interna (series_falta.py) — nas folhas fica em branco, para escrever o número
                linhas.append({**base, "qtd": 1, **({"sem_numero": 1} if provisorio(sn) else {"serie": sn})})
                resto -= 1
            if resto > 0:   # stock sem número de série registado: conta-se por quantidade
                linhas.append({**base, "qtd": resto, "sem_serie": 1})
        else:
            linhas.append({**base, "qtd": resto})
    linhas.sort(key=lambda x: (x["codigo"], x["armazem"], x["serie"]))
    empresa = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
    return {"armazem": warehouse or "", "marca": marca or "", "empresa": empresa or "",
            "data": frappe.utils.now_datetime().strftime("%d-%m-%Y %H:%M"), "linhas": linhas}


@frappe.whitelist()
def folha_contagem_marcas():
    """As marcas que têm artigos em stock (a folha de contagem faz-se por marca)."""
    _guarda()
    if not frappe.has_permission("Bin", "read"):
        return []
    r = frappe.db.sql("""select distinct i.brand from `tabBin` b join `tabItem` i on i.name = b.item_code
                         where b.actual_qty != 0 and ifnull(i.brand, '') != '' order by i.brand""")
    return [x[0] for x in r]


@frappe.whitelist()
def folha_contagem(warehouse: str = "", com_zeros: int = 0, marca: str = ""):
    return _folha_dados(warehouse, com_zeros, marca)


@frappe.whitelist()
def folha_contagem_pdf(warehouse: str = "", com_zeros: int = 0, marca: str = ""):
    """A mesma folha em PDF A4 para a contagem física: cabeçalho repetido, páginas numeradas, assinaturas no fim."""
    from frappe.utils.pdf import get_pdf
    from html import escape as esc
    f = _folha_dados(warehouse, com_zeros, marca)
    num = lambda v: f"{(v or 0):,.2f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")  # noqa: E731
    qtd = lambda x: f'{num(x["qtd"])}{(" " + esc(x["unidade"])) if x["unidade"] else ""}'  # noqa: E731
    com_sn = [x for x in f["linhas"] if x["serie"] or x.get("sem_numero")]
    por_qtd = [x for x in f["linhas"] if not (x["serie"] or x.get("sem_numero"))]
    VAZIO = '<div style="border-bottom:1px solid #161a1d;height:11pt">&nbsp;</div>'   # por escrever à mão
    corpo_sn = "".join(
        f'<tr><td class="c">{esc(x["codigo"])}</td><td>{esc(x["designacao"])}</td><td class="sn">{esc(x["serie"]) or VAZIO}</td>'
        f'<td class="a">{esc(x["armazem_nome"])}</td><td class="caixa">&#9744;</td><td class="obs">&nbsp;</td></tr>' for x in com_sn)
    corpo_qtd = "".join(
        f'<tr><td class="c">{esc(x["codigo"])}</td><td>{esc(x["designacao"])}'
        f'{"<div class=nota>Sem número de série registado</div>" if x.get("sem_serie") else ""}</td>'
        f'<td class="n">{qtd(x)}</td><td class="a">{esc(x["armazem_nome"])}</td><td class="cont">&nbsp;</td></tr>' for x in por_qtd)
    blocos = ""
    if com_sn:
        blocos += (f'<h2>Artigos com número de série <span>({len(com_sn)} — confirme cada número; se faltar ou não for o mesmo, '
                   f'escreva o que encontrou)</span></h2><table class="fixa"><colgroup><col style="width:17mm"><col>'
                   f'<col style="width:44mm"><col style="width:27mm"><col style="width:10mm"><col style="width:25mm"></colgroup><thead><tr><th>Código</th><th>Designação</th>'
                   f'<th>N.º de série</th><th>Armazém</th><th class="caixa">OK</th><th>Observações</th></tr></thead>'
                   f'<tbody>{corpo_sn}</tbody></table>')
    if por_qtd:
        blocos += (f'<h2>Artigos por quantidade <span>({len(por_qtd)})</span></h2><table><thead><tr><th>Código</th>'
                   f'<th>Designação</th><th class="n">Qtd</th><th>Armazém</th><th>Contagem</th></tr></thead>'
                   f'<tbody>{corpo_qtd}</tbody></table>')
    titulo = "Folha de contagem" + (f" — {esc(f['marca'])}" if f["marca"] else "")
    onde = f"Armazém: {esc(f['armazem'])}" if f["armazem"] else "Todos os armazéns"
    html = f"""<!DOCTYPE html><html lang="pt-PT"><head><meta charset="utf-8"><style>
      body {{ font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 9.5pt; color: #161a1d; }}
      h1 {{ font-size: 15pt; margin: 0 0 2px; }} .sub {{ color: #555; margin-bottom: 10px; }}
      table {{ width: 100%; border-collapse: collapse; }} thead {{ display: table-header-group; }}
      tr {{ page-break-inside: avoid; }}
      th {{ text-align: left; font-size: 8pt; text-transform: uppercase; border-bottom: 1.5px solid #161a1d; padding: 5px 5px; }}
      td {{ padding: 8px 5px; border-bottom: 1px solid #d5d8dc; vertical-align: bottom; }}
      td.c, td.a, td.sn {{ white-space: nowrap; }} table.fixa {{ table-layout: fixed; }}
      table.fixa td.sn {{ white-space: normal; word-break: break-all; }} td.n, th.n {{ text-align: right; white-space: nowrap; }}
      td.cont {{ width: 17mm; border-bottom: 1px solid #161a1d; }}
      td.sn {{ font-family: 'DejaVu Sans Mono', monospace; font-size: 8.5pt; white-space: nowrap; }}
      td.caixa, th.caixa {{ width: 8mm; text-align: center; font-size: 13pt; }} th.caixa {{ font-size: 8pt; }}
      td.obs {{ border-bottom: 1px solid #161a1d; }}
      h2 {{ font-size: 11pt; margin: 12px 0 4px; page-break-after: avoid; }} h2 span {{ font-weight: normal; color: #555; font-size: 8.5pt; }}
      .nota {{ color: #b20009; font-size: 7.5pt; }}
      table.assina {{ margin-top: 16mm; }} table.assina td {{ border: 0; border-top: 1px solid #161a1d; color: #555; font-size: 8.5pt; padding-top: 4px; width: 30%; }}
      table.assina td.esp {{ border-top: 0; width: 5%; }}
    </style></head><body><h1>{titulo}</h1>
    <div class="sub">{esc(f['empresa'])} · {onde} · Stock a {esc(f['data'])} · {len(f['linhas'])} linhas{f" ({len(com_sn)} com número de série)" if com_sn else ""}</div>
    {blocos}
    <table class="assina"><tr><td>Contado por</td><td class="esp"></td><td>Conferido por</td><td class="esp"></td><td>Data</td></tr></table>
    </body></html>"""
    pdf = get_pdf(html, {"page-size": "A4", "margin-top": "12mm", "margin-bottom": "16mm", "margin-left": "11mm",
                         "margin-right": "11mm", "footer-right": "[page] / [topage]", "footer-font-size": "8",
                         "footer-font-name": "DejaVu Sans"})
    nome = "folha-contagem-" + frappe.scrub((f["marca"] or "") + "-" + (f["armazem"] or "todos-armazens")).replace("_", "-")
    frappe.local.response.filename = nome.strip("-") + ".pdf"
    frappe.local.response.filecontent = pdf
    frappe.local.response.type = "download"


@frappe.whitelist()
def inventario_pdf(warehouse: str = "", marca: str = "", com_valores: int = 1, com_zeros: int = 0):
    """Inventário para apresentar, depois da contagem registada (22-12-2026, pedido do Vítor): PDF com o logótipo
    e a cor da marca escolhida — Código, Designação, números de série, Quantidade, Armazém e, com valores, o custo
    médio e o valor ao custo, com o total. Lê o stock tal como está no Orbit (Bin), uma linha por artigo e armazém."""
    from frappe.utils.pdf import get_pdf
    from html import escape as esc
    from orbit.propostas.impressao import _imagem
    f = _folha_dados(warehouse, com_zeros, marca)
    valores = int(com_valores or 0) and frappe.has_permission("Stock Ledger Entry", "read")
    # juntar os números de série na linha do artigo × armazém
    grupos: dict = {}
    for x in f["linhas"]:
        g = grupos.setdefault((x["codigo"], x["armazem"]), {**x, "qtd": 0, "series": [], "falta": 0})
        g["qtd"] += x["qtd"] or 0
        if x["serie"]:
            g["series"].append(x["serie"])
        g["falta"] += 1 if x.get("sem_numero") else 0
    linhas = sorted(grupos.values(), key=lambda x: (x["codigo"], x["armazem"]))
    taxa = {}
    if valores and linhas:
        for b in frappe.get_all("Bin", filters={"item_code": ["in", list({x["codigo"] for x in linhas})]},
                                fields=["item_code", "warehouse", "valuation_rate", "stock_value"], limit_page_length=100000):
            taxa[(b.item_code, b.warehouse)] = (b.valuation_rate or 0, b.stock_value or 0)
    # 22-12-2026: o valor é o que o ERPNext guarda pelo método de custeio da empresa (FIFO na JF), nunca preço de venda.
    metodo = frappe.db.get_single_value("Stock Settings", "valuation_method") or "FIFO"
    metodo_txt = {"FIFO": "custo FIFO (primeiro a entrar, primeiro a sair)", "Moving Average": "custo médio ponderado",
                  "LIFO": "custo LIFO"}.get(metodo, metodo)
    m = frappe.get_cached_doc("Brand", marca) if marca and frappe.db.exists("Brand", marca) else None
    cor = (m.get("orbit_cor") if m else None) or "#22303d"
    logo = _imagem(m.image) if m and m.image else None
    empresa = f["empresa"]
    nif = (m.get("orbit_nif") if m else None) or (frappe.db.get_value("Company", empresa, "tax_id") if empresa else "") or ""
    num = lambda v: f"{(v or 0):,.2f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",")  # noqa: E731
    eur = lambda v: f"{(v or 0):,.2f}".replace(",", " ").replace(".", ",") + " €"  # noqa: E731
    total_qtd = total_valor = 0
    corpo = ""
    for x in linhas:
        unit, valor = taxa.get((x["codigo"], x["armazem"]), (0, 0)) if valores else (0, 0)
        if x["qtd"] and valor:
            unit = valor / x["qtd"]
        total_qtd += x["qtd"]; total_valor += valor
        nota = [", ".join(x["series"])] if x["series"] else []
        if x["falta"]:
            nota.append("sem n.º de série" if x["falta"] == 1 and not x["series"] else f'{x["falta"]} sem n.º de série')
        series = f'<div class="sn">{esc(" · ".join(nota))}</div>' if nota else ""
        corpo += (f'<tr><td class="c">{esc(x["codigo"])}</td><td>{esc(x["designacao"])}{series}</td>'
                  f'<td class="n">{num(x["qtd"])}{(" " + esc(x["unidade"])) if x["unidade"] else ""}</td>'
                  f'<td class="a">{esc(x["armazem_nome"])}</td>'
                  + (f'<td class="n">{eur(unit) if unit else "—"}</td><td class="n">{eur(valor) if unit else "—"}</td>' if valores else "")
                  + "</tr>")
    sem_custo = sum(1 for x in linhas if valores and not taxa.get((x["codigo"], x["armazem"]), (0, 0))[1])
    cab_val = '<th class="n">Custo unit.</th><th class="n">Valor</th>' if valores else ""
    rodape = (f'<tr class="tot"><td colspan="2">Total · {len(linhas)} artigos</td><td class="n">{num(total_qtd)}</td><td></td>'
              + (f'<td></td><td class="n">{eur(total_valor)}</td>' if valores else "") + "</tr>")
    onde = f"Armazém: {esc(_sem_sigla(f['armazem']))}" if f["armazem"] else "Todos os armazéns"
    cabeca = (f'<img class="logo" src="{esc(logo)}">' if logo else f'<div class="marca">{esc(marca or empresa)}</div>')
    html = f"""<!DOCTYPE html><html lang="pt-PT"><head><meta charset="utf-8"><style>
      body {{ font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 9pt; color: #161a1d; }}
      .topo {{ width: 100%; border-bottom: 3px solid {cor}; padding-bottom: 8px; margin-bottom: 12px; }}
      .topo td {{ vertical-align: bottom; border: 0; padding: 0; }}
      img.logo {{ max-height: 16mm; max-width: 70mm; }} .marca {{ font-size: 18pt; font-weight: bold; color: {cor}; }}
      h1 {{ font-size: 16pt; margin: 0; color: {cor}; text-align: right; }} .sub {{ color: #555; text-align: right; font-size: 8.5pt; }}
      table.l {{ width: 100%; border-collapse: collapse; }} thead {{ display: table-header-group; }} tr {{ page-break-inside: avoid; }}
      table.l th {{ text-align: left; font-size: 7.5pt; text-transform: uppercase; color: #fff; background: {cor}; padding: 5px; }}
      table.l td {{ padding: 6px 5px; border-bottom: 1px solid #d5d8dc; vertical-align: top; }}
      td.c, td.a {{ white-space: nowrap; }} td.n, th.n {{ text-align: right !important; white-space: nowrap; }}
      .sn {{ font-family: 'DejaVu Sans Mono', monospace; font-size: 7.5pt; color: #555; margin-top: 2px; word-break: break-all; }}
      tr.tot td {{ font-weight: bold; border-top: 2px solid {cor}; border-bottom: 0; }}
      .nota {{ color: #555; font-size: 8pt; margin-top: 8px; }}
      table.assina {{ margin-top: 18mm; width: 100%; }} table.assina td {{ border-top: 1px solid #161a1d; color: #555; font-size: 8.5pt; padding-top: 4px; width: 45%; }}
      table.assina td.esp {{ border-top: 0; width: 10%; }}
    </style></head><body>
    <table class="topo"><tr><td>{cabeca}</td><td><h1>Inventário</h1>
      <div class="sub">{esc(empresa)}{(" · NIF " + esc(nif)) if nif else ""}<br>{onde} · a {esc(f['data'])}</div></td></tr></table>
    <table class="l"><thead><tr><th>Código</th><th>Designação / n.º de série</th><th class="n">Qtd</th><th>Armazém</th>{cab_val}</tr></thead>
    <tbody>{corpo}{rodape}</tbody></table>
    {f'<div class="nota">{sem_custo} artigo(s) sem custo registado no Orbit («—»), fora do valor total.</div>' if sem_custo else ""}
    {f'<div class="nota">Valorização ao {metodo_txt}, sem IVA.</div>' if valores else ""}
    <table class="assina"><tr><td>Responsável pelo inventário</td><td class="esp"></td><td>Data e assinatura</td></tr></table>
    </body></html>"""
    pdf = get_pdf(html, {"page-size": "A4", "margin-top": "12mm", "margin-bottom": "16mm", "margin-left": "11mm",
                         "margin-right": "11mm", "footer-right": "[page] / [topage]", "footer-font-size": "8",
                         "footer-font-name": "DejaVu Sans"})
    nome = "inventario-" + frappe.scrub((marca or "") + "-" + frappe.utils.today()).replace("_", "-")
    frappe.local.response.filename = nome.strip("-") + ".pdf"
    frappe.local.response.filecontent = pdf
    frappe.local.response.type = "download"


# ── Ficheiro de inventário para a AT (22-12-2026, pedido do Vítor) ────────────────────────────────────────────────
# Portaria 2/2015 (alterada pela 126/2019): XML ou CSV entregue no e-Fatura › Inventários › Enviar ficheiro até 31-01.
# Não exige programa certificado (a AT ensina a fazê-lo numa folha de cálculo); a certificação é só da faturação.
# Esquemas oficiais lidos a 22-12: urn:StockFile:PT_2_01 (valorizado) e PT_1_02; uma linha por artigo, por NIF —
# soma de todos os armazéns da empresa; valor = valor total ao custo pelo método de custeio do stock (ClosingStockValue).

def _inv_at_linhas(empresa: str, data_fim: str) -> list:
    armazens = [w.name for w in frappe.get_all("Warehouse", filters={"company": empresa, "is_group": 0})]
    if not armazens:
        return []
    r = frappe.db.sql("""
        select item_code, sum(q) q, sum(v) v from (
          select item_code, warehouse, qty_after_transaction q, stock_value v,
                 row_number() over (partition by item_code, warehouse order by posting_datetime desc, creation desc) n
          from `tabStock Ledger Entry`
          where is_cancelled = 0 and posting_date <= %(d)s and warehouse in %(w)s) x
        where n = 1 group by item_code having sum(q) > 0 order by item_code""", {"d": data_fim, "w": armazens}, as_dict=True)
    codigos = [x.item_code for x in r]
    artigos, barras = {}, {}
    for lote in [codigos[i:i + 2000] for i in range(0, len(codigos), 2000)]:
        for it in frappe.get_all("Item", filters={"name": ["in", lote]}, fields=["name", "item_name", "stock_uom", "orbit_categoria_at"]
                                 if frappe.get_meta("Item").has_field("orbit_categoria_at") else ["name", "item_name", "stock_uom"]):
            artigos[it.name] = it
        for b in frappe.get_all("Item Barcode", filters={"parent": ["in", lote]}, fields=["parent", "barcode"], order_by="idx"):
            barras.setdefault(b.parent, b.barcode)
    saida = []
    for x in r:
        it = artigos.get(x.item_code) or frappe._dict()
        uom = it.stock_uom or "Un"
        if uom.lower() in ("nos", "unit", "unidade", "unidades", "un", "uni"):
            uom = "Un"
        saida.append({"cat": (it.get("orbit_categoria_at") or "M")[:1], "codigo": x.item_code[:60],
                      "descricao": (it.item_name or x.item_code)[:200], "barras": (barras.get(x.item_code) or x.item_code)[:60],
                      "qtd": round(x.q or 0, 3), "uom": uom[:20], "valor": round(max(x.v or 0, 0), 2)})
    return saida


@frappe.whitelist()
def inventario_at_empresas():
    _guarda()
    return [{"nome": c.name, "nif": c.tax_id or ""} for c in frappe.get_all("Company", fields=["name", "tax_id"], order_by="name")]


@frappe.whitelist()
def inventario_at(empresa: str, data_fim: str = "", formato: str = "xml", valorizado: int = 1):
    """O ficheiro de inventário a 31-12 (ou data_fim) para entregar à AT, em XML ou CSV, versão 2_01 (valorizado)
    ou 1_02 (só quantidades). Fica no Orbit: nada é enviado ao Moloni nem à AT."""
    import re
    from xml.sax.saxutils import escape as xesc
    _guarda()
    if not frappe.has_permission("Stock Ledger Entry", "read"):
        frappe.throw(_("Sem acesso ao stock."), frappe.PermissionError)
    frappe.get_doc("Company", empresa).check_permission("read")
    nif = re.sub(r"\D", "", frappe.db.get_value("Company", empresa, "tax_id") or "")[-9:]
    if len(nif) != 9:
        frappe.throw(_("A empresa não tem NIF na ficha (Definições › Empresas)."))
    data_fim = str(frappe.utils.getdate(data_fim or f"{frappe.utils.getdate().year - (1 if frappe.utils.getdate().month == 1 else 0)}-12-31"))
    v = "2_01" if int(valorizado or 0) else "1_02"
    if (formato or "").lower() in ("pdf", "xlsx"):   # 30-12-2026: o mesmo inventário para ler e imprimir
        from orbit.interface import inventario_mapa as IM
        frappe.local.response.filecontent = (IM.pdf if formato.lower() == "pdf" else IM.excel)(empresa, nif, data_fim, v == "2_01")
        frappe.local.response.filename = f"inventario-{nif}-{data_fim}{'-valorizado' if v == '2_01' else ''}.{formato.lower()}"
        frappe.local.response.type = "download"
        return
    linhas = _inv_at_linhas(empresa, data_fim)
    dec = lambda n, sep: (f"{n:.3f}".rstrip("0").rstrip(".") if n != int(n) else str(int(n))).replace(".", sep)  # noqa: E731
    val = lambda n, sep: f"{n:.2f}".replace(".", sep)  # noqa: E731
    if (formato or "xml").lower() == "csv":
        cab = ["ProductCategory", "ProductCode", "ProductDescription", "ProductNumberCode", "ClosingStockQuantity", "UnitOfMeasure"]
        if v == "2_01":
            cab.append("ClosingStockValue")
        def campo(t):
            t = str(t)
            return '"' + t.replace('"', '""') + '"' if (";" in t or '"' in t) else t
        out = [";".join(cab)]
        for x in linhas:
            c = [x["cat"], x["codigo"], x["descricao"], x["barras"], dec(x["qtd"], ","), x["uom"]]
            if v == "2_01":
                c.append(val(x["valor"], ","))
            out.append(";".join(campo(t) for t in c))
        conteudo = ("\r\n".join(out) + "\r\n").encode("cp1252", errors="replace")
        ext, tipo = "csv", "text/csv"
    else:
        corpo = []
        for x in linhas:
            corpo.append("    <ns:Stock>\r\n"
                         f"        <ns:ProductCategory>{x['cat']}</ns:ProductCategory>\r\n"
                         f"        <ns:ProductCode>{xesc(x['codigo'])}</ns:ProductCode>\r\n"
                         f"        <ns:ProductDescription>{xesc(x['descricao'])}</ns:ProductDescription>\r\n"
                         f"        <ns:ProductNumberCode>{xesc(x['barras'])}</ns:ProductNumberCode>\r\n"
                         f"        <ns:ClosingStockQuantity>{dec(x['qtd'], '.')}</ns:ClosingStockQuantity>\r\n"
                         f"        <ns:UnitOfMeasure>{xesc(x['uom'])}</ns:UnitOfMeasure>\r\n"
                         + (f"        <ns:ClosingStockValue>{val(x['valor'], '.')}</ns:ClosingStockValue>\r\n" if v == "2_01" else "")
                         + "    </ns:Stock>\r\n")
        xml = ('<?xml version="1.0" encoding="UTF-8"?>\r\n'
               f'<ns:StockFile xmlns:ns="urn:StockFile:PT_{v}">\r\n'
               "    <ns:StockHeader>\r\n"
               f"        <ns:FileVersion>{v}</ns:FileVersion>\r\n"
               f"        <ns:TaxRegistrationNumber>{nif}</ns:TaxRegistrationNumber>\r\n"
               f"        <ns:FiscalYear>{data_fim[:4]}</ns:FiscalYear>\r\n"
               f"        <ns:EndDate>{data_fim}</ns:EndDate>\r\n"
               f"        <ns:NoStock>{'false' if linhas else 'true'}</ns:NoStock>\r\n"
               "    </ns:StockHeader>\r\n" + "".join(corpo) + "</ns:StockFile>\r\n")
        conteudo = xml.encode("utf-8")
        ext, tipo = "xml", "application/xml"
    frappe.local.response.filename = f"inventario-AT-{nif}-{data_fim}-{v}.{ext}"
    frappe.local.response.filecontent = conteudo
    frappe.local.response.type = "download"


@frappe.whitelist()
def pessoas():
    """Diretório, quem está ausente hoje e o saldo de férias de quem está a ver."""
    _guarda()
    if not frappe.db.exists("DocType", "Employee") or not frappe.has_permission("Employee", "read"):
        return {"sem_rh": True}
    hoje = frappe.utils.today()
    equipa = frappe.get_list("Employee", filters={"status": "Active"},
                             fields=["name", "employee_name", "designation", "department", "image", "company_email",
                                     "cell_number", "user_id"], order_by="employee_name asc", limit_page_length=500)
    ausentes = []
    if frappe.db.exists("DocType", "Leave Application") and frappe.has_permission("Leave Application", "read"):
        ausentes = frappe.get_list("Leave Application",
                                   filters={"status": "Approved", "docstatus": 1, "from_date": ["<=", hoje], "to_date": [">=", hoje]},
                                   fields=["employee", "employee_name", "leave_type", "from_date", "to_date"])
    eu = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name")
    saldo = []
    if eu:
        try:
            from hrms.hr.doctype.leave_application.leave_application import get_leave_details
            det = get_leave_details(eu, hoje) or {}
            for tipo, v in (det.get("leave_allocation") or {}).items():
                saldo.append({"tipo": _(tipo), "atribuidos": v.get("total_leaves"), "gozados": v.get("leaves_taken"),
                              "pendentes": v.get("leaves_pending_approval"), "restam": v.get("remaining_leaves")})
        except Exception:  # noqa: BLE001 — sem atribuições ou sem acesso: fica sem saldo
            saldo = []
    for p in equipa:
        p["designacao"] = _(p.designation) if p.designation else ""
    for a in ausentes:
        a["tipo"] = _(a.leave_type)
    return {"equipa": equipa, "ausentes_hoje": ausentes, "eu": eu, "saldo": saldo}


# ── U5: relatórios e cartões de número (21-11-2026) ────────────────────────────────────────────────────
# O motor é o do ERPNext (frappe.desk.query_report.run); a interface desenha filtros, resumo, gráfico e tabela.
MAX_LINHAS_RELATORIO = 3000


def _relatorio_permitido(nome: str):
    if not frappe.db.exists("Report", nome):
        frappe.throw(_("Relatório desconhecido."), frappe.DoesNotExistError)
    r = frappe.get_doc("Report", nome)
    if not r.is_permitted():
        frappe.throw(_("Sem acesso a este relatório."), frappe.PermissionError)
    return r


@frappe.whitelist()
def relatorio_meta(nome: str):
    """O script do relatório (os filtros estão nele, como no ERPNext), o ficheiro partilhado das demonstrações
    financeiras quando é preciso, e os valores por omissão da pessoa (empresa, ano fiscal, moeda)."""
    _guarda()
    r = _relatorio_permitido(nome)
    if r.report_type == "Report Builder":
        return {"tipo": "builder", "doctype": r.ref_doctype, "rotulo": _marca(_(r.name))}
    from frappe.desk.query_report import get_script
    sc = get_script(nome) or {}
    script = sc.get("script") or ""
    partilhado = ""
    if "erpnext.financial_statements" in script:
        try:
            with open(frappe.get_app_path("erpnext", "public", "js", "financial_statements.js")) as f:
                partilhado = f.read()
        except OSError:
            partilhado = ""
    empresa = frappe.defaults.get_user_default("Company") or frappe.defaults.get_global_default("company") \
        or frappe.db.get_value("Company", {}, "name")
    ano, ano_ini, ano_fim = None, None, None
    try:
        from erpnext.accounts.utils import get_fiscal_year
        fy = get_fiscal_year(frappe.utils.today(), company=empresa)
        ano, ano_ini, ano_fim = fy[0], str(fy[1]), str(fy[2])
    except Exception:  # noqa: BLE001 — sem ano fiscal configurado: fica vazio
        ano = None
    import re as _re
    textos = set(_re.findall(r'__\(\s*["\']([^"\']{1,120})["\']', script + partilhado))
    for bloco in _re.findall(r'options:\s*\[([^\]]{0,600})\]', script + partilhado):   # escolhas sem __()
        textos.update(_re.findall(r'["\']([^"\']{1,60})["\']', bloco))
    return {"tipo": r.report_type, "rotulo": _marca(_(r.name)), "script": script, "partilhado": partilhado,
            "traducoes": {t: _(t) for t in textos},
            "omissao": {"company": empresa, "fiscal_year": ano, "ano_inicio": ano_ini, "ano_fim": ano_fim,
                        "currency": frappe.db.get_value("Company", empresa, "default_currency") if empresa else "EUR",
                        "today": frappe.utils.today()}}


def _colunas(cols: list) -> list:
    out = []
    for c in cols or []:
        if isinstance(c, str):   # forma antiga «Rótulo:Tipo/Opções:Largura»
            partes = c.split(":")
            tipo, opcoes = (partes[1].split("/") + [None])[:2] if len(partes) > 1 else ("Data", None)
            c = {"label": partes[0], "fieldtype": tipo or "Data", "options": opcoes, "fieldname": frappe.scrub(partes[0])}
        out.append({"fieldname": c.get("fieldname") or frappe.scrub(c.get("label") or ""), "label": _(c.get("label") or ""),
                    "fieldtype": c.get("fieldtype") or "Data", "options": c.get("options"), "width": c.get("width")})
    return out


@frappe.whitelist(methods=["POST"])
def relatorio(nome: str, filtros: str = None):
    _guarda()
    _relatorio_permitido(nome)
    from frappe.desk.query_report import run
    f = json.loads(filtros) if isinstance(filtros, str) and filtros else (filtros or {})
    r = run(report_name=nome, filters=f, ignore_prepared_report=True, are_default_filters=False) or {}
    cols = _colunas(r.get("columns"))
    linhas = []
    for row in (r.get("result") or [])[:MAX_LINHAS_RELATORIO]:
        if isinstance(row, (list, tuple)):
            row = {cols[i]["fieldname"]: v for i, v in enumerate(row) if i < len(cols)}
        linhas.append(row)
    resumo = [{"rotulo": _(s.get("label") or ""), "valor": s.get("value"), "tipo": s.get("datatype"),
               "cor": s.get("indicator")} for s in (r.get("report_summary") or []) if isinstance(s, dict)]
    return {"colunas": cols, "linhas": linhas, "cortado": len(r.get("result") or []) > MAX_LINHAS_RELATORIO,
            "grafico": r.get("chart"), "resumo": resumo, "mensagem": r.get("message"),
            "total": bool(r.get("add_total_row"))}


@frappe.whitelist()
def numeros(barra: str):
    """Os cartões de número do painel do módulo (os mesmos da secretária do ERPNext), já calculados."""
    _guarda()
    if not frappe.db.exists("Workspace", barra):
        return []
    from frappe.desk.doctype.number_card.number_card import get_result
    out = []
    for nc in frappe.get_doc("Workspace", barra).number_cards or []:
        nome = nc.number_card_name
        if not nome or not frappe.db.exists("Number Card", nome):
            continue
        card = frappe.get_doc("Number Card", nome)
        try:
            if card.type == "Document Type":
                if not frappe.has_permission(card.document_type, "read"):
                    continue
                valor = get_result(card.as_dict(), card.filters_json or "[]")
                tipo = "Currency" if card.function in ("Sum", "Average") and card.aggregate_function_based_on else "Int"
            elif card.type == "Custom" and card.method:
                res = frappe.get_attr(card.method)(json.loads(card.filters_json or "{}")) or {}
                valor, tipo = res.get("value"), res.get("fieldtype") or "Int"
            else:
                continue
        except Exception:  # noqa: BLE001 — um cartão com problema não estraga o painel
            continue
        out.append({"rotulo": _(nc.label or card.label or nome), "valor": valor, "tipo": tipo, "cor": card.color})
    return out[:8]
