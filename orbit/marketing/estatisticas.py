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
            SUM(estado IN ('Na fila', 'Em espera')) AS na_fila,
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
            "mapa": html, "estado": c.estado, "receita": _receita_campanha(campanha), "ab": _ab(c)}


def _ab(c) -> dict | None:
    """E8: o teste A/B da campanha, com os números de cada assunto."""
    if not c.get("ab_estado"):
        return None
    from orbit.marketing import ab
    return {"estado": c.ab_estado, "vencedor": c.get("ab_vencedor"), "resultado": c.get("ab_resultado"),
            "decidir_em": c.get("ab_decidir_em"), "criterio": c.get("ab_criterio") or "Aberturas",
            "assuntos": {"A": c.linha_assunto, "B": c.get("ab_assunto_b")}, "contas": ab.contas_por_variante(c.name)}


def _receita_campanha(campanha: str) -> dict:
    try:
        from orbit.marketing import receita
        return receita.da_campanha(campanha)
    except Exception:  # noqa: BLE001
        frappe.log_error(title=f"Marketing: receita de {campanha}")
        return {"encomendas": 0, "valor": 0.0, "lista": [], "ligada": False}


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


# ── E4: painel do Marketing ──────────────────────────────────────────────────

_SOMAS = """COUNT(*) AS destinatarios,
            SUM(e.estado IN ('Enviado', 'Devolvido', 'Queixa')) AS enviados,
            SUM(e.entregue_em IS NOT NULL) AS entregues,
            SUM(e.estado = 'Devolvido') AS devolvidos, SUM(e.estado = 'Queixa') AS queixas,
            SUM(e.aberto_em IS NOT NULL) AS abriram, SUM(e.clicado_em IS NOT NULL) AS clicaram,
            SUM(e.saiu_em IS NOT NULL) AS sairam"""


def _de_marca(marca: str | None) -> tuple[str, tuple]:
    """Filtro dos envios pela marca da campanha ou da automação de onde saíram."""
    if not marca:
        return "", ()
    return """ AND (c.marca = %s OR a.marca = %s)""", (marca, marca)


def _com_taxas(n: dict) -> dict:
    n = {k: (cint(v) if k not in ("mes", "name", "titulo", "marca", "tipo", "enviada_em", "estado") else v)
         for k, v in n.items()}
    base = n["entregues"] if n.get("entregues") else max(n.get("enviados", 0) - n.get("devolvidos", 0), 0)
    n["taxas"] = {"abertura": _taxa(n.get("abriram"), base), "clique": _taxa(n.get("clicaram"), base),
                  "ctor": _taxa(n.get("clicaram"), n.get("abriram")), "saida": _taxa(n.get("sairam"), base),
                  "devolucao": _taxa(n.get("devolvidos"), n.get("enviados"))}
    n["base_estimada"] = not n.get("entregues")
    return n


@frappe.whitelist()
def painel(dias: int = 30, marca: str | None = None) -> dict:
    if not frappe.has_permission("Campanha de Marketing", "read"):
        frappe.throw(_("Sem acesso ao Marketing."), frappe.PermissionError)
    dias = cint(dias) if cint(dias) in (7, 30, 90, 365) else 30
    marca = marca or None
    filtro, args = _de_marca(marca)
    junta = """FROM `tabEnvio de Marketing` e
        LEFT JOIN `tabCampanha de Marketing` c ON c.name = e.campanha
        LEFT JOIN `tabAutomacao de Marketing` a ON a.name = e.automacao"""

    def periodo(desde, ate=None):
        onde = "e.enviado_em >= %s" + (" AND e.enviado_em < %s" if ate else "")
        r = frappe.db.sql(f"SELECT {_SOMAS} {junta} WHERE {onde}{filtro}",
                          ((desde, ate) if ate else (desde,)) + args, as_dict=True)[0]
        return _com_taxas(r)
    from frappe.utils import add_days, add_months, get_first_day, now_datetime
    agora = now_datetime()
    actual = periodo(add_days(agora, -dias))
    anterior = periodo(add_days(agora, -2 * dias), add_days(agora, -dias))
    actual["automaticas"] = cint(frappe.db.sql(f"""SELECT COUNT(DISTINCT ev.envio) FROM `tabEvento de Marketing` ev
        JOIN `tabEnvio de Marketing` e ON e.name = ev.envio
        LEFT JOIN `tabCampanha de Marketing` c ON c.name = e.campanha
        LEFT JOIN `tabAutomacao de Marketing` a ON a.name = e.automacao
        WHERE ev.tipo = 'Abertura' AND ev.automatico = 1 AND e.aberto_em IS NULL AND e.enviado_em >= %s{filtro}""",
                                                (add_days(agora, -dias),) + args)[0][0])
    actual["campanhas"] = cint(frappe.db.sql(f"""SELECT COUNT(DISTINCT e.campanha) {junta}
        WHERE e.campanha IS NOT NULL AND e.enviado_em >= %s{filtro}""", (add_days(agora, -dias),) + args)[0][0])

    desde12 = get_first_day(add_months(agora, -11))
    meses = [_com_taxas(m) for m in frappe.db.sql(f"""SELECT DATE_FORMAT(e.enviado_em, '%%Y-%%m') AS mes, {_SOMAS}
        {junta} WHERE e.enviado_em >= %s{filtro} GROUP BY mes ORDER BY mes""", (desde12,) + args, as_dict=True)]

    campanhas = [_com_taxas(x) for x in frappe.db.sql(f"""SELECT c.name, c.titulo, c.marca, c.estado,
            MIN(e.enviado_em) AS enviada_em, {_SOMAS}
        FROM `tabEnvio de Marketing` e JOIN `tabCampanha de Marketing` c ON c.name = e.campanha
        LEFT JOIN `tabAutomacao de Marketing` a ON a.name = e.automacao
        WHERE e.enviado_em IS NOT NULL{filtro} GROUP BY c.name ORDER BY enviada_em DESC LIMIT 200""",
                                                  args, as_dict=True)]
    automacoes = [_com_taxas(x) for x in frappe.db.sql(f"""SELECT a.name, a.tipo AS titulo, a.marca, a.estado,
            MAX(e.enviado_em) AS enviada_em, {_SOMAS}
        FROM `tabEnvio de Marketing` e JOIN `tabAutomacao de Marketing` a ON a.name = e.automacao
        LEFT JOIN `tabCampanha de Marketing` c ON c.name = e.campanha
        WHERE e.enviado_em >= %s{filtro} GROUP BY a.name ORDER BY enviada_em DESC LIMIT 100""",
                                                   (add_days(agora, -dias),) + args, as_dict=True)]
    try:  # E6: receita atribuída pelas encomendas das lojas (data da encomenda, não do envio)
        from orbit.marketing import receita
        actual["receita"] = receita.periodo(add_days(agora, -dias), marca=marca)
        anterior["receita"] = receita.periodo(add_days(agora, -2 * dias), add_days(agora, -dias), marca)
        rm = receita.por_mes(desde12, marca)
        for m in meses:
            m["receita"] = rm.get(m["mes"], {"encomendas": 0, "valor": 0.0})
        actual["receita_meses"] = [{"mes": k, **v} for k, v in sorted(rm.items())]
        rc, ra = receita.por_origem("mkt_campanha"), receita.por_origem("mkt_automacao")
        for x in campanhas:
            x["receita"] = rc.get(x["name"], {"encomendas": 0, "valor": 0.0})
        for x in automacoes:
            x["receita"] = ra.get(x["name"], {"encomendas": 0, "valor": 0.0})
        actual["lojas_ligadas"] = receita._lojas_ligadas()
    except Exception:  # noqa: BLE001
        frappe.log_error(title="Marketing: receita no painel")
    return {"dias": dias, "marca": marca, "actual": actual, "anterior": anterior, "meses": meses,
            "campanhas": campanhas, "automacoes": automacoes, "listas": _listas(marca, add_days(agora, -90)),
            "saidas": _saidas_por_mes(desde12), "marcas": frappe.get_all("Brand", pluck="name", order_by="name")
            if frappe.db.exists("DocType", "Brand") else []}


def _listas(marca: str | None, desde) -> list:
    """Cada lista (segmento): tamanho e, nas campanhas dos últimos 90 dias que a usaram, o envolvimento médio."""
    segs = frappe.get_all("Segmento de Marketing", fields=["name", "lista_modelo", "contactaveis"], order_by="name")
    if marca:
        segs = [s for s in segs if (s.lista_modelo or "").startswith(marca + "|") or s.name.startswith(marca + " · ")]
    saida = []
    for s in segs:
        r = frappe.db.sql(f"""SELECT COUNT(DISTINCT e.campanha) AS campanhas, {_SOMAS}
            FROM `tabEnvio de Marketing` e JOIN `tabSegmento da Campanha` sc ON sc.parent = e.campanha
            LEFT JOIN `tabCampanha de Marketing` c ON c.name = e.campanha
            WHERE sc.segmento = %s AND e.enviado_em >= %s""", (s.name, desde), as_dict=True)[0] \
            if frappe.db.exists("DocType", "Segmento da Campanha") else {}
        x = _com_taxas({k: v for k, v in (r or {}).items()}) if r and r.get("destinatarios") else {"taxas": {}}
        saida.append({"name": s.name, "lista": bool(s.lista_modelo), "contactaveis": cint(s.contactaveis),
                      "campanhas": cint(x.get("campanhas")), "enviados": cint(x.get("enviados")), "taxas": x["taxas"]})
    return saida


def _saidas_por_mes(desde) -> list:
    return [{"mes": x.mes, "saidas": cint(x.n)} for x in frappe.db.sql("""SELECT DATE_FORMAT(saiu_em, '%%Y-%%m') AS mes,
        COUNT(*) AS n FROM `tabEnvio de Marketing` WHERE saiu_em >= %s GROUP BY mes ORDER BY mes""", desde, as_dict=True)]
