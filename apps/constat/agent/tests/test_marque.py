"""Marque du projet (spec 03, contrôle et palette de la spec 55) : conversion d'un fichier design,
dépôt de la marque et du logo, contrôle en Python, palette des séries, habillage d'un support.

Les fonctions passent par leur interface publique (`marque`, `projets`, graphe `projet`,
`supports.composer`). Un refus n'écrit rien : chaque refus compare un instantané du disque.
"""

import base64
import contextlib
import copy
import json
import re
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Any

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from constat import config, marque, projets
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet, avec_palette

# Fichier design valide (contrastes suffisants, aucun avertissement).
DESIGN = """\
---
version: alpha
name: Acme
description: Marque de test.
colors:
  primary: "#0B3D91"
  ink: "#1A1A1A"
  canvas: "#FFFFFF"
  accent: "#F2A900"
typography:
  caption:
    fontFamily: Inter, sans-serif
    fontSize: 12px
  headline-lg:
    fontFamily: "'Montserrat', Arial, sans-serif"
    fontSize: 32px
  body-md:
    fontFamily: '"Inter", system-ui, sans-serif'
    fontSize: 16px
---

# Acme

Le corps du fichier est du texte libre : il est ignoré.
"""

MARQUE_ATTENDUE: dict[str, Any] = {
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
MARQUE_JSON: dict[str, Any] = {
    "name": "Acme",
    "isDark": False,
    "colors": {
        "primary": "#0B3D91",
        "accent": "#F2A900",
        "text": "#1A1A1A",
        "background": "#FFFFFF",
    },
    "fonts": {"heading": "Montserrat", "body": "Inter"},
}
# Primaire rouge : proche de la couleur « défavorable » des graphiques, donc un avertissement.
MARQUE_AVERTIE = {**MARQUE_JSON, "colors": {**MARQUE_JSON["colors"], "primary": "#E5484D"}}

LOGO_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="120" viewBox="0 0 400 120">'
    b'<rect width="400" height="120" fill="#0B3D91"/></svg>'
)
PETIT_LOGO = LOGO_SVG.replace(b'width="400" height="120"', b'width="40" height="12"', 1)
LOGO_SVG_ACTIF = LOGO_SVG.replace(b"<rect", b"<script>alert(1)</script><rect", 1)

DEMANDE: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€, premier trimestre 2026",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris fait 420, loin devant Lille.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA reste stable",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}

RE_HEX = re.compile(r"#[0-9A-F]{6}")


# --- Outils -------------------------------------------------------------------------------------


def design(couleurs: str, typographie: str | None = None, entete: str = "name: Test\n") -> str:
    """Un petit fichier design : `couleurs` et `typographie` sont des blocs YAML indentés."""
    if typographie is None:
        typographie = "  headline-lg:\n    fontFamily: Montserrat, sans-serif\n"
    return f"---\n{entete}colors:\n{couleurs}typography:\n{typographie}---\n\nCorps.\n"


def b64(contenu: bytes) -> str:
    return base64.b64encode(contenu).decode("ascii")


def json_octets(donnees: dict[str, Any]) -> bytes:
    return json.dumps(donnees).encode("utf-8")


def fichiers(dossier: Path) -> dict[str, bytes]:
    """Instantané de tous les fichiers sous `dossier` : chemin relatif -> contenu."""
    if not dossier.exists():
        return {}
    return {
        str(p.relative_to(dossier)): p.read_bytes()
        for p in sorted(dossier.rglob("*"))
        if p.is_file()
    }


def lire_json(chemin: Path) -> Any:
    return json.loads(chemin.read_text(encoding="utf-8"))


def sans_chemin(texte: str, racine: Path) -> bool:
    """Aucun chemin du poste (dossier des données, dossier temporaire, dossier personnel)."""
    dossiers = (racine, Path(tempfile.gettempdir()), Path.home())
    return all(c not in texte for d in dossiers for c in {str(d), str(d.resolve())})


def _luminance(couleur: str) -> float:
    def lineaire(deux: str) -> float:
        c = int(deux, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lineaire(couleur[i : i + 2]) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a: str, b: str) -> float:
    """Rapport de contraste WCAG 2, recalculé ici pour ne pas juger le code par lui-même."""
    claire, sombre = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (claire + 0.05) / (sombre + 0.05)


# Marque saine pour `controler` (acceptée sans avertissement) : chaque refus n'y change qu'un défaut.
COULEURS_SAINES = {
    "primary": "#2D2D2D",
    "text": "#1A1A1A",
    "background": "#FFFFFF",
    "accent": "#6B3FA0",
}
SVG_SAIN = (
    '{prologue}<svg xmlns="http://www.w3.org/2000/svg" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 100"{attributs}>'
    '<defs><linearGradient id="a"><stop offset="0" stop-color="#2D2D2D"/></linearGradient>'
    '<linearGradient id="b" href="#a"/><linearGradient id="c" xlink:href="#a"/></defs>'
    '<rect id="r" width="100" height="100" fill="#2D2D2D"/>{contenu}</svg>'
)


def marque_saine(logo: str | None = None, **couleurs: str) -> dict[str, Any]:
    entree: dict[str, Any] = {
        "name": "Acme",
        "isDark": False,
        "colors": {**COULEURS_SAINES, **couleurs},
        "fonts": {"heading": "Inter", "body": "Inter"},
    }
    if logo is not None:
        entree["logo"] = {"light": logo}
    return entree


def svg(prologue: str = "", attributs: str = "", contenu: str = "") -> bytes:
    return SVG_SAIN.format(prologue=prologue, attributs=attributs, contenu=contenu).encode()


def _bloc(type_: bytes, donnees: bytes) -> bytes:
    crc = zlib.crc32(type_ + donnees) & 0xFFFFFFFF
    return struct.pack(">I", len(donnees)) + type_ + donnees + struct.pack(">I", crc)


def png(largeur: int, hauteur: int, taille: int | None = None) -> bytes:
    """Un vrai PNG, complété par un bloc `tEXt` jusqu'à `taille` octets si elle est donnée."""
    ihdr = struct.pack(">IIBBBBB", largeur, hauteur, 8, 2, 0, 0, 0)
    brut = b"".join(b"\x00" + b"\x00\x00\x00" * largeur for _ in range(hauteur))
    debut = b"\x89PNG\r\n\x1a\n" + _bloc(b"IHDR", ihdr) + _bloc(b"IDAT", zlib.compress(brut))
    fin = _bloc(b"IEND", b"")
    if taille is None:
        return debut + fin
    remplissage = taille - len(debut) - len(fin) - 12 - len(b"Comment\x00")
    sortie = debut + _bloc(b"tEXt", b"Comment\x00" + b"x" * remplissage) + fin
    assert len(sortie) == taille
    return sortie


def controler_logo(dossier: Path, nom: str, contenu: bytes) -> list[str]:
    (dossier / nom).write_bytes(contenu)
    return marque.controler(marque_saine(logo=nom), dossier)


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def echec(sortie: dict[str, Any]) -> str:
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str) and sortie["erreur"].strip()
    return sortie["erreur"]


# --- Conversion d'un fichier design -------------------------------------------------------------


def test_convertir_design_lit_l_en_tete_seul_et_ignore_le_corps():
    # Bug attrapé : couper au dernier séparateur lit le faux en-tête du corps.
    piege = '\n---\nname: Piege\ncolors:\n  primary: "#FF0000"\n---\n'

    assert marque.convertir_design(DESIGN) == MARQUE_ATTENDUE
    assert marque.convertir_design(DESIGN + piege) == MARQUE_ATTENDUE
    assert marque.convertir_design(design('  primary: "#0B3D91"\n', entete=""))["name"] == "Marque"


@pytest.mark.parametrize(
    ("couleurs", "role", "attendu"),
    [
        ('  foreground: "#333333"\n  text: "#222222"\n', "text", "#222222"),
        (
            '  foreground: "#333333"\n  on-background: "#444444"\n  on-surface: "#555555"\n',
            "text",
            "#555555",
        ),
        ('  canvas: "#FFFFFF"\n', "text", "#0B3D91"),
        ('  ink: "rgb(10, 10, 10)"\n  text: "#222222"\n', "text", "#222222"),
        ('  ink: "#1a1a1a"\n', "text", "#1A1A1A"),
        ('  ink: "#1A1A1A"\n', "background", "#FFFFFF"),
        ('  surface: "#EEEEEE"\n  background: "#F5F5F5"\n', "background", "#F5F5F5"),
        ('  canvas: white\n  background: "#F5F5F5"\n', "background", "#F5F5F5"),
        ('  tertiary: "#00AA00"\n  link: "#0070F3"\n', "accent", "#0070F3"),
        ('  ink: "#1A1A1A"\n', "accent", None),
    ],
    ids=[
        "text-avant-foreground",
        "on-surface-avant-on-background-avant-foreground",
        "sans-texte-la-primaire",
        "rgb-ignoree",
        "courte-normalisee",
        "sans-fond-blanc",
        "background-avant-surface",
        "nommee-ignoree",
        "link-avant-tertiary",
        "sans-accent",
    ],
)
def test_chaque_role_de_couleur_prend_la_premiere_cle_lisible_dans_l_ordre(couleurs, role, attendu):
    # Bug attrapé : ordre des clés de repli faux, couleur `rgb()` ou nommée acceptée, couleur
    # courte non normalisée, ou accent inventé.
    lues = marque.convertir_design(design('  primary: "#0B3D91"\n' + couleurs))["colors"]

    assert lues.get(role) == attendu


@example(chiffres="abc")
@example(chiffres="0b3D91")
@given(chiffres=st.text(alphabet="0123456789abcdefABCDEF", min_size=1, max_size=8))
def test_une_couleur_est_lue_en_six_chiffres_majuscules_ou_refusee(chiffres):
    # Règle : `#RGB` ou `#RRGGBB`, rendue `#RRGGBB` majuscules ; toute autre longueur refusée
    # (une primaire illisible refuse le fichier).
    texte = design(f'  primary: "#{chiffres}"\n')
    if len(chiffres) in (3, 6):
        attendu = "#" + ("".join(c * 2 for c in chiffres) if len(chiffres) == 3 else chiffres)
        assert marque.convertir_design(texte)["colors"]["primary"] == attendu.upper()
    else:
        with pytest.raises(ErreurProjet, match="primary"):
            marque.convertir_design(texte)


def test_is_dark_suit_la_luminance_relative_du_fond_au_seuil():
    # Bug attrapé : seuil de luminance faux ou mode sombre lu ailleurs que sur le fond.
    for fond, sombre in (("#5A5A5A", True), ("#767676", False)):  # luminances 0,10 et 0,181
        texte = design(f'  primary: "#0B3D91"\n  ink: "#FFFFFF"\n  canvas: "{fond}"\n')
        assert marque.convertir_design(texte)["isDark"] is sombre, fond
    assert marque.convertir_design(design('  primary: "#0B3D91"\n'))["isDark"] is False


def test_les_polices_viennent_des_entrees_de_titre_et_de_corps_avec_leurs_replis():
    # Bug attrapé : clé de titre non reconnue, repli du corps ou des titres faux, guillemets gardés.
    cas = [
        (
            "  headline-lg:\n    fontFamily: Montserrat, sans-serif\n  caption:\n    fontFamily: Inter\n",
            {"heading": "Montserrat", "body": "Montserrat"},
        ),
        (
            "  caption:\n    fontFamily: Roboto, sans-serif\n  body-md:\n    fontFamily: Inter\n",
            {"heading": "Roboto", "body": "Inter"},
        ),
        (
            "  display-xl:\n    fontFamily: \"'Playfair Display', Georgia, serif\"\n"
            "  body-md:\n    fontFamily: '\"Source Sans 3\", Arial'\n",
            {"heading": "Playfair Display", "body": "Source Sans 3"},
        ),
    ]
    for cle in ("display-xl", "headline-md", "heading-1", "h1"):
        typo = f"  caption:\n    fontFamily: Roboto\n  {cle}:\n    fontFamily: Montserrat\n"
        cas.append((typo, {"heading": "Montserrat", "body": "Montserrat"}))

    for typo, attendu in cas:
        assert marque.convertir_design(design('  primary: "#0B3D91"\n', typo))["fonts"] == attendu


@pytest.mark.parametrize(
    ("texte", "mot"),
    [
        ("# Acme\n\ncolors: primary #0B3D91\n", "en-tête"),
        ('---\nname: [Acme\ncolors:\n  primary: "#0B3D91"\n---\n', "yaml"),
        (design('  ink: "#1A1A1A"\n'), "primary"),
        ("---\nname: Acme\n---\n", "primary"),
    ],
    ids=["sans-en-tete", "yaml-invalide", "sans-primaire", "sans-colors"],
)
def test_un_fichier_design_illisible_ou_sans_primaire_est_refuse_en_le_disant(texte, mot):
    with pytest.raises(ErreurProjet) as erreur:
        marque.convertir_design(texte)

    assert mot in str(erreur.value).lower()


# --- definir_marque -----------------------------------------------------------------------------


def test_definir_marque_ecrit_marque_json_garde_la_source_et_ouvrir_la_rend(projet):
    dossier = projet.dossier / "marque"

    resultat = projets.definir_marque(projet.racine, projet.id, "DESIGN.md", DESIGN.encode())

    assert resultat == {"marque": avec_palette(MARQUE_ATTENDUE), "avertissements": []}
    assert lire_json(dossier / "marque.json") == MARQUE_ATTENDUE
    assert (dossier / "source.md").read_bytes() == DESIGN.encode()
    ouverte = projets.ouvrir_projet(projet.racine, projet.id)["marque"]
    assert ouverte == avec_palette(MARQUE_ATTENDUE)


def test_un_marque_json_est_enregistre_tel_quel(projet):
    dossier = projet.dossier / "marque"

    resultat = projets.definir_marque(
        projet.racine, projet.id, "marque.json", json_octets(MARQUE_JSON)
    )

    assert resultat == {"marque": avec_palette(MARQUE_JSON), "avertissements": []}
    assert lire_json(dossier / "marque.json") == MARQUE_JSON
    assert (dossier / "source.json").read_bytes() == json_octets(MARQUE_JSON)


def test_le_plafond_du_fichier_de_marque_accepte_sa_borne_et_refuse_l_octet_suivant(
    projet, monkeypatch
):
    monkeypatch.setattr(config, "MAX_MARQUE_KO", 1)
    pile = (DESIGN + "x" * (1024 - len(DESIGN.encode()))).encode()
    assert len(pile) == 1024
    avant = fichiers(projet.racine)

    with pytest.raises(ErreurProjet) as erreur:
        projets.definir_marque(projet.racine, projet.id, "DESIGN.md", pile + b"x")

    assert str(erreur.value).strip()
    assert fichiers(projet.racine) == avant
    resultat = projets.definir_marque(projet.racine, projet.id, "DESIGN.md", pile)
    assert resultat["marque"] == avec_palette(MARQUE_ATTENDUE)


def test_un_fichier_de_marque_refuse_n_ecrit_rien_et_ne_cite_aucun_chemin(projet):
    # Bug attrapé : refus qui écrit déjà `marque/`, ou qui cite le fichier contrôlé (R17).
    cas: list[tuple[str, bytes, str | None]] = [
        ("marque.txt", DESIGN.encode(), None),
        ("DESIGN", DESIGN.encode(), None),
        ("DESIGN.md", b"", None),
        ("DESIGN.md", b"# Acme, sans en-tete\n", "en-tête"),
        ("marque.json", b"pas du json", None),
        (
            "marque.json",
            json_octets({"name": "Acme", "colors": {"primary": "#0B3D91"}}),
            "colors.text",
        ),
        ("marque.json", json_octets(marque_saine(text="#CCCCCC")), "colors.text"),
        (
            "marque.json",
            json_octets({"name": "Acme", "colors": {"primary": "pas-une-couleur"}}),
            "colors.primary",
        ),
    ]
    avant = fichiers(projet.racine)

    for nom, contenu, fragment in cas:
        with pytest.raises(ErreurProjet) as erreur:
            projets.definir_marque(projet.racine, projet.id, nom, contenu)
        texte = str(erreur.value)
        assert texte.strip(), nom
        if fragment:
            assert fragment in texte, (nom, texte)
        assert sans_chemin(texte, projet.racine), texte
        assert fichiers(projet.racine) == avant, nom
    assert not (projet.dossier / "marque").exists()


def test_definir_marque_sur_un_projet_inconnu_est_refuse(projet):
    with pytest.raises(ErreurProjet):
        projets.definir_marque(projet.racine, "inconnu", "DESIGN.md", DESIGN.encode())

    assert not (projet.racine / "projets" / "inconnu").exists()


def test_une_marque_refusee_laisse_la_marque_existante_intacte(projet):
    projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(MARQUE_JSON))
    avant = fichiers(projet.racine)
    peu_contrastee = {**MARQUE_JSON, "colors": {**MARQUE_JSON["colors"], "text": "#CCCCCC"}}

    with pytest.raises(ErreurProjet):
        projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(peu_contrastee))

    assert fichiers(projet.racine) == avant


def test_un_contraste_insuffisant_est_refuse_en_nommant_la_couleur_et_le_seuil(projet):
    # Bug attrapé : le refus ne dit ni la couleur en cause ni le seuil à atteindre (spec 55).
    peu_contrastee = {**MARQUE_JSON, "colors": {**MARQUE_JSON["colors"], "text": "#CCCCCC"}}
    avant = fichiers(projet.racine)

    with pytest.raises(ErreurProjet) as erreur:
        projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(peu_contrastee))

    texte = str(erreur.value)
    assert "contraste" in texte.lower()
    assert "colors.text" in texte
    assert "4.5" in texte
    assert fichiers(projet.racine) == avant


def test_une_nouvelle_marque_remplace_l_ancienne_et_garde_le_logo_deja_depose(projet):
    # Bug attrapé : le logo est perdu au remplacement, ou le champ `logo` d'un `marque.json`
    # déposé (un chemin du poste) remplace la référence au logo déposé (R7).
    dossier = projet.dossier / "marque"
    ancienne = {**MARQUE_JSON, "name": "Ancienne"}
    projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(ancienne))
    projets.definir_logo(projet.racine, projet.id, "logo.svg", LOGO_SVG)

    resultat = projets.definir_marque(projet.racine, projet.id, "DESIGN.md", DESIGN.encode())

    assert resultat["marque"]["name"] == "Acme"
    assert resultat["marque"]["colors"] == MARQUE_ATTENDUE["colors"]
    ecrite = lire_json(dossier / "marque.json")
    assert ecrite["fonts"] == MARQUE_ATTENDUE["fonts"]
    assert (dossier / "logo.svg").read_bytes() == LOGO_SVG

    deposee = {**MARQUE_JSON, "name": "Nouvelle", "logo": {"light": "/etc/passwd"}}
    resultat = marque.definir_marque(projet.racine, projet.id, "marque.json", json_octets(deposee))

    ecrite = lire_json(dossier / "marque.json")
    assert ecrite["name"] == "Nouvelle"
    assert (dossier / ecrite["logo"]["light"]).resolve() == (dossier / "logo.svg").resolve()
    assert resultat["marque"] == ecrite
    assert "/etc/passwd" not in json.dumps(ecrite)


def test_le_champ_logo_d_un_marque_json_depose_est_retire(projet):
    # Bug attrapé : un chemin déposé dans `logo` viserait n'importe quel fichier du poste (R7).
    deposee = {**MARQUE_JSON, "logo": {"light": "/etc/passwd"}}

    resultat = marque.definir_marque(projet.racine, projet.id, "marque.json", json_octets(deposee))

    assert "logo" not in resultat["marque"]
    assert lire_json(projet.dossier / "marque" / "marque.json") == MARQUE_JSON


def test_un_nom_de_fichier_avec_chemin_n_ecrit_rien_hors_de_marque(projet):
    # Le nom déposé ne sert qu'à lire l'extension : `../../../../evil.md` depuis `marque/`
    # viserait le parent de la racine.
    def hors_marque() -> dict[str, bytes]:
        prefixe = f"projets/{projet.id}/marque/"
        return {c: o for c, o in fichiers(projet.racine).items() if not c.startswith(prefixe)}

    avant = hors_marque()
    for nom, contenu in (
        ("../../../../evil.md", DESIGN.encode()),
        ("../evil.json", json_octets(MARQUE_JSON)),
    ):
        with contextlib.suppress(ErreurProjet):
            projets.definir_marque(projet.racine, projet.id, nom, contenu)
    with contextlib.suppress(ErreurProjet):
        projets.definir_logo(projet.racine, projet.id, "../../logo.svg", LOGO_SVG)

    assert hors_marque() == avant
    assert not (projet.racine.parent / "evil.md").exists()
    assert not (projet.racine.parent / "logo.svg").exists()


# --- definir_logo -------------------------------------------------------------------------------


def test_definir_logo_sans_marque_est_refuse(projet):
    avant = fichiers(projet.racine)

    with pytest.raises(ErreurProjet) as erreur:
        projets.definir_logo(projet.racine, projet.id, "logo.svg", LOGO_SVG)

    assert "marque" in str(erreur.value).lower()
    assert fichiers(projet.racine) == avant


def test_definir_logo_enregistre_le_svg_et_renseigne_logo_light(projet):
    dossier = projet.dossier / "marque"
    projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(MARQUE_JSON))

    resultat = projets.definir_logo(projet.racine, projet.id, "logo.svg", LOGO_SVG)

    assert (dossier / "logo.svg").read_bytes() == LOGO_SVG
    assert resultat["avertissements"] == []
    ecrite = lire_json(dossier / "marque.json")
    assert ecrite == resultat["marque"]
    assert (dossier / ecrite["logo"]["light"]).resolve() == (dossier / "logo.svg").resolve()
    assert {k: v for k, v in ecrite.items() if k != "logo"} == MARQUE_JSON


def test_un_logo_refuse_ne_change_rien(projet, monkeypatch):
    # Bug attrapé : extension, taille ou contenu actif non contrôlés ; ou refus qui écrit déjà.
    projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(MARQUE_JSON))
    monkeypatch.setattr(config, "MAX_LOGO_KO", 1)
    gros = LOGO_SVG.replace(b"</svg>", b"<!--" + b"x" * 2000 + b"--></svg>")
    avant = fichiers(projet.racine)

    for nom, contenu, fragment in (
        ("logo.jpg", LOGO_SVG, None),
        ("logo", LOGO_SVG, None),
        ("logo.svg", b"", None),
        ("logo.svg", gros, None),
        ("logo.svg", LOGO_SVG_ACTIF, "script"),
    ):
        with pytest.raises(ErreurProjet) as erreur:
            projets.definir_logo(projet.racine, projet.id, nom, contenu)
        assert str(erreur.value).strip(), nom
        if fragment:
            assert fragment in str(erreur.value)
        assert fichiers(projet.racine) == avant, nom
    assert "logo" not in lire_json(projet.dossier / "marque" / "marque.json")


def test_un_png_illisible_est_refuse_sans_rien_changer(projet):
    # Bug attrapé : un fichier `.png` qui n'est pas une image PNG est accepté, ou son refus écrit.
    projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(MARQUE_JSON))
    avant = fichiers(projet.racine)

    with pytest.raises(ErreurProjet) as erreur:
        projets.definir_logo(projet.racine, projet.id, "logo.png", b"ceci n'est pas un png")

    assert "PNG" in str(erreur.value)
    assert fichiers(projet.racine) == avant


def test_un_petit_logo_est_enregistre_et_son_avertissement_renvoye(projet):
    # Bug attrapé : un avertissement (spec 55 : petit logo) bloque l'enregistrement du logo.
    dossier = projet.dossier / "marque"
    projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(MARQUE_JSON))

    resultat = projets.definir_logo(projet.racine, projet.id, "logo.svg", PETIT_LOGO)

    assert len(resultat["avertissements"]) == 1
    assert "logo" in json.dumps(resultat["avertissements"], ensure_ascii=False)
    assert (dossier / "logo.svg").read_bytes() == PETIT_LOGO
    assert "logo" in lire_json(dossier / "marque.json")


def test_definir_marque_controle_en_python_sans_lancer_de_sous_processus(projet, monkeypatch):
    # Bug attrapé : le contrôle de la marque passe par une commande externe (décision 0016).
    import subprocess

    def interdit(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("un sous-processus a été lancé pour contrôler la marque")

    monkeypatch.setattr(subprocess, "run", interdit)
    monkeypatch.setattr(subprocess, "Popen", interdit)

    resultat = projets.definir_marque(
        projet.racine, projet.id, "marque.json", json_octets(marque_saine())
    )

    assert resultat["avertissements"] == []
    assert (projet.dossier / "marque" / "marque.json").is_file()


def test_le_graphe_refuse_un_svg_avec_script_depose_par_l_utilisateur(projet):
    # Spec 55 : `marque.controler` refuse un SVG qui porte `script`, déposé ou lu.
    graphe = build_graphe_projet(projet.racine)
    projets.definir_marque(projet.racine, projet.id, "marque.json", json_octets(MARQUE_JSON))
    avant = fichiers(projet.racine)

    erreur = echec(
        graphe.invoke(
            {
                "action": "definir_logo",
                "projet": projet.id,
                "nom_fichier": "logo.svg",
                "contenu_b64": b64(LOGO_SVG_ACTIF),
            }
        )
    )

    assert "script" in erreur
    assert fichiers(projet.racine) == avant


def test_les_avertissements_de_marque_et_de_logo_ne_citent_aucun_chemin(projet):
    # Bug attrapé : un avertissement (ou la sortie du graphe) cite le dossier temporaire du
    # contrôle ou le dossier des données (R7).
    resultat = marque.definir_marque(
        projet.racine, projet.id, "marque.json", json_octets(MARQUE_AVERTIE)
    )
    texte = json.dumps(resultat["avertissements"], ensure_ascii=False)
    assert resultat["avertissements"] != []
    assert "colors.primary" in texte
    assert sans_chemin(texte, projet.racine), texte

    resultat = marque.definir_logo(projet.racine, projet.id, "logo.svg", PETIT_LOGO)
    texte = json.dumps(resultat["avertissements"], ensure_ascii=False)
    assert resultat["avertissements"] != []
    assert "logo" in texte
    assert sans_chemin(texte, projet.racine), texte

    sortie = build_graphe_projet(projet.racine).invoke(
        {
            "action": "definir_marque",
            "projet": projet.id,
            "nom_fichier": "marque.json",
            "contenu_b64": b64(json_octets(MARQUE_AVERTIE)),
        }
    )
    assert reussite(sortie)["avertissements"] != []
    texte = json.dumps(sortie, ensure_ascii=False, default=str)
    assert sans_chemin(texte, projet.racine), texte


# --- Graphe `projet` ----------------------------------------------------------------------------


def test_le_graphe_definit_la_marque_et_le_logo_et_rend_la_palette_sans_l_ecrire(projet):
    # Bug attrapé : la palette n'apparaît qu'à la réouverture, ou elle est écrite dans
    # `marque.json` ; `ouvrir` ne relit pas le fichier.
    graphe = build_graphe_projet(projet.racine)
    dossier = projet.dossier / "marque"

    defini = reussite(
        graphe.invoke(
            {
                "action": "definir_marque",
                "projet": projet.id,
                "nom_fichier": "DESIGN.md",
                "contenu_b64": b64(DESIGN.encode()),
            }
        )
    )
    assert defini == {"marque": avec_palette(MARQUE_ATTENDUE), "avertissements": []}
    assert defini["marque"]["series"] == marque.palette(MARQUE_ATTENDUE)

    logo = reussite(
        graphe.invoke(
            {
                "action": "definir_logo",
                "projet": projet.id,
                "nom_fichier": "logo.svg",
                "contenu_b64": b64(LOGO_SVG),
            }
        )
    )
    assert logo["avertissements"] == []
    assert "logo" in logo["marque"]
    assert (dossier / "logo.svg").read_bytes() == LOGO_SVG

    ouvert = reussite(graphe.invoke({"action": "ouvrir", "projet": projet.id}))
    ecrite = lire_json(dossier / "marque.json")
    assert "series" not in ecrite
    assert ouvert["marque"] == avec_palette(ecrite)
    assert ouvert["marque"]["series"] == marque.palette(MARQUE_ATTENDUE)


# --- controler (spec 55) ------------------------------------------------------------------------


def test_une_marque_saine_passe_sans_refus_ni_avertissement(tmp_path):
    # Bug attrapé : `href="#id"` ou `xmlns` pris pour un lien externe, en-tête PNG mal lu, ou
    # contraste jugé contre un fond blanc supposé au lieu du fond de la marque.
    assert marque.controler(marque_saine(), tmp_path) == []
    assert controler_logo(tmp_path, "logo.svg", svg()) == []
    assert controler_logo(tmp_path, "logo.png", png(128, 128)) == []
    sombre = {
        **marque_saine(),
        "isDark": True,
        "colors": {"primary": "#D0D0D0", "text": "#F5F5F5", "background": "#111111"},
    }
    assert marque.controler(sombre, tmp_path) == []


@pytest.mark.parametrize(
    "invalide",
    [
        {"name": "Acme", "isDark": False},
        {**marque_saine(), "colors": {**COULEURS_SAINES, "primary": "bleu"}},
        {**marque_saine(), "isDark": "non"},
    ],
    ids=["sans-couleurs", "primaire-illisible", "isDark-non-booleen"],
)
def test_un_schema_invalide_est_refuse(tmp_path, invalide):
    # Bug attrapé : une marque sans couleur primaire (ou mal typée) casse tous les supports.
    with pytest.raises(ErreurProjet):
        marque.controler(invalide, tmp_path)


def test_les_seuils_de_contraste_sont_4_5_pour_le_texte_et_3_pour_la_primaire(tmp_path):
    # Bornes exactes de part et d'autre : seuil absent, échangé, ou formule de luminance fausse.
    assert contraste("#777777", "#FFFFFF") < 4.5 <= contraste("#767676", "#FFFFFF")
    assert contraste("#959595", "#FFFFFF") < 3 <= contraste("#949494", "#FFFFFF")
    assert marque.controler(marque_saine(text="#767676"), tmp_path) == []
    assert marque.controler(marque_saine(primary="#949494"), tmp_path) == []
    for refusee in (marque_saine(text="#777777"), marque_saine(primary="#959595")):
        with pytest.raises(ErreurProjet):
            marque.controler(refusee, tmp_path)


@given(gris=st.integers(min_value=0, max_value=255))
def test_un_texte_gris_est_refuse_exactement_sous_4_5_de_contraste(tmp_path_factory, gris):
    dossier = tmp_path_factory.getbasetemp()
    texte = f"#{gris:02X}{gris:02X}{gris:02X}"
    if contraste(texte, "#FFFFFF") < 4.5:
        with pytest.raises(ErreurProjet):
            marque.controler(marque_saine(text=texte), dossier)
    else:
        assert marque.controler(marque_saine(text=texte), dossier) == []


def test_une_police_est_acceptee_ou_refusee_selon_la_regle_commune(tmp_path):
    # Bug attrapé : « Söhne » refusé par `controler` alors que `marque_liens` le laisse passer ;
    # apostrophe, guillemet, point-virgule ou nom de plus de 60 caractères acceptés.
    def avec_police(police: str) -> dict[str, Any]:
        couleurs = {"primary": "#0B3D91", "text": "#1A1A1A", "background": "#FFFFFF"}
        return {"name": "Acme", "colors": couleurs, "fonts": {"heading": police, "body": "Inter"}}

    for police in ("Söhne", "Font_Name.v2", "Gotham Narrow-Bold", "Źródło 2", "x" * 60):
        assert marque.controler(avec_police(police), tmp_path) == [], police
    for police in ("O'Neil", 'Bad"Font', "A;B", "x" * 61, ""):
        with pytest.raises(ErreurProjet):
            marque.controler(avec_police(police), tmp_path)


LETTRES_CHIFFRES = st.characters(categories=("L", "Nd"))


@given(
    nom=st.text(alphabet=LETTRES_CHIFFRES | st.sampled_from(" _.-"), min_size=1, max_size=60),
    interdit=st.sampled_from("'\";{}<>:\n\\/()"),
)
def test_un_nom_de_police_n_admet_que_lettres_chiffres_espace_tiret_bas_point_et_tiret(
    nom, interdit
):
    assert marque.nom_de_police_valide(nom)
    assert not marque.nom_de_police_valide(nom[:30] + interdit + nom[30:])
    assert not marque.nom_de_police_valide(nom + "x" * (61 - len(nom)))


def test_un_logo_hors_format_ou_au_dela_du_plafond_est_refuse(tmp_path, monkeypatch):
    # Bug attrapé : format non contrôlé, ou borne de taille décalée d'un (`>=` au lieu de `>`).
    with pytest.raises(ErreurProjet):
        controler_logo(tmp_path, "logo.gif", b"GIF89a\x01\x00\x01\x00\x00\x00\x00;")
    monkeypatch.setattr(config, "MAX_LOGO_KO", 1)
    assert controler_logo(tmp_path, "logo.png", png(128, 128, taille=1024)) == []
    with pytest.raises(ErreurProjet):
        controler_logo(tmp_path, "logo.png", png(128, 128, taille=1025))


DOCTYPE = (
    '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
    '"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
)
SVG_DANGEREUX = {
    "doctype": svg(prologue=DOCTYPE),
    "entity": svg(contenu='<!-- <!ENTITY rire "rire"> -->'),
    "script": svg(contenu="<script>alert(1)</script>"),
    "script-prefixe": svg(
        contenu='<s:script xmlns:s="http://www.w3.org/2000/svg">alert(1)</s:script>'
    ),
    "foreignObject": svg(
        contenu='<foreignObject width="10" height="10">'
        '<p xmlns="http://www.w3.org/1999/xhtml">x</p></foreignObject>'
    ),
    "use": svg(contenu='<use href="#r"/>'),
    "animate": svg(
        contenu='<rect width="1" height="1"><animate attributeName="width" to="0" dur="1s"/></rect>'
    ),
    "object": svg(contenu='<object data="anim.swf"/>'),
    "embed": svg(contenu='<embed src="anim.swf"/>'),
    "attribut-onload": svg(attributs=' onload="alert(1)"'),
    "attribut-onclick": svg(contenu='<rect width="1" height="1" onclick="alert(1)"/>'),
    "javascript": svg(contenu='<rect width="1" height="1" class="javascript:alert(1)"/>'),
    "href-externe": svg(contenu='<linearGradient id="d" href="https://exemple.test/a.svg"/>'),
    "href-relatif": svg(contenu='<linearGradient id="d" href="autre.svg#a"/>'),
    "xlink-href-externe": svg(
        contenu='<linearGradient id="d" xlink:href="https://exemple.test/a.svg"/>'
    ),
    "url-attribut-style": svg(
        contenu='<rect width="1" height="1" style="fill:url(https://exemple.test/a.png)"/>'
    ),
    "url-element-style": svg(contenu="<style>rect{fill:url(https://exemple.test/a.png)}</style>"),
    # Une url externe à côté d'une référence interne `url(#…)` reste refusée.
    "attribut-mixte": svg(
        contenu='<rect width="1" height="1" style="fill:url(#a);stroke:url(https://exemple.test/b)"/>'
    ),
    "element-style-mixte": svg(
        contenu="<style>rect{fill:url(#a)} circle{fill:url(https://exemple.test/b.png)}</style>"
    ),
    "relatif-apres-interne": svg(
        contenu='<rect width="1" height="1" fill="url(#a) url(autre.svg#b)"/>'
    ),
    "commentaire": svg(contenu='<rect width="1" height="1" style="fill:url(/**/#a)"/>'),
}


def test_un_svg_actif_ou_qui_charge_une_ressource_est_refuse(tmp_path):
    # Bug attrapé : une forme de SVG actif acceptée (script exécuté, entité XML, pistage par une
    # adresse distante) ; `script-prefixe` attrape une comparaison sur le nom qualifié.
    for cas, contenu in SVG_DANGEREUX.items():
        with pytest.raises(ErreurProjet):
            controler_logo(tmp_path, "logo.svg", contenu)
            pytest.fail(f"SVG accepté : {cas}")


def test_une_reference_interne_url_diese_est_permise(tmp_path):
    # Bug attrapé : un logo à dégradé (`fill="url(#a)"`), forme courante d'un SVG exporté, refusé.
    for contenu in (
        '<rect width="1" height="1" fill="url(#a)"/>',
        '<rect width="1" height="1" style="fill:url(\'#a\')"/>',
        '<rect width="1" height="1" style="fill: url( &quot;#a&quot; )"/>',
        "<style>rect{fill:url(#a)} circle{stroke:URL(#a)}</style>",
    ):
        assert controler_logo(tmp_path, "logo.svg", svg(contenu=contenu)) == [], contenu


def test_une_couleur_proche_d_une_couleur_de_sens_avertit_une_fois(tmp_path):
    # Bug attrapé : une marque rouge acceptée sans mot, ses séries confondues avec « défavorable ».
    for couleurs in (
        {"primary": "#E5484D"},
        {"primary": "#EE0000"},
        {"accent": "#E5484D"},
        {"accent": "#0070F3"},
    ):
        assert contraste(couleurs.get("primary", COULEURS_SAINES["primary"]), "#FFFFFF") >= 3
        avertissements = marque.controler(marque_saine(**couleurs), tmp_path)
        assert len(avertissements) == 1, couleurs
        assert all(isinstance(a, str) and a for a in avertissements)


def test_un_petit_logo_avertit_au_seuil_de_64_pixels(tmp_path):
    # Bug attrapé : dimensions du PNG mal lues, borne décalée, ou un SVG sans dimensions
    # (vectoriel) pris pour un petit logo.
    for nom, contenu, attendus in (
        ("logo.png", png(32, 32), 1),
        ("logo.png", png(64, 64), 0),
        ("logo.svg", svg(attributs=' width="32" height="32"'), 1),
        ("logo.svg", svg(attributs=' width="128" height="128"'), 0),
        ("logo.svg", svg(), 0),
    ):
        assert len(controler_logo(tmp_path, nom, contenu)) == attendus, (nom, contenu[:40])


# --- palette (spec 55) --------------------------------------------------------------------------

CLAIRE = {"primary": "#2D2D2D", "text": "#1A1A1A", "background": "#FFFFFF", "accent": "#6B3FA0"}
SOMBRE = {"primary": "#C6A0F6", "text": "#EEEEEE", "background": "#111111", "accent": "#7FD1B9"}
LIMITE = {"primary": "#949494", "text": "#1A1A1A", "background": "#FFFFFF", "accent": "#6B3FA0"}


def _accent_distinct(couleurs: dict[str, str]) -> bool:
    """Spec 88 : l'accent n'est la série 2 que s'il se distingue de la primaire."""
    primaire, accent = couleurs["primary"], couleurs["accent"]
    return (
        marque.ecart(primaire, accent) >= config.MIN_ECART_SERIES
        and marque.ecart_daltonisme(primaire, accent) >= config.MIN_ECART_SERIES_DALTONISME
    )


def verifier_palette(couleurs: dict[str, str], sombre: bool, distinctes: bool = True) -> None:
    """Cinq séries `#RRGGBB` (distinctes si `distinctes`), la primaire puis l'accent s'il se
    distingue d'elle, toutes à 3:1 sur le fond."""
    series = marque.palette({"name": "Acme", "isDark": sombre, "colors": couleurs})
    assert len(series) == 5, series
    assert all(RE_HEX.fullmatch(s) for s in series), series
    if distinctes:
        assert len(set(series)) == 5, series
    assert series[0] == couleurs["primary"]
    if "accent" in couleurs and _accent_distinct(couleurs):
        assert series[1] == couleurs["accent"]
    for s in series:
        assert contraste(s, couleurs["background"]) >= 3, (s, couleurs)


def test_la_palette_a_cinq_couleurs_distinctes_lisibles_sur_le_fond():
    # Bug attrapé : séries éclaircies sur fond clair jusqu'à devenir invisibles, doublons, moins
    # de cinq séries ; `LIMITE` (primaire à 3:1 tout juste) oblige à corriger chaque couleur de
    # la palette qui passerait sous 3:1.
    for couleurs, sombre in ((CLAIRE, False), (SOMBRE, True), (LIMITE, False)):
        verifier_palette(couleurs, sombre)
        verifier_palette({k: v for k, v in couleurs.items() if k != "accent"}, sombre)
    neutre = marque.palette(None)
    assert len(set(neutre)) == 5
    assert all(RE_HEX.fullmatch(s) for s in neutre)


COULEUR = st.integers(min_value=0, max_value=0xFFFFFF).map(lambda n: f"#{n:06X}")


@given(fond=COULEUR, primaire=COULEUR, accent=st.none() | COULEUR)
def test_toute_marque_lisible_donne_cinq_series_lisibles(fond, primaire, accent):
    # Règle générale : quel que soit le fond, une primaire (et un accent) à 3:1 au moins donnent
    # cinq séries, toutes à 3:1 au moins sur ce fond. Spec 88 : sur un fond où toutes les couleurs
    # rendues lisibles se rapprochent (gris moyen), le filet complète sans condition, donc deux
    # séries peuvent coïncider ; la distinction est vérifiée sur des marques réelles ailleurs.
    assume(contraste(primaire, fond) >= 3)
    couleurs = {"primary": primaire, "text": "#000000", "background": fond}
    if accent is not None and accent != primaire and contraste(accent, fond) >= 3:
        couleurs["accent"] = accent
    verifier_palette(
        couleurs,
        _luminance(fond) < 0.18,
    )


# --- Habillage d'un support et projet d'exemple -------------------------------------------------


def test_composer_avec_marque_habille_le_support_copie_le_logo_et_nomme_la_marque(
    projet_avec_analyses,
):
    from constat.supports import composer

    p = projet_avec_analyses
    projets.definir_marque(p.racine, p.id, "DESIGN.md", DESIGN.encode())
    projets.definir_logo(p.racine, p.id, "logo.svg", LOGO_SVG)

    resultat = composer(p.racine, p.id, copy.deepcopy(DEMANDE))

    assert resultat.ok is True, resultat.texte
    version = p.supports / "bilan-des-ventes" / "v1"
    habillage = lire_json(version / "support.json")["marque"]
    assert habillage["nom"] == "Acme"
    assert habillage["couleurs"]["primary"].lower() == "#0b3d91"
    assert habillage["polices"]["heading"] == "Montserrat"
    assert len(habillage["series"]) == 5
    assert habillage["logo"] == "logo.svg"
    assert (version / "logo.svg").read_bytes() == LOGO_SVG
    assert resultat.fiche is not None
    assert resultat.fiche["marque"] == "Acme"
    assert lire_json(version / "fiche.json")["marque"] == "Acme"


def test_une_marque_refusee_par_le_controle_ne_laisse_aucun_projet_d_exemple(tmp_path, monkeypatch):
    # Un seuil de contraste impossible (21 est le maximum WCAG) fait refuser la marque d'exemple.
    monkeypatch.setattr(config, "MIN_CONTRASTE_TEXTE", 22.0)

    with pytest.raises(ErreurProjet):
        projets.creer_exemple(tmp_path)

    assert list((tmp_path / "projets").glob("*")) == []


def test_le_prompt_de_marque_fait_moins_de_1500_caracteres():
    from constat.prompts import PROMPT_MARQUE

    assert 0 < len(PROMPT_MARQUE) < 1500
