"""Teste A/B do assunto e melhor hora de envio (04-12-2026, E8 do docs/PLANO-ESTATISTICAS-EMAIL-MARKETING.md).

A/B: ao sair, uma parte da lista (`ab_percentagem`, por omissão 20 %) é repartida ao acaso entre o assunto A e o B;
o resto fica «Em espera». Quando a parte do teste acaba de sair, conta-se `ab_horas` e escolhe-se o vencedor pela
taxa de abertura ou de clique sobre os entregues, sem as aberturas e cliques feitos por programas (os contadores
do envio já só contam as da pessoa). Os que estavam em espera passam à fila com o assunto vencedor.

Melhor hora: quem tem pelo menos 3 aberturas reais recebe à hora a que mais vezes abriu, no próprio dia; se essa
hora já passou, sai logo. As horas contam-se no fuso do sistema (o do tenant).
"""

import math
import random

import frappe
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime

MINIMO_LISTA = 50          # abaixo disto o teste não diz nada: sai tudo com o assunto A
MINIMO_ABERTURAS = 3
ENVIADOS = ("Enviado", "Devolvido", "Queixa")


def horas_habituais(emails: list[str]) -> dict[str, int]:
    """email (minúsculas) → hora do dia (0–23) em que mais abriu, com pelo menos 3 aberturas reais."""
    emails = sorted({(e or "").strip().lower() for e in emails if e})
    if not emails:
        return {}
    out, contas = {}, {}
    for i in range(0, len(emails), 500):
        parte = emails[i:i + 500]
        for x in frappe.db.sql("""SELECT LOWER(email) AS email, HOUR(quando) AS h, COUNT(*) AS n
                FROM `tabEvento de Marketing` WHERE tipo = 'Abertura' AND COALESCE(automatico, 0) = 0
                  AND LOWER(email) IN %(e)s GROUP BY LOWER(email), HOUR(quando)""", {"e": tuple(parte)}, as_dict=True):
            contas.setdefault(x.email, {})[cint(x.h)] = cint(x.n)
    for email, horas in contas.items():
        if sum(horas.values()) >= MINIMO_ABERTURAS:
            # a hora mais frequente; em empate, a mais cedo
            out[email] = sorted(horas.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return out


def hora_de_saida(hora: int, agora=None):
    """Hoje à `hora` certa; se já passou, None (sai logo)."""
    agora = get_datetime(agora or now_datetime())
    alvo = agora.replace(hour=hora, minute=0, second=0, microsecond=0)
    return alvo if alvo > agora else None


def repartir(n: int, percentagem: int, semente=None) -> list[str]:
    """Para n destinatários: a lista de papéis ('A', 'B' ou '' = em espera), já baralhada."""
    pct = min(max(cint(percentagem) or 20, 2), 100)
    metade = max(1, math.ceil(n * pct / 200))
    if 2 * metade > n:
        metade = n // 2
    papeis = ["A"] * metade + ["B"] * metade + [""] * (n - 2 * metade)
    random.Random(semente).shuffle(papeis)
    return papeis


def contas_por_variante(campanha: str) -> dict:
    out = {}
    for x in frappe.db.sql("""SELECT variante, COUNT(*) AS destinatarios,
            SUM(estado IN ('Enviado', 'Devolvido', 'Queixa')) AS enviados, SUM(estado = 'Simulado') AS simulados,
            SUM(entregue_em IS NOT NULL) AS entregues, SUM(estado = 'Devolvido') AS devolvidos,
            SUM(aberto_em IS NOT NULL) AS abriram, SUM(clicado_em IS NOT NULL) AS clicaram
        FROM `tabEnvio de Marketing` WHERE campanha = %s AND variante IN ('A', 'B') GROUP BY variante""",
                           campanha, as_dict=True):
        n = {k: cint(v) for k, v in x.items() if k != "variante"}
        base = n["entregues"] or max(n["enviados"] - n["devolvidos"], 0) or n["simulados"]
        n["base"] = base
        n["abertura"] = round(100.0 * n["abriram"] / base, 1) if base else None
        n["clique"] = round(100.0 * n["clicaram"] / base, 1) if base else None
        out[x.variante] = n
    return out


def vencedor(contas: dict, criterio: str) -> tuple[str, str]:
    """('A'|'B', razão). Cliques sem nenhum clique → aberturas; empate → A."""
    a, b = contas.get("A") or {}, contas.get("B") or {}
    campo = "clique" if criterio == "Cliques" else "abertura"
    if campo == "clique" and not (cint(a.get("clicaram")) or cint(b.get("clicaram"))):
        campo = "abertura"
    va, vb = flt(a.get(campo)), flt(b.get(campo))
    nome = "cliques" if campo == "clique" else "aberturas"
    if vb > va:
        return "B", f"B com {vb:.1f} % de {nome} contra {va:.1f} % do A"
    if va > vb:
        return "A", f"A com {va:.1f} % de {nome} contra {vb:.1f} % do B"
    return "A", f"empate ({va:.1f} % de {nome}) — fica o A"


def escolher(campanha) -> str:
    """Escolhe o vencedor e solta os que estavam em espera. Devolve a variante vencedora."""
    contas = contas_por_variante(campanha.name)
    v, razao = vencedor(contas, campanha.ab_criterio or "Aberturas")
    frappe.db.sql("""UPDATE `tabEnvio de Marketing` SET estado = 'Na fila', variante = %s
        WHERE campanha = %s AND estado = 'Em espera'""", (v, campanha.name))
    a, b = contas.get("A") or {}, contas.get("B") or {}
    resumo = (f"Vencedor: {v} — {razao}. A: {cint(a.get('base'))} entregues, {cint(a.get('abriram'))} abriram, "
              f"{cint(a.get('clicaram'))} clicaram. B: {cint(b.get('base'))} entregues, {cint(b.get('abriram'))} "
              f"abriram, {cint(b.get('clicaram'))} clicaram.")
    campanha.db_set({"ab_estado": "Vencedor escolhido", "ab_vencedor": v, "ab_resultado": resumo})
    campanha.add_comment("Info", "Teste A/B: " + resumo)
    return v


def a_testar(campanha) -> bool:
    return campanha.get("ab_estado") == "A testar"


def ver_teste(campanha) -> bool:
    """Chamado a cada minuto pela saída. True enquanto o teste segura o resto da lista."""
    if not a_testar(campanha):
        return False
    ainda = frappe.db.count("Envio de Marketing", {"campanha": campanha.name, "estado": "Na fila"})
    if ainda:
        return False          # a parte do teste ainda está a sair: a saída continua normalmente
    if not campanha.ab_decidir_em:
        campanha.db_set("ab_decidir_em", add_to_date(now_datetime(), hours=max(1, cint(campanha.ab_horas) or 4)))
        return True
    if get_datetime(campanha.ab_decidir_em) > now_datetime():
        return True
    escolher(campanha)
    return False
