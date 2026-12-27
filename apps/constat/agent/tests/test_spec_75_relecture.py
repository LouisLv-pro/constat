"""Spec 75, relecture : corrections des points bloquants, importants et mineurs.

Chaque test échoue sur le bug corrigé : verrou du masquage qui coupait les mesures, calculs
trop larges pour les nombres du chat, clé de jointure incomplète sur `colonne = constante`,
ratio arrondi ou casté invisible à `PETIT_EFFECTIF`, grain brut pris pour agrégé, modes ignorés
hors requêtes et sur les codes de sens/rédaction, cause non réduite au libellé, filtre de date
ignoré par `PERIODE_INCOMPLETE`, `MOYENNE_SANS_EFFECTIF` journalisé en ombre malgré son
remplacement.
"""

import csv
import importlib
import io
import json
import random
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from constat import config, contrats, projets, relations, requetes, sens, supports

LIGNE_MASQUE = "Valeurs masquées (colonne sensible). Agrège plutôt : count, sum, avg."
EFFECTIFS = {"PETIT_EFFECTIF", "MOYENNE_SANS_EFFECTIF", "EFFECTIF_ABSENT"}


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    flux = io.StringIO()
    ecrivain = csv.writer(flux, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return flux.getvalue().encode("utf-8")


class Projet:
    def __init__(self, racine: Path, nom: str = "Relecture 75") -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(
        self,
        table: str,
        entete: Sequence[str],
        lignes: Sequence[Sequence[Any]],
        *,
        cle: list[str] | None = None,
        roles: dict[str, str] | None = None,
        sensibles: Sequence[str] | None = None,
        unites: dict[str, str] | None = None,
    ) -> None:
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", csv_de(entete, lignes))
        if cle is not None or roles or sensibles is not None or unites:
            contrat = contrats.lire_contrat(self.racine, self.id, table)
            for colonne in contrat["colonnes"]:
                if roles and colonne["nom"] in roles:
                    colonne["role"] = roles[colonne["nom"]]
                if unites and colonne["nom"] in unites:
                    colonne["unite"] = unites[colonne["nom"]]
                if sensibles is not None:
                    colonne["sensible"] = colonne["nom"] in sensibles
            if cle is not None:
                contrat["cle"] = list(cle)
            contrats.definir_contrat(self.racine, self.id, table, contrat)

    def interroger(self, id_analyse: str, sql: str) -> Any:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, "Analyse")
        assert resultat.ok, resultat.texte
        return resultat

    def meta(self, id_analyse: str) -> dict[str, Any]:
        chemin = self.dossier / "analyses" / f"{id_analyse}.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def codes(self, id_analyse: str) -> list[str]:
        return [a["code"] for a in self.meta(id_analyse).get("avertissements", [])]

    def journal(self) -> list[dict[str, Any]]:
        chemin = self.dossier / "journal.jsonl"
        if not chemin.exists():
            return []
        return [
            json.loads(ligne)
            for ligne in chemin.read_text(encoding="utf-8").splitlines()
            if ligne.strip()
        ]

    def evenement(self, type_: str, id_analyse: str | None = None) -> dict[str, Any]:
        for e in reversed(self.journal()):
            if e["type"] != type_:
                continue
            if id_analyse is not None and e["details"].get("analyse") != id_analyse:
                continue
            return e["details"]
        raise AssertionError(f"événement {type_} absent")

    def composer(self, demande: dict[str, Any]) -> Any:
        return supports.composer(self.racine, self.id, demande)


@pytest.fixture(autouse=True)
def modes_actifs(monkeypatch: pytest.MonkeyPatch) -> None:
    registre = importlib.import_module("constat.avertissements")
    for code in registre.REGISTRE:
        monkeypatch.setattr(config, f"AVERT_{code}", "actif", raising=False)


def diapo(analyse: str, titre: str, commentaire: str | None = None) -> dict[str, Any]:
    return {
        "analyse": analyse,
        "titre": titre,
        "sous_titre": "CA en k€",
        "polarite": "HIGHER_IS_BETTER",
        "commentaire": commentaire or "",
    }


def demande(titre: str, *diapos: dict[str, Any]) -> dict[str, Any]:
    return {
        "titre": titre,
        "sections": [{"titre": "Résultats", "diapositives": list(diapos)}],
        "conclusion": ["Renforcer la prospection à Lyon."],
    }


# === 1. Le verrou du masquage ne coupe plus les mesures =========================================


def test_le_verrou_du_masquage_ne_coupe_ni_la_cle_de_jointure_ni_les_manquants(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer(
        "employes",
        ("id", "service", "salaire", "prime"),
        [(i, "A" if i < 4 else "B", 48000 + i, 10 + i) for i in range(1, 8)],
        sensibles=["salaire"],
    )
    p.deposer(
        "primes",
        ("id", "emp_id", "montant"),
        [(k, (k % 3) + 1, 5) for k in range(1, 10)],
    )
    relations.definir_relations(
        p.racine,
        p.id,
        [
            {
                "de": "primes.emp_id",
                "vers": "employes.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            }
        ],
    )
    p.deposer(
        "remises",
        ("id", "email", "ville", "montant"),
        [
            (i, f"u{i}@x.fr", ("Paris", "Nice")[i % 2], None if i in (1, 3, 5) else 5 + i)
            for i in range(1, 21)
        ],
        sensibles=["email"],
    )

    resultat = p.interroger(
        "joint",
        "SELECT e.service, sum(e.salaire) AS s FROM employes e JOIN primes p "
        "ON p.emp_id = e.id GROUP BY e.service",
    )
    assert LIGNE_MASQUE in resultat.texte  # précondition : le masquage verrouille l'aperçu
    assert "JOINTURE_DEMULTIPLIE" in p.codes("joint")
    assert "48001" not in resultat.texte and "48001" not in json.dumps(p.meta("joint"))

    resultat = p.interroger(
        "manquants",
        "SELECT email, sum(montant) * 2 AS s FROM remises GROUP BY email",
    )
    assert LIGNE_MASQUE in resultat.texte
    assert "MANQUANTS" in p.codes("manquants")
    meta = json.dumps(p.meta("manquants"))
    assert "u1@x.fr" not in resultat.texte and "u1@x.fr" not in meta


# === 2. Réconciliation des nombres du chat =====================================================


def test_un_pourcentage_ne_se_compare_qu_a_l_echelle_moins_deux(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer("r", ("ca", "commandes"), [(100, 5)])
    p.interroger("ratio", "SELECT ca, commandes FROM r")

    nombres = supports.preuves_du_fil(p.dossier, ["ratio"], "Le rapport vaut 20 %.", "")

    assert [(n["nombre"], n["etat"]) for n in nombres] == [("20 %", "absent")]


def test_les_colonnes_de_calendrier_ne_sont_jamais_operandes(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer("cal", ("mois", "ville", "ca"), [(1, "Paris", 10), (2, "Lyon", 20)])
    p.interroger("cal", "SELECT mois, ville, ca FROM cal")

    nombres = supports.preuves_du_fil(
        p.dossier, ["cal"], "Paris devance Lyon de 10 € ; l'écart atteint 1 €.", ""
    )

    par_nombre = {n["nombre"]: n for n in nombres}
    assert par_nombre["1"]["etat"] == "absent"
    assert par_nombre["10"]["etat"] == "retrouve"


def test_une_paire_de_meme_ligne_exige_la_meme_unite_connue_et_le_libelle(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer(
        "sources_unites",
        ("ville", "ca", "taux"),
        [("Paris", 100, 10), ("Lyon", 200, 20)],
        unites={"ca": "EUR", "taux": "%"},
    )
    p.interroger("unites", "SELECT ville, ca, taux FROM sources_unites")
    p.deposer(
        "memes_unites",
        ("ville", "ca", "prime"),
        [("Paris", 100, 10), ("Lyon", 200, 20)],
        unites={"ca": "EUR", "prime": "EUR"},
    )
    p.interroger("meme", "SELECT ville, ca, prime FROM memes_unites")
    p.deposer(
        "sans_unite",
        ("ville", "ca", "prime"),
        [("Paris", 100, 10), ("Lyon", 200, 20)],
    )
    p.interroger("sans-unite", "SELECT ville, ca, prime FROM sans_unite")

    phrase = "L'écart de Paris atteint 90 €."
    differentes = supports.preuves_du_fil(p.dossier, ["unites"], phrase, "")
    assert [(n["nombre"], n["etat"]) for n in differentes] == [("90", "absent")]
    inconnues = supports.preuves_du_fil(p.dossier, ["sans-unite"], phrase, "")
    assert [(n["nombre"], n["etat"]) for n in inconnues] == [("90", "absent")]
    memes = supports.preuves_du_fil(p.dossier, ["meme"], phrase, "")
    assert [(n["nombre"], n["etat"]) for n in memes] == [("90", "retrouve")]


def test_un_ecart_de_meme_ligne_reste_permis_au_dela_du_plafond(tmp_path):
    p = Projet(tmp_path / "donnees")
    six = [(f"v{i}", 100 * i, 10 * i) for i in range(1, 7)]
    sept = [(f"v{i}", 100 * i, 10 * i) for i in range(1, 8)]
    unites = {"ca": "EUR", "charge": "EUR"}
    p.deposer("six", ("ville", "ca", "charge"), six, unites=unites)
    p.interroger("six", "SELECT ville, ca, charge FROM six")
    p.deposer("sept", ("ville", "ca", "charge"), sept, unites=unites)
    p.interroger("sept", "SELECT ville, ca, charge FROM sept")

    for analyse in ("six", "sept"):
        nombres = supports.preuves_du_fil(p.dossier, [analyse], "L'écart de v1 atteint 90 €.", "")
        assert [(n["nombre"], n["etat"]) for n in nombres] == [("90", "retrouve")]


LIGNES_RECONC75 = [
    ("2024-01", 25380),
    ("2024-02", 21570),
    ("2024-03", 26650),
    ("2024-04", 22840),
    ("2024-05", 27920),
    ("2024-06", 24100),
    ("2024-07", 22840),
    ("2024-08", 17770),
    ("2024-09", 29190),
    ("2024-10", 25380),
    ("2024-11", 41120),
    ("2024-12", 38070),
]


def test_les_cinq_phrases_de_reconc75_sur_une_analyse_de_douze_lignes(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer("mensuel", ("mois", "ca_eur"), LIGNES_RECONC75)
    p.interroger("ca-mois-2024", "SELECT mois, ca_eur FROM mensuel ORDER BY mois")
    phrases = {
        "Le CA 2024 totalise 322 830 €.": "322 830",
        (
            "En novembre 2024, le CA atteint 41 120 €, soit 15 740 € de plus qu'en octobre 2024."
        ): "15 740",
        ("Le CA de novembre 2024 progresse de 62 % par rapport à octobre 2024."): "62 %",
        "Novembre 2024 pèse 12,7 % du CA annuel.": "12,7 %",
    }
    attendus = {"322 830": "total", "15 740": "ecart", "62 %": "variation", "12,7 %": "part"}
    for phrase, nombre in phrases.items():
        nombres = supports.preuves_du_fil(p.dossier, ["ca-mois-2024"], phrase, "")
        entree = next(n for n in nombres if n["nombre"] == nombre)
        assert (entree["etat"], entree.get("calcul")) == (
            "retrouve",
            attendus[nombre],
        ), (phrase, entree)

    invente = supports.preuves_du_fil(
        p.dossier,
        ["ca-mois-2024"],
        "Le CA de novembre 2024 progresse de 48 % par rapport à octobre 2024.",
        "",
    )
    assert next(n for n in invente if n["nombre"] == "48 %")["etat"] == "absent"


def test_les_libelles_de_periode_en_toutes_lettres(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer("mois", ("periode", "ca"), [("2024-11", 41120), ("2024-10", 25380)])
    p.interroger("mois", "SELECT periode, ca FROM mois ORDER BY periode")
    for phrase in (
        "Nov. 2024 devance oct. 2024 de 15 740 €.",
        "Novembre 2024 devance octobre 2024 de 15 740 €.",
    ):
        nombres = supports.preuves_du_fil(p.dossier, ["mois"], phrase, "")
        assert next(n for n in nombres if n["nombre"] == "15 740")["etat"] == "retrouve", phrase

    p.deposer("trimestres", ("periode", "ca"), [("2024-T1", 100), ("2024-T2", 200)])
    p.interroger("trimestres", "SELECT periode, ca FROM trimestres ORDER BY periode")
    nombres = supports.preuves_du_fil(
        p.dossier, ["trimestres"], "T2 2024 devance T1 2024 de 100 €.", ""
    )
    assert next(n for n in nombres if n["nombre"] == "100")["etat"] == "retrouve"

    p.deposer("annees", ("periode", "ca"), [("2023", 300), ("2024", 400)])
    p.interroger("annees", "SELECT periode, ca FROM annees ORDER BY periode")
    nombres = supports.preuves_du_fil(p.dossier, ["annees"], "2024 dépasse 2023 de 100 €.", "")
    assert next(n for n in nombres if n["nombre"] == "100")["etat"] == "retrouve"


def test_une_analyse_de_24_lignes_avec_deux_mois_cites_reconnait_leur_ecart(tmp_path):
    p = Projet(tmp_path / "donnees")
    lignes = []
    for annee in (2024, 2025):
        for mois in range(1, 13):
            ca = 1000 + mois
            if (annee, mois) == (2024, 11):
                ca = 41120
            if (annee, mois) == (2024, 10):
                ca = 25380
            lignes.append((f"{annee}-{mois:02d}", ca))
    p.deposer("mensuel", ("mois", "ca"), lignes)
    p.interroger("deux-ans", "SELECT mois, ca FROM mensuel ORDER BY mois")

    nombres = supports.preuves_du_fil(
        p.dossier,
        ["deux-ans"],
        "L'écart entre novembre 2024 et octobre 2024 atteint 15 740 €.",
        "",
    )

    entree = next(n for n in nombres if n["nombre"] == "15 740")
    assert (entree["etat"], entree.get("calcul")) == ("retrouve", "ecart")


def test_un_ecart_une_part_ou_une_variation_exigent_les_libelles_cites(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer("ventes", ("ville", "ca"), [("Paris", 420), ("Lyon", 310), ("Lille", 180)])
    p.interroger("villes", "SELECT ville, ca FROM ventes ORDER BY ville")

    sans = supports.preuves_du_fil(
        p.dossier,
        ["villes"],
        "L'écart atteint 110 € ; la part atteint 46 % ; la variation atteint 35 %.",
        "",
    )
    assert all(n["etat"] == "absent" for n in sans)
    avec = supports.preuves_du_fil(
        p.dossier,
        ["villes"],
        "Paris devance Lyon de 110 €. La part de Paris atteint 46 %. "
        "Paris fait 35 % de plus que Lyon.",
        "",
    )
    par_nombre = {n["nombre"]: n for n in avec}
    assert par_nombre["110"]["etat"] == "retrouve"
    assert par_nombre["46 %"]["etat"] == "retrouve"
    assert par_nombre["46 %"]["calcul"] == "part"
    assert par_nombre["35 %"]["etat"] == "retrouve"
    assert par_nombre["35 %"]["calcul"] == "variation"


def test_moins_de_dix_pour_cent_des_pourcentages_au_hasard_sur_trois_quatre_ou_six_lignes(
    tmp_path,
):
    # Propriété de la décision : sur une analyse de 3, 4 ou 6 lignes à deux colonnes, moins de
    # 10 % des entiers 1 à 100 écrits en « N % » sont acceptés par calcul (remesure exp9.py).
    p = Projet(tmp_path / "donnees")
    generateur = random.Random(1)
    for n in (3, 4, 6):
        lignes = [(generateur.randint(800, 1500), generateur.randint(40, 90)) for _ in range(n)]
        table = f"t{n}"
        p.deposer(table, ("ca", "commandes"), lignes)
        p.interroger(table, f"SELECT ca, commandes FROM {table}")
        texte = " ; ".join(f"hausse de {valeur} %" for valeur in range(1, 101))
        nombres = supports.preuves_du_fil(p.dossier, [table], texte, "")
        acceptes = [e for e in nombres if e["etat"] == "retrouve" and e.get("calcul")]
        assert len(acceptes) < 10, (n, [e["nombre"] for e in acceptes])


def test_une_colonne_sensible_n_est_jamais_mesuree_pour_manquants(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer(
        "remises",
        ("id", "montant", "ville"),
        [(i, None if i in (1, 3, 5) else 5 + i, "Paris") for i in range(1, 21)],
        sensibles=["montant"],
    )

    p.interroger("manquants", "SELECT sum(montant) AS s FROM remises")

    assert "MANQUANTS" not in p.codes("manquants"), p.codes("manquants")


# === 3. Égalité colonne = constante dans le ON ==================================================


def test_une_egalite_colonne_constante_mesure_l_unicite_sous_le_filtre(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer(
        "employes",
        ("id", "service", "prime"),
        [(i, "A" if i < 4 else "B", 10 + i) for i in range(1, 8)],
    )
    p.deposer(
        "objectifs",
        ("emp_id", "annee", "cible"),
        [(i, an, 100 + i) for i in range(1, 8) for an in (2025, 2026)],
    )
    relations.definir_relations(
        p.racine,
        p.id,
        [
            {
                "de": "objectifs.emp_id",
                "vers": "employes.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            }
        ],
    )

    p.interroger(
        "sain",
        "SELECT e.service, sum(e.prime) AS s, sum(o.cible) AS c FROM employes e "
        "JOIN objectifs o ON o.emp_id = e.id AND o.annee = 2026 GROUP BY e.service",
    )

    assert "JOINTURE_DEMULTIPLIE" not in p.codes("sain"), p.codes("sain")


def test_une_egalite_colonne_constante_dans_le_on_ne_rend_pas_la_cle_incomplete(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer(
        "employes",
        ("id", "service", "prime"),
        [(i, "A" if i < 4 else "B", 10 + i) for i in range(1, 8)],
    )
    p.deposer(
        "primes",
        ("id", "emp_id", "montant"),
        [(k, (k % 3) + 1, 5) for k in range(1, 10)],
    )
    relations.definir_relations(
        p.racine,
        p.id,
        [
            {
                "de": "primes.emp_id",
                "vers": "employes.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            }
        ],
    )

    p.interroger(
        "const",
        "SELECT e.service, sum(e.prime) AS s FROM employes e JOIN primes p "
        "ON p.emp_id = e.id AND p.montant = 5 GROUP BY e.service",
    )

    assert "JOINTURE_DEMULTIPLIE" in p.codes("const")


# === 4. PETIT_EFFECTIF voit un ratio arrondi, casté ou multiplié ================================


@pytest.mark.parametrize(
    "ratio",
    [
        pytest.param("round(sum(marge) / sum(ca), 3)", id="round"),
        pytest.param("CAST(sum(marge) / sum(ca) AS DOUBLE)", id="cast"),
        pytest.param("100.0 * sum(marge) / sum(ca)", id="multiplie"),
    ],
)
def test_petit_effectif_voit_un_ratio_arrete_caste_ou_multiplie(tmp_path, ratio):
    p = Projet(tmp_path / "donnees")
    p.deposer(
        "ventes",
        ("id", "ville", "ca", "marge"),
        [(i, "Paris" if i <= 6 else "Lille", 100 + i, 10 + i) for i in range(1, 10)],
    )

    p.interroger(
        "essai",
        f"SELECT ville, {ratio} AS taux, count(*) AS n FROM ventes GROUP BY ville",
    )

    assert "PETIT_EFFECTIF" in p.codes("essai"), p.codes("essai")


# === 5. Grain agrégé resserré ==================================================================


def test_un_fichier_brut_quotidien_n_est_pas_agrege_et_garde_effectif_absent(tmp_path):
    p = Projet(tmp_path / "donnees")
    p.deposer(
        "brut",
        ("date", "ville", "ca"),
        [(f"2026-01-{d:02d}", "Paris" if d <= 7 else "Lille", 100 + d) for d in range(1, 10)],
    )
    p.deposer(
        "brut_dim",
        ("date", "ville", "ca"),
        [
            ("2026-01-01", "Paris", 101),
            ("2026-01-02", "Paris", 102),
            ("2026-01-03", "Paris", 103),
            ("2026-01-04", "Paris", 104),
            ("2026-01-05", "Paris", 105),
            ("2026-01-06", "Paris", 106),
            ("2026-01-01", "Lille", 107),
            ("2026-01-02", "Lille", 108),
            ("2026-01-03", "Lille", 109),
        ],
    )

    for table, id_analyse in (("brut", "brut"), ("brut_dim", "brut-dim")):
        p.interroger(id_analyse, f"SELECT ville, avg(ca) AS m FROM {table} GROUP BY ville")
        assert "EFFECTIF_ABSENT" in p.codes(id_analyse), (table, p.codes(id_analyse))


def test_une_source_agregee_au_premier_du_mois_n_a_aucun_avertissement_d_effectif(tmp_path):
    p = Projet(tmp_path / "donnees")
    lignes = [
        (f"2026-0{m}-01", region, 100 + 10 * k + 7 * m)
        for m in (1, 2, 3)
        for k, region in enumerate(("Nord", "Sud", "Est", "Ouest"))
    ]
    p.deposer(
        "agregee",
        ("date", "region", "ca"),
        lignes,
        cle=["date", "region"],
        roles={"date": "date", "region": "dimension", "ca": "mesure"},
    )

    p.interroger("moyenne", "SELECT date, avg(ca) AS m FROM agregee GROUP BY date ORDER BY date")

    assert EFFECTIFS.isdisjoint(p.codes("moyenne")), p.codes("moyenne")


# === 6. Modes sur tous les codes du registre ====================================================


def _projet_support(tmp_path: Path) -> tuple[Projet, str]:
    p = Projet(tmp_path / "donnees")
    p.deposer("ventes", ("ville", "ca"), [("Paris", 420), ("Lyon", 310), ("Lille", 180)])
    p.interroger("ca-par-ville", "SELECT ville, ca FROM ventes ORDER BY ville")
    return p, "ca-par-ville"


def test_sens_cause_en_ombre_ne_parait_ni_dans_la_fiche_ni_dans_le_texte(tmp_path, monkeypatch):
    p, analyse = _projet_support(tmp_path)
    monkeypatch.setattr(config, "AVERT_SENS_CAUSE", "actif", raising=False)
    actif = p.composer(
        demande(
            "Bilan",
            diapo(analyse, "Bilan des ventes", "La hausse s'explique par la météo."),
        )
    )
    assert actif.ok and any(c["nature"] == "cause" for c in actif.fiche.get("sens", []))

    monkeypatch.setattr(config, "AVERT_SENS_CAUSE", "ombre", raising=False)
    ombre = p.composer(
        demande(
            "Bilan bis",
            diapo(analyse, "Bilan des ventes", "La hausse s'explique par la météo."),
        )
    )
    assert ombre.ok
    assert not [c for c in ombre.fiche.get("sens", []) if c["nature"] == "cause"]
    assert "cause affirmée" not in ombre.texte
    assert "SENS_CAUSE" in p.evenement("support").get("ombre", [])


def test_title_number_unverified_en_ombre_ne_bloque_plus_recomposer_ni_la_journalisation(
    tmp_path, monkeypatch
):
    p, analyse = _projet_support(tmp_path)
    v1 = p.composer(demande("Bilan", diapo(analyse, "Bilan des ventes", "Paris reste devant.")))
    assert v1.ok
    monkeypatch.setattr(config, "AVERT_TITLE_NUMBER_UNVERIFIED", "ombre", raising=False)
    demande_titre = supports.DemandeSupport.model_validate(
        demande("Bilan", diapo(analyse, "Le CA atteint 999 k€", "Paris reste devant."))
    )
    tables = {
        analyse: [
            {"ville": "Paris", "ca": "420"},
            {"ville": "Lyon", "ca": "310"},
            {"ville": "Lille", "ca": "180"},
        ]
    }
    ombre: list[str] = []
    a_revoir, _ = supports._controler_textes(demande_titre, tables, set(), None, ombre)
    assert a_revoir == []
    assert "TITLE_NUMBER_UNVERIFIED" in ombre

    fiche = supports.modifier_textes(
        p.racine,
        p.id,
        v1.fiche["support"],
        1,
        [{"chemin": "sections[0].diapositives[0].titre", "texte": "Le CA atteint 999 k€"}],
    )
    assert fiche["version"] == 2
    assert not any(str(a).startswith("TITLE_NUMBER_UNVERIFIED") for a in fiche["avertissements"])
    evenements = [e for e in p.journal() if e["type"] == "texte_reecrit"]
    assert evenements and "TITLE_NUMBER_UNVERIFIED" in evenements[-1]["details"].get("ombre", [])


def test_un_code_des_regles_de_redaction_suit_son_mode(tmp_path, monkeypatch):
    p, analyse = _projet_support(tmp_path)
    monkeypatch.setattr(config, "AVERT_TITRE_SUJET", "actif", raising=False)
    actif = p.composer(demande("Bilan", diapo(analyse, "Bilan des ventes", "Paris reste devant.")))
    assert actif.ok
    assert any(str(a).startswith("TITRE_SUJET") for a in actif.fiche["avertissements"])

    monkeypatch.setattr(config, "AVERT_TITRE_SUJET", "coupe", raising=False)
    coupe = p.composer(
        demande("Bilan bis", diapo(analyse, "Bilan des ventes", "Paris reste devant."))
    )
    assert coupe.ok
    assert not any(str(a).startswith("TITRE_SUJET") for a in coupe.fiche["avertissements"])
    assert "TITRE_SUJET" not in coupe.texte


# === 7. Cause : le complément doit se réduire au libellé ========================================


TABLE_VILLES = [{"ville": "Paris", "ca": "420"}, {"ville": "Lyon", "ca": "310"}]


def test_une_cause_dont_le_complement_ajoute_autre_chose_que_le_libelle_reste_un_constat():
    assert [
        c["nature"] for c in sens.controler("La hausse s'explique par Paris.", TABLE_VILLES, [])
    ] == []
    autres = [
        "La hausse s'explique par une grève à Paris.",
        "La hausse s'explique par la météo.",
        "La hausse est due à la fermeture du magasin de Lyon.",
    ]
    for texte in autres:
        assert [c["nature"] for c in sens.controler(texte, TABLE_VILLES, [])] == ["cause"], texte


# === 9. PERIODE_INCOMPLETE tient compte d'un filtre sur la date =================================


def test_periode_incomplete_tient_compte_d_un_filtre_sur_la_date(tmp_path):
    p = Projet(tmp_path / "donnees")
    debut = date(2026, 1, 1)
    lignes = [((debut + timedelta(days=k)).isoformat(), 10 + k) for k in range(181)]
    p.deposer("jour", ("date", "ca"), lignes)

    p.interroger(
        "filtre",
        "SELECT strftime(date, '%Y-%m') AS mois, sum(ca) AS ca FROM jour "
        "WHERE date <= DATE '2026-03-15' GROUP BY mois ORDER BY mois",
    )

    assert "PERIODE_INCOMPLETE" in p.codes("filtre"), p.codes("filtre")


def test_periode_incomplete_plafonne_au_filtre_et_ignore_la_date_du_where(tmp_path):
    p = Projet(tmp_path / "donnees")
    debut = date(2026, 1, 1)
    p.deposer(
        "irr",
        ("date", "ca"),
        [((debut + timedelta(days=3 * k)).isoformat(), 10) for k in range(30)],
    )
    p.interroger(
        "avant-mars",
        "SELECT strftime(date, '%Y-%m') AS mois, sum(ca) AS ca FROM irr "
        "WHERE date < DATE '2026-03-01' GROUP BY mois ORDER BY mois",
    )
    assert "PERIODE_INCOMPLETE" not in p.codes("avant-mars"), p.codes("avant-mars")

    p.deposer(
        "cmd",
        ("id", "date_commande", "date_livraison", "montant"),
        [
            (1, "2025-12-15", "2026-01-14", 5),
            (2, "2026-05-01", "2026-05-31", 10),
            (3, "2026-05-31", "2026-06-30", 20),
        ],
    )
    p.interroger(
        "livraison",
        "SELECT strftime(date_livraison, '%Y-%m') AS mois, sum(montant) AS m FROM cmd "
        "WHERE date_commande >= DATE '2026-01-01' GROUP BY mois ORDER BY mois",
    )
    assert "PERIODE_INCOMPLETE" not in p.codes("livraison"), p.codes("livraison")


# === Mineur : MOYENNE_SANS_EFFECTIF remplacé avant le mode ======================================


def test_moyenne_sans_effectif_remplacee_n_est_pas_journalisee_en_ombre(tmp_path, monkeypatch):
    p, _ = _projet_support(tmp_path)
    p.deposer(
        "petites",
        ("ville", "ca"),
        [("Paris", 100 + i) for i in range(6)] + [("Lille", 200 + i) for i in range(3)],
    )
    monkeypatch.setattr(config, "AVERT_MOYENNE_SANS_EFFECTIF", "ombre", raising=False)

    p.interroger("moyenne", "SELECT ville, avg(ca) AS m FROM petites GROUP BY ville")

    assert p.codes("moyenne") == ["EFFECTIF_ABSENT"]
    details = p.evenement("requete", "moyenne")
    assert "MOYENNE_SANS_EFFECTIF" not in details.get("ombre", [])
