"""Confirmação de pedido recebido e email de atribuição dos tickets (09-12-2026; docs/PLANO-FLUXOS-INFORMACAO-ORBIT.md,
F6 e F8, pedidas pelo Vítor a 09-12).

F6 — achado A11: a confirmação do Helpdesk estava desligada (`send_acknowledgement_email = 0`), por isso o cliente não
sabia que o pedido tinha entrado até à 1.ª resposta. A nativa sai em inglês, sem a marca e pela conta de saída por
omissão, e por isso fica desligada. Esta substitui-a:
- só em tickets novos que entraram por email (passaram o filtro de `desk_entrada`): nascem como sistema e sem canal;
  os do portal («Web»), os abertos por um agente e os da importação não levam confirmação;
- curta, na língua do cliente e pela caixa por onde o pedido entrou, ou pela da marca (as mesmas regras do inquérito,
  `interface/desk.lingua_cliente` / `remetente_do_ticket`);
- sai logo, a qualquer hora: responde a um pedido feito por uma pessoa (a excepção da regra dos emails em dia útil,
  como os formulários);
- a resposta do cliente a esta confirmação junta-se ao mesmo ticket (o Frappe liga-a pela fila de envio, referência
  HD Ticket);
- fica um comentário no ticket; interruptor `orbit_desk_confirmacao = 0` no site_config para a desligar.

F8 — achado A7: cada atribuição de ticket mandava logo um email do Frappe, também a quem estava a trabalhar no Orbit
e já via o sino. Agora, para tickets, o email só sai se a pessoa não esteve no Orbit nos últimos 20 minutos; quem
está lá fica só com o sino (em tempo real). Leads, negócios e tarefas ficam como estavam (email sempre).
"""
from __future__ import annotations

import frappe
from frappe.desk.doctype.notification_log.notification_log import NotificationLog, set_notifications_as_unseen
from frappe.utils import add_to_date, get_datetime, now_datetime

SISTEMA = {"noreply", "no-reply", "mailer-daemon", "postmaster", "tic", "it", "sistema"}
MINUTOS_NO_ORBIT = 20

TEXTOS = {
    "pt": {"assunto": "Recebemos o seu pedido #{n}",
           "corpo": "<p>Olá,</p><p>Recebemos o seu pedido <b>#{n} — {a}</b>. Já está com a nossa equipa e vamos "
                    "responder com a maior brevidade.</p><p>Se quiser acrescentar alguma coisa, basta responder a este "
                    "email.</p><p>{m}</p>"},
    "en": {"assunto": "We have received your request #{n}",
           "corpo": "<p>Hello,</p><p>We have received your request <b>#{n} — {a}</b>. It is now with our team and we "
                    "will get back to you as soon as possible.</p><p>If you would like to add anything, simply reply "
                    "to this email.</p><p>{m}</p>"},
    "es": {"assunto": "Hemos recibido su solicitud #{n}",
           "corpo": "<p>Hola:</p><p>Hemos recibido su solicitud <b>#{n} — {a}</b>. Ya está en manos de nuestro "
                    "equipo y le responderemos lo antes posible.</p><p>Si desea añadir algo, basta con responder a "
                    "este correo.</p><p>{m}</p>"},
    "fr": {"assunto": "Nous avons bien reçu votre demande n° {n}",
           "corpo": "<p>Bonjour,</p><p>Nous avons bien reçu votre demande <b>n° {n} — {a}</b>. Elle est entre les "
                    "mains de notre équipe et nous vous répondrons dans les meilleurs délais.</p><p>Pour ajouter un "
                    "élément, il vous suffit de répondre à cet e-mail.</p><p>{m}</p>"},
}


# ── F6: confirmação de pedido recebido ─────────────────────────────────────────────────────────────────────────────
def _veio_por_email(doc) -> bool:
    if frappe.flags.in_import or frappe.flags.in_migrate or frappe.flags.initial_sync or doc.get("via_customer_portal"):
        return False
    if doc.get("canal"):                       # o portal e os sites marcam o canal («Web»…); o email não
        return False
    return frappe.session.user in ("Administrator", "Guest")   # a entrada por email corre como sistema; agentes não


def _destino_ok(email: str | None) -> bool:
    e = (email or "").strip().lower()
    if "@" not in e:
        return False
    local, _, dom = e.partition("@")
    if local in SISTEMA or "noreply" in local or "no-reply" in local:
        return False
    from orbit.desk_entrada import _dominios_casa
    return dom not in _dominios_casa()         # colegas da casa não recebem confirmação


def ao_criar_ticket(doc, method=None):
    """HD Ticket after_insert."""
    try:
        if not frappe.conf.get("orbit_desk_confirmacao", 1) or not _veio_por_email(doc) or not _destino_ok(doc.raised_by):
            return
        frappe.enqueue("orbit.desk_avisos.enviar_confirmacao", queue="short", enqueue_after_commit=True, nome=doc.name)
    except Exception:  # noqa: BLE001 — nunca impede o ticket de nascer
        frappe.log_error(title="Orbit Desk: confirmação (fila)")


def enviar_confirmacao(nome: str):
    from orbit.interface.desk import lingua_cliente, remetente_do_ticket
    if not frappe.db.exists("HD Ticket", nome):
        return
    if frappe.db.exists("Comment", {"reference_doctype": "HD Ticket", "reference_name": nome, "comment_type": "Info",
                                    "content": ["like", "Confirmação de pedido recebido enviada%"]}):
        return
    t = frappe.get_doc("HD Ticket", nome)
    ln = lingua_cliente(t.raised_by)
    tx = TEXTOS.get(ln) or TEXTOS["pt"]
    remetente = remetente_do_ticket(t)
    assina = frappe.utils.escape_html(t.get("orbit_marca") or (remetente.split(" <")[0] if remetente else "")) or ""
    corpo = tx["corpo"].format(n=t.name, a=frappe.utils.escape_html(t.subject or ""), m=assina).replace("<p></p>", "")
    frappe.sendmail(recipients=[t.raised_by], subject=tx["assunto"].format(n=t.name), message=corpo, sender=remetente,
                    reference_doctype="HD Ticket", reference_name=t.name, delayed=False,
                    email_headers={"X-Auto-Generated": "hd-acknowledgement", "Auto-Submitted": "auto-replied"})
    frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "HD Ticket", "reference_name": nome,
                    "content": f"Confirmação de pedido recebido enviada ao cliente ({ln})"}).insert(ignore_permissions=True)
    frappe.db.commit()


# ── F8: email de atribuição de tickets só a quem não está no Orbit ─────────────────────────────────────────────────
def esta_no_orbit(user: str) -> bool:
    ult = frappe.db.get_value("User", user, "last_active")
    return bool(ult) and get_datetime(ult) >= add_to_date(now_datetime(), minutes=-MINUTOS_NO_ORBIT)


class OrbitNotificationLog(NotificationLog):
    def after_insert(self):
        if self.type == "Assignment" and self.document_type == "HD Ticket" and esta_no_orbit(self.for_user):
            # o mesmo que o Frappe faz, sem o email: o sino acende em tempo real
            frappe.publish_realtime("notification", after_commit=True, user=self.for_user)
            set_notifications_as_unseen(self.for_user)
            return
        super().after_insert()
