"""Spec 112, « Ne pas casser » : un tableau de bord dont les données, le contrat ou le fichier changent.
Un problème ne touche que sa vignette ou son filtre ; aucune valeur sensible ne sort. Ni réseau ni clé.

Le reste du moteur, et ses hypothèses, sont dans `test_spec_112_moteur.py`. Une de plus ici : les
sources se lisent par `read_csv`, sur une connexion ouverte par `duckdb.connect` ; c'est là que
`test_une_source_redeposee_pendant_la_lecture…` remplace les fichiers.
"""

import copy
import csv
import importlib
import io
import itertools
import json
import shutil
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import duckdb
import pytest
from starlette.testclient import TestClient

from constat import config, contrats, projets, requetes, routes
from constat.graphe_projet import ERREUR_GENERIQUE, build_graphe_projet

ORIGINE = {"Origin": "http://localhost:1420"}
LECTURE = "/constat/projet/lecture"
DOSSIER = "tableaux-de-bord"
MASQUE = requetes.MASQUE

# --- Données -------------------------------------------------------------------------------------

VENTES = ("jour", "ville", "vendeur", "montant", "prime")
# Un vendeur par ville : filtrer sur Lyon écarte Nordqx de `ventes`, pas de `visites`.
VENDEURS = {"Lyon": "Sudqx", "Nice": "Nordqx", "Brest": "Ouestqx", "Lille": "Estqx"}
Vente = tuple[str, str, str, int, int]


def ventes(villes: Sequence[str] = tuple(VENDEURS), dernier: int = 6) -> list[Vente]:
    """Une vente par ville et par mois de 2025, jusqu'à `dernier`. Brest s'arrête en mars."""
    return [
        (
            f"2025-{mois:02}-15",
            ville,
            VENDEURS.get(ville, "Centreqx"),
            20_000 + 1_000 * mois + 137 * rang,
            4_001 + 211 * rang + 17 * mois,
        )
        for mois in range(1, dernier + 1)
        for rang, ville in enumerate(villes)
        if ville != "Brest" or mois <= 3
    ]


LIGNES = ventes()
STOCKS = [("Nord", 7310), ("Sud", 7420), ("Est", 7530)]
VISITES = [(vendeur, 3 + rang) for rang, vendeur in enumerate(sorted(VENDEURS.values()))]
CAPTEURS = [(1,), (2,), (3,)]

PAR_VILLE = "SELECT ville, sum(montant) AS ca FROM ventes GROUP BY 1 ORDER BY 1"
SANS_NORD = PAR_VILLE.replace("GROUP BY", "WHERE vendeur <> 'Nordqx' GROUP BY")
ANALYSES = {
    "par-ville": (PAR_VILLE, "CA en euros"),
    "par-mois": (
        "SELECT date_trunc('month', jour) AS mois, count(*) AS commandes FROM ventes "
        "GROUP BY 1 ORDER BY 1",
        "Nombre de ventes",
    ),
    "stock": ("SELECT entrepot, sum(stock) AS stock FROM stocks GROUP BY 1 ORDER BY 1", "Stock"),
    "visites": ("SELECT contact, sum(nombre) AS n FROM visites GROUP BY 1 ORDER BY 2", "Visites"),
    "par-vendeur": (
        "SELECT vendeur, sum(montant) AS ca FROM ventes GROUP BY 1 ORDER BY 2 DESC",
        "CA en euros",
    ),
    "primes": ("SELECT ville, sum(prime) AS primes FROM ventes GROUP BY 1 ORDER BY 1", "Primes"),
    "sans-nord": (SANS_NORD, "CA par ville, sans Nordqx"),
    "depuis-fevrier": (
        "SELECT ville, count(*) AS n FROM ventes WHERE jour >= DATE '2025-02-01' "
        "GROUP BY 1 ORDER BY 1",
        "Nombre de ventes",
    ),
    "capteurs": (
        "SELECT count(*) AS n FROM capteurs a, capteurs b, capteurs c "
        "WHERE a.releve + b.releve > c.releve",
        "Croisements de relevés",
    ),
}


def par_ville(lignes: Sequence[Vente]) -> list[list[str]]:
    """Ce que doit rendre `PAR_VILLE`, compté sans le moteur."""
    sommes: Counter[str] = Counter()
    for _, ville, _, montant, _ in lignes:
        sommes[ville] += montant
    return [[ville, str(sommes[ville])] for ville in sorted(sommes)]


# --- Demandes ------------------------------------------------------------------------------------

VILLE = {"libelle": "Ville", "colonnes": ["ventes.ville"]}
PERIODE = {"libelle": "Période", "colonnes": ["ventes.jour"]}
CA, COMMANDES, STOCK, CONTACTS = "CA par ville", "Ventes par mois", "Stock", "Visites par contact"
STANDARD = {"par-ville": CA, "par-mois": COMMANDES, "stock": STOCK, "visites": CONTACTS}


def demande(
    titres: Mapping[str, str] = STANDARD,
    *,
    titre: str = "Ventes",
    onglet: str = "Vue d'ensemble",
    filtres: Sequence[Any] = (VILLE, PERIODE),
    formes: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Un tableau d'un seul onglet ; `titres` : `{analyse: titre de sa vignette}`."""
    vignettes = [
        {"analyse": a, "titre": nom, **({"forme": formes[a]} if formes and a in formes else {})}
        for a, nom in titres.items()
    ]
    onglets = [{"titre": onglet, "vignettes": vignettes}]
    return {"titre": titre, "onglets": onglets, "filtres": list(filtres)}


# --- Projet --------------------------------------------------------------------------------------


class Projet112:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]
        self._appels = itertools.count(1)

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    @property
    def moteur(self) -> Any:
        return importlib.import_module("constat.tableaux_de_bord")

    def deposer(self, table: str, colonnes: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(colonnes)
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", f.getvalue().encode("utf-8"))

    def marquer(self, *noms: str) -> None:
        """Ces colonnes de `ventes` sont sensibles, et elles seules."""
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def composer(self, voulue: dict[str, Any], **champs: Any) -> str:
        """L'id du tableau que l'agent compose ; `tableau` : celui qu'il modifie."""
        resultat, reference = self.moteur.composer(
            self.racine,
            self.id,
            copy.deepcopy({**voulue, **champs}),
            analyses_du_fil=list(ANALYSES),
            appel=f"appel-{next(self._appels)}",
        )
        assert resultat.ok, resultat.texte
        return reference["tableau"]

    def creer(self, voulue: dict[str, Any] | None = None) -> "Tableau":
        return Tableau(self, self.composer(voulue or demande()))

    def definition(self, tableau: str, version: int = 1) -> Path:
        return self.dossier / DOSSIER / tableau / f"v{version}.json"

    def demande(self, action: str, tableau: str, **arguments: Any) -> dict[str, Any]:
        return {"action": action, "projet": self.id, "tableau": tableau, **arguments}

    def file(self, voulue: dict[str, Any]) -> dict[str, Any]:
        """Ce que rend le graphe `projet`, tel que l'interface le reçoit (en JSON)."""
        sortie = build_graphe_projet(self.racine).invoke(voulue)  # type: ignore[arg-type]
        return json.loads(json.dumps(sortie))


class Tableau:
    def __init__(self, p: Projet112, id_tableau: str) -> None:
        self.p = p
        self.id = id_tableau
        # Dans l'ordre de la demande : la ville, puis la période.
        self.filtres = [f["id"] for f in self._lire()["filtres"]]

    def _lire(self, **arguments: Any) -> dict[str, Any]:
        lu = self.p.moteur.lire(self.p.racine, self.p.id, self.id, **arguments)
        return json.loads(json.dumps(lu["tableau_de_bord"]))

    def lire(
        self, villes: list[str] | None = None, periode: str | None = None, **arguments: Any
    ) -> dict[str, Any]:
        choix: dict[str, Any] = {}
        if villes is not None:
            choix[self.filtres[0]] = {"valeurs": villes}
        if periode is not None:
            choix[self.filtres[1]] = {"periode": periode}
        return self._lire(filtres=choix, **arguments)


def vignettes(lu: dict[str, Any], *sauf: str) -> dict[str, dict[str, Any]]:
    """Les vignettes par titre, sans celles que le problème touche (`sauf`)."""
    return {v["titre"]: v for v in lu["vignettes"] if v["titre"] not in sauf}


def filtre(lu: dict[str, Any], libelle: str) -> dict[str, Any]:
    (trouve,) = [f for f in lu["filtres"] if f["libelle"] == libelle]
    return trouve


def codes(v: dict[str, Any]) -> list[str]:
    return [m["code"] for m in v["mentions"]]


def fuites(donnees: Any, valeurs: Sequence[str]) -> list[str]:
    """Celles de `valeurs` que `donnees` contient, sans casse."""
    texte = json.dumps(donnees, ensure_ascii=False, default=str).lower()
    return [v for v in valeurs if v.lower() in texte]


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> Projet112:
    p = Projet112(tmp_path_factory.mktemp("donnees112") / "donnees")
    p.deposer("ventes", VENTES, LIGNES)
    p.deposer("stocks", ("entrepot", "stock"), STOCKS)
    p.deposer("visites", ("contact", "nombre"), VISITES)
    p.deposer("capteurs", ("releve",), CAPTEURS)
    for id_analyse, (sql, description) in ANALYSES.items():
        resultat = requetes.interroger(p.racine, p.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte
    return p


@pytest.fixture
def p(base_figee: Projet112, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Projet112:
    racine = tmp_path / "donnees"
    shutil.copytree(base_figee.racine, racine)
    monkeypatch.setattr(config, "DATA_DIR", racine)  # lu par les routes
    return Projet112(racine, id_projet=base_figee.id)


@pytest.fixture
def client(p: Projet112) -> TestClient:
    return TestClient(routes.app, base_url="http://localhost:2024")


def verifier_erreur(avant: dict[str, Any], apres: dict[str, Any], code: str, nomme: str) -> None:
    """La vignette dit son problème, à sa place, sans dessin."""
    assert set(apres["erreur"]) == {"code", "texte", "demande"}
    assert (apres["etat"], apres["erreur"]["code"]) == ("erreur", code)
    assert nomme in apres["erreur"]["texte"]
    assert (apres["graphique"], apres["lignes"]) == (None, [])
    assert (apres["id"], apres["place"]) == (avant["id"], avant["place"])


# --- Le tableau « Quand les données changent » ---------------------------------------------------


def test_de_nouvelles_lignes_changent_les_chiffres_et_les_listes_pas_la_definition(
    p: Projet112,
) -> None:
    # Bug attrapé : un chiffre ou la liste des villes figés à la création : la nouvelle ville ne se
    # filtre pas ; ou le dépôt qui crée une version.
    t = p.creer()
    ecrite = p.definition(t.id).read_bytes()
    avant = t.lire(["Lyon"])
    nouvelles = ventes(villes=[*VENDEURS, "Metz"], dernier=7)

    p.deposer("ventes", VENTES, nouvelles)

    tout, lyon = t.lire(), t.lire(["Lyon"])
    assert vignettes(tout)[CA]["lignes"] == par_ville(nouvelles)
    assert len(vignettes(tout)[COMMANDES]["lignes"]) == 7
    assert "Metz" in {o["valeur"] for o in filtre(tout, "Ville")["options"]}
    assert filtre(tout, "Période")["bornes"]["fin"][:7] == "2025-07"
    assert vignettes(t.lire(["Metz"]))[CA]["lignes"][0][0] == "Metz"
    # Le choix de l'utilisateur, l'onglet et les autres sources ne bougent pas.
    assert vignettes(lyon)[CA]["lignes"] == par_ville([li for li in nouvelles if li[1] == "Lyon"])
    assert (lyon["onglet"], filtre(lyon, "Ville")["valeurs"]) == (avant["onglet"], ["Lyon"])
    assert vignettes(lyon, CA, COMMANDES) == vignettes(avant, CA, COMMANDES)
    assert p.definition(t.id).read_bytes() == ecrite
    assert lyon["version"] == 1


NEGATIVES = [(j, v, n, -montant if v == "Nice" else montant, x) for j, v, n, montant, x in LIGNES]


@pytest.mark.parametrize(
    ("demandee", "lignes", "formes", "mentions"),
    [
        # Une part négative ne se dessine pas en anneau (la limite de parts est celle du moteur).
        pytest.param(
            "anneau", NEGATIVES, ("anneau", "barres_classees"), ["forme_remplacee"], id="demandee"
        ),
        pytest.param(None, ventes(["Lyon"]), ("barres", "chiffre_cle"), [], id="une-seule-ville"),
        pytest.param(
            None,
            ventes([f"Ville {chr(65 + n)}" for n in range(24)]),
            ("barres", "tableau"),
            [],
            id="trop-de-villes",
        ),
    ],
)
def test_la_forme_suit_les_donnees_et_revient_sans_que_la_place_bouge(
    p: Projet112,
    demandee: str | None,
    lignes: list[Vente],
    formes: tuple[str, str],
    mentions: list[str],
) -> None:
    # Bug attrapé : la forme remplacée écrite dans la définition (l'anneau ne revient jamais), un
    # remplacement muet, ou la page qui se réorganise à chaque dépôt.
    t = p.creer(demande(formes={"par-ville": demandee} if demandee else None))
    avant = t.lire()

    p.deposer("ventes", VENTES, lignes)
    pendant = t.lire()
    p.deposer("ventes", VENTES, LIGNES)

    lues = (vignettes(avant)[CA], vignettes(pendant)[CA])
    assert tuple(v["graphique"]["composition"] for v in lues) == formes
    assert [codes(v) for v in lues] == [[], mentions]
    assert [v["place"] for v in pendant["vignettes"]] == [v["place"] for v in avant["vignettes"]]
    assert pendant["onglets"] == avant["onglets"]
    assert vignettes(pendant, CA, COMMANDES) == vignettes(avant, CA, COMMANDES)
    assert t.lire()["vignettes"] == avant["vignettes"]


def test_une_valeur_choisie_qui_a_disparu_est_retiree_et_comptee(p: Projet112) -> None:
    # Bug attrapé : le tableau vide parce que Lyon n'existe plus, ou Lyon retirée en silence.
    t = p.creer()
    p.deposer("ventes", VENTES, [li for li in LIGNES if li[1] != "Lyon"])

    lu, seule = t.lire(["Lyon", "Nice"]), t.lire(["Lyon"])

    ville = filtre(lu, "Ville")
    assert (ville["actif"], ville["valeurs"], ville["retirees"]) == (True, ["Nice"], 1)
    assert lu["vignettes"] == t.lire(["Nice"])["vignettes"]
    # Plus aucune valeur choisie : une liste vide vaut « tout ».
    assert (filtre(seule, "Ville")["valeurs"], filtre(seule, "Ville")["retirees"]) == ([], 1)
    assert vignettes(seule)[CA]["lignes"] == vignettes(t.lire())[CA]["lignes"]


def test_une_selection_sans_ligne_est_vide_pas_en_erreur(p: Projet112) -> None:
    # Bug attrapé : le refus d'`interroger` pour un résultat vide montré comme une panne, ou un
    # graphique sans axe envoyé à l'écran.
    t = p.creer()
    reference = t.lire(["Lyon"], "dernier_mois")

    lu = t.lire(["Brest"], "dernier_mois")  # Brest ne vend plus depuis mars

    for titre in (CA, COMMANDES):
        v = vignettes(lu)[titre]
        assert (v["etat"], v["erreur"], v["graphique"], v["lignes"]) == ("vide", None, None, [])
        assert v["place"] == vignettes(reference)[titre]["place"]
    assert vignettes(lu, CA, COMMANDES) == vignettes(reference, CA, COMMANDES)


@pytest.mark.parametrize("cas", ["retiree", "renommee", "d-un-autre-type"])
def test_une_colonne_qui_change_ne_touche_que_sa_vignette(p: Projet112, cas: str) -> None:
    # Bug attrapé : tout l'onglet en erreur, un message de DuckDB en anglais qui ne nomme rien, ou
    # rien à demander à l'agent.
    t = p.creer()
    avant = t.lire(["Lyon"])
    rang = VENTES.index("montant")
    if cas == "retiree":
        colonnes = [c for c in VENTES if c != "montant"]
        lignes = [[c for i, c in enumerate(li) if i != rang] for li in LIGNES]
    elif cas == "renommee":
        colonnes = ["recette" if c == "montant" else c for c in VENTES]
        lignes = [list(li) for li in LIGNES]
    else:
        colonnes = list(VENTES)
        lignes = [["beaucoup" if i == rang else c for i, c in enumerate(li)] for li in LIGNES]

    p.deposer("ventes", colonnes, lignes)

    lu = t.lire(["Lyon"])
    verifier_erreur(vignettes(avant)[CA], vignettes(lu)[CA], "colonne", "montant")
    assert "montant" in vignettes(lu)[CA]["erreur"]["demande"]
    assert vignettes(lu, CA) == vignettes(avant, CA)
    assert lu["filtres"] == avant["filtres"]
    p.deposer("ventes", VENTES, LIGNES)
    assert t.lire(["Lyon"])["vignettes"] == avant["vignettes"]


@pytest.mark.parametrize(("cas", "code"), [("supprimee", "source"), ("archivee", "archivee")])
def test_une_source_absente_est_nommee_et_sa_vignette_revient_avec_elle(
    p: Projet112, cas: str, code: str
) -> None:
    # Bug attrapé : la vignette retirée de la définition, une source archivée lue quand même, ou un
    # tableau qui ne s'ouvre plus.
    t = p.creer()
    avant = t.lire()

    if cas == "supprimee":
        projets.supprimer_source(p.racine, p.id, "stocks")
    else:
        projets.definir_etat_source(p.racine, p.id, "stocks", archive=True)

    lu = t.lire()
    verifier_erreur(vignettes(avant)[STOCK], vignettes(lu)[STOCK], code, "stocks")
    assert vignettes(lu, STOCK) == vignettes(avant, STOCK)
    if cas == "supprimee":
        p.deposer("stocks", ("entrepot", "stock"), STOCKS)
    else:
        projets.definir_etat_source(p.racine, p.id, "stocks", archive=False)
    assert t.lire()["vignettes"] == avant["vignettes"]


@pytest.mark.parametrize("cas", ["disparue", "sensible"])
def test_un_filtre_dont_la_colonne_ne_sert_plus_est_desactive_et_dit_pourquoi(
    p: Projet112, cas: str
) -> None:
    # Bug attrapé : toutes les vignettes en erreur pour un filtre, Lyon encore appliqué sans être dit,
    # ou la liste des valeurs d'une colonne sensible, et le choix envoyé, rendus à l'écran.
    t = p.creer()
    sans_ville = t.lire(periode="3_mois")

    if cas == "disparue":
        p.deposer("ventes", ["commune" if c == "ville" else c for c in VENTES], LIGNES)
    else:
        p.marquer("ville")

    lu = t.lire(["Lyon"], "3_mois")
    ville, periode = filtre(lu, "Ville"), filtre(lu, "Période")
    assert (ville["actif"], ville["options"]) == (False, [])
    assert "ville" in ville["raison"].lower()
    assert periode == filtre(sans_ville, "Période")
    assert vignettes(lu, CA) == vignettes(sans_ville, CA)
    if cas == "sensible":
        chiffres = [[MASQUE, ca] for _, ca in vignettes(sans_ville)[CA]["lignes"]]
        assert vignettes(lu)[CA]["lignes"] == chiffres
        assert fuites(lu, list(VENDEURS)) == []


def test_une_colonne_devenue_sensible_masque_ses_valeurs_et_elles_seules(p: Projet112) -> None:
    # Bug attrapé : le contrat lu à la création et plus jamais ensuite ; ou un nom laissé sur l'axe
    # du graphique.
    titre = "CA par vendeur"
    t = p.creer(demande({**STANDARD, "par-vendeur": titre}))
    avant = t.lire()
    assert set(fuites(vignettes(avant)[titre]["graphique"], list(VENDEURS.values())))

    p.marquer("vendeur")

    lu = t.lire()
    masquee = vignettes(lu)[titre]
    assert (masquee["etat"], masquee["graphique"]["composition"]) == ("pret", "tableau")
    assert masquee["lignes"] == [[MASQUE, ca] for _, ca in vignettes(avant)[titre]["lignes"]]
    assert fuites(lu, list(VENDEURS.values())) == []
    assert vignettes(lu, titre, CONTACTS) == vignettes(avant, titre, CONTACTS)


def test_plus_de_deux_cents_lignes_se_dit_au_lieu_d_etre_coupe(p: Projet112) -> None:
    # Bug attrapé : les 200 premières lignes montrées comme si c'était tout, ou la borne décalée.
    t = p.creer()
    avant = t.lire()

    def entrepots(nombre: int) -> dict[str, Any]:
        lignes = [(f"Entrepôt {n:03}", 5000 + n) for n in range(nombre)]
        p.deposer("stocks", ("entrepot", "stock"), lignes)
        return t.lire()

    plein = vignettes(entrepots(200))[STOCK]
    assert (plein["etat"], len(plein["lignes"])) == ("pret", 200)
    lu = entrepots(201)
    verifier_erreur(vignettes(avant)[STOCK], vignettes(lu)[STOCK], "trop_de_lignes", "200")
    assert vignettes(lu, STOCK) == vignettes(avant, STOCK)


def test_un_calcul_trop_long_est_arrete_sans_retenir_les_autres(
    p: Projet112, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : une requête devenue lourde bloque la lecture entière, ou l'interruption ferme la
    # connexion que les vignettes suivantes partagent.
    monkeypatch.setattr(config, "DELAI_REQUETE_S", 1)
    croisements = "Croisements"
    t = p.creer(demande({"par-ville": CA, "capteurs": croisements, "stock": STOCK}))
    avant = t.lire()
    assert vignettes(avant)[croisements]["etat"] == "pret"

    p.deposer("capteurs", ("releve",), [(n,) for n in range(1, 4001)])

    debut = time.monotonic()
    lu = t.lire()
    # Large : le délai est d'une seconde, celui par défaut de dix, et la machine peut être chargée.
    assert time.monotonic() - debut < 8
    verifier_erreur(vignettes(avant)[croisements], vignettes(lu)[croisements], "delai", "")
    assert vignettes(lu, croisements) == vignettes(avant, croisements)


@pytest.mark.parametrize("severite", ["bloquant", "avertissement"])
def test_un_controle_bloquant_en_echec_donne_un_bandeau_et_garde_les_vignettes(
    p: Projet112, severite: str
) -> None:
    # Bug attrapé : les chiffres d'un dépôt refusé par ses contrôles affichés sans un mot, ou les
    # vignettes retirées ; un simple avertissement n'est pas un bandeau.
    t = p.creer()
    avant = t.lire()
    assert avant["alertes"] == []
    contrat = contrats.lire_contrat(p.racine, p.id, "ventes")
    contrat["tests"] = [{"type": "lignes_min", "severite": severite, "minimum": 1000}]
    contrats.definir_contrat(p.racine, p.id, "ventes", contrat)

    p.deposer("ventes", VENTES, LIGNES)

    lu = t.lire()
    if severite == "bloquant":
        (alerte,) = lu["alertes"]
        assert (alerte["code"], "ventes" in alerte["texte"]) == ("qualite", True)
    else:
        assert lu["alertes"] == []
    assert lu["vignettes"] == avant["vignettes"]


# --- Une source change pendant la lecture --------------------------------------------------------


class Connexion:
    """Une vraie connexion DuckDB, qui passe chaque instruction exécutée à `noter`."""

    def __init__(self, con: Any, noter: Callable[[str], None]) -> None:
        self._con = con
        self._noter = noter

    def __enter__(self) -> "Connexion":
        return self

    def __exit__(self, *_: object) -> None:
        self._con.close()

    def cursor(self) -> "Connexion":
        return Connexion(self._con.cursor(), self._noter)

    def __getattr__(self, nom: str) -> Any:
        attribut = getattr(self._con, nom)
        if nom not in {"execute", "executemany", "sql", "query"}:
            return attribut

        def appeler(instruction: Any, *args: Any, **options: Any) -> Any:
            rendu = attribut(instruction, *args, **options)
            self._noter(str(getattr(instruction, "query", instruction)))
            return rendu

        return appeler


@pytest.mark.parametrize(
    ("moment", "repere"),
    [("au-chargement", "read_csv"), ("au-calcul", "sum(montant)")],
    ids=["au-chargement", "au-calcul"],
)
def test_une_source_redeposee_pendant_la_lecture_ne_donne_jamais_un_melange(
    p: Projet112,
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
    repere: str,
) -> None:
    # Bug attrapé : le contrat lu avant le dépôt, les données après : les noms que le nouveau contrat
    # masque sortent en clair. La route rend 409, et la file refait la lecture.
    t = p.creer(demande({"par-vendeur": "CA par vendeur", "stock": STOCK}))
    demandee = p.demande("lire_tableau_de_bord", t.id, filtres={t.filtres[0]: {"valeurs": []}})
    futur = Projet112(tmp_path / "futur", id_projet=p.id)
    shutil.copytree(p.racine, futur.racine)
    futur.marquer("vendeur")
    futur.deposer("ventes", VENTES, ventes(dernier=7))
    remplacements: list[str] = []

    def remplacer(sql: str) -> None:
        if repere in sql and not remplacements:
            remplacements.append(sql)
            for fichier in (futur.dossier / "sources").iterdir():
                shutil.copy(fichier, p.dossier / "sources" / fichier.name)

    # Sans changement, la même lecture passe : le 409 ne vient pas d'autre chose.
    assert client.post(LECTURE, json=demandee, headers=ORIGINE).status_code == 200
    ouvrir = duckdb.connect
    monkeypatch.setattr(duckdb, "connect", lambda *a, **o: Connexion(ouvrir(*a, **o), remplacer))

    reponse = client.post(LECTURE, json=demandee, headers=ORIGINE)

    assert len(remplacements) == 1, moment
    assert reponse.status_code == 409
    assert fuites(reponse.text, list(VENDEURS.values())) == []
    relue = p.file(demandee)["resultat"]["tableau_de_bord"]
    assert relue == t.lire([])
    sommes = sorted((ca for _, ca in par_ville(ventes(dernier=7))), key=int, reverse=True)
    assert vignettes(relue)["CA par vendeur"]["lignes"] == [[MASQUE, ca] for ca in sommes]


# --- Rien de sensible ne sort --------------------------------------------------------------------


def test_un_filtre_qui_reduit_un_groupe_a_une_ligne_ne_montre_pas_sa_valeur(p: Projet112) -> None:
    # Bug attrapé : une somme est permise sur une colonne sensible ; filtrée sur un mois, celle de
    # chaque ville est la prime d'une seule personne.
    t = p.creer(demande({"primes": "Primes par ville"}))
    seules = [str(prime) for jour, *_, prime in LIGNES if jour == "2025-06-15"]
    ouvert = vignettes(t.lire(periode="dernier_mois"))["Primes par ville"]
    assert sorted(ligne[1] for ligne in ouvert["lignes"]) == sorted(seules)
    sommes = vignettes(t.lire())["Primes par ville"]["lignes"]

    p.marquer("prime")

    lu = t.lire(periode="dernier_mois")
    filtree = vignettes(lu)["Primes par ville"]
    assert (filtree["etat"], [ligne[1] for ligne in filtree["lignes"]]) == ("pret", [MASQUE] * 3)
    assert fuites(lu, seules) == []
    # Sans filtre, le total de plusieurs personnes se lit toujours.
    assert vignettes(t.lire())["Primes par ville"]["lignes"] == sommes


def test_une_valeur_ecartee_par_le_filtre_reste_masquee_dans_une_autre_table(p: Projet112) -> None:
    # Bug attrapé (essayé le 2026-12-26) : les valeurs sensibles cherchées dans les tables déjà
    # filtrées ; Nordqx, qui ne vend qu'à Nice, ressort en clair dans `visites` quand on choisit Lyon.
    t = p.creer()
    assert "Nordqx" in [ligne[0] for ligne in vignettes(t.lire(["Lyon"]))[CONTACTS]["lignes"]]

    p.marquer("vendeur")

    lu = t.lire(["Lyon"])
    contacts = vignettes(lu)[CONTACTS]
    assert (contacts["etat"], contacts["lignes"]) == (
        "pret",
        [[MASQUE, str(n)] for _, n in VISITES],
    )
    assert fuites(lu, list(VENDEURS.values())) == []
    assert vignettes(lu)[CA]["lignes"] == par_ville([li for li in LIGNES if li[1] == "Lyon"])


CITANTE = demande(
    {"sans-nord": "CA sans Nordqx"},
    titre="Ventes hors Nordqx",
    onglet="Réseau sans Nordqx",
    filtres=[{**VILLE, "libelle": "Ville, sans Nordqx"}, PERIODE],
)


def lectures(p: Projet112, t: Tableau) -> dict[str, Any]:
    """Tout ce que l'écran et la queue du tour lisent d'un tableau."""
    ouvert = p.file({"action": "ouvrir", "projet": p.id})
    assert ouvert["ok"] is True
    return {
        "lire": t.lire(),
        "ancienne": t.lire(version=1),
        "lister": p.moteur.lister(p.racine, p.id),
        "ouvrir": ouvert["resultat"]["tableaux_de_bord"],
        "versions": p.moteur.versions(p.racine, p.id, t.id),
        "structure": p.moteur.structure(p.racine, p.id, t.id),
    }


@pytest.mark.parametrize("change", [False, True], ids=["source-inchangee", "source-redeposee"])
def test_aucun_texte_ne_cite_une_valeur_devenue_sensible(p: Projet112, change: bool) -> None:
    # Bug attrapé : les cellules masquées, mais le nom encore dans un titre, un libellé, la
    # description, le SQL de « Voir le calcul » ou l'id ; ou de retour quand il quitte la source.
    t = p.creer(CITANTE)
    p.composer(CITANTE, tableau=t.id)
    assert [nom for nom, lu in lectures(p, t).items() if not fuites(lu, ["Nordqx"])] == []

    p.marquer("vendeur")
    if change:
        p.deposer("ventes", VENTES, [li for li in LIGNES if li[2] != "Nordqx"])

    lues = lectures(p, t)
    assert [nom for nom, lu in lues.items() if fuites(lu, ["Nordqx"])] == []
    (v,) = lues["lire"]["vignettes"]
    assert (v["etat"], v["titre"]) == ("pret", f"CA sans {MASQUE}")
    assert v["description"] == f"CA par ville, sans {MASQUE}"
    assert v["sql"] == SANS_NORD.replace("Nordqx", MASQUE)
    assert lues["lire"]["titre"] == lues["lister"][0]["titre"] == f"Ventes hors {MASQUE}"
    assert f"CA sans {MASQUE}" in lues["structure"]


def test_un_titre_donne_en_renommant_est_masque_aussi(p: Projet112) -> None:
    # Bug attrapé : le titre de la barre, rangé ailleurs que la définition, échappe au masquage.
    t = p.creer(demande({"sans-nord": "CA par ville"}))
    p.moteur.definir_etat(p.racine, p.id, t.id, titre="Suivi de Nordqx")
    assert t.lire()["titre"] == "Suivi de Nordqx"

    p.marquer("vendeur")

    fiche = p.moteur.lister(p.racine, p.id)[0]
    assert (t.lire()["titre"], fiche["titre"]) == (f"Suivi de {MASQUE}",) * 2


def test_une_vignette_en_erreur_ne_cite_pas_la_valeur_sensible_de_sa_requete(p: Projet112) -> None:
    # Bug attrapé : l'erreur de DuckDB recopie la ligne de la requête, constante comprise, dans le
    # message ou dans la demande préparée pour l'agent.
    t = p.creer(demande({"sans-nord": "CA par ville", "stock": STOCK}))
    p.marquer("vendeur")
    assert vignettes(t.lire())["CA par ville"]["etat"] == "pret"

    p.deposer("ventes", ["recette" if c == "montant" else c for c in VENTES], LIGNES)

    lu = t.lire()
    erreur = vignettes(lu)["CA par ville"]["erreur"]
    assert (erreur["code"], "montant" in erreur["texte"]) == ("colonne", True)
    assert fuites(lu, list(VENDEURS.values())) == []


def test_une_requete_que_le_masquage_ne_sait_pas_recrire_n_est_pas_affichee(p: Projet112) -> None:
    # Bug attrapé : la constante de `DATE '…'`, dont l'arbre ne dit pas la place, reste en clair ; ou
    # la vignette entière disparaît avec son SQL.
    t = p.creer(demande({"depuis-fevrier": "Ventes récentes"}, filtres=[VILLE]))
    (avant,) = t.lire()["vignettes"]
    assert avant["sql"] == ANALYSES["depuis-fevrier"][0]

    p.marquer("jour")

    (apres,) = t.lire()["vignettes"]
    assert (apres["etat"], apres["sql"], apres["lignes"]) == ("pret", None, avant["lignes"])


# --- Une définition abîmée -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "contenu",
    ["{", "[]", "{}", '{"titre": "Ventes", "onglets": "tous", "filtres": 3}'],
    ids=["coupee", "liste", "vide", "types"],
)
def test_une_definition_abimee_donne_une_erreur_lisible_et_laisse_les_autres_s_ouvrir(
    p: Projet112, client: TestClient, contenu: str
) -> None:
    # Bug attrapé : `KeyError` ou `JSONDecodeError` rendus tels quels, un 409 sans fin entre la route
    # et la file, ou tout le projet qui ne s'ouvre plus pour un fichier.
    abime, sain = p.creer(), p.creer(demande({"stock": STOCK}, titre="Stock"))
    avant = sain.lire()
    p.definition(abime.id).write_text(contenu, "utf-8")

    with pytest.raises(projets.ErreurProjet):
        abime.lire()
    demandee = p.demande("lire_tableau_de_bord", abime.id)
    sortie = p.file(demandee)
    assert sortie["ok"] is False
    assert sortie["erreur"] != ERREUR_GENERIQUE
    assert str(p.racine) not in sortie["erreur"]
    assert client.post(LECTURE, json=demandee, headers=ORIGINE).json() == sortie

    assert sain.lire() == avant
    ouvert = p.file({"action": "ouvrir", "projet": p.id})
    assert ouvert["ok"] is True
    assert sain.id in [f["tableau"] for f in ouvert["resultat"]["tableaux_de_bord"]]


def test_une_version_abimee_laisse_retablir_la_precedente(p: Projet112) -> None:
    # Bug attrapé : rétablir lit d'abord la version courante, et le tableau reste perdu.
    t = p.creer()
    avant = t.lire()
    p.composer(demande({"stock": STOCK}), tableau=t.id)
    p.definition(t.id, 2).write_text("{", "utf-8")
    assert t.lire(version=1) == avant

    p.moteur.retablir(p.racine, p.id, t.id, 1)

    assert t.lire()["vignettes"] == avant["vignettes"]
