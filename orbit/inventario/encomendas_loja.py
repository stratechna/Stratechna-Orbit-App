"""Encomendas das lojas geridas no Orbit (02-12-2026, docs/PLANO-ENCOMENDAS-LOJAS-ORBIT.md).

O WooCommerce continua dono do estado; o Orbit é o comando. Este módulo:
- fala com a Suite da loja (`stratechna-suite/v1/orbit/…`, Suite 1.0.183+) com pedidos assinados por HMAC com o
  segredo do Canal de Venda — nunca chaves REST do WooCommerce (D1);
- mantém o espelho «Encomenda da Loja» (lista, pesquisa e estatísticas), lido de 5 em 5 minutos pela data de
  modificação, e o histórico desde «Ler encomendas desde» (D3: 01-09-2026);
- não cria Sales Orders: isso continua a ser do `orbit.inventario.encomendas.registar` (empurrado pela ponte).

O que vem da loja é entrada, não instrução: só estes campos, com tamanhos limitados.
"""
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import urlencode

import frappe
from frappe.utils import add_to_date, flt, get_datetime, now_datetime

NS = "/stratechna-suite/v1"
DT = "Encomenda da Loja"
PAGINAS_MAX = 40          # 40 × 50 = 2000 encomendas por volta e por loja
PAPEL_GERIR = "Gestor de encomendas"
PAPEL_REEMBOLSAR = "Reembolsar encomendas"


def _l(v, n=140) -> str:
    return (str(v) if v is not None else "").strip()[:n]


def garantir() -> None:
    for papel in (PAPEL_GERIR, PAPEL_REEMBOLSAR):
        if not frappe.db.exists("Role", papel):
            frappe.get_doc({"doctype": "Role", "role_name": papel, "desk_access": 1}).insert(ignore_permissions=True)


# ── Ligação à Suite ────────────────────────────────────────────────────────────────────────────────────────

def _base(canal) -> str:
    url = (canal.url or "").strip().rstrip("/")
    if not url.startswith("http"):
        url = "https://" + url
    return url + "/wp-json"


def _segredo(canal) -> str:
    return canal.get_password("encomendas_segredo", raise_exception=False) or ""


def pedir(canal, metodo: str, rota: str, corpo: dict | None = None, params: dict | None = None, timeout: int = 40):
    """Um pedido assinado à Suite. Devolve (código, json). Erros de rede → (0, {"message": …})."""
    import requests
    segredo = _segredo(canal)
    if len(segredo) < 32:
        return 0, {"message": "Loja sem segredo: ligue-a em Definições › Lojas."}
    rota = NS + rota
    texto_corpo = json.dumps(corpo, ensure_ascii=False) if corpo is not None else ""
    data = str(int(time.time()))
    nonce = secrets.token_urlsafe(18)
    assinar = f"{metodo.upper()}\n{rota}\n{data}\n{nonce}\n{hashlib.sha256(texto_corpo.encode()).hexdigest()}"
    ass = hmac.new(segredo.encode(), assinar.encode(), hashlib.sha256).hexdigest()
    url = _base(canal) + rota + (("?" + urlencode(params)) if params else "")
    cab = {"X-Orbit-Data": data, "X-Orbit-Nonce": nonce, "X-Orbit-Assinatura": ass, "Accept": "application/json",
           "User-Agent": "Stratechna-Orbit/encomendas"}
    if corpo is not None:
        cab["Content-Type"] = "application/json; charset=utf-8"
    try:
        r = requests.request(metodo.upper(), url, data=texto_corpo.encode() if corpo is not None else None, headers=cab, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return 0, {"message": f"A loja não respondeu ({e.__class__.__name__})."}
    try:
        j = r.json()
    except Exception:  # noqa: BLE001
        j = {"message": f"Resposta inesperada da loja (HTTP {r.status_code})."}
    return r.status_code, j


def gerar_segredo(canal_nome: str) -> str:
    """Segredo novo para o canal (64 caracteres). Quem o chama grava-o também na Suite da loja."""
    s = secrets.token_hex(32)
    c = frappe.get_doc("Canal de Venda", canal_nome)
    c.encomendas_segredo = s
    c.save(ignore_permissions=True)
    return s


# ── Espelho ────────────────────────────────────────────────────────────────────────────────────────────────

def _site(canal) -> str:
    import re
    return re.sub(r"^https?://(www\.)?", "", (canal.url or "").lower()).split("/")[0]


def _dt(v):
    if not v:
        return None
    try:
        d = get_datetime(str(v)[:19].replace("T", " "))
        return d
    except Exception:  # noqa: BLE001
        return None


def guardar(canal, e: dict, origem: str = "Espelho") -> str:
    """Grava/actualiza uma encomenda no espelho. Devolve o nome do registo."""
    numero = _l(e.get("numero"), 40)
    ref = f"{_site(canal)}#{numero}"
    c = e.get("cliente") or {}
    p = e.get("pagamento") or {}
    linhas = e.get("linhas") or []
    valores = {
        "canal": canal.name, "loja_id": int(e.get("id") or 0), "numero": numero, "estado": _l(e.get("estado"), 30),
        "estado_nome": _l(e.get("estado_nome"), 60), "criada": _dt(e.get("criada")), "modificada": _dt(e.get("modificada")),
        "paga_em": _dt(p.get("pago_em")), "concluida": _dt(e.get("concluida")),
        "cliente_nome": _l(c.get("nome")), "cliente_empresa": _l(c.get("empresa")), "cliente_email": _l(c.get("email")),
        "cliente_telefone": _l(c.get("telefone"), 40), "nif": _l(c.get("nif"), 30), "pais": _l(c.get("pais"), 4),
        "localidade": _l(c.get("localidade")),
        "total": flt(e.get("total")), "total_sem_iva": flt(e.get("total_sem_iva")), "iva": flt(e.get("iva")),
        "portes_sem_iva": flt(e.get("portes_sem_iva")), "desconto": flt(e.get("desconto")), "reembolsado": flt(e.get("reembolsado")),
        "meio_pagamento": _l(p.get("meio"), 20), "pagamento_titulo": _l(p.get("titulo")),
        "reembolso_automatico": 1 if p.get("reembolso_automatico") else 0,
        "n_artigos": sum(flt(x.get("qtd")) for x in linhas),
        "artigos": json.dumps([{k: x.get(k) for k in ("item_id", "nome", "sku", "qtd", "total_sem_iva", "iva", "qtd_reembolsada", "reembolsado")}
                               for x in linhas[:200]], ensure_ascii=False),
        "ultima_accao": _l(e.get("accao_orbit"), 40), "lida_em": now_datetime(),
    }
    venda = frappe.db.get_value("Sales Order", {"orbit_referencia_loja": ref}, "name") if frappe.db.has_column("Sales Order", "orbit_referencia_loja") else None
    valores["venda"] = venda
    if frappe.db.has_column(DT, "mkt_campanha"):
        # E6 do email marketing: a origem do Order Attribution do WooCommerce (Suite ≥ 1.0.188) e a campanha.
        o = e.get("origem") or {}
        if o:
            valores.update({k: _l(o.get(k), 140) for k in ("utm_source", "utm_medium", "utm_campaign", "utm_content")})
            valores["origem_tipo"] = _l(o.get("tipo"), 40)
        elif frappe.db.exists(DT, ref):
            valores.update(frappe.db.get_value(DT, ref, ["utm_source", "utm_campaign"], as_dict=True) or {})
        try:
            from orbit.marketing import receita
            valores.update(receita.atribuir(valores))
        except Exception:  # noqa: BLE001
            frappe.log_error(title=f"Marketing: receita da encomenda {ref}")
    if frappe.db.exists(DT, ref):
        d = frappe.get_doc(DT, ref)
        if origem == "Histórico" and d.origem == "Espelho":
            origem = "Espelho"
        d.update(valores)
        d.origem = origem
        d.save(ignore_permissions=True)
    else:
        d = frappe.get_doc({"doctype": DT, "referencia": ref, "origem": origem, **valores})
        d.insert(ignore_permissions=True)
    return d.name


def _iso(d) -> str:
    """Data com o fuso do sistema escrito (o strtotime da Suite lê-o certo, também no horário de Verão)."""
    from zoneinfo import ZoneInfo
    from frappe.utils import get_system_timezone
    return get_datetime(d).replace(tzinfo=ZoneInfo(get_system_timezone())).isoformat(timespec="seconds")


def ligar_vendas(canal_nome: str) -> int:
    """Liga ao espelho os Sales Orders criados depois de a encomenda ter sido lida (a venda nasce pela ponte, à parte)."""
    if not frappe.db.has_column("Sales Order", "orbit_referencia_loja"):
        return 0
    pares = frappe.db.sql(f"""select e.name, s.name from `tab{DT}` e join `tabSales Order` s on s.orbit_referencia_loja = e.name
        where e.canal = %s and ifnull(e.venda, '') = '' and s.docstatus < 2""", canal_nome)
    for ref, so in pares:
        frappe.db.set_value(DT, ref, "venda", so, update_modified=False)
    return len(pares)


def ler_canal(canal, desde=None, origem: str = "Espelho") -> dict:
    """Lê da loja tudo o que mudou desde `desde` (ou desde a última leitura) e guarda no espelho."""
    if desde is None:
        ult = canal.encomendas_ultima_leitura
        desde = add_to_date(ult, minutes=-10) if ult else get_datetime(str(canal.encomendas_desde or "2026-09-01"))
    comeco = now_datetime()
    gravadas, pagina, paginas, erro = 0, 1, 1, ""
    while pagina <= paginas and pagina <= PAGINAS_MAX:
        cod, j = pedir(canal, "GET", "/orbit/encomendas", params={"desde": _iso(desde), "pagina": pagina})
        if cod != 200:
            erro = f"HTTP {cod}: {_l(j.get('message') if isinstance(j, dict) else j, 200)}"
            break
        for e in j.get("encomendas") or []:
            if (e.get("criada") or "")[:10] < str(canal.encomendas_desde or "2026-09-01"):
                continue
            try:
                guardar(canal, e, origem)
                gravadas += 1
            except Exception:  # noqa: BLE001
                frappe.log_error(title=f"Orbit: encomenda da loja {canal.name} #{e.get('numero')}")
        frappe.db.commit()
        paginas = int(j.get("paginas") or 1)
        pagina += 1
    ligar_vendas(canal.name)
    estado = erro or f"{gravadas} encomenda(s) lida(s)"
    vals = {"encomendas_estado_leitura": f"{now_datetime():%d-%m %H:%M} — {estado}"}
    if not erro:
        vals["encomendas_ultima_leitura"] = comeco
    frappe.db.set_value("Canal de Venda", canal.name, vals, update_modified=False)
    # 09-12-2026 (F3): a leitura das encomendas que falha avisa (uma vez por dia por loja)
    from orbit.avisos_erros import avisar, resolvido
    if erro:
        avisar(f"encomendas:{canal.name}", f"Encomendas da loja {canal.name}: a leitura falhou", erro,
               "/orbit?app=operacoes", "encomendas")
    else:
        resolvido(f"encomendas:{canal.name}")
    frappe.db.commit()
    return {"canal": canal.name, "lidas": gravadas, "erro": erro}


def periodico() -> None:
    """De 5 em 5 minutos: todas as lojas ligadas."""
    if not frappe.db.exists("DocType", DT) or not frappe.db.has_column("Canal de Venda", "encomendas_ligadas"):
        return
    for nome in frappe.get_all("Canal de Venda", filters={"activo": 1, "encomendas_ligadas": 1}, pluck="name"):
        try:
            ler_canal(frappe.get_doc("Canal de Venda", nome))
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
            frappe.log_error(title=f"Orbit: leitura das encomendas de {nome}")


def importar_historico(canal_nome: str) -> dict:
    """Desde «Ler encomendas desde» (D3: 01-09-2026). Só espelho/estatística: não cria Sales Orders nem mexe em stock."""
    c = frappe.get_doc("Canal de Venda", canal_nome)
    return ler_canal(c, desde=get_datetime(str(c.encomendas_desde or "2026-09-01")), origem="Histórico")
