"""Spec 86 (le dessin montre le nombre du titre) : rattachement du nombre du titre à la colonne
dessinée, `mesure` respectée, `decimales` dans l'encodage, `TITRE_HORS_DESSIN`, `MESURE_OMISE`,
`ECARTS_INVISIBLES`. Par `rendu.resoudre` (règles, sans E/S) et `supports.composer` (fiche,
lignes du modèle, versions d'avant). Ni réseau, ni clé, ni modèle.

Formes fixées par le contrat d'interprétation de la spec (agent principal, 2026-12-17) :
- `encodage.decimales` : `{colonne: n}`, une entrée par colonne nombre de `valeurs`,
  `etiquette` et `objectif` ; aucune pour `tableau` ;
- avertissements du moteur (`resolu["avertissements"]`, dicts sans valeur) :
  `{"code": "TITRE_HORS_DESSIN", "chemin", "colonne", "dessinee"}`,
  `{"code": "MESURE_OMISE", "chemin", "colonnes"}` (ordre de l'analyse),
  `{"code": "ECARTS_INVISIBLES", "chemin", "colonne"}` ;
- ligne pour le modèle (fiche et retour de l'outil) : « CODE : chemin : … ».
"""

import csv
import io
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from constat import avertissements, contrats, projets, rendu, requetes, supports
from constat.supports import DemandeSupport

Table = tuple[list[str], list[list[str]]]
SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})
CHEMIN = "sections[0].diapositives[0].graphiques[0]"
TITRE_NEUTRE = "Les régions se distinguent"
TITRE_BRETAGNE = "La Bretagne pèse 12,7 %"
# Plafond et seuil du contrat, en dur : `config` ne les porte pas encore (un nom absent ferait
# tomber tout le module à la collecte, pas le comportement).
PLAFOND_DECIMALES = 3


# --- Outils : résolution sans E/S ----------------------------------------------------------------


def table(colonnes: list[str], *lignes: Sequence[Any]) -> Table:
    return list(colonnes), [["" if c is None else str(c) for c in ligne] for ligne in lignes]


def colonne(nom: str, role: str = "mesure", unite: str = "", **champs: Any) -> dict[str, Any]:
    entree: dict[str, Any] = {"nom": nom, "role": role, "unite": unite, "sensible": False}
    if role == "mesure":
        entree.update({"agregation": "somme", "additivite": "additive", "non_additive_sur": ""})
    entree.update(champs)
    return entree


def taux(nom: str) -> dict[str, Any]:
    return colonne(nom, unite="%", agregation="moyenne", additivite="non_additive")


def contrat(*colonnes: dict[str, Any]) -> dict[str, dict]:
    return {"ventes": {"table": "ventes", "colonnes": list(colonnes), "cle": []}}


def demande(titre: str, **champs: Any) -> dict[str, Any]:
    d = DemandeSupport.model_validate(
        {
            "titre": "Bilan régional",
            "sections": [{"titre": "Régions", "diapositives": [{"analyse": "a", "titre": titre}]}],
            "conclusion": ["Renforcer le réseau."],
        }
    ).model_dump(mode="json")
    d["sections"][0]["diapositives"][0].update(champs)
    return d


def resolu_de(
    t: Table,
    *,
    titre: str = TITRE_NEUTRE,
    contrats_: dict | None = None,
    composition: str | None = None,
    mesures: list[str] | None = None,
    **champs: Any,
) -> dict[str, Any]:
    """Le support d'une diapositive sur `t` (analyse `a`). `composition` : imposée par
    l'utilisateur (menu de la spec 55) ; `mesures` : colonnes reprises au rejeu ; `champs` :
    `mesure`, `transformation`, `encadres`."""
    return rendu.resoudre(
        demande=demande(titre, **champs),
        tables={"a": t},
        contrats=contrats_ if contrats_ is not None else {},
        metriques=[],
        regles=SANS_MASQUE,
        marque=None,
        compositions={CHEMIN: composition} if composition else None,
        mesures={CHEMIN: mesures} if mesures else None,
    )


def graphique_de(resolu: dict[str, Any]) -> dict[str, Any]:
    (g,) = [g for d in resolu["diapositives"] for g in d.get("graphiques") or []]
    return g


def avertis(resolu: dict[str, Any], code: str) -> list[dict[str, Any]]:
    return [a for a in resolu.get("avertissements") or [] if a.get("code") == code]


def encodage_de(resolu: dict[str, Any]) -> dict[str, Any]:
    return graphique_de(resolu)["encodage"]


# --- Tables types --------------------------------------------------------------------------------

# 12,7 n'est que dans `part_ca_pct` (Bretagne) ; 410 n'est que dans `nb_commandes` (Bretagne).
REGIONS = table(
    ["region", "ca", "nb_commandes", "part_ca_pct"],
    ["Bretagne", 1527000, 410, 12.7],
    ["Normandie", 3763000, 1010, 31.3],
    ["Alsace", 2945000, 790, 24.5],
    ["Corse", 2284000, 615, 19.0],
    ["Provence", 1503000, 405, 12.5],
)
CONTRAT_REGIONS = contrat(colonne("ca", unite="€"), colonne("nb_commandes"), taux("part_ca_pct"))
# Deux années et leur évolution : 8,2 n'est que dans `evolution_pct`.
EVOLUTION = table(
    ["region", "ca_2024", "ca_2025", "evolution_pct"],
    ["Bretagne", 1400000, 1515000, 8.2],
    ["Normandie", 2100000, 2000000, -4.8],
    ["Alsace", 900000, 1100000, 22.2],
)
CONTRAT_EVOLUTION = contrat(
    colonne("ca_2024", unite="€"), colonne("ca_2025", unite="€"), taux("evolution_pct")
)
# La marge par magasin du support Bretagne : moins de 3 % d'écart.
MARGES_BRETAGNE = [1531239, 1524759, 1512213, 1509859, 1508141, 1501761, 1498519, 1492225]
QUATRE_MONTANTS = [1461000, 1489000, 1512400, 1538000]


def montants(valeurs: Sequence[Any], nom: str = "ca") -> Table:
    return table(["magasin", nom], *([f"M{k:02d}", v] for k, v in enumerate(valeurs)))


# --- Le nombre du titre est montré ---------------------------------------------------------------


def test_sans_mesure_le_graphique_dessine_la_part_citee_par_le_titre_et_le_ca_en_etiquette() -> (
    None
):
    # Bug attrapé : le titre annonce 12,7 % et les barres dessinent le CA,
    # première colonne du SQL ; ou la part dessinée sans le montant en étiquette.
    encodage = encodage_de(resolu_de(REGIONS, titre=TITRE_BRETAGNE, contrats_=CONTRAT_REGIONS))

    assert encodage["valeurs"] == ["part_ca_pct"]
    assert encodage.get("etiquette") == "ca"


def test_avec_mesure_ca_le_graphique_dessine_le_ca_et_la_part_citee_en_etiquette() -> None:
    # Bug attrapé : la `mesure` demandée écrasée par la règle du titre (la part dessinée alors que
    # le modèle a demandé le CA), ou la part citée laissée hors du graphique.
    encodage = encodage_de(
        resolu_de(REGIONS, titre=TITRE_BRETAGNE, contrats_=CONTRAT_REGIONS, mesure="CA")
    )

    assert encodage["valeurs"] == ["ca"]
    assert encodage.get("etiquette") == "part_ca_pct"


def test_au_rejeu_les_colonnes_reprises_restent_dessinees_et_la_part_citee_passe_en_etiquette() -> (
    None
):
    # Bug attrapé : au rejeu, la règle du titre redessine la part malgré les colonnes reprises :
    # le graphique d'une automatisation change de mesure d'une version à l'autre.
    encodage = encodage_de(
        resolu_de(REGIONS, titre=TITRE_BRETAGNE, contrats_=CONTRAT_REGIONS, mesures=["ca"])
    )

    assert encodage["valeurs"] == ["ca"]
    assert encodage.get("etiquette") == "part_ca_pct"


def test_un_second_nombre_reste_hors_dessin_apres_la_regle_et_avertit() -> None:
    # Bug attrapé : seul le premier nombre du titre est contrôlé ; « 410 commandes » reste sous
    # des barres de parts sans que le modèle le sache.
    resolu = resolu_de(
        REGIONS,
        titre="La Bretagne pèse 12,7 % pour 410 commandes",
        contrats_=CONTRAT_REGIONS,
    )

    assert encodage_de(resolu)["valeurs"] == ["part_ca_pct"]
    assert avertis(resolu, "TITRE_HORS_DESSIN") == [
        {
            "code": "TITRE_HORS_DESSIN",
            "chemin": CHEMIN,
            "colonne": "nb_commandes",
            "dessinee": "part_ca_pct",
        }
    ]


def test_un_nombre_present_dans_la_colonne_dessinee_et_dans_une_autre_ne_change_pas_le_dessin() -> (
    None
):
    # Bug attrapé : le nombre rattaché à la première colonne qui le porte (ici `nb_commandes`,
    # avant `ca` dans l'analyse) au lieu de la colonne montrée : le dessin change sans raison.
    t = table(
        ["region", "nb_commandes", "retour_pct", "ca"],
        ["Bretagne", 1010, 4.5, 1527],
        ["Normandie", 820, 3.1, 3763],
        ["Alsace", 790, 2.2, 1010],
    )
    contrats_ = contrat(colonne("nb_commandes"), taux("retour_pct"), colonne("ca", unite="k€"))
    sans_nombre = resolu_de(t, titre="L'Alsace se tient", contrats_=contrats_, mesure="CA")
    assert "ca" in graphique_de(sans_nombre)["encodage"]["valeurs"]

    avec_nombre = resolu_de(t, titre="L'Alsace atteint 1010", contrats_=contrats_, mesure="CA")

    g, avant = graphique_de(avec_nombre), graphique_de(sans_nombre)
    assert (g["composition"], g["encodage"]) == (avant["composition"], avant["encodage"])
    assert avertis(avec_nombre, "TITRE_HORS_DESSIN") == []


def test_un_encadre_sur_une_colonne_non_montree_la_fait_dessiner() -> None:
    # Bug attrapé : le rattachement fait pour le titre seulement ; l'encadré cite la part de la
    # Bretagne au-dessus de barres de montants.
    resolu = resolu_de(
        REGIONS,
        contrats_=CONTRAT_REGIONS,
        encadres=[{"colonne": "part_ca_pct", "ligne": 1}],
    )

    encodage = encodage_de(resolu)
    assert encodage["valeurs"] == ["part_ca_pct"]
    assert encodage.get("etiquette") == "ca"
    assert avertis(resolu, "TITRE_HORS_DESSIN") == []


def test_une_colonne_sensible_qui_prouve_le_titre_n_est_ni_dessinee_ni_etiquette_ni_nommee() -> (
    None
):
    # Bug attrapé : la règle du titre dessine une colonne sensible (ses valeurs partent dans
    # `donnees`), la met en étiquette, ou la nomme dans TITRE_HORS_DESSIN ou MESURE_OMISE.
    contrats_ = contrat(
        colonne("ca", unite="€"),
        colonne("nb_commandes"),
        {**taux("part_ca_pct"), "sensible": True},
    )
    resolu = resolu_de(REGIONS, titre=TITRE_BRETAGNE, contrats_=contrats_)

    encodage = encodage_de(resolu)
    assert encodage["valeurs"] == ["ca"]
    assert encodage.get("etiquette") != "part_ca_pct"
    assert "part_ca_pct" not in (encodage.get("decimales") or {})
    assert "part_ca_pct" not in json.dumps(resolu.get("avertissements") or [])


# --- Règle 3 : ni dessinée ni étiquette ----------------------------------------------------------


def test_une_part_que_l_anneau_impose_ne_peut_porter_avertit_et_garde_l_anneau_du_ca() -> None:
    # Bug attrapé : la composition choisie par l'utilisateur remplacée en silence, ou la part
    # laissée hors dessin sans rien dire (règle 2 : `mesure` CA, l'anneau n'a pas d'étiquette).
    resolu = resolu_de(
        REGIONS,
        titre=TITRE_BRETAGNE,
        contrats_=CONTRAT_REGIONS,
        composition="anneau",
        mesure="CA",
    )

    g = graphique_de(resolu)
    assert (g["composition"], g["encodage"]["valeurs"]) == ("anneau", ["ca"])
    assert avertis(resolu, "TITRE_HORS_DESSIN") == [
        {"code": "TITRE_HORS_DESSIN", "chemin": CHEMIN, "colonne": "part_ca_pct", "dessinee": "ca"}
    ]


def test_sans_mesure_un_anneau_impose_qui_ne_peut_dessiner_la_part_avertit_sans_changer() -> None:
    # Bug attrapé (règle 1) : la règle du titre défait le choix de l'utilisateur (l'anneau
    # devient des barres de parts), ou dessine un anneau de taux non additifs.
    resolu = resolu_de(
        REGIONS, titre=TITRE_BRETAGNE, contrats_=CONTRAT_REGIONS, composition="anneau"
    )

    g = graphique_de(resolu)
    assert (g["composition"], g["encodage"]["valeurs"]) == ("anneau", ["ca"])
    assert avertis(resolu, "TITRE_HORS_DESSIN") == [
        {"code": "TITRE_HORS_DESSIN", "chemin": CHEMIN, "colonne": "part_ca_pct", "dessinee": "ca"}
    ]


def test_une_evolution_au_dessus_de_barres_de_deux_annees_avertit_titre_hors_dessin() -> None:
    # Bug attrapé (4 titres de la série du 17) : « +8,2 % » sur des barres 2024 et 2025 qui ne
    # montrent pas l'écart, sans avertissement ; ou l'évolution collée en étiquette de deux séries.
    resolu = resolu_de(
        EVOLUTION,
        titre="Le CA de la Bretagne progresse de 8,2 %",
        contrats_=CONTRAT_EVOLUTION,
        mesure="CA",
    )

    encodage = encodage_de(resolu)
    assert encodage["valeurs"] == ["ca_2024", "ca_2025"]
    assert encodage.get("etiquette") is None
    assert avertis(resolu, "TITRE_HORS_DESSIN") == [
        {
            "code": "TITRE_HORS_DESSIN",
            "chemin": CHEMIN,
            "colonne": "evolution_pct",
            "dessinee": "ca_2024",
        }
    ]


# --- `mesure` est respectée ----------------------------------------------------------------------

PARTS = table(["region", "ca", "part"], ["Nord", 435, 43.5], ["Sud", 365, 36.5], ["Est", 200, 20])


def test_mesure_part_du_ca_sur_une_analyse_ca_et_part_dessine_la_part() -> None:
    # Bug attrapé : la `mesure` ignorée quand l'analyse entière se dessine (`_regle_de_base`) :
    # « Part du CA » dessine le CA ; ou « CA », mot de la mesure, l'emporte sur « Part ».
    resolu = resolu_de(PARTS, contrats_=contrat(colonne("ca", unite="€")), mesure="Part du CA")

    assert encodage_de(resolu)["valeurs"] == ["part"]


def test_une_mesure_omise_est_nommee_dans_mesure_omise() -> None:
    # Bug attrapé : `nb_commandes` jetée en silence quand le CA est demandé et la part passe en
    # étiquette ; ou la colonne dessinée, ou l'étiquette, comptée comme omise.
    resolu = resolu_de(REGIONS, titre=TITRE_BRETAGNE, contrats_=CONTRAT_REGIONS, mesure="CA")
    assert encodage_de(resolu).get("etiquette") == "part_ca_pct"

    assert avertis(resolu, "MESURE_OMISE") == [
        {"code": "MESURE_OMISE", "chemin": CHEMIN, "colonnes": ["nb_commandes"]}
    ]


def test_la_reduction_a_une_mesure_nomme_les_autres_dans_l_ordre_de_l_analyse() -> None:
    # Bug attrapé : la réduction existante (cinq mesures, une barre) reste muette ; ou les
    # colonnes omises listées dans un autre ordre que celui du SQL.
    t = table(
        ["ville", "m0", "m1", "m2", "m3", "m4"],
        ["Ville0", 100, 200, 300, 400, 500],
        ["Ville1", 150, 300, 450, 600, 750],
        ["Ville2", 200, 400, 600, 800, 1000],
    )
    resolu = resolu_de(t)
    assert encodage_de(resolu)["valeurs"] == ["m0"]

    assert avertis(resolu, "MESURE_OMISE") == [
        {"code": "MESURE_OMISE", "chemin": CHEMIN, "colonnes": ["m1", "m2", "m3", "m4"]}
    ]


def test_un_tableau_n_omet_aucune_mesure() -> None:
    # Bug attrapé : `MESURE_OMISE` levé sur un tableau, qui montre toutes les colonnes.
    resolu = resolu_de(REGIONS, contrats_=CONTRAT_REGIONS, composition="tableau")

    assert graphique_de(resolu)["composition"] == "tableau"
    assert avertis(resolu, "MESURE_OMISE") == []


# --- Des étiquettes distinctes : `decimales` -----------------------------------------------------


def test_quatre_montants_proches_recoivent_deux_decimales() -> None:
    # Bug attrapé : 1 461 000 et 1 538 000 tous deux « 1,5 M » faute de
    # décimales calculées par Python ; ou une décimale de trop (« 1,461 M »).
    encodage = encodage_de(resolu_de(montants(QUATRE_MONTANTS)))

    assert encodage.get("decimales") == {"ca": 2}


@pytest.mark.parametrize(
    ("valeurs", "attendu"),
    [
        pytest.param(MARGES_BRETAGNE, 3, id="marges-bretagne-3"),
        pytest.param([23500, 35250], 1, id="plancher-compact-1-pas-0"),
        pytest.param([12.7, 12.6, 12.5], 1, id="parts-1"),
        pytest.param([150, 300], 0, id="centaines-0"),
        pytest.param([1.231, 1.234], 3, id="plancher-2-insuffisant"),
        pytest.param([1000000, 1000001], PLAFOND_DECIMALES, id="plafond-3"),
    ],
)
def test_les_decimales_sont_le_plus_petit_nombre_qui_distingue_les_valeurs(
    valeurs: list[Any], attendu: int
) -> None:
    # Bug attrapé : un plancher oublié (« 24 k » et « 35 k » au lieu de « 23,5 k »), un plafond
    # dépassé (`decimales` 7 sur deux valeurs que l'affichage ne peut séparer), ou une boucle qui
    # s'arrête une décimale trop tôt.
    encodage = encodage_de(resolu_de(montants(valeurs)))

    assert encodage.get("decimales") == {"ca": attendu}


def test_la_colonne_d_etiquette_recoit_ses_propres_decimales() -> None:
    # Bug attrapé : `decimales` calculé pour la seule mesure dessinée : l'étiquette de montant
    # garde « 1,5 M » pour la Bretagne et la Provence.
    encodage = encodage_de(
        resolu_de(REGIONS, titre=TITRE_BRETAGNE, contrats_=CONTRAT_REGIONS, mesure="CA")
    )
    assert encodage.get("etiquette") == "part_ca_pct"

    assert encodage.get("decimales") == {"ca": 2, "part_ca_pct": 1}


def test_les_decimales_d_une_transformation_portent_sur_la_vue_transformee() -> None:
    # Bug attrapé : décimales calculées sur la table d'origine, qui n'a pas `ca_part_pct`.
    t = table(["region", "ca"], ["Nord", 435], ["Sud", 365], ["Est", 200])

    encodage = encodage_de(resolu_de(t, transformation="part_du_total"))

    assert encodage["valeurs"] == ["ca_part_pct"]
    assert encodage.get("decimales") == {"ca_part_pct": 1, "ca": 0}


def test_un_tableau_n_a_pas_de_decimales() -> None:
    # Bug attrapé : `decimales` écrit pour un tableau, qui formate chaque cellule à sa façon.
    encodage = encodage_de(resolu_de(montants(QUATRE_MONTANTS), composition="tableau"))

    assert "decimales" not in encodage


# --- ECARTS_INVISIBLES ---------------------------------------------------------------------------


def test_des_barres_a_moins_de_5_pourcent_d_ecart_levent_ecarts_invisibles() -> None:
    # Bug attrapé (support Bretagne) : huit barres à 2,5 % d'écart qui
    # paraissent égales, sans rien dire au modèle.
    resolu = resolu_de(montants(MARGES_BRETAGNE, nom="marge"))

    assert graphique_de(resolu)["composition"] in ("barres", "barres_classees")
    assert avertis(resolu, "ECARTS_INVISIBLES") == [
        {"code": "ECARTS_INVISIBLES", "chemin": CHEMIN, "colonne": "marge"}
    ]


@pytest.mark.parametrize(
    ("valeurs", "leve"),
    [
        pytest.param([100, 95.5], True, id="4-5-pourcent"),
        pytest.param(QUATRE_MONTANTS, False, id="5-0-pourcent-juste-au-dessus"),
        pytest.param([100, 94], False, id="6-pourcent"),
    ],
)
def test_le_seuil_des_ecarts_invisibles_est_5_pourcent_de_la_plus_grande_barre(
    valeurs: list[Any], leve: bool
) -> None:
    # Bug attrapé : seuil pris sur la plus petite barre ou sur la moyenne (1 461 000 à
    # 1 538 000 avertirait), ou comparaison à 5 points au lieu de 5 %.
    resolu = resolu_de(montants(valeurs))

    assert bool(avertis(resolu, "ECARTS_INVISIBLES")) is leve


def test_des_barres_groupees_par_serie_proches_levent_ecarts_invisibles() -> None:
    # Bug attrapé : l'écart mesuré colonne par colonne de la table pivotée, jamais sur toutes
    # les lignes d'une série.
    t = table(
        ["region", "canal", "ca"],
        ["Nord", "web", 1000],
        ["Nord", "magasin", 1010],
        ["Sud", "web", 1020],
        ["Sud", "magasin", 1030],
        ["Est", "web", 1005],
        ["Est", "magasin", 1015],
    )
    resolu = resolu_de(t)

    assert graphique_de(resolu)["composition"] == "barres_groupees"
    assert avertis(resolu, "ECARTS_INVISIBLES") == [
        {"code": "ECARTS_INVISIBLES", "chemin": CHEMIN, "colonne": "ca"}
    ]


def test_une_courbe_proche_ne_leve_pas_ecarts_invisibles() -> None:
    # Bug attrapé : l'avertissement des barres levé sur une courbe, dont l'axe ne part pas de 0.
    t = table(["mois", "ca"], ["2026-01", 1000], ["2026-02", 1010], ["2026-03", 1020])
    resolu = resolu_de(t)

    assert graphique_de(resolu)["composition"] == "courbe"
    assert avertis(resolu, "ECARTS_INVISIBLES") == []


# --- Registre ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "classe"),
    [
        ("TITRE_HORS_DESSIN", avertissements.CONSIGNE),
        ("MESURE_OMISE", avertissements.CONTEXTE),
        ("ECARTS_INVISIBLES", avertissements.CONSIGNE),
    ],
)
def test_les_trois_codes_sont_au_registre_actifs_avec_une_phrase_sans_code_ni_colonne(
    code: str, classe: str
) -> None:
    # Bug attrapé : un code absent du registre vaut `hypothese` et se cache dans le détail du
    # tour ; ou une phrase utilisateur qui montre le code ou un nom de colonne.
    assert code in avertissements.REGISTRE
    assert avertissements.classe(code) == classe
    assert avertissements.mode_defaut(code) == "actif"
    texte = avertissements.phrase(code)
    assert texte != avertissements.PHRASE_INCONNUE
    assert code not in texte
    assert "_" not in texte


# --- Par `supports.composer` : publication, lignes du modèle, versions d'avant -------------------

G0 = CHEMIN
VALEURS_REGIONS = ("12,7", "12.7", "1527000", "1 527 000", "Bretagne", "410")


class Projet:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]

    def deposer(self, nom: str, t: Table) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(t[0])
        ecrivain.writerows(t[1])
        projets.ajouter_source(self.racine, self.id, f"{nom}.csv", f.getvalue().encode("utf-8"))

    def sensible(self, table_: str, *noms: str) -> None:
        c = contrats.lire_contrat(self.racine, self.id, table_)
        for col in c["colonnes"]:
            if col["nom"] in noms:
                col["sensible"] = True
        contrats.definir_contrat(self.racine, self.id, table_, c)

    def interroger(self, id_analyse: str, sql: str) -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, "Par région")
        assert resultat.ok, resultat.texte

    def composer(self, d: dict[str, Any], **options: Any) -> Any:
        resultat = supports.composer(self.racine, self.id, d, **options)
        assert resultat.ok is True, resultat.texte
        assert resultat.fiche is not None
        return resultat

    def version(self, fiche: dict[str, Any]) -> Path:
        return (
            self.racine
            / "projets"
            / self.id
            / "supports"
            / fiche["support"]
            / (f"v{fiche['version']}")
        )

    def json_de(self, fiche: dict[str, Any], nom: str) -> dict[str, Any]:
        return json.loads((self.version(fiche) / nom).read_text(encoding="utf-8"))

    def lire(self, fiche: dict[str, Any]) -> dict[str, Any]:
        return supports.lire_support(self.racine, self.id, fiche["support"], fiche["version"])[
            "support"
        ]


def demande_de(analyse: str, titre: str, **champs: Any) -> dict[str, Any]:
    return {
        "titre": "Bilan régional",
        "sections": [
            {"titre": "Régions", "diapositives": [{"analyse": analyse, "titre": titre, **champs}]}
        ],
        "conclusion": ["Renforcer le réseau."],
    }


def graphiques_ecrits(support: dict[str, Any]) -> list[dict[str, Any]]:
    return [g for d in support["diapositives"] for g in d.get("graphiques") or []]


def lignes(textes: Sequence[str], code: str) -> list[str]:
    """Les lignes qui commencent par `code`, sans la puce « - » du retour de l'outil."""
    propres = (ligne.removeprefix("- ") for texte in textes for ligne in texte.splitlines())
    return [ligne for ligne in propres if ligne.startswith(code)]


@pytest.fixture
def p(tmp_path: Path) -> Projet:
    projet = Projet(tmp_path / "donnees")
    projet.deposer("ventes", REGIONS)
    projet.interroger(
        "par-region",
        "SELECT region, ca, nb_commandes, part_ca_pct FROM ventes ORDER BY ca DESC",
    )
    return projet


def test_un_titre_hors_de_la_composition_demandee_est_publie_avec_titre_hors_dessin(
    p: Projet,
) -> None:
    # Bug attrapé : un refus (la spec 85 réduit les allers-retours, celle-ci n'en ajoute pas) ;
    # une ligne qui ne nomme pas les deux colonnes ou ne dit pas quoi faire ; une valeur
    # (12,7, la Bretagne) qui sort dans l'avertissement.
    resultat = p.composer(
        demande_de("par-region", TITRE_BRETAGNE, mesure="CA"), forme_demandee="anneau"
    )

    ecrit = p.json_de(resultat.fiche, "support.json")
    (g,) = graphiques_ecrits(ecrit)
    assert (g["composition"], g["encodage"]["valeurs"]) == ("anneau", ["ca"])
    attendu = {
        "code": "TITRE_HORS_DESSIN",
        "chemin": G0,
        "colonne": "part_ca_pct",
        "dessinee": "ca",
    }
    assert [a for a in ecrit.get("avertissements") or [] if a.get("code") == attendu["code"]] == [
        attendu
    ]
    for source in (resultat.fiche["avertissements"], [resultat.texte]):
        (ligne,) = lignes(source, "TITRE_HORS_DESSIN")
        assert ligne.startswith(f"TITRE_HORS_DESSIN : {G0}")
        assert "part_ca_pct" in ligne
        assert re.search(r"(?<![\w])ca(?![\w])", ligne)
        assert "mesure" in ligne
        for valeur in VALEURS_REGIONS:
            assert valeur not in ligne, valeur


def test_la_ligne_mesure_omise_nomme_les_colonnes_sans_valeur(p: Projet) -> None:
    # Bug attrapé : l'omission écrite dans `support.json` mais jamais dite au modèle, ou une
    # ligne qui cite des cellules de la colonne omise.
    resultat = p.composer(demande_de("par-region", TITRE_NEUTRE, mesure="CA"))

    (ligne,) = lignes(resultat.fiche["avertissements"], "MESURE_OMISE")
    assert ligne.startswith(f"MESURE_OMISE : {G0}")
    assert "nb_commandes" in ligne
    for valeur in VALEURS_REGIONS:
        assert valeur not in ligne, valeur


def test_la_ligne_ecarts_invisibles_propose_un_tableau_ou_l_ecart_a_la_moyenne(
    tmp_path: Path,
) -> None:
    # Bug attrapé : l'avertissement levé sans marche à suivre, ou avec les montants des barres.
    projet = Projet(tmp_path / "donnees")
    projet.deposer("marges", montants(MARGES_BRETAGNE, nom="marge"))
    projet.interroger("marges", "SELECT magasin, marge FROM marges ORDER BY marge DESC")

    resultat = projet.composer(demande_de("marges", "Les magasins se tiennent"))

    (ligne,) = lignes(resultat.fiche["avertissements"], "ECARTS_INVISIBLES")
    assert ligne.startswith(f"ECARTS_INVISIBLES : {G0}")
    assert "marge" in ligne
    assert "tableau" in ligne
    assert "moyenne" in ligne
    assert not re.search(r"\d{4}", ligne.removeprefix(f"ECARTS_INVISIBLES : {G0}"))


def test_une_version_publiee_ecrit_decimales_dans_l_encodage_de_support_json(
    tmp_path: Path,
) -> None:
    # Bug attrapé : `decimales` calculé à la lecture (une ancienne version changerait d'aspect)
    # ou jamais écrit : le web retombe sur « 1,5 M » pour les quatre barres.
    projet = Projet(tmp_path / "donnees")
    projet.deposer("montants", montants(QUATRE_MONTANTS))
    projet.interroger("quatre", "SELECT magasin, ca FROM montants ORDER BY ca DESC")

    resultat = projet.composer(demande_de("quatre", "Les magasins se resserrent"))

    (g,) = graphiques_ecrits(projet.json_de(resultat.fiche, "support.json"))
    assert g["encodage"].get("decimales") == {"ca": 2}


@pytest.mark.parametrize(
    ("champs", "format_attendu"),
    [
        pytest.param({}, 1, id="format-1"),
        pytest.param({"encadres": [{"colonne": "ca", "ligne": 1}]}, 2, id="format-2"),
    ],
)
def test_une_version_d_avant_la_spec_sans_decimales_se_relit_et_se_dessine_comme_avant(
    tmp_path: Path, champs: dict[str, Any], format_attendu: int
) -> None:
    # Bug attrapé : la lecture exige `decimales` (KeyError sur une version d'avant), ou le
    # recalcule et l'ajoute, ce qui change l'aspect d'une version publiée.
    projet = Projet(tmp_path / "donnees")
    projet.deposer("montants", montants(QUATRE_MONTANTS))
    projet.interroger("quatre", "SELECT magasin, ca FROM montants ORDER BY ca DESC")
    resultat = projet.composer(demande_de("quatre", "Les magasins se resserrent", **champs))
    (avant,) = graphiques_ecrits(projet.lire(resultat.fiche))
    chemin = projet.version(resultat.fiche) / "support.json"
    ecrit = json.loads(chemin.read_text(encoding="utf-8"))
    assert ecrit["format"] == format_attendu
    for g in graphiques_ecrits(ecrit):
        g["encodage"].pop("decimales", None)
    chemin.write_text(json.dumps(ecrit, ensure_ascii=False), encoding="utf-8")

    (relu,) = graphiques_ecrits(projet.lire(resultat.fiche))

    assert "decimales" not in relu["encodage"]
    assert relu["donnees"] == avant["donnees"]
    assert relu["composition"] == avant["composition"]
    assert relu["encodage"]["valeurs"] == avant["encodage"]["valeurs"]


# --- Ajout de l'agent principal (rejeu de la série du 17, sans modèle) ---------------------------

# Deux montants et un taux sur deux années : le titre cite le CA (dessiné) et la marge (non dessinée).
ANNUEL = table(
    ["annee", "ca", "marge", "taux_marge"],
    ["2023", 293435, 94554, 32.2],
    ["2024", 322830, 100425, 31.1],
)
CONTRAT_ANNUEL = contrat(colonne("ca", unite="€"), colonne("marge", unite="€"), taux("taux_marge"))


def test_la_regle_1_ne_cache_pas_un_nombre_du_titre_deja_dessine() -> None:
    # Bug attrapé (rejeu du 17, « 2024 : 322 830 € de CA pour 100 425 € de marge ») : la règle 1
    # remplace le CA dessiné par la marge, et 322 830 quitte le dessin sans avertissement.
    resolu = resolu_de(
        ANNUEL,
        titre="2024 : 322 830 € de CA pour 100 425 € de marge",
        contrats_=CONTRAT_ANNUEL,
        composition="courbe",
    )

    assert "ca" in encodage_de(resolu)["valeurs"]
    hors = avertis(resolu, "TITRE_HORS_DESSIN")
    assert [(a["colonne"], a["dessinee"]) for a in hors] == [("marge", "ca")]


def test_au_rejeu_une_part_dessinee_par_la_regle_1_garde_le_montant_en_etiquette() -> None:
    # Bug attrapé (relecture) : la v1 montre « 12,7 % (1,5 M €) », le rejeu (colonnes reprises
    # `part_ca_pct`) perd le montant et le range dans MESURE_OMISE.
    v1 = encodage_de(resolu_de(REGIONS, titre=TITRE_BRETAGNE, contrats_=CONTRAT_REGIONS))
    rejeu = encodage_de(
        resolu_de(REGIONS, titre=TITRE_BRETAGNE, contrats_=CONTRAT_REGIONS, mesures=v1["valeurs"])
    )

    assert (v1["valeurs"], v1.get("etiquette")) == (["part_ca_pct"], "ca")
    assert (rejeu["valeurs"], rejeu.get("etiquette")) == (["part_ca_pct"], "ca")


def test_de_toutes_petites_valeurs_n_ont_pas_de_decimales_qui_les_ecrasent() -> None:
    # Bug attrapé (relecture) : 0,0004 et 0,0002 reçoivent 3 décimales et s'affichent « 0 ».
    assert rendu.decimales(["0.0004", "0.0002"]) is None
    assert rendu.decimales(["0.121", "0.124"]) == 3
    assert rendu.decimales(["0.5", "0.25"]) == 2
