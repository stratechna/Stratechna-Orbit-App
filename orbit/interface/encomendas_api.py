"""Ecrãs «Encomendas das lojas» e «Estatísticas das lojas» do /orbit (02-12-2026, docs/PLANO-ENCOMENDAS-LOJAS-ORBIT.md).

Lista e pesquisa saem do espelho «Encomenda da Loja»; a ficha lê SEMPRE a loja ao vivo (nunca mostra um estado velho
como verdade) e cada acção corre na loja pela Suite — os emails, a fatura do Moloni e o stock disparam lá.

Permissões (D5): System Manager vê e faz tudo; quem tem «Gestor de encomendas» vê e gere as lojas em que está na lista
«Quem gere as encomendas desta loja» (lista vazia = todas); reembolsar exige também «Reembolsar encomendas».

Reembolsos (D2): cartão da Reduniq → pelo gateway; MB WAY, Multibanco e transferência → a devolução prepara uma tarefa
de transferência ao responsável e só regista o reembolso na loja quando ele marca «Transferência feita». O dinheiro vai
sempre primeiro; o aviso ao cliente só depois.
"""
import json
import uuid
from collections import Counter, defaultdict

import frappe
from frappe.utils import add_days, cint, flt, getdate, now_datetime, today

from orbit.inventario import encomendas_loja as EL

DT = EL.DT
VISTAS = {
    "tratar": ["processing"], "pagamento": ["pending"], "espera": ["on-hold"], "concluidas": ["completed"],
    "anuladas": ["cancelled", "refunded", "failed"], "todas": None,
}
PAGAS = ("processing", "completed")
CAMPOS_LISTA = ["name", "canal", "numero", "estado", "estado_nome", "criada", "cliente_nome", "cliente_empresa", "cliente_email",
                "total", "reembolsado", "meio_pagamento", "pagamento_titulo", "n_artigos", "venda", "reembolso_pendente"]


# ── Permissões ─────────────────────────────────────────────────────────────────────────────────────────────

def _admin() -> bool:
    return "System Manager" in frappe.get_roles()


def canais_permitidos() -> list:
    if not frappe.db.exists("DocType", DT):
        return []
    todos = frappe.get_all("Canal de Venda", filters={"activo": 1, "encomendas_ligadas": 1},
                           fields=["name", "nome", "url", "marca", "encomendas_gestores", "encomendas_ultima_leitura",
                                   "encomendas_estado_leitura"], order_by="nome asc")
    if _admin():
        return todos
    if EL.PAPEL_GERIR not in frappe.get_roles():
        return []
    eu = frappe.session.user.lower()
    return [c for c in todos if not (c.encomendas_gestores or "").strip()
            or eu in [x.strip().lower() for x in (c.encomendas_gestores or "").splitlines()]]


def _exigir_canal(canal: str) -> None:
    if canal not in [c.name for c in canais_permitidos()]:
        frappe.throw("Sem acesso às encomendas desta loja.", frappe.PermissionError)


def _pode_reembolsar() -> bool:
    return _admin() or EL.PAPEL_REEMBOLSAR in frappe.get_roles()


def _pessoa() -> str:
    return frappe.db.get_value("User", frappe.session.user, "full_name") or frappe.session.user


def contar() -> int:
    """Encomendas «em processamento» (por tratar) nas lojas que a pessoa gere — o número na barra."""
    try:
        cs = [c.name for c in canais_permitidos()]
        return frappe.db.count(DT, {"canal": ["in", cs], "estado": "processing"}) if cs else 0
    except Exception:  # noqa: BLE001
        return 0


# ── Lista ──────────────────────────────────────────────────────────────────────────────────────────────────

@frappe.whitelist()
def canais():
    return [{"name": c.name, "nome": c.nome, "url": c.url, "marca": c.marca, "ultima_leitura": c.encomendas_ultima_leitura,
             "estado_leitura": c.encomendas_estado_leitura} for c in canais_permitidos()]


@frappe.whitelist()
def lista(canal=None, vista="tratar", pesquisa="", pagina=1):
    cs = [c.name for c in canais_permitidos()]
    if canal:
        _exigir_canal(canal)
        cs = [canal]
    if not cs:
        return {"linhas": [], "contagens": {}, "canais": [], "mais": False}
    base = [["canal", "in", cs]]
    if (pesquisa or "").strip():
        q = f"%{pesquisa.strip()}%"
        ou = [["numero", "like", q], ["cliente_nome", "like", q], ["cliente_email", "like", q], ["cliente_empresa", "like", q],
              ["nif", "like", q], ["artigos", "like", q], ["cliente_telefone", "like", q]]
    else:
        ou = None
    contagens = {}
    for v, est in VISTAS.items():
        f = base + ([["estado", "in", est]] if est else [])
        contagens[v] = len(frappe.get_all(DT, filters=f, or_filters=ou, pluck="name", limit=5000)) if ou else frappe.db.count(DT, f)
    est = VISTAS.get(vista)
    f = base + ([["estado", "in", est]] if est else [])
    por = 50
    pag = max(1, cint(pagina))
    linhas = frappe.get_all(DT, filters=f, or_filters=ou, fields=CAMPOS_LISTA, order_by="criada desc",
                            start=(pag - 1) * por, page_length=por + 1)
    for l in linhas:
        l["devolucao_pendente"] = bool(l.pop("reembolso_pendente", None))
    return {"linhas": linhas[:por], "mais": len(linhas) > por, "contagens": contagens, "canais": canais()}


# ── Ficha ──────────────────────────────────────────────────────────────────────────────────────────────────

def _registo(nome):
    if not frappe.db.exists(DT, nome):
        frappe.throw("Encomenda não encontrada.")
    d = frappe.get_doc(DT, nome)
    _exigir_canal(d.canal)
    return d, frappe.get_doc("Canal de Venda", d.canal)


def _resposta(d, loja=None, aviso=""):
    pend = json.loads(d.reembolso_pendente) if d.reembolso_pendente else None
    return {
        "registo": {k: d.get(k) for k in ("name", "canal", "numero", "estado", "estado_nome", "criada", "total", "reembolsado",
                                          "venda", "tarefa_reembolso", "lida_em", "loja_id", "meio_pagamento")},
        "loja": loja, "ao_vivo": loja is not None, "aviso": aviso, "devolucao_pendente": pend,
        "pode_reembolsar": _pode_reembolsar(), "canal_nome": frappe.db.get_value("Canal de Venda", d.canal, "nome"),
        "artigos_espelho": json.loads(d.artigos or "[]"),
    }


@frappe.whitelist()
def detalhe(nome):
    d, canal = _registo(nome)
    cod, j = EL.pedir(canal, "GET", f"/orbit/encomendas/{cint(d.loja_id)}")
    if cod == 200 and isinstance(j, dict) and j.get("id"):
        EL.guardar(canal, j)
        frappe.db.commit()
        d.reload()
        return _resposta(d, j)
    msg = j.get("message") if isinstance(j, dict) else ""
    return _resposta(d, None, f"Sem ligação à loja ({msg or 'HTTP ' + str(cod)}). As acções estão suspensas; mostra-se o último estado conhecido.")


def _accao_na_loja(d, canal, corpo: dict):
    corpo = {**corpo, "id_accao": uuid.uuid4().hex[:20], "pessoa": _pessoa()}
    cod, j = EL.pedir(canal, "POST", f"/orbit/encomendas/{cint(d.loja_id)}/accao", corpo=corpo, timeout=90)
    if cod != 200 or not isinstance(j, dict) or not j.get("ok"):
        frappe.throw((j.get("message") if isinstance(j, dict) else "") or f"A loja recusou (HTTP {cod}).")
    EL.guardar(canal, j["encomenda"])
    frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": DT, "reference_name": d.name,
                    "content": f"{_pessoa()}: {corpo.get('accao')} — {j.get('mensagem')}"}).insert(ignore_permissions=True)
    frappe.db.commit()
    return j


@frappe.whitelist(methods=["POST"])
def accao(nome, accao, dados=None):
    """accao: estado | nota | seguimento | morada | reenviar | reembolso (só cartão; a transferência tem o seu caminho)."""
    d, canal = _registo(nome)
    dados = json.loads(dados) if isinstance(dados, str) and dados else (dados or {})
    if accao not in ("estado", "nota", "seguimento", "morada", "reenviar", "reembolso"):
        frappe.throw("Acção desconhecida.")
    if accao == "reembolso":
        if not _pode_reembolsar():
            frappe.throw("Sem permissão para reembolsar.", frappe.PermissionError)
        dados = {**dados, "modo": "gateway"}
    j = _accao_na_loja(d, canal, {"accao": accao, **dados})
    d.reload()
    return {**_resposta(d, j["encomenda"]), "mensagem": j.get("mensagem")}


# ── Devolução por transferência (MB WAY, Multibanco, transferência, ou cartão recusado) ─────────────────────

def _responsavel(canal) -> str:
    for u in (canal.encomendas_gestores or "").splitlines():
        u = u.strip()
        if u and frappe.db.exists("User", u):
            return u
    return frappe.session.user


@frappe.whitelist(methods=["POST"])
def devolucao_preparar(nome, dados):
    """1.º passo: guarda o que se vai devolver e cria a tarefa da transferência. Nada sai ao cliente, salvo o pedido do
    IBAN se for escolhido (não fala em dinheiro devolvido)."""
    if not _pode_reembolsar():
        frappe.throw("Sem permissão para reembolsar.", frappe.PermissionError)
    d, canal = _registo(nome)
    if d.reembolso_pendente:
        frappe.throw("Já há uma devolução por transferência à espera.")
    dados = json.loads(dados) if isinstance(dados, str) else dados
    if not (dados.get("motivo") or "").strip():
        frappe.throw("Indique o motivo.")
    valor = flt(dados.get("valor"))
    iban = (dados.get("iban") or "").replace(" ", "").upper()[:40]
    if dados.get("pedir_iban") and not iban:
        texto = (dados.get("texto_pedido_iban") or "").strip() or (
            "Para lhe devolvermos o valor por transferência bancária, indique-nos por favor o IBAN e o nome do titular da conta, "
            "em resposta a este email.")
        _accao_na_loja(d, canal, {"accao": "nota", "texto": texto, "cliente": True})
        d.reload()
    resp = _responsavel(canal)
    todo = frappe.get_doc({
        "doctype": "ToDo", "allocated_to": resp, "reference_type": DT, "reference_name": d.name, "priority": "High",
        "date": add_days(today(), 2),
        "description": (f"Transferir {valor:.2f} € a {d.cliente_nome or d.cliente_email} — encomenda {d.referencia}. "
                        f"IBAN: {iban or 'por receber do cliente'}. Motivo: {dados.get('motivo')}. "
                        "Depois de transferir, marque «Transferência feita» na encomenda do Orbit (só então o reembolso fica "
                        "registado na loja e o cliente é avisado)."),
    }).insert(ignore_permissions=True)
    pend = {k: dados.get(k) for k in ("total", "quantidades", "motivo", "repor_stock", "nota_cliente")}
    pend.update({"valor": valor, "iban": iban, "por": _pessoa(), "em": str(now_datetime()), "responsavel": resp})
    d.db_set({"reembolso_pendente": json.dumps(pend, ensure_ascii=False), "tarefa_reembolso": todo.name})
    frappe.db.commit()
    return detalhe(nome)


@frappe.whitelist(methods=["POST"])
def devolucao_feita(nome, iban=None):
    """2.º passo: a transferência saiu → regista o reembolso na loja (sem gateway), que envia o email e a nota de crédito."""
    if not _pode_reembolsar():
        frappe.throw("Sem permissão para reembolsar.", frappe.PermissionError)
    d, canal = _registo(nome)
    if not d.reembolso_pendente:
        frappe.throw("Não há devolução por transferência à espera.")
    p = json.loads(d.reembolso_pendente)
    corpo = {"accao": "reembolso", "modo": "transferencia", "transferencia_feita": 1, "total": bool(p.get("total")),
             "quantidades": p.get("quantidades") or {}, "motivo": p.get("motivo"), "repor_stock": bool(p.get("repor_stock")),
             "nota_cliente": p.get("nota_cliente") or ""}
    j = _accao_na_loja(d, canal, corpo)
    if d.tarefa_reembolso and frappe.db.exists("ToDo", d.tarefa_reembolso):
        frappe.db.set_value("ToDo", d.tarefa_reembolso, "status", "Closed")
    d.db_set({"reembolso_pendente": None})
    frappe.db.commit()
    d.reload()
    return {**_resposta(d, j["encomenda"]), "mensagem": j.get("mensagem")}


@frappe.whitelist(methods=["POST"])
def devolucao_anular(nome):
    if not _pode_reembolsar():
        frappe.throw("Sem permissão para reembolsar.", frappe.PermissionError)
    d, _canal = _registo(nome)
    if d.tarefa_reembolso and frappe.db.exists("ToDo", d.tarefa_reembolso):
        frappe.db.set_value("ToDo", d.tarefa_reembolso, "status", "Cancelled")
    d.db_set({"reembolso_pendente": None, "tarefa_reembolso": None})
    frappe.db.commit()
    return detalhe(nome)


# ── Leitura à mão (Definições) ─────────────────────────────────────────────────────────────────────────────

@frappe.whitelist(methods=["POST"])
def ler_agora(canal, historico=0):
    _exigir_canal(canal)
    if cint(historico):
        if not _admin():
            frappe.throw("Só o administrador importa o histórico.", frappe.PermissionError)
        return EL.importar_historico(canal)
    return EL.ler_canal(frappe.get_doc("Canal de Venda", canal))


# ── GA4 de cada loja (pelo portal, que tem a propriedade ligada ao site) ──────────────────────────────────

def _ga4(canal_url: str, de, ate):
    """Tráfego e conversão do GA4 do site da loja (portal /api/v1/orbit/loja-ga4). None se o portal não responder."""
    import hashlib
    import hmac
    import re
    import requests
    base = (frappe.conf.get("orbit_portal_url") or (frappe.conf.get("orbit_portal_tempo_url") or "").split("/api/")[0]).rstrip("/")
    seg = frappe.conf.get("orbit_portal_segredo")
    dominio = re.sub(r"^https?://(www\.)?", "", (canal_url or "").lower()).split("/")[0]
    if not base or not seg or not dominio:
        return None
    chave = f"orbit:lojas:ga4:{frappe.local.site}:{dominio}:{de}:{ate}"
    guardado = frappe.cache().get_value(chave)
    if guardado:
        return guardado
    corpo = json.dumps({"site": frappe.local.site, "dominio": dominio, "de": str(de), "ate": str(ate)}).encode()
    try:
        r = requests.post(f"{base}/api/v1/orbit/loja-ga4", data=corpo, timeout=25,
                          headers={"Content-Type": "application/json",
                                   "X-Orbit-Assinatura": hmac.new(seg.encode(), corpo, hashlib.sha256).hexdigest()})
    except Exception:  # noqa: BLE001
        return None
    if r.status_code != 200:
        return None
    j = r.json() or {}
    if j.get("ligado") and not j.get("erro"):
        frappe.cache().set_value(chave, j, expires_in_sec=900)
    return j


# ── Estatísticas por loja ──────────────────────────────────────────────────────────────────────────────────

def _periodo(de, ate):
    de, ate = getdate(de or add_days(today(), -29)), getdate(ate or today())
    dias = (ate - de).days + 1
    return de, ate, add_days(de, -dias), add_days(de, -1)


def _resumo(regs):
    pagas = [r for r in regs if r.estado in PAGAS or (r.estado == "refunded")]
    vendas = [r for r in regs if r.estado in PAGAS]
    liquido = sum(flt(r.total) - flt(r.reembolsado) for r in vendas)
    reemb = sum(flt(r.reembolsado) for r in pagas)
    sem_iva = sum(flt(r.total_sem_iva) * (1 - (flt(r.reembolsado) / flt(r.total) if flt(r.total) else 0)) for r in vendas)
    anul = [r for r in regs if r.estado in ("cancelled", "refunded", "failed")]
    return {"encomendas": len(vendas), "vendas_sem_iva": round(sem_iva, 2), "vendas_com_iva": round(liquido, 2),
            "valor_medio": round(sem_iva / len(vendas), 2) if vendas else 0, "reembolsado": round(reemb, 2),
            "anuladas": len(anul), "taxa_anulacao": round(100 * len(anul) / len(regs), 1) if regs else 0,
            "por_pagar": len([r for r in regs if r.estado in ("pending", "on-hold")]), "todas": len(regs)}


def _regs(cs, de, ate):
    return frappe.get_all(DT, filters=[["canal", "in", cs], ["criada", ">=", f"{de} 00:00:00"], ["criada", "<=", f"{ate} 23:59:59"]],
                          fields=["name", "canal", "estado", "criada", "total", "total_sem_iva", "reembolsado", "cliente_email",
                                  "meio_pagamento", "pais", "localidade", "artigos", "venda"], limit=50000)


@frappe.whitelist()
def estatisticas(canal=None, de=None, ate=None):
    permitidos = canais_permitidos()
    cs = [c.name for c in permitidos]
    if canal:
        _exigir_canal(canal)
        cs = [canal]
    if not cs:
        return {"canais": [], "vazio": True}
    de, ate, de0, ate0 = _periodo(de, ate)
    regs, ant = _regs(cs, de, ate), _regs(cs, de0, ate0)
    vendas = [r for r in regs if r.estado in PAGAS]

    # série por dia (ou por semana se o período for longo)
    dias = (ate - de).days + 1
    serie = defaultdict(float)
    for r in vendas:
        dia = getdate(r.criada)
        chave = str(dia) if dias <= 62 else str(add_days(dia, -dia.weekday()))
        serie[chave] += flt(r.total_sem_iva)
    pontos = []
    passo = 1 if dias <= 62 else 7
    x = de if dias <= 62 else add_days(de, -de.weekday())
    while x <= ate:
        pontos.append({"data": str(x), "valor": round(serie.get(str(x), 0), 2)})
        x = add_days(x, passo)

    # artigos
    artigos = defaultdict(lambda: {"qtd": 0.0, "valor": 0.0})
    for r in vendas:
        for a in json.loads(r.artigos or "[]"):
            k = (a.get("sku") or a.get("nome") or "?")[:80]
            artigos[k]["nome"] = a.get("nome")
            artigos[k]["qtd"] += flt(a.get("qtd")) - flt(a.get("qtd_reembolsada"))
            artigos[k]["valor"] += flt(a.get("total_sem_iva")) - flt(a.get("reembolsado"))   # o WooCommerce dá-o sem IVA
    top = sorted(({"sku": k, **v} for k, v in artigos.items()), key=lambda a: -a["valor"])[:10]

    # clientes novos vs recorrentes (1.ª compra paga de sempre nesta(s) loja(s))
    emails = {(r.cliente_email or "").lower() for r in vendas if r.cliente_email}
    primeira = {}
    if emails:
        for e, c in frappe.db.sql(f"""select lower(cliente_email), min(criada) from `tab{DT}` where canal in %(cs)s
                and estado in ('processing','completed') and lower(cliente_email) in %(em)s group by lower(cliente_email)""",
                                  {"cs": tuple(cs), "em": tuple(emails)}):
            primeira[e] = getdate(c)
    novos = sum(1 for e in emails if primeira.get(e) and primeira[e] >= de)

    por_loja = []
    if not canal and len(cs) > 1:
        nomes = {c.name: c.nome for c in permitidos}
        for c in cs:
            por_loja.append({"canal": c, "nome": nomes.get(c, c), **_resumo([r for r in regs if r.canal == c]),
                             "anterior": _resumo([r for r in ant if r.canal == c])})

    # GA4: o da loja escolhida (ou da única), e as sessões de cada loja no quadro «Por loja»
    urls = {c.name: c.url for c in permitidos}
    ga4 = None
    if len(cs) == 1:
        ga4 = _ga4(urls.get(cs[0]), de, ate)
        if ga4 and ga4.get("ligado") and not ga4.get("erro"):
            ga4["encomendas_loja"] = len(vendas)
    for l in por_loja:
        g = _ga4(urls.get(l["canal"]), de, ate)
        l["ga4"] = (g or {}).get("atual") if g and g.get("ligado") and not g.get("erro") else None
    extra = {"ga4": ga4} if len(cs) == 1 else {}   # o quadro do GA4 só aparece com uma loja à vista
    return {
        **extra,
        "de": str(de), "ate": str(ate), "canal": canal, "canais": canais(),
        "resumo": _resumo(regs), "anterior": _resumo(ant),
        "serie": pontos, "serie_passo": "dia" if dias <= 62 else "semana",
        "por_estado": Counter(r.estado for r in regs), "por_meio": Counter((r.meio_pagamento or "outro") for r in vendas),
        "por_pais": Counter((r.pais or "?") for r in vendas).most_common(8),
        "por_localidade": Counter((r.localidade or "?").strip().title() for r in vendas).most_common(8),
        "artigos": top, "clientes": {"total": len(emails), "novos": novos, "recorrentes": len(emails) - novos},
        "erp": {"com_venda": len([r for r in vendas if r.venda]), "sem_venda": len([r for r in vendas if not r.venda])},
        "por_loja": por_loja,
    }
