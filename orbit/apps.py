"""As apps do Orbit: quais são, quem as tem, e o que o ecrã faz com isso.

Até aqui um tenant recebia só as apps Frappe que tinha comprado — `bench
install-app` do que foi pago e mais nada. Isso é isolamento a sério: o que não
está instalado não existe. Mas tinha dois buracos:

1. As apps que vivem fora do Frappe (Mail, Docs, Sign, Events, Social, Meet,
   Chat) não passam por `install-app`. Estavam sempre na grelha, comprasse-se
   ou não.
2. Uma app não comprada desaparecia. O cliente não fica a saber que existe, e
   nós perdemos a venda. A decisão (15-09-2026) é o contrário: mostra-se tudo,
   o que não está subscrito fica a cinzento e leva ao portal.

A lista do que está activo vem do `site_config.json` do próprio site, na chave
`orbit_apps`, escrita pelo aprovisionamento a partir das subscrições. Ausente ou
`"completo"` significa tudo activo — assim os sites que já existiam não mudam de
comportamento por esta alteração entrar.

ATENÇÃO à diferença entre o cinzento e o fechado. O cinzento é vista: quem
souber o endereço da app passa à mesma. O fechado é `install-app` para as apps
Frappe e aprovisionamento para as de fora. Esta lista serve a vista; não é, nem
pode passar a ser, o mecanismo de segurança.
"""

import frappe

# Nome no ecrã → como se identifica em cada sítio.
#
#   codigo    o código de faturação (billing_plan_map / SKU da loja)
#   frappe    a app Frappe que a serve, quando é o caso — é o que `install-app`
#             instala e o que determina se existe mesmo
#   rotulo    o rótulo do Desktop Icon, para casar com a grelha
APPS = {
    "crm":      {"codigo": "W1500010", "frappe": "crm",      "rotulo": "Frappe CRM", "nome": "CRM"},
    "desk":     {"codigo": "W1500011", "frappe": "helpdesk", "rotulo": "Helpdesk",   "nome": "Desk"},
    "projects": {"codigo": "W1500012", "frappe": "erpnext",  "rotulo": "Projects",   "nome": "Projects"},
    "rh":       {"codigo": "W1500013", "frappe": "hrms",     "rotulo": "Frappe HR",  "nome": "RH"},
    "wiki":     {"codigo": "W1500014", "frappe": "wiki",     "rotulo": "Wiki",       "nome": "Wiki"},
    "docs":     {"codigo": "W1500015", "frappe": None,       "rotulo": "Docs",       "nome": "Docs"},
    "sign":     {"codigo": "W1500016", "frappe": None,       "rotulo": "Sign",       "nome": "Sign"},
    "mail":     {"codigo": "W1500017", "frappe": None,       "rotulo": "Mail",       "nome": "Mail"},
    "meet":     {"codigo": "W1500018", "frappe": None,       "rotulo": "Meet",       "nome": "Meet"},
    "chat":     {"codigo": "W1500019", "frappe": None,       "rotulo": "Chat",       "nome": "Chat"},
    "erp":      {"codigo": "W1500021", "frappe": "erpnext",  "rotulo": "ERP",        "nome": "ERP"},
    # Events (W1500020) e Social (W1500022) saíram do Orbit a 05-11-2026 (DP1/DP7): já não
    # aparecem na grelha, nem a cinzento. Um «events»/«social» que ainda esteja no orbit_apps
    # de um tenant é ignorado por activas().
    # O Stratechna Booking (marcações de serviços) vive no portal, em booking.<domínio das
    # apps>: a equipa entra com a conta do portal e escolhe o negócio. Vem no Orbit
    # completo e vende-se à parte (W1500023 Booking, W1500024 Booking Pro) — §20.2 do
    # plano das marcações. O cinzento leva ao nível de entrada.
    "booking":  {"codigo": "W1500023", "frappe": None,       "rotulo": "Booking",    "nome": "Booking"},
    # O email marketing vende-se nos planos Launch/Grow/Lead Mail (W0502), não
    # como app do Orbit por utilizador. O código é o do plano de entrada, que é
    # para onde o cinzento leva quem não o tem.
    "marketing": {"codigo": "W0502001", "frappe": "orbit",   "rotulo": "Marketing",  "nome": "Marketing"},
}

# Onde o cliente vai subscrever o que lhe falta.
PORTAL = "https://portal.stratechna.com/metodos-pagamento"
LOJA = "https://stratechna.com/produto"


def activas() -> set[str]:
    """As apps a que este tenant tem direito.

    `orbit_apps` no site_config: lista de nomes, ou "completo". Ausente também
    é tudo — um site criado antes disto existir não pode perder apps só porque
    passámos a saber contá-las.
    """
    valor = frappe.conf.get("orbit_apps")
    if not valor or valor == "completo":
        return set(APPS)
    if isinstance(valor, str):
        valor = [p.strip() for p in valor.split(",")]
    return {p for p in valor if p in APPS}


def _por_rotulo() -> dict:
    return {d["rotulo"]: nome for nome, d in APPS.items()}


def _marca_do_orbit() -> dict | None:
    """16-12-2026 (Inês): o logótipo da marca principal deste Orbit, para o lado da saudação da página inicial.

    É o da Identidade de Marca do portal (chega às Definições de Marketing com as outras definições). A faixa é
    escura: primeiro o logótipo para fundo escuro; só com o de fundo claro, o ecrã assenta-o numa placa branca.
    Na casa não se repete — a marca da Stratechna já está à direita da faixa."""
    try:
        from orbit.marketing.mensagem import definicoes, entrada_da_marca

        d = definicoes()
        nome = (d.marca_nome or "").strip()
        if not nome or nome.lower() == "stratechna":
            return None
        logos = (entrada_da_marca(nome, d) or {}).get("logotipos") or {}
        url = logos.get("escuro") or logos.get("claro") or d.logo_url
        if not url:
            return None
        return {"nome": nome, "logo": url, "placa": not logos.get("escuro")}
    except Exception:
        frappe.log_error(title="Orbit: logótipo da marca na página inicial")
        return None


def acrescentar_ao_boot(bootinfo) -> None:
    """Põe no arranque o que o ecrã precisa de saber para pintar a cinzento.

    Vai no boot e não numa chamada à parte porque a grelha desenha-se de uma
    vez: um pedido extra deixaria os cartões a saltar de cor depois de já
    estarem no ecrã.
    """
    act = activas()
    # Assistência Stratechna (21-10-2026, Vítor): quem está em assistência tem de poder ajudar em qualquer serviço que
    # exista neste tenant — o Marketing (app orbit, sempre instalada) em especial. Activa-se o que está mesmo
    # instalado; as apps de fora do Frappe só existem se aprovisionadas, e essas continuam como estão.
    from orbit.entrada_unica import em_assistencia
    if em_assistencia():
        instaladas = set(frappe.get_installed_apps())
        act = act | {n for n, d in APPS.items() if d["frappe"] and d["frappe"] in instaladas}
    bootinfo.orbit_apps = {
        "activas": sorted(act),
        "inactivas": {
            d["rotulo"]: {"nome": d["nome"], "codigo": d["codigo"]}
            for nome, d in APPS.items() if nome not in act
        },
        "portal": PORTAL,
        # 22-11-2026: com a interface nova, a grelha abre as apps do /orbit (uma app por separador).
        "interface_nova": bool(frappe.conf.get("orbit_interface_nova")),
        "marca": _marca_do_orbit(),
    }
