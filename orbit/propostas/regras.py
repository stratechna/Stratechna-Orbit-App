"""Regras do Orçamento antes de validar (doc_events Quotation.before_validate).

Corre ANTES do `validate` do ERPNext, que é onde se calculam os totais e o IVA — por isso as linhas de transporte
e montagem que aqui se acrescentam já entram nas contas, na encomenda e na fatura.

As linhas automáticas vão sempre para o FIM da tabela: o ERPNext reconhece uma alternativa pela posição (a linha
logo a seguir à principal), e uma linha de transporte metida no meio partia essa ligação.
"""
import json
import uuid

import frappe
from frappe.utils import add_days, cint, flt

from orbit.propostas.instalar import SERVICOS

_SEM_MODO = "Não incluir"


def antes_de_inserir(doc, method=None):
    """A série tem de estar certa ANTES de o Frappe dar o nome (o nome nasce antes do before_validate)."""
    marca = _marca(doc)
    if marca:
        _serie(doc, marca)


def _serie(doc, marca):
    serie = (marca.get("orbit_serie") or "").strip().upper()
    if not serie:
        return
    opcoes = (frappe.get_meta("Quotation").get_field("naming_series").options or "").split("\n")
    alvo = next((o for o in opcoes if f"-{serie}-" in o), None)
    if alvo:
        doc.naming_series = alvo


def antes_de_validar(doc, method=None):
    if doc.docstatus != 0:
        return
    marca = _marca(doc)
    if marca:
        _aplicar_marca(doc, marca)
    _iva_por_omissao(doc)
    # 07-12-2026 (Vítor): orçamento formal só de serviços — prazo, pagamento e garantia de serviços
    from orbit.propostas.textos_servicos import aplicar as _textos_servicos
    _textos_servicos(doc, marca)
    _caracteristicas(doc)
    _linhas_automaticas(doc)


def _caracteristicas(doc):
    """Linha sem características: as do artigo (as revistas, ou os atributos da loja já com nomes legíveis)."""
    from orbit.propostas.caracteristicas import do_artigo
    for l in doc.items or []:
        if l.get("orbit_de") or (l.get("orbit_caracteristicas") or "").strip() or not l.item_code:
            continue
        if l.item_code in SERVICOS:
            continue
        texto = do_artigo(l.item_code)
        if texto:
            l.orbit_caracteristicas = texto


def _marca(doc):
    if not doc.get("orbit_marca") or not frappe.db.exists("Brand", doc.orbit_marca):
        return None
    return frappe.get_cached_doc("Brand", doc.orbit_marca)


def _aplicar_marca(doc, marca):
    # 25-11-2026: a empresa que fatura a marca (docs/PLANO-ORBIT-VARIAS-EMPRESAS.md)
    from orbit.empresas import da_marca
    empresa = da_marca(marca.name)
    if empresa and doc.company != empresa:
        doc.company = empresa
    if doc.is_new():
        _serie(doc, marca)
        dias = cint(marca.get("orbit_validade_dias")) or 15
        if not doc.valid_till and doc.transaction_date:
            doc.valid_till = add_days(doc.transaction_date, dias)
        for campo in ("orbit_garantia", "orbit_pagamento", "orbit_prazo", "orbit_texto_intro"):
            if not doc.get(campo) and marca.get(campo):
                doc.set(campo, marca.get(campo))
    timbre = f"Timbre {marca.name}"
    if not doc.letter_head and frappe.db.exists("Letter Head", timbre):
        doc.letter_head = timbre
    for linha in doc.items or []:
        if not linha.get("brand") and not linha.get("orbit_de"):
            linha.brand = marca.name


def _iva_por_omissao(doc):
    """Sem impostos escolhidos: o modelo de IVA da empresa, se houver um só (ou o marcado por omissão)."""
    if doc.get("taxes") or doc.get("taxes_and_charges"):
        return
    filtros = {"company": doc.company, "disabled": 0}
    modelos = frappe.get_all("Sales Taxes and Charges Template", filters=filtros, fields=["name", "is_default"])
    # 02-12-2026 (#3/#4): os modelos isentos (com motivo de isenção) só se escolhem à mão
    if frappe.get_meta("Sales Taxes and Charges Template").has_field("orbit_motivo_isencao"):
        isentos = set(frappe.get_all("Sales Taxes and Charges Template",
                                     filters={**filtros, "orbit_motivo_isencao": ["is", "set"]}, pluck="name"))
        modelos = [m for m in modelos if m.name not in isentos]
    escolhido = next((m.name for m in modelos if m.is_default), None) or (modelos[0].name if len(modelos) == 1 else None)
    if not escolhido:
        return
    # 03-12-2026: o modelo é escolhido pelo sistema, por isso lê-se sem a verificação de permissões
    # (o get_taxes_and_charges recusava a quem tem as marcas isoladas por centro de custo, p. ex.
    # comercial@arnox.pt só com «Arnox - JFLDA», porque a linha do modelo tem «Main - JFLDA»).
    from erpnext.controllers.accounts_controller import _get_taxes_and_charges
    doc.taxes_and_charges = escolhido
    cc_pessoa = _centro_custo_da_pessoa()
    for t in _get_taxes_and_charges("Sales Taxes and Charges Template", escolhido) or []:
        if cc_pessoa and t.get("cost_center") and not frappe.has_permission("Cost Center", "read", t.get("cost_center")):
            t["cost_center"] = cc_pessoa
        doc.append("taxes", t)


def _centro_custo_da_pessoa():
    """O centro de custo por omissão da pessoa (restrição de utilizador), se o tiver."""
    if frappe.session.user in ("Administrator", "Guest"):
        return None
    return frappe.db.get_value("User Permission", {"user": frappe.session.user, "allow": "Cost Center"},
                               "for_value", order_by="is_default desc")


def _linhas_automaticas(doc):
    """Refaz as linhas TRANSPORTE/MONTAGEM a partir dos valores de cada produto (ou dos totais)."""
    manuais = [l for l in doc.items or [] if not l.get("orbit_de")]
    for l in manuais:
        if not l.get("orbit_chave"):
            l.orbit_chave = uuid.uuid4().hex[:12]
    modo = doc.get("orbit_transporte_modo") or "Por produto"
    marca = _marca(doc)
    sem_montagem = bool(marca and cint(marca.get("orbit_sem_montagem")))
    novas = []
    if doc.get("orbit_orcamento_formal") and not any(l.item_code not in SERVICOS and frappe.db.get_value("Item", l.item_code, "is_stock_item")
                                                     for l in manuais if l.item_code):
        modo = _SEM_MODO   # 07-12-2026: orçamento formal só de serviços — sem portes de envio
    if modo != _SEM_MODO and portes_da_marca(marca):
        # 30-11-2026: a marca tem a regra de portes da loja — o transporte segue-a (o total do PDF = o do carrinho)
        valor = portes_a_cobrar(doc, marca)
        if valor:
            novas.append(("TRANSPORTE", valor, "regra", "Portes de envio" + (
                f" — {marca.orbit_portes_zona}" if marca.get("orbit_portes_zona") else "")))
        if not sem_montagem and modo == "No total" and flt(doc.get("orbit_montagem_total")) > 0:
            novas.append(("MONTAGEM", flt(doc.orbit_montagem_total), "total", SERVICOS["MONTAGEM"]))
        elif not sem_montagem and modo == "Por produto":
            for l in manuais:
                if not l.is_alternative and l.item_code not in SERVICOS and flt(l.get("orbit_montagem")) > 0:
                    novas.append(("MONTAGEM", flt(l.orbit_montagem), l.orbit_chave,
                                  f"{SERVICOS['MONTAGEM']} — {l.item_name or l.item_code}"))
    elif modo == "Por produto":
        for l in manuais:
            if l.is_alternative or l.item_code in SERVICOS:
                continue   # a alternativa mostra o transporte dela na impressão, mas não soma
            for codigo, valor in (("TRANSPORTE", l.get("orbit_transporte")), ("MONTAGEM", l.get("orbit_montagem"))):
                if codigo == "MONTAGEM" and sem_montagem:
                    continue
                if flt(valor) > 0:
                    novas.append((codigo, flt(valor), l.orbit_chave, f"{SERVICOS[codigo]} — {l.item_name or l.item_code}"))
    elif modo == "No total":
        for codigo, valor in (("TRANSPORTE", doc.get("orbit_transporte_total")),
                              ("MONTAGEM", doc.get("orbit_montagem_total"))):
            if codigo == "MONTAGEM" and sem_montagem:
                continue
            if flt(valor) > 0:
                novas.append((codigo, flt(valor), "total", SERVICOS[codigo]))

    antigas = {(l.item_code, l.orbit_de): l for l in doc.items or [] if l.get("orbit_de")}
    desejadas = {(c, de) for c, _v, de, _d in novas}
    if set(antigas) == desejadas and all(flt(antigas[(c, de)].rate) == v for c, v, de, _d in novas):
        return   # nada mudou: não mexer (evita gravar o documento como alterado)
    doc.set("items", manuais)
    for codigo, valor, de, descricao in novas:
        if not frappe.db.exists("Item", codigo):
            continue
        uom = frappe.db.get_value("Item", codigo, "stock_uom")
        anterior = antigas.get((codigo, de))
        doc.append("items", {
            "item_code": codigo, "item_name": SERVICOS[codigo], "description": descricao, "qty": 1,
            "uom": uom, "stock_uom": uom, "conversion_factor": 1, "rate": valor, "price_list_rate": 0,
            "orbit_de": de, "brand": doc.get("orbit_marca"),
            "item_tax_template": anterior.item_tax_template if anterior else None,
        })
    for i, l in enumerate(doc.items, 1):
        l.idx = i


def portes_da_marca(marca) -> bool:
    return bool(marca and (flt(marca.get("orbit_portes_gratis_acima")) > 0 or flt(marca.get("orbit_portes_valor")) > 0))


def produtos_com_iva(doc) -> float:
    """Os produtos (sem alternativas nem linhas automáticas) com o IVA de cada linha — o que a loja compara com o
    mínimo dos portes grátis."""
    total = 0.0
    for l in doc.items or []:
        if l.get("orbit_de") or l.is_alternative or l.item_code in SERVICOS:
            continue
        total += flt(l.qty) * flt(l.rate) * (1 + taxa_iva(doc, l) / 100)
    return total


def portes_a_cobrar(doc, marca) -> float:
    """0 com os portes grátis (acima do mínimo); senão o valor da marca."""
    minimo = flt(marca.get("orbit_portes_gratis_acima"))
    if minimo and produtos_com_iva(doc) >= minimo:
        return 0.0
    return flt(marca.get("orbit_portes_valor"))


def taxa_iva(doc, linha) -> float:
    """A taxa de IVA de uma linha, para a impressão («1 000,00 € + IVA 23 %»)."""
    try:
        taxas = json.loads(linha.get("item_tax_rate") or "{}")
        if taxas:
            return flt(next(iter(taxas.values())))
    except ValueError:
        pass
    for t in doc.get("taxes") or []:
        if t.charge_type == "On Net Total":
            return flt(t.rate)
    return 0.0
