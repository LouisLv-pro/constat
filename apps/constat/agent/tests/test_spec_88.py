"""Spec 88 : la marque dans le support (palette, période de la couverture, pastille du logo).

Les valeurs attendues viennent de la spec et du contrat de livraison, pas du code : réglages
`config.MIN_ECART_SERIES` et `config.MIN_ECART_SERIES_DALTONISME`, fonctions publiques
`marque.ecart_daltonisme` et `marque.contraste_logo`, clés `periode` et `pastille` de la
diapositive `couverture` de `support.json`. Ni modèle, ni réseau.

Les attributs nouveaux sont lus dans le corps des tests (jamais au chargement du module), pour
qu'un attribut absent fasse échouer chaque test, pas la collecte du fichier.
"""

import colorsys
import copy
import json
import struct
import zlib
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

import constat
from constat import config, marque, projets, rendu, requetes
from constat.supports import DemandeSupport, composer

RACINE_DEPOT = Path(__file__).resolve().parents[4]
EXEMPLE_RICHE = Path(constat.__file__).resolve().parent / "exemple_riche"
SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})

ORVANE: dict[str, Any] = {
    "name": "Orvane",
    "isDark": False,
    "colors": {
        "primary": "#155D4B",
        "accent": "#C98A1B",
        "text": "#1B1F1D",
        "background": "#FFFDF8",
    },
    "fonts": {"heading": "Fraunces", "body": "Inter"},
}
JAUNE: dict[str, Any] = {
    "name": "Soleil",
    "isDark": False,
    "colors": {"primary": "#FACC15", "text": "#1A1A1A", "background": "#FFFFFF"},
}
NUIT: dict[str, Any] = {
    "name": "Nuit",
    "isDark": True,
    "colors": {
        "primary": "#C6A0F6",
        "accent": "#7FD1B9",
        "text": "#EEEEEE",
        "background": "#111111",
    },
    "fonts": {"heading": "Inter", "body": "Inter"},
}


# --- Outils recalculés ici, pour ne pas juger le code par lui-même -------------------------------


def _luminance(couleur: str) -> float:
    def lineaire(deux: str) -> float:
        c = int(deux, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lineaire(couleur[i : i + 2]) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a: str, b: str) -> float:
    claire, sombre = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (claire + 0.05) / (sombre + 0.05)


def teinte(couleur: str) -> float:
    """Teinte HLS en degrés."""
    h, _, _ = colorsys.rgb_to_hls(*(int(couleur[i : i + 2], 16) / 255 for i in (1, 3, 5)))
    return h * 360


def verte(couleur: str) -> bool:
    """Une couleur saturée dont la teinte tombe dans les verts (90° à 180°)."""
    _, lum, sat = colorsys.rgb_to_hls(*(int(couleur[i : i + 2], 16) / 255 for i in (1, 3, 5)))
    return 90 <= teinte(couleur) <= 180 and sat > 0.15 and 0.05 < lum < 0.95


def hexa(couleur: str) -> bool:
    return (
        len(couleur) == 7
        and couleur[0] == "#"
        and all(c in "0123456789ABCDEFabcdef" for c in couleur[1:])
    )


def series_design() -> list[str]:
    """`series-1` à `series-5` du groupe `colors` de DESIGN.md, en majuscules."""
    texte = (RACINE_DEPOT / "DESIGN.md").read_text(encoding="utf-8")
    sortie = []
    for i in range(1, 6):
        ligne = next(
            ligne for ligne in texte.splitlines() if ligne.strip().startswith(f"series-{i}:")
        )
        sortie.append(ligne.split('"')[1].upper())
    return sortie


def png(largeur: int, hauteur: int) -> bytes:
    """Un vrai PNG noir, sans transparence."""

    def bloc(type_: bytes, donnees: bytes) -> bytes:
        crc = zlib.crc32(type_ + donnees) & 0xFFFFFFFF
        return struct.pack(">I", len(donnees)) + type_ + donnees + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", largeur, hauteur, 8, 2, 0, 0, 0)
    brut = b"".join(b"\x00" + b"\x00\x00\x00" * largeur for _ in range(hauteur))
    return (
        b"\x89PNG\r\n\x1a\n"
        + bloc(b"IHDR", ihdr)
        + bloc(b"IDAT", zlib.compress(brut))
        + bloc(b"IEND", b"")
    )


def svg(contenu: str) -> bytes:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="120" viewBox="0 0 400 120">'
        f"{contenu}</svg>"
    ).encode()


# --- Palette : des séries qu'on distingue --------------------------------------------------------


def test_ecart_daltonisme_rend_les_valeurs_de_controle_du_contrat():
    # Bug attrapé : simulation de daltonisme absente ou fausse (matrices de Machado inversées,
    # calcul en sRGB au lieu du RGB linéaire, max au lieu du min des deux simulations) ; les deux
    # valeurs encadrent le seuil de 8.
    assert marque.ecart_daltonisme("#C5871A", "#D0561B") == pytest.approx(8.30, abs=0.05)
    assert marque.ecart_daltonisme("#00876A", "#C7457C") == pytest.approx(4.83, abs=0.05)
    assert marque.ecart_daltonisme("#2F74D0", "#2F74D0") == pytest.approx(0.0, abs=1e-9)


def test_la_palette_d_orvane_passe_l_ecart_minimal_deux_a_deux_en_vision_normale_et_daltonienne():
    # Bug attrapé : nuances de la primaire (quatre verts sur cinq séries), écart relâché jusqu'à 0,
    # ou critère du daltonisme oublié en passe 1.
    series = marque.palette(copy.deepcopy(ORVANE))

    assert len(series) == 5, series
    for a, b in combinations(series, 2):
        assert marque.ecart(a, b) >= config.MIN_ECART_SERIES, (a, b)
        assert marque.ecart_daltonisme(a, b) >= config.MIN_ECART_SERIES_DALTONISME, (a, b)


def test_la_palette_d_orvane_a_au_plus_une_serie_verte():
    # Bug attrapé : le vert de la palette neutre (#00876A) gardé à côté de la primaire verte, ou
    # des nuances vertes de la primaire.
    series = marque.palette(copy.deepcopy(ORVANE))

    assert sum(verte(s) for s in series) == 1, [(s, round(teinte(s))) for s in series]
    assert "#00876A" not in [s.upper() for s in series]


def test_la_palette_d_orvane_est_primaire_accent_puis_palette_neutre_sans_le_vert_ni_l_ambre():
    # Chiffres fixés par le contrat : l'accent rendu lisible sur #FFFDF8, puis les couleurs de
    # DESIGN.md qui se distinguent (le vert et l'ambre, trop proches, sautés).
    # Bug attrapé : ordre de DESIGN.md non suivi, accent placé après la palette, ou une couleur
    # sautée gardée quand même.
    series = [s.upper() for s in marque.palette(copy.deepcopy(ORVANE))]

    assert series == ["#155D4B", "#C5871A", "#2F74D0", "#D0561B", "#C7457C"]


def test_une_primaire_jaune_donne_cinq_series_distinctes_deux_a_deux():
    # Bug attrapé : trois séries identiques (nuances d'un jaune poussé à 3:1 qui retombent sur la
    # même couleur), ou une palette de quatre séries quand le critère du daltonisme les bloque.
    series = marque.palette(copy.deepcopy(JAUNE))

    assert len(series) == 5, series
    assert len({s.upper() for s in series}) == 5, series
    for a, b in combinations(series, 2):
        assert marque.ecart(a, b) >= config.MIN_ECART_SERIES, (a, b)
    for s in series:
        assert contraste(s, "#FFFFFF") >= 3, s


def test_une_primaire_jaune_donne_la_palette_du_contrat():
    # Passe 2 pour le rose (#C7457C, trop proche du vert en daltonisme mais distinct en vision
    # normale). Bug attrapé : passe 2 absente (quatre séries puis un filet arbitraire) ou critère
    # du daltonisme levé dès la passe 1 (l'ambre entrerait avant le vert).
    series = [s.upper() for s in marque.palette(copy.deepcopy(JAUNE))]

    assert series == ["#B49104", "#2F74D0", "#D0561B", "#00876A", "#C7457C"]


def test_sans_marque_la_palette_est_celle_de_design_md_inchangee():
    # Bug attrapé : palette neutre modifiée en route (rendue lisible, réordonnée), ou constante
    # `PALETTE_NEUTRE` qui ne suit plus DESIGN.md.
    attendue = series_design()

    assert [s.upper() for s in marque.PALETTE_NEUTRE] == attendue
    assert [s.upper() for s in marque.palette(None)] == attendue
    assert [s.upper() for s in marque.palette({"name": "X", "colors": {}})] == attendue
    assert [s.upper() for s in marque.palette({"name": "X", "colors": {"primary": "rouge"}})] == (
        attendue
    )


def test_l_accent_trop_proche_de_la_primaire_est_saute():
    # Bug attrapé : l'accent toujours mis en série 2, même confondu avec la primaire.
    m = {
        "name": "Bleus",
        "isDark": False,
        "colors": {
            "primary": "#0B3D91",
            "accent": "#0C3F94",
            "text": "#1A1A1A",
            "background": "#FFFFFF",
        },
    }
    series = [s.upper() for s in marque.palette(m)]

    assert series[0] == "#0B3D91"
    assert "#0C3F94" not in series
    assert len(series) == 5


COULEUR = st.integers(min_value=0, max_value=0xFFFFFF).map(lambda n: f"#{n:06X}")


@given(primaire=COULEUR, accent=st.none() | COULEUR)
def test_une_serie_n_est_jamais_une_nuance_de_la_primaire(primaire, accent):
    # Sur fond blanc, une primaire et un accent déjà lisibles restent tels quels, comme la palette
    # de DESIGN.md (toutes à 3:1 sur blanc) : toute série est donc la primaire, l'accent ou une
    # couleur de la palette. Bug attrapé : nuances de la primaire, couleur inventée en filet.
    assume(contraste(primaire, "#FFFFFF") >= 3)
    couleurs = {"primary": primaire, "text": "#000000", "background": "#FFFFFF"}
    if accent is not None:
        assume(contraste(accent, "#FFFFFF") >= 3)
        couleurs["accent"] = accent
    permises = {
        primaire,
        *([accent] if accent else []),
        *(c.upper() for c in marque.PALETTE_NEUTRE),
    }

    series = marque.palette({"name": "Acme", "isDark": False, "colors": couleurs})

    assert len(series) == 5
    assert {s.upper() for s in series} <= permises, series


@given(fond=COULEUR, primaire=COULEUR, accent=st.none() | COULEUR, sombre=st.booleans())
def test_la_palette_a_toujours_cinq_couleurs_hexadecimales(fond, primaire, accent, sombre):
    # Bug attrapé : moins de cinq séries quand trop de candidates sont sautées (filet absent).
    couleurs = {"primary": primaire, "text": "#000000", "background": fond}
    if accent is not None:
        couleurs["accent"] = accent

    series = marque.palette({"name": "Acme", "isDark": sombre, "colors": couleurs})

    assert len(series) == 5, series
    assert all(hexa(s) for s in series), series


# --- Période de la couverture (rendu.resoudre) ----------------------------------------------------


def demande(*analyses: str) -> DemandeSupport:
    return DemandeSupport.model_validate(
        {
            "titre": "Bilan",
            "sous_titre": None,
            "sections": [
                {
                    "titre": "Ventes",
                    "diapositives": [
                        {
                            "analyse": a,
                            "titre": "Les ventes progressent",
                            "polarite": "HIGHER_IS_BETTER",
                        }
                        for a in analyses
                    ],
                }
            ],
            "conclusion": ["Continuer."],
        }
    )


def colonne(nom: str, *valeurs: str) -> tuple[list[str], list[list[str]]]:
    return [nom, "ca"], [[v, str(100 + k)] for k, v in enumerate(valeurs)]


def couverture(
    tables: dict[str, Any],
    citees: list[str] | None = None,
    *,
    contrats: dict[str, Any] | None = None,
    regles: requetes.Masquage = SANS_MASQUE,
) -> dict[str, Any]:
    resolu = rendu.resoudre(
        demande=demande(*(citees if citees is not None else list(tables))),
        tables=tables,
        contrats=contrats or {},
        metriques=[],
        regles=regles,
        marque=None,
    )
    premiere = resolu["diapositives"][0]
    assert premiere["gabarit"] == "couverture"
    return premiere


def test_des_annees_2023_a_2025_donnent_la_periode_2023_a_2025():
    # Bug attrapé : période absente, bornes prises dans l'ordre des lignes au lieu du min et du
    # max, ou années écrites en mois (« janvier 2023 à décembre 2025 »).
    c = couverture({"a": colonne("annee", "2024", "2025", "2023")})

    assert c["periode"] == "2023 à 2025"


def test_des_mois_de_janvier_2023_a_decembre_2025_donnent_la_periode_en_mois():
    # Bug attrapé : mois en chiffres, mois avec majuscule, ou bornes inversées.
    mois = [f"{a}-{m:02d}" for a in (2023, 2024, 2025) for m in range(1, 13)]
    c = couverture({"a": colonne("mois", *mois)})

    assert c["periode"] == "janvier 2023 à décembre 2025"


def test_des_annees_et_des_mois_melanges_donnent_la_periode_en_mois():
    # Bug attrapé : la forme de la première colonne appliquée à toutes, ou une seule analyse lue.
    c = couverture(
        {
            "a": colonne("annee", "2023", "2024"),
            "b": colonne("mois", "2025-01", "2025-03"),
        }
    )

    assert c["periode"] == "janvier 2023 à mars 2025"


@pytest.mark.parametrize(
    ("nom", "valeurs", "attendue"),
    [
        ("trimestre", ("2024-T4", "2023-T2"), "avril 2023 à décembre 2024"),
        ("semestre", ("2024-S2",), "juillet 2024 à décembre 2024"),
        ("jour", ("2024-02-15", "2024-05-03"), "février 2024 à mai 2024"),
    ],
)
def test_trimestres_semestres_et_jours_sont_ramenes_a_leurs_mois(nom, valeurs, attendue):
    # Bug attrapé : trimestre ramené à son seul premier mois (fin de période fausse), semestre
    # ignoré, jour non ramené à son mois.
    assert couverture({"a": colonne(nom, *valeurs)})["periode"] == attendue


@pytest.mark.parametrize(
    ("nom", "valeurs", "attendue"),
    [("annee", ("2025", "2025"), "2025"), ("mois", ("2025-03", "2025-03"), "mars 2025")],
)
def test_une_seule_annee_ou_un_seul_mois_ne_donne_qu_une_borne(nom, valeurs, attendue):
    # Bug attrapé : « 2025 à 2025 » ou « mars 2025 à mars 2025 ».
    assert couverture({"a": colonne(nom, *valeurs)})["periode"] == attendue


def test_sans_colonne_de_date_la_couverture_ne_porte_pas_de_periode():
    # Bug attrapé : clé présente à `None` ou à une chaîne vide (le web afficherait un vide).
    c = couverture({"a": (["ville", "ca"], [["Paris", "420"], ["Lyon", "310"]])})

    assert "periode" not in c


def test_une_analyse_non_citee_par_une_diapositive_ne_compte_pas_dans_la_periode():
    # Bug attrapé : période calculée sur toutes les tables lues, y compris une analyse absente
    # des diapositives.
    c = couverture(
        {"a": colonne("annee", "2024", "2025"), "b": colonne("annee", "2019", "2020")},
        citees=["a"],
    )

    assert c["periode"] == "2024 à 2025"


def test_une_colonne_de_date_sensible_ne_donne_pas_de_periode():
    # Bug attrapé : la première et la dernière valeur d'une colonne sensible publiées sur la
    # couverture.
    contrats = {"ventes": {"colonnes": [{"nom": "mois", "sensible": True}]}}
    tables = {"a": colonne("mois", "2019-01", "2019-06"), "b": colonne("annee", "2024", "2025")}

    assert couverture(tables, contrats=contrats)["periode"] == "2024 à 2025"
    assert "periode" not in couverture({"a": tables["a"]}, contrats=contrats)


def test_une_analyse_verrouillee_ne_donne_pas_de_periode():
    # Bug attrapé : les dates d'une analyse masquée en entier (source sensible illisible) lues
    # quand même pour la couverture.
    regles = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset({"a"}), choix={})
    tables = {"a": colonne("mois", "2019-01", "2019-06"), "b": colonne("annee", "2024", "2025")}

    assert couverture(tables, regles=regles)["periode"] == "2024 à 2025"
    assert "periode" not in couverture({"a": tables["a"]}, regles=regles)


# --- Publication : période et pastille dans support.json ------------------------------------------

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
                    "polarite": "HIGHER_IS_BETTER",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA reste stable",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def publier(p: Any, demande_: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compose et publie, puis rend la couverture écrite dans `support.json`."""
    resultat = composer(p.racine, p.id, copy.deepcopy(demande_ or DEMANDE))
    assert resultat.ok is True, resultat.texte
    versions = sorted((p.supports / "bilan-des-ventes").glob("v*"))
    support = json.loads((versions[-1] / "support.json").read_text(encoding="utf-8"))
    premiere = support["diapositives"][0]
    assert premiere["gabarit"] == "couverture"
    return premiere


def deposer_marque(p: Any, m: dict[str, Any]) -> None:
    projets.definir_marque(p.racine, p.id, "marque.json", json.dumps(m).encode("utf-8"))


def test_la_couverture_publiee_porte_la_periode_des_analyses(projet_avec_analyses):
    # Bug attrapé : période calculée par `resoudre` mais perdue à l'écriture de `support.json`.
    assert publier(projet_avec_analyses)["periode"] == "janvier 2026 à mars 2026"


def test_une_couverture_publiee_sans_analyse_datee_n_a_pas_de_periode(projet_avec_analyses):
    demande_ = copy.deepcopy(DEMANDE)
    demande_["sections"][0]["diapositives"] = demande_["sections"][0]["diapositives"][:1]

    assert "periode" not in publier(projet_avec_analyses, demande_)


def test_contraste_logo_mesure_la_couleur_dominante_du_logo_d_orvane():
    # Le logo d'Orvane : deux formes #155D4B (un `fill`, un `stroke`), un trait #FFFDF8, un
    # texte #1B1F1D, un point ambre. Bug attrapé : contraste mesuré sur le blanc au lieu du fond
    # de la marque, ou logo réel mal lu (attribut `role`, élément `text`).
    contenu = (EXEMPLE_RICHE / "logo.svg").read_bytes()

    mesure = marque.contraste_logo(contenu, ".svg", "#FFFDF8")

    assert mesure == pytest.approx(contraste("#155D4B", "#FFFDF8"), rel=1e-3)


def test_contraste_logo_lit_les_styles_ignore_none_et_departage_par_l_ordre_du_document():
    # Bug attrapé : déclarations `fill:` des attributs `style` ignorées, `none` compté comme une
    # couleur, ou égalité tranchée par la dernière couleur vue.
    styles = svg(
        '<rect width="10" height="10" style="fill:#FFFFFF;stroke:none"/>'
        '<rect width="10" height="10" style="stroke: #ffffff"/>'
        '<rect width="10" height="10" fill="#000000" stroke="none"/>'
    )
    egalite = svg(
        '<rect width="10" height="10" fill="#FFFFFF"/><rect width="10" height="10" fill="#000000"/>'
    )

    assert marque.contraste_logo(styles, ".svg", "#FFFFFF") == pytest.approx(1.0, abs=1e-3)
    assert marque.contraste_logo(egalite, ".svg", "#FFFFFF") == pytest.approx(1.0, abs=1e-3)


def test_contraste_logo_prend_la_couleur_la_plus_frequente_pas_la_premiere():
    # Le noir vient en premier, le blanc revient deux fois (style en minuscules, puis stroke).
    # Bug attrapé : première couleur du document prise au lieu de la plus fréquente, casse non
    # normalisée, déclarations `style` ou attributs `stroke` ignorés (chacun donnerait 21).
    contenu = svg(
        '<rect width="10" height="10" fill="#000000"/>'
        '<rect width="10" height="10" style="fill:#ffffff"/>'
        '<rect width="10" height="10" stroke="#FFFFFF"/>'
    )

    assert marque.contraste_logo(contenu, ".svg", "#FFFFFF") == pytest.approx(1.0, abs=1e-3)


def test_contraste_logo_sans_couleur_prend_le_noir_et_un_png_rend_none():
    # Bug attrapé : un SVG sans couleur pris pour invisible (le noir est sa couleur par défaut),
    # ou un PNG lu comme un SVG.
    sans_couleur = svg('<rect width="10" height="10"/>')

    assert marque.contraste_logo(sans_couleur, ".svg", "#FFFFFF") == pytest.approx(21.0, abs=1e-3)
    assert marque.contraste_logo(png(128, 128), ".png", "#FFFFFF") is None


def test_le_logo_d_orvane_sur_son_fond_clair_n_a_pas_de_pastille(projet_avec_analyses):
    # Bug attrapé : pastille blanche gardée sous un logo déjà lisible sur le fond de la marque.
    p = projet_avec_analyses
    deposer_marque(p, ORVANE)
    projets.definir_logo(p.racine, p.id, "logo.svg", (EXEMPLE_RICHE / "logo.svg").read_bytes())

    assert publier(p)["pastille"] is False


def test_un_logo_svg_clair_sur_un_fond_de_marque_clair_a_une_pastille(projet_avec_analyses):
    # Bug attrapé : un logo blanc posé sans pastille sur un fond crème, donc invisible.
    p = projet_avec_analyses
    deposer_marque(p, ORVANE)
    logo = svg('<rect width="400" height="120" fill="#FFFFFF"/>')
    projets.definir_logo(p.racine, p.id, "logo.svg", logo)

    assert publier(p)["pastille"] is True


def test_un_logo_png_sur_une_marque_sombre_a_une_pastille(projet_avec_analyses):
    # Le PNG déposé est la variante pour fond clair (spec 19). Bug attrapé : PNG jamais mis en
    # pastille (logo sombre illisible sur un fond noir).
    p = projet_avec_analyses
    deposer_marque(p, NUIT)
    projets.definir_logo(p.racine, p.id, "logo.png", png(128, 128))

    assert publier(p)["pastille"] is True


def test_un_logo_png_sur_une_marque_claire_n_a_pas_de_pastille(projet_avec_analyses):
    # Bug attrapé : PNG toujours mis en pastille, faute de contraste mesurable.
    p = projet_avec_analyses
    deposer_marque(p, ORVANE)
    projets.definir_logo(p.racine, p.id, "logo.png", png(128, 128))

    assert publier(p)["pastille"] is False


def test_sans_logo_la_couverture_n_a_pas_de_cle_pastille(projet_avec_analyses):
    # Bug attrapé : `pastille` écrite sans logo (l'interface dessinerait une pastille vide).
    p = projet_avec_analyses
    deposer_marque(p, ORVANE)

    assert "pastille" not in publier(p)


# --- Lecture : la période suit le contrat du moment -----------------------------------------------


def test_la_lecture_retire_la_periode_quand_la_colonne_de_date_devient_sensible():
    # Bug attrapé : `periode` figée dans support.json et relue telle quelle ; une colonne de date
    # devenue sensible après publication laisse sortir ses bornes à la lecture.
    tables = {"a": colonne("mois", "2019-01", "2019-06")}
    resolu = rendu.resoudre(
        demande=demande("a"),
        tables=tables,
        contrats={},
        metriques=[],
        regles=SANS_MASQUE,
        marque=None,
    )
    assert resolu["diapositives"][0]["periode"] == "janvier 2019 à juin 2019"
    sensible = {"ventes": {"colonnes": [{"nom": "mois", "sensible": True}]}}

    inchange = rendu.lisible(resolu, tables, {}, [], SANS_MASQUE)
    devenu = rendu.lisible(resolu, tables, sensible, [], SANS_MASQUE)

    assert inchange["diapositives"][0]["periode"] == "janvier 2019 à juin 2019"
    assert "periode" not in devenu["diapositives"][0]
    assert "2019" not in json.dumps(devenu["diapositives"][0])


def test_lire_support_ne_rend_plus_la_periode_d_une_colonne_devenue_sensible(tmp_path: Path):
    # Bug attrapé : la couverture d'une version publiée garde les bornes d'une colonne de date
    # marquée sensible après la publication (lecture par `supports.lire_support`).
    from constat import contrats, supports

    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Ventes")["id"]
    csv = b"mois,ca\n2024-01,100\n2024-02,120\n2025-03,90\n"
    projets.ajouter_source(racine, id_projet, "ventes.csv", csv)
    sql = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"
    assert requetes.interroger(racine, id_projet, sql, "ca-mensuel", "CA par mois").ok
    demande_ = {
        "titre": "Bilan des ventes",
        "sections": [
            {
                "titre": "Ventes",
                "diapositives": [
                    {"analyse": "ca-mensuel", "titre": "Le CA", "polarite": "HIGHER_IS_BETTER"}
                ],
            }
        ],
        "conclusion": ["Continuer."],
    }
    resultat = composer(racine, id_projet, demande_)
    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    support = resultat.fiche["support"]

    avant = supports.lire_support(racine, id_projet, support, 1)["support"]["diapositives"][0]
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    for entree in contrat["colonnes"]:
        entree["sensible"] = entree["nom"] == "mois"
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)
    apres = supports.lire_support(racine, id_projet, support, 1)["support"]["diapositives"][0]

    assert avant["periode"] == "janvier 2024 à mars 2025"
    assert "periode" not in apres


def test_contraste_logo_lit_les_couleurs_nommees_rgb_et_les_feuilles_de_style():
    # Bug attrapé : un logo blanc exporté par Figma (`fill="white"`) ou Illustrator
    # (`<style>.a{fill:#fff}</style>`) lu comme noir : posé sur une pastille blanche, il disparaît.
    figma = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h1v1z" fill="white"/></svg>'
    illustrator = (
        b'<svg xmlns="http://www.w3.org/2000/svg"><style>.a{fill:#fff}</style>'
        b'<path class="a" d="M0 0h1v1z"/></svg>'
    )
    rgb = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h1v1z" fill="rgb(255, 255, 255)"/></svg>'

    for contenu in (figma, illustrator, rgb):
        assert marque.contraste_logo(contenu, ".svg", "#0A0A0A") == pytest.approx(
            contraste("#FFFFFF", "#0A0A0A"), rel=1e-3
        )


def test_la_lecture_garde_la_periode_d_une_analyse_citee_sans_graphique():
    # Bug attrapé : la lecture recalcule la période sur les seuls graphiques ; l'analyse d'une
    # recommandation (sans graphique dans support.json) disparaît de la période affichée.
    tables = {"a": colonne("annee", "2023", "2024"), "b": colonne("annee", "2025")}
    resolu = rendu.resoudre(
        demande=demande("a", "b"),
        tables=tables,
        contrats={},
        metriques=[],
        regles=SANS_MASQUE,
        marque=None,
    )
    for d in resolu["diapositives"]:
        if d.get("gabarit") != "couverture":
            d["graphiques"] = [g for g in d.get("graphiques") or [] if g.get("analyse") != "a"]

    lue = rendu.lisible(resolu, tables, {}, [], SANS_MASQUE)["diapositives"][0]

    assert lue["periode"] == "2023 à 2025"
    assert "periode_analyses" not in lue


def test_une_valeur_rgb_demesuree_se_traite_vite_et_ne_donne_aucune_couleur():
    # Bug attrapé : retour arrière polynomial de la regex de `rgb()` sur une longue valeur
    # (un logo piégé qui bloque la publication).
    import time

    piege = "rgb(1" + " " * 50_000 + "x"
    debut = time.perf_counter()
    assert marque._couleur_svg(piege) is None
    assert time.perf_counter() - debut < 0.05
    assert marque._couleur_svg("rgb(255 255 255)") == "#FFFFFF"
    assert marque._couleur_svg("rgb(0, 0, 0)") == "#000000"
