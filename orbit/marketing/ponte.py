"""O que o portal da Stratechna pede a um tenant, pela ponte SSH.

Chega aqui por `/opt/orbit/scripts/marketing.sh <slug> <accao>` (comando
forçado da chave do portal), com o pedido em JSON pelo stdin. Cada função
recebe esse dicionário e devolve outro, que vai de volta ao portal.

O que entra é entrada, não instrução: só se aceitam as chaves escritas aqui,
com o tipo esperado. Uma chave desconhecida é ignorada, não gravada.

  definicoes  a marca (da identidade no portal) e o que o plano inclui
  opcoes      segmentos e assuntos que existem, para o portal escolher
  campanha    uma campanha proposta pela IA e já aprovada pela Stratechna;
              entra em «Para aprovação», à espera do cliente
  resultados  o estado e os números das campanhas, para os relatórios
"""

import json

import frappe
from frappe.utils import cint, get_datetime

from orbit.marketing import destinatarios, listas, modelos

_DEFINICOES = {
    "marca_nome": str, "logo_url": str, "cor_primaria": str, "cor_acento": str,
    "fonte_titulos": str, "fonte_texto": str, "legal_texto": str,
    "redes": dict, "contactos": dict, "marcas": list,
    "plano_nome": str, "plano_contactos": int, "plano_campanhas_mes": int,
    "plano_automacoes": str, "intervalo_minimo_dias": int,
    "plano_envios_mes": int, "responder_para": str,
}

_BLOCO = ("tipo", "rotulo", "titulo", "subtitulo", "texto", "botao_texto", "url", "imagem", "imagem_2", "imagem_3",
          "alinhar", "fundo", "cor_botao", "colunas", "maximo", "posicao", "margens",
          # F1b (03-12-2026): o portal pode mandar a regra dos produtos em vez da montra fixa
          "produtos_fonte", "produtos_categoria", "produtos_ids")
_TIPOS_DE_BLOCO = ('Título', 'Texto', 'Botão', 'Imagem', 'Imagem com título', 'Imagem e texto', 'Faixa de destaque', 'Faixa de chamada', 'Produtos', 'Produto em destaque', 'Vantagens em colunas', 'Números', 'Lista de artigos', 'Evento', 'Testemunho', 'Galeria', 'Cupão', 'Assinatura', 'Separador', 'Espaço')
_CAMPANHA = ("rotulo", "titulo", "modelo", "linha_assunto", "pre_cabecalho", "titulo_email", "subtitulo",
             "texto", "cta_texto", "cta_url", "imagem_topo", "destaque_texto", "destaque_subtexto",
             "evento_data", "evento_hora", "evento_local", "assinatura", "agendar_para", "marca",
             # 03-12-2026: nas propostas do portal é o portal que escolhe a caixa de envio
             "remetente")


def definicoes(pedido: dict) -> dict:
    d = frappe.get_single("Definicoes de Marketing")
    mudou = []
    for chave, tipo in _DEFINICOES.items():
        if chave not in pedido:
            continue
        v = pedido[chave]
        if tipo is dict:
            v = json.dumps(v if isinstance(v, dict) else {}, ensure_ascii=False)
        elif tipo is list:
            v = json.dumps(v if isinstance(v, list) else [], ensure_ascii=False)
        elif tipo is int:
            v = max(0, cint(v))
        else:
            v = str(v or "")[:2000] or None
        if d.get(chave) != v:
            d.set(chave, v)
            mudou.append(chave)
    if mudou:
        d.flags.ignore_permissions = True
        d.save()
    # 03-12-2026: o portal deixa de adivinhar a simulação pela configuração
    # dele — quem envia é o Orbit, por isso é o Orbit que diz se sai de facto.
    from orbit.marketing import envio
    falta = envio.falta_para_enviar(d)
    return {"ok": True, "mudou": mudou,
            "envio": {"modo": d.modo or "Simular", "simula": envio.simula(d), "falta": falta}}


def opcoes(pedido: dict) -> dict:
    base = destinatarios.contactaveis()
    if pedido.get("segmentos"):
        # 03-12-2026: «Destinatários agora» de uma campanha do portal — a mesma
        # conta que o envio faz (assunto, marca, união dos segmentos, sem repetidos).
        segs = [str(s) for s in pedido["segmentos"] if frappe.db.exists("Segmento de Marketing", str(s))]
        b = destinatarios.contactaveis(str(pedido.get("assunto") or "") or None,
                                       str(pedido.get("marca") or "") or None)
        quem = {r["email"] for s in segs for r in destinatarios.do_segmento(s, b)}
        if not pedido.get("marca") and len(destinatarios.marcas_da_conta()) > 1:
            quem = set()
        return {"ok": True, "destinatarios": len(quem),
                "por_segmento": {s: len(destinatarios.do_segmento(s, b)) for s in segs}}
    return {
        "ok": True,
        "contactaveis": len(base),
        "segmentos": [{"nome": s, "contactaveis": len(destinatarios.do_segmento(s, base))}
                      for s in frappe.get_all("Segmento de Marketing", pluck="name", order_by="name")],
        "assuntos": frappe.get_all("Assunto de Marketing", pluck="name", order_by="name"),
        "modelos": [m["nome"] for m in modelos.MODELOS.values()],
        # 29-11-2026: as listas por marca e público, para o portal escolher a de cada proposta
        "listas": listas.para_portal(),
        "marcas": destinatarios.marcas_da_conta(),
    }


def campanha(pedido: dict) -> dict:
    ref = str(pedido.get("portal_ref") or "").strip()
    if not ref:
        return {"ok": False, "erro": "falta a referência do portal"}
    existente = frappe.db.get_value("Campanha de Marketing", {"portal_ref": ref}, ["name", "estado"], as_dict=True)
    if existente:
        # Repetir o pedido (um corte de rede a meio) não cria outra campanha.
        return {"ok": True, "nome": existente.name, "estado": existente.estado, "repetido": True}

    segmentos = [s for s in pedido.get("segmentos") or [] if frappe.db.exists("Segmento de Marketing", s)]
    if not segmentos:
        return {"ok": False, "erro": "nenhum dos segmentos indicados existe neste tenant"}
    assunto = pedido.get("assunto")
    if assunto and not frappe.db.exists("Assunto de Marketing", assunto):
        return {"ok": False, "erro": f"o assunto «{assunto}» não existe neste tenant"}
    if pedido.get("modelo") not in modelos.POR_NOME:
        return {"ok": False, "erro": "modelo desconhecido"}

    valores = {k: pedido.get(k) for k in _CAMPANHA if pedido.get(k) not in (None, "")}
    if valores.get("agendar_para"):
        valores["agendar_para"] = get_datetime(valores["agendar_para"])
    doc = frappe.get_doc({
        "doctype": "Campanha de Marketing", **valores, "portal_ref": ref,
        "assunto_marketing": assunto or None,
        "segmentos": [{"segmento": s} for s in segmentos],
        "itens": [{k: i.get(k) for k in ("titulo", "texto", "url", "imagem")}
                  for i in (pedido.get("itens") or [])[:6] if isinstance(i, dict) and i.get("titulo")],
        "produtos": [{k: p.get(k) for k in ("nome", "preco", "preco_antigo", "etiqueta", "url", "imagem", "descricao")}
                     for p in (pedido.get("produtos") or [])[:6] if isinstance(p, dict) and p.get("nome")],
        # Os blocos montados no editor do portal chegam como estão: a campanha
        # sai como o cliente a aprovou lá.
        "blocos": [{k: b.get(k) for k in _BLOCO if b.get(k) not in (None, "")}
                   for b in (pedido.get("blocos") or [])[:30] if isinstance(b, dict) and b.get("tipo") in _TIPOS_DE_BLOCO],
    })
    doc.flags.do_portal = True
    cliente = str(pedido.get("aprovada_pelo_cliente") or "").strip()[:140]
    doc.flags.aprovada_no_portal = bool(cliente)
    doc.insert(ignore_permissions=True)
    quem = str(pedido.get("aprovada_por") or "a Stratechna")[:140]
    if cliente:
        doc.add_comment("Comment", f"Proposta pela Stratechna, revista por {quem} e aprovada no portal por "
                                   f"{cliente} em {pedido.get('aprovada_pelo_cliente_em') or '—'}.")
    else:
        doc.add_comment("Comment", f"Proposta pela Stratechna no portal e revista por {quem}. "
                                   "Falta a sua aprovação para sair.")
    return {"ok": True, "nome": doc.name, "estado": doc.estado}


def resultados(pedido: dict) -> dict:
    filtros = {}
    if pedido.get("desde"):
        filtros["modified"] = (">=", get_datetime(pedido["desde"]))
    campos = ["name", "titulo", "estado", "origem", "portal_ref", "agendar_para", "enviada_em",
              "destinatarios", "enviados", "aberturas", "cliques", "saidas", "falhas", "simulada",
              "aprovada_por", "aprovada_em", "modified"]
    from orbit.marketing import volume
    return {"ok": True, "volume": volume.estado(),
            "campanhas": frappe.get_all("Campanha de Marketing", filters=filtros, fields=campos,
                                        order_by="modified desc", limit=500)}


def relay(pedido: dict) -> dict:
    """A conta de envio pelo relay, criada ou actualizada pelo portal. A
    palavra-passe chega pelo stdin da ponte e fica no campo cifrado do Frappe;
    nunca vai à linha de comandos nem ao registo."""
    email = str(pedido.get("email_id") or "").strip().lower()
    if "@" not in email or not pedido.get("smtp_server") or not pedido.get("login"):
        return {"ok": False, "erro": "faltam o remetente, o servidor ou o utilizador do relay"}
    # 03-12-2026: uma conta por remetente (marketing@arnox.pt, marketing@shopinox.eu…). O Frappe escolhe a
    # conta de saída pelo endereço do remetente, por isso cada marca precisa da sua. A primeira é a
    # «Marketing (relay)» das Definições; as outras levam o endereço no nome.
    nome = frappe.db.get_value("Email Account", {"email_id": email, "email_account_name": ("like", "Marketing (relay)%")})
    if not nome:
        nome = ("Marketing (relay)" if not frappe.db.exists("Email Account", "Marketing (relay)")
                else f"Marketing (relay) · {email}")
    doc = frappe.get_doc("Email Account", nome) if frappe.db.exists("Email Account", nome) else \
        frappe.new_doc("Email Account")
    doc.update({"email_account_name": nome, "email_id": email, "enable_outgoing": 1, "enable_incoming": 0,
                "smtp_server": pedido["smtp_server"], "smtp_port": str(cint(pedido.get("smtp_port") or 587)),
                "use_tls": 1, "login_id_is_different": 1, "login_id": pedido["login"],
                "always_use_account_email_id_as_sender": 1,
                "always_use_account_name_as_sender_name": 0, "default_outgoing": 0,
                "send_unsubscribe_message": 0, "track_email_status": 0})
    if pedido.get("password"):
        doc.password = pedido["password"]
        doc.awaiting_password = 0
    doc.flags.ignore_permissions = True
    # Validar a ligação SMTP ao gravar não serve aqui: o relay só aceita
    # o remetente depois de o domínio estar verificado, e isso é assíncrono.
    doc.flags.ignore_validate = bool(pedido.get("sem_validar"))
    doc.save() if not doc.is_new() else doc.insert()
    d = frappe.get_single("Definicoes de Marketing")
    # A das Definições (a de recurso) só se troca se ainda não houver nenhuma ou se o portal o pedir.
    if not d.email_account or pedido.get("principal"):
        d.email_account = doc.name
    if pedido.get("conjunto_configuracao"):
        d.conjunto_configuracao = str(pedido["conjunto_configuracao"])[:140]
    d.flags.ignore_permissions = True
    d.save()
    return {"ok": True, "conta": doc.name}


def evento(pedido: dict) -> dict:
    """Uma devolução definitiva ou uma queixa, vinda do relay pelo portal."""
    from frappe.utils import now_datetime
    tipo = pedido.get("tipo")
    if tipo not in ("devolvido", "queixa"):
        return {"ok": False, "erro": "tipo de evento desconhecido"}
    t = str(pedido.get("token") or "")
    envio = frappe.db.get_value("Envio de Marketing", {"token": t}, ["name", "campanha", "email"], as_dict=True) if t else None
    emails = {str(e).strip().lower() for e in pedido.get("emails") or [] if "@" in str(e)}
    if envio:
        emails.add(envio.email.lower())
        frappe.db.set_value("Envio de Marketing", envio.name, {
            "estado": "Devolvido" if tipo == "devolvido" else "Queixa",
            "erro": str(pedido.get("detalhe") or "")[:300]}, update_modified=False)
        from orbit.marketing import eventos
        eventos.registar(frappe.get_doc("Envio de Marketing", envio.name),
                         "Devolução" if tipo == "devolvido" else "Queixa", automatico_=False, detalhe_ua=False)
    for email in emails:
        if not frappe.db.exists("Supressao de Marketing", email):
            frappe.get_doc({"doctype": "Supressao de Marketing", "email": email,
                            "motivo": "Devolvido" if tipo == "devolvido" else "Queixa",
                            "detalhe": str(pedido.get("detalhe") or "")[:500],
                            "campanha": envio.campanha if envio else None,
                            "data": now_datetime()}).insert(ignore_permissions=True)
        if tipo == "queixa":
            # Uma queixa é também uma saída: o CRM passa a dizê-lo.
            if not frappe.db.exists("Email Unsubscribe", {"email": email, "global_unsubscribe": 1}):
                frappe.get_doc({"doctype": "Email Unsubscribe", "email": email,
                                "global_unsubscribe": 1}).insert(ignore_permissions=True)
            for nome in frappe.get_all("Contact Email", filters={"email_id": email}, pluck="parent"):
                frappe.db.set_value("Contact", nome, {"mkt_estado": "Retirou", "unsubscribed": 1})
            for nome in frappe.get_all("CRM Lead", filters={"email": email}, pluck="name") \
                    if frappe.db.exists("DocType", "CRM Lead") else []:
                frappe.db.set_value("CRM Lead", nome, "mkt_estado", "Retirou")
    return {"ok": True, "suprimidos": sorted(emails), "envio": envio.name if envio else None}


def resumo_mes(pedido: dict) -> dict:
    """O mês de um tenant, para o relatório mensal do portal: cada campanha e
    cada automação com os números DO MÊS (contados pelos envios criados nele),
    e o movimento da lista."""
    from frappe.utils import get_first_day, get_last_day
    from orbit.marketing import destinatarios, volume
    ini = get_first_day(pedido.get("mes") or frappe.utils.nowdate())
    fim = get_last_day(ini)
    filtro = (">=", ini), ("<=", f"{fim} 23:59:59")
    def _numeros(chave, nome):
        r = frappe.db.sql(f"""SELECT COUNT(*) AS destinatarios,
                SUM(estado = 'Enviado') AS enviados, SUM(estado = 'Simulado') AS simulados,
                SUM(aberto_em IS NOT NULL) AS aberturas, SUM(clicado_em IS NOT NULL) AS cliques,
                SUM(saiu_em IS NOT NULL) AS saidas, SUM(estado IN ('Devolvido', 'Queixa', 'Falhou')) AS falhas
            FROM `tabEnvio de Marketing` WHERE {chave} = %s AND creation BETWEEN %s AND %s""",
            (nome, ini, f"{fim} 23:59:59"), as_dict=True)[0]
        return {k: cint(v) for k, v in r.items()}
    campanhas = []
    for c in frappe.get_all("Campanha de Marketing", filters={"estado": ("in", ["A enviar", "Enviada", "Pausada"])},
                            fields=["name", "titulo", "origem", "portal_ref", "modelo", "linha_assunto", "enviada_em"]):
        n = _numeros("campanha", c.name)
        if n["destinatarios"]:
            campanhas.append({**c, **n})
    automacoes = []
    for a in frappe.get_all("Automacao de Marketing", fields=["name", "tipo", "estado"]):
        n = _numeros("automacao", a.name)
        if n["destinatarios"] or a.estado == "Activa":
            automacoes.append({**a, **n})
    return {"ok": True, "mes": str(ini), "campanhas": campanhas, "automacoes": automacoes,
            "lista": {"contactaveis": len(destinatarios.contactaveis()),
                      "suprimidos_no_mes": frappe.db.count("Supressao de Marketing", {"data": ("between", [ini, fim])}),
                      "sairam_no_mes": frappe.db.count("Email Unsubscribe", {"creation": ("between", [ini, f"{fim} 23:59:59"])})},
            "volume": volume.estado() if str(ini) == str(get_first_day(frappe.utils.nowdate())) else None}


ACCOES = {"resumo_mes": resumo_mes, "definicoes": definicoes, "opcoes": opcoes, "campanha": campanha, "resultados": resultados,
          "relay": relay, "evento": evento}
