#!/usr/bin/env bash
# Verificações da imagem do Orbit (antes viviam inline no imagem.yml; partilhadas pelo base.yml desde 02-12-2026).
# Uso: ferramentas/verificar-imagem.sh <imagem>   (corre na raiz do repositório)
set -euo pipefail
IMG="${1:?imagem}"

echo "── Verificar que a imagem tem o que o apps.json pede"
# O nome da app Frappe nem sempre é o último segmento do URL: o nosso
# repositório chama-se Stratechna-Orbit-App e a app chama-se orbit. Por
# isso a entrada aceita um campo "app" com o nome real.
(
ESPERADAS=$(python3 -c "
import json
print(' '.join(['frappe'] + [a.get('app') or a['url'].rstrip('/').split('/')[-1]
                             for a in json.load(open('apps.json'))]))")
PRESENTES=" $(docker run --rm --entrypoint ls "$IMG" \
              /home/frappe/frappe-bench/apps | tr '\n' ' ') "
FALTAM=""
for a in $ESPERADAS; do
  case "$PRESENTES" in *" $a "*) ;; *) FALTAM="$FALTAM $a" ;; esac
done
if [ -n "$FALTAM" ]; then echo "ERRO: a imagem não tem:$FALTAM"; exit 1; fi
echo "imagem verificada: $ESPERADAS"
)

echo "── Verificar que a nossa app vai na versão deste commit"
# Já se publicou uma imagem com a app na versão anterior porque a camada
# do clone veio da cache. Aqui confirma-se contra um ficheiro que só
# existe na versão nova.
(
docker run --rm --entrypoint ls "$IMG" \
  /home/frappe/frappe-bench/apps/orbit/orbit/public/js
docker run --rm --entrypoint grep "$IMG" -q repor_nomes \
  /home/frappe/frappe-bench/apps/orbit/orbit/marca.py \
  || { echo "ERRO: a app na imagem não é a deste commit"; exit 1; }
# e, mais forte, os ficheiros de que mais depende o arranque têm de ser byte a byte os deste checkout
for f in orbit/hooks.py orbit/public/js/orbit.js orbit/public/interface/app.js orbit/www/orbit.py; do
  a=$(sha256sum "$f" | cut -c1-64)
  b=$(docker run --rm --entrypoint sha256sum "$IMG" "/home/frappe/frappe-bench/apps/orbit/$f" | cut -c1-64)
  [ "$a" = "$b" ] || { echo "ERRO: $f na imagem não é o deste commit"; exit 1; }
done
echo "app orbit = este commit"
)

echo "── Verificar que os símbolos dos módulos são os nossos"
# A marca destes entra por ficheiro, dentro do código de outras apps —
# o sítio onde é mais fácil desaparecer sem ninguém dar por isso. A
# prova é o fundo da nossa caixa (#22303d), que o upstream não usa.
(
for a in erpnext:projects frappe:users hrms:payroll; do
  app=${a%%:*}; mod=${a##*:}
  docker run --rm --entrypoint grep "$IMG" -q '#22303d' \
    "/home/frappe/frappe-bench/apps/$app/$app/public/icons/desktop_icons/solid/$mod.svg" \
    || { echo "ERRO: $app/$mod ainda é o símbolo de origem"; exit 1; }
done
echo "símbolos dos módulos verificados nas três apps"
)

echo "── Verificar a marca das apps de frontend próprio"
# O nome do fabricante nestas três apps não vive nas definições: vive no
# título da página, no manifesto PWA e dentro dos pacotes compilados. É
# onde uma actualização do upstream o repõe sem ninguém dar por isso.
(
falhou=0
v() { # ficheiro, texto que NÃO pode lá estar
  if docker run --rm --entrypoint grep "$IMG" -q "$2" \
       "/home/frappe/frappe-bench/apps/$1"; then
    echo "ERRO: '$2' ainda aparece em $1"; falhou=1
  else echo "ok: $1"; fi
}
v crm/crm/www/crm.html "Frappe CRM"
v crm/crm/public/frontend/manifest.webmanifest "Frappe CRM"
v helpdesk/helpdesk/www/helpdesk/index.html "<title>Helpdesk<"
v helpdesk/helpdesk/public/desk/manifest.webmanifest "Frappe Helpdesk"
v hrms/hrms/public/frontend/manifest.webmanifest "Frappe HR"
# os pacotes compilados: nenhum pode trazer o nome de duas palavras
for d in crm/crm/public/frontend/assets helpdesk/helpdesk/public/desk/assets \
         hrms/hrms/public/frontend/assets; do
  n=$(docker run --rm --entrypoint sh "$IMG" -c \
      "grep -rl 'Frappe CRM\|Frappe Helpdesk\|Frappe HR' /home/frappe/frappe-bench/apps/$d 2>/dev/null | wc -l")
  [ "$n" = "0" ] || { echo "ERRO: $n pacotes em $d ainda trazem o nome do fabricante"; falhou=1; }
done
# a segunda cópia dos símbolos, a que o campo icon_image usa
for f in erpnext/erpnext/public/desktop_icons/support.svg \
         hrms/hrms/public/icons/desktop_icons/leaves.svg; do
  docker run --rm --entrypoint grep "$IMG" -q '#22303d' \
    "/home/frappe/frappe-bench/apps/$f" \
    || { echo "ERRO: $f ainda é o símbolo de origem"; falhou=1; }
done
# Os logótipos do fabricante estão desenhados DENTRO dos pacotes, como
# chamadas de render; trocá-los é escrever JavaScript à mão no meio de
# código minificado. Uma versão deste passo produziu `stroke-width`
# com crases — chave inválida — e o pacote deixava de carregar sem que
# nada aqui se queixasse. Daí a verificação de sintaxe.
for f in crm/crm/public/frontend/assets helpdesk/helpdesk/public/desk/assets; do
  docker run --rm --entrypoint sh "$IMG" -c \
    "cd /home/frappe/frappe-bench/apps/$f && for j in *.js; do node --check \"\$j\" || exit 1; done" \
    || { echo "ERRO: JavaScript inválido em $f depois da marca"; falhou=1; }
done
# e o logótipo do fabricante não pode sobrar em pacote nenhum
for a in "helpdesk:M93.9278 0H23.1013" "crm:M214.286 0H85.7143"; do
  app=${a%%:*}; d=${a#*:}
  n=$(docker run --rm --entrypoint sh "$IMG" -c \
      "grep -rl '$d' /home/frappe/frappe-bench/apps/$app --include='*.js' 2>/dev/null | wc -l")
  [ "$n" = "0" ] || { echo "ERRO: o logótipo do $app ainda aparece em $n pacotes"; falhou=1; }
done
# O comutador de apps lê o gancho add_to_apps_screen de cada hooks.py,
# e não a tabela dos ícones: era por aí que o ERP aparecia com o «E»
# verde do ERPNext depois de todo o resto já estar marcado.
for h in frappe/frappe erpnext/erpnext hrms/hrms crm/crm helpdesk/helpdesk wiki/wiki; do
  n=$(docker run --rm --entrypoint sh "$IMG" -c \
      "grep -c 'assets/orbit/icons/apps/' /home/frappe/frappe-bench/apps/$h/hooks.py")
  [ "$n" -ge 1 ] || { echo "ERRO: $h ainda aponta o comutador de apps para o logótipo de origem"; falhou=1; }
done
docker run --rm --entrypoint grep "$IMG" -rq 'images/framework.png' \
  /home/frappe/frappe-bench/apps/crm/crm/public/frontend/assets \
  && { echo "ERRO: a entrada «Desk» do CRM ainda tem o logótipo do Frappe"; falhou=1; } || true
# O rodape de TODOS os emails: o ERPNext punha la uma ligacao de
# marketing para frappe.io, dentro do correio dos nossos clientes.
docker run --rm --entrypoint grep "$IMG" -q 'source=via_email_footer' \
  /home/frappe/frappe-bench/apps/erpnext/erpnext/hooks.py \
  && { echo "ERRO: o rodape dos emails ainda aponta para o frappe.io"; falhou=1; } || true
[ $falhou -eq 0 ] || exit 1
echo "marca das apps de frontend próprio verificada"
)

