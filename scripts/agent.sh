#!/usr/bin/env bash
# Lance le serveur de l'agent sur http://localhost:2024. Usage : pnpm agent [options de langgraph dev]
# Les clés se saisissent dans l'application (Paramètres, Fournisseurs). Un fichier `.env` à la racine est
# facultatif : s'il existe, ses variables sont chargées aussi.
set -euo pipefail
# Pas de statistiques d'usage envoyées par la commande `langgraph`.
export LANGGRAPH_CLI_NO_ANALYTICS=${LANGGRAPH_CLI_NO_ANALYTICS:-1}
racine=$PWD
cd apps/constat
# L'app du Dock appelle `pnpm agent constat`.
[ "${1:-}" = constat ] && shift
if [ -f "$racine/.env" ]; then
  exec uv run --env-file "$racine/.env" langgraph dev --no-browser "$@"
fi
exec uv run langgraph dev --no-browser "$@"
