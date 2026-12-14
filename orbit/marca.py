"""Põe a grelha de módulos no estado em que a vendemos.

O desenho de cada módulo NÃO se decide aqui. O frontend monta o caminho a partir
da app dona do módulo — `assets/<app>/icons/desktop_icons/<estilo>/<nome>.svg`
(frappe/public/js/frappe/utils/utils.js, get_desktop_icon) — e só cai no
`logo_url` da base de dados quando esse ficheiro não existe. Como o Frappe, o
ERPNext e o HR trazem essas pastas cheias, os nossos símbolos entram por ficheiro,
na construção da imagem (Containerfile.marca), e não por definição.

Tentou-se o contrário: mudar o campo `app` dos Desktop Icon para `orbit`, para
o caminho apontar para cá. Lê bem no papel e parte a casa — `build_folder_map`
(sidebar_header.js) só mostra na barra lateral de cada app os ícones cujo `app`
é o dela, e os módulos do ERPNext desapareciam de lá. O campo `app` é a relação
de propriedade, não um apontador para ficheiros.

O que fica para a base de dados são as duas decisões de produto:

  sincronizar()  as fichas que as apps trazem em ficheiro voltam à tabela. O
                 `bench migrate` não as repõe — são um comando à parte
                 (`bench sync-desktop-icons`) — e já se viu a tabela cair de 49
                 para 13 linhas sem ninguém lhe tocar, deixando a grelha vazia.
  achatar()      cada módulo é uma app vendável, logo nenhum fica pendurado
                 noutro: sobem à grelha tanto os que estavam dentro da pasta
                 «Accounting» como os que estavam dentro das apps ERPNext,
                 Frappe HR e Framework.

Corre no `after_migrate`, o último passo de qualquer actualização.
"""

import os

import frappe


def garantir_grelha():
    """A secretária do Frappe tem de ser a grelha de ícones — é sobre ela que o orbit.js monta o Início.

    Desde o Frappe 16.62 (02-12-2026) há «Desktop Settings › desktop_page» com «Apps» por omissão num site novo:
    um tenant criado assim abria sem o Início do Orbit (visto no ensaio da imagem). Os tenants antigos já estavam
    em «Desktop Icons». O Frappe anuncia em frappe/desk/RETIRING.md que a grelha vai ser retirada — quando isso
    chegar a uma base, o Início tem de passar para o ecrã «Apps» antes de se aprovar essa base.
    """
    if not frappe.db.exists("DocType", "Desktop Settings"):
        return
    if frappe.db.get_single_value("Desktop Settings", "desktop_page") != "Desktop Icons":
        frappe.db.set_single_value("Desktop Settings", "desktop_page", "Desktop Icons")
        frappe.clear_cache()
        print("Orbit: secretária passada à grelha de ícones (Desktop Settings)")


def sincronizar():
    """Reimporta as fichas de Desktop Icon que cada app traz em ficheiro.

    É o mesmo que faz `bench sync-desktop-icons`, que não corre no migrate.
    """
    from frappe.modules.import_file import import_file_by_path
    from frappe.modules.utils import get_app_level_directory_path

    lidos, importados = 0, 0
    for app in frappe.get_installed_apps():
        pasta = get_app_level_directory_path("desktop_icon", app)
        if not os.path.isdir(pasta):
            continue
        for f in sorted(os.listdir(pasta)):
            if not f.endswith(".json"):
                continue
            lidos += 1
            if import_file_by_path(os.path.join(pasta, f), force=True, ignore_version=True):
                importados += 1

    frappe.db.commit()
    _limpar_cache()
    aviso = f"Orbit: fichas de ícones — {lidos} lidas, {importados} importadas"
    print(aviso)
    frappe.logger().info(aviso)


def achatar():
    """Traz à grelha os módulos que estão pendurados noutro ícone.

    Dois casos, e durante algum tempo só um estava tratado:

    - **Pastas.** O ERPNext mete nove módulos de contabilidade dentro de uma
      pasta «Accounting». A pasta era o único ícone sem desenho nenhum.
    - **Apps.** Outros vinte e quatro — Vendas, Compras, Inventário, Produção,
      os do RH, os do sistema — são filhos dos ícones ERPNext, Frappe HR e
      Framework, e abriam-se só por dentro dessas apps. Como dois desses pais
      estão escondidos, havia módulos sem caminho nenhum a partir do ecrã.

    A decisão de produto é a mesma para os dois casos: cada módulo é uma app
    vendável e mostra-se ao lado das outras. Quem quiser a vista por app tem-na
    na barra lateral de cada uma, que não é tocada aqui.
    """
    pastas, promovidos = [], 0
    for icone in frappe.get_all("Desktop Icon", fields=["name", "label", "icon_type"]):
        filhos = frappe.get_all("Desktop Icon", filters={"parent_icon": icone.label},
                                pluck="name")
        if not filhos:
            continue
        if icone.icon_type == "Folder":
            frappe.db.set_value("Desktop Icon", icone.name, "icon_type", "Link",
                                update_modified=False)
        for f in filhos:
            frappe.db.set_value("Desktop Icon", f, "parent_icon", "", update_modified=False)
        pastas.append(f"{icone.label} (+{len(filhos)})")
        promovidos += len(filhos)

    frappe.db.commit()
    _limpar_cache()
    aviso = (f"Orbit: {promovidos} módulos promovidos à grelha — "
             + (", ".join(pastas) or "nenhum"))
    print(aviso)
    frappe.logger().info(aviso)


def _limpar_cache():
    # a lista de ficheiros e os ícones são lidos no arranque e ficam no boot
    frappe.cache.delete_key("desktop_icons")
    frappe.cache.delete_key("bootinfo")
    frappe.clear_cache()


# ── Atalhos para os módulos que vivem fora do Frappe ────────────────────────
# O Mail, o Docs, o Sign e o Booking são sistemas separados, cada um no
# seu domínio. Entram na grelha como Desk Icon com link externo — o mesmo
# mecanismo que o Frappe usa para o CRM e o Helpdesk, que também têm frontend
# próprio.
#
# Vivem aqui e não num script à parte por uma razão aprendida à força: instalar
# qualquer app corre «Creating Desktop Icons», que re-sincroniza a tabela e apaga
# o que não reconhece. Foi assim que estes cinco desapareceram. Recriá-los no
# after_install e no after_migrate fecha esse buraco de vez.

# A ordem é a da grelha. O Meet é um CAMINHO DO PRÓPRIO SITE e não um endereço:
# o atalho tem de passar pelo site do cliente para o token de sessão ser emitido
# com a identidade dele (ver orbit/meet.py).
ATALHOS = [
    # S8 de docs/PLANO-ORBIT-SUBDOMINIOS.md (D10): o Mail no endereço do correio do cliente — ver _mail_do_tenant.
    {"nome": "Mail", "url": "https://{mail}", "simbolo": "mail", "ordem": 1},
    # O Docs é um arquivo por cliente (05-11-2026, R4): <slug>.docs.orbit.stratechna.com — ver _docs_do_tenant.
    {"nome": "Docs", "url": "https://{docs}", "simbolo": "docs", "ordem": 2},
    # O Sign é uma instância por cliente quando a tem (03-12-2026: a JF em sign.orbit.shopinox.eu) — ver _sign_do_tenant.
    {"nome": "Sign", "url": "https://{sign}", "simbolo": "sign", "ordem": 3},
    # O Events e o Social saíram do Orbit a 05-11-2026 (decisão do Vítor, DP1/DP7 de
    # docs/PLANO-PENDENCIAS-ORBIT-PRIMEIRO.md): são ferramentas internas da Stratechna, o
    # cliente vê as redes e os inscritos no portal e no CRM. Os atalhos antigos apagam-se em
    # repor_atalhos (RETIRADOS).
    {"nome": "Meet", "url": "/api/method/orbit.meet.entrar", "simbolo": "meet", "ordem": 6},
    {"nome": "Chat", "url": "https://{chat}", "simbolo": "chat", "ordem": 7},
    # O Booking é um só endereço para todos os tenants do mesmo domínio de apps
    # (como o Docs): lá dentro cada pessoa vê os negócios a que tem acesso.
    {"nome": "Booking", "url": "https://booking.{dominio}", "simbolo": "booking", "ordem": 9},
    # O Marketing vive dentro do Frappe (módulo desta app) mas não tem
    # espaço de trabalho próprio: entra na grelha pelo mesmo mecanismo, com um
    # caminho do próprio site, e abre na lista de campanhas — que é onde o
    # trabalho começa.
    {"nome": "Marketing", "url": "/app/campanha-de-marketing", "simbolo": "marketing", "ordem": 8},
    # 27-11-2026 (Vítor): o atalho «Propostas» (lista de Orçamentos no ecrã antigo, /app/quotation) saiu — as
    # propostas fazem-se nos Orçamentos do ecrã novo, em Operações › Propostas. Apaga-se em RETIRADOS.
    # 24-11-2026 (pedido do Vítor): o portal da Stratechna em todos os tenants e para todas as pessoas — cada
    # utilizador do Orbit é contado (e faturado) no portal; lá dentro cada um vê o que as permissões lhe dão.
    {"nome": "Portal", "url": "https://portal.stratechna.com", "simbolo": "portal", "ordem": 11, "sempre": True},
]


# Atalhos que já existiram e saíram do Orbit: repor_atalhos apaga-os em cada tenant.
RETIRADOS = ("Events", "Social", "Propostas")


# As apps com frontend próprio, que já vêm na grelha e só precisam do símbolo
# certo. O rótulo é o da base de dados, não o que se lê no ecrã.
MARCAS_APPS = {
    "Frappe CRM": "crm",
    "Helpdesk": "desk",
    "Wiki": "wiki",
    "Frappe HR": "rh",
}


def _dominio_do_tenant() -> str:
    """O domínio onde vivem os módulos de fora. Configurável por site em
    site_config.json (`orbit_dominio_apps`); por omissão, o nosso."""
    return frappe.conf.get("orbit_dominio_apps") or "stratechna.com"


def _chat_do_tenant() -> str:
    """O endereço da organização do Chat. Cada cliente tem a sua num subdomínio
    (`<slug>.chat.orbit.stratechna.com`); a nossa ficou na raiz, por ter sido a
    primeira. O slug vem do site_config (`orbit_slug`) e, na falta dele, do
    primeiro pedaço do nome do site — que é como o aprovisionamento o forma.

    `orbit_chat_host` ganha a tudo, e existe porque o Zulip RESERVA uma lista de
    subdomínios: o tenant `demo` não pôde ter a organização em `demo.chat…`
    («Subdomain reserved») e ficou em `orbitdemo.chat…`. Sem esta chave, o
    atalho da grelha apontava para um endereço que não existe."""
    explicito = frappe.conf.get("orbit_chat_host")
    if explicito:
        return explicito
    slug = frappe.conf.get("orbit_slug") or (frappe.local.site or "").split(".")[0]
    raiz = "chat.orbit.stratechna.com"
    return raiz if slug in ("", "stratechna", "orbit") else f"{slug}.{raiz}"


def _mail_do_tenant() -> str:
    """O webmail deste tenant. `orbit_mail_host` (ex.: mail.shopinox.eu, o mesmo nome do correio, servido pelo BDS como
    procurador do SOGo) ganha a tudo; por omissão, o SOGo directo da casa (mail.orbit.<orbit_dominio_apps>).
    Não se deriva do host_name: um domínio cujo correio não é nosso (ex.: no Zoho) não tem webmail em mail.<domínio>."""
    return frappe.conf.get("orbit_mail_host") or f"mail.orbit.{_dominio_do_tenant()}"


def _sign_do_tenant() -> str:
    """O endereço do Sign (DocuSeal) deste tenant. O partilhado sign.<domínio> é o da Stratechna, e no DocuSeal todos
    os utilizadores de uma conta vêem os mesmos documentos — por isso um cliente com Sign tem instância própria
    (sign-<slug> no servidor das apps, 03-12-2026) e o endereço dela em `orbit_sign_host`."""
    return frappe.conf.get("orbit_sign_host") or f"sign.{_dominio_do_tenant()}"


def _docs_do_tenant() -> str:
    """O endereço do Docs deste tenant. O da Stratechna ficou em docs.<domínio>; cada cliente tem o seu arquivo em
    <slug>.docs.orbit.stratechna.com, criado na compra por docs-novo-cliente.sh (05-11-2026). `orbit_docs_host`
    ganha a tudo (ex.: um domínio próprio do cliente)."""
    explicito = frappe.conf.get("orbit_docs_host")
    if explicito:
        return explicito
    slug = frappe.conf.get("orbit_slug") or (frappe.local.site or "").split(".")[0]
    if slug in ("", "stratechna", "orbit"):
        return f"docs.{_dominio_do_tenant()}"
    return f"{slug}.docs.orbit.stratechna.com"


def repor_atalhos():
    """Os atalhos da grelha que não vêm de nenhuma app (os sete módulos de fora
    do Frappe, e o Marketing), com endereço deste tenant.

    Durante algum tempo houve DOIS sítios a escrever estas mesmas fichas: esta
    função (no `after_migrate`) e um guião `orbit_atalhos.py` no servidor, com
    uma lista em JSON. Escreviam valores diferentes no campo `app` e em
    `logo_url`, e ganhava o último a correr — o Meet e o Chat só existiam num
    deles. Agora a lista é só esta, e o guião do servidor chama-a.

    O símbolo vem da app (`/assets/orbit/icons/apps/`) e não de `/files`: um
    ficheiro carregado para os ficheiros públicos de um site não viaja com a
    app, e cada tenant novo ficava a precisar de uma cópia.
    """
    dominio = _dominio_do_tenant()
    chat = _chat_do_tenant()
    criados, mantidos = [], 0
    for a in ATALHOS:
        if a.get("precisa") and not frappe.db.exists("DocType", a["precisa"]):
            continue
        url = a["url"].format(dominio=dominio, chat=chat, docs=_docs_do_tenant(), mail=_mail_do_tenant(),
                           sign=_sign_do_tenant())
        valores = {
            "link": url,
            "app": "orbit",
            "icon_type": "App",
            "link_type": "External",
            "logo_url": f"/assets/orbit/icons/apps/{a['simbolo']}.svg",
            "bg_color": "gray",
            "standard": 1,
            "hidden": 0,
            "idx": a["ordem"],
        }
        existente = frappe.db.get_value("Desktop Icon", {"label": a["nome"]}, "name")
        if existente:
            frappe.db.set_value("Desktop Icon", existente, valores, update_modified=False)
            mantidos += 1
            continue
        frappe.get_doc(dict(doctype="Desktop Icon", label=a["nome"], **valores)).insert(
            ignore_permissions=True)
        criados.append(a["nome"])

    retirados = frappe.get_all("Desktop Icon", filters={"label": ["in", RETIRADOS], "app": "orbit"},
                               pluck="name")
    for nome in retirados:
        frappe.delete_doc("Desktop Icon", nome, ignore_permissions=True, force=True)

    # As apps que têm frontend próprio não passam pelos símbolos dos módulos: o
    # `get_desktop_icon` não encontra ficheiro para o rótulo delas e cai no
    # `logo_url`. Sem isto, o RH aparecia com o logótipo verde do Frappe HR no
    # meio dos nossos quadrados, e o CRM, o Desk e o Wiki dependiam de ficheiros
    # carregados à mão em /files — que não viajam com a app.
    for rotulo, simbolo in MARCAS_APPS.items():
        nome = frappe.db.get_value("Desktop Icon", {"label": rotulo}, "name")
        if nome:
            frappe.db.set_value("Desktop Icon", nome, "logo_url",
                                f"/assets/orbit/icons/apps/{simbolo}.svg",
                                update_modified=False)

    frappe.db.commit()
    frappe.cache.delete_key("desktop_icons")
    frappe.cache.delete_key("bootinfo")
    frappe.clear_cache()

    aviso = f"Orbit: atalhos — {len(criados)} criados, {mantidos} actualizados, {len(retirados)} retirados (domínio {dominio})"
    print(aviso)
    frappe.logger().info(aviso)


# ── Nomes dos módulos ───────────────────────────────────────────────────────
# Regra: marca não se traduz, função traduz-se.
#
# Os módulos que vendemos têm nome de produto — aparecem assim no catálogo, nos
# domínios (docs., sign., events.) e nas propostas. Traduzi-los na interface
# criaria duas designações para a mesma coisa. Os módulos do ERPNext e do RH
# descrevem uma função, e essa é em português.
#
# O Frappe passa os rótulos por `_()` (frappe/apps.py), por isso o doctype
# Translation é o ponto de extensão certo — e a tradução é por frase inteira, não
# por pedaço, portanto "Stock Entry" não é afectado por traduzirmos "Stock".

NOMES = {
    # função → português
    "Assets": "Ativos",
    "Buying": "Compras",
    "Selling": "Vendas",
    "Stock": "Inventário",
    "Manufacturing": "Produção",
    "Subcontracting": "Subcontratação",
    "Quality": "Qualidade",
    "Projects": "Projetos",
    "Payments": "Pagamentos",
    "Banking": "Bancos",
    "Taxes": "Impostos",
    "Budget": "Orçamentos",
    "Financial Reports": "Relatórios financeiros",
    "Accounts Setup": "Configuração de contas",
    "Account Setup": "Configuração de contas",
    "Share Management": "Participações",
    "Subscription": "Subscrições",
    "Accounting": "Contabilidade",
    "Invoicing": "Faturação",
    "Organization": "Organização",
    "ERPNext Settings": "Definições",
    "Support": "Suporte",
    "Automation": "Automação",
    "Printing": "Impressão",
    # «Email» já não se traduz como «Contas de correio» (18-10-2026): a tradução é da
    # frase inteira, e «Email» é também o rótulo de todos os campos de email — a coluna
    # da lista de leads aparecia como «Contas de correio». Fica «Email» (translations/*.csv).
    # Recursos humanos
    "HR Setup": "Configuração de RH",
    "Recruitment": "Recrutamento",
    "Leaves": "Ausências",
    "Payroll": "Processamento salarial",
    "Expenses": "Despesas",
    "Performance": "Desempenho",
    "Tenure": "Antiguidade",
    # O «&» da tradução do Frappe foge ao estilo dos restantes.
    "Shift & Attendance": "Turnos e assiduidade",
    "Tax & Benefits": "Impostos e benefícios",
    # marca → fica como está; só se encurta o que vinha com o nome do fabricante
    "Frappe CRM": "CRM",
    "Helpdesk": "Desk",
    "ERPNext": "ERP",
    "Frappe HR": "RH",
    "HR": "RH",
}

# A página de construção do Frappe é ferramenta de quem programa, não um módulo
# do cliente. Fica escondida em vez de traduzida.
ESCONDER = ("Framework", "Frappe Framework", "Build")


def repor_nomes():
    # 18-10-2026: os nomes já não se gravam como `Translation` (só existiam na língua do sistema, e quem
    # estava em en/es/fr via «Helpdesk» e «Frappe CRM»). Vivem em orbit/translations/{pt,en,es,fr}.csv,
    # gerados a partir de NOMES (ver translations/LEIA-ME.md); `orbit.lingua.garantir` apaga as linhas antigas.
    idioma = frappe.db.get_single_value("System Settings", "language") or "pt"
    novas, actualizadas = 0, 0
    escondidos = 0
    for rotulo in ESCONDER:
        for nome in frappe.get_all("Desktop Icon", filters={"label": rotulo}, pluck="name"):
            frappe.db.set_value("Desktop Icon", nome, "hidden", 1, update_modified=False)
            escondidos += 1
        if frappe.db.exists("Workspace", rotulo):
            frappe.db.set_value("Workspace", rotulo, "is_hidden", 1, update_modified=False)

    frappe.db.commit()
    frappe.cache.delete_key("desktop_icons")
    frappe.cache.delete_key("bootinfo")
    frappe.clear_cache()

    aviso = (f"Orbit: nomes — {novas} traduções novas, {actualizadas} actualizadas, "
             f"{escondidos} ícones escondidos (idioma {idioma})")
    print(aviso)
    frappe.logger().info(aviso)


# ── Convites do fabricante ──────────────────────────────────────────────────
# O Frappe v16 pergunta uma vez a quem é System Manager se quer trocar a grelha
# de ícones pela navegação nova — num diálogo em inglês, com link para a
# documentação dele. Qual é o desenho do Orbit decidimo-lo nós; não é uma
# pergunta para pôr ao cliente, e muito menos nessa língua.
#
# Desliga-se pela mesma bandeira que o «não voltes a perguntar» do próprio
# Frappe grava (frappe/utils/new_navigation_nudge.py), e não por remendo ao
# código dele. Fica aqui porque a bandeira é limpa de propósito em releases
# futuras: sem isto, o convite voltava a aparecer ao fim de cada actualização.
CONVITES_A_CALAR = ("skip_new_navigation_prompt",)


def calar_convites():
    from frappe.utils import cint

    calados = 0
    for bandeira in CONVITES_A_CALAR:
        if not cint(frappe.defaults.get_global_default(bandeira)):
            frappe.defaults.set_global_default(bandeira, 1)
            calados += 1
    frappe.db.commit()
    frappe.clear_cache()

    aviso = f"Orbit: convites do fabricante — {calados} calados"
    print(aviso)
    frappe.logger().info(aviso)


def wiki_publicada():
    """O ícone «Wiki» da grelha do Frappe (/desk) abre a Wiki publicada (/wiki), não a área antiga (/app/wiki).

    14-12-2026 (auditoria #19): o ícone vem da app Wiki em ficheiro e o `sincronizar` reimporta-o com
    `/app/wiki` em cada migrate, por isso corre a seguir a ele (`_POR_DE_PE`). Só muda o endereço.
    """
    if "wiki" not in frappe.get_installed_apps() or not frappe.db.exists("DocType", "Desktop Icon"):
        return
    mudados = 0
    for nome in frappe.get_all("Desktop Icon", filters={"label": "Wiki", "link": "/app/wiki"}, pluck="name"):
        frappe.db.set_value("Desktop Icon", nome, "link", "/wiki", update_modified=False)
        mudados += 1
    if mudados:
        frappe.db.commit()
        _limpar_cache()
    print(f"Orbit: ícone Wiki → /wiki ({mudados})")


def pagina_pos():
    """A página do ponto de venda só para quem pode ler as faturas POS.

    14-12-2026 (auditoria #21): onde as permissões das faturas POS foram restringidas (Custom DocPerm, p. ex. na JF
    os papéis de vendas deixaram de as ler), a página `point-of-sale` continuava permitida a Sales User/Manager — e
    a ERPNext repõe os papéis da página em cada actualização. Só tira papéis à página, nunca acrescenta; sem
    permissões próprias nas faturas POS (o padrão) não mexe em nada.
    """
    if not frappe.db.exists("Page", "point-of-sale") or not frappe.db.exists("DocType", "POS Invoice"):
        return
    if not frappe.db.exists("Custom DocPerm", {"parent": "POS Invoice"}):
        return
    podem = set(frappe.get_all("Custom DocPerm", filters={"parent": "POS Invoice", "read": 1, "permlevel": 0},
                               pluck="role"))
    if not podem:
        return
    tirados = []
    for r in frappe.get_all("Has Role", filters={"parenttype": "Page", "parent": "point-of-sale"}, fields=["name", "role"]):
        if r.role not in podem:
            frappe.db.delete("Has Role", {"name": r.name})
            tirados.append(r.role)
    if tirados:
        frappe.db.commit()
        frappe.clear_cache()
    print("Orbit: página do ponto de venda — papéis retirados: " + (", ".join(tirados) or "nenhum"))
