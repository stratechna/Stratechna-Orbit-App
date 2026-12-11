"""Contactos do CRM nos Contactos do iPhone (docs/PLANO-CHAMADAS-CRM.md §10, 11-12-2026).

Pedido do Vítor: «colocar nos contactos o contacto via Orbit, assim quando ligarmos ligamos como se estivéssemos
no Orbit». A Apple não deixa nenhuma app apanhar uma chamada feita pela app Telefone, por isso cada contacto leva,
além dos telefones, uma ligação **«Ligar pelo Orbit»** (`/orbit#/<ficha>/<nome>/ligar`) que abre a ficha, regista a
chamada e marca o número. Com os contactos no iPhone, as chamadas recebidas mostram também o nome do cliente.

Por escolha de cada pessoa (`orbit_contactos_iphone` nas predefinições do utilizador), desligado por omissão. O
SOGo só mostra ao iPhone o livro pessoal, por isso os cartões entram no livro pessoal da pessoa, com UID
`orbit-crm-…` e a categoria «Orbit CRM»: o guião `crm-contactos-iphone.py` do Apps02 (de 30 em 30 min) escreve,
actualiza e apaga só esses cartões, pela conta de serviço do SOGo, e tira-os todos quando a pessoa desliga.
"""

import hashlib
import re
from urllib.parse import quote

import frappe
from frappe.utils import cint, cstr

CHAVE = "orbit_contactos_iphone"
_ECRA = {"Contact": "contacto", "CRM Lead": "lead"}


@frappe.whitelist()
def estado():
    return {"ligado": bool(cint(frappe.defaults.get_user_default(CHAVE))),
            "contactos": len(_fichas(contar=True))}


@frappe.whitelist(methods=["POST"])
def ligar(valor):
    if frappe.session.user == "Guest":
        frappe.throw("Entre no Orbit primeiro.", frappe.PermissionError)
    frappe.defaults.set_user_default(CHAVE, "1" if cint(valor) else "0")
    return estado()


def _esc(v):
    return cstr(v).replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;").strip()


def _num(n):
    n = cstr(n).strip()
    return n if len(re.sub(r"\D", "", n)) >= 6 else ""


def _fichas(contar=False):
    """Contactos com telefone e leads por converter com telefone."""
    out = []
    tels = {}
    for t in frappe.get_all("Contact Phone", filters={"parenttype": "Contact"},
                            fields=["parent", "phone", "is_primary_mobile_no"], limit_page_length=0):
        if _num(t.phone):
            tels.setdefault(t.parent, []).append(("CELL" if cint(t.is_primary_mobile_no) else "WORK", _num(t.phone)))
    if contar:
        return list(tels)
    emails = {}
    for e in frappe.get_all("Contact Email", filters={"parenttype": "Contact"}, fields=["parent", "email_id"],
                            limit_page_length=0):
        emails.setdefault(e.parent, []).append(e.email_id)
    for c in frappe.get_all("Contact", filters={"name": ["in", list(tels)]} if tels else {"name": "-"},
                            fields=["name", "first_name", "last_name", "full_name", "company_name", "designation"],
                            limit_page_length=0):
        out.append({"dt": "Contact", "name": c.name, "nome": c.full_name or c.name, "primeiro": c.first_name,
                    "apelido": c.last_name, "empresa": c.company_name, "cargo": c.designation,
                    "tels": tels.get(c.name, []), "emails": emails.get(c.name, [])})
    vistos = {n for f in out for _, n in f["tels"]}
    for l in frappe.get_all("CRM Lead", filters={"converted": 0},
                            fields=["name", "first_name", "last_name", "lead_name", "organization", "job_title",
                                    "mobile_no", "phone", "email"], limit_page_length=0):
        t = [(k, _num(v)) for k, v in (("CELL", l.mobile_no), ("WORK", l.phone)) if _num(v) and _num(v) not in vistos]
        if not t:
            continue
        out.append({"dt": "CRM Lead", "name": l.name, "nome": l.lead_name or l.organization or l.name,
                    "primeiro": l.first_name, "apelido": l.last_name, "empresa": l.organization, "cargo": l.job_title,
                    "tels": t, "emails": [l.email] if l.email else []})
    return out


def _vcard(f, host, prefixo):
    uid = f"orbit-crm-{prefixo}-{'c' if f['dt'] == 'Contact' else 'l'}-{re.sub(r'[^A-Za-z0-9-]', '-', f['name'])}"
    linhas = ["BEGIN:VCARD", "VERSION:3.0", f"UID:{uid}", f"FN:{_esc(f['nome'])}",
              f"N:{_esc(f.get('apelido'))};{_esc(f.get('primeiro') or (f['nome'] if not f.get('apelido') else ''))};;;"]
    if f.get("empresa"):
        linhas.append(f"ORG:{_esc(f['empresa'])}")
    if f.get("cargo"):
        linhas.append(f"TITLE:{_esc(f['cargo'])}")
    for tipo, n in f["tels"]:
        linhas.append(f"TEL;TYPE={tipo},VOICE:{n}")
    for e in f["emails"]:
        linhas.append(f"EMAIL;TYPE=INTERNET:{_esc(e)}")
    url = f"https://{host}/orbit#/{_ECRA[f['dt']]}/{quote(f['name'])}/ligar"
    linhas += [f"item1.URL:{url}", "item1.X-ABLabel:Ligar pelo Orbit",
               f"item2.URL:https://{host}/orbit#/{_ECRA[f['dt']]}/{quote(f['name'])}", "item2.X-ABLabel:Ficha no Orbit",
               "CATEGORIES:Orbit CRM",
               "NOTE:Contacto do Orbit CRM. Para a chamada ficar registada no Orbit\\, toque em «Ligar pelo Orbit». "
               "As alterações feitas aqui são substituídas pelas do Orbit.",
               "END:VCARD"]
    return uid, "\r\n".join(linhas) + "\r\n"


def _nome_curto():
    """O endereço por onde as pessoas entram, quando o site tem outro nome (a casa: orbit.stratechna.com é uma
    ligação simbólica para stratechna.orbit.stratechna.com) — a sessão é por endereço."""
    import os
    base = os.path.abspath(os.path.join(frappe.get_site_path(), ".."))
    for d in os.listdir(base):
        p = os.path.join(base, d)
        if os.path.islink(p) and os.path.basename(os.path.realpath(p)) == frappe.local.site:
            return d
    return None


def exportar():
    """Para o guião do Apps02 (`bench --site <s> execute orbit.contactos_iphone.exportar`): as pessoas que ligaram a
    opção, as que a desligaram e os cartões do CRM."""
    host = (frappe.conf.get("host_name") or _nome_curto() or frappe.local.site)
    host = host.replace("https://", "").replace("http://", "").strip("/")
    prefixo = hashlib.sha1(frappe.local.site.encode()).hexdigest()[:6]
    ligados, desligados = [], []
    for u in frappe.get_all("User", filters={"enabled": 1, "user_type": "System User", "name": ["not in", ("Administrator", "Guest")]},
                            pluck="name"):
        v = frappe.db.get_value("DefaultValue", {"parent": u, "defkey": CHAVE}, "defvalue")
        if v is None:
            continue
        (ligados if cint(v) else desligados).append(u.lower())
    cartoes = {}
    if ligados:
        for f in _fichas():
            uid, vc = _vcard(f, host, prefixo)
            cartoes[uid] = vc
    return {"site": frappe.local.site, "prefixo": prefixo, "ligados": ligados, "desligados": desligados,
            "cartoes": cartoes}
