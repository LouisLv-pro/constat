"""Marque d'un projet (spec 03, décisions 0002 et 0004).

`convertir_design` est une fonction pure : un fichier design (en-tête YAML au format DESIGN.md de
Google) devient un `marque.json` (`name`, `isDark`, `colors`, `fonts`, `logo`). Le corps du
fichier n'est jamais lu.

`definir_marque` et `definir_logo` (exposées par `projets.py`) valident tout dans un dossier
temporaire du système, contrôlent le résultat avec `controler` (spec 55, en Python), puis
seulement copient les fichiers validés dans `marque/`. Un refus n'écrit donc rien. Les noms de
fichiers du dossier `marque/` sont fixes : le nom déposé ne sert qu'à lire l'extension.
"""

import colorsys
import json
import re
import struct
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from constat import config
from constat.projets import ErreurProjet, ecrire, ecrire_json, lire_marque, projet_existant, sous
from constat.resultat import sans_chemins

RE_ENTETE = re.compile(r"---[ \t]*\r?\n(.*?)^---[ \t]*\r?$", re.DOTALL | re.MULTILINE)
RE_COULEUR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
RE_POLICE = re.compile(r"""\s*(?:"([^"]*)"|'([^']*)'|([^,]+))""")
SEUIL_SOMBRE = 0.18
CLES_TEXTE = ("ink", "text", "on-surface", "on-background", "foreground")
CLES_FOND = ("canvas", "background", "surface")
CLES_ACCENT = ("accent", "secondary", "link", "tertiary")
PREFIXES_TITRE = ("display", "headline", "heading", "h1")
LOGOS = ("logo.svg", "logo.png")


# --- Conversion d'un fichier design -------------------------------------------------------------


def _couleur(valeur: Any) -> str | None:
    """`#RRGGBB` majuscules, ou `None` pour tout ce qui n'est pas `#RGB` ou `#RRGGBB`."""
    if not isinstance(valeur, str) or not RE_COULEUR.fullmatch(valeur.strip()):
        return None
    chiffres = valeur.strip().removeprefix("#").upper()
    if len(chiffres) == 3:
        chiffres = "".join(c * 2 for c in chiffres)
    return f"#{chiffres}"


def _premiere_couleur(couleurs: dict, cles: tuple[str, ...]) -> str | None:
    for cle in cles:
        trouvee = _couleur(couleurs.get(cle))
        if trouvee:
            return trouvee
    return None


def _premiere_police(entree: Any) -> str | None:
    famille = entree.get("fontFamily") if isinstance(entree, dict) else None
    if not isinstance(famille, str):
        return None
    trouve = RE_POLICE.match(famille)
    if not trouve:
        return None
    nom = next(g for g in trouve.groups() if g is not None).strip()
    return nom or None


def _polices(typographie: Any) -> dict[str, str]:
    if not isinstance(typographie, dict):
        return {}
    entrees = [(str(cle), entree) for cle, entree in typographie.items()]

    def premiere(prefixes: tuple[str, ...] | None) -> str | None:
        for cle, entree in entrees:
            if prefixes is None or cle.startswith(prefixes):
                police = _premiere_police(entree)
                if police:
                    return police
        return None

    titres = premiere(PREFIXES_TITRE) or premiere(None)
    corps = premiere(("body",)) or titres
    polices = {"heading": titres, "body": corps}
    return {role: police for role, police in polices.items() if police}


def _luminance(couleur: str) -> float:
    """Luminance relative WCAG d'un `#RRGGBB`."""

    def lineaire(deux_chiffres: str) -> float:
        c = int(deux_chiffres, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lineaire(couleur[i : i + 2]) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def convertir_design(texte: str) -> dict:
    """Fichier design (en-tête YAML) vers dictionnaire `marque.json`. Lève `ErreurProjet`."""
    trouve = RE_ENTETE.match(texte.lstrip("﻿"))
    if not trouve:
        raise ErreurProjet(
            "Fichier design illisible : l'en-tête YAML est absent (il doit ouvrir le fichier, "
            "entre deux lignes `---`)."
        )
    try:
        entete = yaml.safe_load(trouve.group(1))
    except yaml.YAMLError:
        raise ErreurProjet("Fichier design illisible : l'en-tête YAML est invalide.") from None
    if not isinstance(entete, dict):
        raise ErreurProjet("Fichier design illisible : l'en-tête YAML doit être un dictionnaire.")

    couleurs = entete.get("colors")
    couleurs = couleurs if isinstance(couleurs, dict) else {}
    primaire = _couleur(couleurs.get("primary"))
    if primaire is None:
        raise ErreurProjet(
            "Fichier design inutilisable : `colors.primary` est absent ou illisible "
            "(attendu : #RGB ou #RRGGBB)."
        )
    fond = _premiere_couleur(couleurs, CLES_FOND) or "#FFFFFF"
    marque_couleurs = {
        "primary": primaire,
        "text": _premiere_couleur(couleurs, CLES_TEXTE) or primaire,
        "background": fond,
    }
    accent = _premiere_couleur(couleurs, CLES_ACCENT)
    if accent:
        marque_couleurs["accent"] = accent

    nom = entete.get("name")
    marque: dict[str, Any] = {
        "name": nom.strip() if isinstance(nom, str) and nom.strip() else "Marque",
        "isDark": _luminance(fond) < SEUIL_SOMBRE,
        "colors": marque_couleurs,
    }
    polices = _polices(entete.get("typography"))
    if polices:
        marque["fonts"] = polices
    return marque


# --- Contrôle avant enregistrement --------------------------------------------------------------


def _controler(marque: dict, dossier: Path, racine: Path) -> list[str]:
    """Contrôle la marque et son logo (fichiers sous `dossier`) par `controler` (spec 55) :
    renvoie les avertissements, lève sur un refus, sans chemin du poste (R7)."""
    try:
        avertissements = controler(marque, dossier)
    except ErreurProjet as erreur:
        detail = sans_chemins(str(erreur), racine, dossier)
        raise ErreurProjet(f"{detail}\nRien n'est enregistré.") from None
    return [sans_chemins(a, racine, dossier) for a in avertissements]


# --- Contrôle en Python et palette des séries (spec 55) -----------------------------------------
# Copies des jetons de `DESIGN.md` : le paquet de l'agent ne lit pas ce fichier, qui vit hors de
# l'app. À tenir alignées à la main.

# `series-1` à `series-5` (clair) : la palette d'un support sans marque.
PALETTE_NEUTRE = ("#2F74D0", "#D0561B", "#00876A", "#A87600", "#C7457C")
# `trend-favorable` (= `success`), `trend-unfavorable`, `error`, selon `isDark`. `trend-neutral`
# n'y est pas : un gris ne porte pas de sens, et les marques grises sont courantes.
COULEURS_SENS = {False: ("#0070F3", "#E5484D", "#EE0000"), True: ("#52A8FF", "#FF6166")}
FOND_CLAIR, FOND_SOMBRE = "#FFFFFF", "#0A0A0A"  # `canvas` clair et sombre
NOMBRE_SERIES = 5
# Spec 88 : simulation du daltonisme de Machado, Oliveira et Fernandes (2009), sévérité 1, en RGB
# linéaire ; celle du validateur dataviz de DESIGN.md.
MATRICES_DALTONISME = (
    (  # protanopie
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    (  # deutéranopie
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
)
MAX_POLICE = 60
# Une seule règle (le web applique la même) : lettres Unicode, chiffres, espace, `_`, `.`, `-`.
RE_POLICE_MARQUE = re.compile(rf"[\w .-]{{1,{MAX_POLICE}}}")


def nom_de_police_valide(nom: Any) -> bool:
    return isinstance(nom, str) and RE_POLICE_MARQUE.fullmatch(nom) is not None


ROLES_COULEUR = (("primary", True), ("text", True), ("background", True), ("accent", False))
SIGNATURE_PNG = b"\x89PNG\r\n\x1a\n"
RE_SVG_INTERDIT = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)
ELEMENTS_INTERDITS = frozenset(
    {
        "script",
        "foreignobject",
        "use",
        "animate",
        "animatemotion",
        "animatetransform",
        "animatecolor",
        "set",
        "object",
        "embed",
        "iframe",
    }
)
# Tout `url(` est refusé, sauf une référence interne `url(#id)` (un dégradé du logo lui-même),
# guillemets et espaces permis. Les références internes sont retirées avant la recherche.
RE_URL_INTERNE = re.compile(r"""url\(\s*(['"]?)#[A-Za-z_][\w.:-]*\1\s*\)""", re.IGNORECASE)
RE_URL_EXTERNE = re.compile(r"url\(", re.IGNORECASE)
RE_ESPACES_CTRL = re.compile(r"[\s\x00-\x1f]+")
RE_DIMENSION = re.compile(r"\s*(\d+(?:\.\d+)?)\s*(?:px)?\s*")
# Spec 88 : une déclaration `fill:` ou `stroke:` d'un attribut `style` ; groupe 1, sa valeur.
RE_STYLE_COULEUR = re.compile(r"(?:^|;)\s*(?:fill|stroke)\s*:\s*([^;]*)", re.IGNORECASE)
# Déclarations d'un élément `<style>` (`.a{fill:#fff}`), classes des exports d'Illustrator.
RE_FEUILLE_COULEUR = re.compile(r"(?:^|[;{\s])(?:fill|stroke)\s*:\s*([^;}]*)", re.IGNORECASE)
RE_RGB = re.compile(
    r"rgba?\(\s*(\d+(?:\.\d+)?%?)(?:\s*,\s*|\s+)(\d+(?:\.\d+)?%?)(?:\s*,\s*|\s+)(\d+(?:\.\d+)?%?)[^)]*\)"
)
MAX_COULEUR_SVG = 64  # au-delà, une valeur n'est pas une couleur (et la regex reste bornée)
# Noms de couleur CSS les plus courants dans un logo exporté (Figma écrit `fill="white"`).
COULEURS_NOMMEES = {
    "white": "#FFFFFF",
    "black": "#000000",
    "red": "#FF0000",
    "green": "#008000",
    "blue": "#0000FF",
    "yellow": "#FFFF00",
    "orange": "#FFA500",
    "gray": "#808080",
    "grey": "#808080",
    "silver": "#C0C0C0",
    "navy": "#000080",
    "teal": "#008080",
    "maroon": "#800000",
    "purple": "#800080",
    "olive": "#808000",
    "lime": "#00FF00",
    "aqua": "#00FFFF",
    "fuchsia": "#FF00FF",
}


def contraste(a: str, b: str) -> float:
    """Rapport de contraste WCAG 2 entre deux `#RRGGBB`."""
    claire, sombre = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (claire + 0.05) / (sombre + 0.05)


def _lab(couleur: str) -> tuple[float, float, float]:
    """CIELAB (D65) d'un `#RRGGBB`."""

    def lineaire(deux_chiffres: str) -> float:
        c = int(deux_chiffres, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lineaire(couleur[i : i + 2]) for i in (1, 3, 5))
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.072175 * b
    z = (0.0193339 * r + 0.119192 * g + 0.9503041 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def ecart(a: str, b: str) -> float:
    """Écart de couleur CIE76 entre deux `#RRGGBB`."""
    return sum((p - q) ** 2 for p, q in zip(_lab(a), _lab(b), strict=True)) ** 0.5


def _simuler(couleur: str, matrice: tuple[tuple[float, float, float], ...]) -> str:
    """La couleur vue avec un daltonisme : matrice appliquée en RGB linéaire, bornée à [0, 1],
    réencodée en `#RRGGBB` arrondi."""

    def lineaire(deux_chiffres: str) -> float:
        c = int(deux_chiffres, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    def srgb(c: float) -> float:
        c = min(max(c, 0.0), 1.0)
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055

    rgb = [lineaire(couleur[i : i + 2]) for i in (1, 3, 5)]
    vue = (srgb(sum(m * c for m, c in zip(ligne, rgb, strict=True))) for ligne in matrice)
    return "#" + "".join(f"{round(c * 255):02X}" for c in vue)


def ecart_daltonisme(a: str, b: str) -> float:
    """Spec 88 : écart CIE76 entre deux `#RRGGBB` vus avec une protanopie et une deutéranopie,
    le plus petit des deux."""
    return min(ecart(_simuler(a, m), _simuler(b, m)) for m in MATRICES_DALTONISME)


def _erreurs_schema(marque: Any) -> list[str]:
    """Le schéma de `marque.json` (`#RGB` accepté en plus de `#RRGGBB`)."""
    if not isinstance(marque, dict):
        return ["marque.json doit être un objet."]
    erreurs: list[str] = []
    nom = marque.get("name")
    if not isinstance(nom, str) or not nom.strip():
        erreurs.append("name : nom de la marque absent.")
    if "isDark" in marque and not isinstance(marque["isDark"], bool):
        erreurs.append("isDark : doit valoir true ou false.")
    if not isinstance(marque.get("colors"), dict):
        erreurs.append("colors : couleurs absentes (primary, text, background).")
    couleurs = _dict(marque.get("colors"))
    for role, requise in ROLES_COULEUR if isinstance(marque.get("colors"), dict) else ():
        valeur = couleurs.get(role)
        if (valeur is None and requise) or (valeur is not None and _couleur(valeur) is None):
            erreurs.append(f"colors.{role} : couleur absente ou illisible (#RRGGBB attendu).")
    polices = marque.get("fonts")
    for role in ("heading", "body") if isinstance(polices, dict) else ():
        police = polices.get(role) if isinstance(polices, dict) else None
        if police is not None and not nom_de_police_valide(police):
            erreurs.append(f"fonts.{role} : nom de police non valide.")
    logo = marque.get("logo")
    if logo is not None and (
        not isinstance(logo, dict)
        or any(not isinstance(logo.get(k, ""), str) for k in ("light", "dark"))
    ):
        erreurs.append('logo : doit être { "light": "logo.svg" }.')
    return erreurs


def _erreurs_contraste(couleurs: dict[str, str]) -> list[str]:
    erreurs = []
    fond = couleurs["background"]
    for role, minimum in (
        ("text", config.MIN_CONTRASTE_TEXTE),
        ("primary", config.MIN_CONTRASTE_GRAPHIQUE),
    ):
        rapport = contraste(couleurs[role], fond)
        if rapport < minimum:
            erreurs.append(
                f"colors.{role} : contraste de {couleurs[role]} sur le fond {fond} de "
                f"{rapport:.2f}:1, sous {minimum:g}:1."
            )
    return erreurs


def _avertissements_sens(couleurs: dict[str, str], sombre: bool) -> list[str]:
    """Un avertissement par couleur de la marque proche d'une couleur de sens (pas par jeton)."""
    sortie = []
    for role in ("primary", "accent"):
        couleur = couleurs.get(role)
        if (
            couleur
            and min(ecart(couleur, s) for s in COULEURS_SENS[sombre]) < config.MIN_ECART_SENS
        ):
            sortie.append(
                f"colors.{role} : {couleur} est proche d'une couleur de sens (favorable ou "
                "défavorable) des graphiques. Choisir une teinte plus éloignée."
            )
    return sortie


def _petit(largeur: float, hauteur: float, *, svg: bool = False) -> list[str]:
    """Un PNG est petit dès qu'un côté est sous le minimum ; un SVG, si ses deux dimensions
    déclarées le sont (spec 55)."""
    sous_minimum = (largeur < config.MIN_LOGO_PX, hauteur < config.MIN_LOGO_PX)
    if all(sous_minimum) if svg else any(sous_minimum):
        return [
            f"logo : {largeur:g} sur {hauteur:g} pixels, sous {config.MIN_LOGO_PX} de côté : "
            "il sera flou."
        ]
    return []


def _controler_png(contenu: bytes) -> list[str]:
    """Taille lue dans l'en-tête IHDR, sans décoder l'image."""
    if not contenu.startswith(SIGNATURE_PNG) or contenu[12:16] != b"IHDR" or len(contenu) < 24:
        raise ErreurProjet("Logo refusé : le fichier .png n'est pas une image PNG.")
    largeur, hauteur = struct.unpack(">II", contenu[16:24])
    return _petit(largeur, hauteur)


def _local(nom: str) -> str:
    """Nom local, sans espace de noms ni préfixe : `{…svg}script` donne `script`."""
    return nom.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()


def _url_externe(texte: str) -> bool:
    """Un `url(` qui n'est pas une référence interne `url(#id)`."""
    return RE_URL_EXTERNE.search(RE_URL_INTERNE.sub("", texte)) is not None


def _motif_attribut(nom: str, valeur: str) -> str | None:
    local = _local(nom)
    compacte = RE_ESPACES_CTRL.sub("", valeur).lower()
    if local.startswith("on"):
        return f"attribut {local}"
    if "javascript:" in compacte:
        return "adresse javascript:"
    if local == "href" and not valeur.strip().startswith("#"):
        return "lien vers une ressource externe"
    if _url_externe(valeur) or "@import" in compacte:
        return "url( ou @import (ressource chargée par le style)"
    return None


def _dimension(valeur: str | None) -> float | None:
    trouve = RE_DIMENSION.fullmatch(valeur or "")
    return float(trouve.group(1)) if trouve else None


def _controler_svg(contenu: bytes) -> list[str]:
    """Refuse un SVG actif ou qui charge une ressource externe ; avertit d'un petit logo."""
    try:
        texte = contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ErreurProjet("Logo refusé : le fichier .svg doit être en UTF-8.") from None
    # Avant toute lecture XML : une DTD ou une entité peut lire un fichier ou exploser en mémoire.
    if RE_SVG_INTERDIT.search(texte):
        raise ErreurProjet("Logo refusé : le SVG porte une déclaration <!DOCTYPE> ou <!ENTITY>.")
    try:
        racine = ET.fromstring(texte)
    except (ET.ParseError, ValueError):
        raise ErreurProjet("Logo refusé : le fichier .svg est illisible.") from None
    if _local(racine.tag) != "svg":
        raise ErreurProjet("Logo refusé : le fichier .svg n'a pas de racine <svg>.")
    for element in racine.iter():
        local = _local(element.tag)
        if local in ELEMENTS_INTERDITS:
            raise ErreurProjet(f"Logo refusé : le SVG contient un élément <{local}>.")
        feuille = element.text or ""
        if local == "style" and (_url_externe(feuille) or "@import" in feuille.lower()):
            raise ErreurProjet("Logo refusé : le SVG porte url( ou @import dans un élément style.")
        for nom, valeur in element.attrib.items():
            motif = _motif_attribut(nom, valeur)
            if motif:
                raise ErreurProjet(f"Logo refusé : le SVG contient un {motif}.")
    largeur, hauteur = _dimension(racine.get("width")), _dimension(racine.get("height"))
    return [] if largeur is None or hauteur is None else _petit(largeur, hauteur, svg=True)


def _controler_logo(nom: Any, dossier: Path) -> list[str]:
    if not isinstance(nom, str) or not nom:
        return []
    extension = _extension(nom)
    if extension not in {".svg", ".png"}:
        raise ErreurProjet("Logo refusé : seuls les formats .svg et .png sont acceptés.")
    chemin = sous(dossier.resolve(), nom)
    if not chemin.is_file():
        raise ErreurProjet(f"Logo refusé : fichier introuvable ({Path(nom).name}).")
    contenu = chemin.read_bytes()
    _verifier_taille(contenu, config.MAX_LOGO_KO, "du logo")
    return _controler_svg(contenu) if extension == ".svg" else _controler_png(contenu)


def controler(marque: Any, dossier: Path) -> list[str]:
    """Contrôle une marque et son logo (fichier sous `dossier`) : rend les avertissements, lève
    `ErreurProjet` sur un refus."""
    erreurs = _erreurs_schema(marque)
    if erreurs:
        raise ErreurProjet("Marque refusée :\n" + "\n".join(f"- {e}" for e in erreurs))
    couleurs = {
        role: c
        for role, c in ((r, _couleur(marque["colors"].get(r))) for r, _ in ROLES_COULEUR)
        if c
    }
    erreurs = _erreurs_contraste(couleurs)
    if erreurs:
        raise ErreurProjet("Marque refusée :\n" + "\n".join(f"- {e}" for e in erreurs))
    avertissements = _avertissements_sens(couleurs, marque.get("isDark") is True)
    logos = _dict(marque.get("logo"))
    for variante in ("light", "dark"):
        avertissements += _controler_logo(logos.get(variante), dossier)
    return avertissements


def _hex(r: float, g: float, b: float) -> str:
    return "#" + "".join(f"{round(min(max(c, 0.0), 1.0) * 255):02X}" for c in (r, g, b))


def _luminosite(couleur: str, delta: float) -> str:
    """La couleur, luminosité HLS décalée de `delta` (bornée), teinte et saturation gardées."""
    h, lum, s = colorsys.rgb_to_hls(*(int(couleur[i : i + 2], 16) / 255 for i in (1, 3, 5)))
    return _hex(*colorsys.hls_to_rgb(h, min(max(lum + delta, 0.0), 1.0), s))


def _lisible(couleur: str, fond: str) -> str:
    """La couleur, assombrie ou éclaircie (vers l'extrême le plus contrasté) jusqu'à 3:1 sur le
    fond. Le noir ou le blanc dépasse toujours 4,5:1 : la boucle s'arrête."""
    minimum = config.MIN_CONTRASTE_GRAPHIQUE
    sens = -0.01 if contraste("#000000", fond) >= contraste("#FFFFFF", fond) else 0.01
    for pas in range(101):
        candidate = _luminosite(couleur, sens * pas)
        if contraste(candidate, fond) >= minimum:
            return candidate
    return "#000000" if sens < 0 else "#FFFFFF"


def palette(marque: Any) -> list[str]:
    """Spec 88 : cinq couleurs de série, chacune rendue lisible à 3:1 sur le fond. La primaire,
    puis, dans l'ordre, l'accent et la palette de DESIGN.md : passe 1, une candidate entre si elle
    se distingue de toutes les séries retenues en vision normale et en daltonisme ; passe 2, en
    vision normale seulement ; passe 3 (filet), sans condition. Jamais de nuance de la primaire.
    Sans primaire valide : la palette neutre, inchangée."""
    couleurs = _dict(marque.get("colors")) if isinstance(marque, dict) else {}
    primaire = _couleur(couleurs.get("primary"))
    if primaire is None:
        return list(PALETTE_NEUTRE)
    sombre = isinstance(marque, dict) and marque.get("isDark") is True
    fond = _couleur(couleurs.get("background")) or (FOND_SOMBRE if sombre else FOND_CLAIR)
    accent = _couleur(couleurs.get("accent"))
    series = [_lisible(primaire, fond)]
    restantes = [_lisible(c, fond) for c in [*([accent] if accent else []), *PALETTE_NEUTRE]]

    def distincte(candidate: str, daltonisme: bool) -> bool:
        return all(
            ecart(candidate, s) >= config.MIN_ECART_SERIES
            and (
                not daltonisme
                or ecart_daltonisme(candidate, s) >= config.MIN_ECART_SERIES_DALTONISME
            )
            for s in series
        )

    for daltonisme in (True, False):
        gardees = []
        for candidate in restantes:
            if len(series) < NOMBRE_SERIES and distincte(candidate, daltonisme):
                series.append(candidate)
            else:
                gardees.append(candidate)
        restantes = gardees
    return series + restantes[: NOMBRE_SERIES - len(series)]


def _couleur_svg(valeur: str) -> str | None:
    """`#RRGGBB` d'une couleur SVG : hexadécimale, nommée (`white`) ou `rgb()` ; `None` sinon
    (`none`, `currentColor`, `url(#…)`)."""
    brute = valeur.replace("!important", "").strip()
    if len(brute) > MAX_COULEUR_SVG:
        return None
    if couleur := _couleur(brute):
        return couleur
    if nommee := COULEURS_NOMMEES.get(brute.lower()):
        return nommee
    trouve = RE_RGB.fullmatch(brute.lower())
    if not trouve:
        return None
    canaux = [float(c[:-1]) / 100 if c.endswith("%") else float(c) / 255 for c in trouve.groups()]
    return _hex(*canaux)


def _couleurs_du_svg(texte: str) -> list[str]:
    """Les couleurs des attributs `fill` et `stroke`, des déclarations `fill:` et `stroke:` des
    attributs `style` et des éléments `<style>`, dans l'ordre du document (`none`, `url(#…)`
    ignorés ; hexadécimales, nommées ou `rgb()`)."""
    trouvees: list[str] = []
    for element in ET.fromstring(texte).iter():
        if _local(element.tag) == "style" and element.text:
            valeurs = [m.group(1) for m in RE_FEUILLE_COULEUR.finditer(element.text)]
            trouvees += [c for c in map(_couleur_svg, valeurs) if c]
        for nom, valeur in element.attrib.items():
            local = _local(nom)
            if local in {"fill", "stroke"}:
                valeurs = [valeur]
            elif local == "style":
                valeurs = [m.group(1) for m in RE_STYLE_COULEUR.finditer(valeur)]
            else:
                continue
            trouvees += [c for c in map(_couleur_svg, valeurs) if c]
    return trouvees


def contraste_logo(contenu: bytes, extension: str, fond: str) -> float | None:
    """Spec 88 : contraste WCAG sur `fond` de la couleur la plus fréquente d'un logo SVG
    (égalité : la première du document ; aucune couleur : le noir, couleur par défaut du SVG).
    `None` pour un PNG, ou un SVG qui ne se lit pas : sa couleur est inconnue."""
    if extension.lower() != ".svg":
        return None
    try:
        texte = contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    # Avant toute lecture XML, comme `_controler_svg`.
    if RE_SVG_INTERDIT.search(texte):
        return None
    try:
        couleurs = _couleurs_du_svg(texte)
    except (ET.ParseError, ValueError):
        return None
    comptes = Counter(couleurs)  # ordre d'insertion : `max` garde la première à égalité
    dominante = max(comptes, key=comptes.__getitem__) if comptes else "#000000"
    return contraste(dominante, _couleur(fond) or FOND_CLAIR)


# --- Dépôt de la marque et du logo --------------------------------------------------------------


def _extension(nom_fichier: str) -> str:
    """Extension du dernier élément du chemin (séparateur `/` ou `\\`), en minuscules."""
    return Path(Path(str(nom_fichier).replace("\\", "/")).name).suffix.lower()


def _verifier_taille(contenu: bytes, limite_ko: int, quoi: str) -> None:
    if not contenu:
        raise ErreurProjet(f"Le fichier {quoi} est vide.")
    if len(contenu) > limite_ko * 1024:
        raise ErreurProjet(f"Fichier {quoi} trop gros : {limite_ko} Ko au plus.")


def _logo_existant(dossier_marque: Path) -> str | None:
    return next((nom for nom in LOGOS if (dossier_marque / nom).is_file()), None)


def _installer(
    dossier_marque: Path, marque: dict, fichiers: dict[str, bytes], supprimer: set[str]
) -> None:
    """Copie les fichiers validés dans `marque/` (`marque.json` en dernier), retire les périmés."""
    for nom, contenu in fichiers.items():
        ecrire(sous(dossier_marque, nom), contenu)
    for nom in supprimer - set(fichiers):
        sous(dossier_marque, nom).unlink(missing_ok=True)
    ecrire_json(sous(dossier_marque, "marque.json"), marque)


def definir_marque(racine: Path, id_projet: str, nom_fichier: str, contenu: bytes) -> dict:
    """Valide puis enregistre la marque (`.md` : fichier design ; `.json` : `marque.json`)."""
    dossier = projet_existant(racine, id_projet)
    extension = _extension(nom_fichier)
    if extension not in {".md", ".json"}:
        raise ErreurProjet("Format non pris en charge : dépose un fichier .md ou .json.")
    _verifier_taille(contenu, config.MAX_MARQUE_KO, "de marque")
    try:
        texte = contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ErreurProjet("Fichier de marque illisible : UTF-8 attendu.") from None
    if extension == ".md":
        marque = convertir_design(texte)
    else:
        try:
            lu = json.loads(texte)
        except ValueError:
            raise ErreurProjet("Fichier marque.json illisible : JSON invalide.") from None
        if not isinstance(lu, dict):
            raise ErreurProjet("Fichier marque.json invalide : un objet JSON est attendu.")
        # Le logo ne se déclare que par `definir_logo` (R7) : un chemin déposé pourrait viser
        # n'importe quel fichier du poste.
        marque = {cle: valeur for cle, valeur in lu.items() if cle != "logo"}

    dossier_marque = sous(dossier, "marque")
    fichiers = {f"source{extension}": contenu}
    logo = _logo_existant(dossier_marque)
    if logo:
        # Le logo déjà déposé reste : il est référencé par la nouvelle marque.
        marque = {**marque, "logo": {**_dict(marque.get("logo")), "light": logo}}
        fichiers[logo] = (dossier_marque / logo).read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        travail = Path(tmp)
        for nom, octets in fichiers.items():
            (travail / nom).write_bytes(octets)
        ecrire_json(travail / "marque.json", marque)
        avertissements = _controler(marque, travail, racine)
    # Le logo, inchangé, n'est pas réécrit.
    nouveaux = {nom: octets for nom, octets in fichiers.items() if nom != logo}
    _installer(dossier_marque, marque, nouveaux, {"source.md", "source.json"})
    return {"marque": marque, "avertissements": avertissements}


def _dict(valeur: Any) -> dict:
    return valeur if isinstance(valeur, dict) else {}


def definir_logo(racine: Path, id_projet: str, nom_fichier: str, contenu: bytes) -> dict:
    """Valide puis enregistre le logo (`.svg` ou `.png`) et le déclare dans la marque."""
    dossier = projet_existant(racine, id_projet)
    extension = _extension(nom_fichier)
    if extension not in {".svg", ".png"}:
        raise ErreurProjet("Format non pris en charge : dépose un logo .svg ou .png.")
    _verifier_taille(contenu, config.MAX_LOGO_KO, "du logo")
    marque_actuelle = lire_marque(dossier)
    if marque_actuelle is None:
        raise ErreurProjet("Aucune marque dans ce projet : dépose d'abord la marque.")

    nom = f"logo{extension}"
    marque = {**marque_actuelle, "logo": {**_dict(marque_actuelle.get("logo")), "light": nom}}
    with tempfile.TemporaryDirectory() as tmp:
        travail = Path(tmp)
        (travail / nom).write_bytes(contenu)
        ecrire_json(travail / "marque.json", marque)
        avertissements = _controler(marque, travail, racine)
    dossier_marque = sous(dossier, "marque")
    _installer(dossier_marque, marque, {nom: contenu}, set(LOGOS))
    return {"marque": marque, "avertissements": avertissements}
