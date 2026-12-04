"""Campos, artigos de serviço e o modelo de impressão das propostas (after_migrate). Só onde há ERPNext."""
import os

import frappe

FORMATO = "Proposta Orbit"

# Os dois artigos de serviço que levam o transporte e a montagem para os totais, o IVA, a encomenda e a fatura.
SERVICOS = {"TRANSPORTE": "Transporte", "MONTAGEM": "Montagem"}

_VALIDADE = 15
_GARANTIA = "1 ano contra defeitos de fabrico."
_PAGAMENTO = ("50 % na adjudicação da encomenda e 50 % com os equipamentos disponíveis na nossa loja, "
              "antes da entrega.")
_PRAZO = "Sob confirmação e disponibilidade."

CAMPOS = {
    "Brand": [
        {"fieldname": "orbit_prop_tab", "fieldtype": "Section Break", "label": "Propostas comerciais",
         "insert_after": "description", "collapsible": 1},
        {"fieldname": "orbit_cor", "fieldtype": "Color", "label": "Cor da marca", "insert_after": "orbit_prop_tab",
         "description": "Filetes, títulos e rodapé da proposta. O logótipo é a imagem da marca."},
        {"fieldname": "orbit_serie", "fieldtype": "Data", "label": "Série", "insert_after": "orbit_cor",
         "description": "ARX, JFS, SHX… — as propostas desta marca saem com a série ORC-<série>-."},
        {"fieldname": "orbit_site", "fieldtype": "Data", "label": "Site (no rodapé)", "insert_after": "orbit_serie"},
        {"fieldname": "orbit_loja", "fieldtype": "Data", "label": "Loja WooCommerce (procura por referência)",
         "insert_after": "orbit_site", "description": "Endereço onde se procuram as referências, ex.: shopinox.eu"},
        {"fieldname": "orbit_prop_col1", "fieldtype": "Column Break", "insert_after": "orbit_loja"},
        {"fieldname": "orbit_morada", "fieldtype": "Small Text", "label": "Morada", "insert_after": "orbit_prop_col1"},
        {"fieldname": "orbit_nif", "fieldtype": "Data", "label": "NIF", "insert_after": "orbit_morada"},
        {"fieldname": "orbit_telefones", "fieldtype": "Data", "label": "Telefones", "insert_after": "orbit_nif"},
        {"fieldname": "orbit_whatsapp", "fieldtype": "Data", "label": "WhatsApp", "insert_after": "orbit_telefones",
         "description": "Número do WhatsApp da marca, no rodapé das propostas (com ligação wa.me)."},
        {"fieldname": "orbit_email", "fieldtype": "Data", "label": "Email", "options": "Email",
         "insert_after": "orbit_whatsapp"},
        {"fieldname": "orbit_iban", "fieldtype": "Data", "label": "IBAN", "insert_after": "orbit_email"},
        # 28-11-2026 (Vítor: «devem sair de info@»): a caixa de onde saem os emails das propostas desta marca
        {"fieldname": "orbit_email_envio", "fieldtype": "Data", "label": "Enviar as propostas a partir de", "options": "Email",
         "insert_after": "orbit_iban",
         "description": "Tem de ser uma conta de email do Orbit com envio ligado. Vazio = a conta de envio por omissão do Orbit."},
        # 03-12-2026 (Vítor: «nas newsletters construídas no Orbit, o Orbit determina a caixa em função da marca»)
        # 04-12-2026 (Vítor: «o azul da Arnox mais escuro nos emails»): a cor principal dos emails desta marca, por cima
        # da identidade do site (a do site fica para o site)
        {"fieldname": "orbit_cor_email", "fieldtype": "Color", "label": "Cor principal nos emails", "insert_after": "orbit_email_marketing",
         "description": "Fundo do cabeçalho e das faixas, títulos e botões das newsletters desta marca. Vazio = a cor da identidade do site."},
        {"fieldname": "orbit_email_marketing", "fieldtype": "Data", "label": "Enviar o email marketing a partir de",
         "options": "Email", "insert_after": "orbit_email_envio",
         "description": "Vazio = a conta de envio do domínio do site da marca (ex.: marketing@arnox.pt) ou, sem ela, "
                        "a das Definições de Marketing."},
        # 28-11-2026 (docs/PLANO-FUNIL-UNICO-ORCAMENTOS.md, U3): o mesmo modelo para todos, com dois aspectos à escolha
        {"fieldname": "orbit_aspecto_sec", "fieldtype": "Section Break", "label": "Aspecto do documento",
         "insert_after": "orbit_iban", "collapsible": 1},
        {"fieldname": "orbit_aspecto", "fieldtype": "Select", "label": "Aspecto", "options": "Faixas da marca\nPapel timbrado",
         "default": "Faixas da marca", "insert_after": "orbit_aspecto_sec",
         "description": "Faixas da marca: barra e rodapé na cor da marca. Papel timbrado: a imagem abaixo em fundo de página "
                        "inteira (sem faixas — o logótipo e os contactos já estão no papel)."},
        {"fieldname": "orbit_papel_timbrado", "fieldtype": "Attach Image", "label": "Papel timbrado (A4 vertical)",
         "insert_after": "orbit_aspecto", "depends_on": "eval:doc.orbit_aspecto=='Papel timbrado'",
         "description": "Imagem JPEG ou PNG do papel de carta, A4 vertical, de preferência 150 ppp ou mais."},
        {"fieldname": "orbit_timbre_margens", "fieldtype": "Data", "label": "Área livre (mm)",
         "default": "52, 16, 32, 24", "insert_after": "orbit_papel_timbrado",
         "depends_on": "eval:doc.orbit_aspecto=='Papel timbrado'",
         "description": "Margens que o papel deixa livres para o texto: topo, direita, fundo, esquerda, em milímetros."},
        # 30-11-2026 (maqueta v2 aprovada pelo Vítor, docs/orcamento-stratechna/maqueta-v2/): resumo na 1.ª página,
        # resposta à listagem do cliente, fichas técnicas em anexo e condições gerais no fim
        {"fieldname": "orbit_disposicao", "fieldtype": "Select", "label": "Disposição do documento",
         "options": "Produto a produto\nResumo e fichas em anexo", "default": "Produto a produto",
         "insert_after": "orbit_timbre_margens",
         "description": "Produto a produto: cada artigo num bloco com a imagem, as características e o preço. "
                        "Resumo e fichas em anexo: tabela de preços e totais na 1.ª página, a resposta à listagem do "
                        "cliente (se houver), as fichas técnicas em anexo e as condições gerais no fim."},
        {"fieldname": "orbit_sem_montagem", "fieldtype": "Check", "label": "Esta marca não faz montagem",
         "insert_after": "orbit_disposicao",
         "description": "A montagem deixa de contar e de aparecer nas propostas desta marca."},
        {"fieldname": "orbit_portes_gratis_acima", "fieldtype": "Currency", "label": "Portes grátis a partir de (com IVA)",
         "insert_after": "orbit_sem_montagem",
         "description": "Regra de portes da loja da marca. Preenchido, o transporte das propostas segue esta regra "
                        "em vez dos valores por produto."},
        {"fieldname": "orbit_portes_valor", "fieldtype": "Currency", "label": "Portes abaixo desse valor (sem IVA)",
         "insert_after": "orbit_portes_gratis_acima"},
        {"fieldname": "orbit_portes_zona", "fieldtype": "Data", "label": "Zona de entrega",
         "insert_after": "orbit_portes_valor", "description": "Ex.: Portugal Continental."},
        {"fieldname": "orbit_prop_omissao", "fieldtype": "Section Break", "label": "Textos por omissão das propostas",
         "insert_after": "orbit_iban", "collapsible": 1},
        {"fieldname": "orbit_validade_dias", "fieldtype": "Int", "label": "Validade (dias)", "default": str(_VALIDADE),
         "insert_after": "orbit_prop_omissao"},
        {"fieldname": "orbit_garantia", "fieldtype": "Small Text", "label": "Garantia", "default": _GARANTIA,
         "insert_after": "orbit_validade_dias"},
        {"fieldname": "orbit_pagamento", "fieldtype": "Small Text", "label": "Condições de pagamento",
         "default": _PAGAMENTO, "insert_after": "orbit_garantia"},
        {"fieldname": "orbit_prazo", "fieldtype": "Small Text", "label": "Prazo de entrega", "default": _PRAZO,
         "insert_after": "orbit_pagamento"},
        {"fieldname": "orbit_texto_intro", "fieldtype": "Small Text", "label": "Texto de introdução",
         "insert_after": "orbit_prazo"},
        {"fieldname": "orbit_condicoes", "fieldtype": "Text Editor", "label": "Condições comerciais (página anexa)",
         "insert_after": "orbit_texto_intro",
         "description": "Sai numa página própria no fim de cada proposta desta marca. Vazio = sem página anexa."},
    ],
    "Quotation": [
        # 28-11-2026 (PLANO-FUNIL-UNICO-ORCAMENTOS F2): orçamentos que nasceram de um pedido de orçamento de uma loja
        {"fieldname": "orbit_orcamento_loja", "fieldtype": "Data", "label": "Pedido de orçamento da loja", "read_only": 1,
         "insert_after": "orbit_marca", "depends_on": "orbit_orcamento_loja", "no_copy": 1,
         "description": "Ao enviar ao cliente, o carrinho da loja abre com estes produtos e quantidades."},
        {"fieldname": "orbit_carrinho", "fieldtype": "Data", "label": "Carrinho na loja", "options": "URL", "read_only": 1,
         "insert_after": "orbit_orcamento_loja", "depends_on": "orbit_orcamento_loja", "no_copy": 1},
        # 30-11-2026: texto do email já revisto (preenche o diálogo «Enviar»; «[carrinho]» marca onde vai o botão)
        {"fieldname": "orbit_mensagem_envio", "fieldtype": "Small Text", "label": "Mensagem do email de envio",
         "insert_after": "orbit_carrinho", "no_copy": 1,
         "description": "Preenche o diálogo «Enviar». Uma linha só com [carrinho] marca onde vai o botão do carrinho."},
        {"fieldname": "orbit_marca", "fieldtype": "Link", "options": "Brand", "label": "Marca",
         "insert_after": "naming_series", "in_standard_filter": 1, "in_list_view": 1,
         "description": "Escolhe o logótipo, a série, o rodapé e os textos por omissão."},
        {"fieldname": "orbit_prop_sec", "fieldtype": "Section Break", "label": "Proposta",
         "insert_after": "ignore_pricing_rule"},
        {"fieldname": "orbit_texto_intro", "fieldtype": "Text Editor", "label": "Texto de introdução",
         "insert_after": "orbit_prop_sec"},
        {"fieldname": "orbit_prop_sec2", "fieldtype": "Section Break", "insert_after": "orbit_texto_intro"},
        {"fieldname": "orbit_transporte_modo", "fieldtype": "Select", "label": "Transporte e montagem",
         "options": "Por produto\nNo total\nNão incluir", "default": "Por produto",
         "insert_after": "orbit_prop_sec2"},
        {"fieldname": "orbit_transporte_total", "fieldtype": "Currency", "label": "Transporte (total)",
         "depends_on": "eval:doc.orbit_transporte_modo=='No total'", "insert_after": "orbit_transporte_modo"},
        {"fieldname": "orbit_montagem_total", "fieldtype": "Currency", "label": "Montagem (total)",
         "depends_on": "eval:doc.orbit_transporte_modo=='No total'", "insert_after": "orbit_transporte_total"},
        {"fieldname": "orbit_mostrar_iva", "fieldtype": "Check", "label": "Mostrar o IVA e o total com IVA",
         "default": "1", "insert_after": "orbit_montagem_total"},
        {"fieldname": "orbit_imprimir_total", "fieldtype": "Check", "label": "Imprimir o total na proposta",
         "default": "1", "insert_after": "orbit_mostrar_iva"},
        {"fieldname": "orbit_anexar_condicoes", "fieldtype": "Check", "label": "Anexar as condições comerciais da marca",
         "default": "1", "insert_after": "orbit_imprimir_total"},
        # 24-11-2026: versões da proposta (a alternativa é outra proposta, B, C…, com o seu total)
        {"fieldname": "orbit_proposta_base", "fieldtype": "Link", "options": "Quotation", "label": "Versão de",
         "read_only": 1, "no_copy": 1, "insert_after": "orbit_marca"},
        {"fieldname": "orbit_versao", "fieldtype": "Data", "label": "Versão", "read_only": 1, "no_copy": 1,
         "insert_after": "orbit_proposta_base"},
        # 25-11-2026: o orçamento pertence a um negócio do CRM (orbit/propostas/negocio.py)
        {"fieldname": "orbit_negocio", "fieldtype": "Link", "options": "CRM Deal", "label": "Negócio",
         "insert_after": "orbit_versao", "in_standard_filter": 1, "no_copy": 0,
         "description": "Vazio = nasce um negócio novo ao gravar. As versões ficam no negócio da base."},
        {"fieldname": "orbit_valor_negocio", "fieldtype": "Currency", "label": "Valor para o negócio",
         "insert_after": "orbit_negocio", "no_copy": 1,
         "description": "Vazio = o total sem IVA. As propostas do portal levam aqui 12 × o mensal + o único."},
        {"fieldname": "orbit_ref_portal", "fieldtype": "Data", "label": "Proposta do portal", "read_only": 1,
         "no_copy": 1, "insert_after": "orbit_valor_negocio", "unique": 0},
        {"fieldname": "orbit_link_portal", "fieldtype": "Data", "label": "Endereço da proposta", "options": "URL",
         "read_only": 1, "no_copy": 1, "insert_after": "orbit_ref_portal"},
        {"fieldname": "orbit_prop_col", "fieldtype": "Column Break", "insert_after": "orbit_anexar_condicoes"},
        {"fieldname": "orbit_garantia", "fieldtype": "Small Text", "label": "Garantia",
         "insert_after": "orbit_prop_col"},
        {"fieldname": "orbit_pagamento", "fieldtype": "Small Text", "label": "Condições de pagamento",
         "insert_after": "orbit_garantia"},
        {"fieldname": "orbit_prazo", "fieldtype": "Small Text", "label": "Prazo de entrega",
         "insert_after": "orbit_pagamento"},
        # 30-11-2026 (maqueta v2): o assunto, o pedido do cliente e a resposta ponto a ponto à listagem dele
        {"fieldname": "orbit_assunto", "fieldtype": "Data", "label": "Assunto",
         "insert_after": "orbit_marca", "description": "Sai no cabeçalho do orçamento. Ex.: Equipamento Pedagógico Inclusivo."},
        {"fieldname": "orbit_resposta_sec", "fieldtype": "Section Break", "label": "Resposta ao pedido do cliente",
         "insert_after": "orbit_prazo", "collapsible": 1,
         "description": "Só na disposição «Resumo e fichas em anexo»."},
        {"fieldname": "orbit_pedido", "fieldtype": "Small Text", "label": "V/ pedido",
         "insert_after": "orbit_resposta_sec",
         "description": "Ex.: email de 30-11-2026 — «Aquisição de…», com resposta até 04-12-2026."},
        {"fieldname": "orbit_resposta", "fieldtype": "Table", "options": "Resposta ao Pedido",
         "label": "Resposta à listagem", "insert_after": "orbit_pedido",
         "description": "Cada especificação pedida, o que se propõe e a situação. «Grupo» abre um título (ex.: 1 · Painel 65\")."},
        {"fieldname": "orbit_nao_incluido", "fieldtype": "Small Text", "label": "Não incluído neste orçamento",
         "insert_after": "orbit_resposta", "description": "Um ponto por linha."},
    ],
    "Item": [
        {"fieldname": "orbit_caracteristicas", "fieldtype": "Small Text", "label": "Características",
         "insert_after": "description",
         "description": "Uma por linha, «Nome: valor». Passam para as propostas com o artigo."},
    ],
    "Quotation Item": [
        {"fieldname": "orbit_caracteristicas", "fieldtype": "Small Text", "label": "Características",
         "insert_after": "description", "fetch_from": "item_code.orbit_caracteristicas", "fetch_if_empty": 1,
         "description": "Uma por linha, «Nome: valor». Saem na proposta debaixo da descrição."},
        {"fieldname": "orbit_resumo", "fieldtype": "Data", "label": "Linha de resumo",
         "insert_after": "item_name",
         "description": "Uma linha curta por baixo do nome na tabela de resumo. Vazio = o princípio da descrição."},
        {"fieldname": "orbit_observacoes", "fieldtype": "Small Text", "label": "Observações",
         "insert_after": "orbit_caracteristicas", "in_list_view": 0},
        {"fieldname": "orbit_transporte", "fieldtype": "Currency", "label": "Transporte desta linha",
         "insert_after": "rate", "depends_on": "eval:!doc.orbit_de",
         "description": "Total da linha, sem IVA. Só conta com «Transporte e montagem: Por produto»."},
        {"fieldname": "orbit_montagem", "fieldtype": "Currency", "label": "Montagem desta linha",
         "insert_after": "orbit_transporte", "depends_on": "eval:!doc.orbit_de"},
        {"fieldname": "orbit_chave", "fieldtype": "Data", "label": "Chave da linha", "hidden": 1, "no_copy": 0,
         "read_only": 1, "insert_after": "orbit_montagem"},
        {"fieldname": "orbit_de", "fieldtype": "Data", "label": "Transporte/montagem da linha", "hidden": 1,
         "read_only": 1, "insert_after": "orbit_chave"},
        {"fieldname": "orbit_fonte", "fieldtype": "Data", "label": "Dados vindos de", "read_only": 1,
         "insert_after": "orbit_de"},
    ],
}


def garantir():
    if not frappe.db.exists("DocType", "Quotation"):
        return   # tenant sem ERPNext
    try:
        from frappe.custom.doctype.custom_field.custom_field import create_custom_field
        for dt, campos in CAMPOS.items():
            for c in campos:
                if not frappe.db.exists("Custom Field", {"dt": dt, "fieldname": c["fieldname"]}):
                    create_custom_field(dt, {**c, "module": "Orbit"})
        _reparar_percentagens()
        _servicos()
        _formato()
        frappe.db.commit()
    except Exception:
        frappe.log_error(title="orbit.propostas.garantir")


def _reparar_percentagens():
    """Ao acrescentar a coluna com valor por omissão às linhas que já existem, o Frappe grava «50 %%» (escapa o %
    para o SQL e o escape fica). Visto a 10-11-2026 nas três marcas da JF."""
    for dt in ("Brand", "Quotation"):
        for campo in ("orbit_pagamento", "orbit_garantia", "orbit_prazo"):
            for r in frappe.get_all(dt, filters={campo: ["is", "set"], "docstatus": ["<", 2]}, fields=["name", campo]):
                if "%%" in (r[campo] or ""):
                    frappe.db.set_value(dt, r.name, campo, r[campo].replace("%%", "%"), update_modified=False)


def _servicos():
    """TRANSPORTE e MONTAGEM: artigos sem stock, que as regras acrescentam ao Orçamento."""
    if not frappe.db.get_value("Company", {}, "name"):
        return   # sem empresa configurada ainda (assistente por correr)
    grupo = "Services" if frappe.db.exists("Item Group", "Services") else \
        frappe.db.get_value("Item Group", {"is_group": 0}, "name")
    uom = frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos"
    for codigo, nome in SERVICOS.items():
        if frappe.db.exists("Item", codigo):
            continue
        frappe.get_doc({"doctype": "Item", "item_code": codigo, "item_name": nome, "description": nome,
                        "item_group": grupo, "stock_uom": uom, "is_stock_item": 0, "include_item_in_manufacturing": 0,
                        "is_sales_item": 1, "is_purchase_item": 0}).insert(ignore_permissions=True)


def _formato():
    """O modelo de impressão vive no ficheiro e é reposto a cada migração (alterações à mão perdem-se)."""
    with open(os.path.join(os.path.dirname(__file__), "proposta.html"), encoding="utf-8") as f:
        html = f.read()
    dados = {"doc_type": "Quotation", "module": "Orbit", "custom_format": 1, "print_format_type": "Jinja",
             "html": html, "standard": "No", "disabled": 0, "pdf_generator": "wkhtmltopdf",
             "margin_top": 12, "margin_bottom": 30, "margin_left": 0, "margin_right": 0,
             "print_format_builder": 0, "raw_printing": 0}
    if frappe.db.exists("Print Format", FORMATO):
        pf = frappe.get_doc("Print Format", FORMATO)
        if any(pf.get(k) != v for k, v in dados.items()):
            pf.update(dados)
            pf.save(ignore_permissions=True)
    else:
        frappe.get_doc({"doctype": "Print Format", "name": FORMATO, **dados}).insert(ignore_permissions=True)
    # o formato por omissão do Orçamento passa a ser este (Property Setter, como faz o ecrã «Personalizar»)
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter
    if frappe.db.get_value("Property Setter", {"doc_type": "Quotation", "property": "default_print_format"},
                           "value") != FORMATO:
        make_property_setter("Quotation", None, "default_print_format", FORMATO, "Data", for_doctype=True,
                             validate_fields_for_doctype=False)
