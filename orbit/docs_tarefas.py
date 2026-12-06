"""Tarefa no Orbit a partir de um documento do Docs (pedido do Vítor a 06-12-2026).

No Docs, quem está a ver um documento põe a etiqueta «Criar tarefa no Orbit» (e, se quiser, preenche «Tarefa: o que
fazer», «Tarefa: até» e «Tarefa: responsável»). O fluxo «Tarefa no Orbit» do Docs chama `webhook` com o id do
documento e o mesmo segredo das faturas de compra (`orbit_docs_webhook`). Aqui, em fila:

1. lê o documento pela API do Docs (`orbit_docs_url`, `orbit_docs_token`);
2. cria uma CRM Task (responsável por omissão: `orbit_docs_responsavel` do site_config) — aparece nas Tarefas, no Início e no «O meu dia» do /orbit — com a ligação ao documento na
   descrição; responsável = o indicado no campo, senão quem pôs a etiqueta (histórico do Docs), senão o dono do
   documento; se a entidade do documento for uma organização do CRM, a tarefa fica ligada a ela;
3. devolve ao Docs: tira a etiqueta, grava a ligação da tarefa no campo «Tarefa no Orbit» e deixa uma nota.

Uma tarefa por documento enquanto estiver aberta: pôr a etiqueta outra vez com uma tarefa por fechar não cria outra.
"""
import hmac
import re

import frappe
from frappe.utils import escape_html, get_url, getdate

ETIQUETA = "Criar tarefa no Orbit"
CAMPO_O_QUE = "Tarefa: o que fazer"
CAMPO_ATE = "Tarefa: até"
CAMPO_QUEM = "Tarefa: responsável"
CAMPO_LIGACAO = "Tarefa no Orbit"
MARCA = 'data-docs-id="{}"'


@frappe.whitelist(allow_guest=True, methods=["POST"])
def webhook(doc_id=None, **kw):
    segredo = frappe.conf.get("orbit_docs_webhook") or ""
    dado = frappe.get_request_header("X-Orbit-Docs") or ""
    if not segredo or not hmac.compare_digest(segredo, dado):
        frappe.throw("Não autorizado.", frappe.PermissionError)
    try:
        docs_id = int(doc_id or frappe.form_dict.get("doc_id"))
    except (TypeError, ValueError):
        frappe.throw("Falta o documento.")
    frappe.enqueue("orbit.docs_tarefas.criar", queue="short", timeout=300, docs_id=docs_id,
                   job_id=f"orbit-docs-tarefa-{frappe.local.site}-{docs_id}", deduplicate=True)
    return {"ok": True}


# ── Docs ─────────────────────────────────────────────────────────────────────
def _pedido(metodo: str, caminho: str, json=None):
    import requests
    base = (frappe.conf.get("orbit_docs_url") or "").rstrip("/")
    token = frappe.conf.get("orbit_docs_token")
    if not base or not token:
        raise RuntimeError("Docs não ligado a este Orbit (orbit_docs_url / orbit_docs_token).")
    r = requests.request(metodo, f"{base}{caminho}", json=json, timeout=60,
                         headers={"Authorization": f"Token {token}", "Accept": "application/json"})
    r.raise_for_status()
    return r.json() if r.content else {}


def _publico() -> str:
    """Endereço do Docs para as pessoas (o da API pode ser interno)."""
    return (frappe.conf.get("orbit_docs_publico") or frappe.conf.get("orbit_docs_url") or "").rstrip("/")


def _todos(caminho: str) -> list:
    out, pagina = [], 1
    while True:
        r = _pedido("GET", f"{caminho}?page_size=100&page={pagina}")
        out += r.get("results") or []
        if not r.get("next"):
            return out
        pagina += 1


def _utilizador(email: str) -> str | None:
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        return None
    nome = frappe.db.get_value("User", {"name": email, "enabled": 1, "user_type": "System User"})
    return nome


def _quem_pos_a_etiqueta(docs_id: int, etiqueta_id: int) -> str | None:
    """O utilizador do Docs que pôs a etiqueta, pelo histórico (auditoria) do documento."""
    try:
        hist = _pedido("GET", f"/api/documents/{docs_id}/history/")
    except Exception:
        return None
    for h in hist if isinstance(hist, list) else []:
        mudou = (h.get("changes") or {})
        texto = str(mudou.get("tags") or mudou.get("m2m") or mudou)
        if str(etiqueta_id) in texto or ETIQUETA in texto:
            actor = h.get("actor") or {}
            return actor.get("username") or actor.get("email")
    return None


# ── criar ────────────────────────────────────────────────────────────────────
def criar(docs_id: int):
    frappe.set_user("Administrator")
    doc = _pedido("GET", f"/api/documents/{docs_id}/")
    etiquetas = {t["id"]: t for t in _todos("/api/tags/")}
    criar_id = next((i for i, t in etiquetas.items() if t["name"] == ETIQUETA), None)
    if not criar_id or criar_id not in (doc.get("tags") or []):
        return {"ok": False, "motivo": "Sem a etiqueta (já tratado)."}
    campos = {c["id"]: c for c in _todos("/api/custom_fields/")}
    valores = {}
    for v in doc.get("custom_fields") or []:
        c = campos.get(v.get("field"))
        if not c:
            continue
        val = v.get("value")
        if c.get("data_type") == "select" and val:
            opcoes = (c.get("extra_data") or {}).get("select_options") or []
            val = next((o.get("label") for o in opcoes if isinstance(o, dict) and o.get("id") == val), val)
        valores[c["name"]] = val
    id_campo = {c["name"]: i for i, c in campos.items()}

    titulo_doc = doc.get("title") or f"Documento {docs_id}"
    ligacao_doc = f"{_publico()}/documents/{docs_id}/details"
    entidade = ""
    if doc.get("correspondent"):
        try:
            entidade = _pedido("GET", f"/api/correspondents/{doc['correspondent']}/").get("name") or ""
        except Exception:
            entidade = ""
    tipo = ""
    if doc.get("document_type"):
        try:
            tipo = _pedido("GET", f"/api/document_types/{doc['document_type']}/").get("name") or ""
        except Exception:
            tipo = ""
    classes = [etiquetas[t]["name"] for t in doc.get("tags") or []
               if t in etiquetas and re.match(r"^\d\d(\.\d\d)? ", etiquetas[t]["name"])]

    # já há uma tarefa aberta para este documento? não se cria outra
    aberta = frappe.db.sql("""select name from `tabCRM Task` where description like %s
                              and status not in ('Done', 'Canceled') limit 1""", (f"%{MARCA.format(docs_id)}%",))
    if aberta:
        nome = aberta[0][0]
        criada = False
    else:
        responsavel = (_utilizador(valores.get(CAMPO_QUEM)) or
                       _utilizador(_quem_pos_a_etiqueta(docs_id, criar_id)) or
                       _utilizador((doc.get("owner") and _dono(doc["owner"])) or "") or
                       _utilizador(frappe.conf.get("orbit_docs_responsavel")) or "Administrator")
        o_que = (valores.get(CAMPO_O_QUE) or "").strip() or f"Tratar o documento «{titulo_doc}»"
        ate = valores.get(CAMPO_ATE) or None
        detalhes = "".join(f"<li>{escape_html(r)}: {escape_html(v)}</li>" for r, v in (
            ("Documento", titulo_doc), ("Tipo", tipo), ("Entidade", entidade), ("Arquivo", ", ".join(classes)),
            ("Data", doc.get("created_date") or "")) if v)
        descricao = (f'<p {MARCA.format(docs_id)}>Criada a partir do Docs: '
                     f'<a href="{escape_html(ligacao_doc)}" target="_blank" rel="noopener">abrir o documento</a></p>'
                     f"<ul>{detalhes}</ul>")
        t = {"doctype": "CRM Task", "title": o_que[:140], "status": "Todo", "priority": "Medium",
             "due_date": str(getdate(ate)) if ate else None, "assigned_to": responsavel, "description": descricao}
        org = entidade and frappe.db.exists("CRM Organization", entidade)
        if org:
            t.update({"reference_doctype": "CRM Organization", "reference_docname": org})
        nome = frappe.get_doc(t).insert(ignore_permissions=True).name
        frappe.db.commit()
        criada = True

    # devolver ao Docs: tira a etiqueta, grava a ligação e deixa nota
    ligacao_tarefa = f"{get_url().rstrip('/').replace('http://', 'https://')}/orbit#/tarefas"
    cf = [v for v in doc.get("custom_fields") or []
          if campos.get(v.get("field"), {}).get("name") not in (CAMPO_LIGACAO,)]
    if CAMPO_LIGACAO in id_campo:
        cf.append({"field": id_campo[CAMPO_LIGACAO], "value": ligacao_tarefa})
    _pedido("PATCH", f"/api/documents/{docs_id}/",
            json={"tags": [t for t in doc.get("tags") or [] if t != criar_id],
                  "custom_fields": [{"field": v["field"], "value": v.get("value")} for v in cf]})
    t = frappe.db.get_value("CRM Task", nome, ["title", "assigned_to", "due_date"], as_dict=True)
    quem = frappe.db.get_value("User", t.assigned_to, "full_name") or t.assigned_to
    nota = (f"Tarefa {'criada' if criada else 'já existente'} no Orbit: «{t.title}» — responsável {quem}"
            + (f", até {getdate(t.due_date).strftime('%d-%m-%Y')}" if t.due_date else "") + f". {ligacao_tarefa}")
    try:
        _pedido("POST", f"/api/documents/{docs_id}/notes/", json={"note": nota})
    except Exception:
        pass
    return {"ok": True, "tarefa": nome, "criada": criada}


def _dono(user_id) -> str:
    try:
        u = _pedido("GET", f"/api/users/{user_id}/")
        return u.get("email") or u.get("username") or ""
    except Exception:
        return ""
