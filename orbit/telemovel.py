"""Telemóveis Android ligados ao Orbit — a app «Stratechna Orbit» (docs/PLANO-CHAMADAS-CRM.md §9, 11-12-2026).

A app é a PWA do Orbit num Trusted Web Activity com um leitor do registo de chamadas. O leitor não vê a sessão do
Chrome, por isso cada telemóvel tem uma chave própria, criada em «Ligar este telemóvel» (`#/telemovel` no /orbit) e
entregue à app por `stratechna-orbit://ligar?...`. Só se guarda o sha256 da chave.

- `numeros` devolve os últimos 9 dígitos de todos os telefones do CRM: a app compara-os no telemóvel e só envia
  as chamadas desses números (as outras nunca saem do aparelho).
- `receber` grava cada chamada como `CRM Call Log` («Manual», meio «App Android») na ficha do número. As atendidas
  ficam «por comentar» — a app mostra a notificação «Como correu a chamada?», que abre a ficha com a janela de
  `chamadas_crm.comentar`. Uma chamada lançada pelo «Ligar» do Orbit não se duplica: completa a que já existe.
  Chamadas recebidas perdidas criam a tarefa «Ligar de volta» ao responsável da ficha (A5).
- `AssetLinks` serve `/.well-known/assetlinks.json` em todos os tenants, para o Chrome confiar na app em qualquer
  endereço do Orbit (uma só app para todos, A1).
"""

import hashlib
import json
import re
import secrets
from urllib.parse import quote

import frappe
from frappe.utils import add_to_date, cint, cstr, get_datetime, now_datetime
from werkzeug.wrappers import Response

PACOTE = "com.stratechna.orbit"
# Impressão digital do certificado da app (chave em ~/.stratechna-segredos/android-orbit no Mac do Vítor e nos
# segredos do GitHub do repositório Stratechna-Orbit-Android). Pública por natureza.
SHA256_APP = "EE:5A:71:AD:67:AC:C6:B4:39:75:DB:9A:CC:66:D7:FA:AD:9C:72:FD:2E:A9:2F:BB:F2:81:12:B9:87:94:C0:79"

MEIO = "App Android"
MEIO_POR_COMENTAR = "App Android · por comentar"
_ECRA = {"CRM Lead": "lead", "CRM Deal": "negocio", "Contact": "contacto", "CRM Organization": "empresa"}


def _hash(token):
    return hashlib.sha256(cstr(token).encode()).hexdigest()


def _ult9(n):
    d = re.sub(r"\D", "", cstr(n))
    return d[-9:] if len(d) >= 9 else ""


def _hora_local(ms):
    """Milissegundos desde 1970 (UTC, como no registo do Android) → hora do Orbit (fuso do sistema), sem fuso."""
    if not cint(ms):
        return now_datetime()
    import datetime as _dt
    from frappe.utils import convert_utc_to_system_timezone
    return convert_utc_to_system_timezone(_dt.datetime.utcfromtimestamp(cint(ms) / 1000.0)).replace(tzinfo=None)


def _host():
    r = getattr(frappe.local, "request", None)
    return (r.host if r else None) or frappe.local.site


# ------------------------------------------------------------------ ligar / desligar (sessão do Orbit)

@frappe.whitelist(methods=["POST"])
def ligar_dispositivo(aparelho=""):
    """«Ligar este telemóvel»: cria a chave e devolve a ligação que a app apanha."""
    if frappe.session.user == "Guest":
        frappe.throw("Entre no Orbit primeiro.", frappe.PermissionError)
    token = secrets.token_urlsafe(32)
    d = frappe.get_doc({"doctype": "Telemovel Orbit", "utilizador": frappe.session.user,
                        "aparelho": cstr(aparelho).strip()[:140] or "Android", "ativo": 1,
                        "token_hash": _hash(token), "ultimo_contacto": now_datetime()})
    d.insert(ignore_permissions=True)
    nome = frappe.db.get_value("User", frappe.session.user, "full_name") or frappe.session.user
    return {"ligacao": f"stratechna-orbit://ligar?site={quote(_host())}&token={quote(token)}&nome={quote(nome)}",
            "nome": d.name}


@frappe.whitelist()
def dispositivos():
    return frappe.get_all("Telemovel Orbit", filters={"utilizador": frappe.session.user, "ativo": 1},
                          fields=["name", "aparelho", "creation", "ultimo_contacto", "ultima_chamada", "chamadas"],
                          order_by="creation desc")


@frappe.whitelist(methods=["POST"])
def desligar(nome):
    d = frappe.get_doc("Telemovel Orbit", nome)
    if d.utilizador != frappe.session.user and "System Manager" not in frappe.get_roles():
        frappe.throw("Este telemóvel não é seu.", frappe.PermissionError)
    d.db_set("ativo", 0)
    return True


# ------------------------------------------------------------------ chamadas pela app (chave do telemóvel)

def _dispositivo():
    token = frappe.get_request_header("X-Orbit-Telemovel") or ""
    if len(token) < 20:
        frappe.throw("Telemóvel não ligado.", frappe.AuthenticationError)
    nome = frappe.db.get_value("Telemovel Orbit", {"token_hash": _hash(token), "ativo": 1}, "name")
    if not nome:
        frappe.throw("Telemóvel desligado do Orbit.", frappe.AuthenticationError)
    d = frappe.get_doc("Telemovel Orbit", nome)
    if not frappe.db.get_value("User", d.utilizador, "enabled"):
        frappe.throw("Utilizador desactivado.", frappe.AuthenticationError)
    frappe.set_user(d.utilizador)
    d.db_set("ultimo_contacto", now_datetime(), update_modified=False)
    return d


def _todos_os_numeros():
    nums = set()
    for n in frappe.get_all("Contact Phone", fields=["phone"], limit_page_length=0):
        nums.add(_ult9(n.phone))
    for dt in ("CRM Lead", "CRM Deal"):
        for r in frappe.get_all(dt, fields=["mobile_no", "phone"], limit_page_length=0):
            nums.add(_ult9(r.mobile_no)); nums.add(_ult9(r.phone))
    nums.discard("")
    return sorted(nums)


@frappe.whitelist(allow_guest=True)
def numeros(versao=""):
    _dispositivo()
    lista = _todos_os_numeros()
    v = hashlib.md5(",".join(lista).encode()).hexdigest()[:16]
    if versao and versao == v:
        return {"igual": True, "versao": v}
    return {"numeros": lista, "versao": v}


def _ficha(ult9):
    """A ficha do número: contacto, senão lead por converter, senão negócio aberto."""
    like = "%" + ult9
    c = frappe.db.sql("""SELECT parent FROM `tabContact Phone` WHERE parenttype='Contact'
                         AND REGEXP_REPLACE(phone, '[^0-9]', '') LIKE %s ORDER BY modified DESC LIMIT 1""", like)
    if c:
        return "Contact", c[0][0]
    for dt, extra in (("CRM Lead", "AND converted = 0"), ("CRM Deal", "")):
        r = frappe.db.sql(f"""SELECT name FROM `tab{dt}` WHERE (REGEXP_REPLACE(IFNULL(mobile_no,''), '[^0-9]', '') LIKE %s
                              OR REGEXP_REPLACE(IFNULL(phone,''), '[^0-9]', '') LIKE %s) {extra}
                              ORDER BY modified DESC LIMIT 1""", (like, like))
        if r:
            return dt, r[0][0]
    return None, None


def _nome(dt, name):
    from orbit.chamadas_crm import _nome_da_ficha
    return _nome_da_ficha(dt, name)


def _responsavel(dt, name, utilizador):
    campo = {"CRM Lead": "lead_owner", "CRM Deal": "deal_owner"}.get(dt)
    return (frappe.db.get_value(dt, name, campo) if campo else None) or utilizador


def _ligar_de_volta(dt, name, quando, utilizador):
    """A5: chamada recebida perdida de um número do CRM → tarefa ao responsável (uma por ficha e por dia)."""
    resp = _responsavel(dt, name, utilizador)
    titulo = f"Ligar de volta — chamada perdida às {get_datetime(quando).strftime('%H:%M')}"
    hoje = get_datetime(quando).date()
    if dt in ("CRM Lead", "CRM Deal"):
        if frappe.db.exists("CRM Task", {"reference_doctype": dt, "reference_docname": name, "status": ["!=", "Done"],
                                         "title": ["like", "Ligar de volta%"], "due_date": hoje}):
            return
        frappe.get_doc({"doctype": "CRM Task", "title": titulo, "status": "Todo", "priority": "High",
                        "assigned_to": resp, "due_date": hoje, "reference_doctype": dt,
                        "reference_docname": name}).insert(ignore_permissions=True)
    else:
        if frappe.db.exists("ToDo", {"reference_type": dt, "reference_name": name, "status": "Open",
                                     "description": ["like", "Ligar de volta%"], "date": hoje}):
            return
        frappe.get_doc({"doctype": "ToDo", "description": f"{titulo} ({_nome(dt, name)})", "allocated_to": resp,
                        "date": hoje, "priority": "High", "reference_type": dt,
                        "reference_name": name}).insert(ignore_permissions=True)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def receber(chamadas=None):
    d = _dispositivo()
    if isinstance(chamadas, str):
        chamadas = json.loads(chamadas or "[]")
    if chamadas is None:
        chamadas = (frappe.request.get_json(silent=True) or {}).get("chamadas") or []
    from orbit.chamadas_crm import _meu_numero
    meu = _meu_numero()
    gravadas, comentar = 0, []
    for ch in (chamadas or [])[:50]:
        ult9 = _ult9(ch.get("numero"))
        estado = cstr(ch.get("estado"))
        if not ult9 or estado not in ("atendida", "nao_atendeu", "perdida", "rejeitada"):
            continue
        chave = f"tel-{d.name}-{re.sub(r'[^0-9]', '', cstr(ch.get('id')))[:20]}"
        if frappe.db.exists("CRM Call Log", chave):
            continue
        dt, name = _ficha(ult9)
        if not dt:
            continue
        inicio = _hora_local(ch.get("inicio"))
        duracao = max(0, min(cint(ch.get("duracao")), 6 * 3600)) if estado == "atendida" else 0
        saida = ch.get("sentido") == "saida"

        # Lançada pelo «Ligar» do Orbit? Completa essa (a janela «Como correu» já apareceu no Orbit).
        if saida:
            ja = frappe.db.sql("""SELECT name FROM `tabCRM Call Log` WHERE caller=%s AND telephony_medium='Manual'
                                  AND status='Initiated' AND RIGHT(REGEXP_REPLACE(`to`, '[^0-9]', ''), 9)=%s
                                  AND start_time BETWEEN %s AND %s ORDER BY start_time DESC LIMIT 1""",
                               (d.utilizador, ult9, add_to_date(inicio, minutes=-15), add_to_date(inicio, minutes=3)))
            if ja:
                frappe.db.set_value("CRM Call Log", ja[0][0], {"duration": duracao,
                                    "end_time": add_to_date(inicio, seconds=duracao)}, update_modified=False)
                gravadas += 1
                continue

        estado_crm = "Completed" if estado == "atendida" else "No Answer"
        log = frappe.get_doc({
            "doctype": "CRM Call Log", "id": chave, "type": "Outgoing" if saida else "Incoming",
            "status": estado_crm, "telephony_medium": "Manual",
            "medium": MEIO_POR_COMENTAR if estado == "atendida" else MEIO,
            "from": meu if saida else ult9, "to": cstr(ch.get("numero"))[:20] if saida else meu,
            "caller": d.utilizador if saida else None, "receiver": None if saida else d.utilizador,
            "start_time": inicio, "end_time": add_to_date(inicio, seconds=duracao), "duration": duracao,
            "reference_doctype": dt, "reference_docname": name,
        })
        log.append("links", {"link_doctype": dt, "link_name": name})
        try:
            frappe.db.savepoint("chamada")
            log.insert(ignore_permissions=True)
        except Exception:
            frappe.db.rollback(save_point="chamada")
            frappe.log_error(title=f"Telemóvel: chamada {chave} não gravada")
            continue
        gravadas += 1
        if estado == "atendida":
            comentar.append({"chamada": log.name, "nome": _nome(dt, name),
                             "url": f"https://{_host()}/orbit#/{_ECRA[dt]}/{quote(name)}/comentar/{quote(log.name)}"})
        elif not saida:
            # A tarefa é do sistema (a pessoa do telemóvel pode não ter função no CRM); uma falha não perde a chamada.
            try:
                frappe.db.savepoint("ligar_de_volta")
                frappe.set_user("Administrator")
                _ligar_de_volta(dt, name, inicio, d.utilizador)
            except Exception:
                frappe.db.rollback(save_point="ligar_de_volta")
                frappe.log_error(title="Telemóvel: tarefa «Ligar de volta» falhou")
            finally:
                frappe.set_user(d.utilizador)
    if gravadas:
        frappe.db.set_value("Telemovel Orbit", d.name, {"ultima_chamada": now_datetime(),
                            "chamadas": cint(d.chamadas) + gravadas}, update_modified=False)
    frappe.db.commit()
    return {"gravadas": gravadas, "comentar": comentar}


# ------------------------------------------------------------------ /.well-known/assetlinks.json

def assetlinks():
    """Hook `before_request`: o Frappe trata todo o /.well-known/ antes das páginas (frappe.app → handle_wellknown,
    404 para o que não conhece), por isso responde-se aqui, levantando a resposta pronta (o `except` do Frappe
    devolve `e.get_response()`). Só este caminho; tudo o resto segue."""
    r = getattr(frappe.local, "request", None)
    if not r or r.path != "/.well-known/assetlinks.json" or r.method not in ("GET", "HEAD"):
        return
    from werkzeug.exceptions import HTTPException
    corpo = json.dumps([{"relation": ["delegate_permission/common.handle_all_urls"],
                         "target": {"namespace": "android_app", "package_name": PACOTE,
                                    "sha256_cert_fingerprints": [SHA256_APP]}}])
    raise HTTPException(response=Response(corpo, status=200, content_type="application/json",
                        headers={"Cache-Control": "public, max-age=3600", "Access-Control-Allow-Origin": "*"}))
