#!/usr/bin/env bash
# Ensaio de uma imagem do Orbit num site vazio, antes de ela ser publicada (02-12-2026).
#
# Porquê: a 02-12 a imagem trouxe o Frappe 16.62, que tirou uma função de que o nosso Início dependia; todas as
# verificações de ficheiros passaram e o Início só rebentou no navegador dos clientes. Este ensaio levanta a imagem
# como na produção (MariaDB + Redis), cria um site com TODAS as apps instaladas pela ordem do apps.txt, liga a
# interface nova e abre as páginas num Chromium sem ecrã (ferramentas/ensaio-navegador.mjs): qualquer excepção
# por apanhar no JavaScript, ou uma peça nossa que não aparece, faz falhar a construção.
#
# Uso (na raiz do repositório, com docker e node):  ferramentas/ensaio-imagem.sh <imagem>
# Deixa capturas e o registo em ./ensaio/ (o fluxo guarda-as como artefacto).
set -euo pipefail
IMG="${1:?imagem}"
REDE=orbit-ensaio
SITE=ensaio.localhost
mkdir -p ensaio
# palavras-passe só deste ensaio: geradas aqui, nunca impressas, a base morre no fim
DBPW=$(openssl rand -hex 16)
ADMPW=$(openssl rand -hex 16)
export ORBIT_ENSAIO_ADMIN="$ADMPW"

limpar() { docker rm -f orbit-ensaio orbit-ensaio-db orbit-ensaio-redis >/dev/null 2>&1 || true
           docker network rm "$REDE" >/dev/null 2>&1 || true; }
guardar() { docker exec orbit-ensaio bash -c 'cd /home/frappe/frappe-bench/logs && tail -n 400 ensaio-serve.log frappe.log web.error.log 2>/dev/null' > ensaio/servidor.log 2>&1 || true; }
trap 'guardar; limpar' EXIT
limpar
docker network create "$REDE" >/dev/null

docker run -d --name orbit-ensaio-db --network "$REDE" -e MARIADB_ROOT_PASSWORD="$DBPW" mariadb:11.8 \
  --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci --skip-character-set-client-handshake \
  --skip-innodb-read-only-compressed >/dev/null
docker run -d --name orbit-ensaio-redis --network "$REDE" redis:8.6-alpine >/dev/null
for i in $(seq 60); do
  docker exec orbit-ensaio-db mariadb -uroot -p"$DBPW" -e 'select 1' >/dev/null 2>&1 && break; sleep 2
done

docker run -d --name orbit-ensaio --network "$REDE" -p 8000:8000 -e DBPW="$DBPW" -e ADMPW="$ADMPW" \
  "$IMG" sleep infinity >/dev/null

echo "── site de ensaio com todas as apps"
docker exec orbit-ensaio bash -lc '
  set -euo pipefail
  cd /home/frappe/frappe-bench
  bench set-config -g db_host orbit-ensaio-db
  bench set-config -g redis_cache redis://orbit-ensaio-redis:6379
  bench set-config -g redis_queue redis://orbit-ensaio-redis:6379
  bench set-config -g redis_socketio redis://orbit-ensaio-redis:6379
  APPS=$(grep -v "^frappe$" sites/apps.txt | grep -v "^$" | sed "s/^/--install-app /" | tr "\n" " ")
  bench new-site '"$SITE"' --mariadb-user-host-login-scope=% --db-root-password "$DBPW" \
      --admin-password "$ADMPW" $APPS
  bench --site '"$SITE"' set-config orbit_interface_nova 1
  # Um site acabado de criar abre no assistente de configuração do Frappe, não no Início. Os tenants reais já o
  # passaram: dá-se aqui por concluído (tal como o assistente o marca no fim).
  printf "%s\n" "import frappe" \
    "frappe.db.sql(\"update \`tabInstalled Application\` set is_setup_complete=1\")" \
    "frappe.db.set_single_value(\"System Settings\", \"setup_complete\", 1)" \
    "frappe.db.commit()" | bench --site '"$SITE"' console >/dev/null
  # Entra-se como nos tenants: uma pessoa com os perfis todos, não o Administrator (que no desk do Frappe 16.62 fica
  # num ciclo /desk ↔ /apps num site novo).
  printf "%s\n" "import frappe" \
    "u = frappe.get_doc(dict(doctype=\"User\", email=\"ensaio@exemplo.pt\", first_name=\"Ensaio\", send_welcome_email=0, user_type=\"System User\")).insert(ignore_permissions=True)" \
    "u.add_roles(*[r for r in frappe.get_all(\"Role\", pluck=\"name\") if r not in (\"Guest\", \"All\", \"Administrator\", \"Desk User\")])" \
    "from frappe.utils.password import update_password; update_password(\"ensaio@exemplo.pt\", \"$ADMPW\")" \
    "frappe.db.commit()" | bench --site '"$SITE"' console >/dev/null
  # Como na implantação (orbit-implantar.sh): o migrate corre os after_migrate da app orbit, que põem de pé a grelha
  # de módulos (orbit.marca.sincronizar/achatar/repor_atalhos). Sem ele o site novo tem 0 ícones e o desk fica vazio.
  bench --site '"$SITE"' migrate
  bench use '"$SITE"'
' > ensaio/instalacao.log 2>&1 || { tail -60 ensaio/instalacao.log; echo "ERRO: o site de ensaio não se instalou"; exit 1; }
tail -5 ensaio/instalacao.log

echo "── servidor de ensaio"
docker exec -d orbit-ensaio bash -lc 'cd /home/frappe/frappe-bench && bench serve --port 8000 > logs/ensaio-serve.log 2>&1'
for i in $(seq 60); do
  curl -fs -o /dev/null http://localhost:8000/api/method/ping && break; sleep 2
done
curl -fs http://localhost:8000/api/method/ping >/dev/null || { echo "ERRO: o servidor de ensaio não respondeu"; exit 1; }

echo "── navegador"
node ferramentas/ensaio-navegador.mjs http://localhost:8000
