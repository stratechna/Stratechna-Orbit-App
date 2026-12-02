# Camada nossa por cima da BASE aprovada (02-12-2026, pedido do Vítor depois do incidente do Início).
#
# Até aqui cada imagem refazia o bench inteiro a partir dos ramos de 10 apps de fora (version-16, main, master,
# develop) — uma correcção nossa de uma linha trazia tudo o que essas equipas tinham publicado nesse dia. A 02-12
# veio assim o Frappe 16.62, que tirou `frappe.utils.get_route_for_icon` e partiu o Início em todos os tenants.
#
# Agora:
#   * a BASE (Frappe, ERPNext, HRMS, CRM, Helpdesk, Wiki, …) só muda pelo fluxo «Base do Orbit» (base.yml), que
#     a constrói, a ensaia e propõe a troca num pull request — `base.txt` diz qual está aprovada;
#   * esta camada só troca as NOSSAS apps (orbit e orbit_tempo) por cima dela. A marca (Containerfile.marca)
#     aplica-se a seguir, como antes, sobre os ficheiros da base que ainda vêm de origem.
#
# Os ficheiros públicos das duas apps chegam ao Frappe por ligação simbólica (assets/<app> → apps/<app>/<app>/public,
# criada pelo bench init da base), por isso basta trocar as pastas — nenhuma das duas tem pacotes a compilar.

ARG BASE
FROM ${BASE}

USER frappe
WORKDIR /home/frappe/frappe-bench

RUN rm -rf apps/orbit && mkdir -p apps/orbit
COPY --chown=frappe:0 orbit apps/orbit/orbit
COPY --chown=frappe:0 pyproject.toml README.md license.txt apps/orbit/

# O Tempo vem do seu próprio repositório, sempre no main (é nosso).
ARG TEMPO_REF=main
RUN set -eu; \
    rm -rf apps/orbit_tempo; \
    mkdir -p /tmp/tempo apps/orbit_tempo; \
    curl -fsSL "https://github.com/stratechna/Stratechna-Orbit-Tempo/archive/refs/heads/${TEMPO_REF}.tar.gz" \
      | tar -xz -C /tmp/tempo --strip-components=1; \
    cp -r /tmp/tempo/. apps/orbit_tempo/; rm -rf /tmp/tempo; \
    env/bin/pip install -q -e apps/orbit -e apps/orbit_tempo; \
    test -L assets/orbit && test -L assets/orbit_tempo; \
    test -f assets/orbit/js/orbit.js
