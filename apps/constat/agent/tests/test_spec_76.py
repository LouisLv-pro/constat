"""Spec 76 (composition demandée) : le champ `composition` de `composer_support`, ses refus,
les versions déjà écrites, la ligne « Graphiques possibles » d'`interroger`, Jev et le contexte
fixe. Par `supports.composer`, l'agent de `build_agent` (faux modèle), `modifier_textes`,
`restaurer` et `automatisations.rejouer`. Ni réseau ni clé.

Formes que la spec ne fixe pas et que ces tests fixent :
- le graphique publié se lit dans `supports/<support>/v<version>/support.json`, `support` et
  `version` venant de la fiche rendue par `composer` ;
- un refus de forme garde le format des autres refus de forme (`- <chemin> : <message>`), le
  chemin du champ finissant par `.composition` ;
- `COMPOSITION_IMPOSSIBLE` : seul ce que la spec 76 dit est vérifié (défaut pris, code absent
  de `fiche["avertissements"]`). Le canal qui le rend au modèle dépend du registre de la
  spec 74, pas encore écrit.

Spec 85 : la forme vient des mots de l'utilisateur, lus par le lexique de la spec 76 ; une
`composition` envoyée par le modèle est ignorée, jamais refusée. Ces tests passent par l'agent
(faux modèle, demande sans `polarite`) et lisent le support publié.
"""

import copy
import csv
import io
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver

from constat import automatisations, config, decisions, projets, rendu, requetes, supports
from constat.graph import build_agent
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

QUINZE = (
    "courbe",
    "barres",
    "barres_groupees",
    "barres_empilees",
    "chiffre_cle",
    "rangee_kpi",
    "contributions",
    "kpi_tendance",
    "barres_courbe",
    "cascade",
    "realise_objectif",
    "tableau",
    "anneau",
    "barres_classees",
    "aire",
)
ALIAS = {
    "camembert": "anneau",
    "secteurs": "anneau",
    "donut": "anneau",
    "pie": "anneau",
    "aires": "aire",
    "area": "aire",
    "classement": "barres_classees",
    "top": "barres_classees",
    "palmares": "barres_classees",
    "histogramme": "barres",
    "colonnes": "barres",
    "bar": "barres",
    "ligne": "courbe",
    "line": "courbe",
    "evolution": "courbe",
    "table": "tableau",
    "kpi": "chiffre_cle",
}
# Fragment propre à la marche à suivre de la spec 63 (une seule fois dans le texte).
MARCHE = "analyse dédiée"
PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)
PLAFOND_CONTEXTE_FIXE_MESURE = 11_600  # mesure compilée active (décision 0041, spec 115)
R8 = ["barres", "barres_classees", "anneau", "tableau"]
R5 = ["courbe", "barres", "aire", "kpi_tendance", "tableau"]

# Analyses aux noms de la source `ventes` du projet de test : `ca` y est une mesure additive
# (contrat prérempli), l'anneau est donc possible par ville.
PAR_VILLE = [
    {"ville": "Paris", "ca": 420},
    {"ville": "Lyon", "ca": 310},
    {"ville": "Lille", "ca": 180},
]
PAR_MOIS = [
    {"mois": "2026-01", "ca": 310},
    {"mois": "2026-02", "ca": 290},
    {"mois": "2026-03", "ca": 310},
]
PAR_MOIS_BIS = [
    {"mois": "2026-01", "ca": 320},
    {"mois": "2026-02", "ca": 300},
    {"mois": "2026-03", "ca": 330},
]
TOTAL = [{"perimetre": "France", "ca": 910}]
# Une série de mois aux noms et valeurs qu'aucune phrase ordinaire ne contient.
COLONNES_FACTURE = ("mois_facture", "ca_facture")
PAR_MOIS_FACTURE = [
    {"mois_facture": "2024-01", "ca_facture": 23517},
    {"mois_facture": "2024-02", "ca_facture": 24813},
    {"mois_facture": "2024-03", "ca_facture": 26129},
    {"mois_facture": "2024-04", "ca_facture": 25431},
]
# Spec 63 : une période et trois mesures d'unités différentes.
LIGNES_UNE_PERIODE: list[dict[str, Any]] = [
    {"mois_facture": "2024-01", "ca_facture": 23500, "marge_brute": 7560, "taux_marge": 32.2},
    {"mois_facture": "2024-02", "ca_facture": 24810, "marge_brute": 7940, "taux_marge": 32.0},
    {"mois_facture": "2024-03", "ca_facture": 26120, "marge_brute": 8610, "taux_marge": 33.0},
    {"mois_facture": "2024-04", "ca_facture": 25430, "marge_brute": 8390, "taux_marge": 33.0},
]

ANALYSE_DE = {
    "anneau": "ventes-par-ville",
    "barres_classees": "ventes-par-ville",
    "barres": "ventes-par-ville",
    "tableau": "ventes-par-ville",
    "aire": "ca-mensuel",
    "courbe": "ca-mensuel",
    "chiffre_cle": "ca-total",
}


# --- Outils ------------------------------------------------------------------------------------


def ecrire_analyse(p: Any, id_analyse: str, lignes: Sequence[dict[str, Any]]) -> None:
    """Une analyse déjà calculée : son CSV et sa fiche, comme les écrit `interroger`."""
    p.analyses.mkdir(parents=True, exist_ok=True)
    with (p.analyses / f"{id_analyse}.csv").open("w", encoding="utf-8", newline="") as f:
        ecrivain = csv.DictWriter(f, fieldnames=list(lignes[0]))
        ecrivain.writeheader()
        ecrivain.writerows(lignes)
    (p.analyses / f"{id_analyse}.json").write_text(
        json.dumps({"sql": "SELECT 1", "description": f"Analyse {id_analyse}"}), encoding="utf-8"
    )


@pytest.fixture
def p(projet: Any) -> Any:
    """Le projet `ventes-test` avec les analyses des compositions demandées."""
    for id_analyse, lignes in (
        ("ventes-par-ville", PAR_VILLE),
        ("ca-mensuel", PAR_MOIS),
        ("ca-mensuel-bis", PAR_MOIS_BIS),
        ("ca-total", TOTAL),
        ("indicateurs-mensuels", LIGNES_UNE_PERIODE),
        ("facture-nord", PAR_MOIS_FACTURE),
        ("facture-sud", PAR_MOIS_FACTURE),
        ("facture-est", PAR_MOIS_FACTURE),
    ):
        ecrire_analyse(projet, id_analyse, lignes)
    return projet


def diapositive(analyse: str | list[str], **champs: Any) -> dict[str, Any]:
    source = {"analyses": analyse} if isinstance(analyse, list) else {"analyse": analyse}
    return {**source, "titre": "Les ventes du trimestre", "polarite": "HIGHER_IS_BETTER", **champs}


def demande_de(*diapositives: dict[str, Any]) -> dict[str, Any]:
    return {
        "titre": "Bilan de l'activité",
        "sections": [{"titre": "Activité", "diapositives": list(diapositives)}],
        "conclusion": ["Suivre les ventes"],
    }


def composer(p: Any, demande: dict[str, Any], **options: Any) -> Any:
    return supports.composer(p.racine, p.id, copy.deepcopy(demande), **options)


def publie(p: Any, demande: dict[str, Any], **options: Any) -> Any:
    resultat = composer(p, demande, **options)
    assert resultat.ok is True, resultat.texte
    return resultat


def graphiques_publies(p: Any, resultat: Any) -> list[dict[str, Any]]:
    """Les graphiques de la version que `resultat` vient de publier."""
    fiche = resultat.fiche
    chemin = p.supports / fiche["support"] / f"v{fiche['version']}" / "support.json"
    support = json.loads(chemin.read_text(encoding="utf-8"))
    return [g for d in support["diapositives"] for g in d.get("graphiques") or []]


def choix(g: dict[str, Any]) -> tuple[str, str]:
    return g["composition"], g["choisie_par"]


def rien_de_publie(p: Any) -> bool:
    return list(p.supports.glob("*/v*")) == []


def sans_polarite(demande: dict[str, Any]) -> dict[str, Any]:
    """La demande telle que le modèle l'envoie depuis la spec 85 : sans `polarite`."""
    d = copy.deepcopy(demande)
    for section in d["sections"]:
        for diapo in section["diapositives"]:
            diapo.pop("polarite", None)
    return d


def demande_par_l_utilisateur(
    p: Any, texte: str, demande: dict[str, Any], faux_modele: Any, appel_outil: Any
) -> ToolMessage:
    """Spec 85 : l'utilisateur écrit `texte`, le faux modèle appelle `composer_support` avec
    `demande` (sans polarité ni composition) ; rend le retour de l'outil."""
    modele = faux_modele(
        appel_outil("composer_support", sans_polarite(demande)), AIMessage(content="Fait.")
    )
    agent = build_agent(modele, InMemorySaver(), racine=p.racine)
    resultat = agent.invoke(
        {"messages": [HumanMessage(content=texte)], "projet": p.id},
        {"configurable": {"thread_id": "fil-76-forme"}},
    )
    (retour,) = [
        m
        for m in resultat["messages"]
        if isinstance(m, ToolMessage) and m.name == "composer_support"
    ]
    return retour


def derniers_graphiques(p: Any) -> list[dict[str, Any]]:
    """Les graphiques de la dernière version publiée, tous supports confondus."""
    versions = list(p.supports.glob("*/v*/support.json"))
    assert versions, "aucune version publiée"
    derniere = max(versions, key=lambda chemin: chemin.stat().st_mtime_ns)
    support = json.loads(derniere.read_text(encoding="utf-8"))
    return [g for d in support["diapositives"] for g in d.get("graphiques") or []]


# --- Le champ `composition` : alias et noms -------------------------------------------------


def test_la_table_des_alias_est_celle_de_la_spec() -> None:
    # Bug attrapé : un alias oublié (« camembert » refusé), ou
    # `composition` gardé comme alias des barres empilées.
    table = dict(vars(rendu).get("ALIAS_COMPOSITIONS") or {})

    assert ALIAS.items() <= table.items()
    assert "composition" not in table


@pytest.mark.parametrize(
    ("demandee", "attendue"),
    [
        *((alias, cible) for alias, cible in ALIAS.items()),
        pytest.param("Camembert", "anneau", id="casse"),
        pytest.param("PALMARÈS", "barres_classees", id="accent-et-casse"),
        pytest.param("Évolution", "courbe", id="accent-initial"),
        pytest.param(" Secteurs ", "anneau", id="espaces"),
    ],
)
def test_chaque_alias_nomme_par_l_utilisateur_choisit_sa_composition(
    p: Any, faux_modele: Any, appel_outil: Any, demandee: str, attendue: str
) -> None:
    # Bug attrapé (spec 85) : l'alias comparé sans `normaliser` (« Camembert » ignoré), traduit
    # vers la mauvaise composition, ou cherché dans les arguments du modèle et non dans la
    # demande de l'utilisateur.
    retour = demande_par_l_utilisateur(
        p,
        f"Fais un support des ventes en {demandee}.",
        demande_de(diapositive(ANALYSE_DE[attendue])),
        faux_modele,
        appel_outil,
    )

    assert retour.status == "success", retour.content
    (g,) = derniers_graphiques(p)
    assert g["composition"] == attendue


def test_une_composition_acceptee_ne_leve_aucun_avertissement(p: Any) -> None:
    # Bug attrapé : un avertissement de composition (ou la marche à suivre) ajouté alors que la
    # composition demandée a été dessinée.
    resultat = publie(p, demande_de(diapositive("ventes-par-ville", composition="anneau")))

    codes = " ".join(resultat.fiche["avertissements"])
    assert "COMPOSITION" not in codes
    assert "INTENTION" not in codes
    assert MARCHE not in resultat.texte


def test_sur_deux_analyses_la_forme_demandee_vaut_pour_les_deux_graphiques(
    p: Any, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé : la forme demandée par l'utilisateur appliquée au premier graphique seulement.
    retour = demande_par_l_utilisateur(
        p,
        "Un support du CA mensuel en aire.",
        demande_de(diapositive(["ca-mensuel", "ca-mensuel-bis"])),
        faux_modele,
        appel_outil,
    )

    assert retour.status == "success", retour.content
    assert [g["composition"] for g in derniers_graphiques(p)] == ["aire", "aire"]


# --- Une composition envoyée par le modèle est ignorée (spec 85) -------------------------------


@pytest.mark.parametrize("valeur", ["radar", "composition", "anneau"])
def test_une_composition_envoyee_par_le_modele_est_ignoree_sans_refus(p: Any, valeur: str) -> None:
    # Bug attrapé (spec 85) : un nom inconnu (ou l'ancienne valeur d'`intention`) refusé, un
    # aller-retour pour une forme que le moteur choisit ; ou la valeur envoyée appliquée.
    resultat = publie(p, demande_de(diapositive("ventes-par-ville", composition=valeur)))

    (g,) = graphiques_publies(p, resultat)
    assert choix(g) == ("barres", "regle")


def test_intention_envoyee_par_le_modele_est_refusee_comme_champ_inconnu(p: Any) -> None:
    # Bug attrapé : l'ancien champ encore accepté du modèle (deux champs pour un même choix).
    resultat = composer(p, demande_de(diapositive("ca-mensuel", intention="evolution")))

    assert resultat.ok is False
    assert re.search(r"\.intention : champ inconnu", resultat.texte), resultat.texte
    assert rien_de_publie(p)


# --- Une forme impossible ne refuse plus le support (spec 85) -----------------------------------


def test_un_anneau_envoye_par_le_modele_sur_une_serie_de_mois_ne_refuse_plus_le_support(
    p: Any,
) -> None:
    # Bug attrapé (spec 85) : un support refusé pour une forme que le modèle n'a plus à choisir,
    # ou l'anneau dessiné sur des mois.
    resultat = publie(p, demande_de(diapositive("facture-nord", composition="anneau")))

    (g,) = graphiques_publies(p, resultat)
    assert choix(g) == ("courbe", "regle")


def test_la_forme_demandee_impossible_est_dite_sans_colonne_ni_valeur(
    p: Any, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé : la ligne qui annonce la forme retenue cite les noms de colonnes ou les valeurs
    # de l'analyse (un alias ou une modalité peut porter une valeur sensible).
    retour = demande_par_l_utilisateur(
        p,
        "Un camembert du CA par mois, dans un support.",
        demande_de(diapositive("facture-nord")),
        faux_modele,
        appel_outil,
    )

    assert retour.status == "success", retour.content
    texte = str(retour.content)
    assert "anneau" in texte or "camembert" in texte.lower(), texte
    valeurs = {str(v) for ligne in PAR_MOIS_FACTURE for v in ligne.values()}
    for interdit in (*COLONNES_FACTURE, *valeurs):
        assert interdit not in texte, interdit


def test_sur_deux_analyses_seul_le_graphique_qui_le_permet_prend_la_forme_demandee(
    p: Any, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé : la forme demandée imposée au graphique qui ne la permet pas (une aire sur des
    # villes), ou retirée aux deux.
    retour = demande_par_l_utilisateur(
        p,
        "Un support du CA en aire.",
        demande_de(diapositive(["ca-mensuel", "ventes-par-ville"])),
        faux_modele,
        appel_outil,
    )

    assert retour.status == "success", retour.content
    mois, villes = derniers_graphiques(p)
    assert mois["composition"] == "aire"
    assert villes["composition"] != "aire"
    assert villes["composition"] in villes["candidates"]


# --- Défaut : le meilleur graphique ------------------------------------------------------------


def test_sans_demande_une_periode_et_trois_mesures_donnent_la_courbe_de_la_premiere(p: Any) -> None:
    # Bug attrapé (« toujours des blocs génériques ») : une analyse à plusieurs mesures reste un
    # tableau tant que le modèle ne demande rien.
    resultat = publie(p, demande_de(diapositive("indicateurs-mensuels")))

    (g,) = graphiques_publies(p, resultat)
    assert choix(g) == ("courbe", "regle")
    assert g["encodage"]["valeurs"] == ["ca_facture"]
    assert g["candidates"][0] == "courbe"
    assert g["candidates"][-1] == "tableau"


# --- Jev ---------------------------------------------------------------------------------------


@pytest.fixture
def jev_actif(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif", raising=False)


def test_jev_actif_est_interroge_sur_une_analyse_a_plusieurs_mesures_sans_demande(
    p: Any, jev_actif: None, faux_classifieur: Any
) -> None:
    # Bug attrapé : la condition « défaut tableau » de la spec 63 gardée, Jev saute ce graphique ;
    # ou une phrase de critère manque pour une composition nouvelle et la `KeyError` avalée le
    # fait taire.
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)

    resultat = publie(p, demande_de(diapositive("indicateurs-mensuels")), classifieur=classifieur)

    assert classifieur.appels >= 1
    (g,) = graphiques_publies(p, resultat)
    assert choix(g) == ("barres", "jev")


def test_une_composition_envoyee_par_le_modele_n_empeche_pas_jev_de_choisir(
    p: Any, jev_actif: None, faux_classifieur: Any
) -> None:
    # Bug attrapé (spec 85) : une composition envoyée par habitude, censée être ignorée, fait
    # encore taire Jev (la règle publie seule).
    classifieur = faux_classifieur(polarite_defaut="barres", confiance=0.95)
    d = demande_de(diapositive("indicateurs-mensuels", composition="courbe"))

    resultat = publie(p, d, classifieur=classifieur)

    assert classifieur.appels >= 1
    (g,) = graphiques_publies(p, resultat)
    assert choix(g) == ("barres", "jev")


def test_criteres_composition_a_une_phrase_distincte_pour_chaque_composition_hors_tableau() -> None:
    # Bug attrapé : `anneau`, `barres_classees` ou `aire` sans phrase (Jev se tait pour tout
    # le support), ou deux options décrites par la même phrase.
    attendues = [c for c in QUINZE if c != "tableau"]
    phrases = [decisions.CRITERES_COMPOSITION.get(c) for c in attendues]

    for composition, phrase in zip(attendues, phrases, strict=True):
        assert isinstance(phrase, str) and phrase.strip(), composition
    assert len(set(phrases)) == len(attendues)


# --- Contexte fixe -----------------------------------------------------------------------------


def _proprietes_des_diapositives(schema: Any) -> list[dict[str, Any]]:
    """Les `properties` de chaque objet du schéma qui décrit une diapositive."""
    trouvees: list[dict[str, Any]] = []
    if isinstance(schema, dict):
        proprietes = schema.get("properties")
        if isinstance(proprietes, dict) and {"titre", "analyse", "analyses"} <= set(proprietes):
            trouvees.append(proprietes)
        for valeur in schema.values():
            trouvees.extend(_proprietes_des_diapositives(valeur))
    elif isinstance(schema, list):
        for valeur in schema:
            trouvees.extend(_proprietes_des_diapositives(valeur))
    return trouvees


@pytest.mark.parametrize("mesure_compilee", [False, True], ids=["mesure-coupee", "mesure-active"])
def test_le_contexte_fixe_reste_sous_son_plafond_sans_composition_ni_intention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mesure_compilee: bool
) -> None:
    # Bug attrapé (spec 85) : `composition` laissée au schéma (le modèle nomme encore une forme
    # sans voir les données), ou `intention` revenue ; le contexte fixe passe le plafond.
    monkeypatch.setattr(config, "MESURE_COMPILEE", mesure_compilee, raising=False)
    outils = creer_outils(tmp_path)
    schemas = [convert_to_openai_tool(o) for o in outils]

    assert [o.name for o in outils] == [
        "interroger",
        "relire",
        "afficher",
        "composer_support",
        "composer_tableau_de_bord",
        "memoriser",
        "enregistrer",
    ]
    taille = len(SYSTEM_PROMPT) + sum(len(json.dumps(s, ensure_ascii=False)) for s in schemas)
    plafond = PLAFOND_CONTEXTE_FIXE_MESURE if mesure_compilee else PLAFOND_CONTEXTE_FIXE
    assert taille <= plafond, taille

    composer_support = next(s for s in schemas if s["function"]["name"] == "composer_support")
    (proprietes,) = _proprietes_des_diapositives(composer_support)
    assert not {"composition", "intention"} & set(proprietes), sorted(proprietes)


# --- « Graphiques possibles » dans le retour d'`interroger` ------------------------------------

SQL_PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
SQL_PAR_MOIS = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"


def retour_d_interroger(
    racine: Path, id_projet: str, sql: str, id_analyse: str, faux_modele, appel_outil, reponse
) -> str:
    """Le texte du message d'outil d'un appel à `interroger` par le faux modèle."""
    modele = faux_modele(
        appel_outil("interroger", {"sql": sql, "id": id_analyse, "description": "Essai"}),
        reponse("Fait."),
    )
    agent = build_agent(modele, InMemorySaver(), racine=racine)
    resultat = agent.invoke(
        {"messages": [{"role": "user", "content": "Calcule."}], "projet": id_projet},
        {"configurable": {"thread_id": "fil-76"}},
    )
    (message,) = [m for m in resultat["messages"] if isinstance(m, ToolMessage)]
    return str(message.content)


def test_le_retour_d_interroger_se_termine_par_les_graphiques_possibles(
    projet: Any, faux_modele, appel_outil, reponse
) -> None:
    # Bug attrapé : le modèle ne sait pas quels graphiques sont possibles avant de composer ; ou
    # la ligne calculée avant le masquage, ou dans un autre ordre que le menu.
    texte = retour_d_interroger(
        projet.racine, projet.id, SQL_PAR_MOIS, "ca-par-mois", faux_modele, appel_outil, reponse
    )

    assert texte.splitlines()[-1] == (
        "Graphiques possibles : courbe, barres, aire, kpi_tendance, tableau."
    )


def test_chaque_graphique_possible_annonce_par_interroger_est_candidat_du_graphique_publie(
    projet: Any, faux_modele, appel_outil, reponse
) -> None:
    # Bug attrapé : la ligne d'`interroger` et les candidates du moteur calculées par deux
    # chemins qui divergent : le modèle annonce une forme que le moteur ne dessinera pas.
    texte = retour_d_interroger(
        projet.racine, projet.id, SQL_PAR_VILLE, "ca-par-ville", faux_modele, appel_outil, reponse
    )
    derniere = texte.splitlines()[-1]
    assert derniere.startswith("Graphiques possibles : ") and derniere.endswith(".")
    noms = derniere.removeprefix("Graphiques possibles : ").removesuffix(".").split(", ")
    assert noms == R8

    resultat = publie(projet, demande_de(diapositive("ca-par-ville")))
    (g,) = graphiques_publies(projet, resultat)
    assert g["candidates"] == noms


def test_un_refus_d_interroger_n_a_pas_la_ligne_des_graphiques_possibles(
    projet: Any, faux_modele, appel_outil, reponse
) -> None:
    # Bug attrapé : la ligne ajoutée à tout retour de l'outil, même sans analyse écrite.
    texte = retour_d_interroger(
        projet.racine,
        projet.id,
        "SELECT colonne_absente FROM ventes",
        "essai-refuse",
        faux_modele,
        appel_outil,
        reponse,
    )

    assert "Graphiques possibles" not in texte


def _projet_clients(racine: Path) -> Any:
    """Projet `clients-test` dont la source `clients` a une colonne sensible (`prenom`, par le
    contrat prérempli), écrit à la main comme le projet de test commun."""
    dossier = racine / "projets" / "clients-test"
    (dossier / "sources").mkdir(parents=True)
    (dossier / "projet.json").write_text(
        json.dumps(
            {"id": "clients-test", "nom": "Clients", "cree_le": "2026-11-13T10:00:00+00:00"}
        ),
        encoding="utf-8",
    )
    (dossier / "glossaire.md").write_text("Montants en euros.", encoding="utf-8")
    (dossier / "sources" / "clients.csv").write_text(
        "prenom,ville,ca\nAlice,Lyon,10\nBruno,Paris,20\nChloe,Lille,30\n", encoding="utf-8"
    )
    profil = {
        "table": "clients",
        "fichier": "clients.csv",
        "lignes": 3,
        "colonnes": [
            {"nom": "prenom", "type": "texte", "manquants": 0, "distincts": 3},
            {"nom": "ville", "type": "texte", "manquants": 0, "distincts": 3},
            {"nom": "ca", "type": "nombre", "manquants": 0, "distincts": 3},
        ],
    }
    (dossier / "sources" / "clients.profil.json").write_text(json.dumps(profil), encoding="utf-8")
    return dossier


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param(
            "SELECT upper(prenom) AS p, sum(ca) AS ca FROM clients GROUP BY 1", id="verrou"
        ),
        pytest.param(
            "SELECT prenom AS client, sum(ca) AS ca FROM clients GROUP BY prenom", id="masquee"
        ),
    ],
)
def test_une_analyse_verrouillee_ou_masquee_annonce_tableau_seul(
    tmp_path: Path, sql: str, faux_modele, appel_outil, reponse
) -> None:
    # Bug attrapé : la ligne calculée avant le masquage annonce des barres que `composer`
    # refusera (et nommerait implicitement une analyse de valeurs sensibles comme dessinable).
    racine = tmp_path.resolve()
    _projet_clients(racine)

    texte = retour_d_interroger(
        racine, "clients-test", sql, "ca-par-client", faux_modele, appel_outil, reponse
    )

    assert texte.splitlines()[-1] == "Graphiques possibles : tableau seul."


# --- Versions déjà écrites : rejeu, édition, restauration ---------------------------------------

SUPPORT = "bilan-mensuel"
LIGNES_VENTES: list[tuple[str, str, int]] = [
    ("Paris", "2026-01", 150),
    ("Paris", "2026-02", 130),
    ("Paris", "2026-03", 140),
    ("Lyon", "2026-01", 100),
    ("Lyon", "2026-02", 110),
    ("Lyon", "2026-03", 100),
    ("Lille", "2026-01", 60),
    ("Lille", "2026-02", 50),
    ("Lille", "2026-03", 70),
]
SANS_FEVRIER = [ligne for ligne in LIGNES_VENTES if ligne[1] != "2026-02"]
REQUETES = {
    "ventes-par-ville": (SQL_PAR_VILLE, "CA par ville, en k€"),
    "ca-mensuel": (SQL_PAR_MOIS, "CA par mois, en k€"),
}
GRAPHIQUE_VILLES = "sections[0].diapositives[0].graphiques[0]"
GRAPHIQUE_MOIS = "sections[0].diapositives[1].graphiques[0]"


def demande_bilan() -> dict[str, Any]:
    mois: dict[str, Any] = {
        "analyse": "ca-mensuel",
        "titre": "Le CA reste stable",
        "sous_titre": "CA mensuel en k€",
        "polarite": "HIGHER_IS_BETTER",
    }
    return {
        "titre": "Bilan mensuel",
        "sous_titre": "Premier trimestre 2026",
        "sections": [
            {
                "titre": "Ventes",
                "diapositives": [
                    {
                        "analyse": "ventes-par-ville",
                        "titre": "Paris mène les ventes",
                        "sous_titre": "CA en k€",
                        "polarite": "HIGHER_IS_BETTER",
                        "commentaire": "Paris reste devant.",
                    },
                    mois,
                ],
            }
        ],
        "conclusion": ["Renforcer Lille"],
    }


class Bilan:
    """Un projet `ventes` construit par l'interface publique, `bilan-mensuel` v1 publié."""

    def __init__(self, racine: Path, demande: dict[str, Any]) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        self.deposer(LIGNES_VENTES)
        for id_analyse, (sql, description) in REQUETES.items():
            resultat = requetes.interroger(racine, self.id, sql, id_analyse, description)
            assert resultat.ok, resultat.texte
        publication = supports.composer(racine, self.id, copy.deepcopy(demande))
        assert publication.ok, publication.texte
        assert publication.fiche is not None
        assert publication.fiche["support"] == SUPPORT

    def deposer(self, lignes: Sequence[tuple[str, str, int]]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(("ville", "mois", "ca"))
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, "ventes.csv", f.getvalue().encode("utf-8"))

    def version(self, n: int) -> Path:
        return self.racine / "projets" / self.id / "supports" / SUPPORT / f"v{n}"

    def json_de(self, n: int, nom: str) -> dict[str, Any]:
        return json.loads((self.version(n) / nom).read_text(encoding="utf-8"))

    def graphique(self, n: int, chemin: str) -> dict[str, Any]:
        support = self.json_de(n, "support.json")
        (g,) = [
            g
            for d in support["diapositives"]
            for g in d.get("graphiques") or []
            if g["chemin"] == chemin
        ]
        return g


@pytest.fixture
def ancien(tmp_path: Path) -> Bilan:
    """`bilan-mensuel` v1 dont le `rejeu.json` a été écrit avant la spec : chaque diapositive
    porte `intention`, et le graphique des villes un `tableau` choisi par le modèle."""
    b = Bilan(tmp_path / "donnees", demande_bilan())
    rejeu = b.json_de(1, "rejeu.json")
    for diapo, intention in zip(
        rejeu["demande"]["sections"][0]["diapositives"], ("table", "geo"), strict=True
    ):
        diapo["intention"] = intention
    rejeu.setdefault("compositions", {})[GRAPHIQUE_VILLES] = "tableau"
    rejeu.setdefault("origines", {})[GRAPHIQUE_VILLES] = "modele"
    (b.version(1) / "rejeu.json").write_text(
        json.dumps(rejeu, ensure_ascii=False), encoding="utf-8"
    )
    return b


def _sans_intention(rejeu: dict[str, Any]) -> bool:
    return all(
        "intention" not in d for s in rejeu["demande"]["sections"] for d in s["diapositives"]
    )


def test_une_version_d_avant_la_spec_s_edite_et_garde_sa_composition(ancien: Bilan) -> None:
    # Bug attrapé : `intention` refusée comme champ inconnu à la relecture de `rejeu.json` :
    # une version publiée avant la spec ne s'édite plus ; ou le tableau choisi perdu.
    fiche = supports.modifier_textes(
        ancien.racine,
        ancien.id,
        SUPPORT,
        1,
        [{"chemin": "sections[0].diapositives[0].commentaire", "texte": "Paris garde sa place."}],
    )

    assert fiche["version"] == 2
    assert choix(ancien.graphique(2, GRAPHIQUE_VILLES)) == ("tableau", "modele")
    assert _sans_intention(ancien.json_de(2, "rejeu.json"))


def test_les_textes_d_une_version_d_avant_la_spec_se_lisent(ancien: Bilan) -> None:
    # Bug attrapé : `lire_textes` valide la demande sans retirer `intention` et lève.
    textes = supports.lire_textes(ancien.racine, ancien.id, SUPPORT, 1)["textes"]

    assert {"chemin": "sections[0].diapositives[0].titre", "texte": "Paris mène les ventes"} in [
        {"chemin": t["chemin"], "texte": t["texte"]} for t in textes
    ]


def test_une_version_d_avant_la_spec_se_rejoue_et_garde_sa_composition(ancien: Bilan) -> None:
    # Bug attrapé : le rejeu d'une automatisation créée avant la spec s'arrête sur `intention`.
    automatisations.creer(ancien.racine, ancien.id, SUPPORT, version=1, titre="Bilan mensuel")

    resultat = automatisations.rejouer(ancien.racine, ancien.id, "bilan-mensuel")

    assert resultat["etat"] == "publie", resultat
    n = resultat["fiche"]["version"]
    assert choix(ancien.graphique(n, GRAPHIQUE_VILLES)) == ("tableau", "modele")
    assert _sans_intention(ancien.json_de(n, "rejeu.json"))


def test_une_version_d_avant_la_spec_se_restaure_et_garde_sa_composition(ancien: Bilan) -> None:
    # Bug attrapé : la restauration (spec 47) relit `rejeu.json` sans retirer `intention`.
    fiche = supports.restaurer(ancien.racine, ancien.id, SUPPORT, 1)

    assert choix(ancien.graphique(fiche["version"], GRAPHIQUE_VILLES)) == ("tableau", "modele")
    assert _sans_intention(ancien.json_de(fiche["version"], "rejeu.json"))


@pytest.fixture
def aire_puis_trou(tmp_path: Path) -> tuple[Bilan, dict[str, Any]]:
    """v1 publiée avant la spec 85 avec une aire demandée par le modèle sur le CA mensuel (son
    `rejeu.json` la porte, comme l'écrivait l'ancien moteur) ; février disparaît de la source, puis
    l'automatisation est rejouée."""
    b = Bilan(tmp_path / "donnees", demande_bilan())
    rejeu = b.json_de(1, "rejeu.json")
    rejeu["demande"]["sections"][0]["diapositives"][1]["composition"] = "aire"
    rejeu.setdefault("compositions", {})[GRAPHIQUE_MOIS] = "aire"
    rejeu.setdefault("origines", {})[GRAPHIQUE_MOIS] = "modele"
    (b.version(1) / "rejeu.json").write_text(
        json.dumps(rejeu, ensure_ascii=False), encoding="utf-8"
    )
    automatisations.creer(b.racine, b.id, SUPPORT, version=1, titre="Bilan mensuel")
    b.deposer(SANS_FEVRIER)
    return b, automatisations.rejouer(b.racine, b.id, "bilan-mensuel")


def test_au_rejeu_une_composition_devenue_impossible_prend_le_defaut_sans_bloquer(
    aire_puis_trou: tuple[Bilan, dict[str, Any]],
) -> None:
    # Bug attrapé : le refus de `composer_support` appliqué au rejeu : une automatisation
    # s'arrête dès que ses données changent de forme ; ou l'aire dessinée sur un mois absent.
    b, resultat = aire_puis_trou

    assert resultat["etat"] == "publie", resultat
    assert choix(b.graphique(resultat["fiche"]["version"], GRAPHIQUE_MOIS)) == ("courbe", "regle")


def test_au_rejeu_le_defaut_pris_porte_composition_impossible_au_chemin_du_graphique(
    aire_puis_trou: tuple[Bilan, dict[str, Any]],
) -> None:
    # Bug attrapé : le défaut pris en silence (le modèle ne sait pas que sa demande n'est plus
    # dessinée), ou l'ancien code `INTENTION_SANS_COMPOSITION` encore émis.
    b, resultat = aire_puis_trou
    assert resultat["etat"] == "publie", resultat
    n = resultat["fiche"]["version"]

    avertissements = b.json_de(n, "support.json").get("avertissements") or []
    assert {"code": "COMPOSITION_IMPOSSIBLE", "chemin": GRAPHIQUE_MOIS} in [
        {"code": a.get("code"), "chemin": a.get("chemin")} for a in avertissements
    ]
    fiche = b.json_de(n, "fiche.json")
    assert "INTENTION_SANS_COMPOSITION" not in " ".join(fiche["avertissements"])
