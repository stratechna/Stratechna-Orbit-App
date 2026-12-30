# Notas do Desk e Wiki dos clientes — 30-12-2026, pedido do Vítor
#
# As duas bases de conhecimento têm públicos diferentes:
#   · «Notas do Desk» (HD Article, a antiga «Base de conhecimento» do Helpdesk): notas técnicas só para a equipa.
#   · Wiki do Orbit: o que o cliente vê (centro de ajuda do site da marca, widget). Do ticket partilha-se uma página dele.
#
# O Helpdesk abre a qualquer visitante um HD Article «Published» (`get_article` é allow_guest e não vê permissões).
# Por isso uma nota nunca fica publicada (`nunca_publicar`), e quem não é da equipa do Desk também não a lê pelas
# listas nem pela API (`condicao_nota`, `pode_nota`).
import re
from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import cstr

from orbit.interface.api import _guarda

ETIQUETA_FORA = "interno"     # a mesma regra do exportador do Wiki (centro de ajuda e widget)
FORA = ("bem-vindo",)         # guias do próprio Wiki, escritos para a equipa


# ── Notas do Desk: só a equipa ───────────────────────────────────────────────────────────────────────
def _da_equipa(user=None) -> bool:
    from helpdesk.utils import is_agent
    return bool(is_agent(user or frappe.session.user))


def nunca_publicar(doc, method=None):
    if doc.status == "Published":
        doc.status = "Draft"


def condicao_nota(user=None):
    return "" if _da_equipa(user) else "1=0"


def pode_nota(doc, ptype=None, user=None, **k):
    return None if _da_equipa(user) else False


# ── Wiki dos clientes ────────────────────────────────────────────────────────────────────────────────
def _norm(x) -> str:
    return re.sub(r"[^a-z0-9]", "", cstr(x).lower())


def _marca_do_espaco(rota: str) -> str:
    espaco = _norm(rota.split("/")[0])
    return next((m for m in frappe.get_all("Brand", pluck="name", limit=0) if _norm(m) == espaco), "")


def _publica(p) -> bool:
    etiquetas = [t.strip().lower() for t in cstr(p.get("_user_tags")).split(",")]
    return bool(p.published and p.allow_guest and p.route and ETIQUETA_FORA not in etiquetas
                and p.route.strip("/").split("/")[-1] not in FORA)


def _titulo(t: str) -> str:
    return re.sub(r"^[^\w«\"(¿¡]+", "", cstr(t)).strip() or cstr(t)


@frappe.whitelist()
def wiki(q: str = "", ticket: str = ""):
    """As páginas do Wiki que os clientes podem ver; com `ticket`, as da marca dele primeiro."""
    _guarda()
    if not frappe.db.exists("DocType", "Wiki Page"):
        return {"artigos": [], "espacos": [], "marca": ""}
    marca = ""
    if ticket:
        t = frappe.get_doc("HD Ticket", ticket)
        t.check_permission("read")
        marca = cstr(t.get("orbit_marca"))
    grupos = {}
    if frappe.db.exists("DocType", "Wiki Group Item"):
        grupos = {g.wiki_page: g.parent_label for g in
                  frappe.get_all("Wiki Group Item", fields=["wiki_page", "parent_label"], limit=0)}
    ou = [["title", "like", f"%{q}%"], ["content", "like", f"%{q}%"]] if q else None
    paginas = frappe.get_all("Wiki Page", filters={"published": 1, "allow_guest": 1}, or_filters=ou, limit=0,
                             fields=["name", "title", "route", "published", "allow_guest", "modified", "_user_tags"],
                             order_by="title asc")
    espacos = {e.route: e.space_name or e.route for e in frappe.get_all("Wiki Space", fields=["route", "space_name"], limit=0)}
    out = []
    for p in filter(_publica, paginas):
        esp = p.route.strip("/").split("/")[0]
        out.append({"name": p.name, "titulo": _titulo(p.title), "rota": "/" + p.route.strip("/"),
                    "espaco": espacos.get(esp, esp), "marca": _marca_do_espaco(esp), "grupo": grupos.get(p.name) or "",
                    "quando": str(p.modified)})
    out.sort(key=lambda a: (bool(marca) and a["marca"] != marca, a["espaco"].lower(), a["titulo"].lower()))
    return {"artigos": out, "marca": marca, "espacos": [{"rota": "/" + r, "nome": n} for r, n in espacos.items() if r]}


@frappe.whitelist()
def wiki_ligacao(name: str):
    """O endereço que se dá ao cliente: o artigo no centro de ajuda da marca, quando lá está; senão a página do Wiki."""
    _guarda()
    p = frappe.db.get_value("Wiki Page", name, ["title", "route", "published", "allow_guest", "_user_tags"], as_dict=True)
    if not p or not _publica(p):
        frappe.throw(_("Esta página do Wiki não está aberta aos clientes."))
    return {"titulo": _titulo(p.title), "url": _no_centro_de_ajuda(p.route.strip("/")) or _no_wiki(p.route.strip("/"))}


def _no_wiki(rota: str) -> str:
    from orbit.enderecos import base
    return f"{base()}/{quote(rota)}"


def _no_centro_de_ajuda(rota: str) -> str | None:
    marca = _marca_do_espaco(rota)
    site = cstr(frappe.db.get_value("Brand", marca, "orbit_site")).strip() if marca else ""
    site = re.sub(r"^https?://", "", site).strip("/")
    if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", site):
        return None
    alvo = f"https://{site}/ajuda/{quote(rota.split('/')[-1])}/"
    chave = "orbit_ajuda_url:" + alvo
    url = frappe.cache.get_value(chave)
    if not url:   # uma página nova pode ainda não ter chegado ao site: confirma-se antes de a mandar ao cliente
        import requests
        try:
            r = requests.get(alvo, timeout=8, headers={"User-Agent": "Stratechna-Orbit"})
            # só o 200 não chega: uma loja «quase a abrir» responde 200 a tudo; o artigo traz o schema Article
            artigo = re.search(r'"@type"\s*:\s*"Article"', r.text)
            url = r.url if r.status_code == 200 and "/ajuda/" in r.url and artigo else None
        except requests.RequestException:
            url = None
        if url:
            frappe.cache.set_value(chave, url, expires_in_sec=3600)
    return url
