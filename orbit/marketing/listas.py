"""As listas de envio do Orbit: uma por marca e por público (29-11-2026, docs/PLANO-LISTAS-SEPARADAS-EMAIL-MARKETING.md).

Cada lista é um «Segmento de Marketing» com `lista_modelo` preenchido. O Orbit cria-as a partir das marcas e das lojas
do tenant e mantém as regras de base; quem as usa pode acrescentar regras, mas não as apaga nem lhes tira a base.

| Público | Regras de base (todas) |
|---|---|
| Clientes | é da marca · cliente fora da loja (negócio ganho que não veio de uma encomenda, ou conta do tipo Cliente) |
| Compradores <loja> | é da marca · comprou na loja <site> — uma lista por loja da marca |
| Contactos profissionais | é da marca · base legal b2b · não é cliente fora da loja · não comprou em nenhuma loja |
| Newsletter | é da marca · base legal consentimento |

Assim, numa marca que vende serviços num site e produtos noutro (Stratechna: stratechna.com e stratechna.pt), os
clientes dos serviços e os compradores da loja ficam em listas diferentes, e a mesma pessoa só está nas duas se for as
duas coisas. Sem marcas no tenant, as listas ficam sem a regra da marca e sem o prefixo no nome.

A base legal e a saída continuam a ser decididas por `destinatarios`: uma lista não contorna nada.
"""
from __future__ import annotations

import frappe

from orbit.marketing import destinatarios

CLIENTES, COMPRADORES, PROFISSIONAIS, NEWSLETTER = "clientes", "compradores", "profissionais", "newsletter"
TODOS = "Todos"
NOTA_TODOS = ("Só para consulta: numa conta com várias marcas as campanhas usam as listas de cada marca "
              "(«<Marca> · Clientes», «<Marca> · Compradores …», …).")


def _r(regra: str, valor: str = "", negar: int = 0) -> dict:
    return {"regra": regra, "valor": valor, "negar": negar}


def definicoes(marca: str | None, lojas: list[str], com_regra_da_marca: bool = True) -> list[dict]:
    """As listas de uma marca (ou do tenant sem marcas): chave, nome, descrição e regras de base. Numa conta com uma
    só marca o nome leva-a, mas a regra não (um contacto sem marca também é dela)."""
    pre = f"{marca} · " if marca else ""
    base = [_r("É da marca", marca)] if (marca and com_regra_da_marca) else []
    chave = (marca or "").lower()
    saida = [{"chave": f"{chave}|{CLIENTES}", "publico": CLIENTES, "loja": None, "nome": f"{pre}Clientes",
              "descricao": "Quem já comprou fora da loja online (serviços, propostas, vendas directas) ou tem conta de cliente.",
              "regras": base + [_r("Cliente fora da loja")]}]
    for site in sorted(lojas):
        saida.append({"chave": f"{chave}|{COMPRADORES}|{site}", "publico": COMPRADORES, "loja": site,
                      "nome": f"{pre}Compradores {site}",
                      "descricao": f"Quem comprou na loja online {site}.",
                      "regras": base + [_r("Comprou na loja", site)]})
    saida.append({"chave": f"{chave}|{PROFISSIONAIS}", "publico": PROFISSIONAIS, "loja": None,
                  "nome": f"{pre}Contactos profissionais",
                  "descricao": "Contactos de empresas (base b2b) que ainda não são clientes nem compraram na loja.",
                  "regras": base + [_r("Base legal", "b2b"), _r("Cliente fora da loja", "", 1), _r("Comprou na loja", "", 1)]})
    saida.append({"chave": f"{chave}|{NEWSLETTER}", "publico": NEWSLETTER, "loja": None, "nome": f"{pre}Newsletter",
                  "descricao": "Quem pediu para receber (consentimento com dupla confirmação).",
                  "regras": base + [_r("Base legal", "consentimento")]})
    return saida


def todas() -> list[dict]:
    """Todas as listas que este tenant deve ter, com a marca de cada uma."""
    from orbit.marketing.segmentos import lojas_conhecidas
    marcas = destinatarios.marcas_da_conta()
    lojas = lojas_conhecidas()
    saida = []
    if not marcas:
        for d in definicoes(None, list(lojas)):
            saida.append({**d, "marca": None})
        return saida
    for m in marcas:
        # As lojas da marca; uma loja sem marca conhecida só entra numa conta com uma marca.
        da_marca = [s for s, mk in lojas.items() if mk == m or (not mk and len(marcas) == 1)]
        for d in definicoes(m, da_marca, com_regra_da_marca=len(marcas) > 1):
            saida.append({**d, "marca": m})
    return saida


def _chave(d) -> tuple:
    return (d.get("regra"), (d.get("valor") or "").strip(), int(d.get("negar") or 0))


def _garantir(d: dict) -> str:
    """Cria a lista ou repõe-lhe as regras de base, guardando as que alguém acrescentou."""
    nome = frappe.db.get_value("Segmento de Marketing", {"lista_modelo": d["chave"]}, "name")
    if not nome and frappe.db.exists("Segmento de Marketing", d["nome"]):
        nome = d["nome"]   # já havia um segmento com este nome: passa a ser a lista
    doc = frappe.get_doc("Segmento de Marketing", nome) if nome else frappe.new_doc("Segmento de Marketing")
    base = d["regras"]
    chaves_base = {_chave(x) for x in base}
    extra = [{"regra": x.regra, "valor": x.valor, "negar": x.get("negar") or 0}
             for x in (doc.get("regras") or []) if _chave(x) not in chaves_base]
    desejado = [_chave(x) for x in base + extra]
    actual = [_chave(x) for x in (doc.get("regras") or [])]
    if nome and actual == desejado and doc.get("lista_modelo") == d["chave"] and (doc.get("logica") or "Todas") == "Todas":
        return doc.name
    if not nome:
        doc.nome = d["nome"]
        doc.descricao = d["descricao"]
    doc.lista_modelo = d["chave"]
    doc.logica = "Todas"   # as regras de base só valem juntas
    doc.set("regras", base + extra)
    doc.save(ignore_permissions=True)
    return doc.name


def gerar() -> dict:
    """Cria e mantém as listas de todas as marcas (de hora a hora e a cada migração). Idempotente."""
    if not frappe.db.exists("DocType", "Segmento de Marketing") or \
            not frappe.get_meta("Segmento de Marketing").has_field("lista_modelo"):
        return {"listas": 0}
    feitas = []
    for d in todas():
        try:
            feitas.append(_garantir(d))
        except Exception:  # noqa: BLE001 — uma lista com problema não impede as outras
            frappe.log_error(title=f"Listas de marketing: {d['nome']}")
    if len(destinatarios.marcas_da_conta()) > 1 and frappe.db.exists("Segmento de Marketing", TODOS):
        if frappe.db.get_value("Segmento de Marketing", TODOS, "descricao") != NOTA_TODOS:
            frappe.db.set_value("Segmento de Marketing", TODOS, "descricao", NOTA_TODOS)
    frappe.db.commit()
    return {"listas": len(feitas)}


def para_portal() -> list[dict]:
    """As listas com a marca, o público, a loja e quantos podem receber — para o portal escolher a lista de cada
    proposta. Contadas com a marca da lista, como a campanha as contará."""
    saida, bases = [], {}
    por_chave = {d["chave"]: d for d in todas()}
    for s in frappe.get_all("Segmento de Marketing", filters={"lista_modelo": ("is", "set")},
                            fields=["name", "lista_modelo"]):
        d = por_chave.get(s.lista_modelo)
        if not d:
            continue
        m = d["marca"]
        if m not in bases:
            bases[m] = destinatarios.contactaveis(marca=m)
        saida.append({"nome": s.name, "marca": m, "publico": d["publico"], "loja": d["loja"],
                      "contactaveis": len(destinatarios.do_segmento(s.name, bases[m]))})
    return saida
