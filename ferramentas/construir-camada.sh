#!/usr/bin/env bash
# Constrói a camada nossa (Containerfile.app) e a marca (Containerfile.marca) por cima de uma BASE (02-12-2026).
# Uso: ferramentas/construir-camada.sh <base> <etiqueta-local>      ex.: … ghcr.io/…-base@sha256:… orbit-frappe:teste
set -euo pipefail
BASE="${1:?base}"; ALVO="${2:?etiqueta}"
docker build --build-arg=BASE="$BASE" --build-arg=CACHE_BUST="${GITHUB_SHA:-local}" \
  --tag=orbit-frappe:app --file=Containerfile.app .
docker build --build-arg=BASE=orbit-frappe:app --tag="$ALVO" --file=Containerfile.marca .
