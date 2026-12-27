"""Chiffre tiré d'un document cité par son repère `@id` (spec 51, décision 0012), sans modèle.

Groupe de garde : chaque test reprend un ancien test tel quel (mêmes entrées, mêmes
assertions), par l'interface publique : `supports.composer` (argument `documents`, les ids
chargés pour le tour), `citations.Documents` et `citations.titre_court`. Aucun cas n'a été
retiré. Sont ici aussi trois tests que la couverture rattache au module
`chiffres` (titre d'un document cité sans nombre non prouvé, chiffres d'un identifiant de
document) : ils passent par un document déposé, comme les autres.

Deux projets, repris de leurs anciens fichiers : `projet_plan` (spec 51 : document `plan-2026`
en cinq passages, `4,2 M€` aux passages 3 et 5, `7,8 M€` au passage 3) et `projet_d` (relecture
du lot 3 : document `plan-2026` d'une phrase, `4,2 M€`).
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

from constat import citations, connaissances, projets, requetes, supports

COMMENTAIRE = "sections[0].diapositives[0].commentaire"
SQL_CA = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"

# Spec 51 : ventes par ville, Paris 420, Lyon 310, Lille 180.
LIGNES_VENTES: list[tuple[Any, ...]] = [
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
# Document en cinq sections (5 passages) : `4,2 M€` apparaît au passage 3 ET au passage 5 ;
# `7,8 M€` figure aussi dans le document pour tester les bornes de phrase.
TEXTE_PLAN = (
    "## Introduction\n\n"
    + ("Le plan stratégique présente les priorités commerciales du réseau national. " * 6)
    + "\n\n## Contexte du marché\n\n"
    + ("La demande évolue sur l'ensemble des régions couvertes par les agences. " * 6)
    + "\n\n## Objectifs commerciaux\n\n"
    + "L'objectif du plan est fixé à 4,2 M€ sur le périmètre France. "
    + "Le budget d'investissement annexe s'élève à 7,8 M€.\n\n"
    + "## Organisation\n\n"
    + ("Chaque direction régionale suit un calendrier trimestriel dédié. " * 6)
    + "\n\n## Rappel de la cible\n\n"
    + "La cible retenue reste de 4,2 M€ pour la fin d'exercice.\n"
)

# Relecture du lot 3, partie D.
LIGNES_VENTES_D: list[tuple[Any, ...]] = [
    ("Paris", "2026-01", 150, "a@exemple.test"),
    ("Paris", "2026-02", 130, "b@exemple.test"),
    ("Lyon", "2026-01", 100, "c@exemple.test"),
    ("Lille", "2026-01", 60, "d@exemple.test"),
]
TEXTE_PLAN_D = "Le plan fixe l'objectif annuel à 4,2 M€ sur le périmètre France.\n"

DEMANDE_BASE: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris reste devant Lyon.",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


# --- Outils communs -----------------------------------------------------------------------------


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    tampon = io.StringIO()
    ecrivain = csv.writer(tampon, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return tampon.getvalue().encode("utf-8")


def composer(racine: Path, id_projet: str, demande: dict[str, Any], *, documents: list[str]) -> Any:
    return supports.composer(racine, id_projet, copy.deepcopy(demande), documents=documents)


def demande_avec(**modifications: Any) -> dict[str, Any]:
    """Une copie de `DEMANDE_BASE` avec des champs remplacés sur la 1re diapositive ou le support."""
    d = copy.deepcopy(DEMANDE_BASE)
    for cle, valeur in modifications.items():
        if cle == "sous_titre_support":
            d["sous_titre"] = valeur
        elif cle == "conclusion":
            d["conclusion"] = valeur
        else:
            d["sections"][0]["diapositives"][0][cle] = valeur
    return d


def nombres_de(fiche: dict[str, Any], chemin: str) -> list[dict[str, Any]]:
    (entree,) = [p for p in fiche["preuves"] if p["chemin"] == chemin]
    return entree["nombres"]


def nombre_de(fiche: dict[str, Any], chemin: str, motif: str) -> dict[str, Any]:
    """L'unique entrée de `preuves` pour `chemin` dont `nombre` contient `motif` (l'année d'un
    repère comme `@plan-2026` peut s'y ajouter, `exempte` : la spec ne le fixe pas)."""
    trouves = [n for n in nombres_de(fiche, chemin) if motif in str(n["nombre"])]
    assert len(trouves) == 1, f"{motif!r} introuvable ou ambigu dans {nombres_de(fiche, chemin)!r}"
    return trouves[0]


def preuve_de(resolu: dict[str, Any]) -> dict[str, Any]:
    """La première diapositive de preuve d'un support (spec 55)."""
    return next(d for d in resolu["diapositives"] if d["gabarit"] == "preuve")


class Projet:
    """Projet construit par l'interface publique (`ventes`, analyse `ca-par-ville`, documents)."""

    def __init__(
        self,
        racine: Path,
        nom: str = "Ventes 51",
        entete: Sequence[str] = ("ville", "mois", "ca"),
        lignes: Sequence[Sequence[Any]] = LIGNES_VENTES,
        description: str = "CA par ville, en k€",
    ) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]
        projets.ajouter_source(racine, self.id, "ventes.csv", csv_de(entete, lignes))
        res = requetes.interroger(racine, self.id, SQL_CA, "ca-par-ville", description)
        assert res.ok, res.texte

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer_doc(self, nom_fichier: str, texte: str, *, titre: str) -> str:
        fiche = connaissances.ajouter_document(
            self.racine, self.id, nom_fichier, texte.encode("utf-8")
        )
        connaissances.definir_entete(
            self.racine,
            self.id,
            fiche["id"],
            {"title": titre, "description": "", "tags": [], "tables": [], "status": "stable"},
        )
        return fiche["id"]

    def premier_passage(self, id_doc: str, motif: str) -> int:
        for passage in connaissances.passages(self.racine, self.id, id_doc):
            if motif in passage["texte"]:
                return int(passage["n"])
        raise AssertionError(f"{motif!r} absent des passages de {id_doc}")

    def lire_json(self, support: str, numero: int, nom: str) -> dict[str, Any]:
        chemin = self.dossier / "supports" / support / f"v{numero}" / nom
        return json.loads(chemin.read_text(encoding="utf-8"))

    def rien_publie(self) -> bool:
        dossier = self.dossier / "supports"
        if not dossier.exists():
            return True
        return list(dossier.glob("*/v*")) == [] and list(dossier.rglob("support.json")) == []


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def projet_plan(racine: Path) -> Projet:
    p = Projet(racine)
    p.deposer_doc("plan-2026.md", TEXTE_PLAN, titre="Plan 2026")
    return p


@pytest.fixture
def projet_d(racine: Path) -> Projet:
    """Projet `ventes` (ville, mois, ca, email), analyse `ca-par-ville`, document `plan-2026`."""
    p = Projet(racine, "Ventes D", ("ville", "mois", "ca", "email"), LIGNES_VENTES_D, "CA, en k€")
    p.deposer_doc("plan-2026.md", TEXTE_PLAN_D, titre="Plan 2026")
    return p


# --- Acceptation d'une citation ------------------------------------------------------------------


@pytest.mark.parametrize(
    "champs",
    [
        pytest.param(
            {"sous_titre": "Objectif 4,2 M€ (@plan-2026), CA en k€"}, id="sous-titre-diapo"
        ),
        pytest.param({"conclusion": ["Viser l'objectif de 4,2 M€ (@plan-2026)"]}, id="conclusion"),
        pytest.param(
            {"sous_titre_support": "Premier trimestre, cible 4,2 M€ (@plan-2026)"},
            id="sous-titre-support",
        ),
    ],
)
def test_citation_acceptee_dans_sous_titre_diapositive_conclusion_et_sous_titre_support(
    projet_plan: Projet, champs: dict[str, Any]
):
    # Bug attrapé : le repère n'est lu que dans `commentaire` et refusé à tort dans le
    # sous-titre de diapositive, la conclusion ou le sous-titre du support.
    demande = demande_avec(**champs)

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=["plan-2026"])

    assert resultat.ok, resultat.texte  # tous les contrôles passés


@pytest.mark.parametrize(
    ("nom_fichier", "id_doc"),
    [pytest.param("note-500.txt", "note-500", id="nombre-hors-analyse-dans-id")],
)
def test_un_repere_sans_nombre_a_couvrir_ne_bloque_rien(
    projet_plan: Projet, nom_fichier: str, id_doc: str
):
    # Bug attrapé : un repère posé dans une phrase sans chiffre fait échouer le contrôle, ou les
    # chiffres de son identifiant (`500` dans `@note-500`, hors années et hors analyses) sont lus
    # par `RE_NOMBRE` comme un nombre non vérifié.
    if id_doc != "plan-2026":
        projet_plan.deposer_doc(
            nom_fichier, "Note interne sans chiffre d'objectif.", titre="Note 500"
        )
    demande = demande_avec(commentaire=f"La priorité nationale reste confirmée (@{id_doc}).")

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=[id_doc])

    assert resultat.ok, resultat.texte


def test_un_nombre_loin_apres_4000_caracteres_est_retrouve_avec_son_numero_de_passage(
    racine: Path,
):
    # Bug attrapé : le contrôle ne lit que les 4000 premiers caractères envoyés au modèle au lieu
    # du texte extrait complet (spec 17) et de ses passages (spec 35).
    sections = [
        f"## Section {n}\n\n" + (f"Suivi général du chapitre {n} sans chiffre d'objectif. " * 10)
        for n in range(1, 12)
    ]
    sections.append("## Section 12\n\nL'objectif du plan pluriannuel est fixé à 4,2 M€.")
    texte_long = "\n\n".join(sections)
    assert texte_long.index("4,2 M€") > 4500

    p = Projet(racine, "Long 51")
    p.deposer_doc("plan-long.md", texte_long, titre="Plan long")
    passage_attendu = p.premier_passage("plan-long", "4,2 M€")
    assert passage_attendu >= 12

    demande = demande_avec(commentaire="L'objectif du plan était de 4,2 M€ (@plan-long).")
    resultat = composer(p.racine, p.id, demande, documents=["plan-long"])

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = p.lire_json(resultat.fiche["support"], 1, "fiche.json")
    assert fiche["citations"][0]["passage"] == passage_attendu


# --- Refus : document non chargé, nombre absent du document ---------------------------------------


def test_repere_vers_un_document_non_charge_dans_le_tour_est_refuse_en_nommant_la_condition(
    projet_plan: Projet,
):
    # Bug attrapé : condition 2 oubliée : le modèle cite un document du projet vu dans l'index
    # mais jamais chargé dans le tour, ou le refus ne dit pas qu'il n'est pas chargé.
    demande = demande_avec(commentaire="L'objectif du plan était de 4,2 M€ (@plan-2026).")

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=[])

    assert resultat.ok is False
    assert not resultat.ok
    assert "4,2 M" in resultat.texte
    assert "plan-2026" in resultat.texte
    assert re.search(r"charg", resultat.texte, re.IGNORECASE), resultat.texte
    assert projet_plan.rien_publie()


def test_nombre_absent_du_document_cite_est_refuse_en_nommant_le_nombre_et_le_document(
    projet_plan: Projet,
):
    # Bug attrapé : présence du repère `@plan-2026` suffisante sans vérifier le texte extrait, ou
    # message de refus qui ne dit pas que `4,5 M` ne figure pas dans `plan-2026`.
    demande = demande_avec(commentaire="L'objectif du plan était de 4,5 M€ (@plan-2026).")

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=["plan-2026"])

    assert resultat.ok is False
    assert not resultat.ok
    assert "4,5 M" in resultat.texte
    assert "plan-2026" in resultat.texte
    assert re.search(r"ne figure pas|absent|introuvable", resultat.texte, re.IGNORECASE), (
        resultat.texte
    )
    assert projet_plan.rien_publie()


def test_un_arobase_vers_un_document_non_charge_laisse_son_nombre_au_controle(projet_d: Projet):
    # Bug attrapé : un document qui existe mais n'est pas chargé pour le tour sert quand même de
    # cache aux chiffres de son repère (`@budget-450` masque `450`).
    projet_d.deposer_doc("budget-450.md", "Rien de chiffré.", titre="Budget")
    resultat = composer(
        projet_d.racine,
        projet_d.id,
        demande_avec(commentaire="Lyon suit Paris (@budget-450)."),
        documents=["plan-2026"],
    )

    assert resultat.ok is False
    assert "450" in resultat.texte


# --- Correspondance des nombres à l'écriture près ------------------------------------------------


@pytest.mark.parametrize(
    ("ecrit", "dans_doc"),
    [
        pytest.param("4,2 M€", "L'objectif est de 4,25 M€.", id="decimales-differentes"),
        pytest.param("4,2 M€", "L'objectif est de 42 M€.", id="autres-chiffres"),
        pytest.param("4,2 M€", "L'objectif est de 4 200 000 €.", id="sans-suffixe-million"),
        pytest.param("4,2 M€", "L'objectif est de 4,2 k€.", id="echelle-k-au-lieu-de-M"),
        pytest.param("4,2 M€", "L'objectif est de 4,2 %.", id="echelle-pct-au-lieu-de-M"),
        pytest.param("4,2 M€", "L'objectif est de 4,2 euros.", id="suffixe-absent-du-doc"),
        pytest.param("4,2", "L'objectif est de 4,2 M€.", id="suffixe-absent-du-texte"),
    ],
)
def test_correspondance_refuse_decimales_chiffres_ou_echelle_differents(
    racine: Path, ecrit: str, dans_doc: str
):
    # Bug attrapé : comparaison par valeur numérique arrondie (comme pour les analyses) qui
    # accepterait `4,2 M€` contre `4,25 M€` ou `4 200 000`, ou qui ignorerait le suffixe d'échelle.
    p = Projet(racine, "Refus graphies")
    p.deposer_doc("doc.txt", dans_doc, titre="Document")
    demande = demande_avec(commentaire=f"La cible retenue est de {ecrit} (@doc).")

    resultat = composer(p.racine, p.id, demande, documents=["doc"])

    assert resultat.ok is False, f"{ecrit!r} ne devrait pas retrouver {dans_doc!r}"
    assert not resultat.ok
    assert "doc" in resultat.texte


# --- Portée du repère : sa seule phrase ------------------------------------------------------------


@pytest.mark.parametrize(
    "separateur",
    [
        pytest.param(". ", id="point"),
        pytest.param(" ; ", id="point-virgule"),
        pytest.param(" ! ", id="exclamation"),
        pytest.param(" ? ", id="interrogation"),
        pytest.param("\n\n", id="deux-retours-ligne"),
    ],
)
def test_le_repere_ne_couvre_que_sa_phrase_et_bloque_la_phrase_suivante(
    projet_plan: Projet, separateur: str
):
    # Bug attrapé : un repère `@plan-2026` couvre le commentaire entier au lieu de sa seule phrase
    # (entre `.`, `;`, `!`, `?` ou deux retours à la ligne) : `7,8 M€` (pourtant présent dans
    # `plan-2026`) doit rester bloqué dans la phrase suivante sans repère.
    commentaire = (
        f"L'objectif du plan était de 4,2 M€ (@plan-2026){separateur}"
        "Le budget annexe atteint 7,8 M€."
    )
    demande = demande_avec(commentaire=commentaire)

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=["plan-2026"])

    assert resultat.ok is False
    assert not resultat.ok
    assert "7,8 M" in resultat.texte
    assert "4,2 M" not in resultat.texte


def test_le_repere_ne_couvre_pas_la_phrase_precedente(projet_plan: Projet):
    # Bug attrapé : un repère en fin de texte couvre rétroactivement les phrases précédentes.
    commentaire = (
        "Le budget annexe atteint 7,8 M€. L'objectif du plan était de 4,2 M€ (@plan-2026)."
    )
    demande = demande_avec(commentaire=commentaire)

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=["plan-2026"])

    assert resultat.ok is False
    assert not resultat.ok
    assert "7,8 M" in resultat.texte
    assert "4,2 M" not in resultat.texte


def test_un_point_decimal_ne_coupe_pas_la_phrase_du_repere(projet_plan: Projet):
    # Bug attrapé : découpage naïf des phrases par `.split(".")` qui coupe `4.2 M€` en deux
    # morceaux et sépare le nombre de son repère `@plan-2026`.
    demande = demande_avec(commentaire="L'objectif du plan était de 4.2 M€ (@plan-2026).")

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=["plan-2026"])

    assert resultat.ok, resultat.texte


def test_un_repere_place_avant_le_nombre_dans_la_meme_phrase_le_couvre(projet_plan: Projet):
    # Bug attrapé : recherche qui n'accepte `@id` qu'après le nombre au lieu de n'importe où
    # dans la même phrase.
    demande = demande_avec(commentaire="D'après @plan-2026, l'objectif du plan est de 4,2 M€.")

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=["plan-2026"])

    assert resultat.ok, resultat.texte


# --- Nombre exempté à côté d'un repère -------------------------------------------------------------


def test_un_nombre_exempte_a_cote_d_un_repere_reste_exempte(projet_plan: Projet):
    # Bug attrapé : une année (2026) dans une phrase portant `@plan-2026` passe à `cite` au lieu
    # de rester `exempte`.
    demande = demande_avec(commentaire="En 2026, l'objectif était de 4,2 M€ (@plan-2026).")

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=["plan-2026"])

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = projet_plan.lire_json(resultat.fiche["support"], 1, "fiche.json")
    assert any(
        n["nombre"] == "2026" and n["etat"] == "exempte" for n in nombres_de(fiche, COMMENTAIRE)
    )
    assert nombre_de(fiche, COMMENTAIRE, "4,2 M")["etat"] == "cite"
    assert len(fiche["citations"]) == 1
    assert "4,2 M" in fiche["citations"][0]["nombre"]


# --- Titre du document dans le diaporama -----------------------------------------------------------


def test_le_titre_du_document_remplace_dans_le_diaporama_est_coupe_a_60_caracteres(racine: Path):
    # Bug attrapé : un titre de document de 90 caractères est injecté tel quel dans le diaporama
    # sans être coupé à 60 caractères.
    titre_long = (
        "Plan stratégique commercial pluriannuel détaillé de développement régional européen 2026"
    )
    assert len(titre_long) > 60
    p = Projet(racine, "Titre long")
    p.deposer_doc("plan-long.txt", "L'objectif annuel est de 4,2 M€.", titre=titre_long)
    demande = demande_avec(commentaire="L'objectif était de 4,2 M€ selon @plan-long.")

    resultat = composer(p.racine, p.id, demande, documents=["plan-long"])

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    support = resultat.fiche["support"]
    rejeu = p.lire_json(support, 1, "rejeu.json")

    commentaire_deck = preuve_de(p.lire_json(support, 1, "support.json"))["commentaire"]
    assert "@plan-long" not in commentaire_deck
    assert titre_long not in commentaire_deck
    parentheses = re.findall(r"\(([^)]+)\)", commentaire_deck)
    assert parentheses, commentaire_deck
    assert len(parentheses[-1]) <= 60
    assert titre_long[:40] in parentheses[-1]
    assert "@plan-long" in rejeu["demande"]["sections"][0]["diapositives"][0]["commentaire"]


def test_le_titre_d_un_document_cite_perd_ses_nombres_mais_garde_ses_annees(projet_d: Projet):
    # Bug attrapé : le titre « Budget 4,5 M€ 2026 » remplace le repère tel quel ; « 4,5 M€ »
    # entre dans le diaporama sans aucune preuve.
    projet_d.deposer_doc("budget.md", TEXTE_PLAN_D, titre="Budget 4,5 M€ 2026")
    documents = citations.Documents(projet_d.racine, projet_d.id)

    titres = documents.titres(["L'objectif est de 4,2 M€ (@budget).", "Voir @plan-2026."])

    assert titres["budget"] == "Budget 2026"
    assert titres["plan-2026"] == "Plan 2026"
    assert (
        citations.titre_court("Note 12/03/2026 : 3 % de marge, $4") == "Note 12/03/2026 : de marge,"
    )


def test_le_diaporama_ne_porte_pas_le_nombre_du_titre_du_document(projet_d: Projet):
    # Bug attrapé : le texte de `support.json` porte « (Budget 4,5 M€ 2026) ».
    projet_d.deposer_doc("budget.md", TEXTE_PLAN_D, titre="Budget 4,5 M€ 2026")
    resultat = composer(
        projet_d.racine,
        projet_d.id,
        demande_avec(commentaire="L'objectif annuel est de 4,2 M€ (@budget)."),
        documents=["budget"],
    )

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    version = projet_d.dossier / "supports" / resultat.fiche["support"] / "v1"
    resolu = (version / "support.json").read_text(encoding="utf-8")
    assert "Budget 2026" in resolu
    assert "4,5" not in resolu


# --- Niveau de confiance -------------------------------------------------------------------------


def test_un_support_avec_citation_a_la_confiance_verifie_avec_citations_jamais_verifie(
    projet_plan: Projet,
):
    # Bug attrapé : un support contenant une citation sort avec `confiance == "verifie"` au lieu
    # de `"verifie_avec_citations"`, masquant que des chiffres viennent d'un document.
    demande = demande_avec(commentaire="L'objectif du plan était de 4,2 M€ (@plan-2026).")

    resultat = composer(projet_plan.racine, projet_plan.id, demande, documents=["plan-2026"])

    assert resultat.ok is True, resultat.texte
    assert resultat.fiche is not None
    fiche = projet_plan.lire_json(resultat.fiche["support"], 1, "fiche.json")
    assert fiche["confiance"] == "verifie_avec_citations"
    assert resultat.fiche["confiance"] == "verifie_avec_citations"
