"""Pedido de orçamento por email → Orçamento em rascunho (07-12-2026).

docs/PLANO-ORCAMENTO-POR-EMAIL.md (D1–D9 aceites pelo Vítor a 07-12: «Implementa tudo. concordo»).

* `ao_receber` — gancho after_insert de Communication (depois do `emails_crm.filtrar`, que já ligou o email à lead
  ou ao contacto): só nas contas de email com «Pedidos de orçamento por email» ligado, põe o email na fila.
* `avaliar` — filtro barato (sem IA): recebido, de fora, não é resposta, não é robô/massa/fornecedor/formulário, há sinal
  de pedido (palavra ou anexo). Se passar, manda ao portal (`/api/v1/orbit/orcamento-email`, assinado) o texto e os
  anexos; o portal classifica pela IA e, havendo produtos do .pt, prepara o orçamento pelo circuito do formulário
  (`orbit.portal.orcamento_loja` → `orbit.propostas.loja.criar`, que liga o email, cria a tarefa com o prazo e deixa
  tudo em RASCUNHO). O que não dá orçamento volta como tarefa ou nota na lead.
* `criar_manual` — o botão «Criar orçamento» (D7): o mesmo caminho, sem filtro nem limiar.

Nada daqui escreve ao cliente: só o «Aprovar e enviar» do responsável (D4 de 28-11).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re

import frappe
from frappe.utils import add_days, cint, escape_html, getdate, nowdate

CAMPO = "orbit_pedidos_orcamento"
_CAMPOS = {"Email Account": [
    {"fieldname": CAMPO, "label": "Pedidos de orçamento por email", "fieldtype": "Check", "default": "0",
     "insert_after": "orbit_registo_crm",
     "description": "Os pedidos de orçamento de produtos que chegam a esta caixa preparam sozinhos um Orçamento em "
                    "rascunho (nada sai sem «Aprovar e enviar»). docs/PLANO-ORCAMENTO-POR-EMAIL.md"},
]}

_SINAL = re.compile(r"or[çc]amento|cota[çc][ãa]o|cotiza|proposta|pre[çc]o|consulta|aquisi[çc][ãa]o|encomend|"
                    r"\bquot(e|ation)\b|presupuesto|\bdevis\b|pedido de|solicit|\bRFQ\b", re.I)
_RESPOSTA = re.compile(r"^\s*(re|res|aw|sv|antw|rif)\s*(\[\d+\])?\s*:", re.I)
_TIPOS_ANEXO = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
                "webp": "image/webp", "gif": "image/gif"}
MAX_ANEXOS, MAX_BYTES, MIN_IMAGEM = 5, 10 * 1024 * 1024, 15 * 1024   # imagens pequenas = logótipos da assinatura


def instalar() -> None:
    from frappe.custom.doctype.custom_field.custom_field import create_custom_field
    for dt, campos in _CAMPOS.items():
        if not frappe.db.exists("DocType", dt):
            continue
        for c in campos:
            if not frappe.db.exists("Custom Field", {"dt": dt, "fieldname": c["fieldname"]}):
                create_custom_field(dt, {**c, "module": "Orbit"})


# ── Entrada ──────────────────────────────────────────────────────────────────────────────────────────
def ao_receber(doc, method=None):
    if doc.communication_medium != "Email" or doc.sent_or_received != "Received" or not doc.email_account:
        return
    if not frappe.db.has_column("Email Account", CAMPO) or \
            not frappe.db.get_value("Email Account", doc.email_account, CAMPO):
        return
    frappe.enqueue("orbit.orcamento_email.avaliar", queue="long", timeout=900, enqueue_after_commit=True,
                   nome=doc.name)


def _texto(c) -> str:
    from frappe.utils import strip_html
    import html as _html
    t = c.text_content or _html.unescape(strip_html(re.sub(r"(?i)</p>|<br\s*/?>|</div>", "\n", c.content or "")))
    linhas = [l for l in t.splitlines() if not l.lstrip().startswith(">")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(linhas)).strip()[:12000]


def filtro(c) -> str | None:
    """Motivo para NÃO seguir (None = segue). Sem IA: o barato primeiro."""
    from orbit import emails_crm as E
    if c.sent_or_received != "Received":
        return "não é recebido"
    remetente = ((E._enderecos(c.sender) or [""])[0] or "").lower()
    if not remetente:
        return "sem remetente"
    if E._endereco_da_casa(remetente):
        return "remetente da casa"
    if E._robo(remetente, c) or E._massa():
        return "robô, newsletter ou envio em massa"
    if E._fornecedor(remetente) is not None:
        return "fornecedor"
    if E._formulario(c):
        return "formulário do site (segue pelo formulário)"
    if c.in_reply_to or _RESPOSTA.match(c.subject or ""):
        return "resposta a um fio existente"
    if c.reference_doctype in ("CRM Lead", "CRM Deal", "Contact") and _orcamento_recente(c):
        return "já há um orçamento deste canal com menos de 8 dias"
    texto = f"{c.subject or ''}\n{_texto(c)}"
    if not _SINAL.search(texto) and not _anexos(c, so_contar=True):
        return "sem sinal de pedido"
    return None


def _orcamento_recente(c) -> bool:
    lead = c.reference_name if c.reference_doctype == "CRM Lead" else None
    if not lead:
        return False
    negocios = frappe.get_all("CRM Deal", filters={"lead": lead}, pluck="name")
    if not negocios:
        return False
    return bool(frappe.db.exists("Quotation", {"orbit_negocio": ["in", negocios], "orbit_orcamento_loja": ["is", "set"],
                                               "docstatus": ["<", 2], "creation": [">=", add_days(nowdate(), -8)]}))


def _anexos(c, so_contar=False):
    fora = []
    total = 0
    for f in frappe.get_all("File", filters={"attached_to_doctype": "Communication", "attached_to_name": c.name},
                            fields=["name", "file_name", "file_size"], order_by="creation"):
        ext = (f.file_name or "").rsplit(".", 1)[-1].lower()
        tipo = _TIPOS_ANEXO.get(ext)
        tam = cint(f.file_size)
        if not tipo or (tipo.startswith("image/") and tam and tam < MIN_IMAGEM) or total + tam > MAX_BYTES:
            continue
        if so_contar:
            return True
        try:
            dados = frappe.get_doc("File", f.name).get_content()
        except Exception:  # noqa: BLE001
            continue
        if isinstance(dados, str):
            dados = dados.encode()
        if tipo.startswith("image/") and len(dados) < MIN_IMAGEM:
            continue
        total += len(dados)
        fora.append({"nome": f.file_name, "tipo": tipo, "b64": base64.b64encode(dados).decode()})
        if len(fora) >= MAX_ANEXOS:
            break
    return bool(fora) if so_contar else fora


def _portal(caminho: str, corpo: dict, tempo: int = 600) -> dict:
    base = (frappe.conf.get("orbit_portal_url") or "").rstrip("/")
    if not base and frappe.conf.get("orbit_portal_tempo_url"):
        from urllib.parse import urlsplit
        u = urlsplit(frappe.conf.get("orbit_portal_tempo_url"))
        base = f"{u.scheme}://{u.netloc}"
    seg = frappe.conf.get("orbit_portal_segredo")
    if not base or not seg:
        frappe.throw("Este Orbit não está ligado ao portal da Stratechna.")
    import requests
    b = json.dumps(corpo, ensure_ascii=False, default=str).encode()
    r = requests.post(f"{base}{caminho}", data=b, timeout=tempo,
                      headers={"Content-Type": "application/json",
                               "X-Orbit-Assinatura": hmac.new(seg.encode(), b, hashlib.sha256).hexdigest()})
    if r.status_code >= 300:
        raise RuntimeError(f"portal {r.status_code}: {r.text[:300]}")
    return r.json()


def avaliar(nome: str, forcar: bool = False) -> dict:
    """Corre na fila (ou pelo botão). Devolve o que aconteceu."""
    if not frappe.db.exists("Communication", nome):
        return {"acao": "nada", "motivo": "email inexistente"}
    c = frappe.get_doc("Communication", nome)
    if not forcar:
        motivo = filtro(c)
        if motivo:
            return {"acao": "nada", "motivo": motivo}
    from orbit import emails_crm as E
    from orbit.portal import site_real
    remetente = ((E._enderecos(c.sender) or [""])[0] or "").lower()
    lead = c.reference_name if c.reference_doctype == "CRM Lead" else None
    contacto = c.reference_name if c.reference_doctype == "Contact" else None
    if not lead and not contacto:
        lead = frappe.db.get_value("CRM Lead", {"email": remetente})
    corpo = {"site": site_real(), "comunicacao": c.name, "lead": lead, "contacto": contacto, "forcar": bool(forcar),
             "remetente": {"email": remetente, "nome": c.sender_full_name if "@" not in (c.sender_full_name or "") else ""},
             "assunto": c.subject or "", "data": str(c.communication_date or c.creation)[:19], "texto": _texto(c),
             "caixa": frappe.db.get_value("Email Account", c.email_account, "email_id") if c.email_account else "",
             "anexos": _anexos(c)}
    try:
        r = _portal("/api/v1/orbit/orcamento-email", corpo)
    except Exception:  # noqa: BLE001
        frappe.log_error(title=f"Orbit: orçamento por email {c.name}")
        return {"acao": "erro"}
    _depois(c, lead or contacto, "CRM Lead" if lead else ("Contact" if contacto else None), r or {})
    frappe.db.commit()
    return r


def responsavel(lead: str | None = None) -> str | None:
    """D9: o responsável da lead; sem ele, o Vítor (orbit_orcamento_email_responsavel no site_config)."""
    dono = frappe.db.get_value("CRM Lead", lead, "lead_owner") if lead else None
    omissao = frappe.conf.get("orbit_orcamento_email_responsavel") or "vitor.coelho@stratechna.pt"
    for u in (dono, omissao):
        if u and u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled"):
            return u
    return None


def prazo(valor, dias_uteis: int = 2) -> str:
    """A data pedida pelo cliente, ou 2 dias úteis a partir de hoje."""
    try:
        if valor:
            d = getdate(valor)
            if d >= getdate(nowdate()):
                return str(d)
    except Exception:  # noqa: BLE001
        pass
    d, n = getdate(nowdate()), 0
    while n < dias_uteis:
        d = add_days(d, 1)
        if getdate(d).weekday() < 5:
            n += 1
    return str(getdate(d))


def _depois(c, alvo, tipo_alvo, r: dict):
    acao = r.get("acao")
    if acao == "orcamento" and r.get("proposta"):
        acao = "servicos"     # misto: o orçamento dos produtos já tem a tarefa; falta a dos serviços
    resumo = escape_html(r.get("resumo") or "")
    if acao in (None, "nada", "orcamento"):
        return           # o orçamento já deixou a nota, a tarefa e a ligação do email (orbit.propostas.loja.criar)
    if not alvo:
        return
    if acao == "ensaio":
        texto = (f"<p><b>Orçamento por email — ensaio.</b> A IA viu um pedido de <b>{escape_html(r.get('tipo') or '?')}</b> "
                 f"(confiança {r.get('confianca')}). Em modo real, preparava o orçamento em rascunho.</p><p>{resumo}</p>")
        _nota(tipo_alvo, alvo, "Orçamento por email (ensaio)", texto)
        return
    titulos = {"sem_produtos": "Preparar o orçamento à mão (pedido por email)",
               "tarefa": "Ver se este email é um pedido de orçamento",
               "servicos": f"Tratar o pedido de serviços {r.get('proposta') or ''} (pedido por email)".replace("  ", " "),
               "erro": "Preparar o orçamento à mão (o automático falhou)"}
    titulo = titulos.get(acao)
    if not titulo:
        return
    texto = f"<p><b>{escape_html(titulo)}.</b></p><p>{resumo}</p>"
    if r.get("falta"):
        texto += f"<p>Por cobrir: {escape_html(r['falta'])}</p>"
    if r.get("proposta"):
        texto += f"<p>Pedido comercial criado no portal: {escape_html(r['proposta'])} (em «pedido», nada enviado).</p>"
    _nota(tipo_alvo, alvo, titulo, texto)
    tarefa(tipo_alvo, alvo, titulo, prazo(r.get("prazo")), texto, responsavel(alvo if tipo_alvo == "CRM Lead" else None))


def _nota(dt, dn, titulo, html):
    frappe.get_doc({"doctype": "FCRM Note", "title": titulo[:140], "content": html,
                    "reference_doctype": dt, "reference_docname": dn}).insert(ignore_permissions=True)


def tarefa(dt, dn, titulo, data, descricao, quem):
    if dt not in ("CRM Lead", "CRM Deal"):
        return None
    if frappe.db.exists("CRM Task", {"reference_doctype": dt, "reference_docname": dn, "title": titulo[:140],
                                     "status": ["not in", ["Done", "Canceled"]]}):
        return None
    return frappe.get_doc({"doctype": "CRM Task", "title": titulo[:140], "status": "Todo", "priority": "High",
                           "assigned_to": quem, "due_date": f"{data} 17:00:00" if data else None,
                           "description": descricao, "reference_doctype": dt, "reference_docname": dn,
                           }).insert(ignore_permissions=True).name


# ── Botão «Criar orçamento» (D7) ─────────────────────────────────────────────────────────────────────
@frappe.whitelist(methods=["POST"])
def criar_manual(comunicacao: str):
    c = frappe.get_doc("Communication", comunicacao)
    c.check_permission("read")
    if c.communication_medium != "Email" or c.sent_or_received != "Received":
        frappe.throw("Só a partir de um email recebido.")
    frappe.enqueue("orbit.orcamento_email.avaliar", queue="long", timeout=900, nome=c.name, forcar=True)
    return {"ok": 1, "mensagem": "A preparar o orçamento em rascunho. Fica na ficha e no aviso «Orçamento por aprovar» "
                                 "dentro de um a dois minutos."}
