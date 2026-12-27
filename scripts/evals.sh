#!/usr/bin/env bash
# Lance les evals avec un vrai modèle : chaque passage coûte des appels. Usage : pnpm evals [options pytest]
# Les clés viennent d'un fichier `.env` à la racine (noms des variables : README, « Les clés »).
set -euo pipefail
# La doc écrit parfois `pnpm evals constat`.
[ "${1:-}" = constat ] && shift
[ -f .env ] || { echo "Fichier .env absent : les evals ont besoin d'une clé (voir le README)." >&2; exit 1; }
# Mêmes réglages que le serveur.
while IFS=$'\t' read -r cle valeur; do
  export "$cle=$valeur"
done < <(jq -r '.env // {} | to_entries[] | [.key, .value] | @tsv' apps/constat/langgraph.json)
# `-n 0` : en série, pour ne pas envoyer plusieurs appels au modèle à la fois.
exec uv run --env-file .env pytest -n 0 -m eval apps/constat/agent/evals "$@"
