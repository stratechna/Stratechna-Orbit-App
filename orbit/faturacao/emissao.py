"""A emissão no programa certificado, a partir das faturas e dos pagamentos do ERPNext (DP8, C1).

Regras (docs/PLANO-PENDENCIAS-ORBIT-PRIMEIRO.md §10.1):
- Só com uma Ligacao Faturacao ACTIVA para a empresa da fatura. Sem ela, nada muda.
- Submeter uma Sales Invoice NÃO emite nada dentro do submit: cria um Documento Certificado «Por emitir» e põe a
  emissão na fila (C-D1). Uma falha do programa externo não desfaz a fatura nem deixa documentos sem dono.
- O nome da fatura vai como referência no programa: repetir a emissão encontra o documento já criado.
- Em modo Ensaio cria-se um rascunho e apaga-se (ou fica no programa, com «Manter os rascunhos», até o documento ser
  cancelado no Orbit — 30-12-2026); em modo Real o documento é definitivo.
- Uma fatura já emitida não se cancela no ERPNext: corrige-se com nota de crédito (devolução) ou anula-se no
  próprio programa (a leitura de volta traz a anulação).
- Os pagamentos submetidos contra faturas emitidas dão recibos no programa (C-D2).
"""
from __future__ import annotations

import json
import re

import frappe
from frappe.utils import cstr, add_to_date, flt, now_datetime

from orbit.enderecos import para
from orbit.faturacao.base import Cliente, ErroFaturacao, Linha, Pedido, codigo_motivo, opcao_motivo
from orbit.faturacao import ecovalor
from orbit.faturacao.isencao_artigo import motivo_da_linha
from orbit.faturacao.ligacao import adaptador_de, da_empresa

DC = "Documento Certificado"
MAX_TENTATIVAS = 5
RASCUNHO = "Rascunho (ensaio)"
FEITOS = ("Emitido", "Ensaio concluído", RASCUNHO, "Anulado")


# ── ganchos (hooks.py › doc_events) ─────────────────────────────────────────


def series_da_linha(it) -> list[str]:
    """Os números de série de uma linha (campo da linha ou o «Serial and Batch Bundle» que o ERPNext cria ao submeter)."""
    nums = [x.strip() for x in re.split(r"[\n,]+", it.get("serial_no") or "") if x.strip()]
    if not nums and it.get("serial_and_batch_bundle"):
        nums = frappe.get_all("Serial and Batch Entry", filters={"parent": it.serial_and_batch_bundle},
                              pluck="serial_no", order_by="idx asc")
    return [n for n in nums if n]


def _resumo(it) -> str:
    """O resumo da linha no programa certificado. Regra do Vítor (30-12-2026): nos documentos do Moloni um produto só
    leva título, referência, marca, medidas e, se o tiver, o número de série — nunca a descrição.
    A marca é a do fabricante; o fornecedor nunca sai. As linhas de serviço mantêm a descrição, que as identifica."""
    a = frappe.db.get_value("Item", it.item_code, "*", as_dict=True) if it.get("item_code") else None
    if a and a.get("is_stock_item"):
        from orbit.inventario.series_falta import provisorio
        series = [n for n in series_da_linha(it) if not provisorio(n)]
        return " · ".join(x for x in (resumo_do_produto(a), "N.º de série: " + ", ".join(series) if series else "") if x)[:200]
    desc = re.sub(r"<[^>]+>", " ", it.get("description") or "")
    desc = re.sub(r"\s+", " ", desc).strip()
    return desc[:200] if desc != (it.get("item_name") or "").strip() else ""


def resumo_do_produto(a) -> str:
    marca = (a.get("orbit_ficha_marca") or a.get("orbit_fabricante") or "").strip()
    medidas = (a.get("orbit_ficha_medidas") or "").strip()
    if not medidas:   # os artigos do importador têm largura, comprimento (profundidade) e altura em cm
        cm = [flt(a.get(c)) for c in ("orbit_largura", "orbit_comprimento", "orbit_altura")]
        medidas = " x ".join(f"{round(v * 10):d}" for v in cm) if all(v > 0 for v in cm) else ""
    return " · ".join(x for x in (f"Marca: {marca}" if marca else "", f"Medidas: {medidas} mm" if medidas else "") if x)[:200]


def motivo_do_modelo(doc, method=None):
    """Orçamento, encomenda, fatura e guia (before_validate e recálculo do /orbit; 02-12-2026, auditoria #3/#4).

    - As linhas de imposto seguem o modelo escolhido: o ERPNext só as copia do modelo no ecrã antigo (no servidor
      «add_taxes_from_taxes_and_charges_template» está desligado), por isso trocar «Portugal Tax» por «Exportação
      fora da UE — M05» no /orbit deixava os 23 %. Saem as linhas das contas dos OUTROS modelos de venda da empresa
      e entram as do modelo que faltem; linhas manuais de outras contas ficam.
    - O motivo segue o modelo: modelo com motivo → esse motivo (se o documento não tiver nenhum ou tiver o de outro
      modelo); modelo sem motivo → tira o que veio de um modelo isento; um motivo escolhido à mão fica.
    - Um valor antigo só com o código passa a «M05 — Isento artigo 14.º do CIVA»."""
    if not doc.meta.has_field("orbit_motivo_isencao"):
        return
    TPL = "Sales Taxes and Charges Template"
    modelo = doc.get("taxes_and_charges")
    tem_motivo = frappe.get_meta(TPL).has_field("orbit_motivo_isencao")
    if modelo and doc.meta.get_field("taxes_and_charges").options == TPL and frappe.db.exists(TPL, modelo):
        empresa = doc.get("company") or frappe.db.get_value(TPL, modelo, "company")
        outros = frappe.get_all(TPL, filters={"company": empresa, "name": ["!=", modelo]}, pluck="name")
        contas_outros = set(frappe.get_all("Sales Taxes and Charges", filters={"parenttype": TPL, "parent": ["in", outros or [""]]},
                                           pluck="account_head"))
        do_modelo = frappe.get_all("Sales Taxes and Charges", filters={"parenttype": TPL, "parent": modelo},
                                   fields=["charge_type", "account_head", "rate", "description", "included_in_print_rate",
                                           "cost_center", "row_id"], order_by="idx")
        contas_modelo = {r.account_head for r in do_modelo}
        ficam = [t for t in doc.get("taxes") or [] if t.account_head in contas_modelo or t.account_head not in contas_outros]
        ja = {t.account_head for t in ficam}
        if len(ficam) != len(doc.get("taxes") or []) or any(r.account_head not in ja for r in do_modelo):
            doc.set("taxes", [])
            for t in ficam:
                doc.append("taxes", t.as_dict() if hasattr(t, "as_dict") else t)
            for r in do_modelo:
                if r.account_head not in ja:
                    doc.append("taxes", {k: v for k, v in r.items() if v is not None})
        if tem_motivo:
            motivos = set(frappe.get_all(TPL, filters={"company": empresa, "orbit_motivo_isencao": ["is", "set"]},
                                         pluck="orbit_motivo_isencao"))
            dos_modelos = {codigo_motivo(m) for m in motivos}
            deste = frappe.db.get_value(TPL, modelo, "orbit_motivo_isencao")
            actual = codigo_motivo(doc.get("orbit_motivo_isencao"))
            if deste and (not actual or actual in dos_modelos):
                doc.orbit_motivo_isencao = opcao_motivo(deste)
            elif not deste and actual and actual in dos_modelos:
                doc.orbit_motivo_isencao = ""
        if tem_motivo:
            _linhas_seguem_o_modelo(doc, modelo if deste else "")
    if doc.get("orbit_motivo_isencao"):
        doc.orbit_motivo_isencao = opcao_motivo(doc.orbit_motivo_isencao) or doc.orbit_motivo_isencao


def _linhas_seguem_o_modelo(doc, isento: str):
    """28-12-2026: com um modelo isento no documento (M05, M16…), as linhas passam a «IVA venda isento». Desde 23-12
    cada linha traz o «IVA venda 23 %» do grupo de artigos, que ganha ao modelo do documento: uma venda M16 de 1 500 €
    saía a 1 845 €. O modelo que isentou fica em `orbit_iva_isento_por`; ao trocar para um modelo com IVA, as linhas
    voltam à taxa do artigo, excepto as isentas por escolha própria (motivo na linha ou no artigo)."""
    if not doc.meta.has_field("orbit_iva_isento_por") or doc.get("orbit_do_programa") or doc.flags.get("orbit_do_programa") \
            or (doc.get("is_return") and doc.get("return_against")):
        return
    from orbit.faturacao.iva_linha import garantir_modelo
    if isento:
        zero = garantir_modelo(doc.company, 0)
        if not zero:
            return
        for it in doc.get("items") or []:
            if it.get("item_code") and not _modelo_a_zero(it.get("item_tax_template")):
                it.item_tax_template, it.item_tax_rate = zero, None
        doc.orbit_iva_isento_por = isento
    elif doc.get("orbit_iva_isento_por"):
        from erpnext.stock.get_item_details import ItemDetailsCtx, get_item_tax_template
        for it in doc.get("items") or []:
            if it.get("item_code") and _modelo_a_zero(it.get("item_tax_template")) and not motivo_da_linha(it):
                it.item_tax_template = get_item_tax_template(ItemDetailsCtx({
                    "item_code": it.item_code, "company": doc.company, "tax_category": doc.get("tax_category"),
                    "posting_date": doc.get("posting_date"), "transaction_date": doc.get("transaction_date")}),
                    frappe.get_cached_doc("Item", it.item_code))
                it.item_tax_rate = None
        doc.orbit_iva_isento_por = ""


def _modelo_a_zero(modelo) -> bool:
    if not modelo or not frappe.db.exists("Item Tax Template", modelo):
        return False
    t = frappe.get_cached_doc("Item Tax Template", modelo)
    return not t.disabled and bool(t.taxes) and all(flt(x.tax_rate) == 0 for x in t.taxes)


def _preco(it) -> float:
    """O preço unitário que, vezes a quantidade, dá o líquido da linha. Com desconto global o ERPNext arredonda o
    `net_rate` a 2 casas (94,99 € ÷ 3 = 31,66) e o programa somava 1 cêntimo a menos (28-12-2026)."""
    preco, qtd = abs(flt(it.net_rate or it.rate)), abs(flt(it.qty))
    liquido = abs(flt(it.get("net_amount")))
    if qtd and liquido and abs(round(preco * qtd, 2) - round(liquido, 2)) >= 0.005:
        return round(liquido / qtd, 6)
    return preco


def validar_fatura(doc, method=None):
    lig = da_empresa(doc.company)
    if not lig:
        return
    motivo = codigo_motivo(doc.get("orbit_motivo_isencao") or lig.motivo_isencao)
    if not motivo:
        for it in doc.items:
            if _taxa(doc, it) == 0 and not motivo_da_linha(it):
                frappe.throw(f"A linha «{it.item_name}» está sem IVA: indique o motivo de isenção (M01…M99) no "
                             f"campo «Motivo de isenção» — o programa certificado não emite sem ele.")
    if doc.docstatus == 1:   # 21-12-2026: as regras da AT antes de submeter (regras_at.py)
        from orbit.faturacao.regras_at import validar_fatura as regras
        regras(doc, lig)


def validar_guia(doc, method=None):
    if doc.docstatus != 1:
        return
    lig = da_empresa(doc.company)
    if lig:
        from orbit.faturacao.regras_at import validar_guia as regras
        regras(doc, lig)


def ao_submeter_fatura(doc, method=None):
    if doc.get("orbit_do_programa") or doc.flags.get("orbit_do_programa"):
        return   # 25-11: veio do programa certificado (já está lá emitida)
    lig = da_empresa(doc.company)
    if not lig:
        return
    from orbit.faturacao.tipos import tipo_fatura   # 24-12-2026 (L3)
    tipo = tipo_fatura(doc)
    nome = _novo_documento("Sales Invoice", doc.name, lig, tipo)
    doc.db_set("orbit_documento_certificado", nome, update_modified=False)
    frappe.enqueue("orbit.faturacao.emissao.emitir", queue="short", documento=nome, enqueue_after_commit=True)


def ao_submeter_guia(doc, method=None):
    """25-11-2026: a guia de transporte segue para o programa certificado, que a comunica à AT."""
    if doc.get("orbit_do_programa") or doc.flags.get("orbit_do_programa"):
        return
    lig = da_empresa(doc.company)
    if not lig or doc.get("is_return"):
        return
    from orbit.faturacao.tipos import tipo_guia   # 24-12-2026 (L3): guia de transporte ou de remessa
    nome = _novo_documento("Delivery Note", doc.name, lig, tipo_guia(doc))
    if frappe.get_meta("Delivery Note").has_field("orbit_documento_certificado"):
        doc.db_set("orbit_documento_certificado", nome, update_modified=False)
    frappe.enqueue("orbit.faturacao.emissao.emitir", queue="short", documento=nome, enqueue_after_commit=True)


def antes_de_cancelar_guia(doc, method=None):
    n = frappe.db.get_value(DC, {"documento_tipo": "Delivery Note", "documento": doc.name, "estado": "Emitido"}, "numero")
    if n is not None:
        frappe.throw(f"Esta guia já foi comunicada pelo programa certificado ({n or 'sem número'}). Anule-a no "
                     f"programa — a anulação chega ao Orbit sozinha.")
    _apagar_rascunho_do_ensaio("Delivery Note", doc.name)


def _apagar_rascunho_do_ensaio(doctype, nome):
    """30-12-2026: cancelar no Orbit um documento de ensaio apaga o rascunho que ficou no programa. Se alguém o fechou
    lá, já é um documento fiscal e o Orbit não cancela; se já lá não está, segue."""
    dc = frappe.db.get_value(DC, {"documento_tipo": doctype, "documento": nome, "estado": RASCUNHO},
                             ["name", "tipo", "id_externo", "company"], as_dict=True)
    if not dc:
        return
    from orbit.faturacao.ligacao import DT
    lig = frappe.db.get_value(DT, {"company": dc.company}, "name")
    if lig and dc.id_externo:
        try:
            adaptador_de(frappe.get_doc(DT, lig)).apagar_rascunho(dc.tipo, dc.id_externo)
        except ErroFaturacao as e:
            if "não existe" not in str(e):
                frappe.throw(f"Não foi possível apagar o rascunho deste documento no programa certificado: {e}")
    frappe.db.set_value(DC, dc.name, {"estado": "Anulado", "erro": "Ensaio cancelado no Orbit — rascunho apagado no programa."})


def antes_de_cancelar_fatura(doc, method=None):
    nome = frappe.db.get_value(DC, {"documento_tipo": "Sales Invoice", "documento": doc.name,
                                     "estado": "Emitido"}, "numero")
    if nome is not None:
        frappe.throw(f"Esta fatura já foi emitida no programa certificado ({nome or 'sem número'}). Não se "
                     f"cancela no Orbit: emita uma nota de crédito (devolução) ou anule-a no programa — a anulação "
                     f"chega ao Orbit sozinha.")
    _apagar_rascunho_do_ensaio("Sales Invoice", doc.name)


def antes_de_cancelar_pagamento(doc, method=None):
    """21-12-2026: um recibo já emitido no programa não se cancela no Orbit (ficariam diferentes)."""
    n = frappe.db.get_value(DC, {"documento_tipo": "Payment Entry", "documento": doc.name, "estado": "Emitido"}, "numero")
    if n is not None:
        frappe.throw(f"Este recibo já foi emitido no programa certificado ({n or 'sem número'}). Anule-o no programa "
                     f"— a anulação chega ao Orbit — ou, se o dinheiro foi devolvido, emita a nota de crédito da fatura.")


def ao_submeter_pagamento(doc, method=None):
    lig = da_empresa(doc.company)
    if not lig or doc.payment_type != "Receive":
        return
    tem = any(r.reference_doctype == "Sales Invoice" and frappe.db.exists(
        DC, {"documento_tipo": "Sales Invoice", "documento": r.reference_name, "estado": "Emitido",
             "tipo": "fatura"}) for r in doc.references)
    if not tem:
        return
    nome = _novo_documento("Payment Entry", doc.name, lig, "recibo")
    doc.db_set("orbit_documento_certificado", nome, update_modified=False)
    frappe.enqueue("orbit.faturacao.emissao.emitir", queue="short", documento=nome, enqueue_after_commit=True)


# ── fila ────────────────────────────────────────────────────────────────────

def _novo_documento(doctype, nome, lig, tipo) -> str:
    ja = frappe.db.get_value(DC, {"documento_tipo": doctype, "documento": nome}, "name")
    if ja:
        return ja
    d = frappe.get_doc({"doctype": DC, "documento_tipo": doctype, "documento": nome, "company": lig.company,
                        "programa": lig.programa, "tipo": tipo, "estado": "Por emitir", "modo": lig.modo})
    d.insert(ignore_permissions=True)
    return d.name


def emitir(documento: str):
    dc = frappe.get_doc(DC, documento)
    if dc.estado in FEITOS:
        return
    lig = da_empresa(dc.company)
    if not lig:
        return
    ad = adaptador_de(lig)
    ensaio = lig.modo != "Real"
    if frappe.db.get_value(dc.documento_tipo, dc.documento, "docstatus") != 1:
        _cancelado_antes(dc, ad, lig)   # 21-12-2026 (L1): cancelado no Orbit enquanto esperava — não se emite
        return
    try:
        if dc.tipo == "recibo":
            res = _emitir_recibo(dc, ad, ensaio)
        elif dc.documento_tipo == "Delivery Note":
            dn = frappe.get_doc("Delivery Note", dc.documento)
            pedido = pedido_da_guia(dn, lig, rascunho=ensaio)
            res = ad.emitir(pedido)
            _guardar_ids(dn, pedido)
        else:
            si = frappe.get_doc("Sales Invoice", dc.documento)
            pedido = pedido_da_fatura(si, lig, rascunho=ensaio)
            res = ad.emitir(pedido)
            _guardar_ids(si, pedido)
        dc.id_externo, dc.numero, dc.atcud = res.id_externo, res.numero, res.atcud
        dc.total, dc.resposta, dc.erro = res.total, json.dumps(res.bruto, default=str), ""
        dc.data = (res.bruto or {}).get("date", "")[:10] or None
        dc.modo = lig.modo
        if ensaio:
            if res.estado == "rascunho" and lig.get("manter_rascunhos") and dc.tipo != "recibo":
                dc.estado, dc.numero, dc.atcud = RASCUNHO, "", ""   # o número de um rascunho é «série/-1»
            else:
                if res.estado == "rascunho":
                    ad.apagar_rascunho(dc.tipo, res.id_externo)
                dc.estado = "Ensaio concluído"
        else:
            dc.estado = "Anulado" if res.estado == "anulado" else "Emitido"
            dc.save(ignore_permissions=True)
            frappe.db.commit()   # emitido é emitido: nada do que vem a seguir o pode desfazer
            # 21-12-2026 (L5): o PDF certificado fica anexado ao documento e o ATCUD na fatura; se o programa não
            # o der já, o trabalho de 15 em 15 min tenta outra vez (pdf.em_falta)
            from orbit.faturacao import pdf as pdfs
            pdfs.copiar_atcud(dc)
            try:
                pdfs.anexar(dc, ad)
            except Exception:  # noqa: BLE001
                frappe.log_error(frappe.get_traceback(), f"Orbit faturação — PDF de {dc.name}")
            if dc.documento_tipo == "Sales Invoice":
                frappe.db.set_value("Sales Invoice", dc.documento, "orbit_numero_certificado", res.numero,
                                    update_modified=False)
            elif dc.documento_tipo == "Delivery Note":
                codigo_at = (res.bruto or {}).get("transport_code") or (res.bruto or {}).get("at_code") or ""
                for campo, valor in (("orbit_numero_certificado", res.numero), ("orbit_codigo_at", codigo_at)):
                    if frappe.get_meta("Delivery Note").has_field(campo):
                        frappe.db.set_value("Delivery Note", dc.documento, campo, valor, update_modified=False)
        dc.save(ignore_permissions=True)
    except ErroFaturacao as e:
        dc.reload()
        dc.tentativas = (dc.tentativas or 0) + 1
        dc.erro = str(e)[:1000]
        dc.estado = "Erro" if (e.permanente or dc.tentativas >= MAX_TENTATIVAS) else "Por emitir"
        if e.resposta is not None:
            dc.resposta = json.dumps(e.resposta, default=str)[:20000]
        dc.save(ignore_permissions=True)
        lig.db_set("ultimo_erro", f"{now_datetime():%Y-%m-%d %H:%M} {dc.name}: {e}"[:1000], update_modified=False)
        if dc.estado == "Erro":   # 09-12-2026 (F3): desistiu-se — alguém tem de olhar (uma vez por documento)
            from orbit.avisos_erros import avisar
            avisar(f"emissao:{dc.name}", f"Faturação: {dc.documento} não foi emitido no programa certificado",
                   f"{dc.documento_tipo} {dc.documento} ({dc.tentativas} tentativas): {e}",
                   para(dc.documento_tipo, dc.documento), "faturacao")
    frappe.db.commit()


def _cancelado_antes(dc, ad, lig):
    """L1: o documento do Orbit foi cancelado (ou voltou a rascunho) antes de ser emitido. Por segurança confirma-se
    que o programa não o gravou numa tentativa anterior cuja resposta se perdeu."""
    no_programa = None
    procurar = getattr(ad, "_procurar_por_referencia", None)
    if procurar and dc.tipo != "recibo":
        try:
            no_programa = procurar(dc.tipo, dc.documento)
        except ErroFaturacao:
            no_programa = None
    if no_programa and int(no_programa.get("status") or 0) == 1:
        dc.id_externo = str(no_programa.get("document_id"))
        dc.estado, dc.erro = "Emitido", ("ATENÇÃO: cancelado no Orbit, mas já estava emitido no programa — "
                                         "emita uma nota de crédito ou anule-o no programa.")
        dc.save(ignore_permissions=True)
        from orbit.avisos_erros import avisar
        avisar(f"cancelado:{dc.name}", f"Faturação: {dc.documento} foi cancelado no Orbit mas está emitido no programa",
               dc.erro, para(dc.documento_tipo, dc.documento), "faturacao")
    else:
        dc.estado, dc.erro = "Anulado", "Cancelado no Orbit antes de ser emitido — nada foi enviado ao programa."
        dc.save(ignore_permissions=True)
    frappe.db.commit()


ORDEM_TIPO = {"guia": 0, "guia_remessa": 0, "fatura": 1, "fatura_recibo": 1, "fatura_simplificada": 1, "nota_debito": 2,
              "nota_credito": 2, "recibo": 3}


def emitir_em_ordem(nomes: list):
    """21-12-2026 (L3): emite, um a um e por ordem de data, os documentos submetidos durante o Ensaio."""
    for nome in nomes:
        emitir(nome)
        if frappe.db.get_value(DC, nome, "estado") in ("Erro", "Por emitir"):
            break   # a ordem da série não pode saltar um documento: pára no primeiro que falha


def _emitir_recibo(dc, ad, ensaio):
    pe = frappe.get_doc("Payment Entry", dc.documento)
    documentos, cliente_id, marca = [], None, None
    for r in pe.references:
        if r.reference_doctype != "Sales Invoice":
            continue
        f = frappe.db.get_value(DC, {"documento_tipo": "Sales Invoice", "documento": r.reference_name,
                                      "estado": "Emitido", "tipo": "fatura"}, ["id_externo"], as_dict=True)
        if f:
            documentos.append((f.id_externo, flt(r.allocated_amount)))
            marca = marca or frappe.db.get_value("Sales Invoice", r.reference_name, "orbit_marca")
            cliente_id = cliente_id or _id_de("Customer", pe.party, ad.nome)
    if not documentos:
        raise ErroFaturacao("o pagamento não está ligado a nenhuma fatura emitida no programa")
    if not cliente_id:
        raise ErroFaturacao(f"o cliente {pe.party} ainda não tem ficha no programa")
    # 23-12-2026 (L1): as linhas de pagamento e o desconto financeiro do recibo; pago = conciliado − desconto
    from orbit.faturacao.recibos import pagamentos_para_programa
    conciliado = sum(v for _, v in documentos)
    desconto = flt(pe.get("orbit_desconto_financeiro"))
    return ad.registar_pagamento(cliente_id, str(pe.posting_date), conciliado, documentos,
                                 referencia=pe.name, notas=pe.get("remarks") or "", rascunho=ensaio,
                                 series=series_da_marca(da_empresa(dc.company), marca),
                                 pagamentos=pagamentos_para_programa(pe), desconto=desconto,
                                 pago=round(conciliado - desconto, 2))


def periodico():
    """De 15 em 15 min: volta a tentar o que ficou por emitir e lê do programa as anulações."""
    if not frappe.db.table_exists("Documento Certificado"):
        return
    limite = add_to_date(now_datetime(), minutes=-10)
    for nome in frappe.get_all(DC, filters={"estado": "Por emitir", "modified": ["<", limite],
                                            "tentativas": ["<", MAX_TENTATIVAS]}, pluck="name", limit=50):
        frappe.enqueue("orbit.faturacao.emissao.emitir", queue="short", documento=nome)
    for lig_nome in frappe.get_all("Ligacao Faturacao", filters={"activa": 1, "modo": "Real"}, pluck="name"):
        lig = frappe.get_doc("Ligacao Faturacao", lig_nome)
        desde = str(lig.ultima_leitura or add_to_date(now_datetime(), days=-2))[:19]
        agora = now_datetime()
        try:
            mudados = adaptador_de(lig).alterados_desde(desde)
        except ErroFaturacao as e:
            lig.db_set("ultimo_erro", f"leitura de volta: {e}"[:1000], update_modified=False)
            from orbit.avisos_erros import avisar
            avisar(f"leitura:{lig_nome}", f"Faturação: não foi possível ler as anulações do programa ({lig_nome})",
                   str(e), para("Ligacao Faturacao", lig_nome), "faturacao")
            continue
        for r in mudados:
            nome = frappe.db.get_value(DC, {"programa": lig.programa, "id_externo": r.id_externo,
                                            "company": lig.company}, "name")
            if nome and r.estado == "anulado":
                frappe.db.set_value(DC, nome, "estado", "Anulado")
        lig.db_set("ultima_leitura", agora, update_modified=False)
    frappe.db.commit()
    from orbit.faturacao.pdf import em_falta
    em_falta()   # 21-12-2026 (L5): PDF certificado que ainda não ficou anexado


# ── da fatura do ERPNext para o pedido ──────────────────────────────────────

def _com_textos_eco(doc, notas) -> str:
    """As observações com os textos obrigatórios das taxas ambientais usadas (entidade gestora, n.º de registo…) e,
    no Consumidor Final, o nome e a morada escritos no documento (o Moloni não os aceita na ficha do documento)."""
    t = ecovalor.textos(doc)
    n = (notas or "").strip()
    if doc.get("orbit_cf_nome") or doc.get("orbit_cf_morada"):
        cf = ", ".join(x for x in (cstr(doc.get("orbit_cf_nome")).strip(), " ".join(cstr(doc.get("orbit_cf_morada")).split()),
                                   " ".join(x for x in (doc.get("orbit_cf_cp"), doc.get("orbit_cf_localidade")) if x)) if x)
        if cf and cf not in n:
            n = ("Cliente: " + cf + "\n" + n).strip()
    if t and t not in n:
        n = (n + "\n" + t).strip()
    return n[:1000]


def _eco(doc, it) -> dict:
    """As taxas ambientais da linha (23-12-2026): uma ecotaxa por fluxo e a soma."""
    d = ecovalor.da_linha(doc, it)
    return {"ecotaxas": d, "ecovalor": round(sum(d.values()), 4)}


def _taxa(si, it) -> float:
    """A percentagem de IVA de uma linha: do modelo de imposto do artigo, senão dos impostos da fatura sobre o
    total líquido."""
    eco = ecovalor.contas(si.company) if si.get("company") else {}   # as taxas ambientais não são IVA (22/23-12)
    if it.get("item_tax_rate"):
        try:
            taxas = {k: v for k, v in (json.loads(it.item_tax_rate) or {}).items() if k not in eco}
            if taxas:
                return round(sum(flt(v) for v in taxas.values()), 2)
        except ValueError:
            pass
    idx_eco = {str(x.idx) for x in (si.get("taxes") or []) if x.account_head in eco}
    return round(sum(flt(t.rate) for t in (si.get("taxes") or []) if t.account_head not in eco and (
        t.charge_type == "On Net Total" or (t.charge_type == "On Previous Row Total" and str(t.row_id) in idx_eco))), 2)


def _ids(doctype, nome) -> dict:
    try:
        return json.loads(frappe.db.get_value(doctype, nome, "orbit_fat_ids") or "{}")
    except ValueError:
        return {}


def _id_de(doctype, nome, programa):
    return _ids(doctype, nome).get(programa)


def _guardar_ids(si, pedido):
    lig_programa = frappe.db.get_value(DC, {"documento_tipo": "Sales Invoice", "documento": si.name}, "programa")
    # o adaptador deixa no pedido os ids que resolveu; guardam-se na ficha para não voltar a procurar
    for doctype, nome, idx in [("Customer", si.customer, pedido.cliente.id_externo)] + \
            [("Item", l.codigo, l.id_externo) for l in pedido.linhas]:
        if idx and lig_programa:
            ids = _ids(doctype, nome)
            if ids.get(lig_programa) != idx:
                ids[lig_programa] = idx
                frappe.db.set_value(doctype, nome, "orbit_fat_ids", json.dumps(ids), update_modified=False)


def series_da_marca(lig, marca) -> dict | None:
    """25-11-2026: as séries da marca na ligação (Templates de Identificação do Moloni); sem linha = as da ligação."""
    if not marca:
        return None
    for l in lig.get("series_marca") or []:
        if l.marca == marca:
            return {t: l.get(f"serie_{t}") for t in ("fatura", "fatura_recibo", "fatura_simplificada", "nota_debito", "nota_credito",
                                                       "recibo", "guia", "guia_remessa", "proforma")
                    if l.get(f"serie_{t}")}
    return None


def pedido_da_fatura(si, lig, rascunho: bool) -> Pedido:
    cust = frappe.get_doc("Customer", si.customer)
    morada = frappe.get_doc("Address", si.customer_address) if si.get("customer_address") else None
    pais = "PT"
    if morada and morada.country:
        pais = (frappe.db.get_value("Country", morada.country, "code") or "pt").upper()
    cliente = Cliente(nome=si.customer_name or cust.customer_name, nif=cust.get("tax_id") or "",
                      email=si.get("contact_email") or "", pais=pais,
                      morada=(morada.address_line1 + (" " + morada.address_line2 if morada.address_line2 else ""))
                      if morada else "", cidade=morada.city if morada else "",
                      codigo_postal=morada.pincode if morada else "",
                      id_externo=_id_de("Customer", si.customer, lig.programa))
    motivo = codigo_motivo(si.get("orbit_motivo_isencao") or lig.motivo_isencao)
    linhas = []
    for it in si.items:
        taxa = _taxa(si, it)
        linhas.append(Linha(codigo=it.item_code, nome=it.item_name, quantidade=abs(flt(it.qty)),
                            preco_unitario=_preco(it), taxa_iva=taxa,
                            motivo_isencao=(motivo_da_linha(it) or motivo) if taxa == 0 else "", resumo=_resumo(it),
                            servico=not frappe.db.get_value("Item", it.item_code, "is_stock_item"),
                            id_externo=_id_de("Item", it.item_code, lig.programa), **_eco(si, it)))
    from orbit.faturacao import tipos as T_   # 24-12-2026 (L3)
    tipo = T_.tipo_fatura(si)
    origem, origem_valor = None, 0.0
    if tipo == "nota_debito":
        origem = frappe.db.get_value(DC, {"documento_tipo": "Sales Invoice", "documento": si.return_against,
                                           "estado": "Emitido"}, "id_externo")
        if not origem:
            raise ErroFaturacao(f"a fatura {si.return_against} da nota de débito não está emitida no programa certificado")
        origem_valor = abs(flt(si.grand_total))
    if tipo == "nota_credito":
        origem = frappe.db.get_value(DC, {"documento_tipo": "Sales Invoice", "documento": si.return_against,
                                           "estado": "Emitido"}, "id_externo")
        if not origem:
            raise ErroFaturacao(f"a fatura de origem {si.return_against} não está emitida no programa certificado")
        origem_valor = abs(flt(si.grand_total))
    associados = []
    if tipo not in ("nota_credito", "nota_debito"):
        if si.get("orbit_proforma_id"):
            associados.append((si.orbit_proforma_id, flt(si.get("orbit_proforma_valor")) or flt(si.grand_total)))
        guias = {it.get("delivery_note") for it in si.items if it.get("delivery_note")}
        guias |= {o.split("|", 1)[1] for o in (si.get("orbit_origens") or "").splitlines() if o.startswith("Delivery Note|")}
        for g in guias:
            d = frappe.db.get_value(DC, {"documento_tipo": "Delivery Note", "documento": g, "estado": "Emitido"},
                                    ["id_externo", "total"], as_dict=True)
            if d and d.id_externo:
                associados.append((d.id_externo, flt(d.total)))
    return Pedido(series=series_da_marca(lig, si.get("orbit_marca")), associados=associados or None, tipo=tipo, referencia=si.name, data=str(si.posting_date), vencimento=str(si.due_date or si.posting_date),
                  cliente=cliente, linhas=linhas, notas=_com_textos_eco(si, si.get("remarks") if si.get("remarks") != "No Remarks" else ""),
                  rascunho=rascunho, origem_id_externo=origem, origem_valor=origem_valor,
                  motivo=si.get("orbit_motivo_nc") or "",
                  # 23-12-2026: a fatura que acompanha a mercadoria leva o transporte, como a guia
                  transporte=_transporte_fatura(si, tipo), referencia_cliente=si.get("po_no") or "",
                  pagamentos=T_.pagamentos_do_documento(si) if tipo in T_.COM_PAGAMENTOS else None)


def _transporte_fatura(si, tipo):
    if tipo not in ("fatura", "fatura_recibo") or not si.get("orbit_transporte"):
        return None
    from orbit.faturacao import transporte as T
    return T.para_o_programa(si)


# ── guias de transporte e pró-formas (25-11-2026) ─────────────────────────────────────────────────────────────
def _morada(nome):
    if not nome or not frappe.db.exists("Address", nome):
        return {}
    a = frappe.get_doc("Address", nome)
    pais = (frappe.db.get_value("Country", a.country, "code") or "pt").upper() if a.country else "PT"
    return {"morada": " ".join(x for x in [a.address_line1, a.address_line2] if x), "cidade": a.city or "",
            "cp": a.pincode or "", "pais": pais}


def pedido_da_guia(dn, lig, rascunho: bool) -> Pedido:
    cust = frappe.get_doc("Customer", dn.customer)
    dest = _morada(dn.get("shipping_address_name") or dn.get("customer_address"))
    from orbit.faturacao import transporte as T   # 23-12-2026: locais escritos na guia, senão armazém/empresa e cliente
    transp = T.para_o_programa(dn)
    cliente = Cliente(nome=dn.customer_name or cust.customer_name, nif=cust.get("tax_id") or "", pais=dest.get("pais", "PT"),
                      morada=dest.get("morada", ""), cidade=dest.get("cidade", ""), codigo_postal=dest.get("cp", ""),
                      id_externo=_id_de("Customer", dn.customer, lig.programa))
    linhas = [Linha(codigo=it.item_code, nome=it.item_name, quantidade=abs(flt(it.qty)),
                    preco_unitario=_preco(it), taxa_iva=_taxa(dn, it),
                    motivo_isencao=motivo_da_linha(it) or codigo_motivo(dn.get("orbit_motivo_isencao") or lig.motivo_isencao),
                    resumo=_resumo(it), servico=not frappe.db.get_value("Item", it.item_code, "is_stock_item"),
                    id_externo=_id_de("Item", it.item_code, lig.programa), **_eco(dn, it)) for it in dn.items]
    from orbit.faturacao.tipos import tipo_guia
    return Pedido(tipo=tipo_guia(dn), referencia=dn.name, data=str(dn.posting_date), vencimento=str(dn.posting_date),
                  cliente=cliente, linhas=linhas, rascunho=rascunho, series=series_da_marca(lig, dn.get("orbit_marca")),
                  notas=_com_textos_eco(dn, dn.get("instructions")),
                  transporte=transp, referencia_cliente=dn.get("po_no") or "")


def emitir_proforma_certificada(si):
    """A pró-forma no programa certificado (não fiscal). Sem ligação activa não faz nada. Em ensaio, o rascunho
    criado é apagado logo a seguir, como nas faturas."""
    lig = da_empresa(si.company)
    if not lig:
        return None
    ad = adaptador_de(lig)
    ensaio = lig.modo != "Real"
    pedido = pedido_da_fatura(si, lig, rascunho=ensaio)
    pedido.tipo, pedido.associados = "proforma", None
    pedido.referencia = si.get("orbit_proforma_numero") or si.name
    res = ad.emitir(pedido)
    _guardar_ids(si, pedido)
    if ensaio:
        if res.estado == "rascunho":
            ad.apagar_rascunho("proforma", res.id_externo)
        return {"ensaio": True, "numero": res.numero}
    pdf = None
    try:
        pdf = ad.obter_pdf("proforma", res.id_externo)
    except ErroFaturacao:
        pass
    if frappe.get_meta("Sales Invoice").has_field("orbit_proforma_id"):
        si.db_set("orbit_proforma_id", res.id_externo, update_modified=False)
    return {"numero": res.numero, "id": res.id_externo, "pdf": pdf}
