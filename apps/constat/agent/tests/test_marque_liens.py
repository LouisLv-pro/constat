"""Spec 19 : marque à partir de liens (lecture gardée d'adresses, extraction, rôles, composition)
et son durcissement (punycode, IPv6 porteuses, délai total, pas de décompression, SVG inerte).

Aucun accès réseau réel : la résolution de nom et le transport HTTP sont injectés, et une fixture
`autouse` fait échouer tout appel à `socket`. Les attentes qui simulent un serveur lent sont
bornées et libérées en fin de test.
"""

import base64
import gzip
import ipaddress
import itertools
import socket
import struct
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from constat import config
from constat import marque_liens as ml
from constat.graphe_projet import build_graphe_projet
from constat.marque import convertir_design
from constat.projets import ErreurProjet

IP_PUBLIQUE = "93.184.215.14"
PAGE = "https://exemple.fr/"
FEUILLE = "https://exemple.fr/style.css"
ADRESSE_LOGO = "https://exemple.fr/img/logo-acme.svg"

HTML_PAGE = """\
<!doctype html>
<html>
<head>
  <title>Acme : conseil</title>
  <meta name="theme-color" content="#0b3d91">
  <meta property="og:image" content="https://exemple.fr/og.png">
  <link rel="icon" href="https://exemple.fr/favicon.svg">
  <link rel="stylesheet" href="https://exemple.fr/style.css">
</head>
<body>
  <img src="https://exemple.fr/img/logo-acme.svg">
  <img class="site-logo" src="https://exemple.fr/img/marque.png">
  <img alt="logo acme" src="https://exemple.fr/img/a.png">
  <img id="logo" src="https://exemple.fr/img/b.png">
  <img src="https://exemple.fr/img/equipe.jpg" alt="Notre équipe">
</body>
</html>
"""

CSS = """\
@font-face { font-family: "Acme Sans"; src: url(acme.woff2); }
:root { --brand-primary: #0b3d91; --surface: #fafafa; }
body { font-family: "Inter", system-ui, sans-serif; color: #abc; }
h1 { font-family: 'Montserrat', Arial, sans-serif; }
.a { border-color: #AABBCC; background: rgb(170, 187, 204); }
.b { color: hsl(0, 100%, 50%); font-family: sans-serif; }
.c { font-family: inherit; }
.d { font-family: monospace; }
"""

ROLES = {
    "primaire": "#0B3D91",
    "fond": "#FFFFFF",
    "texte": "#1A1A1A",
    "accent": "#F2A900",
    "titres": "Montserrat",
    "corps": "Inter",
}
MARQUE_ATTENDUE = {
    "name": "Acme",
    "isDark": False,
    "colors": {
        "primary": "#0B3D91",
        "text": "#1A1A1A",
        "background": "#FFFFFF",
        "accent": "#F2A900",
    },
    "fonts": {"heading": "Montserrat", "body": "Inter"},
}
LOGO_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="120" viewBox="0 0 400 120">'
    b'<rect width="400" height="120" fill="#0B3D91"/></svg>'
)


# --- Outils communs -----------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def sans_reseau(monkeypatch):
    def interdit(*args: Any, **kwargs: Any):
        raise AssertionError("accès réseau réel interdit dans les tests")

    monkeypatch.setattr(socket, "getaddrinfo", interdit)
    monkeypatch.setattr(socket, "gethostbyname", interdit)
    monkeypatch.setattr(socket, "create_connection", interdit)
    monkeypatch.setattr(socket.socket, "connect", interdit)


@pytest.fixture(autouse=True)
def liens_actifs(monkeypatch):
    monkeypatch.setattr(config, "LIENS_ACTIFS", True, raising=False)


class Resolveur:
    """Faux résolveur : `table[hote]` ; un hôte qui est une IP se résout en lui-même ; sinon une
    adresse publique. `erreur` : lève comme un nom inconnu. Garde les hôtes demandés."""

    def __init__(
        self,
        table: dict[str, list[str]] | None = None,
        erreur: bool = False,
        attente: threading.Event | None = None,
        delai_attente: float = 0.0,
    ) -> None:
        self.table = dict(table or {})
        self.erreur = erreur
        self.attente = attente
        self.delai_attente = delai_attente
        self.appels: list[str] = []

    def __call__(self, hote: str) -> list[str]:
        self.appels.append(hote)
        if self.attente is not None:
            self.attente.wait(self.delai_attente)
        if self.erreur:
            raise socket.gaierror("nom inconnu")
        if hote in self.table:
            return list(self.table[hote])
        try:
            return [str(ipaddress.ip_address(hote.strip("[]")))]
        except ValueError:
            return [IP_PUBLIQUE]


class Toile:
    """Faux site : adresse -> fabrique de réponse. Garde chaque requête reçue."""

    def __init__(self, pages: dict[str, Callable[[], httpx.Response]] | None = None) -> None:
        self.pages = dict(pages or {})
        self.demandes: list[httpx.Request] = []

    def __call__(self, requete: httpx.Request) -> httpx.Response:
        self.demandes.append(requete)
        fabrique = self.pages.get(str(requete.url))
        return fabrique() if fabrique else httpx.Response(404, text="introuvable")

    @property
    def adresses(self) -> list[str]:
        return [str(r.url) for r in self.demandes]

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def reponse(contenu: bytes | str, type_: str = "text/html; charset=utf-8", **entetes: str):
    corps = contenu.encode() if isinstance(contenu, str) else contenu
    return lambda: httpx.Response(200, headers={"content-type": type_, **entetes}, content=corps)


def reponse_en_flot(corps: bytes, type_: str, **entetes: str):
    """Corps en flot : httpx ne le lit (ni ne le décode) pas à la construction de la réponse."""
    return lambda: httpx.Response(
        200, headers={"content-type": type_, **entetes}, content=iter([corps])
    )


def redirection(vers: str, **entetes: str):
    return lambda: httpx.Response(302, headers={"location": vers, **entetes})


def contenu(adresse: str, type_: str, texte: str) -> dict[str, Any]:
    return {"adresse": adresse, "type": type_, "contenu": texte.encode()}


def b64(octets: bytes) -> str:
    return base64.b64encode(octets).decode("ascii")


def fichiers(dossier: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(dossier)): p.read_bytes()
        for p in sorted(dossier.rglob("*"))
        if p.is_file()
    }


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str)
    assert "action inconnue" not in sortie["erreur"].lower(), sortie["erreur"]
    return sortie["erreur"]


def graphe(projet, toile: Toile | None = None, resolveur: Resolveur | None = None):
    return build_graphe_projet(
        projet.racine,
        resoudre=resolveur or Resolveur(),
        transport=(toile or Toile()).transport,
    )


def proposer_css(css: str, html: str | None = None) -> dict[str, Any]:
    contenus = [contenu("style.css", "text/css", css)]
    if html is not None:
        contenus.insert(0, contenu(PAGE, "text/html", html))
    return ml.proposer_roles(ml.extraire(contenus))


def lire(adresse: str, toile: Toile, resolveur: Resolveur | None = None) -> dict[str, Any]:
    return ml.telecharger(adresse, resoudre=resolveur or Resolveur(), transport=toile.transport)


def _extraire(projet, toile: Toile, adresses=(), fichiers_=(), resolveur=None) -> dict[str, Any]:
    return graphe(projet, toile, resolveur).invoke(
        {
            "action": "extraire_marque",
            "projet": projet.id,
            "adresses": list(adresses),
            "fichiers": list(fichiers_),
        }
    )


def _fichier(nom: str, texte: str) -> dict[str, str]:
    return {"nom_fichier": nom, "contenu_b64": b64(texte.encode())}


def _composer(projet, roles: dict[str, Any], nom: str = "Acme") -> dict[str, Any]:
    return graphe(projet).invoke(
        {"action": "composer_marque", "projet": projet.id, "roles": roles, "nom": nom}
    )


def _logo(projet, toile: Toile, adresse: str = ADRESSE_LOGO, resolveur=None) -> dict[str, Any]:
    return graphe(projet, toile, resolveur).invoke(
        {"action": "definir_logo_depuis_adresse", "projet": projet.id, "adresse": adresse}
    )


# --- adresse_permise ----------------------------------------------------------------------------


def test_adresse_permise_refuse_ce_qui_ne_vise_pas_un_hote_public():
    # Bug attrapé : seul l'hôte résolu est vérifié (un `file://`, des identifiants ou `localhost`
    # passent) ; liste de plages interdites incomplète au lieu de `is_global` (métadonnées cloud,
    # CGNAT, multicast, IPv6 locales) ; une seule IP résolue jugée (`any` au lieu de `all`) ;
    # IP littérale non jugée ; erreur de résolution levée ; `all([])` vrai pour un hôte sans IP.
    refusees: list[tuple[str, Resolveur]] = [
        ("file:///etc/passwd", Resolveur()),
        ("ftp://exemple.fr/charte.css", Resolveur()),
        ("http://app.localhost/", Resolveur()),
        ("https://utilisateur:secret@exemple.fr/", Resolveur()),
        ("http://localhost:8080/admin", Resolveur()),
        ("http://intranet/", Resolveur()),
        ("http://169.254.169.254/latest/meta-data/", Resolveur()),
        ("http://[64:ff9b::a00:1]/", Resolveur()),
        ("http://[::10.0.0.1]/", Resolveur()),
        ("https://exemple.fr/", Resolveur({"exemple.fr": [IP_PUBLIQUE, "10.0.0.1"]})),
        ("https://exemple.fr/", Resolveur({"exemple.fr": ["192.168.1.1", IP_PUBLIQUE]})),
        ("https://inconnu.exemple.fr/", Resolveur(erreur=True)),
        ("https://exemple.fr/", Resolveur({"exemple.fr": []})),
    ]
    for ip in (
        "127.0.0.1",
        "10.0.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "0.0.0.0",
        "100.64.0.1",
        "224.0.0.1",
        "::1",
        "::ffff:10.0.0.1",
        "fe80::1",
        "64:ff9b::a00:1",
        "::10.0.0.1",
    ):
        refusees.append(("https://interne.exemple.fr/", Resolveur({"interne.exemple.fr": [ip]})))

    for adresse, resolveur in refusees:
        assert ml.adresse_permise(adresse, resolveur) is False, (adresse, resolveur.table)


def test_adresse_permise_accepte_un_hote_resolu_vers_des_ip_publiques():
    # Bug attrapé : garde trop large qui refuse toute IPv6, une IPv4 publique projetée en IPv6,
    # ou tout le préfixe NAT64 au lieu de le juger sur son IPv4.
    for ip in (IP_PUBLIQUE, "2606:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808"):
        assert ml.adresse_permise("https://exemple.fr/", Resolveur({"exemple.fr": [ip]})), ip


@given(ip4=st.ip_addresses(v=4))
def test_une_ipv6_qui_porte_une_ipv4_est_jugee_sur_cette_ipv4(ip4):
    # Règle : projection `::ffff:`, NAT64 `64:ff9b::/96` et compatible IPv4 `::/96` sont jugées
    # sur l'IPv4 qu'elles portent, en IP littérale comme en réponse du résolveur.
    entier = int(ip4)
    porteuses = [
        ipaddress.IPv6Address((0xFFFF << 32) | entier),
        ipaddress.IPv6Address((0x64FF9B << 96) | entier),
        ipaddress.IPv6Address(entier),
    ]
    attendu = ml.adresse_permise(f"http://{ip4}/", Resolveur())
    for v6 in porteuses:
        assert ml.adresse_permise(f"http://[{v6}]/", Resolveur()) is attendu, v6
        resolveur = Resolveur({"porteur.exemple.fr": [str(v6)]})
        assert ml.adresse_permise("https://porteur.exemple.fr/", resolveur) is attendu, v6


ADRESSE_IDN = "http://faß.exemple.fr/"
HOTE_PUNYCODE = "xn--fa-hia.exemple.fr"


def test_l_hote_juge_est_l_hote_demande_en_punycode():
    # Bug attrapé : l'hôte est jugé sous sa forme Unicode (ou IDNA 2003) alors que la requête
    # part vers `xn--fa-hia.exemple.fr` : un nom internationalisé contourne la garde.
    resolveur = Resolveur()
    ml.adresse_permise(ADRESSE_IDN, resolveur)
    assert resolveur.appels
    assert set(resolveur.appels) == {HOTE_PUNYCODE}

    prive = Resolveur({HOTE_PUNYCODE: ["10.0.0.1"]})
    assert ml.adresse_permise(ADRESSE_IDN, prive) is False
    toile = Toile({f"http://{HOTE_PUNYCODE}/": reponse("<html></html>")})
    with pytest.raises(ErreurProjet):
        lire(ADRESSE_IDN, toile, prive)
    assert toile.demandes == []


# --- telecharger --------------------------------------------------------------------------------


def test_telecharger_rend_le_contenu_et_son_type_sans_parametre_et_sans_compression():
    # Bug attrapé : `charset` reste dans le type ; liste des types trop courte ; httpx demande
    # `gzip, deflate` par défaut ; `identity` (ou l'absence d'en-tête) refusé à tort.
    toile = Toile({PAGE: reponse(HTML_PAGE)})
    lu = lire(PAGE, toile)
    assert lu["contenu"] == HTML_PAGE.encode()
    assert lu["type"] == "text/html"
    assert toile.demandes[0].headers["accept-encoding"] == "identity"

    for type_ in ("text/css", "image/svg+xml", "image/png"):
        assert lire(FEUILLE, Toile({FEUILLE: reponse(b"x", type_)}))["type"] == type_
    marqueur = b":root{--brand-primary: #123456}"
    for entetes in ({}, {"content-encoding": "identity"}):
        toile = Toile({FEUILLE: reponse_en_flot(marqueur, "text/css", **entetes)})
        assert lire(FEUILLE, toile)["contenu"] == marqueur


def test_une_reponse_d_erreur_d_un_type_hors_liste_ou_compressee_est_refusee():
    # Bug attrapé : une page 404, un script ou un JSON lu comme contenu ; un corps compressé
    # décodé par httpx, le plafond portant alors sur les octets décompressés.
    with pytest.raises(ErreurProjet):
        lire(PAGE, Toile())
    for type_ in ("application/json", "application/javascript", "image/jpeg"):
        with pytest.raises(ErreurProjet):
            lire(FEUILLE, Toile({FEUILLE: reponse(b"{}", type_)}))
    marqueur = b":root{--brand-primary: #123456}"
    for encodage, corps in (
        ("gzip", gzip.compress(marqueur, mtime=0)),
        ("gzip, gzip", gzip.compress(gzip.compress(marqueur, mtime=0), mtime=0)),
        ("br", b"\x1b\x1f\x00\xf8\xa5\x40\x02"),
    ):
        toile = Toile(
            {FEUILLE: reponse_en_flot(corps, "text/css", **{"content-encoding": encodage})}
        )
        with pytest.raises(ErreurProjet):
            lire(FEUILLE, toile)


def test_le_plafond_de_taille_accepte_sa_borne_et_refuse_au_dela(monkeypatch):
    # Bug attrapé : plafond non appliqué, compté en octets au lieu de Ko, ou décalé d'un.
    monkeypatch.setattr(config, "MAX_LIEN_KO", 2, raising=False)

    assert len(lire(FEUILLE, Toile({FEUILLE: reponse(b"a" * 2048, "text/css")}))["contenu"]) == 2048
    with pytest.raises(ErreurProjet):
        lire(FEUILLE, Toile({FEUILLE: reponse(b"a" * 2049, "text/css")}))
    flot = Toile({FEUILLE: reponse_en_flot(b"a" * 2049, "text/css")})
    with pytest.raises(ErreurProjet):
        lire(FEUILLE, flot)


def test_une_reponse_sans_taille_annoncee_est_coupee_au_plafond(monkeypatch):
    # Bug attrapé : le corps est lu en entier (`response.content`) avant d'être mesuré.
    monkeypatch.setattr(config, "MAX_LIEN_KO", 1, raising=False)
    lus = []

    def flot() -> Iterator[bytes]:
        for _ in range(1000):
            lus.append(1)
            yield b"a" * 1024

    toile = Toile(
        {FEUILLE: lambda: httpx.Response(200, headers={"content-type": "text/css"}, content=flot())}
    )

    with pytest.raises(ErreurProjet):
        lire(FEUILLE, toile)

    assert len(lus) < 500


def test_un_hote_prive_est_refuse_sans_rien_demander():
    # Bug attrapé : la connexion part avant la vérification de l'adresse.
    toile = Toile({PAGE: reponse(HTML_PAGE)})

    with pytest.raises(ErreurProjet):
        lire(PAGE, toile, Resolveur({"exemple.fr": ["10.0.0.1"]}))

    assert toile.demandes == []


def _chaine(n: int) -> Toile:
    """`n` redirections d'affilée, puis une page CSS."""
    etapes = [f"https://e{i}.exemple.fr/" for i in range(n + 1)]
    pages = {a: redirection(b) for a, b in itertools.pairwise(etapes)}
    pages[etapes[-1]] = reponse("a{color:#000}", "text/css")
    return Toile(pages)


def test_trois_redirections_sont_suivies_chacune_reverifiee_sans_cookie_renvoye():
    # Bug attrapé : plafond décalé d'un ; seul l'hôte de départ résolu ; un client à cookies
    # renvoie le cookie posé par une redirection vers le même hôte.
    toile = _chaine(3)
    resolveur = Resolveur()

    lu = lire("https://e0.exemple.fr/", toile, resolveur)

    assert lu["contenu"] == b"a{color:#000}"
    assert len(toile.demandes) == 4
    assert {f"e{i}.exemple.fr" for i in range(4)} <= set(resolveur.appels)

    toile = Toile(
        {
            PAGE: redirection(FEUILLE, **{"set-cookie": "session=abc; Path=/"}),
            FEUILLE: reponse("a{color:#000}", "text/css"),
        }
    )
    lire(PAGE, toile)
    assert toile.adresses == [PAGE, FEUILLE]
    for requete in toile.demandes:
        assert "cookie" not in requete.headers
        assert "authorization" not in requete.headers


def test_une_quatrieme_redirection_ou_une_redirection_privee_est_refusee():
    # Bug attrapé : redirections suivies sans plafond ; `follow_redirects=True` de httpx suit
    # une redirection sans revérifier l'hôte.
    toile = _chaine(4)
    with pytest.raises(ErreurProjet):
        lire("https://e0.exemple.fr/", toile)
    assert "https://e4.exemple.fr/" not in toile.adresses

    toile = Toile(
        {
            PAGE: redirection("http://interne.exemple.fr/admin"),
            "http://interne.exemple.fr/admin": reponse("secret"),
        }
    )
    with pytest.raises(ErreurProjet):
        lire(PAGE, toile, Resolveur({"interne.exemple.fr": ["10.0.0.1"]}))
    assert toile.adresses == [PAGE]


def test_liens_coupes_telecharger_ne_resout_ni_ne_demande_rien(monkeypatch):
    # Bug attrapé : `CONSTAT_LIENS_ACTIFS=0` n'est vérifié que dans l'interface.
    monkeypatch.setattr(config, "LIENS_ACTIFS", False, raising=False)
    toile = Toile({PAGE: reponse(HTML_PAGE)})
    resolveur = Resolveur()

    with pytest.raises(ErreurProjet):
        lire(PAGE, toile, resolveur)

    assert toile.demandes == []
    assert resolveur.appels == []


# Délai abaissé à 0,3 s ; le serveur ou le résolveur bloqueraient 5 s.
DELAI_S = 0.3
MARGE_S = 3.0


@pytest.fixture
def delai_court(monkeypatch):
    monkeypatch.setattr(config, "DELAI_LIEN_S", DELAI_S, raising=False)


def test_un_serveur_ou_un_resolveur_qui_bloque_donne_delai_depasse_en_temps_borne(delai_court):
    # Bug attrapé : le délai n'est passé qu'au client httpx (un serveur qui retient sa réponse
    # n'est jamais coupé) ; la résolution de nom est hors du délai.
    liberation = threading.Event()

    def lent() -> httpx.Response:
        liberation.wait(5)
        return httpx.Response(200, headers={"content-type": "text/css"}, content=b"a{}")

    try:
        debut = time.monotonic()
        with pytest.raises(ErreurProjet, match="Délai dépassé"):
            lire(FEUILLE, Toile({FEUILLE: lent}))
        assert time.monotonic() - debut < MARGE_S

        debut = time.monotonic()
        bloque = Resolveur(attente=liberation, delai_attente=5)
        with pytest.raises(ErreurProjet, match="Délai dépassé"):
            lire(FEUILLE, Toile({FEUILLE: reponse("a{}", "text/css")}), bloque)
        assert time.monotonic() - debut < MARGE_S
    finally:
        liberation.set()


def test_le_delai_est_total_sur_les_redirections(delai_court):
    # Bug attrapé : le délai est réarmé à chaque saut ; quatre pages à 0,12 s (sous le délai une
    # à une) font 0,48 s au total et passent.
    etapes = [f"https://e{i}.exemple.fr/" for i in range(4)]

    def lente(fabrique: Callable[[], httpx.Response]) -> Callable[[], httpx.Response]:
        def page() -> httpx.Response:
            time.sleep(0.12)
            return fabrique()

        return page

    pages = {a: lente(redirection(b)) for a, b in itertools.pairwise(etapes)}
    pages[etapes[-1]] = lente(reponse("a{color:#000}", "text/css"))

    with pytest.raises(ErreurProjet, match="Délai dépassé"):
        lire(etapes[0], Toile(pages))


# --- extraire -----------------------------------------------------------------------------------


def test_extraire_rend_les_candidats_d_une_page_et_d_une_feuille():
    # Bug attrapé : variables ignorées ; `#abc`, `#AABBCC` et `rgb()` comptés comme trois
    # couleurs ; `hsl()` ignoré ; couleur sans le nom de sa variable ; `theme-color` mélangé ;
    # générique (ou second nom) pris pour une police ; sélecteur perdu ; `@font-face` ignoré ;
    # toute `<img>` candidate ; feuille liée non proposée ; nom tiré d'un autre élément.
    candidats = ml.extraire(
        [contenu(PAGE, "text/html", HTML_PAGE), contenu("charte.css", "text/css", CSS)]
    )

    def couleur(valeur: str) -> dict[str, Any]:
        trouvees = [c for c in candidats["couleurs"] if c["valeur"] == valeur]
        assert len(trouvees) == 1, candidats["couleurs"]
        return trouvees[0]

    assert {"--brand-primary", "--surface"} <= set(candidats["variables"])
    assert couleur("#AABBCC")["apparitions"] == 3
    assert couleur("#FF0000")["apparitions"] == 1
    assert "--brand-primary" in couleur("#0B3D91")["variables"]
    assert candidats["theme_color"] == "#0B3D91"
    selecteurs = {p["nom"]: p["selecteurs"] for p in candidats["polices"]}
    assert {"Inter", "Montserrat", "Acme Sans"} <= set(selecteurs)
    assert set(selecteurs).isdisjoint({"sans-serif", "system-ui", "inherit", "monospace", "Arial"})
    assert "h1" in selecteurs["Montserrat"]
    assert "body" in selecteurs["Inter"]
    assert set(candidats["logos"]) == {
        "https://exemple.fr/favicon.svg",
        "https://exemple.fr/og.png",
        "https://exemple.fr/img/logo-acme.svg",
        "https://exemple.fr/img/marque.png",
        "https://exemple.fr/img/a.png",
        "https://exemple.fr/img/b.png",
    }
    assert candidats["liens_non_lus"] == [FEUILLE]
    assert candidats["nom"] == "Acme : conseil"

    vides = ml.extraire([])
    assert vides["couleurs"] == vides["polices"] == vides["logos"] == vides["liens_non_lus"] == []


CSS_300_VARIABLES = (
    ":root{"
    + " ".join(f"--c-{i}: #{0x200000 + i:06X};" for i in range(300))
    + " --brand-primary: #0b3d91;}"
)


def test_extraire_borne_couleurs_polices_et_variables_en_gardant_les_plus_utiles():
    # Bug attrapé : candidats non bornés, ou bornés aux premiers rencontrés au lieu des plus
    # fréquents ; variables coupées à 100 avant les règles (`--brand-primary`, déclarée en
    # dernier, n'est plus vue). La couleur i apparaît i + 1 fois, la police j, j + 1 fois.
    regles = [f".c{i}-{k}{{color:#{0x300000 + i:06X}}}" for i in range(50) for k in range(i + 1)]
    candidats = ml.extraire([contenu("style.css", "text/css", " ".join(regles))])
    assert {c["valeur"] for c in candidats["couleurs"]} == {
        f"#{0x300000 + i:06X}" for i in range(10, 50)
    }

    noms = [f"Fonte {chr(ord('A') + j)}" for j in range(15)]
    regles = [f".p{j}-{k}{{font-family: '{noms[j]}'}}" for j in range(15) for k in range(j + 1)]
    candidats = ml.extraire([contenu("style.css", "text/css", " ".join(regles))])
    assert {p["nom"] for p in candidats["polices"]} == set(noms[5:])

    candidats = ml.extraire([contenu("charte.css", "text/css", CSS_300_VARIABLES)])
    assert len(candidats["variables"]) <= 100
    assert "--brand-primary" in candidats["variables"]
    assert ml.proposer_roles(candidats)["primaire"] == "#0B3D91"


# --- proposer_roles -----------------------------------------------------------------------------


def test_le_primaire_vient_de_theme_color_puis_d_une_variable_puis_d_une_couleur_saturee():
    # Bug attrapé : variable avant `theme-color` ; seul `primary` cherché ; couleur la plus
    # fréquente prise même grise ; `--bg-primary` ou `--text-primary` pris pour le primaire.
    html = '<html><head><meta name="theme-color" content="#c8102e"></head></html>'
    assert proposer_css(":root{--brand: #0b3d91}", html)["primaire"] == "#C8102E"
    rouges = " a{color:#e00000} b{color:#e00000} i{color:#e00000}"
    for variable in ("--color-primary", "--brand", "--main"):
        assert proposer_css(f":root{{{variable}: #0b3d91}}{rouges}")["primaire"] == "#0B3D91"
    gris_frequent = (
        "a{color:#222222} b{color:#222222} i{color:#222222} u{color:#222222}"
        " p{color:#e00000} q{color:#e00000} s{color:#0b3d91}"
    )
    assert proposer_css(gris_frequent)["primaire"] == "#E00000"
    assert proposer_css("a{color:#222222} b{color:#dddddd} i{color:#777777}")["primaire"] in (
        None,
        "",
    )

    roles = proposer_css(
        ":root{--bg-primary: #fafafa; --text-primary: #222222} a{color:#e00000} b{color:#e00000}"
    )
    assert (roles["primaire"], roles["fond"], roles["texte"]) == ("#E00000", "#FAFAFA", "#222222")


def test_le_fond_le_texte_et_l_accent_viennent_de_leurs_variables_sinon_de_leurs_replis():
    # Bug attrapé : une seule famille de noms reconnue ; fond vide au lieu de blanc ; la règle
    # « plus sombre » avant la variable ; le plus fréquent au lieu du plus sombre lisible ; un
    # texte illisible proposé faute de mieux ; `ink` trouvé dans `link` ; accent inventé.
    for variable in ("--background", "--bg", "--canvas", "--surface"):
        assert proposer_css(f":root{{{variable}: #fafafa}}")["fond"] == "#FAFAFA", variable
    assert proposer_css("a{color:#eeeeee}")["fond"] == "#FFFFFF"

    for variable in ("--text", "--foreground", "--fg", "--ink"):
        css = f":root{{{variable}: #333333}} a{{color:#000000}}"
        assert proposer_css(css)["texte"] == "#333333", variable
    sombres = (
        "a{color:#595959} b{color:#595959} i{color:#595959}"
        " p{color:#222222} q{color:#dddddd} s{color:#777777}"
    )
    assert proposer_css(sombres)["texte"] == "#222222"
    assert proposer_css("a{color:#ffcc00} b{color:#dddddd}")["texte"] in (None, "")

    for variable in ("--accent", "--secondary", "--link"):
        assert proposer_css(f":root{{{variable}: #f2a900}}")["accent"] == "#F2A900", variable
    assert proposer_css("a{color:#f2a900} b{color:#e00000}")["accent"] in (None, "")
    lien = proposer_css(":root{--link: #f2a900} a{color:#222222}")
    assert (lien["texte"], lien["accent"]) == ("#222222", "#F2A900")


def test_les_titres_viennent_d_une_regle_de_titre_puis_d_une_variable_puis_du_corps():
    # Bug attrapé : la variable avant la règle ; variable de titre ignorée ; titres vides ou pris
    # sur la plus fréquente ; sélecteur comparé tel quel (classe, ancêtre, liste) ou cherché
    # comme sous-chaîne (`.h1`, `h10`, `h1 span`) ; seules les variables `font` lues ; une
    # couleur prise pour une police.
    corps_inter = " body{font-family: Inter}"
    for selecteur in ("h1", "h2", "h3"):
        css = (
            ":root{--font-heading: 'Playfair Display', serif}"
            f" {selecteur}{{font-family: 'Montserrat', sans-serif}}{corps_inter}"
        )
        assert proposer_css(css)["titres"] == "Montserrat", selecteur
    for variable in ("--font-heading", "--font-display", "--title-font"):
        css = f":root{{{variable}: 'Playfair Display', serif}}{corps_inter}"
        assert proposer_css(css)["titres"] == "Playfair Display", variable
    css = "body{font-family: Inter} .x{font-family: Lato} .y{font-family: Lato}"
    assert proposer_css(css)["titres"] == "Inter"
    for selecteur in ("h1.titre", ".article h1", "h2, .x"):
        css = (
            f"{selecteur}{{font-family: Montserrat}}{corps_inter}"
            " .y{font-family: Lato} .z{font-family: Lato}"
        )
        assert proposer_css(css)["titres"] == "Montserrat", selecteur
    for selecteur in (".h1", "h10", "h1 span"):
        css = f"{selecteur}{{font-family: Playfair}}{corps_inter}"
        assert proposer_css(css)["titres"] == "Inter", selecteur
    assert proposer_css(f":root{{--heading: #0b3d91}}{corps_inter}")["titres"] == "Inter"

    roles = proposer_css(
        ":root{--heading: Montserrat; --body: Inter} .x{font-family: Lato} .y{font-family: Lato}"
    )
    assert (roles["titres"], roles["corps"]) == ("Montserrat", "Inter")


def test_le_corps_vient_d_une_regle_de_corps_puis_d_une_variable_puis_de_la_plus_frequente():
    # Bug attrapé : la plus fréquente avant `body` ; `body.home` non reconnu ; variable de corps
    # ignorée ; la première rencontrée au lieu de la plus fréquente.
    latos = " .x{font-family: Lato} .y{font-family: Lato}"
    for selecteur in ("body", "html", ":root", "body.home"):
        css = f"{selecteur}{{font-family: Inter, sans-serif}}{latos}"
        assert proposer_css(css)["corps"] == "Inter", selecteur
    for variable in ("--font-body", "--font-sans", "--font-base"):
        css = f".r{{{variable}: 'Source Sans', sans-serif}} .x{{font-family: Lato}}"
        assert proposer_css(css)["corps"] == "Source Sans", variable
    css = ".a{font-family: Lato} .b{font-family: Roboto} .c{font-family: Roboto}"
    assert proposer_css(css)["corps"] == "Roboto"


def test_le_contraste_du_texte_est_arrondi_et_avertit_sous_4_5():
    # Bug attrapé : formule WCAG fausse, contraste non arrondi, seuil absent ou fixé à 3.
    for texte, attendu, averti in (
        ("#000000", 21.0, False),
        ("#767676", 4.54, False),
        ("#777777", 4.48, True),
    ):
        roles = proposer_css(f":root{{--text: {texte}; --background: #ffffff}}")
        assert roles["contraste"] == attendu, texte
        assert bool(roles["avertissement"]) is averti, texte
    assert (
        "contraste"
        in proposer_css(":root{--text: #777777; --background: #fff}")["avertissement"].lower()
    )


# --- ecrire_design et composer_marque -----------------------------------------------------------


def test_ecrire_design_donne_un_fichier_que_convertir_design_relit_avec_ses_adresses():
    # Bug attrapé : clés de l'en-tête mal nommées ; provenance perdue ; nom écrit tel quel dans
    # le YAML (deux-points, guillemets, dièse) ; saut de ligne qui ajoute des clés.
    texte = ml.ecrire_design(ROLES, "Acme", [PAGE, FEUILLE])
    assert convertir_design(texte) == MARQUE_ATTENDUE
    corps = texte.split("---", 2)[2]
    assert PAGE in corps
    assert FEUILLE in corps

    nom = 'Acme : "Conseil" #1'
    assert convertir_design(ml.ecrire_design(ROLES, nom, []))["name"] == nom
    injecte = convertir_design(ml.ecrire_design(ROLES, 'Acme\ncolors:\n  primary: "#FF0000"', []))
    assert injecte["colors"]["primary"] == "#0B3D91"


IMPRIMABLES = st.characters(categories=("L", "N", "P", "S", "Zs"))


@given(nom=st.text(alphabet=IMPRIMABLES | st.sampled_from("\n\t"), max_size=90))
def test_tout_nom_est_relu_sur_une_ligne_sans_changer_les_couleurs(nom):
    # Règle : le nom est réduit à une ligne de 60 caractères au plus et ne peut rien ajouter
    # à l'en-tête ; un nom vide devient « Marque ».
    relue = convertir_design(ml.ecrire_design(ROLES, nom, []))

    assert relue["name"] == (" ".join(nom.split())[:60].strip() or "Marque")
    assert relue["colors"] == MARQUE_ATTENDUE["colors"]


def test_composer_marque_enregistre_une_marque_acceptee_et_garde_le_design_ecrit(projet):
    # Bug attrapé : la marque composée ne passe pas par `definir_marque`, ou `source.md` absent.
    resultat = reussite(_composer(projet, dict(ROLES)))

    assert resultat == {"marque": MARQUE_ATTENDUE, "avertissements": []}
    source = (projet.dossier / "marque" / "source.md").read_text(encoding="utf-8")
    assert source.startswith("---")
    assert convertir_design(source) == MARQUE_ATTENDUE


def test_composer_marque_refuse_une_primaire_absente_ou_une_police_interdite_sans_rien_ecrire(
    projet,
):
    # Bug attrapé : marque composée sans primaire (valeur inventée) ; police non filtrée qui
    # injecte du CSS ou du YAML, ou dépasse 60 caractères.
    avant = fichiers(projet.racine)
    for role, valeur, mot in (
        ("primaire", None, "primaire"),
        ("primaire", "", "primaire"),
        ("corps", "Inter; } body { color: red", "police"),
        ("corps", "<script>", "police"),
        ("corps", 'Inter", "Arial', "police"),
        ("corps", "Inter\nArial", "police"),
        ("corps", "A" * 61, "police"),
    ):
        erreur = echec(_composer(projet, {**ROLES, role: valeur}))
        assert mot in erreur.lower(), (role, valeur, erreur)
        assert fichiers(projet.racine) == avant, (role, valeur)


@pytest.mark.parametrize(
    ("role", "valeur"),
    [("primaire", "rgb(11, 61, 145)"), ("texte", "bleu"), ("fond", "#GGGGGG"), ("accent", "#12")],
)
def test_composer_marque_refuse_une_couleur_illisible_sans_rien_ecrire(projet, role, valeur):
    # Bug attrapé : une couleur non relue part dans le DESIGN.md, ou la marque est enregistrée à
    # moitié.
    avant = fichiers(projet.racine)

    erreur = echec(_composer(projet, {**ROLES, role: valeur}))

    assert role in erreur.lower() or valeur in erreur
    assert fichiers(projet.racine) == avant


def test_une_marque_composee_avec_une_police_accentuee_est_enregistree(projet):
    # Bug attrapé : la police lue sur un site est acceptée par `marque_liens`, puis la marque
    # entière est refusée par `definir_marque`.
    roles = {k: v for k, v in ROLES.items() if k != "accent"}

    ml.composer_marque(projet.racine, projet.id, {**roles, "titres": "Söhne"}, "Acme")

    assert convertir_design((projet.dossier / "marque" / "source.md").read_text(encoding="utf-8"))[
        "fonts"
    ] == {"heading": "Söhne", "body": "Inter"}
    assert ml.nom_de_police_valide("Font_Name.v2")
    assert not ml.nom_de_police_valide("O'Neil")
    assert not ml.nom_de_police_valide("x" * 61)


# --- extraire_marque (graphe `projet`) ----------------------------------------------------------


def test_extraire_marque_lit_adresses_et_fichiers_sans_suivre_les_liens_ni_rien_ecrire(projet):
    # Bug attrapé : sortie d'une autre forme que celle convenue avec l'interface ; feuille liée
    # téléchargée ; fichiers déposés ignorés ; la première erreur (ou un refus d'hôte privé)
    # interrompt tout ; la requête vers l'hôte privé part ; l'extraction écrit déjà.
    absente = "https://exemple.fr/absente.css"
    interne = "https://interne.exemple.fr/"
    toile = Toile(
        {PAGE: reponse(HTML_PAGE), FEUILLE: reponse(CSS, "text/css"), interne: reponse("x")}
    )
    resolveur = Resolveur({"interne.exemple.fr": ["10.0.0.1"]})
    avant = fichiers(projet.racine)

    resultat = reussite(
        _extraire(projet, toile, [absente, interne, PAGE], [_fichier("charte.css", CSS)], resolveur)
    )

    assert set(resultat) == {"candidats", "proposition", "liens_non_lus", "erreurs"}
    assert resultat["proposition"]["primaire"] == "#0B3D91"
    assert resultat["proposition"]["titres"] == "Montserrat"  # vient du seul fichier déposé
    assert resultat["liens_non_lus"] == [FEUILLE]
    assert toile.adresses == [absente, PAGE]
    assert [e["adresse"] for e in resultat["erreurs"]] == [absente, interne]
    assert all(e["raison"].strip() for e in resultat["erreurs"])
    assert fichiers(projet.racine) == avant


def test_avec_liens_coupes_aucune_adresse_n_est_lue_mais_les_fichiers_le_sont(projet, monkeypatch):
    # Bug attrapé : `LIENS_ACTIFS` à faux coupe tout (fichiers compris), ou ne coupe rien.
    monkeypatch.setattr(config, "LIENS_ACTIFS", False, raising=False)
    toile = Toile({PAGE: reponse(HTML_PAGE)})
    resolveur = Resolveur()

    resultat = reussite(_extraire(projet, toile, [PAGE], [_fichier("charte.css", CSS)], resolveur))

    assert toile.demandes == []
    assert resolveur.appels == []
    assert resultat["proposition"]["primaire"] == "#0B3D91"
    assert [e["adresse"] for e in resultat["erreurs"]] == [PAGE]


def test_la_sixieme_adresse_est_dans_erreurs_sans_etre_demandee(projet):
    # Bug attrapé : `MAX_LIENS` non appliqué, ou appliqué en silence.
    adresses = [f"https://exemple.fr/f{i}.css" for i in range(6)]
    toile = Toile({a: reponse("a{color:#000}", "text/css") for a in adresses})

    resultat = reussite(_extraire(projet, toile, adresses))

    assert [e["adresse"] for e in resultat["erreurs"]] == [adresses[5]]
    assert sorted(toile.adresses) == sorted(adresses[:5])


def test_le_corps_d_une_reponse_compressee_n_est_pas_rendu(projet):
    # Bug attrapé : la réponse compressée est décodée et ses couleurs entrent dans les candidats.
    corps = gzip.compress(b":root{--brand-primary: #123456}")
    toile = Toile({FEUILLE: reponse_en_flot(corps, "text/css", **{"content-encoding": "gzip"})})

    resultat = reussite(_extraire(projet, toile, [FEUILLE]))

    assert [e["adresse"] for e in resultat["erreurs"]] == [FEUILLE]
    assert "#123456" not in {c["valeur"] for c in resultat["candidats"]["couleurs"]}
    assert resultat["proposition"]["primaire"] != "#123456"


def test_lecture_d_adresses_de_la_spec_19_reste_permise_dans_un_projet_sensible(
    projet, monkeypatch
):
    # Bug attrapé : la garde du projet sensible bloque aussi `extraire_marque` (spec 19) alors
    # qu'elle ne porte aucune donnée du projet.
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    page = b"<html><head><style>body { color: #112233; background: #ffffff; }</style></head></html>"

    def repondre(requete: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=page, headers={"content-type": "text/html"})

    graphe_liens = build_graphe_projet(
        projet.racine,
        resoudre=lambda _hote: ["93.184.216.34"],
        transport=httpx.MockTransport(repondre),
    )
    reussite(
        graphe_liens.invoke(
            {"action": "definir_sensibilite", "projet": projet.id, "sensible": True}
        )
    )

    extrait = reussite(
        graphe_liens.invoke(
            {
                "action": "extraire_marque",
                "projet": projet.id,
                "adresses": ["https://marque.exemple.test"],
            }
        )
    )

    # `extraire_marque` rend `{candidats, proposition, liens_non_lus, erreurs}` (spec 19).
    assert any(c["valeur"] == "#112233" for c in extrait["candidats"]["couleurs"])


# --- definir_logo_depuis_adresse et SVG inerte --------------------------------------------------

ENTETE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
    ' width="400" height="120" viewBox="0 0 400 120">'
)
RECT = '<rect width="400" height="120" fill="#0B3D91"/>'
ESPACE_HTML = 'xmlns:html="http://www.w3.org/1999/xhtml"'

SVG_ACTIFS = {
    "script": f"{ENTETE_SVG}<script>alert(1)</script>{RECT}</svg>",
    "iframe": f"{ENTETE_SVG}<iframe src='about:blank'/>{RECT}</svg>",
    "object": f"{ENTETE_SVG}<object data='about:blank'/>{RECT}</svg>",
    "embed": f"{ENTETE_SVG}<embed src='about:blank'/>{RECT}</svg>",
    "foreignObject": (
        f"{ENTETE_SVG}<foreignObject width='10' height='10'><div>x</div></foreignObject>"
        f"{RECT}</svg>"
    ),
    "onload": ENTETE_SVG.replace("<svg ", '<svg onload="alert(1)" ') + f"{RECT}</svg>",
    "href externe": f'{ENTETE_SVG}<image href="http://pirate.exemple/x.png"/>{RECT}</svg>',
    "xlink:href externe": (
        f'{ENTETE_SVG}<image xlink:href="http://pirate.exemple/x.png"/>{RECT}</svg>'
    ),
    "url externe dans style": (
        f"{ENTETE_SVG}<style>.a{{fill:url(http://pirate.exemple/p.svg#g)}}</style>{RECT}</svg>"
    ),
    "import dans style": (
        f"{ENTETE_SVG}<style>@import 'http://pirate.exemple/s.css';</style>{RECT}</svg>"
    ),
    "url externe dans attribut style": (
        f"{ENTETE_SVG}<rect width='10' height='10'"
        f" style='fill:url(http://pirate.exemple/p.svg#g)'/>{RECT}</svg>"
    ),
    "doctype": f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY e "x">]>{ENTETE_SVG}{RECT}</svg>',
    "entity": f'<!DOCTYPE svg [<!ENTITY e SYSTEM "file:///etc/passwd">]>{ENTETE_SVG}&e;</svg>',
    "racine html": f"<html><body>{ENTETE_SVG}{RECT}</svg></body></html>",
    # Hors de la liste d'autorisation : une liste noire laisserait passer ces cas.
    "animate": (
        f"{ENTETE_SVG}<rect width='10' height='10'>"
        "<animate attributeName='href' to='http://pirate.exemple/x'/></rect></svg>"
    ),
    "set": f"{ENTETE_SVG}<rect width='10' height='10'><set attributeName='x' to='5'/></rect></svg>",
    "animateTransform": (
        f"{ENTETE_SVG}<g><animateTransform attributeName='transform' type='rotate'"
        " from='0' to='360' dur='1s'/></g></svg>"
    ),
    "lien a": f"{ENTETE_SVG}<a href='#haut'>{RECT}</a></svg>",
    "élément inconnu": f"{ENTETE_SVG}<handler type='text/ecmascript'>x</handler>{RECT}</svg>",
    "script en majuscules": f"{ENTETE_SVG}<SCRIPT>alert(1)</SCRIPT>{RECT}</svg>",
    "élément html:meta": (
        ENTETE_SVG.replace("<svg ", f"<svg {ESPACE_HTML} ")
        + f"<html:meta http-equiv='refresh' content='0;url=http://pirate.exemple/'/>{RECT}</svg>"
    ),
    "rect d'un autre espace de noms": (
        ENTETE_SVG.replace("<svg ", f"<svg {ESPACE_HTML} ") + f"<html:rect/>{RECT}</svg>"
    ),
    "image-set dans style": (
        f"{ENTETE_SVG}<style>.a{{fill:image-set('http://pirate.exemple/p.png' 1x)}}</style>"
        f"{RECT}</svg>"
    ),
    "image-set dans attribut": (
        f"{ENTETE_SVG}<rect width='10' height='10'"
        f" style=\"background:-webkit-image-set('http://pirate.exemple/p.png' 1x)\"/></svg>"
    ),
    "xml:base": (
        ENTETE_SVG.replace("<svg ", '<svg xml:base="http://pirate.exemple/" ')
        + "<use href='#forme'/></svg>"
    ),
}
# Références internes seulement (dégradés `href="#…"`, `url(#…)` dans un style).
SVG_INERTE = (
    f"{ENTETE_SVG}<defs><linearGradient id='degrade'><stop offset='0' stop-color='#0B3D91'/>"
    "</linearGradient><rect id='forme' width='10' height='10'/></defs>"
    "<style>.a{fill:url(#degrade)} .b{stroke:#F2A900}</style>"
    "<rect class='a' width='400' height='120'/>"
    "<linearGradient id='b' href='#degrade'/><linearGradient id='c' xlink:href='#degrade'/>"
    "</svg>"
)
SVG_INERTE_RICHE = (
    f"{ENTETE_SVG}<title>Acme</title><desc>Logo</desc><defs>"
    "<filter id='flou'><feGaussianBlur stdDeviation='2'/><feOffset dx='1' dy='1'/></filter>"
    "<clipPath id='coupe'><circle cx='60' cy='60' r='50'/></clipPath>"
    "<mask id='masque'><ellipse cx='60' cy='60' rx='50' ry='30' fill='#fff'/></mask>"
    "<radialGradient id='rond'><stop offset='1' stop-color='#F2A900'/></radialGradient>"
    "</defs><g clip-path='url(#coupe)' filter='url(#flou)' mask='url(#masque)'>"
    "<path d='M0 0L10 10' stroke='#0B3D91'/><polygon points='0,0 10,0 5,8' fill='url(#rond)'/>"
    "<line x1='0' y1='0' x2='9' y2='9'/><polyline points='0,0 4,4 8,0'/></g>"
    "<text x='10' y='100' xml:space='preserve'>Acme <tspan font-weight='700'>SA</tspan></text>"
    "</svg>"
)


def _png(largeur: int = 400, hauteur: int = 120) -> bytes:
    def bloc(nature: bytes, donnees: bytes) -> bytes:
        crc = zlib.crc32(nature + donnees) & 0xFFFFFFFF
        return struct.pack(">I", len(donnees)) + nature + donnees + struct.pack(">I", crc)

    ligne = b"\x00" + b"\x0b\x3d\x91" * largeur
    return (
        b"\x89PNG\r\n\x1a\n"
        + bloc(b"IHDR", struct.pack(">IIBBBBB", largeur, hauteur, 8, 2, 0, 0, 0))
        + bloc(b"IDAT", zlib.compress(ligne * hauteur))
        + bloc(b"IEND", b"")
    )


@pytest.fixture
def projet_marque(projet):
    """Projet dont la marque est déjà enregistrée (le logo l'exige, spec 03)."""
    reussite(_composer(projet, ROLES))
    return projet


def test_svg_inerte_n_accepte_que_le_dessin_statique_aux_references_internes():
    # Bug attrapé : contrôle par liste noire (animation, élément inconnu ou d'un autre espace de
    # noms, `image-set(`, `xml:base` passent), DOCTYPE lu par l'analyseur ; ou garde trop large
    # (tout `href`, tout `url(` ou tout `<style>` refusé, filtre ou masque refusés).
    for cas, svg in SVG_ACTIFS.items():
        assert ml.svg_inerte(svg.encode()) is False, cas
    assert ml.svg_inerte(SVG_INERTE.encode()) is True
    assert ml.svg_inerte(SVG_INERTE_RICHE.encode()) is True


def test_le_logo_par_adresse_refuse_sans_rien_demander_ni_ecrire(projet):
    # Bug attrapé : logo écrit sans marque (spec 03) ; adresse lue sans la garde de
    # `telecharger` ; page HTML enregistrée comme logo ; SVG actif passé à `definir_logo`.
    toile = Toile({ADRESSE_LOGO: reponse(LOGO_SVG, "image/svg+xml")})
    avant = fichiers(projet.racine)
    assert "marque" in echec(_logo(projet, toile)).lower()
    assert fichiers(projet.racine) == avant

    reussite(_composer(projet, ROLES))
    avant = fichiers(projet.racine)
    prive = Toile({ADRESSE_LOGO: reponse(LOGO_SVG, "image/svg+xml")})
    echec(_logo(projet, prive, resolveur=Resolveur({"exemple.fr": ["10.0.0.1"]})))
    assert prive.demandes == []
    echec(_logo(projet, Toile({PAGE: reponse(HTML_PAGE)}), PAGE))
    actif = Toile({ADRESSE_LOGO: reponse(SVG_ACTIFS["script"], "image/svg+xml")})
    assert "contenu actif" in echec(_logo(projet, actif))
    illisible = Toile({ADRESSE_LOGO: reponse(SVG_ACTIFS["racine html"], "image/svg+xml")})
    assert "contenu actif" in echec(_logo(projet, illisible))
    assert fichiers(projet.racine) == avant


def test_le_logo_par_adresse_enregistre_un_svg_ou_un_png_et_rend_marque_et_avertissements(
    projet_marque,
):
    # Bug attrapé : réponse d'une autre forme que celle de `definir_logo` ; contrôle du SVG
    # appliqué à un PNG (illisible en XML, donc refusé).
    dossier = projet_marque.dossier / "marque"
    toile = Toile({ADRESSE_LOGO: reponse(LOGO_SVG, "image/svg+xml")})

    resultat = reussite(_logo(projet_marque, toile))

    assert set(resultat) == {"marque", "avertissements"}
    assert (dossier / resultat["marque"]["logo"]["light"]).read_bytes() == LOGO_SVG

    png = _png()
    adresse_png = "https://exemple.fr/img/logo-acme.png"
    resultat = reussite(
        _logo(projet_marque, Toile({adresse_png: reponse(png, "image/png")}), adresse_png)
    )
    assert (dossier / resultat["marque"]["logo"]["light"]).read_bytes() == png

    resultat = reussite(
        _logo(projet_marque, Toile({ADRESSE_LOGO: reponse(SVG_INERTE.encode(), "image/svg+xml")}))
    )
    assert (dossier / resultat["marque"]["logo"]["light"]).read_bytes() == SVG_INERTE.encode()


def _logo_riche(projet, corps: bytes, type_: str = "image/svg+xml", adresse: str = ADRESSE_LOGO):
    toile = Toile({adresse: reponse(corps, type_)})
    return graphe(projet, toile).invoke(
        {"action": "definir_logo_depuis_adresse", "projet": projet.id, "adresse": adresse}
    )


def test_un_svg_statique_riche_lu_depuis_une_adresse_est_accepte(projet_marque):
    # Bug attrapé : liste d'autorisation trop courte, qui refuse un logo ordinaire (filtre,
    # masque, découpe, texte, titre).
    resultat = reussite(_logo_riche(projet_marque, SVG_INERTE_RICHE.encode()))

    chemin = projet_marque.dossier / "marque" / resultat["marque"]["logo"]["light"]
    assert chemin.read_bytes() == SVG_INERTE_RICHE.encode()
