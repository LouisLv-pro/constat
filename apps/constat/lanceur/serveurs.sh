#!/bin/bash
# Démarre ou arrête les deux serveurs de Constat pour l'app du Dock.
# Usage : serveurs.sh demarrer | arreter
# Copié dans Constat.app par installer.sh, avec `lanceur.conf` (racine du dépôt, PATH).
# Un serveur qui tourne déjà est réutilisé et n'est jamais arrêté par ce script.
set -u

ici=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=/dev/null
. "$ici/lanceur.conf"
export PATH="$CHEMIN:/usr/bin:/bin:/usr/sbin:/sbin"

PORT_AGENT=2024
PORT_WEB=1420
DELAI_S=180
journaux="$HOME/Library/Logs/Constat"
etat="$HOME/Library/Application Support/Constat/lanceur"
mkdir -p "$journaux" "$etat"

ecoute() { /usr/bin/nc -z localhost "$1" >/dev/null 2>&1; }

# Lance une commande dans sa propre session : son pid est aussi celui de son groupe,
# ce qui permet d'arrêter tout l'arbre (uv, langgraph, node) d'un seul signal.
lancer() {
  local nom=$1
  shift
  (cd "$RACINE" && exec /usr/bin/perl -MPOSIX -e 'setsid(); exec @ARGV' "$@") \
    >"$journaux/$nom.log" 2>&1 </dev/null &
  echo $! >"$etat/$nom.pid"
}

vivant() { [ -f "$etat/$1.pid" ] && kill -0 "$(cat "$etat/$1.pid")" 2>/dev/null; }

arreter() {
  local nom pid
  for nom in agent web; do
    [ -f "$etat/$nom.pid" ] || continue
    pid=$(cat "$etat/$nom.pid")
    kill -TERM -- "-$pid" 2>/dev/null
    rm -f "$etat/$nom.pid"
  done
}

echec() {
  echo "$1"
  [ -n "${2:-}" ] && [ -f "$journaux/$2.log" ] && tail -n 6 "$journaux/$2.log"
  echo "Journaux : $journaux"
  arreter
  exit 1
}

demarrer() {
  [ -d "$RACINE/apps/constat" ] || echec "Dépôt introuvable : $RACINE. Relance apps/constat/lanceur/installer.sh."
  ecoute $PORT_AGENT || lancer agent pnpm agent constat
  # La version construite (une seconde de plus au démarrage) : deux à trois fois moins de travail pour
  # le navigateur que le serveur de développement (spec 104).
  ecoute $PORT_WEB || lancer web pnpm --filter constat servir

  local attente=0
  until ecoute $PORT_AGENT && ecoute $PORT_WEB; do
    if [ -f "$etat/agent.pid" ] && ! vivant agent && ! ecoute $PORT_AGENT; then
      echec "Le serveur de l'agent s'est arrêté au démarrage." agent
    fi
    if [ -f "$etat/web.pid" ] && ! vivant web && ! ecoute $PORT_WEB; then
      echec "L'interface s'est arrêtée au démarrage." web
    fi
    [ $attente -ge $DELAI_S ] && echec "Constat n'a pas démarré en $DELAI_S secondes."
    sleep 1
    attente=$((attente + 1))
  done
}

case "${1:-}" in
  demarrer) demarrer ;;
  arreter) arreter ;;
  *) echo "Usage : serveurs.sh demarrer | arreter" >&2; exit 2 ;;
esac
