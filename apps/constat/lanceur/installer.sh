#!/bin/bash
# Fabrique ~/Applications/Constat.app : une app à glisser dans le Dock, qui démarre les
# serveurs de Constat depuis ce dépôt et ouvre l'interface.
# Usage, depuis un terminal : bash apps/constat/lanceur/installer.sh
# À relancer si le dépôt change de dossier, ou si pnpm, uv ou node changent d'emplacement.
set -euo pipefail

ici=$(cd "$(dirname "$0")" && pwd)
racine=$(cd "$ici/../../.." && pwd)
app="$HOME/Applications/Constat.app"

chemin=""
for outil in pnpm uv node; do
  trouve=$(command -v "$outil") || { echo "$outil introuvable dans le PATH." >&2; exit 1; }
  dossier=$(dirname "$trouve")
  case ":$chemin:" in *":$dossier:"*) ;; *) chemin="${chemin:+$chemin:}$dossier" ;; esac
done

mkdir -p "$HOME/Applications"
rm -rf "$app"
/usr/bin/osacompile -s -o "$app" "$ici/constat.applescript"

ressources="$app/Contents/Resources"
cp "$ici/serveurs.sh" "$ressources/serveurs.sh"
printf 'RACINE=%q\nCHEMIN=%q\n' "$racine" "$chemin" >"$ressources/lanceur.conf"

# Icône : rendue depuis icone.svg, aux tailles que demande macOS.
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/Constat.iconset"
for taille in 16 32 128 256 512; do
  double=$((taille * 2))
  /usr/bin/sips -s format png -z "$taille" "$taille" "$ici/icone.svg" \
    --out "$tmp/Constat.iconset/icon_${taille}x${taille}.png" >/dev/null
  /usr/bin/sips -s format png -z "$double" "$double" "$ici/icone.svg" \
    --out "$tmp/Constat.iconset/icon_${taille}x${taille}@2x.png" >/dev/null
done
/usr/bin/iconutil -c icns "$tmp/Constat.iconset" -o "$ressources/applet.icns"
rm -f "$ressources/Assets.car"
/usr/libexec/PlistBuddy -c "Delete :CFBundleIconName" "$app/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleName Constat" "$app/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string local.constat.lanceur" "$app/Contents/Info.plist"

# Le contenu a changé après la compilation : la signature locale est refaite.
/usr/bin/codesign --force --sign - "$app" >/dev/null 2>&1
touch "$app"

echo "Installée : $app"
echo "Glisse-la dans le Dock. Elle lance le code de : $racine"
