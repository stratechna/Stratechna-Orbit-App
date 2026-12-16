"""A saída das campanhas. Corre ao minuto (`scheduler_events` → cron).

Duas passagens:
  1. As campanhas aprovadas cuja hora chegou fixam os destinatários — no
     momento da saída e não no da aprovação: quem saiu entretanto já não
     recebe — e passam a «A enviar».
  2. Cada campanha a enviar põe na fila do Frappe um lote: o limite por hora
     dividido por sessenta. Uma lista de 3.000 a 200/hora leva 15 horas, e é
     essa a intenção — um domínio que despeja tudo de uma vez é tratado como
     spam antes de alguém ler a primeira mensagem.

Quem envia de facto é a fila do Frappe (`frappe.email.queue.flush`), pela
conta indicada nas definições. Daqui só se decide quem, quando e o quê.

Em simulação (o modo por omissão, e o que vale enquanto faltar a conta de
envio ou a identificação legal) o ciclo corre inteiro e nada entra na fila.
"""

import json
import math
import uuid

import frappe
from frappe.utils import cint, now_datetime

from orbit.marketing import ab, destinatarios, mensagem


def falta_para_enviar(d=None) -> list[str]:
    d = d or mensagem.definicoes()
    falta = []
    if not d.email_account:
        falta.append("a conta de envio (relay)")
    if not (d.legal_texto or "").strip():
        falta.append("a identificação legal do remetente")
    return falta


def _conta_de_envio(email: str | None) -> str | None:
    """O endereço, se for de uma conta do Orbit com envio ligado (senão o Frappe mandava pela conta por omissão)."""
    email = (email or "").strip().lower()
    if email and frappe.db.exists("Email Account", {"email_id": email, "enable_outgoing": 1}):
        return email
    return None


def de_e_responder(campanha, d=None) -> tuple[str | None, str | None]:
    """O «De» com o nome da marca e o «Responder a» com o email dela (04-12-2026). Antes saía «Marketing (relay)»
    — o nome da conta de envio — e as respostas iam para o email das Definições, que numa conta com várias marcas
    é o de uma só (na Stratechna era mb@mbontime.pt para as campanhas da Stratechna)."""
    from email.utils import formataddr
    d = d or mensagem.definicoes()
    de = remetente(campanha, d)
    try:
        ident = mensagem.identidade(d, campanha.get("marca"), campanha.get("dominio"))
    except Exception:   # noqa: BLE001 — sem identidade, fica como estava
        ident = {}
    nome = (ident.get("nome") or "").strip()
    responder = ((ident.get("contactos") or {}).get("email") or d.get("responder_para") or "").strip() or None
    return (formataddr((nome, de)) if de and nome else de), responder


def remetente(campanha, d=None) -> str | None:
    """De onde sai a campanha (03-12-2026, regra do Vítor):
      1. o remetente da própria campanha — nas propostas do portal é o portal que o escolhe;
      2. o da marca da campanha — «Enviar o email marketing a partir de» na Marca ou, vazio, a conta de envio
         do domínio do site da marca (marketing@arnox.pt para a Arnox);
      3. a conta das Definições de Marketing."""
    # 06-12-2026 (regra do Vítor): uma marca nunca envia pela conta de outra. Uma conta serve à marca se for do
    # domínio do site dela ou se for a escolhida à mão na Marca («Enviar o email marketing a partir de»); sem
    # nenhuma, devolve None e a campanha fica parada com o aviso (antes caía na conta das Definições, que na JF é
    # a marketing@arnox.pt — uma campanha da JFusados sairia da Arnox).
    d = d or mensagem.definicoes()
    marca = campanha.get("marca")
    b = (frappe.db.get_value("Brand", marca, ["orbit_email_marketing", "orbit_site"], as_dict=True) or {}) \
        if marca and frappe.db.exists("Brand", marca) else {}
    escolhido = _conta_de_envio(campanha.get("remetente"))
    if escolhido and (not b or serve_a_marca(escolhido, b)):
        return escolhido
    if b:
        escolhido = _conta_de_envio(b.get("orbit_email_marketing"))
        if escolhido:
            return escolhido
        dominio = dominio_da_marca(b)
        if dominio:
            # Só as contas do relay: as caixas do CRM do mesmo domínio (info@…) também enviam, mas pelo
            # servidor de correio e sem as devoluções do relay — nunca servem para campanhas.
            contas = frappe.get_all("Email Account", filters={"enable_outgoing": 1,
                                                              "email_id": ("like", f"%@{dominio}"),
                                                              "email_account_name": ("like", "Marketing (relay)%")},
                                    pluck="email_id", order_by="email_account_name")
            if contas:
                return contas[0]
    geral = frappe.db.get_value("Email Account", d.email_account, "email_id") if d.email_account else None
    if geral and b and not serve_a_marca(geral, b):
        return None
    return geral


def dominio_da_marca(b) -> str:
    dominio = (b.get("orbit_site") or "").lower().strip().removeprefix("https://").removeprefix("http://")
    return dominio.split("/")[0].removeprefix("www.")


def serve_a_marca(email: str, b) -> bool:
    """A conta é desta marca: do domínio do site dela, ou a escolhida à mão na Marca. Marca sem site: qualquer."""
    email = (email or "").strip().lower()
    dominio = dominio_da_marca(b)
    if not dominio:
        return True
    return email.endswith("@" + dominio) or email == (b.get("orbit_email_marketing") or "").strip().lower()


def sem_conta_da_marca(campanha, d=None) -> str | None:
    """O aviso quando a marca da campanha não tem conta de envio sua (e por isso a campanha não pode sair)."""
    if not campanha.get("marca") or remetente(campanha, d):
        return None
    return (f"a marca {campanha.get('marca')} não tem conta de envio própria — indique «Enviar o email marketing "
            "a partir de» na Marca (uma conta do Orbit com envio ligado, do domínio da marca)")


def simula(d=None) -> bool:
    d = d or mensagem.definicoes()
    return d.modo != "Real" or bool(falta_para_enviar(d))


def _por_pessoa(campanha, quem: list):
    """F5 do editor (04-12-2026): o que muda de pessoa para pessoa, decidido ao sair e guardado no envio (o email e
    os cliques seguem-no): os blocos «Mostrar só a» um segmento que ela não vê, e os produtos «Para cada pessoa»."""
    from orbit.marketing import loja_produtos
    blocos = [b for b in (campanha.get("blocos") or []) if b.tipo]
    publicos = {}
    for b in blocos:
        if b.get("mostrar_a"):
            if b.mostrar_a not in publicos:
                publicos[b.mostrar_a] = {x["email"] for x in destinatarios.do_segmento(b.mostrar_a, quem)}
    por_pessoa = [b for b in blocos if b.tipo in loja_produtos.TIPOS and b.get("produtos_fonte") == loja_produtos.POR_PESSOA]

    def dados(r) -> dict:
        out = {}
        ocultos = [b.name for b in blocos if b.get("mostrar_a")
                   and (r["email"] in publicos[b.mostrar_a]) != ((b.get("mostrar_modo") or "").startswith("A quem está") or not b.get("mostrar_modo"))]
        if ocultos:
            out["ocultos"] = ocultos
        if por_pessoa:
            out["produtos_bloco"] = {b.name: loja_produtos.para_a_pessoa(b.as_dict(), campanha.get("marca"), r["email"])
                                     for b in por_pessoa if b.name not in ocultos}
        return out
    return dados


def preparar(campanha) -> int:
    from orbit.marketing import loja_produtos, volume
    # F1b (03-12-2026): antes de sair, a loja é lida outra vez — o que esgotou sai, o preço é o de agora
    for aviso in loja_produtos.fixar(campanha):
        campanha.add_comment("Comment", aviso)
    quem = destinatarios.da_campanha(campanha)
    if not volume.cabe(len(quem)):
        # A verificação ao submeter pode ter ficado desactualizada (outras
        # campanhas saíram entretanto). Pára aqui e diz porquê.
        campanha.db_set("estado", "Pausada")
        campanha.add_comment("Comment", "Não saiu: " + volume.recusa(len(quem)))
        return 0
    por_pessoa = _por_pessoa(campanha, quem)
    # E8 (04-12-2026): teste A/B do assunto e hora habitual de cada pessoa (orbit/marketing/ab.py)
    papeis, estado_ab, nota = [""] * len(quem), None, ""
    if cint(campanha.get("ab_activo")) and (campanha.get("ab_assunto_b") or "").strip():
        if len(quem) < ab.MINIMO_LISTA:
            estado_ab, nota = "Sem teste (lista pequena)", f"; sem teste A/B (menos de {ab.MINIMO_LISTA} destinatários, sai com o assunto A)"
        else:
            papeis, estado_ab = ab.repartir(len(quem), campanha.get("ab_percentagem")), "A testar"
            nota = f"; teste A/B com {papeis.count('A')} + {papeis.count('B')}, os outros {papeis.count('')} esperam pelo vencedor"
    horas = ab.horas_habituais([r["email"] for r in quem]) \
        if cint(campanha.get("melhor_hora")) and estado_ab != "A testar" else {}
    if horas:
        nota += f"; {len(horas)} à hora habitual de cada um"
    for r, papel in zip(quem, papeis):
        h = horas.get((r["email"] or "").strip().lower())
        dados = por_pessoa(r)
        frappe.get_doc({
            "doctype": "Envio de Marketing", "campanha": campanha.name, "email": r["email"],
            "estado": "Em espera" if estado_ab == "A testar" and not papel else "Na fila",
            "variante": papel or None, "enviar_apos": ab.hora_de_saida(h) if h is not None else None,
            "referencia_doctype": r["doctype"], "referencia_nome": r["name"],
            "nome_destinatario": " ".join(x for x in (r.get("nome"), r.get("apelido")) if x)[:140],
            "token": uuid.uuid4().hex, **({"dados": json.dumps(dados, ensure_ascii=False)} if dados else {}),
        }).insert(ignore_permissions=True)
    campanha.db_set({"estado": "A enviar", "destinatarios": len(quem), "simulada": int(simula()),
                     **({"ab_estado": estado_ab} if estado_ab else {})})
    campanha.add_comment("Info", f"Saída começou: {len(quem)} destinatários{nota}"
                         + (" (simulação: nada sai)" if simula() else ""))
    return len(quem)


def _registo(e) -> dict:
    """O destinatário como o modelo o precisa: nome e base legal, lidos agora
    do CRM (a base legal pode ter mudado desde que se fixou a lista)."""
    campos = ["mkt_base_legal", "mkt_estado"] + (["first_name"] if e.referencia_doctype in ("Contact", "CRM Lead") else [])
    v = frappe.db.get_value(e.referencia_doctype, e.referencia_nome, campos, as_dict=True) or {}
    return {"nome": v.get("first_name") or (e.nome_destinatario or "").split(" ")[0],
            "mkt_base_legal": v.get("mkt_base_legal"), "mkt_estado": v.get("mkt_estado")}


# O travão. Acima destas taxas, nas primeiras centenas de envios, alguma coisa
# está errada com a lista — e continuar é o que põe o domínio do cliente nas
# listas negras. A Google corta acima de 0,3% de queixas; aqui pára-se muito
# antes. Só se avalia a partir de AMOSTRA envios, senão uma devolução nos
# primeiros dez dava 10%.
AMOSTRA = 100
TECTO_DEVOLUCOES = 0.05
TECTO_QUEIXAS = 0.001


def _chave(dono) -> str:
    return "automacao" if dono.doctype == "Automacao de Marketing" else "campanha"


def travao(nome: str, chave: str = "campanha") -> str | None:
    """A razão para parar esta campanha (ou automação), ou None."""
    c = frappe.db.sql(f"""SELECT SUM(estado IN ('Enviado', 'Devolvido', 'Queixa')) AS saidos,
            SUM(estado = 'Devolvido') AS devolvidos, SUM(estado = 'Queixa') AS queixas
        FROM `tabEnvio de Marketing` WHERE {chave} = %s""", nome, as_dict=True)[0]
    saidos = cint(c.saidos)
    if saidos < AMOSTRA:
        return None
    if cint(c.devolvidos) / saidos > TECTO_DEVOLUCOES:
        return f"{cint(c.devolvidos)} devoluções em {saidos} envios (acima de {TECTO_DEVOLUCOES:.0%})"
    if cint(c.queixas) / saidos > TECTO_QUEIXAS:
        return f"{cint(c.queixas)} queixas de spam em {saidos} envios (acima de {TECTO_QUEIXAS:.1%})"
    return None


def pausar(campanha, razao: str) -> None:
    campanha.db_set("estado", "Pausada")
    if campanha.doctype == "Automacao de Marketing":
        for e in frappe.get_all("Envio de Marketing", filters={"automacao": campanha.name, "estado": "Na fila"}, pluck="name"):
            frappe.db.set_value("Envio de Marketing", e, "estado", "Cancelado")
    campanha.add_comment("Comment", f"Parada automaticamente: {razao}. "
                                    "Reveja a lista antes de retomar.")
    aprovador = campanha.aprovada_por
    if aprovador:
        frappe.get_doc({"doctype": "Notification Log", "for_user": aprovador, "type": "Alert",
                        "document_type": campanha.doctype, "document_name": campanha.name,
                        "subject": f"«{campanha.get('titulo') or campanha.name}» parada: {razao}"}).insert(ignore_permissions=True)


def lote_por_passagem(d) -> int:
    """Quantos envios saem em cada passagem do `processar` para cumprir o limite por hora.

    O `processar` está marcado para cada minuto, mas o agendador do Frappe só acorda de
    `scheduler_tick_interval` em `scheduler_tick_interval` segundos (4 min por omissão desde a
    v15). Dividir o limite por 60 dava um quarto do ritmo: 200/hora saía a 60/hora (16-12-2026,
    Boas Festas da Arnox). O lote conta-se pelo intervalo real entre passagens."""
    from frappe.utils.scheduler import get_scheduler_tick
    intervalo = max(60, cint(get_scheduler_tick()) or 60)
    return max(1, math.ceil(cint(d.limite_hora or 200) * intervalo / 3600))


def despachar(campanha, lote: int | None = None) -> None:
    """Faz sair um lote de uma campanha ou de uma automação. Para uma
    automação a fila não acaba — volta a encher na corrida seguinte — e a
    simulação lê-se a cada passagem, porque ela vive meses."""
    chave = _chave(campanha)
    razao = travao(campanha.name, chave)
    if razao:
        pausar(campanha, razao)
        return
    if chave == "campanha" and ab.ver_teste(campanha):
        actualizar_contagens(campanha.name, chave)   # o teste A/B segura o resto da lista até ao vencedor
        return
    d = mensagem.definicoes()
    lote = lote or lote_por_passagem(d)
    # E8: quem tem hora habitual só sai a partir dela (`enviar_apos`)
    fila = frappe.db.sql(f"""SELECT name FROM `tabEnvio de Marketing` WHERE {chave} = %s AND estado = 'Na fila'
        AND (enviar_apos IS NULL OR enviar_apos <= %s) ORDER BY creation LIMIT %s""",
                         (campanha.name, now_datetime(), cint(lote)), as_dict=True)
    if not fila:
        por_sair = chave == "campanha" and frappe.db.count(
            "Envio de Marketing", {"campanha": campanha.name, "estado": ("in", ["Na fila", "Em espera"])})
        if chave == "campanha" and not por_sair:
            campanha.db_set({"estado": "Enviada", "enviada_em": now_datetime()})
        actualizar_contagens(campanha.name, chave)
        return
    simulada = cint(campanha.simulada) if chave == "campanha" else int(simula(d))
    de, responder = de_e_responder(campanha, d)
    if not de and not simulada:
        # 06-12: sem conta da marca não sai — o Frappe mandaria pela conta por omissão, de outra marca
        pausar(campanha, sem_conta_da_marca(campanha, d) or "não há conta de envio")
        return
    for linha in fila:
        e = frappe.get_doc("Envio de Marketing", linha.name)
        r = _registo(e)
        # A última verificação: entre a fixação da lista e este minuto, a
        # pessoa pode ter saído ou alguém pode ter mudado o CRM.
        if r.get("mkt_estado") != "Pode receber":
            e.db_set({"estado": "Saltado", "erro": "deixou de poder receber"})
            continue
        if simulada:
            e.db_set({"estado": "Simulado", "enviado_em": now_datetime()})
            continue
        try:
            m = mensagem.compor(campanha, r, e.token, json.loads(e.dados) if e.get("dados") else None)
            if e.get("variante") == "B" and (campanha.get("ab_assunto_b") or "").strip():
                m["assunto"] = mensagem._pessoal(campanha.ab_assunto_b, r)
            # Os cabeçalhos X- passam pelo Frappe tal e qual. São eles que
            # deixam o portal ligar uma devolução ou queixa do relay ao envio
            # certo, no tenant certo.
            cabecalhos = {"X-Orbit-Envio": e.token, "X-Orbit-Tenant": (frappe.local.site or "").split(".")[0]}
            if d.conjunto_configuracao:
                cabecalhos["X-SES-CONFIGURATION-SET"] = d.conjunto_configuracao
            q = frappe.sendmail(
                recipients=[e.email], sender=de, subject=m["assunto"], message=m["html"],
                email_headers=cabecalhos, reply_to=responder,
                reference_doctype="Envio de Marketing", reference_name=e.name,
                add_unsubscribe_link=0, with_container=False, delayed=True, raw_html=True,
                # Os modelos MJML já levam os estilos em linha. A folha do
                # Frappe por cima mudava o desenho do email do cliente.
                add_css=False, send_priority=0)
            if q:
                mensagem.acrescentar_cabecalhos(q.name, m["sair_um_clique"])
            e.db_set({"estado": "Enviado", "enviado_em": now_datetime(),
                      "email_queue": q.name if q else None})
        except Exception as x:  # noqa: BLE001
            # O sítio exacto do erro vai com ele: «NoneType has no attribute
            # get» sozinho não diz se falhou a mensagem, a conta ou a fila.
            sitio = [l.strip() for l in frappe.get_traceback().splitlines() if l.strip().startswith("File ")][-3:]
            e.db_set({"estado": "Falhou", "erro": (f"{type(x).__name__}: {x} | " + " | ".join(sitio))[:1000]})
            frappe.log_error(f"Campanha {campanha.name}", frappe.get_traceback())


def actualizar_contagens(nome: str, chave: str = "campanha") -> None:
    """Os números da campanha (ou automação), a partir dos envios. A fila do
    Frappe diz o que falhou depois de entregue a ela."""
    for e in frappe.get_all("Envio de Marketing", filters={chave: nome, "estado": "Enviado",
                                                           "email_queue": ("is", "set")},
                            fields=["name", "email_queue"]):
        if frappe.db.get_value("Email Queue", e.email_queue, "status") == "Error":
            frappe.db.set_value("Envio de Marketing", e.name, "estado", "Falhou", update_modified=False)
    c = frappe.db.sql("""SELECT
            SUM(estado IN ('Enviado', 'Simulado')) AS enviados,
            SUM(aberto_em IS NOT NULL) AS aberturas, SUM(clicado_em IS NOT NULL) AS cliques,
            SUM(saiu_em IS NOT NULL) AS saidas, SUM(estado = 'Falhou') AS falhas
        FROM `tabEnvio de Marketing` WHERE {chave} = %s""".replace("{chave}", chave), nome, as_dict=True)[0]
    doctype = "Automacao de Marketing" if chave == "automacao" else "Campanha de Marketing"
    frappe.db.set_value(doctype, nome, {k: cint(v) for k, v in c.items()}, update_modified=False)


def processar() -> None:
    agora = now_datetime()
    for nome in frappe.get_all("Campanha de Marketing",
                               filters={"estado": "Aprovada", "agendar_para": ("<=", agora)}, pluck="name"):
        try:
            preparar(frappe.get_doc("Campanha de Marketing", nome))
            frappe.db.commit()
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
            frappe.log_error(f"Abrir a campanha {nome}", frappe.get_traceback())
    for doctype, filtro in (("Campanha de Marketing", {"estado": "A enviar"}),
                            ("Automacao de Marketing", {"estado": "Activa"})):
        for nome in frappe.get_all(doctype, filters=filtro, pluck="name"):
            try:
                despachar(frappe.get_doc(doctype, nome))
                frappe.db.commit()
            except Exception:  # noqa: BLE001
                frappe.db.rollback()
                frappe.log_error(f"Despachar {doctype} {nome}", frappe.get_traceback())


def contagens_do_dia() -> None:
    """De hora a hora: as aberturas e cliques chegam muito depois da saída."""
    for nome in frappe.get_all("Campanha de Marketing", filters={"estado": ("in", ["A enviar", "Enviada"]),
                               "modified": (">=", frappe.utils.add_days(now_datetime(), -30))}, pluck="name"):
        actualizar_contagens(nome)
    for nome in frappe.get_all("Automacao de Marketing", pluck="name"):
        actualizar_contagens(nome, "automacao")
    frappe.db.commit()
