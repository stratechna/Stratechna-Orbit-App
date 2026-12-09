"""Fluxos do CRM em português, sobre o motor de automações do próprio Frappe (23-11-2026).

Decisão do Vítor: «não quero nada repetido, quero apenas as funcionalidades das apps que temos sobre uma nova UI».
Por isso não há motor nosso: os fluxos são `Automation Flow` do Frappe (o mesmo que o CRM clássico edita), com as
ações do Frappe e do CRM. Este módulo instala os 10 fluxos de referência do CRM (`crm.automation.reference_flows`)
adaptados — e os que eles não cobrem. Um fluxo NOVO nasce desligado; ligá-lo é por tenant, no ecrã (Definições ›
CRM › Fluxos), e o instalador nunca o desliga nem liga. Estado real a 08-12-2026 (docs/PLANO-FLUXOS-INFORMACAO-ORBIT.md
§2): Stratechna com 11 de 14 ligados, JF com 12, VELA todos desligados. Desde 09-12 o dono por omissão das leads e
negócios sem responsável é escrito antes de gravar (orbit/responsavel.py), por isso «sem responsável» quase nunca
acontece — os ramos «ao gestor» abaixo ficam para registos de outras origens. Edições face ao original (ver
docs/PLANO-FLUXOS-ORBIT.md §5):

* tudo em português (títulos, textos das tarefas, razões da pontuação, avisos) e modelos de email nossos em PT;
* pessoas de exemplo (`crm.rep1@example.com`…) trocadas pelo **gestor comercial** do tenant (o 1.º System Manager
  humano, ou `orbit_fluxos_gestor` no site_config) — muda-se no ecrã;
* origens reais do Orbit (Formulário do site, Reunião marcada no site, Loja Online, …) em vez de «Website»;
* emails gratuitos portugueses (sapo.pt, iol.pt, …) e cargos em português (diretor, gerente, sócio-gerente, …);
* negócio de valor alto a partir de 5 000 € (o original: 50 000);
* boas-vindas: o seguimento aos 2 dias só sai se a lead ainda não respondeu;
* lead qualificada: só atribui (o original mandava também um email de seguimento à lead);
* novos: «Lead nova — contactar em 24 h», «Negócio ganho — arranque», «Negócio perdido — voltar aos 90 dias».

Revisão de 06-12-2026 (docs/PLANO-FLUXOS-ORBIT.md §6) — corrigir em vez de deixar desligado:

* ninguém fixo: avisos ao **responsável** do registo (`@assignees`) e só sem responsável ao gestor; tarefas ao dono
  do registo e, sem dono, ao gestor;
* «Lead contactada por email»: quem escreveu fica responsável, só se a lead ainda não tiver (e só se for utilizador) —
  desde 09-12 também quando o dono foi escolhido por omissão (orbit/responsavel.py, `orbit_responsavel_auto`);
* «Lead quente»: avisa quando a temperatura PASSA a quente, uma vez, sem tirar a lead a ninguém;
* «Lead nova — contactar em 24 h»: só para leads que vieram ter connosco (não as da caixa de correio);
* «Negócio mudou de fase»: só em fases em curso; «Negócio de valor alto»: só quando muda a probabilidade;
* novo «Negócio parado 14 dias» (por data, sem alterações há 14 dias, fases em curso).

`instalar()` cria os que faltam (desligados) e **actualiza os que ninguém mexeu**: guarda a assinatura do que
instalou e só reescreve um fluxo cuja definição ainda é essa (ligar/desligar não conta como edição). Um fluxo
afinado à mão num tenant nunca é tocado.
"""
from __future__ import annotations

import hashlib
import json

import frappe

PREFIXO = "Orbit · "

TEMPLATES = {
    "Orbit · Boas-vindas (pedido pelo site)": (
        "Obrigado pelo seu contacto, {{ doc.first_name }}",
        "<p>Olá {{ doc.first_name }},</p><p>Obrigado por nos ter contactado. Conte-nos o que precisa de resolver e "
        "damos seguimento ainda hoje.</p>",
    ),
    "Orbit · Apresentação (contacto nosso)": (
        "Apresentação, {{ doc.first_name }}",
        "<p>Olá {{ doc.first_name }},</p><p>Trabalhamos com empresas como a {{ doc.organization or 'sua' }} "
        "precisamente nesta área. Tem disponibilidade para uma conversa curta?</p>",
    ),
    "Orbit · Seguimento da lead": (
        "Seguimento, {{ doc.first_name }}",
        "<p>Olá {{ doc.first_name }},</p><p>Volto ao contacto de há dois dias — continuamos ao dispor para ajudar.</p>",
    ),
}

LIVRES = ["gmail.com", "hotmail.com", "outlook.com", "outlook.pt", "live.com", "live.com.pt", "msn.com", "yahoo.com",
          "icloud.com", "sapo.pt", "iol.pt", "clix.pt", "netcabo.pt", "mail.pt", "aol.com"]
CARGOS = ["diretor", "director", "gerente", "administrador", "sócio", "socio", "presidente", "ceo", "fundador",
          "proprietário", "proprietario", "dono", "chief", "head", "founder", "owner", "manager"]
GRANDES = ["201-500", "501-1000", "1000+"]
ENTRADA = ["Website", "Formulário do site", "Reunião marcada no site", "Marcação de reunião", "Loja Online",
           "Proposta Online", "Pesquisa na Internet", "Referência externa", "Reference", "Existing Customer",
           "Email", "Chat", "Caixa de correio", "Telefone", "Web Form", "WebSite Visit",
           # 06-12: as origens que os Orbit usam de facto
           "Site", "WhatsApp", "Publicidade", "Visita ao site", "Facebook", "Cliente existente", "Visita presencial",
           "Endereço de email de vendas"]
# Leads que vieram ter connosco e esperam resposta (as da caixa de correio já estão na caixa: sem tarefa)
PEDIDOS = ["Site", "Website", "Formulário do site", "Web Form", "Reunião marcada no site", "Marcação de reunião",
           "Loja Online", "Proposta Online", "WhatsApp", "Telefone", "Publicidade", "Chat", "Visita ao site",
           "Pesquisa na Internet", "Referência externa", "Facebook", "Visita presencial"]
QUENTE, MORNA, QUENTE_TOTAL = 45, 25, 50
VALOR_ALTO, CONFIANCA, SILENCIO, PARADO = 5000, 70, 3, 14
EM_CURSO = ["Open", "Ongoing"]
RENOMEADOS = {PREFIXO + "Lead quente — avisar o responsável": [PREFIXO + "Lead quente vai para o gestor"]}
TEM_RESPONSAVEL = '(doc.get("_assign") or "[]") not in ("[]", "")'


def gestor() -> str:
    g = frappe.conf.get("orbit_fluxos_gestor")
    if g and frappe.db.exists("User", g):
        return g
    for u in frappe.get_all("Has Role", filters={"role": "System Manager", "parenttype": "User"}, pluck="parent"):
        if u not in ("Administrator", "Guest") and "@" in u and frappe.db.get_value("User", u, "enabled"):
            return u
    return "Administrator"


def _h():
    from crm.automation import reference_flows as R
    return R


def _tarefa(R, idx, key, titulo, dias, doctype, dono, target="trigger", **extra):
    valores = {"title": titulo, "status": "Todo", "priority": "Medium", "assigned_to": dono,
               "reference_doctype": doctype, "reference_docname": "{{ doc.name }}",
               "due_date": f"{{{{ frappe.utils.add_days(frappe.utils.nowdate(), {dias}) }}}}"}
    return R.action(idx, key, "CreateDocument", {"doctype": "CRM Task", "values": valores}, target=target, **extra)


def _pontos(key):
    return f"{key}_pontos"


def _dono(campo, G):
    """Dono do registo para as tarefas; sem dono, o gestor."""
    return f"{{{{ {campo} or '{G}' }}}}"


def _avisar(R, idx, key, G, assunto, mensagem, parent=0, branch=""):
    """Aviso no sino ao responsável do registo; sem responsável, ao gestor. Ocupa 3 passos (idx…idx+2)."""
    return [R.step(idx, key, "If", condition=TEM_RESPONSAVEL, parent=parent, branch=branch),
            R.notify_step(idx + 1, key + "_responsavel", "System", ["@assignees"], assunto, mensagem, parent=idx, branch="If"),
            R.notify_step(idx + 2, key + "_gestor", "System", [G], assunto, mensagem, parent=idx, branch="Else")]


def _tipo_fase() -> str:
    """Tipo da fase do negócio (vários funis, 27-11); sem o campo, conta como em curso."""
    return '(doc.get("orbit_tipo_fase") or "Ongoing")'


def _utilizadores() -> list:
    """Utilizadores do sistema activos (a condição do motor não pode consultar a base de dados)."""
    return sorted(frappe.get_all("User", filters={"enabled": 1, "user_type": "System User",
                                                  "name": ["not in", ["Administrator", "Guest"]]}, pluck="name"))


def fluxos() -> list:
    R = _h()
    G = gestor()
    out = []

    # 1. Boas-vindas pela origem; seguimento aos 2 dias só se não respondeu
    out.append({**R.flow(PREFIXO + "Boas-vindas à lead (pela origem)", "CRM Lead", "Doc Created"), "actions": [
        R.step(1, "pela_origem", "If", condition=f"doc.source in {ENTRADA}"),
        R.email_step(2, "boas_vindas_site", "Orbit · Boas-vindas (pedido pelo site)", parent=1, branch="If"),
        R.email_step(3, "apresentacao", "Orbit · Apresentação (contacto nosso)", parent=1, branch="Else"),
        R.step(4, "esperar_2_dias", "Wait", params={"value": 2, "unit": "Days"}),
        R.quiet_check_step(5, "ainda_sem_resposta"),
        R.email_step(6, "seguimento", "Orbit · Seguimento da lead", parent=5, branch="If"),
    ]})

    # 2. Temperatura pela resposta
    out.append({**R.flow(PREFIXO + "Temperatura da lead pela resposta", "Communication", "Doc Created"),
                "filters": frappe.as_json([["communication_type", "=", "Communication"], ["sent_or_received", "=", "Sent"],
                                           ["reference_doctype", "=", "CRM Lead"]]),
                "relationships": frappe.as_json([{"alias": "lead", "source": "trigger", "relationship": "reference",
                                                  "target_doctype": "CRM Lead"}]),
                "actions": [
                    R.temperature(1, "morna", "Warm"),
                    R.step(2, "esperar_resposta", "WaitForEvent", params={
                        "event_name": "crm.prospect_message_received", "correlation_key": "{{ doc.message_id or doc.name }}",
                        "timeout_value": 3, "timeout_unit": "Days"}),
                    R.step(3, "respondeu", "If", condition=R.EVENT_MATCHED),
                    R.temperature(4, "quente", "Hot", parent=3, branch="If"),
                    R.score(5, "bonus_resposta", 15, "Respondeu em 3 dias", target="lead", parent=3, branch="If"),
                    R.temperature(6, "fria", "Cold", parent=3, branch="Else"),
                    R.score(7, "penalizacao_silencio", -10, "Sem resposta em 3 dias", target="lead", parent=3, branch="Else"),
                ]})

    # 3. Pontuação pelo perfil
    sinais = [("email_empresa", "Email de empresa", f'doc.email and doc.email.split("@")[-1].lower() not in {LIVRES}', 15),
              ("empresa_conhecida", "Empresa indicada", '(doc.organization or "") != ""', 10),
              ("cargo_decisor", "Cargo de decisão", " or ".join(f'"{c}" in (doc.job_title or "").lower()' for c in CARGOS), 15),
              ("empresa_grande", "Empresa grande", f"doc.no_of_employees in {GRANDES}", 10)]
    linhas, idx = [], 1
    for key, rot, cond, pts in sinais:
        linhas.append(R.step(idx, key, "If", condition=cond))
        linhas.append(R.score(idx + 1, _pontos(key), pts, rot, parent=idx, branch="If"))
        idx += 2
    linhas += [R.step(idx, "entrada", "If", condition=f"doc.source in {ENTRADA}"),
               R.score(idx + 1, _pontos("entrada"), 20, "Veio ter connosco", parent=idx, branch="If"),
               R.score(idx + 2, _pontos("saida"), 5, "Contacto nosso", parent=idx, branch="Else")]
    chaves = [_pontos(k[0]) for k in sinais] + [_pontos("entrada"), _pontos("saida")]
    total = " + ".join(f'context["steps"].get("{k}", {{}}).get("delta", 0)' for k in chaves)
    b = idx + 3
    linhas += [R.step(b, "e_quente", "If", condition=f"({total}) >= {QUENTE}"),
               R.temperature(b + 1, "marcar_quente", "Hot", target="trigger", parent=b, branch="If"),
               R.step(b + 2, "e_morna", "If", condition=f"({total}) >= {MORNA}", parent=b, branch="Else"),
               R.temperature(b + 3, "marcar_morna", "Warm", target="trigger", parent=b + 2, branch="If"),
               R.temperature(b + 4, "marcar_fria", "Cold", target="trigger", parent=b + 2, branch="Else")]
    out.append({**R.flow(PREFIXO + "Pontuação da lead pelo perfil", "CRM Lead", "Doc Created"), "actions": linhas})

    # 4. Lead contactada por email → quem escreveu fica responsável, se a lead ainda não tiver (06-12)
    utilizadores = _utilizadores()
    out.append({**R.flow(PREFIXO + "Lead contactada por email — responsável", "Communication", "Doc Created"),
                "filters": frappe.as_json([["communication_type", "=", "Communication"], ["sent_or_received", "=", "Sent"],
                                           ["reference_doctype", "=", "CRM Lead"]]),
                "relationships": frappe.as_json([{"alias": "lead", "source": "trigger", "relationship": "reference",
                                                  "target_doctype": "CRM Lead"}]),
                "actions": [
                    R.step(1, "sem_responsavel", "If", target="lead",
                           condition=f"(not target.lead_owner or (target.get('orbit_responsavel_auto') and (doc.sender or '').lower() "
                                     f"!= (target.lead_owner or '').lower())) and (doc.sender or '').lower() in {utilizadores}"),
                    R.action(2, "quem_escreveu", "SetFieldValue", {"field": "lead_owner", "value": "{{ trigger.sender }}"},
                             target="lead", parent=1, branch="If"),
                    # 09-12-2026 (F1): o dono escolhido por omissão dá lugar a quem escreveu primeiro, e deixa de ser «automático»
                    R.action(3, "ja_nao_auto", "SetFieldValue", {"field": "orbit_responsavel_auto", "value": "0"},
                             target="lead", parent=1, branch="If")]})

    # 5. Lead passa a quente → avisa o responsável (uma vez, na passagem; não tira a lead a ninguém)
    out.append({**R.flow(PREFIXO + "Lead quente — avisar o responsável", "CRM Lead", "Field Value Changed"),
                "trigger_field": "lead_temperature", "to_value": "Hot",
                "actions": _avisar(R, 1, "aviso_quente", G, "Lead quente: {{ doc.lead_name or doc.email }}",
                                   "<p>{{ doc.lead_name or doc.email }} chegou a {{ doc.lead_score }} pontos. "
                                   "Vale contactar agora.</p>")})

    # 6. Lead qualificada → responsável (sem email à lead)
    out.append({**R.flow(PREFIXO + "Lead qualificada — responsável", "CRM Lead", "Field Value Changed"),
                "trigger_field": "status", "to_value": "Qualified",
                "actions": [R.assign_step(1, "atribuir_qualificada", G, "A lead foi qualificada")]})

    # 7. Pontuação pelo andamento
    sinais2 = [("contactada", "Contactámos a lead", 'doc.status == "Contacted"', 5),
               ("acompanhamento", "Lead em acompanhamento", 'doc.status == "Nurture"', 10),
               ("qualificada", "Lead qualificada", 'doc.status == "Qualified"', 20),
               ("perdida", "Lead desqualificada", 'doc.status in ["Unqualified", "Junk"]', -30)]
    l2, idx = [], 1
    for key, rot, cond, pts in sinais2:
        l2.append(R.step(idx, key, "If", condition=cond))
        l2.append(R.score(idx + 1, _pontos(key), pts, rot, parent=idx, branch="If"))
        idx += 2
    l2 += [R.step(idx, "agora_quente", "If", condition=f"(doc.lead_score or 0) >= {QUENTE_TOTAL}"),
           R.temperature(idx + 1, "andamento_quente", "Hot", target="trigger", parent=idx, branch="If"),
           R.step(idx + 2, "agora_morna", "If", condition="(doc.lead_score or 0) >= 20", parent=idx, branch="Else"),
           R.temperature(idx + 3, "andamento_morna", "Warm", target="trigger", parent=idx + 2, branch="If"),
           R.temperature(idx + 4, "andamento_fria", "Cold", target="trigger", parent=idx + 2, branch="Else")]
    out.append({**R.flow(PREFIXO + "Pontuação da lead pelo andamento", "CRM Lead", "Field Value Changed"),
                "trigger_field": "status", "actions": l2})

    # 8. Lead qualificada passa a negócio, com tarefa de arranque
    conv = R.convert_step(1, "converter")
    out.append({**R.flow(PREFIXO + "Lead qualificada passa a negócio", "CRM Lead", "Field Value Changed"),
                "trigger_field": "status", "to_value": "Qualified", "condition": "doc.converted == 0",
                "actions": [conv,
                            _tarefa(R, 2, "primeira_reuniao", "Primeira reunião — {{ doc.organization or doc.lead_name }}", 2,
                                    "CRM Deal", _dono("trigger.lead_owner", G), target="deal"),
                            R.score(3, "bonus_qualificada", 25, "Passou a negócio")]})

    # 9. Negócio muda de fase → seguimento; 3 dias sem resposta baixa a pontuação
    seguir = _tarefa(R, 1, "seguimento", "Seguimento — {{ doc.organization or doc.name }}", 3, "CRM Deal",
                     _dono("doc.deal_owner", G))
    seguir["related_condition"] = frappe.as_json({"type": "RelatedNotExists", "source": "trigger", "relationship": "tasks",
                                                  "filters": [["status", "not in", ["Done", "Canceled"]]]})
    out.append({**R.flow(PREFIXO + "Negócio mudou de fase — seguimento", "CRM Deal", "Field Value Changed"),
                "trigger_field": "status", "condition": f"{_tipo_fase()} in {EM_CURSO}",   # 06-12: nunca em ganho/perdido
                # 06-12: sem a ligação à lead nem a pontuação dela — os negócios das propostas do portal não têm
                # lead de origem e a ligação por resolver fazia falhar o fluxo antes do 1.º passo
                "actions": [seguir]})

    # 10. Negócio de valor alto
    # 06-12: dispara quando muda a probabilidade (antes: a cada gravação do negócio); avisa o responsável
    dono = _dono("doc.deal_owner", G)
    out.append({**R.flow(PREFIXO + "Negócio de valor alto", "CRM Deal", "Field Value Changed"),
                "trigger_field": "probability",
                "condition": f"(doc.expected_deal_value or doc.deal_value or 0) >= {VALOR_ALTO} and {_tipo_fase()} in {EM_CURSO}",
                "actions": [
                    R.step(1, "vai_fechar", "If", condition=f"(doc.probability or 0) >= {CONFIANCA}"),
                    _tarefa(R, 2, "plano_fecho", "Plano de fecho — {{ doc.organization or doc.name }}", 2, "CRM Deal",
                            dono, parent=1, branch="If"),
                    _tarefa(R, 3, "revisao", "Rever o negócio — {{ doc.organization or doc.name }} ({{ doc.probability }} %)",
                            1, "CRM Deal", dono, parent=1, branch="Else"),
                    *_avisar(R, 4, "aviso_valor", G, "Negócio de valor alto mexeu: {{ doc.organization or doc.name }}",
                             "<p>{{ doc.organization or doc.name }}: {{ doc.expected_deal_value or doc.deal_value }} €, "
                             "{{ doc.probability }} % de confiança, fecho previsto {{ doc.expected_closure_date }}.</p>"),
                    R.step(7, "esperar", "Wait", params={"value": SILENCIO, "unit": "Days"}),
                    R.quiet_check_step(8, "ninguem_respondeu"),
                    *_avisar(R, 9, "escalar", G, f"Sem contacto há {SILENCIO} dias: {{{{ doc.organization or doc.name }}}}",
                             "<p>Nada voltou num negócio de valor alto. Vale um telefonema antes da data de fecho.</p>",
                             parent=8, branch="If"),
                    _tarefa(R, 12, "telefonar", "Telefonar — {{ doc.organization or doc.name }}", 0, "CRM Deal",
                            dono, parent=8, branch="If"),
                ]})

    # 11–14 (não existem nos de referência)
    out.append({**R.flow(PREFIXO + "Lead nova — contactar em 24 h", "CRM Lead", "Doc Created"),
                "condition": f"doc.source in {PEDIDOS}",   # 06-12: só quem veio ter connosco
                "actions": [_tarefa(R, 1, "contactar", "Contactar {{ doc.lead_name or doc.email }}", 1, "CRM Lead",
                                    _dono("doc.lead_owner", G))]})
    out.append({**R.flow(PREFIXO + "Negócio ganho — arranque com o cliente", "CRM Deal", "Field Value Changed"),
                "trigger_field": "orbit_tipo_fase", "to_value": "Won",   # 27-11: qualquer funil (tipo da fase)
                "actions": [_tarefa(R, 1, "arranque", "Arranque com o cliente — {{ doc.organization or doc.name }}", 2,
                                    "CRM Deal", dono)]})
    out.append({**R.flow(PREFIXO + "Negócio perdido — voltar a contactar aos 90 dias", "CRM Deal", "Field Value Changed"),
                "trigger_field": "orbit_tipo_fase", "to_value": "Lost",
                "actions": [_tarefa(R, 1, "voltar", "Voltar a contactar — {{ doc.organization or doc.name }}", 90,
                                    "CRM Deal", dono)]})
    # 06-12: negócio em curso sem nenhuma alteração há 14 dias (dispara uma vez por paragem)
    out.append({**R.flow(PREFIXO + f"Negócio parado {PARADO} dias", "CRM Deal", "Date Based"),
                "date_field": "modified", "date_offset": PARADO, "date_direction": "After",
                "condition": f"{_tipo_fase()} in {EM_CURSO}",
                "actions": [_tarefa(R, 1, "retomar", "Retomar — {{ doc.organization or doc.name }} (parado há "
                                    f"{PARADO} dias)", 0, "CRM Deal", dono),
                            *_avisar(R, 2, "aviso_parado", G, f"Negócio parado há {PARADO} dias: {{{{ doc.organization or doc.name }}}}",
                                     "<p>{{ doc.organization or doc.name }} está na fase {{ doc.status }} sem nenhuma "
                                     "alteração há " + str(PARADO) + " dias.</p>")]})
    for f in out:
        f["automation_user"] = "Administrator"
    return out


def _modelos_email():
    for nome, (assunto, corpo) in TEMPLATES.items():
        if not frappe.db.exists("Email Template", nome):
            frappe.get_doc({"doctype": "Email Template", "name": nome, "subject": assunto, "response": corpo,
                            "use_html": 1, "response_html": corpo, "reference_doctype": "CRM Lead"}).insert(ignore_permissions=True)


CAMPOS_FLUXO = ("title", "document_type", "trigger_type", "trigger_field", "from_value", "to_value", "custom_event",
                "date_field", "date_offset", "date_direction", "cron_expression", "filters", "condition", "relationships",
                "run_as", "automation_user", "stop_on_error")
CAMPOS_PASSO = ("step_key", "step_type", "action_type", "target", "params", "step_condition", "related_condition",
                "parent_step", "branch", "output_alias")


def _json(v):
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return frappe.parse_json(v)
        except Exception:
            return v
    return v


def assinatura(doc) -> str:
    """Impressão digital da definição (sem o ligado/desligado): diz se alguém mexeu no fluxo."""
    d = doc if isinstance(doc, dict) else doc.as_dict()
    base = {k: _json(d.get(k)) or None for k in CAMPOS_FLUXO}
    passos = [{k: _json(p.get(k)) or None for k in CAMPOS_PASSO} for p in (d.get("actions") or [])]
    return hashlib.sha1(json.dumps([base, passos], sort_keys=True, default=str).encode()).hexdigest()


def _chave(titulo):
    return "orbit_fluxo_assinatura:" + titulo


def _existente(titulo):
    for t in [titulo, *RENOMEADOS.get(titulo, [])]:
        n = frappe.db.get_value("Automation Flow", {"title": t}, "name")
        if n:
            return n, t
    return None, None


def _actualizar(nome, antigo, f):
    """Reescreve um fluxo que ninguém editou, mantendo o ligado/desligado."""
    doc = frappe.get_doc("Automation Flow", nome)
    instalado = frappe.db.get_default(_chave(antigo))
    actual = assinatura(doc)
    if instalado is None:
        # instalado antes de 06-12 sem assinatura: só se ninguém humano lhe mexeu
        if doc.modified_by not in ("Administrator", "Guest"):
            return
    elif instalado != actual:
        return   # afinado à mão no tenant: não se toca
    novo = frappe.get_doc(f)
    if assinatura(novo) == actual:
        frappe.db.set_default(_chave(f["title"]), actual)
        return
    for k in CAMPOS_FLUXO:
        doc.set(k, novo.get(k))
    doc.set("actions", [])
    for p in f["actions"]:
        doc.append("actions", {k: v for k, v in p.items() if k not in ("doctype", "idx")})
    doc.save(ignore_permissions=True)
    frappe.db.set_default(_chave(f["title"]), assinatura(doc))
    if antigo != f["title"]:
        frappe.db.set_default(_chave(antigo), None)


def instalar():
    """after_migrate: cria os que faltam (desligados) e actualiza os que ninguém editou (§6 do plano, 06-12)."""
    if not (frappe.db.exists("DocType", "Automation Flow") and frappe.db.exists("DocType", "CRM Lead")):
        return
    try:
        _h()
    except ImportError:
        return
    _modelos_email()
    # 27-11-2026 (vários funis): os dois modelos de ganho/perdido passam a olhar para o TIPO da fase, em todos os funis
    if frappe.get_meta("CRM Deal").has_field("orbit_tipo_fase"):
        for fl in frappe.get_all("Automation Flow", filters={"title": ["like", PREFIXO + "Negócio %"], "trigger_field": "status",
                                                              "to_value": ["in", ["Won", "Lost"]]}, pluck="name"):
            frappe.db.set_value("Automation Flow", fl, "trigger_field", "orbit_tipo_fase", update_modified=False)
    for f in fluxos():
        nome, antigo = _existente(f["title"])
        try:
            if nome:
                _actualizar(nome, antigo, f)
                continue
            f["enabled"] = 0
            doc = frappe.get_doc(f).insert(ignore_permissions=True)
            frappe.db.set_default(_chave(f["title"]), assinatura(doc))
        except Exception:
            frappe.log_error(title=f"Orbit: fluxo {f['title']}")
