"""Os acontecimentos de cada envio de marketing (03-12-2026, docs/PLANO-ESTATISTICAS-EMAIL-MARKETING.md, E1).

Cada abertura, clique, saída, devolução e queixa fica num «Evento de Marketing», com o dispositivo,
o programa de correio e se foi automático. O IP nunca se guarda; o país fica por preencher até haver
uma base de países aprovada (D4).

**Automático** (D2: fica registado, mas fora das taxas e dos contadores do envio):
  · a protecção de privacidade do Apple Mail, que descarrega as imagens de todos os emails sem a
    pessoa os abrir — vem da rede da Apple (17.0.0.0/8) ou com o User-Agent nu «Mozilla/5.0»;
  · os filtros de segurança das empresas e dos fornecedores de correio, que seguem as ligações antes
    de a pessoa ver o email — User-Agent de robô, ou cliques em várias ligações no mesmo instante.

O Gmail (GoogleImageProxy) e o Yahoo só descarregam as imagens quando a pessoa abre: contam.
As regras afinam-se com os User-Agents reais das primeiras campanhas, que ficam guardados no evento.
"""

import ipaddress
import re

import frappe
from frappe.utils import add_to_date, now_datetime

_ROBOS = re.compile(
    r"bot|crawl|spider|scan|preview|barracuda|mimecast|proofpoint|messagelabs|symantec|trendmicro|"
    r"sophos|fortinet|forcepoint|cisco|ironport|zscaler|safelinks|linkprotect|urldefense|"
    r"python-requests|curl/|wget/|go-http-client|java/|okhttp|headlesschrome|phantomjs", re.I)
_APPLE = ipaddress.ip_network("17.0.0.0/8")

_PROGRAMAS = (
    ("googleimageproxy", "Gmail"), ("yahoomailproxy", "Yahoo Mail"), ("thunderbird", "Thunderbird"),
    ("microsoft outlook", "Outlook"), ("ms-office", "Outlook"), ("outlook", "Outlook"), ("edg/", "Edge"),
    ("sogo", "Orbit Mail"), ("roundcube", "Roundcube"), ("samsungbrowser", "Samsung Internet"),
    ("firefox/", "Firefox"), ("crios/", "Chrome"), ("chrome/", "Chrome"), ("safari/", "Safari"),
    ("applewebkit", "Apple Mail"),
)


def _ip() -> str:
    """O IP de quem pediu, só para classificar (nunca se grava)."""
    try:
        cab = frappe.request.headers if getattr(frappe, "request", None) else {}
        ip = (cab.get("X-Forwarded-For") or "").split(",")[0].strip() or cab.get("X-Real-Ip") or ""
        return ip or (frappe.local.request_ip or "")
    except Exception:  # noqa: BLE001
        return ""


def _agente() -> str:
    try:
        return (frappe.request.headers.get("User-Agent") or "")[:500] if getattr(frappe, "request", None) else ""
    except Exception:  # noqa: BLE001
        return ""


def dispositivo(ua: str) -> str:
    u = (ua or "").lower()
    if not u:
        return "Desconhecido"
    if "ipad" in u or "tablet" in u or ("android" in u and "mobile" not in u):
        return "Tablet"
    if any(x in u for x in ("iphone", "android", "mobile", "windows phone")):
        return "Telemóvel"
    if any(x in u for x in ("windows", "macintosh", "mac os x", "x11", "linux", "cros")):
        return "Computador"
    return "Desconhecido"


def programa(ua: str) -> str:
    u = (ua or "").lower()
    for chave, nome in _PROGRAMAS:
        if chave in u:
            return nome
    return ""


def automatico(ua: str, ip: str = "") -> bool:
    """Feito por um programa, não pela pessoa (só pelo pedido; os cliques em rajada vêem-se em `rajada`)."""
    u = (ua or "").strip()
    if not u or u == "Mozilla/5.0" or _ROBOS.search(u):
        return True
    try:
        if ip and ipaddress.ip_address(ip) in _APPLE:
            return True
    except ValueError:
        pass
    return False


def rajada(envio: str, agora=None) -> bool:
    """Um filtro de segurança segue todas as ligações de uma vez: 2 ou mais cliques do mesmo envio
    nos últimos 3 segundos tornam este (e esses) automáticos."""
    agora = agora or now_datetime()
    antes = frappe.get_all("Evento de Marketing", filters={
        "envio": envio, "tipo": "Clique", "quando": (">=", add_to_date(agora, seconds=-3))}, pluck="name")
    if len(antes) >= 2:
        for n in antes:
            frappe.db.set_value("Evento de Marketing", n, "automatico", 1, update_modified=False)
        return True
    return False


def registar(envio, tipo: str, *, ligacao_indice: int | None = None, ligacao: str | None = None,
             automatico_: bool | None = None, detalhe_ua: bool = True, quando=None) -> dict:
    """Grava o acontecimento e devolve-o. `envio` é o documento «Envio de Marketing»."""
    ua = _agente() if detalhe_ua else ""
    auto = automatico(ua, _ip()) if automatico_ is None else bool(automatico_)
    doc = frappe.get_doc({
        "doctype": "Evento de Marketing", "envio": envio.name, "campanha": envio.get("campanha"),
        "automacao": envio.get("automacao"), "email": envio.email, "tipo": tipo, "quando": quando or now_datetime(),
        "automatico": int(auto), "ligacao_indice": ligacao_indice, "ligacao": (ligacao or "")[:1000] or None,
        "dispositivo": dispositivo(ua) if ua else None, "programa": programa(ua) or None,
        "agente": ua or None,
    })
    doc.flags.ignore_permissions = True
    doc.db_insert()
    return {"name": doc.name, "automatico": auto}


# ── UTM nas ligações do próprio cliente (D3) ─────────────────────────────────

def _dominios_do_cliente() -> set:
    dominios = set()
    for b in frappe.get_all("Brand", fields=["orbit_site", "orbit_loja"]) if frappe.db.has_column("Brand", "orbit_site") else []:
        for v in (b.get("orbit_site"), b.get("orbit_loja")):
            d = _dominio(v)
            if d:
                dominios.add(d)
    try:
        import json
        c = frappe.db.get_single_value("Definicoes de Marketing", "contactos")
        d = _dominio((json.loads(c) if c else {}).get("site"))
        if d:
            dominios.add(d)
    except Exception:  # noqa: BLE001
        pass
    return dominios


def _dominio(v) -> str:
    v = (v or "").strip().lower()
    v = re.sub(r"^https?://", "", v).split("/")[0].split("?")[0]
    return v.removeprefix("www.")


def com_utm(url: str, campanha: str, indice: int) -> str:
    """Junta os UTM a uma ligação dos sites do cliente, sem pisar os que já lá estejam."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    try:
        p = urlsplit(url)
    except ValueError:
        return url
    host = (p.hostname or "").lower().removeprefix("www.")
    if p.scheme not in ("http", "https") or not host:
        return url
    if not any(host == d or host.endswith("." + d) for d in _dominios_do_cliente()):
        return url
    q = parse_qsl(p.query, keep_blank_values=True)
    ja = {k for k, _ in q}
    for k, v in (("utm_source", "orbit"), ("utm_medium", "email"), ("utm_campaign", campanha),
                 ("utm_content", f"ligacao-{indice + 1}")):
        if k not in ja:
            q.append((k, v))
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), p.fragment))
