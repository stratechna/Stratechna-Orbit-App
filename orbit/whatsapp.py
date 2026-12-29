"""WhatsApp no CRM do Orbit — a porta do webhook da Meta (27-11-2026).

docs/PLANO-WHATSAPP-ORBIT.md (D3) no repositório stratechna-work.

O motor é o `frappe_whatsapp` (MIT) com a integração nativa do Frappe CRM. O
webhook dele (`frappe_whatsapp.utils.webhook.webhook`) é público e NÃO verifica
a assinatura da Meta — qualquer pessoa que soubesse o endereço podia meter
mensagens falsas no CRM. Por isso, pelo `override_whitelisted_methods` do
hooks.py, esse mesmo endereço passa por aqui:

  * GET (verificação do endereço pela Meta) → segue tal e qual para o
    `frappe_whatsapp`, que confere o `hub.verify_token` da conta;
  * POST (mensagens e estados) → só segue se o `X-Hub-Signature-256` for o HMAC
    SHA-256 do corpo com o segredo da app da Meta (`orbit_whatsapp_app_secret`
    no site_config ou no common_site_config). Sem segredo configurado, recusa:
    melhor não receber do que receber sem saber de quem.

Os sites sem o `frappe_whatsapp` instalado respondem 404, como antes.
"""

import hashlib
import hmac
import re
from urllib.parse import unquote

import frappe
from frappe.utils import cint


def _segredo() -> str:
    return (frappe.conf.get("orbit_whatsapp_app_secret") or "").strip()


def assinatura_valida(corpo: bytes, cabecalho: str, segredo: str) -> bool:
    """`sha256=<hex>` do HMAC do corpo tal como chegou (antes de qualquer leitura de JSON)."""
    if not (segredo and cabecalho and cabecalho.startswith("sha256=")):
        return False
    esperado = hmac.new(segredo.encode(), corpo or b"", hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecalho[len("sha256="):].strip().lower())


@frappe.whitelist(allow_guest=True)
def webhook():
    if "frappe_whatsapp" not in frappe.get_installed_apps():
        frappe.local.response.http_status_code = 404
        return "Não existe"

    from frappe_whatsapp.utils import webhook as fw

    if frappe.request.method == "GET":
        return fw.get()

    corpo = frappe.request.get_data(cache=True) or b""
    if not assinatura_valida(corpo, frappe.get_request_header("X-Hub-Signature-256") or "", _segredo()):
        frappe.log_error(
            title="WhatsApp: pedido recusado (assinatura da Meta inválida ou sem segredo)",
            message=f"IP {frappe.local.request_ip}, {len(corpo)} bytes",
        )
        frappe.local.response.http_status_code = 403
        return "Assinatura inválida"

    if _so_estados_desconhecidos(frappe.local.form_dict):
        return "ok"
    # Assinatura confirmada: o pedido é da Meta. Corre como sistema — chega sem sessão («Guest») e o CRM, ao avisar o
    # responsável de uma lead nova, lê-a com verificação de permissões (403 «Guest não tem acesso a Lead do CRM»).
    # O set_user limpa o frappe.local.form_dict (onde o Frappe já leu o JSON da Meta): guarda-se e repõe-se.
    dados = frappe.local.form_dict
    frappe.set_user("Administrator")
    frappe.local.form_dict = dados
    # 11-12-2026: um código de verificação do Instagram foi recusado 10 vezes (417) e perdeu-se sem rasto — o
    # frappe_whatsapp não trata todos os tipos de mensagem e um erro desfazia tudo, também o registo do pedido. Agora
    # qualquer erro fica no Error Log com o corpo da Meta, a mensagem entra como texto (ou, se nem isso, vai direita ao
    # Chat) e a Meta recebe sempre «ok»: repetir o mesmo pedido nunca dava outro resultado.
    try:
        fw.post()
    except Exception:  # noqa: BLE001
        erro = frappe.get_traceback()
        frappe.db.rollback()
        frappe.log_error(title="WhatsApp: mensagem da Meta não gravada pelo frappe_whatsapp",
                         message=f"{erro}\n\nCorpo da Meta:\n{corpo[:20000].decode('utf-8', 'replace')}")
        frappe.db.commit()
        _recuperar(dados)
    return "ok"


def _texto_de(m: dict) -> str:
    """O texto legível de qualquer tipo de mensagem: corpo, legenda, botão, interactiva — senão o tipo."""
    t = m.get("type") or "desconhecido"
    v = m.get(t) if isinstance(m.get(t), dict) else {}
    for chave in ("body", "text", "caption", "title", "emoji"):
        if isinstance(v.get(chave), str) and v[chave].strip():
            return v[chave].strip()
    for sub in v.values():  # interactive.button_reply.title, etc.
        if isinstance(sub, dict):
            for chave in ("title", "body", "text", "id"):
                if isinstance(sub.get(chave), str) and sub[chave].strip():
                    return sub[chave].strip()
    erros = "; ".join(e.get("title") or e.get("message") or "" for e in (m.get("errors") or []) if isinstance(e, dict))
    return f"[mensagem do tipo «{t}»{': ' + erros if erros else ''}]"


def _recuperar(dados):
    """Depois de o frappe_whatsapp falhar: cada mensagem recebida entra como texto; se nem isso, segue para o Chat."""
    try:
        valor = dados["entry"][0]["changes"][0]["value"]
    except Exception:  # noqa: BLE001
        return
    mensagens = valor.get("messages") or []
    if not mensagens:
        return
    perfil = next((c.get("profile", {}).get("name") for c in valor.get("contacts") or [] if c.get("profile")), None)
    phone_id = (valor.get("metadata") or {}).get("phone_number_id")
    conta = frappe.db.get_value("WhatsApp Account", {"phone_id": phone_id}, "name") if phone_id else None
    for m in mensagens:
        texto = _texto_de(m)
        if m.get("id") and frappe.db.exists("WhatsApp Message", {"message_id": m["id"]}):
            continue
        try:
            frappe.get_doc({
                "doctype": "WhatsApp Message", "type": "Incoming", "from": m.get("from"), "message": texto,
                "message_id": m.get("id"), "content_type": "text", "profile_name": perfil, "whatsapp_account": conta,
            }).insert(ignore_permissions=True)
            frappe.db.commit()
        except Exception:  # noqa: BLE001
            frappe.db.rollback()
            frappe.log_error(title="WhatsApp: mensagem recuperada não gravada", message=frappe.get_traceback())
            frappe.db.commit()
            if (frappe.conf.get("orbit_whatsapp_chat") or {}).get("chave"):
                quem = perfil or "+" + "".join(c for c in (m.get("from") or "") if c.isdigit())
                try:
                    _publicar(quem, f"**{quem}** escreveu no WhatsApp (não ficou no CRM):\n> {texto[:1500]}")
                except Exception:  # noqa: BLE001
                    frappe.log_error(title="WhatsApp: aviso no Chat falhou", message=frappe.get_traceback())


def _so_estados_desconhecidos(d) -> bool:
    """Estados (entregue/lida) de mensagens que o Orbit não conhece — p. ex. as enviadas pela caixa da Meta. O
    `update_message_status` do frappe_whatsapp rebenta com 500 e a Meta repetia o pedido durante dias."""
    try:
        v = d["entry"][0]["changes"][0]
    except Exception:  # noqa: BLE001
        return False
    val = v.get("value") or {}
    if v.get("field") != "messages" or val.get("messages"):
        return False
    ids = [x.get("id") for x in (val.get("statuses") or []) if x.get("id")]
    return not any(frappe.db.exists("WhatsApp Message", {"message_id": i}) for i in ids)


# ── W3 (D4–D6): a mensagem na ficha certa, lead para números novos, aviso no Chat ─────────────────────────────
ORIGEM = "WhatsApp"
FICHAS = ("CRM Lead", "CRM Deal", "Contact")


def _digitos(doc) -> str:
    n = doc.get("from") if doc.type == "Incoming" else doc.get("to")
    return "".join(c for c in (n or "") if c.isdigit())


def ligar_ficha(doc, method=None):
    """validate — depois do do Frappe CRM. O WhatsApp manda o número com o indicativo e sem «+» («351964…»); o CRM lê-o
    como número da Índia (país por omissão) e procura-o inteiro, por isso «964 …» guardado na ficha nunca casava.
    Com o «+» o phonenumbers reconhece o país e o CRM procura pelo número nacional."""
    if doc.reference_doctype and doc.reference_name:
        return
    dig = _digitos(doc)
    if len(dig) < 8:
        return
    try:
        from crm.integrations.api import get_contact_lead_or_deal_from_number
        nome, dt = get_contact_lead_or_deal_from_number("+" + dig)
    except Exception:  # noqa: BLE001
        nome = dt = None
    if nome:
        doc.reference_doctype, doc.reference_name = dt, nome


def _origem():
    if not frappe.db.exists("CRM Lead Source", ORIGEM):
        frappe.get_doc({"doctype": "CRM Lead Source", "source_name": ORIGEM}).insert(ignore_permissions=True)
    return ORIGEM


def _criar_lead(doc) -> str:
    dig = _digitos(doc)
    perfil = (doc.get("profile_name") or "").strip()
    primeiro, _, resto = (perfil or ("+" + dig)).partition(" ")
    dono = (frappe.conf.get("orbit_whatsapp_responsavel") or "").strip()
    lead = frappe.get_doc({
        "doctype": "CRM Lead", "first_name": primeiro[:140], "last_name": resto[:140] or None,
        "mobile_no": "+" + dig, "source": _origem(),
        "lead_owner": dono if dono and frappe.db.exists("User", {"name": dono, "enabled": 1}) else None,
    })
    lead.insert(ignore_permissions=True)
    return lead.name


def mensagem_nova(doc, method=None):
    """after_insert — corre antes do on_update do CRM, que avisa os responsáveis da ficha: por isso a lead nasce aqui.
    As enviadas (pelo CRM ou por automações) vão para o mesmo tópico do Chat, para a conversa se ler inteira nos dois
    sítios; as que nasceram no próprio Chat não (já lá estão)."""
    if doc.get("content_type") == "reaction":
        return
    if doc.type == "Outgoing":
        if (doc.reference_doctype and doc.reference_name and not frappe.flags.orbit_whatsapp_do_chat
                and (frappe.conf.get("orbit_whatsapp_chat") or {}).get("chave")):
            frappe.enqueue("orbit.whatsapp.eco_chat", queue="short", nome=doc.name, enqueue_after_commit=True)
        return
    if doc.type != "Incoming":
        return
    if not (doc.reference_doctype and doc.reference_name):
        try:
            nome = _criar_lead(doc)
        except Exception:  # noqa: BLE001
            frappe.log_error(title="WhatsApp: não foi possível criar a lead", message=frappe.get_traceback())
            return
        doc.db_set({"reference_doctype": "CRM Lead", "reference_name": nome}, update_modified=False)
    if (frappe.conf.get("orbit_whatsapp_chat") or {}).get("chave"):
        frappe.enqueue("orbit.whatsapp.avisar_chat", queue="short", nome=doc.name, enqueue_after_commit=True)


def _titulo(dt, dn) -> str:
    campo = {"CRM Lead": "lead_name", "CRM Deal": "organization", "Contact": "full_name"}.get(dt)
    return (campo and frappe.db.get_value(dt, dn, campo)) or dn


def avisar_chat(nome: str):
    """No canal «WhatsApp» do Chat da organização: quem, a mensagem e a ligação à ficha (desde 06-12 a mensagem inteira,
    porque se responde ali)."""
    doc = frappe.get_doc("WhatsApp Message", nome)
    quem = (doc.get("profile_name") or "").strip() or "+" + _digitos(doc)
    texto = f"**{quem}** escreveu no WhatsApp:\n{_citacao(doc)}\n\n[Abrir a ficha]({_url_ficha(doc)})\n" \
            f"*Responda aqui para enviar pelo WhatsApp (comece por {NOTA} para uma nota só da equipa).*"
    titulo = _titulo(doc.reference_doctype, doc.reference_name) if doc.reference_name else quem
    _publicar(titulo, texto)


# ── 06-12-2026: responder por ambos — Chat → WhatsApp e CRM → tópico do Chat ──────────────────────────────────
# O que uma pessoa escreve no tópico de um contacto do canal «WhatsApp» segue para o número dele, registado na ficha
# como as respostas do CRM (WhatsApp Message «Outgoing», com a pessoa como dona); o que se responde no CRM aparece no
# tópico. A ficha do tópico lê-se da ligação «Abrir a ficha» da última mensagem do robô no tópico. Notas só da equipa:
# começar por «//». Passadas 24 h da última mensagem do cliente a Meta só aceita modelos: o robô avisa e não envia.
NOTA = "//"
CHAVE_ULTIMO = "orbit_whatsapp_chat_ultimo"
JANELA_HORAS = 24
# As duas formas: a do CRM de origem (mensagens até 29-12-2026) e a do /orbit (orbit/enderecos.py)
_RE_FICHA = re.compile(r"(?:/crm/|/orbit(?:\?app=[a-z]+)?#/)(leads|deals|contacts|lead|negocio|contacto)/([A-Za-z0-9._@%+-]+)")
_DT_URL = {"leads": "CRM Lead", "deals": "CRM Deal", "contacts": "Contact",
           "lead": "CRM Lead", "negocio": "CRM Deal", "contacto": "Contact"}


def _url_ficha(doc) -> str:
    from orbit.enderecos import para
    if doc.reference_doctype in FICHAS:
        return para(doc.reference_doctype, doc.reference_name, absoluto=True)
    return para("WhatsApp Message", doc.name, absoluto=True)


def _citacao(doc) -> str:
    t = (doc.message or "").strip()
    if not t:
        return f"> ({doc.content_type})"
    t = t[:1500] + ("…" if len(t) > 1500 else "")
    return "\n".join("> " + linha for linha in t.splitlines())


def _publicar(topico: str, texto: str):
    """Mensagem do robô «WhatsApp» (só envia) no canal."""
    import requests
    from orbit import marca
    cfg = frappe.conf.get("orbit_whatsapp_chat") or {}
    r = requests.post(f"https://{marca._chat_do_tenant()}/api/v1/messages", auth=(cfg["email"], cfg["chave"]),
                      data={"type": "stream", "to": cfg.get("canal") or "WhatsApp", "topic": (topico or "WhatsApp")[:60],
                            "content": texto}, timeout=20)
    if r.status_code >= 400:
        frappe.log_error(title="WhatsApp: mensagem no Chat falhou", message=f"{r.status_code} {r.text[:300]}")


def eco_chat(nome: str):
    """CRM → Chat: a resposta enviada pelo CRM (ou por uma automação) no tópico do contacto."""
    doc = frappe.get_doc("WhatsApp Message", nome)
    if doc.get("status") == "Failed":
        return
    quem = frappe.utils.get_fullname(doc.owner) if doc.owner not in ("Administrator", "Guest") else "Orbit"
    texto = f"**{quem}** respondeu pelo CRM:\n{_citacao(doc)}\n\n[Abrir a ficha]({_url_ficha(doc)})"
    _publicar(_titulo(doc.reference_doctype, doc.reference_name), texto)


def _reagir(mid: int, emoji: str = "check"):
    import requests
    from orbit import chat_crm
    email, chave = chat_crm._robo()
    try:
        requests.post(f"{chat_crm._base()}/api/v1/messages/{cint(mid)}/reactions", auth=(email, chave),
                      data={"emoji_name": emoji}, timeout=20)
    except Exception:  # noqa: BLE001
        pass


def _ficha_do_topico(canal: str, topico: str):
    """A ficha da última ligação «/crm/…» que os robôs deixaram no tópico."""
    from orbit import chat_crm
    narrow = [{"operator": "channel", "operand": canal}, {"operator": "topic", "operand": topico}]
    robos = chat_crm._robos()
    for m in reversed(chat_crm._mensagens(narrow, anchor="newest", antes=200)):
        if m.get("sender_id") not in robos:
            continue
        for tipo, nome in reversed(_RE_FICHA.findall(m.get("content") or "")):
            dt, dn = _DT_URL[tipo], unquote(nome)
            if frappe.db.exists(dt, dn):
                return dt, dn
    return None


def _ultima_recebida(dt: str, dn: str):
    """A última mensagem recebida do cliente desta ficha (também da lead de onde o negócio nasceu, e vice-versa)."""
    refs = [(dt, dn)]
    if dt == "CRM Lead":
        refs += [("CRM Deal", d) for d in frappe.get_all("CRM Deal", {"lead": dn}, pluck="name")]
    elif dt == "CRM Deal":
        lead = frappe.db.get_value("CRM Deal", dn, "lead")
        if lead:
            refs.append(("CRM Lead", lead))
    melhor = None
    for rdt, rdn in refs:
        m = frappe.get_all("WhatsApp Message", {"type": "Incoming", "reference_doctype": rdt, "reference_name": rdn},
                           ["name", "from", "creation"], order_by="creation desc", limit=1)
        if m and (not melhor or m[0].creation > melhor.creation):
            melhor = m[0]
    return melhor


def _para_whatsapp(texto: str) -> str:
    """Markdown do Chat → formatação do WhatsApp (*negrito*, menções em texto)."""
    t = re.sub(r"@_?\*\*([^*|]+)(\|\d+)?\*\*", r"\1", texto)
    t = re.sub(r"\*\*(.+?)\*\*", r"*\1*", t)
    return t.strip()


def _da_chat(m: dict, canal: str, robos: set):
    if m.get("sender_id") in robos:
        return
    texto = (m.get("content") or "").strip()
    if not texto or texto.startswith(NOTA):
        return
    topico = m.get("subject") or ""
    ficha = _ficha_do_topico(canal, topico)
    if not ficha:
        _publicar(topico, "⚠️ Não enviado: este tópico não tem ficha do CRM. Responda pelo tópico do aviso do contacto.")
        return
    dt, dn = ficha
    ultima = _ultima_recebida(dt, dn)
    if not ultima or not ultima.get("from"):
        _publicar(topico, "⚠️ Não enviado: esta ficha ainda não tem nenhuma mensagem recebida pelo WhatsApp.")
        return
    modelo = None
    if frappe.utils.time_diff_in_hours(frappe.utils.now_datetime(), ultima.creation) > JANELA_HORAS:
        modelo = _modelo_retomar()
        if not modelo:
            _publicar(topico, f"⚠️ Não enviado: passaram mais de {JANELA_HORAS} h desde a última mensagem do cliente e a "
                              "Meta só deixa enviar um modelo aprovado. Use o separador WhatsApp da ficha no CRM.")
            return
    if "/user_uploads/" in texto:
        _publicar(topico, "⚠️ Não enviado: pelo Chat só segue texto. Os anexos enviam-se pelo separador WhatsApp da ficha.")
        return
    email = (m.get("sender_email") or "").strip().lower()
    dono = email if email and frappe.db.exists("User", {"name": email, "enabled": 1}) else None
    if not dono and m.get("sender_full_name"):  # o Chat pode esconder os emails reais: procura-se pelo nome
        nomes = frappe.get_all("User", {"full_name": m["sender_full_name"], "enabled": 1, "user_type": "System User"},
                               pluck="name", limit=2)
        dono = nomes[0] if len(nomes) == 1 else None
    frappe.flags.orbit_whatsapp_do_chat = True
    try:
        if dono:
            frappe.set_user(dono)
        dados = {
            "doctype": "WhatsApp Message", "type": "Outgoing", "to": ultima.get("from"),
            "message": _para_whatsapp(texto), "content_type": "text",
            "reference_doctype": dt, "reference_name": dn,
        }
        if modelo:  # fora das 24 h: o mesmo texto dentro do modelo aprovado «retomar_conversa»
            nome, resposta = _primeiro_nome(dt, dn, ultima), _param_modelo(_para_whatsapp(texto))
            dados.update({"template": modelo, "message_type": "Template",
                          "body_param": frappe.as_json({"1": nome, "2": resposta}),
                          "message": f"Olá {nome}, obrigado pela sua mensagem à Stratechna. Em resposta: {resposta}"})
        frappe.get_doc(dados).insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001
        frappe.db.rollback()
        frappe.log_error(title="WhatsApp: resposta do Chat não enviada", message=frappe.get_traceback())
        _publicar(topico, f"⚠️ Não enviado pelo WhatsApp: {str(e)[:200]}")
        return
    finally:
        frappe.flags.orbit_whatsapp_do_chat = False
        frappe.set_user("Administrator")
    _reagir(m["id"])


# 07-12-2026: fora das 24 h a resposta do Chat segue dentro do modelo de utilidade «retomar_conversa» (pt_PT):
# «Olá {{1}}, obrigado pela sua mensagem à Stratechna. Em resposta: {{2}} …». Sem o modelo aprovado, avisa e não envia.
MODELO_RETOMAR = "retomar_conversa"


def _modelo_retomar():
    nome = frappe.db.get_value("WhatsApp Templates", {"actual_name": MODELO_RETOMAR, "status": "APPROVED"}, "name")
    if nome:
        return nome
    nome = frappe.db.get_value("WhatsApp Templates", {"actual_name": MODELO_RETOMAR}, "name")
    if not nome:
        return None
    try:  # o estado pode não ter chegado pelo webhook: pergunta-se à Meta
        import requests
        t = frappe.get_doc("WhatsApp Templates", nome)
        conta = frappe.get_doc("WhatsApp Account", t.whatsapp_account or "Stratechna")
        r = requests.get(f"https://graph.facebook.com/{conta.version}/{t.id}", params={"fields": "status"},
                         headers={"Authorization": "Bearer " + conta.get_password("token")}, timeout=15)
        estado = (r.json() or {}).get("status")
        if estado and estado != t.status:
            frappe.db.set_value("WhatsApp Templates", nome, "status", estado)
        return nome if estado == "APPROVED" else None
    except Exception:  # noqa: BLE001
        return None


def _param_modelo(t: str) -> str:
    """A Meta recusa parâmetros com mudanças de linha, tabulações ou mais de 4 espaços seguidos (erro 132018)."""
    return re.sub(r"\s+", " ", t).strip()[:900]


def _primeiro_nome(dt, dn, ultima) -> str:
    nome = ""
    if dt in ("CRM Lead", "Contact"):
        nome = frappe.db.get_value(dt, dn, "first_name") or ""
    elif dt == "CRM Deal":
        lead = frappe.db.get_value("CRM Deal", dn, "lead")
        nome = (frappe.db.get_value("CRM Lead", lead, "first_name") if lead else "") or ""
    if not nome and ultima.get("from"):
        nome = (frappe.db.get_value("WhatsApp Profiles", {"number": ultima.get("from")}, "profile_name") or "").split(" ")[0]
    return _param_modelo(nome) or "caro cliente"


def periodico():
    """Cada minuto: mensagens novas das pessoas no canal «WhatsApp» → WhatsApp. Marca-se antes de enviar: na dúvida
    perde-se uma resposta (o robô não confirma com ✓), nunca se manda duas vezes ao cliente."""
    if "frappe_whatsapp" not in frappe.get_installed_apps():
        return
    cfg = frappe.conf.get("orbit_whatsapp_chat") or {}
    from orbit import chat_crm
    if not cfg.get("chave") or not chat_crm._robo()[1]:
        return
    if frappe.cache.get_value(f"orbit:whatsapp:chat:a-correr:{frappe.local.site}"):
        return
    frappe.cache.set_value(f"orbit:whatsapp:chat:a-correr:{frappe.local.site}", 1, expires_in_sec=300)
    try:
        canal = cfg.get("canal") or "WhatsApp"
        narrow = [{"operator": "channel", "operand": canal}]
        ultimo = cint(frappe.db.get_default(CHAVE_ULTIMO))
        if not ultimo:  # primeira vez: começa no que existe agora, nada do passado segue para clientes
            ms = chat_crm._mensagens(narrow, anchor="newest", antes=1)
            frappe.db.set_default(CHAVE_ULTIMO, str(ms[-1]["id"] if ms else 1))
            frappe.db.commit()
            return
        msgs = [m for m in chat_crm._mensagens(narrow, anchor=str(ultimo), depois=100) if m["id"] > ultimo]
        robos = chat_crm._robos()
        for m in msgs:
            frappe.db.set_default(CHAVE_ULTIMO, str(m["id"]))
            frappe.db.commit()
            try:
                _da_chat(m, canal, robos)
            except Exception:  # noqa: BLE001
                frappe.log_error(title="WhatsApp: resposta do Chat", message=frappe.get_traceback())
    finally:
        frappe.cache.delete_value(f"orbit:whatsapp:chat:a-correr:{frappe.local.site}")
