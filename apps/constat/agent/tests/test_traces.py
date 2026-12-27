"""`constat.traces` : masquage des traces LangSmith (specs 07, 17, 29, 35, 41, 42, 52, 54, 55 et
relectures du lot 3), et branchement du masquage par `make_graph` et `make_graphe_projet`.

Les tests repris des anciens fichiers sont gardés tels quels (intouchables : traces), regroupés
par origine. Des propriétés Hypothesis sur `masquer` (fonction pure) s'y ajoutent.
"""

import base64
import copy
import csv
import importlib
import io
import json
import re
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from constat import (
    certifiees,
    config,
    connaissances,
    contrats,
    metriques,
    projets,
    requetes,
    traces,
)
from constat.graph import make_graph
from constat.graphe_projet import build_graphe_projet
from constat.traces import masquer

FORME_MASQUE = re.compile(r"\[masqué : \d+ caractères\]")


def en_texte(donnees: Any) -> str:
    return json.dumps(donnees, ensure_ascii=False, default=str)


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def entete(title: str, **autres: Any) -> dict[str, Any]:
    return {
        "title": title,
        "description": "",
        "tags": [],
        "tables": [],
        "status": "stable",
    } | autres


# --- Forme du masque et parcours (spec 07, test_durcissement) ----------------------------------


def test_masquer_remplace_contenu_b64_et_html_d_un_dictionnaire_plat():
    donnees = {"action": "ajouter_source", "contenu_b64": "QUJD" * 10, "html": "<p>x</p>"}

    masque = masquer(donnees)

    assert masque["action"] == "ajouter_source"
    for champ, longueur in (("contenu_b64", 40), ("html", 8)):
        assert "masqué" in masque[champ]
        assert str(longueur) in masque[champ]
        assert masque[champ] != donnees[champ]


def test_masquer_donne_la_forme_de_la_spec():
    assert masquer({"html": "abcde"}) == {"html": "[masqué : 5 caractères]"}


def test_masquer_remplace_les_champs_a_toute_profondeur():
    donnees = {
        "inputs": {"entree": {"contenu_b64": "QUJDRA=="}},
        "outputs": {"resultat": [{"html": "<html>bilan</html>", "version": 2}]},
    }

    masque = masquer(donnees)

    assert masque == {
        "inputs": {"entree": {"contenu_b64": "[masqué : 8 caractères]"}},
        "outputs": {"resultat": [{"html": "[masqué : 18 caractères]", "version": 2}]},
    }


def test_masquer_traite_une_liste_de_dictionnaires():
    masque = masquer([{"html": "abc"}, {"nom": "Ventes"}])

    assert masque == [{"html": "[masqué : 3 caractères]"}, {"nom": "Ventes"}]


def test_masquer_laisse_intacte_une_entree_sans_ces_champs():
    donnees = {"action": "ouvrir", "projet": "ventes", "liste": [1, "deux", {"x": None}]}
    avant = copy.deepcopy(donnees)

    assert masquer(donnees) == avant
    assert donnees == avant


def test_masquer_ne_modifie_pas_l_entree():
    donnees = {"entree": {"contenu_b64": "QUJD"}}

    masquer(donnees)

    assert donnees == {"entree": {"contenu_b64": "QUJD"}}


# --- Propriétés de `masquer` (ajout) -----------------------------------------------------------

# Clés que `masquer` juge (masquées seules ou selon leurs voisines) : exclues des clés tirées.
CLES_JUGEES = frozenset(
    {
        "contenu_b64",
        "html",
        "support",
        "logo",
        "repere",
        "sql",
        "certifiee_le",
        "lignes",
        "texte",
        "taille_texte",
        "contexte",
        "ecarts",
        "part_accords",
        "fil",
        "relais",
        "derniers",
        "evenement",
        "motif",
        "avis",
        "action",
        "sources",
        "contrats",
        "colonnes",
        "compte_rendu",
    }
)
CLES = st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=12)
CLES_NEUTRES = CLES.filter(lambda c: c not in CLES_JUGEES)
FEUILLES = st.none() | st.booleans() | st.integers() | st.text(max_size=20)


def donnees_de(cles: st.SearchStrategy[str]) -> st.SearchStrategy[Any]:
    return st.recursive(
        FEUILLES,
        lambda enfants: (
            st.lists(enfants, max_size=4)
            | st.tuples(enfants, enfants)
            | st.dictionaries(cles, enfants, max_size=4)
        ),
        max_leaves=20,
    )


@given(donnees_de(CLES_NEUTRES))
def test_masquer_rend_a_l_identique_une_donnee_sans_cle_masquee(donnees):
    assert masquer(donnees) == donnees


@given(donnees_de(CLES | st.sampled_from(sorted(CLES_JUGEES))))
def test_masquer_ne_modifie_jamais_son_entree(donnees):
    avant = copy.deepcopy(donnees)

    masquer(donnees)

    assert donnees == avant


@given(
    st.text(min_size=1, max_size=40),
    st.lists(st.tuples(st.booleans(), CLES_NEUTRES), max_size=4),
)
def test_un_contenu_b64_a_toute_profondeur_devient_sa_longueur_seule(contenu, chemin):
    donnees: Any = {"contenu_b64": contenu}
    for dans_une_liste, cle in chemin:
        donnees = [donnees] if dans_une_liste else {cle: donnees}

    masque = masquer(donnees)

    feuille = masque
    for dans_une_liste, cle in reversed(chemin):
        feuille = feuille[0] if dans_une_liste else feuille[cle]
    assert feuille == {"contenu_b64": f"[masqué : {len(contenu)} caractères]"}


# --- Spec 17 : documents (test_correctifs_revue_17) --------------------------------------------


@pytest.fixture
def plafonds_17(monkeypatch):
    """Plafonds de la spec 17, posés explicitement."""
    monkeypatch.setattr(config, "MAX_DOCUMENT_KO", 5000, raising=False)
    monkeypatch.setattr(config, "MAX_TEXTE_DOCUMENT", 200_000, raising=False)
    monkeypatch.setattr(config, "MAX_INDEX_DOCUMENTS_CARACTERES", 800, raising=False)
    monkeypatch.setattr(config, "MAX_DOCUMENT_CARACTERES", 4000, raising=False)
    monkeypatch.setattr(config, "MAX_DOCUMENTS_CARACTERES", 8000, raising=False)


def ajouter(connaissances_, projet, nom_fichier: str, texte: str, **en_tete: Any) -> str:
    """Dépose un `.txt` et, si demandé, complète son en-tête. Rend l'id."""
    fiche = connaissances_.ajouter_document(
        projet.racine, projet.id, nom_fichier, texte.encode("utf-8")
    )
    if en_tete:
        connaissances_.definir_entete(
            projet.racine, projet.id, fiche["id"], entete(en_tete.pop("title"), **en_tete)
        )
    return fiche["id"]


def test_le_texte_rendu_par_lire_document_est_masque_dans_les_traces(projet, plafonds_17):
    # Bug attrapé : la sortie de `lire_document` (le document entier) envoyée telle quelle à
    # LangSmith, alors que les sources entières n'y partent jamais.
    texte = "Texte confidentiel du document (marqueur-trace-hgv)."
    ajouter(connaissances, projet, "secret.txt", texte, title="Secret")
    graphe = build_graphe_projet(projet.racine)
    sortie = graphe.invoke({"action": "lire_document", "projet": projet.id, "id": "secret"})
    assert sortie["ok"] is True, sortie

    masque = traces.masquer(sortie)

    assert "marqueur-trace-hgv" not in json.dumps(masque, ensure_ascii=False)
    assert re.fullmatch(r"\[masqué : \d+ caractères\]", masque["resultat"]["texte"])
    assert masque["resultat"]["titre"] == "Secret"  # la fiche reste lisible


def test_les_textes_de_lire_textes_ne_sont_pas_masques():
    # Bug attrapé : toute clé `texte` masquée, les textes courts d'un support deviennent
    # illisibles dans les traces de l'édition (spec 15).
    # Commentaire long (plus long que le document masqué ci-dessus) : un masque au seuil de
    # longueur ne passerait pas ce test.
    commentaire = "Paris devance Lyon et Lille sur le trimestre. " * 9
    sortie = {
        "ok": True,
        "erreur": None,
        "resultat": {
            "textes": [
                {"chemin": "titre", "texte": "Bilan des ventes"},
                {"chemin": "sections.0.diapositives.0.commentaire", "texte": commentaire},
            ]
        },
    }

    assert traces.masquer(sortie) == sortie


def test_les_textes_de_modifier_textes_ne_sont_pas_masques():
    # Bug attrapé : les modifications saisies par l'utilisateur masquées dans l'entrée tracée.
    entree = {
        "action": "modifier_textes",
        "projet": "ventes-test",
        "support": "bilan",
        "version": 1,
        "modifications": [{"chemin": "titre", "texte": "Ventes du trimestre"}],
    }

    assert traces.masquer(entree) == entree


# --- Spec 35 : passages d'un document (test_spec_35) -------------------------------------------


@pytest.fixture
def plafonds_35(monkeypatch: pytest.MonkeyPatch) -> None:
    """Réglages des specs 17 et 35, posés explicitement."""
    for nom, valeur in {
        "MAX_PASSAGE_CARACTERES": 1200,
        "MAX_PASSAGES_PAR_DOCUMENT": 400,
        "MAX_DOCUMENT_CARACTERES": 4000,
        "MAX_DOCUMENTS_CARACTERES": 8000,
        "MAX_TEXTE_DOCUMENT": 200_000,
        "MAX_DOCUMENT_KO": 5000,
        "DECISIONS_ACTIVES": True,
        "SEUIL_HORS_SUJET": 0.15,
        "MIN_CARACTERES_GARDE": 12,
        "SEUIL_DOCUMENT_UTILE": 0.7,
    }.items():
        monkeypatch.setattr(config, nom, valeur, raising=False)


def deposer_document(
    projet: Any,
    nom_fichier: str,
    contenu: str | bytes,
    **en_tete: Any,
) -> dict[str, Any]:
    octets = contenu.encode("utf-8") if isinstance(contenu, str) else contenu
    fiche = connaissances.ajouter_document(projet.racine, projet.id, nom_fichier, octets)
    if en_tete:
        titre = en_tete.pop("title", fiche["titre"])
        connaissances.definir_entete(
            projet.racine, projet.id, fiche["id"], entete(titre, **en_tete)
        )
        # Relit la fiche à jour après modification de l'en-tête.
        (fiche,) = [
            d for d in connaissances.lister(projet.racine, projet.id) if d["id"] == fiche["id"]
        ]
    return fiche


def test_lire_document_rend_les_passages_sans_fuite_de_texte_dans_les_traces(projet, plafonds_35):
    # Bug attrapé : `lire_document` ne rend pas la liste des sections/passages pour l'interface,
    # ou y met le texte complet du passage qui fuiterait en clair dans les traces LangSmith.
    texte = (
        "## Introduction\n\nContenu confidentiel secret-trace-35-a.\n\n"
        "## Conclusion\n\nAutre contenu confidentiel secret-trace-35-b."
    )
    fiche = deposer_document(projet, "secret.md", texte, title="Rapport confidentiel")
    graphe = build_graphe_projet(projet.racine)

    sortie = graphe.invoke({"action": "lire_document", "projet": projet.id, "id": fiche["id"]})

    assert sortie["ok"] is True, sortie
    resultat = sortie["resultat"]
    assert "passages" in resultat
    assert len(resultat["passages"]) == 2
    assert [(p["n"], p["section"]) for p in resultat["passages"]] == [
        (1, "Introduction"),
        (2, "Conclusion"),
    ]
    masque = traces.masquer(sortie)
    serialise = json.dumps(masque, ensure_ascii=False)
    assert "secret-trace-35-a" not in serialise
    assert "secret-trace-35-b" not in serialise


# --- Spec 29 : lignes et repères (test_spec_29) ------------------------------------------------


def test_les_traces_masquent_lignes_et_repere_a_toute_profondeur():
    # Bug attrapé : `lignes` et `repere` partent en clair dans LangSmith (seuls `html` et
    # `contenu_b64` étaient masqués avant la spec).
    donnees = {
        "outputs": {
            "resultat": {
                "confiance": "verifie",
                "analyses": [
                    {"id": "contacts", "sql": "SELECT 1", "lignes": [{"ville": "Lyon", "ca": 310}]}
                ],
                "preuves": [
                    {
                        "chemin": "titre",
                        "nombres": [
                            {
                                "nombre": "310",
                                "cellules": [
                                    {"colonne": "ca", "ligne": 2, "repere": {"ville": "Lyon"}}
                                ],
                            }
                        ],
                    }
                ],
            }
        }
    }

    masque = masquer(donnees)

    resultat = masque["outputs"]["resultat"]
    cellule = resultat["preuves"][0]["nombres"][0]["cellules"][0]
    for valeur in (resultat["analyses"][0]["lignes"], cellule["repere"]):
        assert isinstance(valeur, str)
        assert FORME_MASQUE.fullmatch(valeur)
    assert "Lyon" not in json.dumps(masque, ensure_ascii=False)
    # Le reste est intact : seul ce qui porte des cellules est masqué.
    assert resultat["confiance"] == "verifie"
    assert resultat["analyses"][0]["sql"] == "SELECT 1"
    assert cellule["ligne"] == 2
    assert cellule["colonne"] == "ca"


# --- Spec 55 : support lu et logo (test_spec_55_bascule) ---------------------------------------


def test_la_trace_masque_le_support_lu_et_le_logo_mais_garde_l_id_d_un_support():
    # Bug attrapé : la structure et ses données partent dans LangSmith.
    sortie = masquer(
        {"resultat": {"support": {"titre": "Paris"}, "logo": "data:image/png;base64,AAAA"}}
    )
    assert "Paris" not in json.dumps(sortie)
    assert "AAAA" not in json.dumps(sortie)
    assert masquer({"support": "bilan-des-ventes"}) == {"support": "bilan-des-ventes"}
    assert masquer({"logo": "logo.svg"}) == {"logo": "logo.svg"}
    assert "<p>" not in json.dumps(masquer({"html": "<p>x</p>"}))


# --- Relecture du lot 3, b : SQL certifié (test_relecture_lot3_b) ------------------------------

EMAIL_B = "jean.dupont@exemple.fr"
CODE_B = (
    "CL-7781"  # code client : pas sensible au préremplissage du contrat, à la différence d'email
)
CLIENTS_B = [
    (EMAIL_B, CODE_B, "Paris", 120),
    ("zoe.marchal@exemple.fr", "CL-4410", "Lyon", 80),
    ("leo.brunet@exemple.fr", "CL-2093", "Paris", 60),
]
SQL_JEAN = f"SELECT sum(ca) AS ca FROM clients WHERE email = '{EMAIL_B}'"
QUESTION_JEAN = "chiffre d'affaires du client jean dupont"


class ProjetB:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, nom: str = "Ventes") -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]

    def deposer(self, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> dict:
        return projets.ajouter_source(self.racine, self.id, f"{table}.csv", csv_de(entete, lignes))

    def interroger(self, id_analyse: str, sql: str, description: str = "Analyse") -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def certifier(self, id_analyse: str, question: str) -> dict[str, Any]:
        return certifiees.certifier(self.racine, self.id, id_analyse, question)

    def marquer_sensibles(self, table: str, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, table)
        for colonne in contrat["colonnes"]:
            if colonne["nom"] in noms:
                colonne["sensible"] = True
        contrats.definir_contrat(self.racine, self.id, table, contrat)

    def graphe(self, **entree: Any) -> dict[str, Any]:
        return build_graphe_projet(self.racine).invoke({"projet": self.id, **entree})  # type: ignore[arg-type]


@pytest.fixture
def clients_b(tmp_path: Path) -> ProjetB:
    p = ProjetB(tmp_path / "donnees", "Clients")
    p.deposer("clients", ("email", "code", "ville", "ca"), CLIENTS_B)
    return p


def test_b1_ni_les_traces_ni_la_raison_ne_portent_la_constante(clients_b):
    # Bug attrapé : la sortie de l'action `ouvrir` (ou `certifier_requete`) part dans LangSmith
    # avec le SQL certifié en clair ; `traces.masquer` ne le retire pas. L'interface, elle, garde
    # le SQL : c'est la donnée de l'utilisateur, qui l'a certifiée.
    clients = clients_b
    clients.marquer_sensibles("clients", "email")
    clients.interroger("ca-jean", SQL_JEAN)
    certifiee = clients.graphe(
        action="certifier_requete", analyse="ca-jean", question=QUESTION_JEAN
    )
    ouvert = clients.graphe(action="ouvrir")

    assert ouvert["resultat"]["certifiees"][0]["sql"] == SQL_JEAN  # l'interface garde le SQL
    # Le profil des sources (exemples de valeurs) n'est pas l'objet de la spec 30.
    for sortie in (certifiee, {"certifiees": ouvert["resultat"]["certifiees"]}):
        assert EMAIL_B not in json.dumps(traces.masquer(sortie), ensure_ascii=False)


# --- Relecture du lot 3, c : journal et profil d'`ouvrir` (test_relecture_lot3_c) --------------

SECRET_C = "Motif-SECRET-qzx7 : la réponse oublie Quimper"
ENTETE_C = ("date", "ville", "produit", "canal", "ca", "marge")
FAITS_C: list[tuple[Any, ...]] = [
    ("2026-01-10", "Paris", "Alpha", "web", 7, 2),
    ("2026-02-10", "Paris", "Alpha", "web", 60, 30),
    ("2026-02-10", "Paris", "Beta", "magasin", 40, 10),
    ("2026-02-10", "Lyon", "Alpha", "web", 50, 25),
    ("2026-02-10", "Lyon", "Beta", "partenaire", 30, 6),
    ("2026-02-10", "Lille", "Alpha", "magasin", 10, 5),
    ("2026-02-10", "Lille", "Gamma", "web", 10, 2),
    ("2026-02-10", "Nantes", "Gamma", "partenaire", 10, 3),
    ("2026-03-10", "Paris", "Alpha", "web", 50, 20),
    ("2026-03-10", "Paris", "Beta", "magasin", 41, 12),
    ("2026-03-10", "Lyon", "Alpha", "partenaire", 20, 10),
    ("2026-03-10", "Lyon", "Beta", "web", 22, 4),
    ("2026-03-10", "Lille", "Alpha", "magasin", 15, 6),
    ("2026-03-10", "Lille", "Gamma", "web", 10, 3),
    ("2026-03-10", "Nantes", "Gamma", "partenaire", 10, 4),
]
CA_C = {
    "id": "ca",
    "libelle": "Chiffre d'affaires",
    "description": "Métrique de test.",
    "table": "ventes",
    "expression": "sum(ca)",
    "filtre": "",
    "unite": "k€",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": [],
}


def nouveau_projet(racine: Path, nom: str, tables: dict[str, tuple[Sequence[str], Any]]) -> str:
    identifiant = projets.creer_projet(racine, nom)["id"]
    for table, (entete_, lignes) in tables.items():
        projets.ajouter_source(racine, identifiant, f"{table}.csv", csv_de(entete_, lignes))
    return identifiant


def modifier_contrat(racine: Path, id_projet: str, table: str, colonne: str, **champs: Any) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    next(c for c in contrat["colonnes"] if c["nom"] == colonne).update(champs)
    contrats.definir_contrat(racine, id_projet, table, contrat)


def graphe_c(racine: Path, **entree: Any) -> dict[str, Any]:
    return build_graphe_projet(racine).invoke(entree)  # type: ignore[arg-type]


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def base_c(racine: Path) -> SimpleNamespace:
    id_projet = nouveau_projet(racine, "Ventes relecture", {"ventes": (ENTETE_C, FAITS_C)})
    metriques.definir(racine, id_projet, [CA_C])
    return SimpleNamespace(racine=racine, id=id_projet, dossier=racine / "projets" / id_projet)


def avis_bas(base_: SimpleNamespace) -> tuple[dict[str, Any], dict[str, Any]]:
    entree = {
        "action": "donner_avis",
        "projet": base_.id,
        "avis": "bas",
        "motif": SECRET_C,
        "cible": "reponse",
        "message": "run-123",
        "fil": "fil-1",
    }
    sortie = graphe_c(base_.racine, **entree)
    assert sortie["ok"] is True, sortie
    return entree, sortie


def test_le_motif_d_un_avis_ne_part_pas_dans_la_trace_de_donner_avis(base_c):
    # Bug attrapé : le motif (texte libre de l'utilisateur) part dans l'entrée et la sortie de
    # `donner_avis` tracées par LangSmith : le journal quitte le poste (spec 32).
    entree, sortie = avis_bas(base_c)

    assert SECRET_C not in en_texte(traces.masquer(entree))
    assert SECRET_C not in en_texte(traces.masquer(sortie))
    assert SECRET_C in en_texte(sortie)  # l'interface, elle, le reçoit


def test_le_motif_d_un_refus_reste_lisible_dans_la_trace():
    # Bug attrapé : `motif` masqué partout : les codes fixes d'un refus (sans gravité) et le
    # cas témoin d'un refus de support deviennent illisibles dans LangSmith.
    refus = {"type": "refus_support", "details": {"motif": "chiffres", "regles": []}}

    assert traces.masquer(refus) == refus
    assert traces.masquer({"motif": "sql"}) == {"motif": "sql"}


def test_le_profil_d_une_colonne_sensible_ne_part_pas_dans_la_trace_d_ouvrir(racine):
    # Bug attrapé : la sortie d'`ouvrir` porte les exemples (texte) et l'étendue (nombre) du profil
    # d'une colonne sensible, en clair dans la trace LangSmith.
    entete_ = ("ville", "courriel", "salaire", "ca")
    lignes = [
        ("Quimper", "zebulon.qzx@exemple.fr", 48213, 10),
        ("Brest", "ysolde.qzx@exemple.fr", 97354, 20),
        ("Quimper", "xaviera.qzx@exemple.fr", 51127, 30),
    ]
    id_projet = nouveau_projet(racine, "Sensible", {"rh": (entete_, lignes)})
    modifier_contrat(racine, id_projet, "rh", "courriel", sensible=True)
    modifier_contrat(racine, id_projet, "rh", "salaire", sensible=True)

    sortie = graphe_c(racine, action="ouvrir", projet=id_projet)

    assert sortie["ok"] is True, sortie
    trace = en_texte(traces.masquer(sortie))
    for valeur in ("zebulon.qzx", "ysolde.qzx", "xaviera.qzx", "48213", "97354", "51127"):
        assert valeur not in trace, valeur
    assert "Quimper" in trace  # exemples d'une colonne non sensible, gardés
    assert "zebulon.qzx@exemple.fr" in en_texte(sortie)  # l'interface les affiche


# --- Relecture du lot 3, e : assistant, dépôt, relais (test_relecture_lot3_e) ------------------

EMAIL_E = "zoe.marchal@exemple.fr"
SALAIRE_E = "48213"
CSV_VENTES_E = (
    "ville,mois,ca,contact,salaire\n"
    f"Paris,2026-01,150,{EMAIL_E},{SALAIRE_E}\n"
    "Paris,2026-02,160,leo.brunet@exemple.fr,51977\n"
    "Lyon,2026-01,100,ines.garnier@exemple.fr,39751\n"
    "Lyon,2026-02,102,hugo.lemaire@exemple.fr,44059\n"
).encode()
SECRETS_E = (EMAIL_E, SALAIRE_E, "leo.brunet@exemple.fr", "51977")


def marquer_sensibles_e(racine: Path, id_projet: str, table: str, *noms: str) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in noms
    contrats.definir_contrat(racine, id_projet, table, contrat)


def projet_sensible_e(racine: Path, nom: str = "Ventes E") -> str:
    id_projet = projets.creer_projet(racine, nom)["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES_E)
    marquer_sensibles_e(racine, id_projet, "ventes", "contact", "salaire")
    return id_projet


@pytest.fixture
def racine_e(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    dossier = tmp_path / "donnees"
    dossier.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", dossier, raising=False)
    return dossier


def test_le_contexte_non_textuel_d_un_assistant_est_masque_dans_la_trace():
    # Bug attrapé : seul un `contexte` texte est masqué ; celui de `documenter` (un dict qui porte
    # les valeurs sensibles qu'une proposition ne doit pas reprendre) part en clair.
    etat = {"contexte": {"colonnes": {"contact": "contact"}, "sensibles": [EMAIL_E]}}

    assert EMAIL_E not in en_texte(traces.masquer(etat))


def test_le_profil_rendu_par_un_depot_ne_porte_aucune_valeur_dans_la_trace(racine_e):
    # Bug attrapé : le profil rendu par `ajouter_source` (et la `source` de `creer_depuis_fichier`)
    # porte les exemples et l'étendue d'une colonne sensible, en clair dans la trace, alors que
    # ceux d'`ouvrir` sont masqués.
    # Re-dépôt dont les valeurs sensibles changent (dérive, tests de qualité, compte rendu non
    # vides) : le contrat repris marque `contact` et `salaire`, le profil ne le dit pas.
    racine = racine_e
    nouveaux = ("nadia.qzx@exemple.fr", "60606", "omar.qzx@exemple.fr", "70707")
    csv_neuf = (
        "ville,mois,ca,contact,salaire\n"
        f"Paris,2026-01,150,{nouveaux[0]},{nouveaux[1]}\n"
        f"Lyon,2026-01,100,{nouveaux[2]},{nouveaux[3]}\n"
        f"Lille,2026-03,90,{EMAIL_E},{SALAIRE_E}\n"
    ).encode()
    graphe = build_graphe_projet(racine)
    id_projet = projet_sensible_e(racine)

    redepot = graphe.invoke(
        {
            "action": "ajouter_source",
            "projet": id_projet,
            "nom_fichier": "ventes.csv",
            "contenu_b64": base64.b64encode(csv_neuf).decode(),
        }  # type: ignore[arg-type]
    )
    cree = graphe.invoke(
        {
            "action": "creer_depuis_fichier",
            "nom_fichier": "rh.csv",
            "contenu_b64": base64.b64encode(CSV_VENTES_E).decode(),
        }  # type: ignore[arg-type]
    )

    for sortie in (redepot, cree):
        assert sortie["ok"] is True, sortie
        assert EMAIL_E in en_texte(sortie)  # l'interface les reçoit
        trace = en_texte(traces.masquer(sortie))
        for secret in (*SECRETS_E, *nouveaux):
            assert secret not in trace, secret
        assert '"nom": "salaire"' in trace  # la forme du profil reste lisible


def test_le_fil_de_preparer_relais_et_le_relais_des_metadonnees_sont_masques(monkeypatch):
    # Bug attrapé : l'état du fil passé à `preparer_relais` (messages, résultats d'outils) et le
    # texte du relais porté par les métadonnées d'un fil neuf partent en clair : `hide_metadata`
    # n'est pas branché sur le client LangSmith.
    secret = "Demande-secrete-qzx8"
    entree = {
        "action": "preparer_relais",
        "projet": "ventes",
        "fil": {"messages": [{"type": "human", "content": secret}]},
    }
    assert secret not in en_texte(traces.masquer(entree))
    assert traces.masquer({"fil": "fil-1"}) == {"fil": "fil-1"}  # un identifiant reste lisible

    recus: dict[str, Any] = {}

    def faux_client(**kwargs: Any) -> object:
        recus.update(kwargs)
        return object()

    monkeypatch.setattr(traces.langsmith, "Client", faux_client)
    monkeypatch.setattr(traces.langsmith, "configure", lambda **kwargs: None)
    traces.brancher_masquage.__wrapped__()

    masquer_meta = recus.get("hide_metadata")
    assert callable(masquer_meta), recus
    meta = masquer_meta({"relais": f"Suite de la conversation : {secret}", "thread_id": "t"})
    assert isinstance(meta, dict)
    assert secret not in en_texte(meta)
    assert meta["thread_id"] == "t"


# --- Branchement du masquage par les graphes du serveur (spec 09, graphe projet) ---------------

MODELE_OPENROUTER = "openrouter:anthropic/claude-sonnet-5.5"
MODELE_DEEPSEEK = "deepseek:deepseek-chat"


@pytest.fixture
def donnees(projet: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Dossier des données du projet de test, et deux modèles permis aux agents."""
    monkeypatch.setattr(config, "DATA_DIR", projet.racine, raising=False)
    monkeypatch.setattr(config, "MODELES_PERMIS", [MODELE_OPENROUTER, MODELE_DEEPSEEK])
    return projet


def test_sans_cle_de_modele_make_graph_rend_un_graphe(donnees):
    # Bug attrapé : `init_chat_model` est appelé dans `make_graph` : sans clé, le serveur ne
    # démarre pas et un fil ne se rouvre plus.
    graphe = make_graph()

    assert hasattr(graphe, "invoke")
    assert hasattr(graphe, "get_state")


@pytest.fixture
def module() -> ModuleType:
    return importlib.import_module("constat.graphe_projet")


def reussite(sortie: dict):
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def test_make_graphe_projet_travaille_dans_le_data_dir_de_config(module, tmp_path, monkeypatch):
    config = importlib.import_module("constat.config")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "serveur")
    # Lecture seule : si `DATA_DIR` était lu à l'import, rien n'est écrit dans le vrai dossier.
    dossier = tmp_path / "serveur" / "projets" / "ventes"
    dossier.mkdir(parents=True)
    fiche = {"id": "ventes", "nom": "Ventes", "cree_le": "2026-01-01T00:00:00+00:00"}
    (dossier / "projet.json").write_text(json.dumps(fiche), encoding="utf-8")

    graphe = module.make_graphe_projet()

    # Spec 69 : la fiche listée porte aussi `nb_supports` et `derniere_activite`.
    (listee,) = reussite(graphe.invoke({"action": "lister"}))
    assert {cle: listee[cle] for cle in fiche} == fiche
