"""Um acontecimento de um envio de marketing: entrega, abertura, clique, saída, devolução ou queixa
(03-12-2026, docs/PLANO-ESTATISTICAS-EMAIL-MARKETING.md, E1).

O Envio de Marketing guarda os contadores (para leituras rápidas); aqui fica o pormenor que dá o painel,
o mapa de cliques e os dispositivos. As aberturas e cliques automáticos (Apple Mail, filtros de
segurança) ficam registados mas fora das taxas. Nunca se guarda o IP.
"""

from frappe.model.document import Document


class EventodeMarketing(Document):
    pass
