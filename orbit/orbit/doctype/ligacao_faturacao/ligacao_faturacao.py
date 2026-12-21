import frappe
from frappe.model.document import Document


class LigacaoFaturacao(Document):
    def validate(self):
        if self.modo == "Real" and self.activa and not self.ultimo_ensaio_ok:
            frappe.throw("Só se passa a modo Real depois de um ensaio bem-sucedido (botão «Ensaiar»).")
        antes = self.get_doc_before_save()
        if self.modo == "Real" and antes and antes.modo != "Real":
            # 21-12-2026 (L3): o que se submeteu em Ensaio não foi emitido — avisa-se, nunca se emite sozinho
            from orbit.faturacao.ligacao import documentos_do_ensaio
            n = len(documentos_do_ensaio(self))
            if n:
                frappe.msgprint(f"Há {n} documento(s) submetidos durante o Ensaio que nunca foram emitidos. Cancele no "
                                f"Orbit os que eram testes e use «Emitir os documentos do ensaio» para os restantes.",
                                title="Documentos do ensaio", indicator="orange")
        if self.motivo_isencao:
            from orbit.faturacao.base import codigo_motivo
            c = codigo_motivo(self.motivo_isencao)
            if not c:
                frappe.throw(f"Motivo de isenção desconhecido: {self.motivo_isencao}")
            self.motivo_isencao = c
