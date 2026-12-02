"""A recolha do correio nunca marca emails como lidos (02-12-2026, pedido do Vítor: «as caixas ligadas ao Orbit, quando
são lidas para o Orbit, dão os emails como lidos — quando se entra no email estão lidos», visto na geral@arnox.pt).

Causa: todas as contas estão em «UNSEEN». Com essa regra o Frappe procura os emails por ler, abre a pasta em escrita e,
depois de trazer cada um, faz `STORE +FLAGS \\Seen` (`EmailServer._post_retrieve_cleanup`) — é assim que sabe o que já
trouxe. Efeito secundário: um email que a pessoa lê antes de o Orbit passar (5 min) nunca chegava ao CRM.
A outra regra do Frappe («ALL») não serve: usa o maior UID de TODAS as pastas da conta (INBOX e Enviados têm UIDs
independentes), por isso perdia emails numa das pastas.

Este remendo (aplicado ao carregar a app, sem mudar o código do Frappe), só para contas IMAP em «UNSEEN»:
* a pasta abre-se só para leitura e nada é marcado na caixa;
* cada pasta guarda o UID seguinte já tratado (`orbit_imap_seguinte:<conta>:<pasta>` em `__global`) e procura-se
  `UID <seguinte>:*` — traz os novos, lidos ou não;
* 1.ª vez numa pasta: começa 30 UIDs atrás do UIDNEXT do servidor (o que já tinha entrado reconhece-se pelo
  Message-ID e não se repete);
* mudança de UIDVALIDITY: segue a resincronização do próprio Frappe e recomeça a marca no UIDNEXT.
"""
from __future__ import annotations

import frappe
from frappe.utils import cint

_FEITO = False
RECUO_INICIAL = 30
MAXIMO = 100   # o Frappe só trata os primeiros 100 de cada volta (`email_list[:100]`)


def _chave(server, folder) -> str:
    return f"orbit_imap_seguinte:{server.settings.email_account}:{str(folder).strip(chr(34))}"[:140]


def aplicar():
    global _FEITO
    if _FEITO:
        return
    try:
        from frappe.email import receive as R
    except Exception:
        return
    original_novos = R.EmailServer.get_new_mails
    original_mensagens = R.EmailServer.get_messages
    original_limpeza = R.EmailServer._post_retrieve_cleanup

    def _nosso(self) -> bool:
        regra = getattr(self, "_orbit_regra", None)
        if regra is None:
            regra = self._orbit_regra = self.settings.email_sync_rule
        return cint(self.settings.use_imap) and regra == "UNSEEN"

    def get_new_mails(self, folder):
        if not _nosso(self):
            return original_novos(self, folder)
        self.settings.email_sync_rule = "UNSEEN"   # o Frappe muda-a numa resincronização e não a repõe
        self.check_imap_uidvalidity(folder)
        _, st = self.imap.status(folder, "(UIDNEXT)")
        uidnext = int(self.parse_imap_response("UIDNEXT", st[0]) or "1")
        self.imap.select(folder, readonly=True)
        chave = _chave(self, folder)
        if self.settings.email_sync_rule != "UNSEEN":          # resincronização do Frappe (UIDVALIDITY mudou)
            _, r = self.imap.uid("search", None, self.settings.email_sync_rule)
            lista = r[0].split() if r and r[0] else []
        else:
            seguinte = cint(frappe.db.get_global(chave)) or max(1, uidnext - RECUO_INICIAL)
            if seguinte >= uidnext:
                lista = []
            else:
                _, r = self.imap.uid("search", None, f"UID {seguinte}:*")
                lista = [u for u in (r[0].split() if r and r[0] else []) if int(u) >= seguinte]
        lista.sort(key=int)
        if len(lista) > MAXIMO:
            marca = int(lista[MAXIMO - 1]) + 1
        else:
            marca = uidnext
        self._orbit_marca = (chave, marca)
        return lista

    def get_messages(self, folder="INBOX"):
        self._orbit_marca = None
        out = original_mensagens(self, folder)
        if getattr(self, "_orbit_marca", None):
            chave, marca = self._orbit_marca
            frappe.db.set_global(chave, marca)
        return out

    def _post_retrieve_cleanup(self, uid, msg_num):
        if _nosso(self):
            return   # nunca STORE \\Seen
        return original_limpeza(self, uid, msg_num)

    R.EmailServer.get_new_mails = get_new_mails
    R.EmailServer.get_messages = get_messages
    R.EmailServer._post_retrieve_cleanup = _post_retrieve_cleanup
    _FEITO = True
