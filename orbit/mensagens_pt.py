"""As mensagens de e-mail que o ERPNext e o HRMS instalam, em português (27-12-2026).

Pedido do Vítor: «Traduz os métodos de pagamento e as mensagens para português». Os nomes dos registos não mudam
(o HRMS procura-os pelo nome nas Definições de RH; no ecrã aparecem traduzidos por `configuracao_pt`); muda o assunto e
o texto, com os mesmos campos variáveis. Só se troca uma mensagem que ainda tem o assunto inglês de origem — uma que
alguém já alterou fica como está. Corre em `after_migrate`; repetível.
"""
import frappe

_TABELA_AUSENCIA = """<h1>Pedido de ausência</h1>
<h3>Detalhes:</h3>

	<table class="table table-bordered small" style="max-width: 500px;">
		<tr>
			<td>Colaborador</td>
			<td>{{employee_name}}</td>
		</tr>
		<tr>
			<td>Tipo de ausência</td>
			<td>{{ _(leave_type) }}</td>
		</tr>
		<tr>
			<td>De</td>
			<td>{{ frappe.utils.formatdate(from_date) }}</td>
		</tr>
		<tr>
			<td>Até</td>
			<td>{{ frappe.utils.formatdate(to_date) }}</td>
		</tr>
		<tr>
			<td>Estado</td>
			<td>{{ _(status) }}</td>
		</tr>
	</table>

	{% set doc_link = frappe.utils.get_url_to_form('Leave Application', name) %}

	<br><br>
	<a class="btn btn-primary" href="{{ doc_link }}" target="_blank">Abrir o pedido</a>
"""

MENSAGENS = {
    # nome: (assunto inglês de origem, assunto, texto)
    "Leave Approval Notification": ("Leave Approval Notification", "Pedido de ausência para aprovar — {{employee_name}}",
                                    _TABELA_AUSENCIA),
    "Leave Status Notification": ("Leave Status Notification", "O seu pedido de ausência: {{ _(status) }}",
                                  _TABELA_AUSENCIA.replace("<h1>Pedido de ausência</h1>", "<h1>Decisão sobre a ausência</h1>")),
    "Interview Reminder": ("Interview Reminder", "Lembrete de entrevista",
                           """<h1>Lembrete de entrevista</h1>

<p>
	A entrevista {{name}} está marcada para {{ frappe.utils.formatdate(scheduled_on) }}, das {{from_time}} às {{to_time}}.
</p>
"""),
    "Interview Feedback Reminder": ("Interview Feedback Reminder", "Avaliação da entrevista por enviar",
                                    """<h1>Avaliação da entrevista por enviar</h1>

<p>
	A avaliação da entrevista {{ name }} ainda não foi enviada. Pedimos que a envie logo que possível. Obrigado!
</p>
"""),
    "Exit Questionnaire Notification": ("Exit Questionnaire Notification", "Questionário de saída",
                                        """<h2>Questionário de saída</h2>
<br>

<p>
	Caro(a) {{ employee_name }},
	<br><br>

	Obrigado por todo o contributo que deu durante o tempo em que esteve na {{ company }}. A sua opinião é importante
	para nós e gostaríamos de conhecer a sua experiência de trabalho connosco.
	Pedimos-lhe que dedique alguns minutos a responder a este questionário de saída.
	{% set web_form = frappe.db.get_single_value('HR Settings','exit_questionnaire_web_form') %}
	{% set web_form_link = frappe.utils.get_url(uri=frappe.db.get_value('Web Form', web_form, 'route')) %}

	<br><br>
	<a class="btn btn-primary" href="{{ web_form_link }}" target="_blank">Responder agora</a>
</p>
"""),
    "Dispatch Notification": ("Your order is out for delivery!", "A sua encomenda já está a caminho!",
                              """<h1>Aviso de expedição</h1>
<h3>Detalhes:</h3>
<table class="table table-bordered small" style="max-width:500px">
    <tbody>
        <tr>
            <td>Cliente</td>
            <td>{{ customer }}</td>
        </tr>
        <tr>
            <td>Contacto</td>
            <td>{{ first_name }} {{ last_name }}</td>
        </tr>
        <tr>
            <td>Morada</td>
            <td>{{ address }}</td>
        </tr>
        <tr>
            <td>Morada de entrega</td>
            <td>{{ customer_address }}</td>
        </tr>
        <tr>
            <td>N.º da encomenda</td>
            <td>{{ delivery_note }}</td>
        </tr>
        <tr>
            <td>Total da encomenda</td>
            <td>{{ grand_total }}</td>
        </tr>
        <tr>
            <td>Hora de partida</td>
            <td>{{ departure_time }}</td>
        </tr>
        <tr>
            <td>Chegada prevista</td>
            <td>{{ estimated_arrival }}</td>
        </tr>
        <tr>
            <td>Motorista</td>
            <td>{{ driver_name }}</td>
        </tr>
        <tr>
            <td>Contacto do motorista</td>
            <td>{{ cell_number }}</td>
        </tr>
        <tr>
            <td>Viatura</td>
            <td>{{ vehicle }}</td>
        </tr>
    </tbody>
</table>
"""),
}


def acertar():
    if not frappe.db.exists("DocType", "Email Template"):
        return
    try:
        for nome, (origem, assunto, texto) in MENSAGENS.items():
            atual = frappe.db.get_value("Email Template", nome, ["subject", "use_html"], as_dict=True)
            if not atual or (atual.subject or "").strip() != origem:
                continue   # não existe, já traduzida ou alterada por alguém
            frappe.db.set_value("Email Template", nome, {"subject": assunto, "response": texto, "use_html": 0},
                                update_modified=False)
        frappe.db.commit()
    except Exception as e:  # noqa: BLE001 — nunca deita abaixo uma migração
        frappe.db.rollback()
        frappe.log_error(f"mensagens_pt: {e}", "orbit mensagens PT")
