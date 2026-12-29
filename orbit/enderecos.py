"""Os endereços do Orbit num só sítio (29-12-2026, pedido do Vítor: «cliquei num ticket no Orbit Mail e abriu o Helpdesk
antigo»; inventário em docs/INVENTARIO-LINKS-ORBIT-UI-ANTIGA.md do stratechna-work).

- `para(doctype, nome)` constrói o endereço de uma ficha ou lista. Todo o código da app que mostra, envia ou devolve uma
  ligação a um registo usa esta função — nunca se escreve `/crm/…`, `/helpdesk/…` nem `/app/…` à mão.
- `traduzir(caminho, args)` diz que ecrã da interface nova corresponde a um endereço antigo (None = não mexer).
- `reencaminhar()` (hook `before_request`) leva quem abre um endereço antigo — emails já enviados, avisos, favoritos e os
  endereços que o próprio Frappe, o CRM e o Helpdesk escrevem — ao ecrã novo.

Só nos Orbit com `orbit_interface_nova`: nos outros `para()` devolve o endereço antigo e nada se reencaminha.
Saída propositada para o ecrã original: `?classico=1`. Molduras (o ecrã antigo dentro do /orbit) também não se tocam.
Ficam no ecrã original, porque é o certo: a área de cliente do Helpdesk (`my-tickets`, `kb-public`), a página inicial
(`/desk`), a configuração do sistema, os espaços de trabalho, a impressão e quem não é utilizador interno.
"""
from __future__ import annotations

from urllib.parse import quote, unquote, urlencode

import frappe

# doctype → (app do /orbit, ecrã da ficha, ecrã da lista)
ECRAS = {
    "CRM Lead": ("crm", "lead", "leads"),
    "CRM Deal": ("crm", "negocio", "negocios"),
    "Contact": ("crm", "contacto", "contactos"),
    "CRM Organization": ("crm", "empresa", "empresas"),
    "HD Ticket": ("desk", "ticket", "tickets"),
    "Project": ("projetos", "projeto", "projetos"),
    "Timesheet": ("projetos", None, "tempo"),
    "CRM Task": ("crm", None, "tarefas"),
    "ToDo": ("crm", None, "tarefas"),
    "Event": ("crm", None, "calendario"),
    "HD Article": ("desk", None, "desk-kb"),
    "Fatura do Docs": ("operacoes", "compras", "compras"),
    "Encomenda da Loja": ("operacoes", "encomendas", "encomendas"),
    "Campanha de Marketing": ("marketing", None, None),
}
# módulo do Frappe → app do /orbit onde a ficha genérica abre (com o menu certo ao lado)
APP_DO_MODULO = {
    "FCRM": "crm", "Contacts": "crm", "Helpdesk": "desk", "Projects": "projetos", "HR": "rh", "Payroll": "rh",
    "Accounts": "gestao", "Marketing": "marketing", "Compras": "operacoes", "Inventario": "operacoes",
    "Selling": "operacoes", "Buying": "operacoes", "Stock": "operacoes", "Assets": "operacoes", "Setup": "operacoes",
    "Manufacturing": "operacoes", "Subcontracting": "operacoes", "Quality Management": "operacoes",
    "Maintenance": "operacoes", "Support": "operacoes", "CRM": "operacoes", "Orbit": "operacoes",
}
_CRM = {"leads": "CRM Lead", "deals": "CRM Deal", "contacts": "Contact", "organizations": "CRM Organization"}
_CRM_ANTIGO = {v: k for k, v in _CRM.items()}
_CRM_LISTAS = {"tasks": "CRM Task", "notes": "FCRM Note", "call-logs": "CRM Call Log",
               "data-import": "Contact", "data-imports": "Contact"}


def ligada() -> bool:
    from orbit.interface.api import ligada as _l
    return _l()


def base() -> str:
    """O endereço público do Orbit, sempre em https (atrás do proxy o get_url() pode vir em http)."""
    u = frappe.utils.get_url().rstrip("/")
    return "https://" + u[7:] if u.startswith("http://") and "localhost" not in u and "127.0.0.1" not in u else u


def _ecra(app: str | None, *partes, args: dict | None = None) -> str:
    rota = "/".join(quote(str(p), safe="") for p in partes)
    return "/orbit" + (f"?app={app}" if app else "") + "#/" + rota + ("?" + urlencode(args, quote_via=quote) if args else "")


def _app(doctype: str) -> str | None:
    if doctype in ECRAS:
        return ECRAS[doctype][0]
    return APP_DO_MODULO.get(frappe.db.get_value("DocType", doctype, "module", cache=True) or "")


def _antigo(doctype: str, nome: str | None) -> str:
    n = "/" + quote(str(nome), safe="") if nome else ""
    if doctype in _CRM_ANTIGO:
        return f"/crm/{_CRM_ANTIGO[doctype]}{n}"
    if doctype == "HD Ticket":
        return f"/helpdesk/tickets{n}"
    return f"/app/{doctype.lower().replace(' ', '-')}{n}"


def para(doctype: str | None, nome: str | None = None, absoluto: bool = False) -> str:
    """Endereço da ficha (`nome`) ou da lista de um tipo de registo, no ecrã que este Orbit usa."""
    b = base() if absoluto else ""
    if not doctype:
        return b + ("/orbit" if ligada() else "/app")
    if not ligada():
        return b + _antigo(doctype, nome)
    if doctype == "Communication":   # um email não tem ecrã próprio: abre o registo a que pertence
        ref = frappe.db.get_value("Communication", nome, ["reference_doctype", "reference_name"], as_dict=True) if nome else None
        if ref and ref.reference_doctype in ("HD Ticket", *_CRM_ANTIGO) and ref.reference_name:
            return para(ref.reference_doctype, ref.reference_name, absoluto)
        return b + _ecra("crm", "caixa")
    app, ficha, lista = ECRAS.get(doctype) or (_app(doctype), None, None)
    if nome:
        return b + (_ecra(app, ficha, nome) if ficha else _ecra(app, "erp", doctype, nome))
    return b + (_ecra(app, lista) if lista else _ecra(app, "erp", doctype))


def novo_ticket(absoluto: bool = False) -> str:
    """Formulário de ticket novo. Quem chama pode juntar `?subject=…&raised_by=…` (o Orbit Mail fá-lo)."""
    return (base() if absoluto else "") + ("/orbit?app=desk#/tickets/novo" if ligada() else "/desk/hd-ticket/new")


# ── Endereços antigos → ecrã novo ────────────────────────────────────────────────────────────────────────────────

def _do_crm(p: list) -> str:
    if not p:
        return _ecra("crm", "inicio")
    if p[0] in _CRM:
        # /crm/deals/view/list é a lista, não um negócio chamado «view»
        return para(_CRM[p[0]], "/".join(p[1:]) if len(p) > 1 and p[1] != "view" else None)
    if p[0] in _CRM_LISTAS:
        return para(_CRM_LISTAS[p[0]])
    return _ecra("crm", "crm-painel" if p[0] == "dashboard" else "inicio")


def _do_helpdesk(p: list, args: dict) -> str | None:
    if not p or p[0] in ("home", "agents", "teams", "notifications", "search"):
        return para("HD Ticket")
    resto = "/".join(p[1:]) or None
    if p[0] == "tickets":
        if resto and p[1] == "new":
            return _ecra("desk", "tickets", "novo", args=_so(args, "subject", "raised_by"))
        return para("HD Ticket", resto if resto and p[1] != "view" else None)
    if p[0] == "customers":
        return para("HD Customer", resto)
    if p[0] == "contacts":
        return para("Contact", resto)
    if p[0] == "kb" and len(p) == 3 and p[1] == "articles":
        return para("HD Article", p[2])
    if p[0] in ("kb", "articles"):
        return para("HD Article")
    if p[0] == "dashboard":
        return _ecra("desk", "desk-painel")
    if p[0] == "call-logs":
        return para("CRM Call Log")
    return None   # my-tickets, kb-public (área de cliente) e o que não se conhece


def _so(args: dict | None, *chaves) -> dict:
    return {c: args[c] for c in chaves if (args or {}).get(c)}


def _tipos() -> dict:
    """{endereço da secretária: doctype} dos documentos com que se trabalha (sem tabelas, definições nem sistema)."""
    c = frappe.cache.get_value("orbit_enderecos_tipos", expires=True)
    if not c:
        linhas = frappe.get_all("DocType", filters={"istable": 0, "issingle": 0, "module": ["in", list(APP_DO_MODULO)]},
                                pluck="name")
        c = {n.lower().replace(" ", "-"): n for n in [*linhas, "ToDo", "Event"]}
        frappe.cache.set_value("orbit_enderecos_tipos", c, expires_in_sec=3600)
    return c


def _da_secretaria(p: list, args: dict) -> str | None:
    if not p:
        return None   # /desk e /app = a página inicial do Orbit
    if p[0] == "query-report" and len(p) == 2:
        tipo = frappe.db.get_value("Report", p[1], "ref_doctype")
        return _ecra(_app(tipo), "erp-rel", p[1]) if tipo else None
    dt = _tipos().get(p[0].lower())
    if not dt:
        return None
    if len(p) == 1 or (len(p) == 3 and p[1] == "view" and p[2] == "list"):
        return "/orbit?app=marketing" if dt == "Campanha de Marketing" else para(dt)
    if p[1] == "view":
        return None   # quadros, árvores e relatórios montados na secretária
    if len(p) == 2 and (p[1] == "new" or p[1].startswith("new-" + p[0].lower() + "-")):
        if dt == "HD Ticket":
            return _ecra("desk", "tickets", "novo", args=_so(args, "subject", "raised_by"))
        if dt == "ToDo":
            return _ecra("crm", "tarefas", "novo", args=_so(args, "titulo", "description"))
        if dt == "Event":
            return _ecra("crm", "calendario", "nova")
        return None if args else _ecra(_app(dt), "erp", dt, "novo")   # com campos preenchidos no endereço, fica lá
    return para(dt, "/".join(p[1:]))


def traduzir(caminho: str, args: dict | None = None) -> str | None:
    """O endereço novo que corresponde a um antigo (só o caminho), ou None quando o antigo é para ficar."""
    p = [unquote(x) for x in (caminho or "").split("/") if x]
    if not p:
        return None
    if p[0] == "crm":
        return _do_crm(p[1:])
    if p[0] == "helpdesk":
        return _do_helpdesk(p[1:], args or {})
    if p[0] in ("app", "desk"):
        return _da_secretaria(p[1:], args or {})
    return None


def _interno(caminho: str) -> bool:
    if frappe.db.get_value("User", frappe.session.user, "user_type", cache=True) != "System User":
        return False
    if caminho.startswith("/helpdesk"):   # sem lugar no Desk, o Helpdesk mostra à pessoa os pedidos dela
        from helpdesk.utils import is_agent
        return is_agent()
    return True


def reencaminhar():
    """Hook `before_request`. Um erro aqui nunca impede a página de abrir."""
    r = getattr(frappe.local, "request", None)
    if not r or r.method not in ("GET", "HEAD") or r.path.split("/", 2)[1:2] not in (["crm"], ["helpdesk"], ["app"], ["desk"]):
        return
    destino = None
    try:
        if not ligada() or r.args.get("classico") or r.headers.get("Sec-Fetch-Dest") in ("iframe", "frame", "embed", "object"):
            return
        destino = traduzir(r.path, r.args.to_dict())
        if destino and frappe.session.user == "Guest":
            # depois de entrar volta ao mesmo endereço, e só então se decide (o cliente do Helpdesk fica na área dele)
            destino = "/login?redirect-to=" + quote(r.full_path.rstrip("?"), safe="/")
        elif destino and not _interno(r.path):
            destino = None
    except Exception:  # noqa: BLE001
        frappe.log_error(title="Orbit: reencaminhar endereço antigo")
        return
    if destino:
        from werkzeug.exceptions import HTTPException
        from werkzeug.wrappers import Response
        raise HTTPException(response=Response("", status=302, headers={"Location": destino, "Cache-Control": "no-store"}))


def aviso_antes(doc, method=None):
    """«Notification Log» before_insert, depois do CRM e do Helpdesk: a ligação do aviso (e do email dele) já nova."""
    try:
        if not ligada() or frappe.db.get_value("User", doc.for_user, "user_type", cache=True) != "System User":
            return
        if doc.link:
            from urllib.parse import parse_qsl, urlsplit
            u = urlsplit(doc.link)
            if u.netloc and u.netloc != urlsplit(base()).netloc:
                return
            novo = traduzir(u.path, dict(parse_qsl(u.query)))
            if novo:
                doc.link = base() + novo
        elif doc.document_type and doc.document_name:
            novo = traduzir(_antigo(doc.document_type, doc.document_name)) or \
                (para(doc.document_type, doc.document_name) if doc.document_type == "Communication" else None)
            if novo:
                doc.link = base() + novo
    except Exception:  # noqa: BLE001
        frappe.log_error(title="Orbit: ligação do aviso")
