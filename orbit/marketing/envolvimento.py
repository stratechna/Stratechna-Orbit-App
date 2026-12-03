"""O envolvimento de cada pessoa com o email marketing (03-12-2026, E5 do docs/PLANO-ESTATISTICAS-EMAIL-MARKETING.md).

D8: Activo / Morno / Frio / Nunca abriu, pelos últimos 90 dias e sem as aberturas automáticas (os contadores do envio
já só têm as da pessoa desde a E1). Fica no campo `mkt_envolvimento` do contacto e do lead, refeito todas as noites.
  · Activo: clicou, ou abriu 2 ou mais emails, nos 90 dias
  · Morno: abriu 1 email nos 90 dias
  · Frio: abriu alguma vez, mas não nos 90 dias
  · Nunca abriu: recebeu pelo menos um email e nunca abriu nenhum
  · vazio: nunca recebeu nenhum
"""

import frappe
from frappe.utils import add_days, cint, now_datetime

DIAS = 90


def calcular(emails: list | None = None) -> dict:
    """email (minúsculas) → nível."""
    desde = add_days(now_datetime(), -DIAS)
    filtro, args = "", [desde, desde]
    if emails:
        filtro, args = " AND LOWER(email) IN %s", args + [tuple(e.lower() for e in emails)]
    linhas = frappe.db.sql(f"""SELECT LOWER(email) AS email,
            SUM(aberto_em >= %s) AS abriu90, SUM(clicado_em >= %s) AS clicou90,
            SUM(aberto_em IS NOT NULL) AS abriu
        FROM `tabEnvio de Marketing` WHERE estado IN ('Enviado', 'Devolvido', 'Queixa'){filtro}
        GROUP BY LOWER(email)""", tuple(args), as_dict=True)
    saida = {}
    for x in linhas:
        if cint(x.clicou90) or cint(x.abriu90) >= 2:
            saida[x.email] = "Activo"
        elif cint(x.abriu90) == 1:
            saida[x.email] = "Morno"
        elif cint(x.abriu):
            saida[x.email] = "Frio"
        else:
            saida[x.email] = "Nunca abriu"
    return saida


def actualizar(commit: bool = True) -> dict:
    """De noite: grava o nível em cada contacto e lead (só os que mudam)."""
    niveis = calcular()
    mudou = 0
    if frappe.db.has_column("Contact", "mkt_envolvimento"):
        actual = {}
        for r in frappe.db.sql("""SELECT ce.parent, LOWER(ce.email_id) AS email, c.mkt_envolvimento AS nivel
                FROM `tabContact Email` ce JOIN `tabContact` c ON c.name = ce.parent
                WHERE ce.parenttype = 'Contact'""", as_dict=True):
            novo = niveis.get(r.email) or ""
            # um contacto com vários emails fica com o melhor
            actual[r.parent] = max(actual.get(r.parent, ("", r.nivel or "")), (novo, r.nivel or ""), key=_ordem)
        for nome, (novo, antes) in actual.items():
            if novo != antes:
                frappe.db.set_value("Contact", nome, "mkt_envolvimento", novo or None, update_modified=False)
                mudou += 1
    if frappe.db.exists("DocType", "CRM Lead") and frappe.db.has_column("CRM Lead", "mkt_envolvimento"):
        for r in frappe.db.sql("""SELECT name, LOWER(email) AS email, mkt_envolvimento AS nivel FROM `tabCRM Lead`
                WHERE IFNULL(email, '') != ''""", as_dict=True):
            novo = niveis.get(r.email) or ""
            if novo != (r.nivel or ""):
                frappe.db.set_value("CRM Lead", r.name, "mkt_envolvimento", novo or None, update_modified=False)
                mudou += 1
    if commit:
        frappe.db.commit()
    return {"pessoas": len(niveis), "mudaram": mudou}


_NIVEL = {"Activo": 4, "Morno": 3, "Frio": 2, "Nunca abriu": 1, "": 0}


def _ordem(par):
    return _NIVEL.get(par[0], 0)


def da_pessoa(emails: list) -> list:
    """Os emails de marketing que estas pessoas receberam, com o que fizeram em cada um (para a cronologia do CRM)."""
    emails = [e.lower() for e in emails or [] if e]
    if not emails:
        return []
    envios = frappe.db.sql("""SELECT e.name, e.email, e.estado, e.enviado_em, e.entregue_em, e.aberto_em, e.aberturas,
            e.clicado_em, e.cliques, e.saiu_em, e.campanha, e.automacao,
            COALESCE(c.titulo, c.linha_assunto, a.tipo) AS titulo, c.linha_assunto AS assunto, COALESCE(c.marca, a.marca) AS marca
        FROM `tabEnvio de Marketing` e
        LEFT JOIN `tabCampanha de Marketing` c ON c.name = e.campanha
        LEFT JOIN `tabAutomacao de Marketing` a ON a.name = e.automacao
        WHERE LOWER(e.email) IN %s AND e.estado IN ('Enviado', 'Devolvido', 'Queixa')
        ORDER BY e.enviado_em DESC LIMIT 200""", (tuple(emails),), as_dict=True)
    if not envios:
        return []
    cliques = {}
    for x in frappe.db.sql("""SELECT envio, ligacao FROM `tabEvento de Marketing`
            WHERE envio IN %s AND tipo = 'Clique' AND automatico = 0 GROUP BY envio, ligacao""",
                           (tuple(e.name for e in envios),), as_dict=True):
        cliques.setdefault(x.envio, []).append(x.ligacao)
    saida = []
    for e in envios:
        partes = []
        if e.estado == "Devolvido":
            partes.append("Devolvido")
        elif e.estado == "Queixa":
            partes.append("Marcou como spam")
        elif e.entregue_em:
            partes.append("Entregue")
        if e.aberto_em:
            partes.append("Abriu" + (f" {e.aberturas}×" if cint(e.aberturas) > 1 else ""))
        else:
            partes.append("Não abriu")
        for u in cliques.get(e.name, [])[:5]:
            partes.append("Clicou em " + (u or "").replace("https://", "").replace("http://", ""))
        if e.saiu_em:
            partes.append("Deixou de receber")
        saida.append({"envio": e.name, "campanha": e.campanha, "automacao": e.automacao, "email": e.email,
                      "data": e.enviado_em, "titulo": e.titulo or e.assunto or "Email de marketing",
                      "assunto": e.assunto, "marca": e.marca, "texto": " · ".join(partes),
                      "abriu": bool(e.aberto_em), "clicou": bool(e.clicado_em), "saiu": bool(e.saiu_em)})
    return saida
