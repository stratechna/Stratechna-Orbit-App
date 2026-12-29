# A página /helpdesk (Desk) do Orbit: a do Helpdesk, tal e qual, com o tema
# Stratechna por cima. Mesma razão e mesmo mecanismo que orbit/www/crm.py. Com a interface nova, os endereços dos
# agentes (/helpdesk/tickets/…) abrem no /orbit (orbit/enderecos.py); a área de cliente (my-tickets, kb-public) fica.
from helpdesk.www.helpdesk.index import get_context, no_cache  # noqa: F401
