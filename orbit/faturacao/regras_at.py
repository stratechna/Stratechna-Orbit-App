"""As regras da AT aplicadas no Orbit ANTES de submeter (21-12-2026, pedido do Vítor: «limitar os módulos de
faturação do Orbit com os mesmos limites do Moloni impostos pela AT»).

Só valem para empresas com uma Ligacao Faturacao activa. O que o programa certificado recusaria é recusado aqui,
com uma mensagem que se percebe — assim nunca fica uma fatura submetida no Orbit que o programa não aceita.

- série da marca (ou da ligação) para o tipo de documento;
- data: não no futuro e nunca anterior ao último documento já enviado na mesma série (numeração sequencial);
- moeda: só euros (o conector não envia outra moeda);
- NIF português válido; sem NIF (Consumidor Final) só abaixo de 1 000 €;
- nota de crédito sempre ligada a uma fatura já emitida no programa;
- fatura-recibo e recibos com o método de pagamento da ligação.
"""
from __future__ import annotations

import frappe
from frappe.utils import flt, getdate, today

from orbit.faturacao.base import CONSUMIDOR_FINAL, limpar_nif, nif_pt_valido

DC = "Documento Certificado"
LIMITE_CONSUMIDOR_FINAL = 1000.0
ENVIADOS = ("Por emitir", "Emitido", "Erro")


def _tipo_da_fatura(doc) -> str:
    from orbit.faturacao.tipos import tipo_fatura   # 24-12-2026 (L3)
    return tipo_fatura(doc)


def serie_de(lig, marca, tipo) -> str:
    from orbit.faturacao.tipos import serie   # 24-12-2026 (L3): com a série base quando o tipo não tem própria
    return serie(lig, marca, tipo)


def _pais_do_cliente(doc) -> str:
    nome = doc.get("customer_address")
    if nome and frappe.db.exists("Address", nome):
        pais = frappe.db.get_value("Address", nome, "country")
        if pais:
            return (frappe.db.get_value("Country", pais, "code") or "pt").upper()
    return "PT"


def _ultima_data(doctype, doc, tipo):
    """A data do último documento da mesma empresa, marca e tipo já entregue ao programa (mesma série)."""
    marca = doc.get("orbit_marca") or ""
    filtro_marca = "and coalesce(d.orbit_marca, '') = %(marca)s" if frappe.get_meta(doctype).has_field("orbit_marca") else ""
    r = frappe.db.sql(f"""select max(d.posting_date) from `tab{doctype}` d
        join `tab{DC}` c on c.documento_tipo = %(dt)s and c.documento = d.name
        where d.company = %(empresa)s and d.docstatus = 1 and d.name != %(nome)s and c.tipo = %(tipo)s
          and c.estado in %(estados)s {filtro_marca}""",
                      {"dt": doctype, "empresa": doc.company, "nome": doc.name or "", "tipo": tipo,
                       "estados": ENVIADOS, "marca": marca})
    return r[0][0] if r and r[0][0] else None


def _data(doctype, doc, tipo, rotulo):
    data = getdate(doc.posting_date)
    if data > getdate(today()):
        frappe.throw(f"A data da {rotulo} ({data:%d-%m-%Y}) não pode ser no futuro: o programa certificado só emite "
                     f"com a data de hoje ou anterior.")
    ultima = _ultima_data(doctype, doc, tipo)
    if ultima and data < getdate(ultima):
        frappe.throw(f"A data da {rotulo} ({data:%d-%m-%Y}) é anterior à do último documento desta série "
                     f"({getdate(ultima):%d-%m-%Y}). A AT exige numeração e datas por ordem: use a data "
                     f"{getdate(ultima):%d-%m-%Y} ou posterior.")


def _cliente(doc, total, rotulo):
    nif_bruto = frappe.db.get_value("Customer", doc.customer, "tax_id") or ""
    pais = _pais_do_cliente(doc)
    nif = limpar_nif(nif_bruto, pais)
    if pais == "PT" and nif and nif != CONSUMIDOR_FINAL and not nif_pt_valido(nif):
        frappe.throw(f"O NIF do cliente «{doc.customer_name or doc.customer}» ({nif_bruto}) não é válido. Corrija-o na "
                     f"ficha do cliente antes de submeter a {rotulo}.")
    if (not nif or nif == CONSUMIDOR_FINAL) and abs(flt(total)) >= LIMITE_CONSUMIDOR_FINAL:
        frappe.throw(f"A {rotulo} tem {abs(flt(total)):.2f} € e o cliente não tem NIF: a AT não aceita documentos a "
                     f"Consumidor Final a partir de {LIMITE_CONSUMIDOR_FINAL:.0f} €. Indique o NIF na ficha do cliente.")


UE = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IT", "LT", "LU", "LV",
      "MT", "NL", "PL", "RO", "SE", "SI", "SK", "PT"}


def _motivos(doc, lig):
    from orbit.faturacao.base import codigo_motivo
    from orbit.faturacao.isencao_artigo import motivo_da_linha
    geral = codigo_motivo(doc.get("orbit_motivo_isencao") or lig.get("motivo_isencao"))
    from orbit.faturacao.emissao import _taxa
    return {codigo_motivo(motivo_da_linha(it)) or geral for it in doc.items if _taxa(doc, it) == 0} - {None, ""}


def _isencao_e_destino(doc, lig, rotulo):
    """M16 (intracomunitária) só para clientes de outro país da UE com NIF; M05 (exportação) só para fora da UE."""
    pais = _pais_do_cliente(doc)
    motivos = _motivos(doc, lig)
    if "M16" in motivos:
        nif = frappe.db.get_value("Customer", doc.customer, "tax_id") or ""
        if pais == "PT" or pais not in UE or not nif:
            frappe.throw(f"A {rotulo} usa a isenção M16 (transmissão intracomunitária), que só vale para clientes com NIF "
                         f"de outro país da UE. O cliente é de {pais}{'' if nif else ', sem NIF'}: escolha o modelo de "
                         f"imposto certo (ex.: «Portugal Tax»).")
    if "M05" in motivos and pais in UE:
        frappe.throw(f"A {rotulo} usa a isenção M05 (exportação), que só vale para destinos fora da UE; o cliente é "
                     f"de {pais}. Escolha o modelo de imposto certo.")


def validar_fatura(doc, lig):
    """Chamado no validate da Sales Invoice quando está a ser SUBMETIDA (docstatus 1)."""
    if doc.get("orbit_do_programa") or doc.flags.get("orbit_do_programa"):
        return
    tipo = _tipo_da_fatura(doc)
    from orbit.faturacao.tipos import ROTULO
    rotulo = ROTULO.get(tipo, "fatura")
    if (doc.get("currency") or "EUR") != "EUR":
        frappe.throw(f"A {rotulo} está em {doc.currency}: o programa certificado ligado só emite em euros.")
    if not serie_de(lig, doc.get("orbit_marca"), tipo):
        marca = doc.get("orbit_marca")
        frappe.throw(f"Não há série para {rotulo} {'da marca «' + marca + '»' if marca else 'sem marca'} na Ligação "
                     f"Faturação de {doc.company}. Escolha a marca do documento ou acrescente a série na ligação.")
    if tipo == "nota_credito":
        if not doc.get("return_against"):
            frappe.throw("A nota de crédito tem de corrigir uma fatura: preencha «Devolução de» com a fatura de origem.")
        if not frappe.db.exists(DC, {"documento_tipo": "Sales Invoice", "documento": doc.return_against,
                                      "estado": "Emitido"}):
            frappe.throw(f"A fatura de origem {doc.return_against} ainda não está emitida no programa certificado: "
                         f"a nota de crédito só se emite depois dela.")
    if tipo == "nota_debito" and doc.get("return_against") and not frappe.db.exists(
            DC, {"documento_tipo": "Sales Invoice", "documento": doc.return_against, "estado": "Emitido"}):
        frappe.throw(f"A fatura {doc.return_against} ainda não está emitida no programa certificado: a nota de débito "
                     f"só se emite depois dela.")
    if tipo in ("fatura_recibo", "fatura_simplificada") and not lig.get("metodo_pagamento_id"):
        frappe.throw(f"Falta o método de pagamento na Ligação Faturação para emitir a {rotulo}.")
    _data("Sales Invoice", doc, tipo, rotulo)
    _cliente(doc, doc.grand_total, rotulo)
    _isencao_e_destino(doc, lig, rotulo)


def validar_guia(doc, lig):
    """Chamado no validate da Delivery Note quando está a ser SUBMETIDA (docstatus 1)."""
    if doc.get("orbit_do_programa") or doc.flags.get("orbit_do_programa") or doc.get("is_return"):
        return
    from orbit.faturacao.tipos import ROTULO, tipo_guia
    tipo = tipo_guia(doc)
    if not serie_de(lig, doc.get("orbit_marca"), tipo):
        frappe.throw(f"Não há série de guias na Ligação Faturação de {doc.company} para esta marca.")
    _data("Delivery Note", doc, tipo, ROTULO[tipo])
    nif = limpar_nif(frappe.db.get_value("Customer", doc.customer, "tax_id") or "", _pais_do_cliente(doc))
    if _pais_do_cliente(doc) == "PT" and nif and nif != CONSUMIDOR_FINAL and not nif_pt_valido(nif):
        frappe.throw(f"O NIF do cliente «{doc.customer_name or doc.customer}» não é válido. Corrija-o antes de submeter a guia.")
