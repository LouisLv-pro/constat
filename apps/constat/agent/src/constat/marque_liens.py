"""Marque à partir de liens (spec 19) : lecture gardée d'adresses, extraction, rôles, composition.

Sans modèle. Le contenu lu n'entre dans aucun prompt, et aucun outil du modèle ne lit d'adresse :
seules les actions du graphe `projet` appellent ce module.

Garde SSRF : toute adresse, redirections comprises, passe par `adresse_permise` avant d'être
demandée. La résolution (`resoudre`) et le transport HTTP (`transport`) sont injectables : les
tests n'ouvrent aucune connexion. Limite assumée : la résolution est vérifiée avant la
connexion, pas pendant (un DNS qui change de réponse entre les deux n'est pas paré).
"""

import base64
import binascii
import colorsys
import ipaddress
import re
import socket
import threading
import time
from collections.abc import Callable, Iterable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

# Bibliothèque standard, sans defusedxml : `svg_inerte` refuse tout DOCTYPE (donc toute
# entité) sur le texte brut avant d'appeler l'analyseur.
from xml.etree import ElementTree as ET

import httpx
import yaml

from constat import config, marque
from constat.projets import ErreurProjet, projet_existant

Resolveur = Callable[[str], Iterable[str]]

IPV6_PORTEUSES = (ipaddress.IPv6Network("64:ff9b::/96"), ipaddress.IPv6Network("::/96"))
MAX_REDIRECTIONS = 3
REDIRECTIONS = frozenset({301, 302, 303, 307, 308})
TYPES_ACCEPTES = frozenset({"text/html", "text/css", "image/svg+xml", "image/png"})
USER_AGENT = "Mozilla/5.0 (compatible)"
MAX_COULEURS = 40
MAX_POLICES = 10
MAX_NOM = 60
SEUIL_CONTRASTE = 4.5
SEUIL_SATURATION = 0.3
FOND_DEFAUT = "#FFFFFF"

# Noms génériques ou mots-clés CSS : jamais une police de marque.
GENERIQUES = frozenset(
    {
        "serif",
        "sans-serif",
        "monospace",
        "cursive",
        "fantasy",
        "system-ui",
        "ui-serif",
        "ui-sans-serif",
        "ui-monospace",
        "ui-rounded",
        "math",
        "emoji",
        "fangsong",
        "inherit",
        "initial",
        "unset",
        "revert",
        "revert-layer",
        "-apple-system",
        "blinkmacsystemfont",
        "normal",
        "bold",
        "bolder",
        "lighter",
        "italic",
        "oblique",
        "none",
        "auto",
        # Mots-clés CSS qu'une variable `--heading-…` ou `--display` peut porter.
        "uppercase",
        "lowercase",
        "capitalize",
        "flex",
        "block",
        "inline",
        "inline-block",
        "grid",
        "contents",
        "transparent",
        "currentcolor",
    }
)
# Une variable sans couleur est une police si un de ses mots est l'un de ceux-ci.
MOTS_POLICE = frozenset({"font", "fonts", "family", "typeface"})

MOTS_PRIMAIRE = frozenset({"primary", "brand", "main"})
MOTS_FOND = frozenset({"background", "bg", "canvas", "surface"})
MOTS_TEXTE = frozenset({"text", "foreground", "fg", "ink"})
MOTS_ACCENT = frozenset({"accent", "secondary", "link"})
MOTS_TITRES = frozenset({"heading", "display", "title"})
MOTS_CORPS = frozenset({"body", "sans", "base"})
# Variable sans couleur lue comme police candidate (si sa valeur est un nom de police).
MOTS_VARIABLE_POLICE = MOTS_POLICE | MOTS_TITRES | MOTS_CORPS
SELECTEURS_TITRES = frozenset({"h1", "h2", "h3"})
SELECTEURS_CORPS = frozenset({"body", "html", ":root"})

TYPES_FICHIER = {".css": "text/css", ".html": "text/html", ".htm": "text/html"}

# Plafonds des candidats (texte distant, repris par l'assistant de la spec 20).
RE_NOM_VARIABLE = re.compile(r"--[\w-]{1,60}")
MAX_VARIABLES = 100
MAX_SELECTEUR = 100
MAX_SELECTEURS_PAR_POLICE = 20
MAX_VARIABLES_PAR_COULEUR = 10
MAX_ADRESSES_CANDIDATES = 20
MAX_ADRESSE = 2000
RE_HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-zA-Z_-])")
RE_RGB = re.compile(
    r"rgba?\(\s*([\d.]+%?)[\s,]+([\d.]+%?)[\s,]+([\d.]+%?)(?:[\s,/]+[\d.]+%?)?\s*\)",
    re.IGNORECASE,
)
RE_HSL = re.compile(
    r"hsla?\(\s*([\d.]+)(?:deg)?[\s,]+([\d.]+)%[\s,]+([\d.]+)%(?:[\s,/]+[\d.]+%?)?\s*\)",
    re.IGNORECASE,
)
RE_COULEUR = re.compile(f"{RE_HEX.pattern}|{RE_RGB.pattern}|{RE_HSL.pattern}", re.IGNORECASE)
RE_ELEMENT_POLICE = re.compile(r"""\s*("[^"]*"|'[^']*'|[^,]+)""")
RE_VAR = re.compile(r"var\(\s*(--[\w-]+)")
RE_IMPORTANT = re.compile(r"!\s*important", re.IGNORECASE)


# --- Garde d'adresse ----------------------------------------------------------------------------


def resoudre_dns(hote: str) -> list[str]:
    """Résolveur du serveur : toutes les adresses IP de `hote`."""
    return [str(info[4][0]) for info in socket.getaddrinfo(hote, None, type=socket.SOCK_STREAM)]


def _ip_globale(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Liste d'autorisation : `is_global`. Une IPv6 qui porte une IPv4 (projection `::ffff:`,
    NAT64 `64:ff9b::/96`, compatible IPv4 `::/96`) est jugée sur cette IPv4."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif any(ip in reseau for reseau in IPV6_PORTEUSES):
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


def _raison_refus(adresse: str, resoudre: Resolveur) -> str | None:
    """Pourquoi `adresse` est refusée, ou `None` si elle peut être lue. Ne lève jamais.

    L'adresse est analysée par httpx, celui-là même qui la demandera : l'hôte jugé est celui
    auquel la connexion partira."""
    try:
        url = httpx.URL(adresse)
    except (httpx.InvalidURL, ValueError, TypeError):
        return "adresse illisible"
    if url.scheme not in {"http", "https"}:
        return "seules les adresses http et https sont lues"
    if url.userinfo:
        return "une adresse avec identifiants n'est pas lue"
    if url.port is not None and not 0 < url.port < 65536:
        return "port invalide"
    # Forme ASCII (punycode) : celle que httpx enverra, pas la forme Unicode de `url.host`.
    try:
        hote = url.raw_host.decode("ascii").lower().rstrip(".")
    except UnicodeDecodeError:
        return "adresse illisible"
    if not hote:
        return "adresse sans hôte"
    try:
        litterale = ipaddress.ip_address(hote)
    except ValueError:
        litterale = None
    if litterale is not None:
        return None if _ip_globale(litterale) else "hôte local ou privé"
    if hote == "localhost" or hote.endswith(".localhost") or "." not in hote:
        return "hôte local ou sans domaine"
    try:
        ips = [ipaddress.ip_address(str(ip).split("%", 1)[0]) for ip in resoudre(hote)]
    except (OSError, ValueError, UnicodeError):
        return "hôte introuvable"
    if not ips:
        return "hôte introuvable"
    if not all(_ip_globale(ip) for ip in ips):
        return "hôte local ou privé"
    return None


def adresse_permise(adresse: str, resoudre: Resolveur = resoudre_dns) -> bool:
    """Vrai si `adresse` est en http(s), sans identifiants, et que toutes les IP de son hôte
    sont globales (`ipaddress.is_global`)."""
    return _raison_refus(adresse, resoudre) is None


# --- Téléchargement -----------------------------------------------------------------------------


def _type(reponse: httpx.Response) -> str:
    return reponse.headers.get("content-type", "").split(";", 1)[0].strip().lower()


def _erreur_delai(delai: float) -> ErreurProjet:
    return ErreurProjet(f"Délai dépassé : {delai} s au plus.")


def _restant(echeance: float, delai: float) -> float:
    """Temps restant avant `echeance` ; « Délai dépassé » s'il n'en reste plus."""
    restant = echeance - time.monotonic()
    if restant <= 0:
        raise _erreur_delai(delai)
    return restant


def _lire_borne(reponse: httpx.Response, echeance: float, delai: float) -> bytes:
    """Corps lu par blocs bruts (jamais décompressé), refusé dès qu'il dépasse `MAX_LIEN_KO`
    ou l'échéance du délai total."""
    plafond = config.MAX_LIEN_KO * 1024
    annonce = reponse.headers.get("content-length", "")
    if annonce.isdigit() and int(annonce) > plafond:
        raise ErreurProjet(f"Réponse trop grosse : {config.MAX_LIEN_KO} Ko au plus.")
    morceaux: list[bytes] = []
    taille = 0
    # Une réponse déjà en mémoire (transport injecté qui fournit des octets) n'a plus de flot :
    # son contenu est rendu tel quel, l'encodage ayant été contrôlé avant.
    flot = [reponse.content] if reponse.is_stream_consumed else reponse.iter_raw()
    for morceau in flot:
        taille += len(morceau)
        if taille > plafond:
            raise ErreurProjet(f"Réponse trop grosse : {config.MAX_LIEN_KO} Ko au plus.")
        _restant(echeance, delai)
        morceaux.append(morceau)
    return b"".join(morceaux)


def _demander(
    url: str, transport: httpx.BaseTransport | None, echeance: float, delai: float
) -> tuple[str | None, dict]:
    """Une requête, sans redirection suivie : `(adresse de redirection, None)` ou le contenu.

    Un client neuf par requête : aucun cookie posé par une réponse n'est renvoyé. `trust_env`
    à faux : ni proxy d'environnement, ni identifiants `.netrc`. `Accept-Encoding: identity` :
    aucun corps compressé n'est demandé, ni décodé s'il arrive quand même."""
    with (
        httpx.Client(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(_restant(echeance, delai)),
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,text/css,image/*",
                "Accept-Encoding": "identity",
            },
        ) as client,
        client.stream("GET", url) as reponse,
    ):
        if reponse.status_code in REDIRECTIONS:
            cible = reponse.headers.get("location")
            if not cible:
                raise ErreurProjet("Redirection sans adresse.")
            return urljoin(url, cible.strip()), {}
        if not 200 <= reponse.status_code < 300:
            raise ErreurProjet(f"Réponse HTTP {reponse.status_code}.")
        type_ = _type(reponse)
        if type_ not in TYPES_ACCEPTES:
            raise ErreurProjet(
                f"Type de contenu non accepté : {type_ or 'inconnu'} "
                "(text/html, text/css, image/svg+xml ou image/png)."
            )
        encodage = reponse.headers.get("content-encoding", "").strip().lower()
        if encodage not in {"", "identity"}:
            raise ErreurProjet(
                "Réponse compressée refusée : le contenu doit arriver sans compression."
            )
        corps = _lire_borne(reponse, echeance, delai)
        return None, {"adresse": url, "type": type_, "contenu": corps}


def telecharger(
    adresse: str,
    *,
    resoudre: Resolveur | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    """Lit une adresse sous garde : `{adresse, type, contenu}` (adresse finale, type sans
    paramètre, octets). Lève `ErreurProjet` avec la raison du refus ou de l'échec.

    `DELAI_LIEN_S` borne toute la lecture (résolution, redirections, en-têtes, corps) : le
    travail tourne dans un thread et l'appelant l'attend au plus jusqu'à l'échéance. Un thread
    abandonné (serveur ou résolveur bloqué) finit seul ; son résultat est ignoré, et il n'écrit
    rien : seul l'appelant écrit, après le retour de cette fonction."""
    if not config.LIENS_ACTIFS:
        raise ErreurProjet("Lecture d'adresses coupée (CONSTAT_LIENS_ACTIFS=0).")
    resoudre = resoudre or resoudre_dns
    delai = config.DELAI_LIEN_S
    echeance = time.monotonic() + delai
    issue: dict[str, Any] = {}
    fini = threading.Event()

    def travail() -> None:
        try:
            issue["lu"] = _telecharger(adresse, resoudre, transport, echeance, delai)
        except BaseException as erreur:  # rendue à l'appelant, qui la relève
            issue["erreur"] = erreur
        finally:
            fini.set()

    threading.Thread(target=travail, name="constat-lien", daemon=True).start()
    if not fini.wait(max(0.0, echeance - time.monotonic())):
        raise _erreur_delai(delai)
    if "erreur" in issue:
        raise issue["erreur"]
    return issue["lu"]


def _telecharger(
    adresse: str,
    resoudre: Resolveur,
    transport: httpx.BaseTransport | None,
    echeance: float,
    delai: float,
) -> dict:
    """Corps de `telecharger`, exécuté dans le thread de lecture."""
    url = adresse
    for saut in range(MAX_REDIRECTIONS + 1):
        _restant(echeance, delai)
        raison = _raison_refus(url, resoudre)
        _restant(echeance, delai)
        if raison:
            quoi = "Adresse refusée" if saut == 0 else "Redirection refusée"
            raise ErreurProjet(f"{quoi} : {raison}.")
        try:
            suivante, lu = _demander(url, transport, echeance, delai)
        except (
            httpx.HTTPError,
            httpx.InvalidURL,
            httpx.StreamError,
            OSError,
            ValueError,
        ) as erreur:
            raise ErreurProjet(f"Lecture impossible : {type(erreur).__name__}.") from None
        if suivante is None:
            return lu
        if saut == MAX_REDIRECTIONS:
            raise ErreurProjet(f"Trop de redirections : {MAX_REDIRECTIONS} au plus.")
        url = suivante
    raise AssertionError("inatteignable")


# --- Couleurs -----------------------------------------------------------------------------------


def _canal(valeur: str) -> int:
    nombre = float(valeur.rstrip("%"))
    if valeur.endswith("%"):
        nombre = nombre * 255 / 100
    return max(0, min(255, round(nombre)))


def _hex(r: float, g: float, b: float) -> str:
    return "#" + "".join(f"{max(0, min(255, round(c))):02X}" for c in (r, g, b))


def _depuis_correspondance(trouve: re.Match[str]) -> str | None:
    """Couleur `#RRGGBB` d'une correspondance de `RE_COULEUR`."""
    groupes = trouve.groups()
    try:
        if groupes[0]:
            return marque._couleur("#" + groupes[0])
        if groupes[1]:
            return _hex(*(_canal(v) for v in groupes[1:4]))
        h, s, lum = (float(v) for v in groupes[4:7])
        r, g, b = colorsys.hls_to_rgb((h % 360) / 360, min(lum, 100) / 100, min(s, 100) / 100)
        return _hex(r * 255, g * 255, b * 255)
    except ValueError:
        return None


def _couleurs_dans(valeur: str) -> list[str]:
    return [c for t in RE_COULEUR.finditer(valeur) if (c := _depuis_correspondance(t))]


def _lire_couleur(valeur: Any) -> str | None:
    """`#RRGGBB` si `valeur` est exactement une couleur (`#RGB`, `#RRGGBB`, `rgb()`, `hsl()`)."""
    if not isinstance(valeur, str):
        return None
    trouve = RE_COULEUR.fullmatch(valeur.strip())
    return _depuis_correspondance(trouve) if trouve else None


def _luminance(couleur: str) -> float:
    return marque._luminance(couleur)


def _rapport(texte: str, fond: str) -> float:
    clair, sombre = sorted((_luminance(texte), _luminance(fond)), reverse=True)
    return (clair + 0.05) / (sombre + 0.05)


def contraste(texte: str, fond: str) -> float:
    """Rapport de contraste WCAG entre deux `#RRGGBB`, arrondi à deux décimales (affichage ;
    les seuils se comparent à `_rapport`, non arrondi)."""
    return round(_rapport(texte, fond), 2)


def _saturation(couleur: str) -> float:
    r, g, b = (int(couleur[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)[2]


# --- Polices ------------------------------------------------------------------------------------


def nom_de_police_valide(nom: Any) -> bool:
    """La règle de `marque.nom_de_police_valide`."""
    return marque.nom_de_police_valide(nom)


def _premiere_police(valeur: str, variables: dict[str, str]) -> str | None:
    """Premier nom non générique d'une liste `font-family` ; `var(--x)` est remplacé par la
    valeur de la variable."""
    valeur = RE_IMPORTANT.sub("", valeur)
    for element in RE_ELEMENT_POLICE.findall(valeur):
        nom = element.strip()
        var = RE_VAR.match(nom)
        if var:
            brut = variables.get(var.group(1))
            trouve = _premiere_police(brut, {}) if brut else None
            if trouve:
                return trouve
            continue
        nom = nom.strip("\"'").strip()
        if nom.lower() in GENERIQUES:
            continue
        # Une lettre en tête : écarte `16px`, `700` d'une variable `--font-size`.
        return nom if nom_de_police_valide(nom) and nom[0].isalpha() else None
    return None


# --- Extraction ---------------------------------------------------------------------------------


def _mots(nom_variable: str) -> set[str]:
    return {m for m in re.split(r"[-_]+", nom_variable.lower()) if m}


class _LecteurHtml(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.titre: str | None = None
        self.theme_color: str | None = None
        self.logos: list[str] = []
        self.feuilles: list[str] = []
        self.styles: list[str] = []
        self._dans: str | None = None
        self._texte: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {cle.lower(): (valeur or "") for cle, valeur in attrs}
        if tag == "title" and self.titre is None:
            self._dans, self._texte = "title", []
        elif tag == "style":
            self._dans, self._texte = "style", []
        elif tag == "meta":
            nom = (a.get("name") or a.get("property") or "").lower()
            if nom == "theme-color" and self.theme_color is None:
                self.theme_color = _lire_couleur(a.get("content"))
            elif nom == "og:image" and a.get("content"):
                self.logos.append(a["content"])
        elif tag == "link" and a.get("href"):
            rel = a.get("rel", "").lower().split()
            if "icon" in rel:
                self.logos.append(a["href"])
            if "stylesheet" in rel:
                self.feuilles.append(a["href"])
        elif (
            tag == "img"
            and a.get("src")
            and "logo" in " ".join(a.get(k, "") for k in ("src", "alt", "class", "id")).lower()
        ):
            self.logos.append(a["src"])
        if a.get("style"):
            self.styles.append(f"[style]{{{a['style']}}}")

    def handle_data(self, data: str) -> None:
        if self._dans:
            self._texte.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != self._dans:
            return
        texte = "".join(self._texte)
        if tag == "title":
            self.titre = texte
        else:
            self.styles.append(texte)
        self._dans = None


def _blocs(css: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Règles `(sélecteur, [(propriété, valeur)])` ; les blocs imbriqués (`@media`) sont lus
    par leur règle la plus intérieure."""
    # Découpes linéaires plutôt qu'expressions régulières : sur un CSS hostile de 2 Mo, une
    # regex de blocs ou de commentaires devient quadratique.
    tete, *suites = css.split("/*")
    css = tete + "".join(suite.partition("*/")[2] for suite in suites)
    blocs = []
    for morceau in css.split("}")[:-1]:
        avant, accolade, corps = morceau.rpartition("{")
        if not accolade:
            continue
        declarations = []
        for ligne in corps.split(";"):
            propriete, deux_points, valeur = ligne.partition(":")
            if deux_points and propriete.strip():
                declarations.append((propriete.strip(), valeur.strip()))
        blocs.append((avant.rpartition("{")[2].strip(), declarations))
    return blocs


def _absolue(lien: str, base: str) -> str:
    """Adresse relative résolue sur la page lue ; gardée telle quelle pour un fichier déposé."""
    lien = lien.strip()
    if base.lower().startswith(("http://", "https://")):
        return urljoin(base, lien)
    return lien


def _unique(elements: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(e for e in elements if e and len(e) <= MAX_ADRESSE))


def _variables_rendues(variables: dict[str, str]) -> dict[str, str]:
    """Les `MAX_VARIABLES` variables rendues. Gardées en priorité : celle que retient chaque
    règle de couleur (la même que `proposer_roles` choisirait sur toutes), puis les autres qui
    répondent à une règle, puis le reste. La proposition faite sur la réponse est donc celle
    faite sur toutes les variables lues."""
    fond_ou_texte = MOTS_FOND | MOTS_TEXTE
    regles = (
        (MOTS_PRIMAIRE, fond_ou_texte),
        (MOTS_FOND, frozenset()),
        (MOTS_TEXTE, frozenset()),
        (MOTS_ACCENT, fond_ou_texte),
    )
    retenues = [
        nom for mots, exclus in regles if (nom := _nom_de_variable(variables, mots, exclus))
    ]
    toutes_regles = MOTS_PRIMAIRE | MOTS_FOND | MOTS_TEXTE | MOTS_ACCENT
    regle = [n for n in variables if _mots(n) & toutes_regles]
    gardees = set(list(dict.fromkeys([*retenues, *regle, *variables]))[:MAX_VARIABLES])
    # Rendues dans l'ordre du texte (celles d'une règle d'abord) : la première variable qui
    # répond à une règle reste la même que sur toutes les variables.
    de_regle = set(regle)
    reste = [n for n in variables if n not in de_regle]
    return {nom: variables[nom] for nom in [*regle, *reste] if nom in gardees}


def extraire(contenus: list[dict]) -> dict:
    """Candidats d'une marque tirés de pages HTML et de feuilles CSS déjà lues.

    `contenus` : `{adresse, type, contenu: bytes}`. Fonction pure, sans réseau."""
    css: list[str] = []
    nom: str | None = None
    theme_color: str | None = None
    logos: list[str] = []
    feuilles: list[str] = []
    for entree in contenus:
        texte = bytes(entree.get("contenu") or b"").decode("utf-8", errors="replace")
        base = str(entree.get("adresse") or "")
        if entree.get("type") == "text/css":
            css.append(texte)
        elif entree.get("type") == "text/html":
            lecteur = _LecteurHtml()
            lecteur.feed(texte)
            lecteur.close()
            css.extend(lecteur.styles)
            if nom is None and lecteur.titre is not None:
                nom = " ".join(lecteur.titre.split())[:MAX_NOM] or None
            theme_color = theme_color or lecteur.theme_color
            logos.extend(_absolue(lien, base) for lien in lecteur.logos)
            feuilles.extend(_absolue(lien, base) for lien in lecteur.feuilles)

    blocs = [bloc for texte in css for bloc in _blocs(texte)]
    bruts = {p: v for _, decl in blocs for p, v in decl if p.startswith("--")}
    variables: dict[str, str] = {}
    couleurs: dict[str, dict] = {}
    polices: dict[str, dict] = {}

    def compter_couleur(valeur: str, variable: str | None = None) -> None:
        entree = couleurs.setdefault(valeur, {"valeur": valeur, "apparitions": 0, "variables": []})
        entree["apparitions"] += 1
        noms = entree["variables"]
        if variable and variable not in noms and len(noms) < MAX_VARIABLES_PAR_COULEUR:
            noms.append(variable)

    def noter_police(police: str | None, selecteurs: Iterable[str]) -> None:
        if not police:
            return
        entree = polices.setdefault(police, {"nom": police, "selecteurs": [], "_n": 0})
        entree["_n"] += 1
        for s in selecteurs:
            if len(entree["selecteurs"]) >= MAX_SELECTEURS_PAR_POLICE:
                break
            if s not in entree["selecteurs"]:
                entree["selecteurs"].append(s)

    for selecteur, declarations in blocs:
        pieces = [p.strip()[:MAX_SELECTEUR] for p in selecteur.split(",") if p.strip()]
        for propriete, valeur in declarations:
            if propriete.startswith("--"):
                if not RE_NOM_VARIABLE.fullmatch(propriete):
                    continue
                couleur = _lire_couleur(RE_IMPORTANT.sub("", valeur))
                if couleur:
                    variables[propriete] = couleur
                    compter_couleur(couleur, propriete)
                elif _mots(propriete) & MOTS_VARIABLE_POLICE:
                    noter_police(_premiere_police(valeur, bruts), [propriete])
            elif propriete.lower() == "font-family":
                origine = ["@font-face"] if selecteur.lower().startswith("@font-face") else pieces
                noter_police(_premiere_police(valeur, bruts), origine)
            else:
                for couleur in _couleurs_dans(valeur):
                    compter_couleur(couleur)

    rangees = sorted(couleurs.values(), key=lambda c: -c["apparitions"])[:MAX_COULEURS]
    lues = {str(e.get("adresse") or "") for e in contenus}
    return {
        "variables": _variables_rendues(variables),
        "couleurs": rangees,
        "polices": [
            {"nom": p["nom"], "selecteurs": p["selecteurs"]}
            for p in sorted(polices.values(), key=lambda p: -p["_n"])[:MAX_POLICES]
        ],
        "theme_color": theme_color,
        "logos": _unique(logos)[:MAX_ADRESSES_CANDIDATES],
        "liens_non_lus": [f for f in _unique(feuilles) if f not in lues][:MAX_ADRESSES_CANDIDATES],
        "nom": nom,
    }


# --- Proposition par règles ---------------------------------------------------------------------


def _nom_de_variable(
    variables: dict[str, str], mots: frozenset[str], exclus: frozenset[str]
) -> str | None:
    """Première variable dont un mot est dans `mots` et aucun dans `exclus`."""
    for nom in variables:
        noms = _mots(nom)
        if noms & mots and not noms & exclus:
            return nom
    return None


def _variable(
    variables: dict[str, str], mots: frozenset[str], exclus: frozenset[str]
) -> str | None:
    nom = _nom_de_variable(variables, mots, exclus)
    return variables[nom] if nom else None


def _vise(selecteur: str, elements: frozenset[str]) -> bool:
    """Vrai si le dernier élément composé de `selecteur` commence par un de `elements` :
    `h1`, `h1.titre`, `.article h1` visent `h1` ; `.h1`, `h10`, `h1 span` non."""
    dernier = re.split(r"[\s>+~]+", selecteur.strip().lower())[-1]
    for element in elements:
        if dernier.startswith(element):
            suite = dernier[len(element) : len(element) + 1]
            if not suite or not (suite.isalnum() or suite in "-_"):
                return True
    return False


def _police_par_selecteur(polices: list[dict], selecteurs: frozenset[str]) -> str | None:
    for police in polices:
        if any(_vise(s, selecteurs) for s in police["selecteurs"] if not s.startswith("--")):
            return police["nom"]
    return None


def _police_par_variable(polices: list[dict], mots: frozenset[str]) -> str | None:
    for police in polices:
        if any(s.startswith("--") and _mots(s) & mots for s in police["selecteurs"]):
            return police["nom"]
    return None


def proposer_roles(candidats: dict) -> dict:
    """Un rôle par règle du tableau de la spec 19, première règle qui donne une valeur.

    Rend `primaire`, `fond`, `texte`, `accent`, `titres`, `corps` (`None` : à choisir),
    `contraste` (texte sur fond) et `avertissement` (contraste sous 4,5)."""
    variables: dict[str, str] = candidats.get("variables") or {}
    couleurs = [c["valeur"] for c in candidats.get("couleurs") or []]
    polices: list[dict] = candidats.get("polices") or []
    fond_ou_texte = MOTS_FOND | MOTS_TEXTE

    primaire = (
        _lire_couleur(candidats.get("theme_color"))
        or _variable(variables, MOTS_PRIMAIRE, fond_ou_texte)
        or next((c for c in couleurs if _saturation(c) >= SEUIL_SATURATION), None)
    )
    fond = _variable(variables, MOTS_FOND, frozenset()) or FOND_DEFAUT
    lisibles = [c for c in couleurs if _rapport(c, fond) >= SEUIL_CONTRASTE]
    texte = _variable(variables, MOTS_TEXTE, frozenset()) or (
        min(lisibles, key=_luminance) if lisibles else None
    )
    accent = _variable(variables, MOTS_ACCENT, fond_ou_texte)
    corps = (
        _police_par_selecteur(polices, SELECTEURS_CORPS)
        or _police_par_variable(polices, MOTS_CORPS)
        or (polices[0]["nom"] if polices else None)
    )
    titres = (
        _police_par_selecteur(polices, SELECTEURS_TITRES)
        or _police_par_variable(polices, MOTS_TITRES)
        or corps
    )
    rapport = contraste(texte, fond) if texte else None
    avertissement = None
    if texte and _rapport(texte, fond) < SEUIL_CONTRASTE:
        avertissement = (
            f"Contraste du texte sur le fond insuffisant : {rapport:.2f}".replace(".", ",")
            + " (4,5 au moins pour un texte lisible)."
        )
    return {
        "primaire": primaire,
        "fond": fond,
        "texte": texte,
        "accent": accent,
        "titres": titres,
        "corps": corps,
        "contraste": rapport,
        "avertissement": avertissement,
    }


# --- Composition --------------------------------------------------------------------------------

ROLES_COULEUR = ("primaire", "fond", "texte", "accent")
ROLES_POLICE = ("titres", "corps")
ROLES_FACULTATIFS = frozenset({"accent"})


def _roles_valides(roles: Any) -> dict[str, str]:
    """Rôles relus : couleurs en `#RRGGBB`, polices en noms simples. Lève `ErreurProjet`."""
    if not isinstance(roles, dict):
        raise ErreurProjet("Rôles de la marque invalides : un objet est attendu.")
    lus: dict[str, str] = {}
    for role in (*ROLES_COULEUR, *ROLES_POLICE):
        valeur = roles.get(role)
        if valeur is None or (isinstance(valeur, str) and not valeur.strip()):
            if role in ROLES_FACULTATIFS:
                continue
            raise ErreurProjet(f"Rôle {role} manquant : choisis une valeur avant d'enregistrer.")
        if role in ROLES_COULEUR:
            couleur = marque._couleur(valeur)
            if couleur is None:
                raise ErreurProjet(
                    f"Couleur du rôle {role} illisible : #RGB ou #RRGGBB attendu, reçu {valeur!r}."
                )
            lus[role] = couleur
        else:
            if not nom_de_police_valide(valeur):
                raise ErreurProjet(
                    f"Police du rôle {role} refusée : lettres, chiffres, espaces, _ . et - "
                    f"seulement, {marque.MAX_POLICE} caractères au plus."
                )
            lus[role] = valeur
    return lus


def ecrire_design(roles: dict, nom: str, adresses: list[str]) -> str:
    """`DESIGN.md` minimal : en-tête YAML que `convertir_design` relit, corps : les adresses
    d'origine. Le nom est réduit à une ligne : il ne peut pas ajouter de clé à l'en-tête."""
    nom = " ".join(str(nom or "").split())[:MAX_NOM] or "Marque"
    couleurs = {
        "primary": roles["primaire"],
        "ink": roles["texte"],
        "canvas": roles["fond"],
    }
    if roles.get("accent"):
        couleurs["accent"] = roles["accent"]
    entete = {
        "name": nom,
        "colors": couleurs,
        "typography": {
            "headline": {"fontFamily": roles["titres"]},
            "body": {"fontFamily": roles["corps"]},
        },
    }
    yaml_entete = yaml.safe_dump(entete, allow_unicode=True, sort_keys=False)
    lignes = [" ".join(str(a).split()) for a in adresses if isinstance(a, str) and a.strip()]
    corps = "\n".join(f"- {a}" for a in lignes) or "- (fichiers déposés)"
    return f"---\n{yaml_entete}---\n\n# {nom}\n\nMarque composée à partir de :\n\n{corps}\n"


def composer_marque(
    racine: Path, id_projet: str, roles: Any, nom: Any, adresses: Any = None
) -> dict:
    """Relit les rôles, écrit le `DESIGN.md` et le passe à `definir_marque` (`marque.controler`)."""
    lus = _roles_valides(roles)
    if adresses is None:
        adresses = []
    if not isinstance(adresses, list):
        raise ErreurProjet("Adresses d'origine invalides : une liste est attendue.")
    texte = ecrire_design(lus, nom if isinstance(nom, str) else "", adresses)
    return marque.definir_marque(racine, id_projet, "DESIGN.md", texte.encode("utf-8"))


# --- Actions du graphe `projet` -----------------------------------------------------------------


def _lire_fichier(fichier: Any) -> dict:
    """Fichier déposé `{nom_fichier, contenu_b64}` vers un contenu d'`extraire`."""
    if not isinstance(fichier, dict) or not isinstance(fichier.get("nom_fichier"), str):
        raise ErreurProjet("Fichier déposé invalide.")
    nom = fichier["nom_fichier"]
    type_ = TYPES_FICHIER.get(marque._extension(nom))
    if type_ is None:
        raise ErreurProjet("Format non pris en charge : .css ou .html attendu.")
    valeur = fichier.get("contenu_b64")
    if not isinstance(valeur, str) or len(valeur) > (config.MAX_LIEN_KO * 1024 * 4) // 3 + 4:
        raise ErreurProjet(f"Fichier trop gros ou illisible : {config.MAX_LIEN_KO} Ko au plus.")
    try:
        contenu = base64.b64decode(valeur, validate=True)
    except (binascii.Error, ValueError):
        raise ErreurProjet("Contenu du fichier invalide : base64 attendu.") from None
    return {"adresse": nom, "type": type_, "contenu": contenu}


def extraire_marque(
    racine: Path,
    id_projet: str,
    adresses: Any = None,
    fichiers: Any = None,
    *,
    resoudre: Resolveur | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    """Lit les adresses données (sous garde) et les fichiers déposés ; n'écrit rien."""
    projet_existant(racine, id_projet)
    adresses = [] if adresses is None else adresses
    fichiers = [] if fichiers is None else fichiers
    if not isinstance(adresses, list) or not all(isinstance(a, str) for a in adresses):
        raise ErreurProjet("Adresses invalides : une liste de textes est attendue.")
    if not isinstance(fichiers, list):
        raise ErreurProjet("Fichiers invalides : une liste est attendue.")
    contenus: list[dict] = []
    erreurs: list[dict] = []
    for rang, adresse in enumerate(adresses):
        if rang >= config.MAX_LIENS:
            erreurs.append(
                {"adresse": adresse, "raison": f"{config.MAX_LIENS} adresses par appel au plus."}
            )
            continue
        try:
            contenus.append(telecharger(adresse, resoudre=resoudre, transport=transport))
        except ErreurProjet as erreur:
            erreurs.append({"adresse": adresse, "raison": str(erreur)})
    for fichier in fichiers:
        try:
            contenus.append(_lire_fichier(fichier))
        except ErreurProjet as erreur:
            nom = fichier.get("nom_fichier") if isinstance(fichier, dict) else None
            erreurs.append({"adresse": str(nom or "fichier"), "raison": str(erreur)})
    candidats = extraire(contenus)
    return {
        "candidats": candidats,
        "proposition": proposer_roles(candidats),
        "liens_non_lus": candidats["liens_non_lus"],
        "erreurs": erreurs,
    }


def _extension_logo(lu: dict) -> str:
    """`.svg` ou `.png` selon le type annoncé et le contenu ; refus sinon."""
    contenu: bytes = lu["contenu"]
    if lu["type"] == "image/png" and contenu.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if lu["type"] == "image/svg+xml" and b"<svg" in contenu[:4096].lower():
        return ".svg"
    raise ErreurProjet("Ce contenu n'est ni un SVG ni un PNG : il ne peut pas servir de logo.")


SVG_ACTIF = "Ce SVG contient du contenu actif : dépose le fichier toi-même après l'avoir vérifié."
ESPACE_SVG = "http://www.w3.org/2000/svg"
# Liste d'autorisation : dessin statique seulement. Tout le reste est refusé, donc aussi
# `script`, `foreignObject`, `a`, les éléments d'animation (`animate`, `set`…) et tout élément
# qu'une future version de SVG ajouterait.
ELEMENTS_SVG_INERTES = frozenset(
    {
        "svg", "g", "defs", "symbol", "use", "switch", "view", "title", "desc",
        "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
        "text", "tspan", "textpath", "image", "style", "marker",
        "lineargradient", "radialgradient", "stop", "pattern", "clippath", "mask", "filter",
    }
)  # fmt: skip
RE_URL_EXTERNE = re.compile(r"""url\(\s*(?!['"]?\s*#)""", re.IGNORECASE)
# Fonctions CSS qui chargent une ressource sans passer par `url(`.
RE_CHARGEMENT_CSS = re.compile(r"@import|image-set\(|(?<![\w-])(?:src|image)\(", re.IGNORECASE)


def _nom_local(nom: str) -> str:
    """Nom sans espace de noms (`{uri}nom` ou `préfixe:nom`), en minuscules."""
    return nom.rpartition("}")[2].rpartition(":")[2].lower()


def _espace(nom: str) -> str:
    """Espace de noms d'un nom d'ElementTree (`{uri}nom`), vide s'il n'en a pas."""
    return nom[1:].partition("}")[0] if nom.startswith("{") else ""


def _element_inerte(nom: str) -> bool:
    """Un élément de dessin statique, dans l'espace de noms SVG ou sans espace de noms."""
    local = _nom_local(nom)
    connu = local in ELEMENTS_SVG_INERTES or (local.startswith("fe") and local.isalpha())
    return connu and _espace(nom) in {ESPACE_SVG, ""}


def _style_actif(texte: str) -> bool:
    """`url(` vers autre chose qu'un `#`, une autre fonction qui charge une ressource
    (`@import`, `image-set(`, `src(`, `image(`), ou un échappement CSS (qui pourrait les
    déguiser)."""
    return bool(RE_URL_EXTERNE.search(texte) or RE_CHARGEMENT_CSS.search(texte) or "\\" in texte)


def svg_inerte(contenu: bytes) -> bool:
    """Vrai si un SVG lu depuis une adresse est inerte (spec 19, « Durcissement »).

    `<!DOCTYPE`, `<!ENTITY` et toute instruction `<?xml-stylesheet` sont refusés sur le texte
    brut, avant tout analyseur : sans DTD, l'analyse ne résout aucune entité externe et
    n'accède à rien. Puis : racine `svg`, rien que des éléments de `ELEMENTS_SVG_INERTES` (ou
    une primitive de filtre `fe…`) dans l'espace de noms SVG, aucun attribut `on…` ni
    `xml:base`, tout `href` local (`#…`), aucun chargement de ressource dans un style ou un
    attribut."""
    try:
        texte = contenu.decode("utf-8")
    except UnicodeDecodeError:
        return False
    brut = texte.lower()
    if "<!doctype" in brut or "<!entity" in brut or "<?xml-stylesheet" in brut:
        return False
    try:
        racine = ET.fromstring(texte)
    except (ET.ParseError, ValueError):
        return False
    if _nom_local(racine.tag) != "svg":
        return False
    for element in racine.iter():
        if not isinstance(element.tag, str):
            return False
        if not _element_inerte(element.tag):
            return False
        if _nom_local(element.tag) == "style" and _style_actif("".join(element.itertext())):
            return False
        for attribut, valeur in element.attrib.items():
            local = _nom_local(attribut)
            if local.startswith("on") or local == "base":
                return False
            if local == "href" and not valeur.strip().startswith("#"):
                return False
            if _style_actif(valeur):
                return False
    return True


def definir_logo_depuis_adresse(
    racine: Path,
    id_projet: str,
    adresse: str,
    *,
    resoudre: Resolveur | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    """Lit le logo sous garde puis le passe à `definir_logo` (spec 03)."""
    projet_existant(racine, id_projet)
    if not isinstance(adresse, str):
        raise ErreurProjet("Adresse du logo invalide.")
    lu = telecharger(adresse, resoudre=resoudre, transport=transport)
    extension = _extension_logo(lu)
    if extension == ".svg" and not svg_inerte(lu["contenu"]):
        raise ErreurProjet(SVG_ACTIF)
    return marque.definir_logo(racine, id_projet, f"logo{extension}", lu["contenu"])
