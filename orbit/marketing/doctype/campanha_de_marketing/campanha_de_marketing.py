"""Campanha de Marketing — o ciclo.

    Rascunho → Para aprovação → Aprovada → (hora) → A enviar → Enviada
         ↑______________|  rejeitar, com motivo

    Em preparação → Aprovada / Para aprovação   (propostas da IA do portal, F1c 03-12-2026)

Quem aprova é quem tem «Sales Manager» (ou é System Manager) no tenant — o
cliente. Uma campanha que vem do portal (proposta pela IA, já revista pela
Stratechna) nasce em «Para aprovação».

O que foi a aprovar não se altera por baixo de quem aprovou: fora de rascunho
os campos da mensagem e dos destinatários ficam fechados.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, get_datetime, now_datetime

from orbit.marketing import destinatarios, envio, mensagem, modelos

ABERTOS = ("titulo", "agendar_para")
EDITAVEIS = ("Rascunho", "Em preparação")


def _pode_aprovar() -> bool:
    return bool({"Sales Manager", "System Manager"} & set(frappe.get_roles()))


def _linhas(tabela) -> list:
    """O conteúdo de uma tabela sem o que o Frappe muda sozinho (nomes, datas)."""
    fora = {"name", "creation", "modified", "modified_by", "owner", "parent", "parenttype", "parentfield", "docstatus", "doctype"}
    return [{k: v for k, v in (r.as_dict() if hasattr(r, "as_dict") else dict(r)).items()
             if k not in fora and not k.startswith("_")} for r in (tabela or [])]


def _guarda_codigo(doc):
    """F4 (04-12-2026, D7): o bloco «Código HTML» só o escreve a equipa Stratechna; o cliente vê-o e pode movê-lo,
    mas não o cria nem lhe muda o código."""
    from orbit.marketing import preparacao
    if preparacao.da_casa():
        return
    antes = {r.name: (r.codigo or "") for r in ((doc.get_doc_before_save() or frappe._dict()).get("blocos") or [])}
    for r in doc.get("blocos") or []:
        if r.tipo == "Código HTML" and (r.name not in antes or antes[r.name] != (r.codigo or "")):
            frappe.throw(_("O bloco «Código HTML» só pode ser escrito pela equipa Stratechna."))


VERSOES_GUARDADAS = 30


def blocos_da_versao(tabela) -> list:
    """Os blocos como ficam numa versão: só o que se escreve no editor (os produtos fixados na aprovação não)."""
    campos = tuple(k for k in mensagem.CAMPOS_DO_BLOCO if k != "produtos_fixados") + ("imagem", "imagem_2", "imagem_3")
    return [{k: (r.get(k) if hasattr(r, "get") else None) for k in campos if r.get(k) not in (None, "")}
            for r in (tabela or [])]


def _guardar_versao(doc):
    """F4 (04-12-2026): cada gravação que muda os blocos deixa a versão de antes, para se poder repor. Ficam as 30
    mais recentes por campanha."""
    antes = doc.get_doc_before_save()
    if not antes or doc.estado not in EDITAVEIS:
        return
    velho = blocos_da_versao(antes.get("blocos"))
    if not velho or velho == blocos_da_versao(doc.get("blocos")):
        return
    frappe.get_doc({"doctype": "Versao de Campanha", "campanha": doc.name,
                    "resumo": f"{len(velho)} blocos — " + ", ".join(dict.fromkeys(b.get("tipo") or "" for b in velho))[:120],
                    "blocos": frappe.as_json(velho)}).insert(ignore_permissions=True)
    velhas = frappe.get_all("Versao de Campanha", filters={"campanha": doc.name}, order_by="creation desc",
                            pluck="name", start=VERSOES_GUARDADAS, limit=100)
    for n in velhas:
        frappe.delete_doc("Versao de Campanha", n, ignore_permissions=True, force=True)


class CampanhadeMarketing(Document):
    def on_update(self):
        _guardar_versao(self)

    def on_trash(self):
        frappe.db.delete("Versao de Campanha", {"campanha": self.name})

    def validate(self):
        _guarda_codigo(self)
        if cint(self.get("ab_activo")) and cint(self.get("melhor_hora")):
            frappe.throw(_("O teste A/B e o envio à hora habitual de cada pessoa não se juntam: escolha um dos dois."))
        if self.is_new():
            # Uma campanha do portal já foi escrita pela IA e revista pela
            # Stratechna: chega à espera do cliente. Tudo o resto nasce em
            # rascunho, seja qual for o estado que venha no pedido.
            if self.flags.em_preparacao:
                # F1c (03-12-2026): proposta da IA do portal a preparar pela Stratechna no editor. Invisível ao
                # cliente (orbit/marketing/preparacao.py) até o portal a entregar aprovada.
                self.estado, self.origem = "Em preparação", "Portal"
                return
            if self.flags.do_portal:
                # Aprovada pelo cliente no portal: chega pronta a sair à hora
                # marcada. Sem essa aprovação, espera pela dele aqui.
                self.estado = "Aprovada" if self.flags.aprovada_no_portal else "Para aprovação"
                self.origem = "Portal"
            else:
                self.estado, self.origem = "Rascunho", "Orbit"
            return
        if self.estado not in EDITAVEIS and not self.flags.ciclo:
            antes = self.get_doc_before_save()
            if antes:
                for f in self.meta.fields:
                    if f.fieldname in ABERTOS or f.read_only or f.fieldtype in ("Section Break", "Column Break"):
                        continue
                    if f.fieldtype in ("Table", "Table MultiSelect"):
                        mudou = _linhas(antes.get(f.fieldname)) != _linhas(self.get(f.fieldname))
                    else:
                        mudou = str(antes.get(f.fieldname) or "") != str(self.get(f.fieldname) or "")
                    if mudou:
                        frappe.throw(_("Só se altera uma campanha em rascunho. Para mudar esta, rejeite-a com o motivo."))

    def _mudar(self, de: tuple, para: str, **extra):
        if self.estado not in de:
            frappe.throw(_("A campanha está «{0}» — este passo não se aplica.").format(self.estado))
        # A marca deixa o próprio ciclo gravar fora de rascunho. Tem de sair
        # logo a seguir: as flags vivem no objecto e sobrevivem ao reload(), e
        # esquecida aqui deixava passar qualquer edição feita depois.
        self.flags.ciclo = True
        try:
            self.estado = para
            self.update(extra)
            self.save()
        finally:
            self.flags.ciclo = False

    def _falta(self) -> list[str]:
        falta = []
        if not (self.linha_assunto or "").strip():
            falta.append(_("a linha de assunto"))
        if not ((self.texto or "").strip() or self.titulo_email):
            falta.append(_("o texto"))
        if not self.segmentos:
            falta.append(_("pelo menos um segmento"))
        if cint(self.get("ab_activo")) and not (self.get("ab_assunto_b") or "").strip():
            falta.append(_("o assunto B do teste A/B"))
        if not self.get("marca") and len(destinatarios.marcas_da_conta()) > 1:
            falta.append(_("a marca (esta conta tem várias)"))
        return falta

    def _quota(self):
        d = mensagem.definicoes()
        if cint(d.plano_contactos):
            n = len(destinatarios.contactaveis())
            if n > cint(d.plano_contactos):
                frappe.throw(_("Há {0} contactos que podem receber e o plano inclui {1}.").format(n, d.plano_contactos))
        # O número de campanhas que o cliente cria aqui não tem tecto: o que o
        # plano limita é o VOLUME de envios do mês (e as campanhas que a
        # Stratechna escreve, contadas no portal).
        from orbit.marketing import volume
        n = len(destinatarios.da_campanha(self))
        if not volume.cabe(n):
            frappe.throw(volume.recusa(n))

    @frappe.whitelist()
    def submeter(self):
        falta = self._falta()
        if falta:
            frappe.throw(_("Falta {0}.").format(", ".join(falta)))
        self._quota()
        self._mudar(("Rascunho",), "Para aprovação")
        # F5 do editor (04-12-2026): o que pode correr mal fica à vista de quem aprova
        from orbit.marketing import verificar
        verificar.comentar(self)

    @frappe.whitelist()
    def aprovar(self):
        if not _pode_aprovar():
            frappe.throw(_("Só quem gere o marketing da empresa pode aprovar."), frappe.PermissionError)
        # F1b (03-12-2026): os blocos que vão buscar produtos à loja ficam com o preço e o stock de agora
        from orbit.marketing import loja_produtos
        avisos = loja_produtos.fixar(self) if self.estado == "Para aprovação" else []
        self._mudar(("Para aprovação",), "Aprovada", aprovada_por=frappe.session.user, aprovada_em=now_datetime())
        for a in avisos:
            self.add_comment("Comment", a)

    @frappe.whitelist()
    def rejeitar(self, motivo: str):
        if not (motivo or "").strip():
            frappe.throw(_("Uma rejeição precisa do motivo — é dele que se refaz."))
        self._mudar(("Para aprovação", "Aprovada"), "Rascunho", aprovada_por=None, aprovada_em=None)
        self.add_comment("Comment", _("Rejeitada: {0}").format(motivo.strip()))

    @frappe.whitelist()
    def agendar(self, quando: str):
        if self.estado not in ("Rascunho", "Em preparação", "Para aprovação", "Aprovada"):
            frappe.throw(_("Esta campanha já não se agenda."))
        self.db_set("agendar_para", get_datetime(quando))

    @frappe.whitelist()
    def retomar(self):
        """Depois de uma pausa automática. O travão volta a avaliar no
        minuto seguinte: retomar sem mudar nada à lista volta a parar."""
        if not _pode_aprovar():
            frappe.throw(_("Só quem gere o marketing da empresa pode retomar."), frappe.PermissionError)
        self._mudar(("Pausada",), "A enviar")

    @frappe.whitelist()
    def cancelar(self):
        self._mudar(("Rascunho", "Em preparação", "Para aprovação", "Aprovada", "A enviar", "Pausada"), "Cancelada")
        for e in frappe.get_all("Envio de Marketing", filters={"campanha": self.name, "estado": ("in", ["Na fila", "Em espera"])}, pluck="name"):
            frappe.db.set_value("Envio de Marketing", e, "estado", "Cancelado")
        # O que já estava na fila do Frappe e ainda não saiu, não sai.
        for q in frappe.get_all("Envio de Marketing", filters={"campanha": self.name, "email_queue": ("is", "set")},
                                pluck="email_queue"):
            if frappe.db.get_value("Email Queue", q, "status") == "Not Sent":
                frappe.db.set_value("Email Queue", q, "status", "Cancelled")

    @frappe.whitelist()
    def volume(self) -> dict:
        from orbit.marketing import volume
        return volume.estado()

    @frappe.whitelist()
    def contar(self) -> int:
        n = len(destinatarios.da_campanha(self))
        return n

    @frappe.whitelist()
    def montar_blocos(self):
        """Enche o editor com a sequência do modelo e o texto que a campanha
        já tem. Substitui os blocos que houver — o formulário pede confirmação."""
        if self.estado not in EDITAVEIS:
            frappe.throw(_("Só se altera uma campanha em rascunho."))
        k = mensagem.conteudo(self)
        self.set("blocos", [])
        for b in modelos.blocos_do_modelo(k["modelo"], k):
            self.append("blocos", b)
        self.save()

    @frappe.whitelist()
    def previsualizar(self) -> dict:
        exemplo = {"nome": "Maria", "mkt_base_legal": "consentimento"}
        m = mensagem.compor(self, exemplo)
        falta = envio.falta_para_enviar()
        aviso = envio.sem_conta_da_marca(self)
        return {"assunto": m["assunto"], "html": m["html"], "simula": envio.simula(),
                "falta": falta + ([aviso] if aviso else [])}

    @frappe.whitelist()
    def enviar_teste(self, para: str):
        """Uma mensagem a sério para um endereço escolhido. Não cria envio,
        não conta, e as ligações vão directas."""
        falta = envio.falta_para_enviar()
        if falta:
            frappe.throw(_("Falta configurar {0}.").format("; ".join(falta)))
        frappe.utils.validate_email_address(para, throw=True)
        d = mensagem.definicoes()
        m = mensagem.compor(self, {"nome": "Teste", "mkt_base_legal": "consentimento"})
        # o teste sai como a campanha: o mesmo «De» com o nome da marca e o mesmo «Responder a» (04-12-2026)
        de, responder = envio.de_e_responder(self, d)
        if not de:   # 06-12: nunca pela conta de outra marca
            frappe.throw(_("Não é possível enviar: {0}.").format(envio.sem_conta_da_marca(self, d) or _("não há conta de envio")))
        frappe.sendmail(recipients=[para], sender=de,
                        reply_to=responder,
                        subject="[TESTE] " + m["assunto"], message=m["html"], add_unsubscribe_link=0,
                        with_container=False, raw_html=True, add_css=False, now=True)
