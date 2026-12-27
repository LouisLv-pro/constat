"""Spec 110 : une version publiée, ou une ancienne analyse, ne montre jamais en clair les valeurs d'une
colonne sensible dont la source a changé depuis.

Par l'interface publique (`supports`, `edition`, graphe `projet`, assistant `relire`, outil
`composer_support`), sur un projet construit dans un dossier temporaire. Ni réseau ni clé.
"""

import copy
import csv
import io
import json
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, contrats, edition, projets, requetes, supports
from constat.assistant import build_assistant
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

MASQUE = requetes.MASQUE
VENTES = ("mois", "zone", "montant", "prime")
MOIS = ("2026-01", "2026-02", "2026-03")
AVANT = ("Estqx", "Nordqx", "Sudqx")
# Le fichier suivant : Est est toujours là, Nord et Sud ont quitté la source.
APRES = ("Estqx", "Autreaa", "Autrebb")
PARTIES = ["Nordqx", "Sudqx"]
PRIMES_PARTIES = ["4203", "4404"]


def lignes(zones: Sequence[str], decalage: int = 0) -> list[tuple[Any, ...]]:
    return [
        (mois, zone, 10_000 * (rang + 2) + 700 * m + decalage, 4001 + 201 * rang + m + decalage)
        for m, mois in enumerate(MOIS)
        for rang, zone in enumerate(zones)
    ]


PAR_ZONE = "SELECT zone, sum(montant) AS montant FROM ventes GROUP BY 1 ORDER BY 2 DESC"
ANALYSES = {
    "par-zone": (PAR_ZONE, "Montant par zone, dont Nordqx"),
    "hors-sud": (
        "SELECT mois, sum(montant) AS montant FROM ventes WHERE zone <> 'Sudqx' GROUP BY 1 "
        "ORDER BY 1",
        "Montant par mois hors Sudqx",
    ),
    "zones-actives": (
        "SELECT mois, count(DISTINCT zone) AS zones FROM ventes GROUP BY 1 ORDER BY 1",
        "Nombre de zones par mois",
    ),
}


def diapositive(analyse: str, titre: str, **champs: Any) -> dict[str, Any]:
    return {"titre": titre, "analyse": analyse, "polarite": "NEUTRAL_CATEGORICAL", **champs}


def demande(*diapositives: dict[str, Any], conclusion: str = "Suivre les zones") -> dict[str, Any]:
    return {
        "titre": "Ventes par zone",
        "sections": [{"titre": "Résultats", "diapositives": list(diapositives)}],
        "conclusion": [conclusion],
    }


SANS_NOM = demande(
    diapositive("par-zone", "Les zones ne se valent pas"),
    diapositive("hors-sud", "Les ventes suivent leur cours"),
    diapositive("zones-actives", "Le réseau garde sa taille"),
)
AVEC_NOMS = demande(
    diapositive(
        "par-zone", "Nordqx compte dans le réseau", commentaire="Nordqx et Sudqx à suivre."
    ),
    diapositive("hors-sud", "Les ventes hors Sudqx suivent leur cours"),
    diapositive("zones-actives", "Le réseau garde sa taille"),
    conclusion="Relancer Nordqx",
)


class Projet110:
    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]
        self.support = ""

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(
        self, colonnes: Sequence[str], donnees: Sequence[Sequence[Any]], table: str = "ventes"
    ) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(colonnes)
        ecrivain.writerows(donnees)
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", f.getvalue().encode("utf-8"))

    def marquer(self, *noms: str, table: str = "ventes") -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, table)
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, table, contrat)

    def interroger(self, id_analyse: str, sql: str, description: str = "Résultat") -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def publier(self, voulue: dict[str, Any]) -> None:
        resultat = supports.composer(self.racine, self.id, copy.deepcopy(voulue))
        assert resultat.ok and resultat.fiche, resultat.texte
        self.support = resultat.fiche["support"]

    def changer_la_source(self, geste: str = "redeposer") -> None:
        if geste == "redeposer":
            self.deposer(VENTES, lignes(APRES, decalage=13))
        elif geste == "renommer":
            self.deposer([{"zone": "secteur"}.get(c, c) for c in VENTES], lignes(APRES, 13))
        else:
            projets.supprimer_source(self.racine, self.id, "ventes")

    def projet(self, action: str, **arguments: Any) -> Any:
        """Ce que le graphe `projet` rend à l'interface."""
        sortie = build_graphe_projet(self.racine).invoke(
            {"action": action, "projet": self.id, **arguments}  # type: ignore[arg-type]
        )
        assert sortie["ok"] is True, sortie
        return json.loads(json.dumps(sortie["resultat"]))

    def version(self, numero: int = 1) -> Path:
        return self.dossier / "supports" / self.support / f"v{numero}"

    def lectures(self, numero: int = 1) -> dict[str, Any]:
        """Tout ce que l'interface lit d'une version, et le résultat de ses requêtes. Le SQL des
        preuves, montré tel quel, est hors de la spec."""
        cible = {"support": self.support, "version": numero}
        preuves = self.projet("lire_preuves", **cible)
        for a in preuves["analyses"]:
            a.pop("sql")
        fiche = json.loads((self.version(numero) / "fiche.json").read_text("utf-8"))
        listee = supports.fiches_lisibles(self.dossier, [fiche])[0]
        assert {"preuves", "provenance"} <= set(listee)  # une lecture en échec les retire
        return {
            "support": self.projet("lire_support", **cible),
            "preuves": preuves,
            "methode": supports.methode(self.racine, self.id, self.support, numero),
            "liste": listee,
            "resultats": {
                i: {k: v for k, v in self.resultat(i).items() if k != "sql"}
                for i in ANALYSES
                if (self.dossier / "analyses" / f"{i}.csv").is_file()
            },
        }

    def resultat(self, analyse: str) -> dict[str, Any]:
        return requetes.lire_analyse(self.racine, self.id, analyse)


def cites(lu: Any, valeurs: Sequence[str] = PARTIES) -> list[str]:
    texte = lu if isinstance(lu, str) else json.dumps(lu, ensure_ascii=False)
    return [v for v in valeurs if v in texte]


def cellules(p: Projet110, analyse: str, numero: int = 1) -> list[list[str]]:
    preuves = p.projet("lire_preuves", support=p.support, version=numero)
    return next(a["lignes"] for a in preuves["analyses"] if a["id"] == analyse)


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> Projet110:
    p = Projet110(tmp_path_factory.mktemp("base110") / "donnees")
    p.deposer(VENTES, lignes(AVANT))
    for id_analyse, (sql, description) in ANALYSES.items():
        p.interroger(id_analyse, sql, description)
    return p


@pytest.fixture
def p(base_figee: Projet110, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Projet110:
    racine = tmp_path / "donnees"
    shutil.copytree(base_figee.racine, racine)
    monkeypatch.setattr(config, "DATA_DIR", racine)
    return Projet110(racine, id_projet=base_figee.id)


# --- Lire -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("geste", ["redeposer", "renommer", "supprimer"])
@pytest.mark.parametrize("quand", ["des-le-depart", "ensuite"])
def test_une_version_ne_montre_pas_les_valeurs_sensibles_qui_ont_quitte_la_source(
    p: Projet110, quand: str, geste: str
) -> None:
    # Bug attrapé : le masquage cherche les valeurs dans la source d'aujourd'hui. Celles des données
    # figées de la version, qui n'y sont plus, sortent en clair, même si la colonne était déjà
    # sensible à la publication.
    if quand == "des-le-depart":
        p.marquer("zone")
    p.publier(SANS_NOM)
    p.marquer("zone")
    avant = p.lectures()
    assert cites(avant) == []

    p.changer_la_source(geste)

    apres = p.lectures()
    assert cites(apres) == []
    assert [ligne[0] for ligne in cellules(p, "par-zone")] == [MASQUE] * 3
    # Seule la colonne sensible est masquée : montants, mois et comptes se lisent encore.
    assert (
        apres["support"]["support"]["diapositives"] == avant["support"]["support"]["diapositives"]
    )
    assert apres["resultats"] == avant["resultats"]


def test_les_textes_d_une_version_ne_citent_pas_une_valeur_devenue_sensible(p: Projet110) -> None:
    # Bug attrapé : les tableaux sont masqués, mais un titre, un commentaire, la conclusion, une
    # description ou la constante d'un filtre cite encore la valeur.
    p.publier(AVEC_NOMS)
    assert cites(p.lectures()["support"]) == PARTIES
    p.marquer("zone")
    avant = p.lectures()
    p.changer_la_source()

    apres = p.lectures()
    assert cites(avant["support"]) == cites(apres) == []
    titres = [d.get("titre") for d in apres["support"]["support"]["diapositives"]]
    assert f"{MASQUE} compte dans le réseau" in titres
    assert "Le réseau garde sa taille" in titres


def test_une_version_dont_la_source_ne_change_pas_se_lit_comme_avant(p: Projet110) -> None:
    # Bug attrapé : la protection s'applique sans raison, et masque un montant ou un texte lisible.
    p.publier(AVEC_NOMS)
    avant = p.lectures()
    p.changer_la_source()  # aucune colonne sensible
    apres = p.lectures()
    assert apres["support"] == avant["support"]
    assert apres["resultats"] == avant["resultats"]
    assert cites(apres["support"]) == PARTIES


def test_une_colonne_renommee_puis_marquee_masque_la_version_qui_la_citait(p: Projet110) -> None:
    # Bug attrapé : la requête cite l'ancien nom, que le contrat ne connaît plus.
    p.publier(SANS_NOM)
    p.changer_la_source("renommer")
    p.marquer("secteur")
    assert cites(p.lectures()) == []


def test_une_colonne_qui_reprend_son_nom_sensible_masque_la_version_sous_l_autre_nom(
    p: Projet110,
) -> None:
    # Bug attrapé : publiée pendant que `zone` s'appelait `secteur`, la version cite une colonne que
    # le contrat n'a jamais dite sensible.
    p.marquer("zone")
    p.deposer(["mois", "secteur", "montant", "prime"], lignes(AVANT))
    p.interroger("par-zone", PAR_ZONE.replace("zone", "secteur"), "Montant par secteur")
    p.publier(demande(diapositive("par-zone", "Les secteurs varient")))
    assert cites(p.lectures()["support"]) == PARTIES

    p.deposer(VENTES, lignes(APRES, 21))
    p.marquer("zone")
    lues = p.lectures()
    assert cites([lues["support"], lues["preuves"], lues["liste"], lues["methode"]]) == []
    assert cites(p.resultat("par-zone")["lignes"]) == []


# --- Suivre la requête ----------------------------------------------------------------------------

SUIVIES = {
    "alias": "SELECT zone AS z, sum(montant) AS montant FROM ventes GROUP BY 1 ORDER BY 2",
    "avec-with": "WITH t AS (SELECT zone AS z, montant FROM ventes) SELECT z AS nom, "
    "count(*) AS n FROM t GROUP BY 1 ORDER BY 1",
    "etoile": "SELECT * FROM ventes ORDER BY mois, montant LIMIT 5",
    "sous-requete": "SELECT nom, count(*) AS n FROM (SELECT zone AS nom FROM ventes) GROUP BY 1 "
    "ORDER BY 1",
    "alias-renomme": "WITH t(z) AS (SELECT zone FROM ventes) SELECT z, count(*) AS n FROM t "
    "GROUP BY 1 ORDER BY 1",
    "etoile-et-jointure": "SELECT * FROM (SELECT a.zone, b.* FROM ventes a JOIN ventes b "
    "ON a.mois = b.mois AND a.zone = b.zone) ORDER BY 2, 1",
    "alias-croises": "SELECT mois AS zone, zone AS mois FROM ventes ORDER BY 2 DESC",
    "en-double": 'SELECT "zone_1" FROM (SELECT zone, zone FROM ventes) ORDER BY 1',
}


@pytest.mark.parametrize("renommee", [False, True], ids=["marquee", "renommee-puis-marquee"])
@pytest.mark.parametrize("sql", SUIVIES.values(), ids=SUIVIES)
def test_la_valeur_est_masquee_quel_que_soit_le_nom_que_la_requete_lui_donne(
    p: Projet110, sql: str, renommee: bool
) -> None:
    # Bug attrapé : l'alias, la colonne d'un `WITH` ou d'un `*` n'est pas reconnue comme sensible ;
    # ou, renommée dans le fichier avant d'être marquée, elle n'est plus reconnue sous son nom.
    p.interroger("suivie", sql)
    assert cites(p.resultat("suivie")["lignes"]) != []
    if renommee:
        p.changer_la_source("renommer")
        p.marquer("secteur")
    else:
        p.marquer("zone")
        p.changer_la_source()

    assert cites(p.resultat("suivie")["lignes"]) == []


@pytest.mark.parametrize(
    "lien",
    [
        "JOIN reseau r ON v.zone = r.nom",
        "JOIN reseau r ON lower(r.nom) = lower(v.zone)",
        "WHERE zone IN (SELECT nom FROM reseau)",
    ],
    ids=["jointure", "jointure-sans-casse", "dans"],
)
def test_la_colonne_qu_une_egalite_relie_a_une_colonne_sensible_est_masquee_aussi(
    p: Projet110, lien: str
) -> None:
    # Bug attrapé : la requête montre l'autre côté de l'égalité, qui n'est pas marqué. Le masquage
    # par valeur le couvrait ; plus rien après le redépôt.
    p.deposer(("nom", "region"), [(zone, "Ouest") for zone in AVANT], "reseau")
    p.marquer("nom", table="reseau")
    p.interroger("reliee", f"SELECT v.zone, count(*) AS n FROM ventes v {lien} GROUP BY 1")
    avant = p.resultat("reliee")
    assert cites(avant["lignes"]) == []
    p.deposer(("nom", "region"), [(zone, "Ouest") for zone in APRES], "reseau")

    assert p.resultat("reliee") == avant


@pytest.mark.parametrize(
    ("sql", "description"),
    [
        ("SELECT count(*) AS n FROM ventes WHERE lower(zone) = 'nordqx'", "Nordqx seule"),
        ("SELECT count(*) AS n FROM ventes WHERE zone ILIKE '%NORDQX%'", "Nordqx seule"),
        ("SELECT count(*) AS n FROM ventes WHERE prime = 4203", "Prime de 4203"),
    ],
    ids=["casse", "motif", "nombre"],
)
def test_la_constante_comparee_a_une_colonne_sensible_ne_se_lit_dans_aucun_texte(
    p: Projet110, sql: str, description: str
) -> None:
    # Bug attrapé : la description ou le filtre cite la valeur, que la requête écrit autrement.
    p.interroger("filtree", sql, description)
    p.marquer("zone", "prime")
    avant = p.resultat("filtree")
    assert avant["description"] == description.replace("Nordqx", MASQUE).replace("4203", MASQUE)
    p.changer_la_source()

    apres = p.resultat("filtree")
    assert (apres["description"], apres["choix"]) == (avant["description"], avant["choix"])


def test_une_ancienne_valeur_qui_en_contient_une_actuelle_part_en_entier(p: Projet110) -> None:
    # Bug attrapé : « Nord », encore dans la source, est retiré le premier ; « ••• Estqx » reste.
    p.deposer(VENTES, lignes(("Nord", "Nord Estqx", "Sudqx")))
    p.interroger("par-zone", PAR_ZONE, "Nord Estqx quitte le réseau")
    p.marquer("zone")
    p.deposer(VENTES, lignes(("Nord", "Autreaa", "Autrebb"), 13))

    assert p.resultat("par-zone")["description"] == f"{MASQUE} quitte le réseau"
    # De même pour une constante, plus longue que la valeur encore là.
    sql = "SELECT count(*) AS n FROM ventes WHERE lower(zone) = 'nord ouestqx'"
    p.interroger("filtree", sql, "Nord Ouestqx à part")
    p.deposer(VENTES, lignes(("Nord", "Autrecc"), 17))
    assert p.resultat("filtree")["description"] == f"{MASQUE} à part"


def test_un_contrat_abime_ou_une_colonne_renommee_par_la_table_ne_laisse_rien_passer(
    p: Projet110,
) -> None:
    # Bug attrapé : dans le doute, les cellules sont masquées, mais un texte cite encore la constante
    # du filtre, ou une cellule que `FROM ventes t(m, z, …)` renomme sans qu'aucun alias le dise.
    p.interroger(
        "filtree", "SELECT count(*) AS n FROM ventes WHERE lower(zone) = 'nordqx'", "Nordqx seule"
    )
    sql = "SELECT z, max(q) AS q FROM ventes AS t(m, z, s, q) GROUP BY 1 ORDER BY 1"
    p.interroger("renommee", sql, "Primes, dont Nordqx")
    p.marquer("zone", "prime")
    p.changer_la_source()
    assert cites(p.resultat("renommee")["description"]) == []

    (p.dossier / "sources" / "ventes.contrat.json").write_text("{", "utf-8")
    assert cites([p.resultat(i)["description"] for i in ("filtree", "renommee")]) == []


def test_une_analyse_qui_ne_dit_pas_ses_sources_compte_comme_changee(p: Projet110) -> None:
    # Bug attrapé : une analyse d'avant les empreintes entre dans un support, qui note la source du
    # jour ; ses anciennes valeurs passent pour actuelles.
    fichier = p.dossier / "analyses" / "par-zone.json"
    meta = json.loads(fichier.read_text("utf-8"))
    del meta["sources"]
    fichier.write_text(json.dumps(meta), "utf-8")
    p.marquer("zone")
    p.changer_la_source()
    p.publier(demande(diapositive("par-zone", "Les zones ne se valent pas")))

    lues = p.lectures()
    assert cites([lues["support"], lues["preuves"], lues["liste"], lues["methode"]]) == []
    # Ni par l'édition d'une version qui lit déjà la même source, à jour.
    p.interroger("zones-actives", *ANALYSES["zones-actives"])
    p.publier({**demande(diapositive("zones-actives", "Le réseau tient")), "titre": "Réseau"})
    apercu = edition.apercu(p.racine, p.id, p.support, 1, [])
    assert [a["id"] for a in apercu["possibles"]["analyses"]] == ["zones-actives"]
    ajout = {"type": "ajouter", "analyse": "par-zone", "vers": "sections[0]"}
    with pytest.raises(projets.ErreurProjet, match="Recalcule-la"):
        edition.apercu(p.racine, p.id, p.support, 1, [ajout])


def test_la_methode_ne_reproduit_pas_la_comparaison_d_une_colonne_perdue(p: Projet110) -> None:
    # Bug attrapé : `prime` ne figure plus au contrat, sa comparaison à une constante sort en clair.
    p.interroger(
        "primes", "SELECT mois, count(*) AS n FROM ventes WHERE prime > 42 GROUP BY 1 ORDER BY 1"
    )
    p.publier(demande(diapositive("primes", "Les primes suivent leur cours")))
    assert "prime > 42" in p.lectures()["methode"]
    p.deposer(["mois", "zone", "montant", "bonus"], lignes(APRES, 13))
    p.marquer("bonus")

    assert "42" not in p.lectures()["methode"]


# --- Ne pas masquer trop --------------------------------------------------------------------------


@pytest.mark.parametrize("retiree", [False, True], ids=["renommee", "retiree"])
def test_une_colonne_ordinaire_qui_change_de_nom_ne_passe_pas_pour_sensible(
    p: Projet110, retiree: bool
) -> None:
    # Bug attrapé : `zone` est sensible et toujours là ; `montant`, renommé, est pris pour elle, et
    # toutes les sommes de la version se masquent.
    p.marquer("zone")
    p.publier(SANS_NOM)
    avant = p.lectures()
    colonnes = ["mois", "zone", "montant_ht", "prime"]
    donnees = lignes(APRES, 13)
    if retiree:
        colonnes, donnees = ["mois", "zone", "prime"], [(m, z, q) for m, z, _, q in donnees]
    p.deposer(colonnes, donnees)

    assert p.lectures()["support"] == avant["support"]


def test_la_constante_d_une_autre_colonne_reste_dans_les_textes(p: Projet110) -> None:
    # Bug attrapé : le compte des zones ramasse toutes les constantes de son `FILTER`.
    p.interroger(
        "comptees",
        "SELECT count(DISTINCT zone) FILTER (WHERE mois = '2026-02') AS n FROM ventes",
        "Zones actives en 2026-02",
    )
    p.marquer("zone")
    p.changer_la_source()
    assert p.resultat("comptees")["description"] == "Zones actives en 2026-02"


@pytest.mark.parametrize(
    ("agregat", "lisible"), [("sum(prime)", False), ("avg(prime)", False), ("count(prime)", True)]
)
def test_un_agregat_d_une_colonne_sensible_se_masque_s_il_peut_valoir_une_seule_valeur(
    p: Projet110, agregat: str, lisible: bool
) -> None:
    # Bug attrapé : la somme d'une seule ligne est la valeur elle-même. Reconnue tant que la source
    # la contient, elle revient en clair au dépôt suivant. Un compte, lui, ne dit aucune valeur.
    sql = (
        f"SELECT zone, {agregat} AS prime FROM ventes WHERE mois = '2026-02' GROUP BY 1 ORDER BY 1"
    )
    p.interroger("primes", sql)
    p.marquer("prime")
    avant = p.resultat("primes")["lignes"]
    p.changer_la_source()

    lues = p.resultat("primes")["lignes"]
    assert cites(lues, PRIMES_PARTIES) == []
    assert (lues == avant) if lisible else (lues == [[MASQUE] * 2] * 3)


def test_une_analyse_que_le_code_ne_suit_pas_ne_masque_qu_elle(p: Projet110) -> None:
    # Bug attrapé : un doute sur une analyse rend tout le support illisible, ou la laisse en clair ;
    # ou ses mots ordinaires (ici les zones, qui ne sont pas sensibles) quittent les autres textes.
    p.interroger("primes", "SELECT zone, max(prime) AS prime FROM ventes GROUP BY 1 ORDER BY 1")
    p.publier(
        demande(
            diapositive("primes", "Les primes varient"),
            diapositive("zones-actives", "Nordqx et Sudqx restent ouverts"),
        )
    )
    p.marquer("prime")
    avant = cellules(p, "zones-actives")
    p.changer_la_source()

    assert cellules(p, "primes") == [[MASQUE] * 2] * 3
    assert cellules(p, "zones-actives") == avant
    lu = p.projet("lire_support", support=p.support, version=1)["support"]
    assert {"Les primes varient", "Nordqx et Sudqx restent ouverts"} <= {
        d.get("titre") for d in lu["diapositives"]
    }


# --- Récrire et envoyer ---------------------------------------------------------------------------


@pytest.mark.parametrize("geste", ["restaurer", "modifier"])
def test_une_nouvelle_version_tiree_d_une_ancienne_n_ecrit_aucune_ancienne_valeur(
    p: Projet110, geste: str
) -> None:
    # Bug attrapé : la fiche et le support de la nouvelle version (repères des preuves, mise en
    # avant) sont écrits avec les valeurs que la source ne connaît plus.
    p.publier(SANS_NOM)
    p.marquer("zone")
    p.changer_la_source()
    if geste == "restaurer":
        supports.restaurer(p.racine, p.id, p.support, 1)
    else:
        changement = {
            "type": "texte",
            "chemin": "sections[0].diapositives[2].titre",
            "texte": "Le réseau garde ses zones",
        }
        apercu = edition.apercu(p.racine, p.id, p.support, 1, [changement])
        assert cites(apercu["support"]) == []
        edition.publier(p.racine, p.id, p.support, 1, [changement])

    for fichier in ("fiche.json", "support.json"):
        assert cites((p.version(2) / fichier).read_text("utf-8")) == [], fichier
    assert cites(p.lectures(2)) == []


def test_l_edition_n_ajoute_pas_une_analyse_perimee(p: Projet110) -> None:
    # Bug attrapé : ses anciennes valeurs entrent en clair, et la nouvelle version note la source du
    # jour : plus rien ne dit qu'elle a changé. Sa description sort aussi dans la liste à ajouter.
    p.marquer("zone")
    p.changer_la_source()
    p.interroger("zones-actives", *ANALYSES["zones-actives"])
    p.publier(demande(diapositive("zones-actives", "Le réseau garde sa taille")))

    apercu = edition.apercu(p.racine, p.id, p.support, 1, [])
    assert [a["id"] for a in apercu["possibles"]["analyses"]] == ["zones-actives"]
    ajout = {"type": "ajouter", "analyse": "par-zone", "vers": "sections[0]"}
    with pytest.raises(projets.ErreurProjet, match="périmée"):
        edition.publier(p.racine, p.id, p.support, 1, [ajout])
    assert not p.version(2).exists()


def test_les_preuves_d_une_reponse_ne_citent_pas_une_ancienne_valeur(p: Projet110) -> None:
    # Bug attrapé : le repère d'un nombre de la conversation (« zone : Nordqx ») sort en clair.
    montant = p.resultat("par-zone")["lignes"][1][1]
    texte = f"La deuxième zone fait {montant}."
    assert cites(supports.preuves_du_fil(p.dossier, ["par-zone"], texte)) == ["Nordqx"]
    p.marquer("zone")
    p.changer_la_source()
    preuves = supports.preuves_du_fil(p.dossier, ["par-zone"], texte)
    assert preuves[0]["etat"] == "retrouve" and cites(preuves) == []


def test_la_relecture_n_envoie_aucune_ancienne_valeur_au_modele(
    p: Projet110, faux_modele: Callable[..., Any]
) -> None:
    # Bug attrapé : « Relire » joint au message les cellules et les textes de la version.
    p.publier(AVEC_NOMS)
    p.marquer("zone")
    p.changer_la_source()
    faux = faux_modele(AIMessage(content="Rien à signaler."))
    build_assistant(faux, racine=p.racine).invoke(
        {
            "assistant": "relire",
            "projet": p.id,
            "cible": {"support": p.support, "version": 1},
        }  # type: ignore[arg-type]
    )
    assert faux.appels >= 1
    recus = "\n".join(str(m.content) for messages in faux.recus for m in messages)
    assert "Le réseau garde sa taille" in recus
    assert cites(recus) == []


def test_le_compositeur_ne_montre_aucune_ancienne_valeur_au_modele(
    p: Projet110, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : l'aperçu d'une analyse périmée du fil, que le support ne cite pas, part au modèle.
    monkeypatch.setattr(config, "COMPOSITEUR", True)
    p.marquer("zone")
    p.changer_la_source()
    p.interroger("zones-actives", *ANALYSES["zones-actives"])  # recalculée, donc citable
    brouillon = demande(diapositive("zones-actives", "Le réseau garde sa taille"))
    appel = {"name": "composer_support", "args": brouillon, "id": "c1", "type": "tool_call"}
    rien = [AIMessage(content="Rien à proposer.") for _ in range(6)]
    faux = faux_modele(AIMessage(content="", tool_calls=[appel]), *rien)
    build_agent(faux, InMemorySaver(), racine=p.racine).invoke(
        {
            "messages": [HumanMessage(content="Fais une présentation.")],
            "projet": p.id,
            "analyses_du_fil": list(ANALYSES),
        },  # type: ignore[arg-type]
        {"configurable": {"thread_id": "fil-110"}},
    )
    textes = [str(m.content) for messages in faux.recus for m in messages]
    recus = [t for t in textes if t.startswith("Support à mettre en scène")]
    assert recus and "par-zone" in recus[0]
    assert cites(recus) == []
