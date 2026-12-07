"""Textos do orçamento formal de serviços (aprovados pelo Vítor a 07-12-2026; docs/orcamento-email/textos-servicos-orcamento-formal.md).

Valem só nos orçamentos marcados «Orçamento formal» que têm apenas serviços (nenhum artigo de stock): o PDF mostra
«Prazo de execução», não tem portes e anexa estas condições gerais. Os orçamentos de produtos não mudam.
"""
import frappe

PRAZO = ("O trabalho começa depois da aceitação do orçamento, do pagamento inicial e das respostas às questões da fase "
         "inicial. O website fica pronto a publicar em 4 a 6 semanas, com uma ronda de revisões incluída. Os serviços de "
         "alojamento, domínio e correio eletrónico ficam ativos desde a aceitação.")
PAGAMENTO = ("Planos mensais faturados no início de cada período, durante os 12 meses indicados; serviços pontuais "
             "faturados na aceitação. As faturas pagam-se pelo Portal do Cliente da Stratechna (cartão, MB WAY, Multibanco "
             "ou transferência bancária), na data de vencimento. Valores acrescidos de IVA à taxa legal em vigor.")
GARANTIA = ("Durante a vigência do plano, a Stratechna corrige sem custos qualquer defeito de funcionamento do que "
            "entregou e faz as atualizações de segurança do website. Alterações de conteúdo ou de âmbito fora do plano "
            "são orçamentadas à parte.")

_SECCOES = [
    ("1. Objeto e validade", "Este orçamento descreve os serviços propostos, com os preços em euros sem IVA, e é válido "
     "até à data nele indicada. Os planos mensais entram por 12 meses."),
    ("2. Aceitação e contrato", "A aceitação faz-se pelo Portal do Cliente da Stratechna, onde é emitido, para assinatura "
     "digital, o Contrato de Prestação de Serviços com estes serviços e estes valores. Nas entidades públicas, a "
     "aceitação faz-se pela nota de encomenda ou pelo número de compromisso."),
    ("3. Execução", "A produção começa depois da aceitação e das respostas da fase inicial. Os trabalhos que precisam de "
     "aprovação são apresentados no Portal do Cliente, onde o Cliente os aprova ou pede alterações."),
    ("4. Colaboração do Cliente", "O Cliente entrega a tempo os conteúdos, os acessos e a informação necessários e "
     "garante que tem os direitos sobre os textos, as imagens e as marcas que entrega."),
    ("5. Encargos de terceiros", "Ficam por conta do Cliente os encargos de terceiros não incluídos no orçamento, como o "
     "registo de domínios, as licenças, o investimento em publicidade e as deslocações."),
    ("6. Pagamentos em atraso", "As faturas pagas depois do 8.º dia após o vencimento vencem juros de mora à taxa legal "
     "das transações comerciais (Decreto-Lei n.º 62/2013), mais 20 € de custos de cobrança por fatura."),
    ("7. Duração e denúncia", "Depois dos 12 meses, os planos renovam-se pelo ciclo de faturação e podem ser denunciados "
     "no Portal do Cliente, com efeito no fim do período já faturado."),
    ("8. Confidencialidade e dados pessoais", "A Stratechna guarda sigilo sobre a informação do Cliente e trata os dados "
     "pessoais só no que for necessário à prestação dos serviços, nos termos do RGPD."),
    ("9. Foro", "Para os litígios fica competente a Comarca de Lisboa."),
]
CONDICOES = "".join(f"<h4>{t}</h4><p>{x}</p>" for t, x in _SECCOES)


def so_servicos(doc) -> bool:
    """Orçamento formal sem nenhum artigo de stock (linhas automáticas e alternativas não contam)."""
    if not doc.get("orbit_orcamento_formal"):
        return False
    for l in doc.items or []:
        if l.get("orbit_de") or not l.item_code:
            continue
        if frappe.db.get_value("Item", l.item_code, "is_stock_item"):
            return False
    return True


def aplicar(doc, marca=None):
    """Prazo/pagamento/garantia de serviços quando ainda estão vazios ou com os textos de produtos da marca."""
    if not so_servicos(doc):
        return
    for campo, texto in (("orbit_prazo", PRAZO), ("orbit_pagamento", PAGAMENTO), ("orbit_garantia", GARANTIA)):
        atual = (doc.get(campo) or "").strip()
        da_marca = ((marca.get(campo) if marca else None) or "").strip()
        if not atual or atual == da_marca:
            doc.set(campo, texto)
