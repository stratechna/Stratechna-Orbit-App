"""Os modelos, desenhados com a marca deste tenant e um texto de exemplo.
Escolhe-se a ver, não pelo nome."""

import frappe

from orbit.marketing import mensagem, modelos


@frappe.whitelist()
def variantes() -> list[dict]:
    """03-12-2026: um separador por site com identidade no portal (Stratechna · stratechna.com, · stratechna.pt,
    MBontime, Webgate…). O primeiro é o da marca que dá nome a este Orbit (orbit.stratechna.com → Stratechna)."""
    casa = mensagem._norm((frappe.local.site or "").removeprefix("orbit."))
    saida = []
    for e in mensagem.marcas_portal():
        marca = mensagem.marca_do_dominio(e["dominio"], e.get("nome")) or e.get("nome") or e["dominio"]
        saida.append({"dominio": e["dominio"], "marca": marca if frappe.db.exists("Brand", marca) else "",
                      "rotulo": f"{marca} · {e['dominio']}", "casa": bool(casa) and mensagem._norm(e["dominio"]) == casa})
    saida.sort(key=lambda v: (not v["casa"], v["rotulo"].lower()))
    return saida


@frappe.whitelist()
def galeria(dominio: str | None = None) -> list[dict]:
    d = mensagem.definicoes()
    ident = mensagem.identidade_do_site(dominio, d) if dominio else mensagem.identidade(d)
    saida = []
    for chave, m in modelos.MODELOS.items():
        html = modelos.gerar(modelos.exemplo(chave), ident, ir=lambda u: u or "#", remover="#",
                             motivo=mensagem.MOTIVO["consentimento"], legal_texto=d.legal_texto or "",
                             assunto=m["nome"], pre_cabecalho=m["para"])
        saida.append({"chave": chave, "nome": m["nome"], "para": m["para"], "html": html,
                      # 04-12-2026: os modelos novos trazem o texto de partida e os blocos para a campanha nova
                      "inicio": modelos.inicio(chave)})
    return saida
