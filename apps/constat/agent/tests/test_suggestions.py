"""Questions de départ d'un projet (spec 44) : `suggestions.suggerer` et l'action `suggerer` du
graphe `projet`, sans modèle, sans classifieur, sans SQL.

Formes imposées (complétant la spec) :
- chaque proposition porte `{"texte": str, "nature": str}`, `nature` parmi `certifiee`,
  `metrique`, `gabarit`, `skill` ;
- requêtes certifiées : seules les requêtes à jour, les deux plus récentes, question telle quelle
  (même au-delà de 40 caractères) ; métriques : les deux premières valides, ordre du fichier ;
- gabarits sur la source la plus récente : « Comment évolue <le/l'mesure> par <grain> ? »,
  « Quel est <le/l'mesure> par <dimension> ? », « Quelle est la répartition <du/de l'mesure> par
  <dim1> et <dim2> ? » ; libellé du contrat, sinon nom de colonne ; plus de 40 caractères écarte
  la proposition ;
- skills intégrés actifs : `/bilan <mesure>` (source datée), `/comparer <v1> et <v2>` (les deux
  valeurs les plus fréquentes de la dimension retenue) ;
- dédoublonnage sur la forme normalisée (`valeurs.forme`), première occurrence gardée.

Source de référence `ventes` : 12 lignes datées au 1er du mois (grain `mois`), dimensions
`canal` (web 7, magasin 5) et `ville` (Lyon 6, Paris 4, Lille 2), mesures `ca` puis `marge`.
"""

import csv
import io
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import langchain.chat_models
import pytest

from constat import certifiees, config, contrats, metriques, projets, requetes, skills, valeurs
from constat.graphe_projet import build_graphe_projet
from constat.suggestions import suggerer

NATURES_PERMISES = frozenset({"certifiee", "metrique", "gabarit", "skill"})

ENTETE_VENTES = ("date", "ville", "canal", "ca", "marge")
LIGNES_VENTES: list[tuple[Any, ...]] = [
    ("2026-01-01", "Lyon", "web", 100, 30),
    ("2026-01-01", "Lyon", "web", 120, 35),
    ("2026-02-01", "Lyon", "magasin", 90, 25),
    ("2026-02-01", "Lyon", "web", 110, 30),
    ("2026-03-01", "Lyon", "magasin", 95, 28),
    ("2026-03-01", "Lyon", "web", 130, 40),
    ("2026-01-01", "Paris", "web", 150, 45),
    ("2026-02-01", "Paris", "magasin", 140, 40),
    ("2026-02-01", "Paris", "web", 160, 50),
    ("2026-03-01", "Paris", "magasin", 145, 42),
    ("2026-01-01", "Lille", "web", 60, 15),
    ("2026-03-01", "Lille", "magasin", 70, 20),
]


# --- Outils communs -----------------------------------------------------------------------------


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    tampon = io.StringIO()
    ecrivain = csv.writer(tampon, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return tampon.getvalue().encode("utf-8")


def deposer(
    racine: Path, id_projet: str, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]
) -> dict[str, Any]:
    return projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de(entete, lignes))


def definir_colonne(racine: Path, id_projet: str, table: str, colonne: str, **champs: Any) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    (cible,) = [c for c in contrat["colonnes"] if c["nom"] == colonne]
    cible.update(champs)
    contrats.definir_contrat(racine, id_projet, table, contrat)


def definir_colonnes(
    racine: Path, id_projet: str, table: str, modifs: dict[str, dict[str, Any]]
) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    for col in contrat["colonnes"]:
        col.update(modifs.get(col["nom"], {}))
    contrats.definir_contrat(racine, id_projet, table, contrat)


def horloge_croissante(debut: datetime, pas: timedelta = timedelta(minutes=1)):
    """Fabrique une sous-classe de `datetime` dont `now()` avance à chaque appel."""
    courant = [debut]

    class DatetimeCroissant(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "DatetimeCroissant":
            valeur = courant[0]
            courant[0] = valeur + pas
            if tz is None:
                return cls.fromtimestamp(valeur.timestamp())
            return cls.fromtimestamp(valeur.timestamp(), tz=tz)

    return DatetimeCroissant


def une_metrique(id_: str, libelle: str, **champs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": id_,
        "libelle": libelle,
        "description": "",
        "table": "ventes",
        "expression": "sum(ca)",
        "filtre": "",
        "unite": "k€",
        "polarite": "HIGHER_IS_BETTER",
        "synonymes": [],
    }
    return {**base, **champs}


def textes_de(propositions: list[dict[str, Any]], nature: str | None = None) -> list[str]:
    return [p["texte"] for p in propositions if nature is None or p["nature"] == nature]


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def projet_ventes(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Ventes")["id"]
    deposer(racine, id_projet, "ventes", ENTETE_VENTES, LIGNES_VENTES)
    return id_projet


# --- Action du graphe, sans modèle, stabilité ---------------------------------------------------


def test_l_action_suggerer_exige_projet_et_rend_la_liste_sans_modele_ni_classifieur_ni_cle(
    racine, projet_ventes, faux_classifieur, monkeypatch
):
    # Bugs attrapés : action `suggerer` absente du graphe ou `projet` non requis ; propositions
    # sans la forme `{texte, nature}` ; `suggerer` qui initialise un LLM ou appelle Jev (coût par
    # ouverture de fil, panne sans clé d'API).
    for cle in ("OPENROUTER_API_KEY", "DEEPSEEK_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.delenv(cle, raising=False)

    def interdit(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("suggerer ne doit jamais créer ni appeler un modèle")

    monkeypatch.setattr(langchain.chat_models, "init_chat_model", interdit)
    classifieur = faux_classifieur()
    graphe = build_graphe_projet(racine, classifieur=classifieur)

    assert graphe.invoke({"action": "suggerer"})["ok"] is False

    sortie = graphe.invoke({"action": "suggerer", "projet": projet_ventes})
    assert sortie["ok"] is True, sortie["erreur"]
    assert sortie["resultat"] == suggerer(racine, projet_ventes)
    assert len(sortie["resultat"]) > 0
    for prop in sortie["resultat"]:
        assert set(prop) == {"texte", "nature"}
        assert isinstance(prop["texte"], str) and prop["texte"].strip()
        assert prop["nature"] in NATURES_PERMISES
    assert classifieur.appels == 0


def test_la_liste_est_stable_d_un_appel_a_l_autre_et_n_execute_aucun_sql(
    racine, projet_ventes, monkeypatch
):
    # Bugs attrapés : tirage au sort ou parcours d'un `set` non trié (la liste bouge sur un projet
    # inchangé) ; `suggerer` ouvre DuckDB pour exécuter le SQL des métriques ou des requêtes
    # certifiées au lieu de lire les fichiers calculés au dépôt.
    metriques.definir(
        racine,
        projet_ventes,
        [
            une_metrique("ca_net", "CA net", expression="sum(ca)"),
            une_metrique("marge_totale", "Marge totale", expression="sum(marge)"),
        ],
    )
    assert requetes.interroger(
        racine, projet_ventes, "SELECT sum(ca) AS ca FROM ventes", "ca-net", "CA net"
    ).ok
    certifiees.certifier(racine, projet_ventes, "ca-net", "Quel est le CA net ?")

    def interdit(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("suggerer ne doit exécuter aucun SQL DuckDB")

    for nom in ("connect", "sql", "execute", "query"):
        monkeypatch.setattr(duckdb, nom, interdit)

    premier = suggerer(racine, projet_ventes)
    assert premier
    assert suggerer(racine, projet_ventes) == premier
    assert suggerer(racine, projet_ventes) == premier


def test_un_projet_sans_source_ne_rend_aucune_question(racine):
    # Bug attrapé : les skills intégrés actifs par défaut produisent quand même une proposition
    # sur un projet sans source, alors que la spec exige une liste vide.
    projet_vide = projets.creer_projet(racine, "Vide")["id"]

    assert suggerer(racine, projet_vide) == []

    sortie = build_graphe_projet(racine).invoke({"action": "suggerer", "projet": projet_vide})
    assert sortie["ok"] is True
    assert sortie["resultat"] == []


# --- Gabarits : contrat, grain et libellés ------------------------------------------------------


def test_les_gabarits_emploient_le_nom_sans_libelle_et_max_suggestions_borne_la_liste(
    racine, projet_ventes, monkeypatch
):
    # Bugs attrapés : libellé vide traité comme « écarter » au lieu de retomber sur le nom de la
    # colonne (ou « le  par ») ; plafond `MAX_SUGGESTIONS` codé en dur au lieu de lire `config`.
    textes = textes_de(suggerer(racine, projet_ventes))
    assert "Comment évolue le ca par mois ?" in textes
    assert "Quel est le ca par canal ?" in textes

    monkeypatch.setattr(config, "MAX_SUGGESTIONS", 2, raising=False)
    assert len(suggerer(racine, projet_ventes)) == 2

    monkeypatch.setattr(config, "MAX_SUGGESTIONS", 0, raising=False)
    assert suggerer(racine, projet_ventes) == []


def test_source_date_mesure_dimension_rend_evolution_au_grain_et_par_dimension_avec_libelles(
    racine,
):
    # Bug attrapé : nom brut utilisé à la place du libellé du contrat, grain codé en dur au lieu
    # de `grain_temps`, ou gabarit d'évolution / par dimension manquant.
    id_projet = projets.creer_projet(racine, "Contrats")["id"]
    lignes = [
        ("2026-01-01", "Paris", 120),
        ("2026-02-01", "Lyon", 90),
        ("2026-03-01", "Paris", 140),
    ]
    deposer(racine, id_projet, "ventes", ("date", "ville", "ca"), lignes)
    definir_colonne(racine, id_projet, "ventes", "ca", libelle="CA")
    definir_colonne(racine, id_projet, "ventes", "ville", libelle="Ville d'agence")

    propositions = suggerer(racine, id_projet)

    assert textes_de(propositions, "gabarit") == [
        "Comment évolue le CA par mois ?",
        "Quel est le CA par Ville d'agence ?",
    ]


GRAINS = [
    (["2026-01-02", "2026-01-03", "2026-01-05"], "jour"),
    (["2026-01-05", "2026-01-12", "2026-01-19"], "semaine"),
    (["2026-01-01", "2026-02-01", "2026-03-01"], "mois"),
    (["2026-01-01", "2026-04-01", "2026-07-01"], "trimestre"),
    (["2024-01-01", "2025-01-01", "2026-01-01"], "année"),
]


def test_le_grain_de_la_question_d_evolution_suit_grain_temps(racine):
    # Bug attrapé : `grain_temps` ignoré (toujours « par mois »), ou « annee » affiché sans accent.
    for dates, grain_attendu in GRAINS:
        id_projet = projets.creer_projet(racine, f"Grain {grain_attendu}")["id"]
        lignes = [(d, "Paris" if i % 2 == 0 else "Lyon", 100 + i) for i, d in enumerate(dates)]
        deposer(racine, id_projet, "ventes", ("date", "ville", "ca"), lignes)
        definir_colonne(racine, id_projet, "ventes", "ca", libelle="CA")

        textes = textes_de(suggerer(racine, id_projet))

        assert f"Comment évolue le CA par {grain_attendu} ?" in textes, grain_attendu


def test_deux_dimensions_ajoutent_la_repartition_par_les_deux_au_plus_petit_nombre_de_distincts(
    racine,
):
    # Bug attrapé : choix des dimensions dans l'ordre du fichier au lieu du plus petit nombre de
    # valeurs distinctes, ou gabarit à deux dimensions absent.
    id_projet = projets.creer_projet(racine, "Dimensions")["id"]
    # `pays` a 5 distincts, `ville` 3, `canal` 2 : `canal` (2) puis `ville` (3) doivent gagner.
    lignes = [
        ("FR", "Paris", "web", 10),
        ("BE", "Lyon", "magasin", 20),
        ("CH", "Lille", "web", 30),
        ("ES", "Paris", "magasin", 40),
        ("IT", "Lyon", "web", 50),
    ]
    deposer(racine, id_projet, "ventes", ("pays", "ville", "canal", "ca"), lignes)
    definir_colonne(racine, id_projet, "ventes", "ca", libelle="CA")

    assert textes_de(suggerer(racine, id_projet), "gabarit") == [
        "Quel est le CA par canal ?",
        "Quelle est la répartition du CA par canal et ville ?",
    ]


def test_une_dimension_hors_bornes_2_a_30_est_ecartee_alors_que_2_et_30_sont_retenues(racine):
    # Bug attrapé : dimension constante (1 valeur) ou à trop haute cardinalité (31 valeurs)
    # retenue ; ou bornes 2 et 30 traitées en exclusif (3 à 29).
    id_projet = projets.creer_projet(racine, "Bornes")["id"]
    # 31 lignes : `constante` (1 distinct), `trop` (31 distincts), `pile_30` (30 distincts),
    # `pile_2` (2 distincts). `trop` ayant autant de distincts que de lignes, on force son rôle à
    # `dimension` dans le contrat pour éprouver la borne de 30 et non le rôle `identifiant`.
    lignes = [
        ("unique", f"t{i:02d}", f"d{min(i, 29):02d}", "A" if i % 2 == 0 else "B", 10 + i)
        for i in range(31)
    ]
    deposer(
        racine,
        id_projet,
        "ventes",
        ("constante", "trop", "pile_30", "pile_2", "ca"),
        lignes,
    )
    definir_colonne(racine, id_projet, "ventes", "trop", role="dimension")
    definir_colonne(racine, id_projet, "ventes", "ca", libelle="CA")

    gabarits = [p["texte"] for p in suggerer(racine, id_projet) if p["nature"] == "gabarit"]

    assert gabarits == [
        "Quel est le CA par pile_2 ?",
        "Quelle est la répartition du CA par pile_2 et pile_30 ?",
    ]
    assert all("constante" not in g and "trop" not in g for g in gabarits)


def test_seule_la_source_la_plus_recente_sert_aux_gabarits_du_contrat(racine, monkeypatch):
    # Bug attrapé : gabarits tirés de la première source par ordre alphabétique au lieu de la
    # source la plus récente (`depose_le`).
    monkeypatch.setattr(
        projets, "datetime", horloge_croissante(datetime(2026, 12, 1, 10, 0, tzinfo=UTC))
    )
    id_projet = projets.creer_projet(racine, "Multi")["id"]
    # `alpha` est avant `zeta` par ordre alphabétique, mais `zeta` est déposée après.
    deposer(
        racine,
        id_projet,
        "alpha",
        ("region", "ancien_ca"),
        [("Nord", 10), ("Sud", 20), ("Nord", 30)],
    )
    deposer(
        racine,
        id_projet,
        "zeta",
        ("segment", "marge_nette"),
        [("Pro", 5), ("Particulier", 8), ("Pro", 12)],
    )

    textes = " ".join(textes_de(suggerer(racine, id_projet)))

    assert "marge_nette" in textes
    assert "segment" in textes
    assert "ancien_ca" not in textes
    assert "region" not in textes


def test_ne_sait_pas_horodatage_sans_grain_et_source_sans_mesure_se_taisent_proprement(racine):
    # Bug attrapé : `grain_temps` à `None` (horodatage avec heures) affiché tel quel (« par None »),
    # ou source sans mesure qui lève `IndexError` / `StopIteration`.
    id_horo = projets.creer_projet(racine, "Horodatages")["id"]
    deposer(
        racine,
        id_horo,
        "evenements",
        ("horodatage", "canal", "ca"),
        [
            ("2026-01-01 09:15:00", "web", 10),
            ("2026-01-01 14:30:00", "magasin", 20),
            ("2026-01-02 08:45:00", "web", 30),
        ],
    )
    definir_colonne(racine, id_horo, "evenements", "ca", libelle="CA")

    propositions_horo = suggerer(racine, id_horo)
    assert all("None" not in p["texte"] for p in propositions_horo)
    assert "Quel est le CA par canal ?" in textes_de(propositions_horo)

    # Source sans aucune mesure : seulement des dimensions.
    id_sans_mesure = projets.creer_projet(racine, "Sans mesure")["id"]
    deposer(
        racine,
        id_sans_mesure,
        "catalogue",
        ("famille", "marque"),
        [("Audio", "Acme"), ("Audio", "Beta"), ("Video", "Acme"), ("Video", "Beta")],
    )

    propositions_cat = suggerer(racine, id_sans_mesure)
    assert all(p["nature"] != "gabarit" for p in propositions_cat)
    assert all(not p["texte"].startswith("/bilan") for p in propositions_cat)


# --- Ordre de priorité, plafond, doublons, cassées ----------------------------------------------


def test_ordre_certifiees_puis_metriques_puis_gabarits_puis_skills_plafonne_a_cinq(
    racine, monkeypatch
):
    # Bug attrapé : ordre mélangé (gabarits avant certifiées), plus de 2 certifiées ou plus de 2
    # métriques prises, certifiées triées par id au lieu des deux plus récentes, ou plafond de 5
    # non appliqué.
    id_projet = projets.creer_projet(racine, "Complet")["id"]
    deposer(racine, id_projet, "ventes", ENTETE_VENTES, LIGNES_VENTES)
    definir_colonne(racine, id_projet, "ventes", "ca", libelle="CA")

    # 3 analyses certifiées à 3 dates distinctes : les deux plus récentes (2e et 3e) doivent sortir.
    horodates = iter(
        ["2026-12-01T10:00:00+00:00", "2026-12-02T10:00:00+00:00", "2026-12-03T10:00:00+00:00"]
    )
    monkeypatch.setattr(certifiees, "_maintenant", lambda: next(horodates))
    for id_a, sql, question in [
        ("a-ancienne", "SELECT sum(ca) AS ca FROM ventes", "Ancienne question certifiée ?"),
        ("b-recente", "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville", "CA net par ville"),
        (
            "c-derniere",
            "SELECT canal, sum(ca) AS ca FROM ventes GROUP BY canal",
            "CA net par canal",
        ),
    ]:
        assert requetes.interroger(racine, id_projet, sql, id_a, question).ok
        certifiees.certifier(racine, id_projet, id_a, question)

    # 3 métriques valides : seules les deux premières du fichier doivent sortir.
    metriques.definir(
        racine,
        id_projet,
        [
            une_metrique("ca_net", "CA net", expression="sum(ca)"),
            une_metrique("marge_brute", "Marge brute", expression="sum(marge)"),
            une_metrique("panier_moyen", "Panier moyen", expression="avg(ca)"),
        ],
    )

    # Défaut (`MAX_SUGGESTIONS = 5`) : 2 certifiées + 2 métriques + 1 gabarit = 5.
    cinq = suggerer(racine, id_projet)
    assert [p["nature"] for p in cinq] == [
        "certifiee",
        "certifiee",
        "metrique",
        "metrique",
        "gabarit",
    ]
    assert [p["texte"] for p in cinq[:2]] == ["CA net par canal", "CA net par ville"]
    assert all("Ancienne question certifiée" not in p["texte"] for p in cinq)
    assert [p["texte"] for p in cinq[2:4]] == [
        "Comment évolue le CA net par mois ?",
        "Comment évolue le Marge brute par mois ?",
    ]
    assert cinq[4]["texte"] == "Comment évolue le CA par mois ?"

    # Plafond relevé : vérifie toute la chaîne jusqu'aux gabarits et aux skills, sans la 3e
    # certifiée ni la 3e métrique.
    monkeypatch.setattr(config, "MAX_SUGGESTIONS", 12, raising=False)
    toutes = suggerer(racine, id_projet)
    assert [p["nature"] for p in toutes] == [
        "certifiee",
        "certifiee",
        "metrique",
        "metrique",
        "gabarit",
        "gabarit",
        "gabarit",
        "skill",
        "skill",
    ]
    assert all("Panier moyen" not in p["texte"] for p in toutes)
    assert all("Ancienne question certifiée" not in p["texte"] for p in toutes)
    assert toutes[-2]["texte"].lower() == "/bilan ca"
    assert toutes[-1]["texte"] == "/comparer web et magasin"


def test_une_metrique_sur_table_sans_date_pose_la_question_par_dimension(racine):
    # Bug attrapé : métrique sur table non datée ignorée, ou posant « Comment évolue ... par None ».
    id_projet = projets.creer_projet(racine, "Sans date")["id"]
    deposer(
        racine,
        id_projet,
        "magasins",
        ("region", "surface"),
        [("Nord", 1200), ("Sud", 900), ("Nord", 800)],
    )
    metriques.definir(
        racine,
        id_projet,
        [une_metrique("parc", "Parc total", table="magasins", expression="sum(surface)")],
    )

    assert textes_de(suggerer(racine, id_projet), "metrique") == [
        "Quel est le Parc total par region ?"
    ]


def test_une_requete_certifiee_cassee_et_une_metrique_cassee_sont_ecartees(racine):
    # Bug attrapé : une requête certifiée ou une métrique cassée après suppression/changement d'une
    # table reste proposée à l'utilisateur dans l'état vide.
    id_projet = projets.creer_projet(racine, "Cassees")["id"]
    deposer(racine, id_projet, "ventes", ENTETE_VENTES, LIGNES_VENTES)
    deposer(
        racine, id_projet, "annexe", ("zone", "cout"), [("Est", 10), ("Ouest", 20), ("Est", 15)]
    )
    metriques.definir(
        racine,
        id_projet,
        [une_metrique("cout_annexe", "Coût annexe", table="annexe", expression="sum(cout)")],
    )
    assert requetes.interroger(
        racine, id_projet, "SELECT sum(cout) AS c FROM annexe", "cout-annexe", "Coût annexe"
    ).ok
    certifiees.certifier(racine, id_projet, "cout-annexe", "Quel est le coût de l'annexe ?")
    # Supprimer `annexe` casse la métrique et la requête certifiée, tout en gardant `ventes`.
    projets.supprimer_source(racine, id_projet, "annexe")

    propositions = suggerer(racine, id_projet)
    textes = " ".join(textes_de(propositions))

    assert "Coût annexe" not in textes
    assert "coût de l'annexe" not in textes
    assert all(p["nature"] not in {"certifiee", "metrique"} for p in propositions)


def test_skills_desactives_ecartes_et_comparer_prend_les_deux_valeurs_les_plus_frequentes(
    racine, monkeypatch
):
    # Bug attrapé : skill désactivé quand même proposé ; `/comparer` qui prend l'ordre alphabétique
    # au lieu des deux valeurs les plus fréquentes ; `/bilan` proposé sans date ; skill personnalisé
    # proposé alors que seuls les skills intégrés actifs le sont.
    monkeypatch.setattr(config, "MAX_SUGGESTIONS", 10, raising=False)
    id_projet = projets.creer_projet(racine, "Skills")["id"]
    # `ville` : Zurich 5, Lyon 3, Annecy 1, Bordeaux 1. Par fréquence : Zurich et Lyon (pas Annecy
    # et Bordeaux, qui gagneraient par ordre alphabétique).
    lignes = [
        ("2026-01-01", "Zurich", 10),
        ("2026-01-01", "Zurich", 12),
        ("2026-02-01", "Zurich", 14),
        ("2026-02-01", "Zurich", 16),
        ("2026-03-01", "Zurich", 18),
        ("2026-01-01", "Lyon", 20),
        ("2026-02-01", "Lyon", 22),
        ("2026-03-01", "Lyon", 24),
        ("2026-01-01", "Annecy", 30),
        ("2026-02-01", "Bordeaux", 40),
    ]
    deposer(racine, id_projet, "ventes", ("date", "ville", "ca"), lignes)
    skills.definir(
        racine, "projet", id_projet, "perso", "Skill personnalisé", "Fais un résumé perso."
    )

    assert textes_de(suggerer(racine, id_projet), "skill") == [
        "/bilan ca",
        "/comparer Zurich et Lyon",
    ]

    skills.activer(racine, id_projet, "bilan", False)
    assert textes_de(suggerer(racine, id_projet), "skill") == ["/comparer Zurich et Lyon"]

    skills.activer(racine, id_projet, "comparer", False)
    assert textes_de(suggerer(racine, id_projet), "skill") == []

    # Sans colonne de date : `/bilan` n'est pas proposé même s'il est actif.
    id_sans_date = projets.creer_projet(racine, "Sans date skills")["id"]
    deposer(
        racine,
        id_sans_date,
        "ventes",
        ("ville", "ca"),
        # Trois fréquences distinctes : à égalité, la deuxième valeur dépendrait de l'ordre
        # alphabétique du profil, que la spec ne fixe pas.
        [
            ("Zurich", 10),
            ("Zurich", 12),
            ("Zurich", 14),
            ("Lyon", 20),
            ("Lyon", 22),
            ("Annecy", 30),
        ],
    )
    assert textes_de(suggerer(racine, id_sans_date), "skill") == ["/comparer Zurich et Lyon"]


def test_aucun_doublon_entre_certifiee_metrique_et_gabarit_meme_a_la_casse_et_aux_accents_pres(
    racine, monkeypatch
):
    # Bug attrapé : la même question sort trois fois (requête certifiée, métrique « CA », gabarit
    # sur la colonne `ca` libellée « CA »), ou la comparaison sensible à la casse/aux accents laisse
    # passer un quasi-doublon ; et le créneau du doublon gaspillé au lieu de laisser entrer la suite.
    monkeypatch.setattr(config, "MAX_SUGGESTIONS", 10, raising=False)
    id_projet = projets.creer_projet(racine, "Doublons")["id"]
    deposer(racine, id_projet, "ventes", ENTETE_VENTES, LIGNES_VENTES)
    definir_colonne(racine, id_projet, "ventes", "ca", libelle="CA")
    metriques.definir(racine, id_projet, [une_metrique("ca", "CA", expression="sum(ca)")])
    assert requetes.interroger(
        racine, id_projet, "SELECT date, sum(ca) AS ca FROM ventes GROUP BY date", "ca-mois", "CA"
    ).ok
    # Même question que le gabarit/métrique, sans accent ni majuscules ni point d'interrogation.
    certifiees.certifier(racine, id_projet, "ca-mois", "comment evolue le ca par mois")

    propositions = suggerer(racine, id_projet)
    formes = [valeurs.forme(p["texte"]) for p in propositions]

    assert len(formes) == len(set(formes)), propositions
    assert propositions[0] == {
        "texte": "comment evolue le ca par mois",
        "nature": "certifiee",
    }
    # Les autres gabarits (par canal, répartition) et les skills restent bien présents.
    textes = [p["texte"] for p in propositions]
    assert "Quel est le CA par canal ?" in textes
    assert "/comparer web et magasin" in textes


# --- Colonnes sensibles -------------------------------------------------------------------------


def test_une_colonne_sensible_n_est_jamais_nommee_et_ses_valeurs_jamais_dans_comparer(
    racine, monkeypatch
):
    # Bug attrapé : colonne sensible par règle (`salaire`, `email`) ou marquée dans le contrat
    # (`segment_prive`) choisie comme mesure ou comme plus petite dimension, divulguant son nom ou
    # ses valeurs personnelles dans les gabarits ou `/comparer`.
    monkeypatch.setattr(config, "MAX_SUGGESTIONS", 10, raising=False)
    id_projet = projets.creer_projet(racine, "Sensible")["id"]
    # `salaire` (1re mesure, sensible par règle), `ca` (2e mesure, non sensible).
    # `email` (2 distincts, sensible par règle), `segment_prive` (3 distincts, marqué sensible dans
    # le contrat), `canal` (4 distincts, non sensible : web 4, magasin 3, tel 2, courrier 1).
    lignes = [
        ("2026-01-01", "alice@exemple.test", "VIP-Confidentiel", "web", 3000, 100),
        ("2026-01-01", "bob@exemple.test", "VIP-Confidentiel", "web", 3100, 110),
        ("2026-02-01", "alice@exemple.test", "Interne-RH", "web", 3200, 120),
        ("2026-02-01", "bob@exemple.test", "Interne-RH", "web", 3300, 130),
        ("2026-02-01", "alice@exemple.test", "Direction-Secret", "magasin", 3400, 140),
        ("2026-03-01", "bob@exemple.test", "Direction-Secret", "magasin", 3500, 150),
        ("2026-03-01", "alice@exemple.test", "VIP-Confidentiel", "magasin", 3600, 160),
        ("2026-03-01", "bob@exemple.test", "Interne-RH", "tel", 3700, 170),
        ("2026-03-01", "alice@exemple.test", "Direction-Secret", "tel", 3800, 180),
        ("2026-03-01", "bob@exemple.test", "VIP-Confidentiel", "courrier", 3900, 190),
    ]
    deposer(
        racine,
        id_projet,
        "ventes",
        ("date", "email", "segment_prive", "canal", "salaire", "ca"),
        lignes,
    )
    definir_colonne(racine, id_projet, "ventes", "segment_prive", sensible=True)
    definir_colonne(racine, id_projet, "ventes", "ca", libelle="CA")

    propositions = suggerer(racine, id_projet)
    tout = "\n".join(p["texte"] for p in propositions)

    for interdit in (
        "salaire",
        "email",
        "segment_prive",
        "alice@exemple.test",
        "bob@exemple.test",
        "VIP-Confidentiel",
        "Interne-RH",
        "Direction-Secret",
    ):
        assert interdit not in tout, (interdit, propositions)

    textes = [p["texte"] for p in propositions]
    assert "Comment évolue le CA par mois ?" in textes
    assert "Quel est le CA par canal ?" in textes
    assert "/comparer web et magasin" in textes


def test_si_toutes_les_dimensions_sont_sensibles_ni_dimension_ni_comparer_ne_sortent(
    racine, monkeypatch
):
    # Bug attrapé : repli sur une colonne sensible faute de dimension non sensible.
    monkeypatch.setattr(config, "MAX_SUGGESTIONS", 10, raising=False)
    id_projet = projets.creer_projet(racine, "Tout sensible")["id"]
    lignes = [
        ("2026-01-01", "12 rue des Lilas", 100),
        ("2026-02-01", "8 avenue Victor Hugo", 120),
        ("2026-03-01", "12 rue des Lilas", 140),
    ]
    deposer(racine, id_projet, "ventes", ("date", "adresse", "ca"), lignes)
    definir_colonne(racine, id_projet, "ventes", "ca", libelle="CA")

    propositions = suggerer(racine, id_projet)
    tout = "\n".join(p["texte"] for p in propositions)

    assert "adresse" not in tout
    assert "Lilas" not in tout
    assert "Victor Hugo" not in tout
    assert all(not p["texte"].startswith("/comparer") for p in propositions)
    assert "Comment évolue le CA par mois ?" in [p["texte"] for p in propositions]


VENTES_F_ENTETE = ("jour", "ville", "client", "montant")
VENTES_F_LIGNES = [
    ("2024-02-10", "Paris", "c1", 10),
    ("2024-02-29", "Lyon", "c2", 20),
    ("2025-02-10", "Paris", "c3", 30),
    ("2025-02-20", "Lyon", "c1", 40),
]
ROLES_VENTES_F = {
    "jour": {"role": "date"},
    "ville": {"role": "dimension", "sensible": False},
    "client": {"role": "dimension", "sensible": False},
    "montant": {"role": "mesure", "sensible": False},
}


def test_les_suggestions_ne_proposent_pas_une_dimension_sensible_dans_une_autre_table(racine):
    id_projet = projets.creer_projet(racine, "Suggestions F")["id"]
    deposer(racine, id_projet, "ventes", VENTES_F_ENTETE, VENTES_F_LIGNES)
    definir_colonnes(racine, id_projet, "ventes", ROLES_VENTES_F)
    avant = " ".join(s["texte"] for s in suggerer(racine, id_projet))
    assert "client" in avant  # sans la table sensible, la dimension est proposée

    deposer(racine, id_projet, "clients", ("client", "segment"), [("c1", "A"), ("c2", "B")])
    definir_colonnes(
        racine, id_projet, "clients", {"client": {"role": "dimension", "sensible": True}}
    )
    apres = " ".join(s["texte"] for s in suggerer(racine, id_projet))

    assert "client" not in apres


# --- Élision et libellé trop long ---------------------------------------------------------------

ELISIONS = [
    ("encours", "l'encours", "de l'encours"),
    ("CA", "le CA", "du CA"),
    ("écart", "l'écart", "de l'écart"),
    ("horaire", "l'horaire", "de l'horaire"),
    # Libellé qui porte déjà son article : gardé tel quel, « le » devient « du ».
    ("le CA", "le CA", "du CA"),
]


def test_elision_juste_dans_les_gabarits_et_article_du_libelle_jamais_double(racine):
    # Bugs attrapés : « de encours », « de le CA », « le encours », voyelle accentuée ou h muet
    # oubliés dans l'élision ; « le le CA » ou « du le CA » quand l'utilisateur a déjà mis
    # l'article dans le libellé du contrat.
    id_projet = projets.creer_projet(racine, "Elision")["id"]
    deposer(racine, id_projet, "ventes", ENTETE_VENTES, LIGNES_VENTES)

    for libelle, article_defini, article_de in ELISIONS:
        definir_colonne(racine, id_projet, "ventes", "ca", libelle=libelle)

        gabarits = textes_de(suggerer(racine, id_projet), "gabarit")

        assert gabarits == [
            f"Comment évolue {article_defini} par mois ?",
            f"Quel est {article_defini} par canal ?",
            f"Quelle est la répartition {article_de} par canal et ville ?",
        ], libelle
        assert all("le le " not in g.lower() and "du le " not in g.lower() for g in gabarits)


def test_un_libelle_de_40_caracteres_est_accepte_et_de_41_ecarte_sa_proposition(
    racine, monkeypatch
):
    # Bug attrapé : plafond de 40 caractères absent, tronqué au lieu d'écarter, ou borne décalée
    # à 39 ou 41 ; ou question certifiée (non concernée) écartée à tort.
    monkeypatch.setattr(config, "MAX_SUGGESTIONS", 10, raising=False)
    pile_40 = "CA " + "a" * 37
    trop_41 = "CA " + "b" * 38
    dim_41 = "Dimension " + "z" * 31
    assert (len(pile_40), len(trop_41), len(dim_41)) == (40, 41, 41)

    # 1. Métriques : 40 acceptée, 41 écartée.
    id_met = projets.creer_projet(racine, "Longueurs metriques")["id"]
    deposer(racine, id_met, "ventes", ENTETE_VENTES, LIGNES_VENTES)
    metriques.definir(
        racine,
        id_met,
        [
            une_metrique("m_ok", pile_40, expression="sum(ca)"),
            une_metrique("m_long", trop_41, expression="sum(marge)"),
        ],
    )
    # Requête certifiée > 40 caractères : elle doit rester « telle quelle ».
    question_longue = (
        "Quelle est la contribution trimestrielle des magasins au chiffre d'affaires ?"
    )
    assert len(question_longue) > 40
    assert requetes.interroger(
        racine, id_met, "SELECT sum(ca) AS ca FROM ventes", "q-longue", "Question longue"
    ).ok
    certifiees.certifier(racine, id_met, "q-longue", question_longue)

    textes_met = textes_de(suggerer(racine, id_met))
    assert question_longue in textes_met
    assert f"Comment évolue le {pile_40} par mois ?" in textes_met
    assert all(trop_41[:20] not in t for t in textes_met)

    # 2. Mesure du contrat > 40 caractères : gabarits sur cette mesure écartés.
    id_mes = projets.creer_projet(racine, "Longueur mesure")["id"]
    deposer(racine, id_mes, "ventes", ENTETE_VENTES, LIGNES_VENTES)
    definir_colonne(racine, id_mes, "ventes", "ca", libelle=trop_41)
    assert textes_de(suggerer(racine, id_mes), "gabarit") == []

    # 3. Dimension du contrat > 40 caractères : les gabarits qui la citent sont écartés, mais
    # l'évolution par date reste.
    id_dim = projets.creer_projet(racine, "Longueur dimension")["id"]
    deposer(racine, id_dim, "ventes", ENTETE_VENTES, LIGNES_VENTES)
    definir_colonne(racine, id_dim, "ventes", "ca", libelle="CA")
    definir_colonne(racine, id_dim, "ventes", "canal", libelle=dim_41)
    gabarits_dim = textes_de(suggerer(racine, id_dim), "gabarit")
    assert "Comment évolue le CA par mois ?" in gabarits_dim
    assert all(dim_41[:20] not in g for g in gabarits_dim)
