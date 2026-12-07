"""Que emails abrem ticket no Desk (07-12-2026, docs/PLANO-DESK-TICKETS.md §4 «Entrada»).

Achado de 07-12: os tickets #0140–#0203 da Stratechna eram quase todos lixo. Chegavam à caixa suporte@stratechna.pt
por reencaminhamentos do servidor de correio (apoio@webgate.pt, suporte@webgate.pt, suporte@stratechna.com — Google,
Meta, Atlassian, spam) e por avisos internos do portal enviados de tic@ para suporte@. O Helpdesk abre ticket de tudo
o que entra na caixa.

Regra do Vítor: a caixa de suporte abre ticket de imediato só com o que lhe foi escrito directamente (o endereço da
caixa no Para ou no Cc). Tudo o resto fica na caixa como email; o admin abre o ticket à mão («Criar ticket») se for
caso disso. As respostas a um ticket que já existe passam sempre. Os avisos do sistema da casa (tic@, it@, noreply@…)
nunca abrem ticket.
"""
from __future__ import annotations

import frappe
from frappe.utils import parse_addr

from helpdesk.overrides.email_account import CustomEmailAccount

SISTEMA = {"tic", "it", "noreply", "no-reply", "sistema", "mailer-daemon", "postmaster"}


def _enderecos(valor: str | None) -> set[str]:
    out = set()
    for parte in (valor or "").split(","):
        e = parse_addr(parte)[1]
        if e and "@" in e:
            out.add(e.strip().lower())
    return out


def _dominios_casa() -> set[str]:
    casa = frappe.cache().get_value("orbit_desk_dominios_casa")
    if casa is None:
        casa = sorted({(e or "").rsplit("@", 1)[-1].lower() for e in frappe.get_all("Email Account", pluck="email_id") if e and "@" in e})
        frappe.cache().set_value("orbit_desk_dominios_casa", casa, expires_in_sec=3600)
    return set(casa)


def motivo_para_nao_abrir(conta: str, mail) -> str | None:
    """None se o email pode abrir ticket; senão o motivo (para o registo)."""
    m = mail.mail
    remetente = (parse_addr(m.get("From") or "")[1] or "").lower()
    local, _, dom = remetente.partition("@")
    if dom in _dominios_casa() and local in SISTEMA:
        return f"aviso do sistema ({remetente})"
    destinos = _enderecos(m.get("To")) | _enderecos(m.get("Cc"))
    if conta.lower() not in destinos:
        return "não foi escrito directamente à caixa de suporte (reencaminhado)"
    return None


class OrbitEmailAccount(CustomEmailAccount):
    def get_inbound_mails(self):
        mails = super().get_inbound_mails()
        abre_tickets = any(f.append_to == "HD Ticket" for f in (self.imap_folder or []))
        if not abre_tickets or not self.email_id:
            return mails
        ficam = []
        for mail in mails:
            try:
                pai = mail.parent_communication()
                if pai and pai.reference_doctype == "HD Ticket":
                    ficam.append(mail)            # resposta a um ticket que já existe
                    continue
                motivo = motivo_para_nao_abrir(self.email_id, mail)
            except Exception:
                frappe.log_error("Desk: filtro da entrada")
                motivo = None
            if motivo:
                frappe.logger("orbit.desk").info(f"{self.name}: sem ticket — {motivo}: {mail.mail.get('Subject')!r}")
                continue
            ficam.append(mail)
        return ficam
