"""Spec 89 (éditer la mise en scène depuis l'interface) : `edition.apercu` et
`edition.publier`, et leurs actions `apercu_edition` et `publier_edition` du graphe `projet`.
Projets construits par l'interface publique, ni réseau, ni clé, ni modèle, ni Jev.

Critère « `modifier_textes` et `changer_composition` gardent leur comportement » : rien de neuf
ici. Les tests existants des specs 15 et 55 (`test_supports.py`, `test_rendu.py`,
`test_graphe_projet.py`, `test_spec_78.py`) le couvrent et restent inchangés.

Formes fixées par le contrat de l'agent principal (2026-12-17), reprises telles quelles :
- `apercu` rend `{support, logo, possibles, textes, textes_non_verifies}` et n'écrit rien ;
- `publier` publie une version d'origine `edition` ; refus `ErreurProjet`, rien d'écrit ;
- un changement désigne l'état après les changements précédents ; `rejeu.json` porte les choix
  aux chemins finaux (`origines_gabarits`, `origines`, `mesures`, `origines_mesures`,
  `mises_en_avant`).

Hypothèses de ces tests au-delà du contrat :
- le message du refus d'un gabarit impossible contient la raison telle que `possibles` la rend ;
- la diapositive `synthese` que le moteur ajoute seul n'entre pas dans l'ordre comparé ;
- la diapositive ajoutée se reconnaît à son analyse (son titre n'est pas fixé).
"""

import copy
import csv
import io
import json
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from constat import automatisations, contrats, edition, projets, rendu, requetes, supports
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet

COLONNES = ("zone_qzx", "ville_qzx", "mois_qzx", "montant_qzx", "taux_qzx", "marge_qzx")
SENSIBLES = ("ville_qzx", "marge_qzx")
VILLES = ("Vaqx", "Vbqx", "Vcqx", "Vdqx", "Veqx", "Vfqx")
ZONES = ("Nordqx", "Sudqx", "Estqx")

# (zone, ville, mois, montant, taux, marge). Montant par zone : Nordqx 3200, Sudqx 2422, Estqx
# 1673. Par mois : 1748, 1893, 1565, 2089 (le dernier mois remonte).
LIGNES: list[tuple[str, str, str, int, float, int]] = [
    ("Nordqx", "Vaqx", "2026-01", 410, 10, 40),
    ("Nordqx", "Vaqx", "2026-02", 436, 10.5, 41),
    ("Nordqx", "Vaqx", "2026-03", 385, 11, 42),
    ("Nordqx", "Vaqx", "2026-04", 476, 11.5, 43),
    ("Nordqx", "Vbqx", "2026-01", 362, 11, 43),
    ("Nordqx", "Vbqx", "2026-02", 388, 11.5, 44),
    ("Nordqx", "Vbqx", "2026-03", 326, 12, 45),
    ("Nordqx", "Vbqx", "2026-04", 417, 12.5, 46),
    ("Sudqx", "Vcqx", "2026-01", 308, 12, 46),
    ("Sudqx", "Vcqx", "2026-02", 334, 12.5, 47),
    ("Sudqx", "Vcqx", "2026-03", 283, 13, 48),
    ("Sudqx", "Vcqx", "2026-04", 363, 13.5, 49),
    ("Sudqx", "Vdqx", "2026-01", 275, 13, 49),
    ("Sudqx", "Vdqx", "2026-02", 290, 13.5, 50),
    ("Sudqx", "Vdqx", "2026-03", 239, 14, 51),
    ("Sudqx", "Vdqx", "2026-04", 330, 14.5, 52),
    ("Estqx", "Veqx", "2026-01", 221, 14, 52),
    ("Estqx", "Veqx", "2026-02", 247, 14.5, 53),
    ("Estqx", "Veqx", "2026-03", 185, 15, 54),
    ("Estqx", "Veqx", "2026-04", 276, 15.5, 55),
    ("Estqx", "Vfqx", "2026-01", 172, 15, 55),
    ("Estqx", "Vfqx", "2026-02", 198, 15.5, 56),
    ("Estqx", "Vfqx", "2026-03", 147, 16, 57),
    ("Estqx", "Vfqx", "2026-04", 227, 16.5, 58),
]

ANALYSES = {
    "par-zone": (
        "SELECT zone_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC"
    ),
    "mensuel": "SELECT mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 1",
    "taux-par-zone": (
        "SELECT zone_qzx, avg(taux_qzx) AS taux_qzx FROM ventes GROUP BY 1 ORDER BY 1"
    ),
    "marge-par-zone": (
        "SELECT zone_qzx, sum(marge_qzx) AS marge_qzx FROM ventes GROUP BY 1 ORDER BY 1"
    ),
    "par-ville": (
        "SELECT ville_qzx, sum(montant_qzx) AS montant_qzx FROM ventes GROUP BY 1 ORDER BY 2 DESC"
    ),
}

D0 = "sections[0].diapositives[0]"
D1 = "sections[0].diapositives[1]"
G0 = f"{D0}.graphiques[0]"
TITRE_D0 = "Nordqx mène les zones"
TITRE_D1 = "Le montant remonte"
RE_DIAPOSITIVE = re.compile(r"sections\[\d+\]\.diapositives\[\d+\]")


# --- Projet ------------------------------------------------------------------------------------


class Projet89:
    """Un projet `ventes` construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]
        self.supports: dict[str, str] = {}

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, colonnes: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(colonnes)
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, "ventes.csv", f.getvalue().encode("utf-8"))

    def contrat(self, **champs_par_colonne: dict[str, Any]) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne.update(champs_par_colonne.get(colonne["nom"], {}))
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def interroger(self, id_analyse: str, sql: str) -> None:
        resultat = requetes.interroger(
            self.racine, self.id, sql, id_analyse, f"Analyse {id_analyse}"
        )
        assert resultat.ok, resultat.texte

    def publier_demande(self, cle: str, demande: dict[str, Any]) -> None:
        resultat = supports.composer(self.racine, self.id, copy.deepcopy(demande))
        assert resultat.ok is True, resultat.texte
        assert resultat.fiche is not None
        assert resultat.fiche["version"] == 1
        self.supports[cle] = resultat.fiche["support"]

    def version(self, support: str, n: int) -> Path:
        return self.dossier / "supports" / support / f"v{n}"

    def versions(self, support: str) -> list[int]:
        return sorted(int(v.name[1:]) for v in (self.dossier / "supports" / support).glob("v*"))

    def json_de(self, support: str, n: int, nom: str) -> dict[str, Any]:
        return json.loads((self.version(support, n) / nom).read_text(encoding="utf-8"))

    def apercu(self, support: str, changements: list[dict[str, Any]], n: int = 1):
        return edition.apercu(self.racine, self.id, support, n, copy.deepcopy(changements))

    def publier(self, support: str, changements: list[dict[str, Any]], n: int = 1):
        return edition.publier(self.racine, self.id, support, n, copy.deepcopy(changements))


def diapositive(analyse: str, titre: str) -> dict[str, Any]:
    return {"analyse": analyse, "titre": titre}


def demande_de(titre: str, *sections: tuple[str, list[dict[str, Any]]]) -> dict[str, Any]:
    return {
        "titre": titre,
        "sections": [{"titre": t, "diapositives": d} for t, d in sections],
        "conclusion": ["Suivre les ventes"],
    }


# Support `zones` : D0 le montant par zone (barres, Nordqx mis en avant par le titre), D1 le
# montant mensuel (preuve par la table du moteur ; `chiffre_heros` possible).
DEMANDE_ZONES = demande_de(
    "Bilan des zones",
    ("Activité", [diapositive("par-zone", TITRE_D0), diapositive("mensuel", TITRE_D1)]),
)
# Support `detail` : deux sections, quatre diapositives.
DEMANDE_DETAIL = demande_de(
    "Bilan détaillé",
    (
        "Activité",
        [
            diapositive("par-zone", TITRE_D0),
            diapositive("mensuel", TITRE_D1),
            diapositive("taux-par-zone", "Le taux varie"),
        ],
    ),
    ("Détail", [diapositive("marge-par-zone", "La marge suit")]),
)
# Support `villes` : la ville et la marge deviennent sensibles après la publication.
DEMANDE_VILLES = demande_de(
    "Bilan des villes",
    (
        "Villes",
        [
            diapositive("par-ville", "Les villes se distinguent"),
            diapositive("marge-par-zone", "La marge suit"),
            diapositive("mensuel", TITRE_D1),
        ],
    ),
)


def construire(racine: Path) -> Projet89:
    p = Projet89(racine)
    p.deposer(COLONNES, LIGNES)
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    p.publier_demande("zones", DEMANDE_ZONES)
    p.publier_demande("detail", DEMANDE_DETAIL)
    p.publier_demande("villes", DEMANDE_VILLES)
    return p


def copie(source: Projet89, tmp_path: Path) -> Projet89:
    racine = tmp_path / "donnees"
    shutil.copytree(source.racine, racine)
    p = Projet89(racine, id_projet=source.id)
    p.supports = dict(source.supports)
    return p


@pytest.fixture(scope="module")
def base_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet89:
    return construire(tmp_path_factory.mktemp("base89") / "donnees")


@pytest.fixture
def p(base_fige: Projet89, tmp_path: Path) -> Projet89:
    return copie(base_fige, tmp_path)


# Analyse `ca, part` : région (texte), CA en €, part en %. Sans `mesure`, le moteur dessine le CA.
PARTS = [["Nordqx", 435, 43.5], ["Sudqx", 365, 36.5], ["Estqx", 200, 20]]


@pytest.fixture(scope="module")
def parts_fige(tmp_path_factory: pytest.TempPathFactory) -> Projet89:
    p = Projet89(tmp_path_factory.mktemp("parts89") / "donnees")
    p.deposer(("region", "ca", "part"), PARTS)
    p.contrat(ca={"unite": "€"}, part={"unite": "%", "agregation": "moyenne"})
    p.interroger("ca-part", "SELECT region, ca, part FROM ventes ORDER BY ca DESC")
    p.publier_demande(
        "parts",
        demande_de(
            "Bilan des régions", ("Régions", [diapositive("ca-part", "Les régions se distinguent")])
        ),
    )
    return p


@pytest.fixture
def pp(parts_fige: Projet89, tmp_path: Path) -> Projet89:
    return copie(parts_fige, tmp_path / "parts")


# --- Outils ------------------------------------------------------------------------------------


def instantane(racine: Path) -> tuple[dict[str, tuple[bytes, int]], list[str]]:
    """Chaque fichier sous `racine` (contenu et date de modification) et chaque dossier."""
    fichiers = {
        str(f.relative_to(racine)): (f.read_bytes(), f.stat().st_mtime_ns)
        for f in sorted(racine.rglob("*"))
        if f.is_file()
    }
    dossiers = [str(d.relative_to(racine)) for d in sorted(racine.rglob("*")) if d.is_dir()]
    return fichiers, dossiers


def par_chemin(support: dict[str, Any], chemin: str) -> dict[str, Any]:
    (d,) = [d for d in support["diapositives"] if d.get("chemin") == chemin]
    return d


def graphique(support: dict[str, Any], chemin: str) -> dict[str, Any]:
    (g,) = [
        g
        for d in support["diapositives"]
        for g in d.get("graphiques") or []
        if g["chemin"] == chemin
    ]
    return g


def contenu(support: dict[str, Any]) -> list[tuple[str, str | None]]:
    """`(chemin, titre)` des diapositives de contenu, dans l'ordre, sans la synthèse du moteur."""
    return [
        (d["chemin"], d.get("titre"))
        for d in support["diapositives"]
        if RE_DIAPOSITIVE.fullmatch(d.get("chemin") or "") and d.get("gabarit") != "synthese"
    ]


def gabarit_publie(p: Projet89, support: str, n: int, chemin: str) -> tuple[str, str | None]:
    d = par_chemin(p.json_de(support, n, "support.json"), chemin)
    rejeu = p.json_de(support, n, "rejeu.json")
    return d.get("gabarit", "preuve"), (rejeu.get("origines_gabarits") or {}).get(chemin)


def texte(chemin: str, valeur: str) -> dict[str, Any]:
    return {"type": "texte", "chemin": chemin, "texte": valeur}


def gabarit(chemin: str, valeur: str) -> dict[str, Any]:
    return {"type": "gabarit", "chemin": chemin, "gabarit": valeur}


# --- Une édition en cours, une version ---------------------------------------------------------


def test_trois_changements_publient_une_seule_version_qui_les_porte_et_l_origine_reste_intacte(
    p: Projet89,
) -> None:
    # Bug attrapé : une version par changement (comme `modifier_textes` puis
    # `changer_composition`) ; le gabarit noté à l'ancien chemin après le déplacement ; ou la
    # version d'origine réécrite. Par l'action `publier_edition` du graphe.
    support = p.supports["zones"]
    avant_v1 = instantane(p.version(support, 1))
    graphe = build_graphe_projet(p.racine)

    sortie = graphe.invoke(
        {
            "projet": p.id,
            "action": "publier_edition",
            "support": support,
            "version": 1,
            "changements": [
                texte(f"{D0}.titre", "Nordqx reste en tête"),
                gabarit(D1, "chiffre_heros"),
                {"type": "ordre", "chemin": D1, "vers": D0},
            ],
        }
    )

    assert sortie["ok"] is True, sortie["erreur"]
    fiche = sortie["resultat"]
    assert (fiche["version"], fiche["origine"]) == (2, "edition")
    assert p.versions(support) == [1, 2]
    assert instantane(p.version(support, 1)) == avant_v1
    ecrit = p.json_de(support, 2, "support.json")
    assert contenu(ecrit) == [(D0, TITRE_D1), (D1, "Nordqx reste en tête")]
    assert par_chemin(ecrit, D0)["gabarit"] == "chiffre_heros"
    rejeu = p.json_de(support, 2, "rejeu.json")
    assert [d["analyse"] for d in rejeu["demande"]["sections"][0]["diapositives"]] == [
        "mensuel",
        "par-zone",
    ]
    assert rejeu["gabarits"][D0] == "chiffre_heros"
    assert rejeu["origines_gabarits"][D0] == "utilisateur"
    assert rejeu["origines_gabarits"].get(D1) != "utilisateur"


# --- L'aperçu ----------------------------------------------------------------------------------


def test_l_apercu_rend_le_support_de_l_edition_en_cours_sans_rien_ecrire(p: Projet89) -> None:
    # Bug attrapé : l'aperçu calculé en publiant puis en effaçant (un dossier de travail, une
    # ligne du journal ou une version restent), ou un aperçu qui montre la version d'origine.
    support = p.supports["zones"]
    avant = instantane(p.racine)

    apercu = p.apercu(
        support,
        [texte(f"{D0}.titre", "Nordqx reste en tête"), gabarit(D1, "chiffre_heros")],
    )

    assert instantane(p.racine) == avant
    assert par_chemin(apercu["support"], D0)["titre"] == "Nordqx reste en tête"
    assert par_chemin(apercu["support"], D1)["gabarit"] == "chiffre_heros"
    textes = {t["chemin"]: t["texte"] for t in apercu["textes"]}
    assert textes[f"{D0}.titre"] == "Nordqx reste en tête"


def test_l_apercu_sans_changement_rend_la_version_telle_que_lue_sans_rien_ecrire(
    p: Projet89,
) -> None:
    # Bug attrapé : l'entrée en mode édition recompose le support (gabarit ou graphique changés
    # avant tout clic), refuse une liste vide, ou écrit une version.
    support = p.supports["zones"]
    lu = supports.lire_support(p.racine, p.id, support, 1)["support"]

    logo = supports.lire_support(p.racine, p.id, support, 1)["logo"]
    avant = instantane(p.racine)

    apercu = p.apercu(support, [])

    assert instantane(p.racine) == avant
    assert apercu["logo"] == logo

    def forme(s: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [
            (
                d.get("chemin"),
                d.get("gabarit"),
                d.get("titre"),
                *(
                    (
                        g.get("composition"),
                        g["encodage"].get("valeurs"),
                        g.get("mise_en_avant"),
                        g.get("donnees"),
                    )
                    for g in d.get("graphiques") or []
                ),
            )
            for d in s["diapositives"]
        ]

    assert forme(apercu["support"]) == forme(lu)
    assert apercu["textes"] == supports.lire_textes(p.racine, p.id, support, 1)["textes"]


def test_l_action_apercu_edition_du_graphe_rend_le_support_modifie_et_les_possibles(
    p: Projet89,
) -> None:
    # Bug attrapé : l'action absente de la table du graphe, `changements` perdu en route (aperçu
    # de la version d'origine), ou `possibles` retiré de la sortie.
    support = p.supports["zones"]
    graphe = build_graphe_projet(p.racine)

    sortie = graphe.invoke(
        {
            "projet": p.id,
            "action": "apercu_edition",
            "support": support,
            "version": 1,
            "changements": [texte(f"{D0}.titre", "Nordqx reste en tête")],
        }
    )

    assert sortie["ok"] is True, sortie["erreur"]
    resultat = sortie["resultat"]
    assert par_chemin(resultat["support"], D0)["titre"] == "Nordqx reste en tête"
    assert set(resultat["possibles"]["diapositives"]) == {D0, D1}
    assert G0 in resultat["possibles"]["graphiques"]
    assert p.versions(support) == [1]


# --- Gabarits ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "impossible",
    [
        pytest.param("comparaison", id="comparaison-sur-une-analyse"),
        pytest.param("chiffre_heros", id="heros-sur-trois-zones"),
    ],
)
def test_un_gabarit_impossible_est_refuse_avec_sa_raison_et_rien_n_est_ecrit(
    p: Projet89, impossible: str
) -> None:
    # Bug attrapé : le gabarit publié quand même (le web dessinerait une comparaison sans
    # second graphique), un refus muet, ou une version écrite avant le refus.
    support = p.supports["zones"]
    gabarits = p.apercu(support, [])["possibles"]["diapositives"][D0]["gabarits"]
    (choix,) = [g for g in gabarits if g["gabarit"] == impossible]
    assert choix["possible"] is False
    avant = instantane(p.racine)

    with pytest.raises(ErreurProjet) as refus:
        p.publier(support, [gabarit(D0, impossible)])

    assert choix["raison"] in str(refus.value)
    assert instantane(p.racine) == avant


def test_les_possibles_listent_tous_les_gabarits_et_compositions_avec_une_raison_sans_donnee_sensible(
    p: Projet89,
) -> None:
    # Bug attrapé : les impossibles cachés (le web ne peut les griser), une raison pour un
    # possible, ou une raison, une mesure proposée ou un libellé qui cite une colonne sensible
    # ou une ville (valeur d'une colonne sensible), dans les possibles ou dans l'aperçu.
    support = p.supports["villes"]
    p.contrat(**{nom: {"sensible": True} for nom in SENSIBLES})

    apercu = p.apercu(support, [])

    possibles = apercu["possibles"]
    diapositives = possibles["diapositives"]
    # `>=` : la synthèse que le moteur ajoute seul peut avoir, ou non, son menu.
    assert set(diapositives) >= {D0, D1, "sections[0].diapositives[2]"}
    impossibles: list[str] = []
    for chemin, entree in diapositives.items():
        liste = entree["gabarits"]
        assert sorted(g["gabarit"] for g in liste) == sorted(rendu.GABARITS), chemin
        for g in liste:
            if g["possible"] is True:
                assert "raison" not in g, (chemin, g)
            else:
                assert g["possible"] is False, (chemin, g)
                assert isinstance(g["raison"], str) and g["raison"].strip(), (chemin, g)
                assert "\n" not in g["raison"], (chemin, g)
                impossibles.append(g["raison"])
    assert impossibles, "chaque diapositive d'une analyse rend au moins la comparaison impossible"
    for chemin, entree in possibles["graphiques"].items():
        liste = entree["compositions"]
        assert sorted(c["composition"] for c in liste) == sorted(rendu.COMPOSITIONS), chemin
        for c in liste:
            assert ("raison" in c) is (c["possible"] is False), (chemin, c)
        assert not set(entree["mesures"]) & set(SENSIBLES), (chemin, entree["mesures"])
    brut = json.dumps(possibles, ensure_ascii=False)
    for interdit in (*SENSIBLES, *VILLES):
        assert interdit not in brut, interdit
    for raison in impossibles:
        for valeur in (*ZONES, "2026-0", "3200", "2089"):
            assert valeur not in raison, (valeur, raison)
    dessine = json.dumps(apercu["support"], ensure_ascii=False)
    for ville in VILLES:
        assert ville not in dessine, ville


def test_un_gabarit_choisi_par_l_utilisateur_est_garde_par_le_rejeu_d_une_automatisation(
    p: Projet89,
) -> None:
    # Bug attrapé : le rejeu redemande le gabarit à la table du moteur, qui rend `preuve` : le
    # chiffre héros choisi par l'utilisateur disparaît à la prochaine exécution.
    support = p.supports["zones"]
    assert gabarit_publie(p, support, 1, D1) == ("preuve", "moteur")
    gabarits = p.apercu(support, [])["possibles"]["diapositives"][D1]["gabarits"]
    possibles = {g["gabarit"] for g in gabarits if g["possible"] is True}
    assert {"preuve", "chiffre_heros"} <= possibles
    fiche = p.publier(support, [gabarit(D1, "chiffre_heros")])
    assert fiche["version"] == 2
    assert gabarit_publie(p, support, 2, D1) == ("chiffre_heros", "utilisateur")
    automatisation = automatisations.creer(p.racine, p.id, support, 2)

    rejoue = automatisations.rejouer(p.racine, p.id, automatisation["id"])

    assert rejoue["etat"] == "publie", rejoue
    assert rejoue["fiche"]["version"] == 3
    assert gabarit_publie(p, support, 3, D1) == ("chiffre_heros", "utilisateur")
    assert p.json_de(support, 3, "rejeu.json")["gabarits"][D1] == "chiffre_heros"


# --- Mesure et mise en avant -------------------------------------------------------------------


def test_changer_la_mesure_d_une_analyse_ca_part_dessine_la_part(pp: Projet89) -> None:
    # Bug attrapé : la mesure choisie ignorée (le moteur redessine le CA, première colonne),
    # ajoutée au CA au lieu de le remplacer, ou non notée comme choix de l'utilisateur.
    support = pp.supports["parts"]
    avant = graphique(pp.json_de(support, 1, "support.json"), G0)
    assert avant["encodage"]["valeurs"] == ["ca"]
    assert pp.apercu(support, [])["possibles"]["graphiques"][G0]["mesures"] == ["ca", "part"]

    fiche = pp.publier(support, [{"type": "mesure", "chemin": G0, "mesure": "part"}])

    assert fiche["version"] == 2
    assert graphique(pp.json_de(support, 2, "support.json"), G0)["encodage"]["valeurs"] == ["part"]
    rejeu = pp.json_de(support, 2, "rejeu.json")
    assert rejeu["mesures"][G0] == ["part"]
    assert rejeu["origines_mesures"][G0] == "utilisateur"


def test_une_mise_en_avant_choisie_s_affiche_puis_s_enleve_meme_quand_le_titre_cite_la_modalite(
    p: Projet89,
) -> None:
    # Bug attrapé : la mise en avant recalculée sur le titre (Nordqx revient après le second
    # clic, ou Sudqx n'est jamais montrée), ou `null` confondu avec « pas de choix ».
    support = p.supports["zones"]
    assert graphique(p.json_de(support, 1, "support.json"), G0)["mise_en_avant"] == "Nordqx"

    p.publier(support, [{"type": "mise_en_avant", "chemin": G0, "modalite": "Sudqx"}])
    assert graphique(p.json_de(support, 2, "support.json"), G0)["mise_en_avant"] == "Sudqx"
    assert p.json_de(support, 2, "rejeu.json")["mises_en_avant"][G0] == "Sudqx"

    p.publier(support, [{"type": "mise_en_avant", "chemin": G0, "modalite": None}], n=2)

    ecrit = p.json_de(support, 3, "support.json")
    assert par_chemin(ecrit, D0)["titre"] == TITRE_D0
    assert graphique(ecrit, G0)["mise_en_avant"] is None
    mises = p.json_de(support, 3, "rejeu.json")["mises_en_avant"]
    assert G0 in mises
    assert mises[G0] is None


def test_une_mesure_et_une_mise_en_avant_choisies_sont_gardees_par_le_rejeu(pp: Projet89) -> None:
    # Bug attrapé : `mesures` ou `mises_en_avant` de `rejeu.json` non relus par
    # l'automatisation : le graphique revient au CA et à la mise en avant du moteur.
    support = pp.supports["parts"]
    pp.publier(
        support,
        [
            {"type": "mesure", "chemin": G0, "mesure": "part"},
            {"type": "mise_en_avant", "chemin": G0, "modalite": "Sudqx"},
        ],
    )
    automatisation = automatisations.creer(pp.racine, pp.id, support, 2)

    rejoue = automatisations.rejouer(pp.racine, pp.id, automatisation["id"])

    assert rejoue["etat"] == "publie", rejoue
    g = graphique(pp.json_de(support, 3, "support.json"), G0)
    assert (g["encodage"]["valeurs"], g["mise_en_avant"]) == (["part"], "Sudqx")
    rejeu = pp.json_de(support, 3, "rejeu.json")
    assert rejeu["origines_mesures"][G0] == "utilisateur"
    assert rejeu["mises_en_avant"][G0] == "Sudqx"


# --- Structure ---------------------------------------------------------------------------------


def test_supprimer_deplacer_dans_une_autre_section_et_ajouter_donnent_l_ordre_attendu(
    p: Projet89,
) -> None:
    # Bug attrapé : chemins lus sur la version d'origine au lieu de l'état après le changement
    # précédent (la mauvaise diapositive déplacée), déplacement resté dans la même section, ou
    # analyse ajoutée sans ses données figées (la version ne se relit plus).
    support = p.supports["detail"]
    sur_disque = (p.dossier / "analyses" / "par-ville.csv").read_bytes()
    assert not (p.version(support, 1) / "donnees" / "par-ville.csv").exists()
    ajoutables = p.apercu(support, [])["possibles"]["analyses"]
    assert {"id": "par-ville", "description": "Analyse par-ville"} in ajoutables

    p.publier(
        support,
        [
            {"type": "supprimer", "chemin": D0},
            {"type": "ordre", "chemin": D1, "vers": "sections[1].diapositives[0]"},
            {"type": "ajouter", "analyse": "par-ville", "vers": "sections[0]"},
        ],
    )

    rejeu = p.json_de(support, 2, "rejeu.json")
    sections = rejeu["demande"]["sections"]
    assert [s["titre"] for s in sections] == ["Activité", "Détail"]
    assert [[d.get("analyse") for d in s["diapositives"]] for s in sections] == [
        ["mensuel", "par-ville"],
        ["taux-par-zone", "marge-par-zone"],
    ]
    titres = contenu(p.json_de(support, 2, "support.json"))
    assert [c for c, _ in titres] == [
        D0,
        D1,
        "sections[1].diapositives[0]",
        "sections[1].diapositives[1]",
    ]
    assert [t for c, t in titres if c != D1] == [TITRE_D1, "Le taux varie", "La marge suit"]
    assert TITRE_D0 not in {t for _, t in titres}
    assert (p.version(support, 2) / "donnees" / "par-ville.csv").read_bytes() == sur_disque


@pytest.mark.parametrize(
    ("changement", "lu"),
    [
        pytest.param(
            {"type": "annexe", "chemin": D1, "valeur": True},
            lambda s, r: par_chemin(s, D1)["annexe"] is True,
            id="annexe",
        ),
        pytest.param(
            {"type": "cle", "chemin": D0, "valeur": True},
            lambda s, r: par_chemin(s, D0)["cle"] is True,
            id="cle",
        ),
        pytest.param(
            {"type": "composition", "chemin": G0, "composition": "anneau"},
            lambda s, r: (
                graphique(s, G0)["composition"] == "anneau" and r["origines"][G0] == "utilisateur"
            ),
            id="composition",
        ),
    ],
)
def test_annexe_cle_et_composition_choisies_sont_publiees(
    p: Projet89, changement: dict[str, Any], lu: Any
) -> None:
    # Bug attrapé : un type de changement accepté par l'aperçu mais ignoré à la publication, ou
    # une composition choisie notée comme venue de la règle (le rejeu la remplacerait).
    support = p.supports["zones"]
    assert par_chemin(p.json_de(support, 1, "support.json"), D1)["annexe"] is False

    p.publier(support, [changement])

    assert lu(p.json_de(support, 2, "support.json"), p.json_de(support, 2, "rejeu.json"))


@pytest.mark.parametrize(
    ("cle", "changements"),
    [
        pytest.param("zones", [], id="liste-vide"),
        pytest.param("parts", [{"type": "supprimer", "chemin": D0}], id="derniere-diapositive"),
    ],
)
def test_une_edition_vide_ou_qui_supprime_la_derniere_diapositive_est_refusee_sans_rien_ecrire(
    p: Projet89, pp: Projet89, cle: str, changements: list[dict[str, Any]]
) -> None:
    # Bug attrapé : une version identique publiée pour rien, ou un support sans diapositive
    # publié (la visionneuse n'a plus rien à montrer).
    projet = pp if cle == "parts" else p
    support = projet.supports[cle]
    avant = instantane(projet.racine)

    with pytest.raises(ErreurProjet):
        projet.publier(support, changements)

    assert instantane(projet.racine) == avant
    assert projet.versions(support) == [1]


# --- Textes ------------------------------------------------------------------------------------


def test_un_nombre_saisi_absent_des_donnees_est_publie_et_signale(p: Projet89) -> None:
    # Bug attrapé : le texte de l'utilisateur bloqué comme un texte du modèle (décision 0006),
    # ou publié sans figurer dans `textes_non_verifies`.
    support = p.supports["zones"]

    fiche = p.publier(support, [texte(f"{D0}.titre", "Nordqx fait 9876 ventes")])

    assert fiche["version"] == 2
    assert par_chemin(p.json_de(support, 2, "support.json"), D0)["titre"] == (
        "Nordqx fait 9876 ventes"
    )
    signales = [e for e in fiche.get("textes_non_verifies") or [] if e["chemin"] == f"{D0}.titre"]
    assert [[str(n) for n in e["nombres"]] for e in signales] == [["9876"]]


def test_l_apercu_signale_deja_le_nombre_saisi_absent_des_donnees(p: Projet89) -> None:
    # Bug attrapé : le signalement calculé à la publication seulement : l'utilisateur ne voit
    # pas, avant de publier, que son chiffre ne sera pas vérifié.
    support = p.supports["zones"]

    apercu = p.apercu(support, [texte(f"{D0}.titre", "Nordqx fait 9876 ventes")])

    signales = [e for e in apercu["textes_non_verifies"] if e["chemin"] == f"{D0}.titre"]
    assert [[str(n) for n in e["nombres"]] for e in signales] == [["9876"]]


# --- Version plus récente ----------------------------------------------------------------------


def test_publier_depuis_une_version_qui_n_est_plus_la_derniere_est_refuse_sans_rien_ecrire(
    p: Projet89,
) -> None:
    # Bug attrapé : l'édition ouverte sur la v1 publiée par-dessus une v2 venue d'ailleurs (la
    # correction faite entre-temps est perdue en silence).
    support = p.supports["zones"]
    supports.modifier_textes(
        p.racine, p.id, support, 1, [{"chemin": "conclusion[0]", "texte": "Suivre Estqx"}]
    )
    assert p.versions(support) == [1, 2]
    avant = instantane(p.racine)

    with pytest.raises(ErreurProjet, match=r"(?i)une version plus récente existe"):
        p.publier(support, [texte(f"{D0}.titre", "Nordqx reste en tête")], n=1)

    assert instantane(p.racine) == avant
    assert p.versions(support) == [1, 2]


def test_le_titre_d_une_diapositive_ajoutee_ne_cite_aucune_valeur_sensible(p: Projet89) -> None:
    # Bug attrapé (revue de sécurité) : le titre d'une diapositive ajoutée reprend la description
    # de l'analyse sans masquage, et l'aperçu renvoie une ville devenue sensible.
    p.interroger("zones-vaqx", ANALYSES["par-zone"])
    meta = p.dossier / "analyses" / "zones-vaqx.json"
    lue = json.loads(meta.read_text(encoding="utf-8"))
    lue["description"] = "Montant par zone, Vaqx en tête"
    meta.write_text(json.dumps(lue, ensure_ascii=False), encoding="utf-8")
    p.contrat(**{nom: {"sensible": True} for nom in SENSIBLES})
    support = p.supports["zones"]

    apercu = p.apercu(
        support, [{"type": "ajouter", "analyse": "zones-vaqx", "vers": "sections[0]"}]
    )

    ajoutee = [
        d
        for d in apercu["support"]["diapositives"]
        if any(g.get("analyse") == "zones-vaqx" for g in d.get("graphiques") or [])
    ]
    assert len(ajoutee) == 1
    assert ajoutee[0]["titre"] == "zones-vaqx"
    assert "Vaqx" not in json.dumps(apercu, ensure_ascii=False)


def test_la_mesure_choisie_survit_a_un_passage_par_le_tableau(pp: Projet89) -> None:
    # Bug attrapé : sous `tableau`, `mesures` perd la mesure choisie alors que
    # `origines_mesures` la dit choisie ; le retour aux barres est alors refusé.
    support = pp.supports["parts"]
    pp.publier(support, [{"type": "mesure", "chemin": G0, "mesure": "part"}])

    supports.changer_composition(pp.racine, pp.id, support, G0, "tableau")
    rejeu = pp.json_de(support, 3, "rejeu.json")
    assert rejeu["mesures"][G0] == ["part"]
    assert rejeu["origines_mesures"][G0] == "utilisateur"

    supports.changer_composition(pp.racine, pp.id, support, G0, "barres")
    g = graphique(pp.json_de(support, 4, "support.json"), G0)
    assert (g["composition"], g["encodage"]["valeurs"]) == ("barres", ["part"])


def test_chaque_composition_annoncee_possible_apres_une_mesure_passe_l_apercu(
    pp: Projet89,
) -> None:
    # Bug attrapé : `possibles` annonce `tableau` après le choix de la part, puis l'aperçu le
    # refuse (« Mesure refusée ») parce qu'un tableau ne dessine pas la mesure seule.
    support = pp.supports["parts"]
    mesure = {"type": "mesure", "chemin": G0, "mesure": "part"}
    possibles = pp.apercu(support, [mesure])["possibles"]["graphiques"][G0]["compositions"]
    annoncees = [c["composition"] for c in possibles if c["possible"]]
    assert "tableau" in annoncees

    for composition in annoncees:
        changement = {"type": "composition", "chemin": G0, "composition": composition}
        apercu = pp.apercu(support, [mesure, changement])
        assert graphique(apercu["support"], G0)["composition"] == composition


def test_une_mise_en_avant_sensible_non_dessinee_n_est_pas_enregistree(p: Projet89) -> None:
    # Bug attrapé : un changement de gabarit lève le contrôle de la mise en avant ; la ville
    # sensible, non dessinée, est quand même écrite dans `rejeu.json` et recopiée au rejeu.
    support = p.supports["villes"]
    p.contrat(**{nom: {"sensible": True} for nom in SENSIBLES})

    p.publier(
        support,
        [{"type": "mise_en_avant", "chemin": G0, "modalite": "Vaqx"}, gabarit(D0, "preuve")],
    )

    assert graphique(p.json_de(support, 2, "support.json"), G0)["mise_en_avant"] is None
    assert G0 not in (p.json_de(support, 2, "rejeu.json").get("mises_en_avant") or {})
    assert "Vaqx" not in (p.version(support, 2) / "rejeu.json").read_text(encoding="utf-8")


def test_une_edition_qui_ne_change_rien_est_refusee_sans_rien_ecrire(p: Projet89) -> None:
    # Bug attrapé : un titre « modifié » vers le texte en place publie une version identique.
    support = p.supports["zones"]
    avant = instantane(p.racine)

    with pytest.raises(ErreurProjet, match="Aucun changement"):
        p.publier(support, [texte(f"{D0}.titre", TITRE_D0)])

    assert instantane(p.racine) == avant
    assert p.versions(support) == [1]
