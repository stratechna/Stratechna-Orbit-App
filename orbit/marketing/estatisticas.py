"""Os resultados de uma campanha, para o separador «Resultados» do /orbit (03-12-2026, E3 do
docs/PLANO-ESTATISTICAS-EMAIL-MARKETING.md).

D1: as taxas contam sobre os ENTREGUES (avisos do SES, E2). Numa campanha sem avisos de entrega (antes da E2, ou
em simulação) a base é «enviados − devolvidos», e o ecrã di-lo.
D2: as aberturas e os cliques automáticos (Apple MPP, filtros de segurança) ficam fora das taxas e mostram-se à
parte. Os contadores do envio (`aberto_em`, `clicado_em`) já só contam os da pessoa desde a E1.
D9: «Reenviar a quem não abriu» cria uma campanha NOVA em rascunho, com um segmento próprio, que passa pela
aprovação normal.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime

ENVIADOS = ("Enviado", "Devolvido", "Queixa")
FILTROS = {
    "todos": "1=1",
    "abriu": "aberto_em IS NOT NULL",
    "clicou": "clicado_em IS NOT NULL",
    "nao_abriu": "aberto_em IS NULL AND estado = 'Enviado'",
    "saiu": "saiu_em IS NOT NULL",
    "devolveu": "estado IN ('Devolvido', 'Queixa')",
}


def _campanha(campanha: str):
    if not frappe.has_permission("Campanha de Marketing", "read", campanha):
        frappe.throw(_("Sem acesso a esta campanha."), frappe.PermissionError)
    return frappe.get_doc("Campanha de Marketing", campanha)


def _taxa(a, b) -> float | None:
    return round(100.0 * flt(a) / flt(b), 1) if flt(b) else None


def resumo(campanha: str) -> dict:
    r = frappe.db.sql("""SELECT COUNT(*) AS destinatarios,
            SUM(estado IN ('Enviado', 'Devolvido', 'Queixa')) AS enviados,
            SUM(estado = 'Simulado') AS simulados,
            SUM(estado IN ('Na fila')) AS na_fila,
            SUM(estado IN ('Falhou', 'Saltado')) AS falhados,
            SUM(entregue_em IS NOT NULL) AS entregues,
            SUM(estado = 'Devolvido') AS devolvidos, SUM(estado = 'Queixa') AS queixas,
            SUM(aberto_em IS NOT NULL) AS abriram, SUM(COALESCE(aberturas, 0)) AS aberturas,
            SUM(clicado_em IS NOT NULL) AS clicaram, SUM(COALESCE(cliques, 0)) AS cliques,
            SUM(saiu_em IS NOT NULL) AS sairam,
            MIN(enviado_em) AS primeiro, MAX(enviado_em) AS ultimo
        FROM `tabEnvio de Marketing` WHERE campanha = %s""", campanha, as_dict=True)[0]
    n = {k: cint(v) for k, v in r.items() if k not in ("primeiro", "ultimo")}
    automaticas = frappe.db.sql("""SELECT COUNT(DISTINCT ev.envio) FROM `tabEvento de Marketing` ev
        JOIN `tabEnvio de Marketing` e ON e.name = ev.envio
        WHERE ev.campanha = %s AND ev.tipo = 'Abertura' AND ev.automatico = 1 AND e.aberto_em IS NULL""", campanha)[0][0]
    com_avisos = n["entregues"] > 0
    base = n["entregues"] if com_avisos else max(n["enviados"] - n["devolvidos"], 0)
    return {**n, "automaticas": cint(automaticas), "base": base, "base_estimada": not com_avisos,
            "primeiro": r.primeiro, "ultimo": r.ultimo,
            "taxas": {"entrega": _taxa(n["entregues"], n["enviados"]) if com_avisos else None,
                      "abertura": _taxa(n["abriram"], base), "clique": _taxa(n["clicaram"], base),
                      "ctor": _taxa(n["clicaram"], n["abriram"]), "saida": _taxa(n["sairam"], base),
                      "devolucao": _taxa(n["devolvidos"], n["enviados"]), "queixa": _taxa(n["queixas"], n["enviados"])}}


def primeiras_horas(campanha: str, inicio, horas: int = 48) -> list:
    """Aberturas e cliques da pessoa (sem os automáticos), hora a hora desde a 1.ª saída."""
    if not inicio:
        return []
    inicio = get_datetime(inicio)
    linhas = frappe.db.sql("""SELECT tipo, FLOOR(TIMESTAMPDIFF(MINUTE, %s, quando) / 60) AS h, COUNT(*) AS n
        FROM `tabEvento de Marketing` WHERE campanha = %s AND automatico = 0 AND tipo IN ('Abertura', 'Clique')
          AND quando >= %s GROUP BY tipo, h""", (inicio, campanha, inicio), as_dict=True)
    serie = [{"h": h, "aberturas": 0, "cliques": 0} for h in range(horas)]
    for x in linhas:
        h = cint(x.h)
        if 0 <= h < horas:
            serie[h]["aberturas" if x.tipo == "Abertura" else "cliques"] += cint(x.n)
    return serie


def ligacoes(campanha: str) -> list:
    """Cada ligação: quantas pessoas clicaram e quantos cliques (sem os automáticos)."""
    linhas = frappe.db.sql("""SELECT ligacao_indice AS i, MAX(ligacao) AS url, COUNT(DISTINCT envio) AS pessoas,
            COUNT(*) AS cliques FROM `tabEvento de Marketing`
        WHERE campanha = %s AND tipo = 'Clique' AND automatico = 0 GROUP BY ligacao_indice
        ORDER BY pessoas DESC, cliques DESC""", campanha, as_dict=True)
    total = sum(cint(x.pessoas) for x in linhas) or 0
    return [{"i": cint(x.i), "url": x.url, "pessoas": cint(x.pessoas), "cliques": cint(x.cliques),
             "parte": _taxa(x.pessoas, total)} for x in linhas]


def _grupo(campanha: str, campo: str) -> list:
    linhas = frappe.db.sql(f"""SELECT COALESCE(NULLIF({campo}, ''), 'Desconhecido') AS nome,
            COUNT(DISTINCT envio) AS pessoas FROM `tabEvento de Marketing`
        WHERE campanha = %s AND automatico = 0 AND tipo IN ('Abertura', 'Clique')
        GROUP BY nome ORDER BY pessoas DESC LIMIT 12""", campanha, as_dict=True)
    total = sum(cint(x.pessoas) for x in linhas)
    return [{"nome": x.nome, "pessoas": cint(x.pessoas), "parte": _taxa(x.pessoas, total)} for x in linhas]


def mapa(c, cliques: list) -> str:
    """A mensagem com a % de pessoas que clicou em cada ligação, ao lado dela. As ligações ficam inertes."""
    from orbit.marketing import mensagem
    sentinela = "0" * 32
    html = mensagem.compor(c, {"nome": "Maria", "mkt_base_legal": "consentimento"}, token=sentinela)["html"]
    por_indice = {x["i"]: x for x in cliques}
    # o píxel do ensaio não se carrega
    html = re.sub(r'<img[^>]*publico\.aberto[^>]*>', "", html)

    def marca(m):
        i = cint(m.group(2))
        x = por_indice.get(i)
        rotulo = (f'{x["parte"]:.0f} % · {x["pessoas"]}' if x else "0 %")
        cor = "#b20009" if x else "#8a9199"
        return (f'{m.group(1)}#{m.group(3)}<span style="display:inline-block;margin:0 4px;padding:1px 6px;'
                f'border-radius:9px;background:{cor};color:#fff;font:600 11px/16px Arial,sans-serif;'
                f'vertical-align:middle;text-decoration:none">{rotulo}</span>')
    padrao = re.compile(r'(href=")[^"]*t=' + sentinela + r'[^"]*?(?:&amp;|&)i=(\d+)[^"]*(")')
    return padrao.sub(marca, html)


@frappe.whitelist()
def resultados(campanha: str) -> dict:
    c = _campanha(campanha)
    r = resumo(campanha)
    cliques = ligacoes(campanha)
    try:
        html = mapa(c, cliques)
    except Exception:  # noqa: BLE001
        frappe.log_error(title=f"Marketing: mapa de cliques de {campanha}")
        html = None
    return {"resumo": r, "horas": primeiras_horas(campanha, r["primeiro"]), "ligacoes": cliques,
            "dispositivos": _grupo(campanha, "dispositivo"), "programas": _grupo(campanha, "programa"),
            "mapa": html, "estado": c.estado}


@frappe.whitelist()
def pessoas(campanha: str, filtro: str = "todos", inicio: int = 0, quantos: int = 100) -> dict:
    _campanha(campanha)
    onde = FILTROS.get(filtro) or FILTROS["todos"]
    quantos = min(max(cint(quantos), 1), 5000)
    total = frappe.db.sql(f"SELECT COUNT(*) FROM `tabEnvio de Marketing` WHERE campanha = %s AND {onde}", campanha)[0][0]
    linhas = frappe.db.sql(f"""SELECT name, email, nome_destinatario, referencia_doctype, referencia_nome, estado,
            enviado_em, entregue_em, aberto_em, aberturas, clicado_em, cliques, saiu_em, erro
        FROM `tabEnvio de Marketing` WHERE campanha = %s AND {onde}
        ORDER BY COALESCE(clicado_em, aberto_em, enviado_em) DESC LIMIT %s OFFSET %s""",
                           (campanha, quantos, max(cint(inicio), 0)), as_dict=True)
    return {"total": cint(total), "linhas": linhas}


# ── D9: reenviar a quem não abriu ─────────────────────────────────────────────

def _assunto_sugerido(assunto: str) -> str:
    a = (assunto or "").strip()
    if not a:
        return "Ainda vai a tempo"
    return a if a.lower().startswith("ainda vai a tempo") else f"Ainda vai a tempo: {a[0].lower()}{a[1:]}"


@frappe.whitelist(methods=["POST"])
def reenviar_a_quem_nao_abriu(campanha: str) -> dict:
    """Campanha nova em rascunho, igual à original, só para quem a recebeu e não a abriu (segmento próprio)."""
    c = _campanha(campanha)
    if not frappe.has_permission("Campanha de Marketing", "create"):
        frappe.throw(_("Sem permissão para criar campanhas."), frappe.PermissionError)
    if c.estado not in ("Enviada", "A enviar", "Pausada"):
        frappe.throw(_("Só depois de a campanha ter saído."))
    nome_seg = f"Não abriu {c.name}"
    if not frappe.db.exists("Segmento de Marketing", nome_seg):
        frappe.get_doc({"doctype": "Segmento de Marketing", "nome": nome_seg,
                        "regras": [{"regra": "Recebeu e não abriu a campanha", "valor": c.name}]}
                       ).insert(ignore_permissions=True)
    nova = frappe.copy_doc(c)
    for campo in ("estado", "agendar_para", "aprovada_por", "aprovada_em", "enviada_em", "portal_ref", "origem",
                  "destinatarios", "simulada", "enviados", "aberturas", "cliques", "saidas", "falhas"):
        if nova.meta.has_field(campo):
            nova.set(campo, None)
    nova.estado, nova.origem = "Rascunho", "Orbit"
    if nova.meta.has_field("titulo"):
        nova.titulo = f"{c.get('titulo') or c.name} — reenvio a quem não abriu"
    nova.linha_assunto = _assunto_sugerido(c.linha_assunto)
    nova.set("segmentos", [{"segmento": nome_seg}])
    nova.insert()
    nova.add_comment("Comment", f"Reenvio a quem recebeu e não abriu {c.name}. Reveja o assunto antes de "
                                "pedir a aprovação.")
    return {"name": nova.name, "segmento": nome_seg, "assunto": nova.linha_assunto,
            "destinatarios": cint(frappe.db.sql("""SELECT COUNT(*) FROM `tabEnvio de Marketing`
                WHERE campanha = %s AND estado = 'Enviado' AND aberto_em IS NULL""", c.name)[0][0])}
