"""Spec 32 (et 42, 56) : journal local des corrections d'un projet (`journal.jsonl`).

Écriture qui ne lève jamais et tourne au-delà de `MAX_JOURNAL_MO`, compteurs de `lire`, avis de
l'utilisateur, cas témoin, accords des décisions Jev, et rien du journal dans les traces.
Interface publique : `constat.journal`, `supports`, `traces.masquer` et le graphe `projet`. Les
journaux sont écrits à la main, dates relatives à maintenant (l'horloge n'est pas mockée).
"""

import copy
import csv
import io
import json
import os
import re
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from constat import config, journal, modeles, projets, requetes, supports, traces
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet

ID_PROJET = "journal"
SUPPORT = "bilan-des-ventes"
COMMENTAIRE = "sections[0].diapositives[0].commentaire"
RE_CAS = re.compile(r"cas/(\d{4}-\d{2}-\d{2})-(\d+)\.json")
SECRET = "Motif-SECRET-qzx7 : la réponse oublie Quimper"
VILLES = ["Quimperlé-7391", "Morlaix-4482", "Vannes-5527"]
CA = {"Quimperlé-7391": [1867530, 1901234], "Morlaix-4482": [2750913, 2688001]}
CA["Vannes-5527"] = [3319457, 3250666]
PAR_VILLE = "SELECT ville, sum(ca) AS total FROM ventes GROUP BY ville ORDER BY ville"
DEMANDE: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Quimperlé mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Quimperlé reste devant.",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Vannes"],
}


class Projet:
    """Le projet `journal` : une source `ventes`, aucun journal."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Journal")["id"]
        f = io.StringIO()
        lignes = [(v, f"2026-0{m + 1}", CA[v][m]) for v in VILLES for m in range(2)]
        csv.writer(f, lineterminator="\n").writerows([("ville", "mois", "ca"), *lignes])
        projets.ajouter_source(racine, self.id, "ventes.csv", f.getvalue().encode())

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    @property
    def fichier(self) -> Path:
        return self.dossier / "journal.jsonl"

    def evenements(self) -> list[dict[str, Any]]:
        if not self.fichier.exists():
            return []
        return [json.loads(x) for x in self.fichier.read_text(encoding="utf-8").splitlines() if x]


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def projet(racine: Path) -> Projet:
    return Projet(racine)


@pytest.fixture
def publie(projet: Projet) -> Projet:
    """`bilan-des-ventes` v1 publié par `composer` ; journal effacé."""
    assert requetes.interroger(projet.racine, projet.id, PAR_VILLE, "ca-par-ville", "CA").ok
    resultat = supports.composer(projet.racine, projet.id, copy.deepcopy(DEMANDE))
    assert resultat.ok, resultat.texte
    projet.fichier.unlink(missing_ok=True)
    return projet


def agir(racine: Path, **entree: Any) -> dict[str, Any]:
    return build_graphe_projet(racine).invoke(entree)  # type: ignore[arg-type]


def en_texte(donnees: Any) -> str:
    return json.dumps(donnees, ensure_ascii=False, default=str)


def ecrire_journal(
    dossier: Path, evenements: Sequence[tuple[float, str, str | None, dict]]
) -> None:
    """`(jours écoulés, type, fil, details)`, écrits du plus ancien au plus récent."""
    maintenant = datetime.now(UTC)
    lignes = []
    for jours, type_, fil, details in sorted(evenements, key=lambda e: -e[0]):
        quand = (maintenant - timedelta(days=jours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        lignes.append(json.dumps({"quand": quand, "type": type_, "fil": fil, "details": details}))
    (dossier / "journal.jsonl").write_text("\n".join(lignes) + "\n", encoding="utf-8")


def ecrire_jev(dossier: Path, liste: Sequence[dict[str, Any]]) -> None:
    """Des événements `jev` (et d'autres, `type` donné), dans l'ordre de la liste."""
    n = len(liste)
    ecrire_journal(dossier, [(n - i, d.pop("type", "jev"), None, d) for i, d in enumerate(liste)])


# --- Écriture : jamais d'échec, rotation ---------------------------------------------------------


@pytest.mark.parametrize("cas", ["dossier", "lecture_seule"])
def test_noter_ne_leve_rien_quand_le_journal_est_inecrivable(projet, cas):
    # Bug attrapé : `noter` lève, ce qui contredit « un échec d'écriture est ignoré ».
    if cas == "dossier":
        projet.fichier.mkdir()
    else:
        if os.geteuid() == 0:
            pytest.skip("root écrit malgré la lecture seule")
        projet.fichier.write_text("", encoding="utf-8")
        projet.fichier.chmod(0o444)

    journal.noter(projet.dossier, "note", {"decision": "approuvee"})


@pytest.fixture
def limite_un_mo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "MAX_JOURNAL_MO", 1, raising=False)


def bourrage(dossier: Path, octets: int, marque: str) -> bytes:
    """Un `journal.jsonl` valide d'au moins `octets` octets, dont chaque ligne porte `marque`."""
    details = {"decision": "approuvee", "marque": marque, "remplissage": "x" * 900}
    ligne = json.dumps(
        {"quand": "2026-01-01T00:00:00Z", "type": "note", "fil": None, "details": details}
    )
    contenu = (ligne + "\n") * (octets // len(ligne) + 1)
    (dossier / "journal.jsonl").write_text(contenu, encoding="utf-8")
    return (dossier / "journal.jsonl").read_bytes()


def test_au_dela_de_la_taille_maximale_le_journal_tourne_en_journal_1(projet, limite_un_mo):
    # Bug attrapé : le journal grossit sans fin, ou l'ancien contenu est perdu.
    ancien = bourrage(projet.dossier, 1_100_000, "ancien")

    journal.noter(projet.dossier, "note", {"decision": "refusee"})

    assert (projet.dossier / "journal.1.jsonl").read_bytes() == ancien
    assert [e["details"] for e in projet.evenements()] == [{"decision": "refusee"}]


def test_une_seconde_rotation_ne_garde_qu_un_seul_ancien_fichier(projet, limite_un_mo):
    # Bug attrapé : `journal.2.jsonl` créé, ou l'ancien fichier n'est pas remplacé.
    bourrage(projet.dossier, 1_100_000, "premier")
    journal.noter(projet.dossier, "note", {"decision": "approuvee"})
    second = bourrage(projet.dossier, 1_100_000, "second")

    journal.noter(projet.dossier, "note", {"decision": "refusee"})

    assert (projet.dossier / "journal.1.jsonl").read_bytes() == second
    assert sorted(p.name for p in projet.dossier.glob("journal*")) == [
        "journal.1.jsonl",
        "journal.jsonl",
    ]


def deux_ecrivains(ecrire: Callable[[int], None]) -> None:
    depart = threading.Barrier(2)

    def lancer(n: int) -> None:
        depart.wait()
        ecrire(n)

    fils = [threading.Thread(target=lancer, args=(n,)) for n in (1, 2)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()


def test_deux_ecrivains_au_dessus_du_seuil_n_ecrasent_pas_l_archive(tmp_path, monkeypatch):
    # Bug attrapé : deux écrivains voient le fichier au-dessus du seuil ; le second remplace
    # l'archive (tout l'historique) par le fichier d'une ligne écrit par le premier. Même course
    # dans `usage.jsonl` (`modeles.noter_usage`), qui partage la rotation.
    monkeypatch.setattr(config, "MAX_JOURNAL_MO", 0.0001)
    monkeypatch.setattr(config, "MAX_JOURNAL_USAGE_MO", 0.0001)
    remplacer = Path.replace

    def replace_lent(self: Path, cible: Any) -> Any:
        time.sleep(0.3)  # les deux écrivains se croisent à coup sûr
        return remplacer(self, cible)

    monkeypatch.setattr(Path, "replace", replace_lent)
    ecrivains: list[tuple[str, str, Callable[[int], None]]] = [
        (journal.FICHIER, journal.ANCIEN, lambda n: journal.noter(tmp_path, "note", {"n": n})),
        (
            modeles.JOURNAL,
            modeles.JOURNAL_ANCIEN,
            lambda n: modeles.noter_usage(tmp_path, {"n": n}),
        ),
    ]
    for fichier, ancien, ecrire in ecrivains:
        gros = "\n".join(json.dumps({"type": "requete", "n": i}) for i in range(50)) + "\n"
        (tmp_path / fichier).write_text(gros, encoding="utf-8")

        deux_ecrivains(ecrire)

        assert (tmp_path / ancien).read_text(encoding="utf-8") == gros
        assert len((tmp_path / fichier).read_text(encoding="utf-8").splitlines()) == 2


# --- Lecture : compteurs et derniers événements --------------------------------------------------

A, B, C, D, F, G = "fil-a", "fil-b", "fil-c", "fil-d", "fil-f", "fil-g"


def detail_support(certifiees: int) -> dict[str, Any]:
    return {"support": "s", "version": 1, "confiance": None, "certifiees": certifiees}


# (jours écoulés, type, fil, details). Récent : moins de 30 jours.
JOURNAL_ECRIT_A_LA_MAIN: list[tuple[float, str, str | None, dict]] = [
    # requêtes : 4 réussites et 1 refus récents, 2 et 2 anciens (29 jours : dedans, 31 : dehors)
    (1, "requete", A, {"analyse": "a1", "avertissements": []}),
    (2, "requete", A, {"analyse": "a2", "avertissements": []}),
    (3, "requete", None, {"analyse": "a3", "avertissements": []}),
    (29, "requete", None, {"analyse": "a4", "avertissements": []}),
    (2, "refus_requete", A, {"motif": "vide"}),
    (31, "requete", None, {"analyse": "a5", "avertissements": []}),
    (45, "requete", None, {"analyse": "a6", "avertissements": []}),
    (40, "refus_requete", None, {"motif": "sql"}),
    (50, "refus_requete", None, {"motif": "sql"}),
    # supports récents : A (refus chiffres puis support, 1 certifiée), B (support direct),
    # C (refus forme puis support, 2 certifiées), D (refus sans support), fil inconnu (refus
    # puis support), F (support puis refus : pas un refus au premier essai)
    (5, "refus_support", A, {"motif": "chiffres", "regles": []}),
    (4, "support", A, detail_support(1)),
    (6, "support", B, detail_support(0)),
    (7, "refus_support", C, {"motif": "forme", "regles": []}),
    (6.5, "support", C, detail_support(2)),
    (8, "refus_support", D, {"motif": "regle", "regles": ["TITLE_IS_TOPIC"]}),
    (9, "refus_support", None, {"motif": "sens", "regles": []}),
    (8.5, "support", None, detail_support(0)),
    (10, "support", F, detail_support(0)),
    (9.5, "refus_support", F, {"motif": "perimee", "regles": []}),
    (40, "support", G, detail_support(1)),
    # textes réécrits : 3 chemins récents, 1 ancien
    (3, "texte_reecrit", A, {"support": "s", "version": 2, "chemins": ["x.a", "x.b"]}),
    (2.5, "texte_reecrit", B, {"support": "s", "version": 2, "chemins": ["x.c"]}),
    (33, "texte_reecrit", G, {"support": "s", "version": 2, "chemins": ["x.d"]}),
    # avis : 2 hauts et 1 bas récents, 1 bas ancien
    (1, "avis", A, {"avis": "haut", "motif": "", "message": "m1", "cible": "reponse"}),
    (2, "avis", A, {"avis": "haut", "motif": "", "message": "m2", "cible": "reponse"}),
    (3, "avis", A, {"avis": "bas", "motif": "faux", "message": "m3", "cible": "reponse"}),
    (35, "avis", G, {"avis": "bas", "motif": "faux", "message": "m4", "cible": "reponse"}),
    # types que les compteurs ignorent
    (1, "rejeu", None, {"automatisation": "s", "etat": "publie"}),
    (1, "polarite_corrigee", None, {"table": "ventes", "colonne": "ca"}),
]


def test_lire_rend_les_compteurs_des_trente_derniers_jours_et_depuis_le_debut(projet):
    # Bug attrapé : fenêtre de 30 jours décalée, refus comptés dans les réussites, part des refus
    # calculée sur les seules réussites, anciens événements oubliés « depuis le début », refus au
    # premier essai comptés hors du même fil (D sans support, F après la publication, fil
    # inconnu), analyses certifiées sommées au lieu de compter les supports, ou une action
    # `lire_journal` absente ou d'une autre forme que la fonction.
    ecrire_journal(projet.dossier, JOURNAL_ECRIT_A_LA_MAIN)

    lu = journal.lire(projet.racine, projet.id)
    recent, total = lu["trente_jours"], lu["depuis_le_debut"]

    attendu_recent = {"requetes": 5, "refus_requetes": 1, "supports": 5, "textes_reecrits": 3}
    attendu_total = {"requetes": 9, "refus_requetes": 3, "supports": 6, "textes_reecrits": 4}
    assert {cle: recent[cle] for cle in attendu_recent} == attendu_recent
    assert {cle: total[cle] for cle in attendu_total} == attendu_total
    assert (recent["avis_hauts"], recent["avis_bas"], total["avis_hauts"], total["avis_bas"]) == (
        2,
        1,
        2,
        2,
    )
    assert recent["part_refus_requetes"] == pytest.approx(1 / 5)
    assert total["part_refus_requetes"] == pytest.approx(3 / 9)
    assert recent["textes_reecrits_par_support"] == pytest.approx(3 / 5)
    assert total["textes_reecrits_par_support"] == pytest.approx(4 / 6)
    assert recent["part_refus_premier_essai"] == {
        "chiffres": pytest.approx(1 / 5),
        "forme": pytest.approx(1 / 5),
    }
    assert total["part_refus_premier_essai"] == {
        "chiffres": pytest.approx(1 / 6),
        "forme": pytest.approx(1 / 6),
    }
    assert recent["part_supports_certifies"] == pytest.approx(2 / 5)
    assert total["part_supports_certifies"] == pytest.approx(3 / 6)
    sortie = agir(projet.racine, action="lire_journal", projet=projet.id)
    assert sortie["ok"] is True, sortie
    assert sortie["resultat"] == lu


def test_lire_rend_les_cinquante_derniers_evenements(projet):
    # Bug attrapé : tout le journal rendu, ou les cinquante premiers au lieu des derniers.
    ecrire_journal(
        projet.dossier,
        [(60 - n, "note", None, {"decision": "approuvee", "n": n}) for n in range(60)],
    )

    derniers = journal.lire(projet.racine, projet.id)["derniers"]

    assert len(derniers) == 50
    assert sorted(e["details"]["n"] for e in derniers) == list(range(10, 60))
    assert set(derniers[0]) == {"quand", "type", "fil", "details"}


def test_sans_journal_tout_est_a_zero_et_un_projet_inconnu_est_refuse(projet, racine):
    # Bug attrapé : division par zéro ou `FileNotFoundError` sur un projet neuf, ou un projet
    # inconnu qui rend des compteurs à zéro au lieu d'un refus.
    resultat = journal.lire(racine, projet.id)
    assert resultat["derniers"] == []
    for fenetre in ("trente_jours", "depuis_le_debut"):
        c = resultat[fenetre]
        assert c["requetes"] == 0 and c["supports"] == 0 and c["textes_reecrits"] == 0
        assert c["part_refus_requetes"] == 0
        assert c["part_supports_certifies"] == 0
        assert c["textes_reecrits_par_support"] == 0
        assert c["avis_hauts"] == 0 and c["avis_bas"] == 0
        assert c["part_refus_premier_essai"] == {}
    decisions = agir(racine, action="lire_decisions_jev", projet=projet.id)
    assert decisions["ok"] is True, decisions
    for entree in decisions["resultat"].values():
        assert entree == {"reponses": 0, "part_accords": 0, "ecarts": []}

    for action in ("lire_journal", "lire_decisions_jev"):
        sortie = agir(racine, action=action, projet="inconnu-42")
        assert sortie["ok"] is False
        assert sortie["erreur"] and "Action inconnue" not in sortie["erreur"]


def test_lire_ignore_une_ligne_illisible_au_lieu_d_echouer(projet):
    # Bug attrapé : une écriture coupée (ligne tronquée) rend toute la rubrique illisible.
    requete = {"analyse": "a1", "avertissements": []}
    ecrire_journal(projet.dossier, [(2, "requete", None, requete), (1, "requete", None, requete)])
    lignes = projet.fichier.read_text(encoding="utf-8").splitlines()
    coupee = '{"quand": "2026-01-01T00:00:0'
    projet.fichier.write_text("\n".join([lignes[0], coupee, lignes[1]]) + "\n", encoding="utf-8")

    resultat = journal.lire(projet.racine, projet.id)

    assert resultat["depuis_le_debut"]["requetes"] == 2
    assert len(resultat["derniers"]) == 2


# --- Avis de l'utilisateur -----------------------------------------------------------------------


def avis(racine: Path, projet_id: str = ID_PROJET, **champs: Any) -> dict[str, Any]:
    entree = {
        "fil": "fil-3",
        "message": "message-2",
        "avis": "haut",
        "motif": "",
        "cible": "reponse",
    }
    return agir(racine, action="donner_avis", projet=projet_id, **{**entree, **champs})


def test_un_avis_ecrit_un_evenement_avec_le_fil_le_message_et_le_motif(projet):
    # Bug attrapé : avis non journalisé, fil ou message perdus, motif exigé pour un pouce haut,
    # ou motif d'un pouce bas (la seule donnée écrite par l'utilisateur) perdu ou tronqué.
    assert avis(projet.racine, motif="Réponse claire")["ok"] is True
    assert avis(projet.racine, motif="")["ok"] is True
    motif = "Le total de Quimperlé me semble faux zzmotifzz"
    assert avis(projet.racine, avis="bas", motif=motif)["ok"] is True

    clair, sans_motif, bas = projet.evenements()
    assert (clair["type"], clair["fil"]) == ("avis", "fil-3")
    assert clair["details"] == {
        "avis": "haut",
        "motif": "Réponse claire",
        "message": "message-2",
        "cible": "reponse",
    }
    assert not sans_motif["details"]["motif"]
    assert bas["details"]["motif"] == motif


@pytest.mark.parametrize(
    "champs",
    [
        {"avis": "moyen"},
        {"cible": "conversation"},
        {"cible": "support"},
        {"cible": "support", "support": SUPPORT},
    ],
)
def test_un_avis_invalide_est_refuse_sans_rien_ecrire(projet, champs):
    # Bug attrapé : un avis hors de `haut` et `bas`, une cible hors de `reponse` et `support`, ou
    # un avis sur un support sans `support` et `version`, accepté.
    sortie = avis(projet.racine, **champs)

    assert sortie["ok"] is False
    assert sortie["erreur"] and "Action inconnue" not in sortie["erreur"]
    assert projet.evenements() == []


def test_un_avis_bas_exige_un_motif_de_300_caracteres_au_plus(projet, racine):
    # Bug attrapé : un pouce bas sans motif accepté, plafond de 300 absent, borne exclusive ou
    # comptée en octets, ou le journal d'un projet inconnu créé au hasard.
    for motif in (None, ""):
        sortie = avis(racine, avis="bas", motif=motif)
        assert sortie["ok"] is False
        assert "motif" in sortie["erreur"].lower()
    inconnu = avis(racine, projet_id="absent")
    assert inconnu["ok"] is False and "Action inconnue" not in inconnu["erreur"]
    assert not (racine / "projets" / "absent").exists()
    assert projet.evenements() == []

    for rang, avis_ in enumerate(("haut", "bas"), start=1):
        assert avis(racine, avis=avis_, motif="é" * 300)["ok"] is True
        assert projet.evenements()[-1]["details"]["motif"] == "é" * 300
        refuse = avis(racine, avis=avis_, motif="é" * 301)
        assert refuse["ok"] is False
        assert "300" in refuse["erreur"]
        assert len(projet.evenements()) == rang


# --- Cas témoin ----------------------------------------------------------------------------------


def evenement_note(p: Projet, type_: str, details: dict, fil: str | None = None) -> dict:
    """Un événement écrit par `noter`, relu comme l'interface le reçoit (`derniers`)."""
    journal.noter(p.dossier, type_, details, fil=fil)
    return journal.lire(p.racine, p.id)["derniers"][0]


def cas(p: Projet, chemin: str) -> dict[str, Any]:
    return json.loads((p.dossier / chemin).read_text(encoding="utf-8"))


def empreinte(p: Projet) -> str:
    return projets.profils_des_sources(p.dossier)["ventes"]["empreinte"]


def test_exporter_cas_ecrit_un_cas_rejouable_sans_jamais_en_ecraser_un(projet):
    # Bug attrapé : cas sans les sources et leur empreinte ou sans le motif du refus, second cas
    # qui remplace le premier (`<n>` fixe), avis bas non exportable ou sans son motif, ou action
    # absente du graphe qui ne dit pas où le fichier est écrit.
    evenement = evenement_note(projet, "refus_support", {"motif": "chiffres", "regles": []})

    premier = journal.exporter_cas(projet.racine, projet.id, evenement)
    second = journal.exporter_cas(projet.racine, projet.id, evenement)

    numeros = [RE_CAS.fullmatch(chemin) for chemin in (premier, second)]
    assert numeros[0] and numeros[1], (premier, second)
    assert numeros[0][1] == datetime.now(UTC).date().isoformat()
    assert [numeros[0][2], numeros[1][2]] == ["1", "2"]
    assert cas(projet, premier)["sources"] == {"ventes": empreinte(projet)}
    assert cas(projet, premier)["motif"] == "chiffres"
    assert (projet.dossier / second).is_file()

    bas = {"avis": "bas", "motif": "Total faux", "message": "m1", "cible": "reponse"}
    evenement = evenement_note(projet, "avis", bas, fil="fil-4")
    sortie = agir(projet.racine, action="exporter_cas", projet=projet.id, evenement=evenement)
    assert sortie["ok"] is True, sortie
    assert RE_CAS.fullmatch(sortie["resultat"])
    assert cas(projet, sortie["resultat"])["motif"] == "Total faux"


def test_exporter_cas_refuse_un_evenement_d_un_autre_type_et_n_ecrit_rien(projet):
    # Bug attrapé : tout événement exportable (un avis haut n'est pas un cas), fichier vide écrit
    # avant le refus, ou refus de la fonction non rendu comme un refus de l'action.
    haut = {"avis": "haut", "motif": "", "message": "m1", "cible": "reponse"}
    for type_, details in (
        ("requete", {"analyse": "a1", "avertissements": []}),
        ("support", detail_support(0)),
        ("avis", haut),
    ):
        evenement = evenement_note(projet, type_, details)
        with pytest.raises(ErreurProjet):
            journal.exporter_cas(projet.racine, projet.id, evenement)
        sortie = agir(projet.racine, action="exporter_cas", projet=projet.id, evenement=evenement)
        assert sortie["ok"] is False and sortie["erreur"]

    assert not (projet.dossier / "cas").exists() or list((projet.dossier / "cas").iterdir()) == []


def test_sur_un_support_publie_l_avis_et_le_cas_gardent_la_version_et_sa_demande(publie):
    # Bug attrapé : l'avis sur un support perd quel support et quelle version il vise, ou le cas
    # d'un texte réécrit n'a pas la demande de sa version (pas rejouable).
    sortie = avis(
        publie.racine, avis="bas", motif="Titre faux", cible="support", support=SUPPORT, version=1
    )
    assert sortie["ok"] is True, sortie
    (evenement,) = publie.evenements()
    assert evenement["details"]["cible"] == "support"
    assert (evenement["details"]["support"], evenement["details"]["version"]) == (SUPPORT, 1)

    texte = [{"chemin": COMMENTAIRE, "texte": "Quimperlé garde la tête."}]
    supports.modifier_textes(publie.racine, publie.id, SUPPORT, 1, texte)
    derniers = journal.lire(publie.racine, publie.id)["derniers"]
    (reecrit,) = [e for e in derniers if e["type"] == "texte_reecrit"]
    version = reecrit["details"]["version"]
    chemin_rejeu = publie.dossier / "supports" / SUPPORT / f"v{version}" / "rejeu.json"

    chemin = journal.exporter_cas(publie.racine, publie.id, reecrit)

    rejeu = json.loads(chemin_rejeu.read_text(encoding="utf-8"))
    assert cas(publie, chemin)["demande"] == rejeu["demande"]
    assert cas(publie, chemin)["sources"] == {"ventes": empreinte(publie)}


# --- Le journal ne part pas dans les traces ------------------------------------------------------


def avis_bas(p: Projet) -> None:
    entree = {
        "avis": "bas",
        "motif": SECRET,
        "cible": "reponse",
        "message": "run-123",
        "fil": "fil-1",
    }
    sortie = agir(p.racine, action="donner_avis", projet=p.id, **entree)
    assert sortie["ok"] is True, sortie


def test_les_derniers_evenements_de_lire_journal_ne_partent_pas_dans_la_trace(projet):
    # Bug attrapé : les 50 derniers événements de `lire_journal` (dont le motif d'un avis) sont
    # dans la sortie tracée : le journal quitte le poste. Les compteurs, eux, restent lisibles.
    avis_bas(projet)
    journal.noter(projet.dossier, "refus_support", {"motif": "chiffres", "regles": []})

    sortie = agir(projet.racine, action="lire_journal", projet=projet.id)

    assert sortie["ok"] is True, sortie
    masquee = traces.masquer(sortie)
    trace = en_texte(masquee)
    for contenu in (SECRET, "run-123", "fil-1", "refus_support", "chiffres"):
        assert contenu not in trace, contenu
    assert masquee["resultat"]["depuis_le_debut"] == sortie["resultat"]["depuis_le_debut"]
    assert masquee["resultat"]["depuis_le_debut"]["avis_bas"] == 1


def test_l_evenement_passe_a_exporter_cas_ne_part_pas_dans_la_trace(projet):
    # Bug attrapé : l'`evenement` d'`exporter_cas` (motif de l'avis compris) est dans l'entrée
    # tracée.
    avis_bas(projet)
    lu = agir(projet.racine, action="lire_journal", projet=projet.id)["resultat"]
    evenement = next(e for e in lu["derniers"] if e["type"] == "avis")
    entree = {"action": "exporter_cas", "projet": projet.id, "evenement": evenement}

    sortie = agir(projet.racine, **entree)

    assert sortie["ok"] is True, sortie
    for trace in (en_texte(traces.masquer(entree)), en_texte(traces.masquer(sortie))):
        for contenu in (SECRET, "run-123", "fil-1"):
            assert contenu not in trace, contenu


def test_les_ecarts_de_lire_decisions_jev_ne_partent_pas_dans_la_trace(projet):
    # Bug attrapé : `lire_decisions_jev` rend des écarts tirés du journal (qui ne quitte pas le
    # poste), en clair dans la trace LangSmith.
    marqueur = "reponse-ecart-qzx9"
    details = {"decision": "role", "cible": "colonne-qzx9", "reponse": marqueur, "code": "mesure"}
    journal.noter(projet.dossier, "jev", {**details, "probabilite": 0.81})

    sortie = agir(projet.racine, action="lire_decisions_jev", projet=projet.id)

    assert sortie["ok"] is True, sortie
    assert marqueur in en_texte(sortie)
    masquee = traces.masquer(sortie)
    assert marqueur not in en_texte(masquee)
    assert "colonne-qzx9" not in en_texte(masquee)
    assert masquee["resultat"]["role"]["reponses"] == 1


# --- Décisions Jev -------------------------------------------------------------------------------


def jev(decision: str, cible: str, reponse: Any, probabilite: float, code: Any) -> dict[str, Any]:
    return {
        "decision": decision,
        "cible": cible,
        "reponse": reponse,
        "probabilite": probabilite,
        "code": code,
    }


def test_lire_decisions_jev_rend_accords_et_ecarts_d_un_journal_ecrit_a_la_main(projet):
    # Bug attrapé : événements hors `jev` comptés, accords confondus avec des écarts, part mal
    # calculée, ou cible/réponse/probabilité manquantes dans la liste des écarts.
    ecrire_jev(
        projet.dossier,
        [
            {"type": "requete", "analyse": "a1", "avertissements": []},
            {"type": "note", "decision": "approuvee"},
            jev("sensible", "ville", False, 0.12, False),
            jev("sensible", "region", False, 0.08, False),
            jev("sensible", "contact", True, 0.91, False),
            jev("role", "volume", "mesure", 0.89, "mesure"),
            jev("role", "lot", "identifiant", 0.84, "mesure"),
            jev("nature", "message", "support", 0.92, "support"),
            jev("nature", "message", "question", 0.88, "support"),
            jev("skill", "message", "bilan", 0.81, "aucun"),
        ],
    )

    sortie = agir(projet.racine, action="lire_decisions_jev", projet=projet.id)
    assert sortie["ok"] is True, sortie
    lu = sortie["resultat"]

    assert lu["sensible"]["reponses"] == 3
    assert lu["sensible"]["part_accords"] == pytest.approx(2 / 3)
    assert lu["sensible"]["ecarts"] == [
        {"cible": "contact", "reponse": True, "probabilite": pytest.approx(0.91)}
    ]
    assert lu["role"]["reponses"] == 2
    assert lu["role"]["part_accords"] == pytest.approx(0.5)
    assert lu["role"]["ecarts"] == [
        {"cible": "lot", "reponse": "identifiant", "probabilite": pytest.approx(0.84)}
    ]
    assert lu["nature"]["reponses"] == 2
    assert lu["nature"]["part_accords"] == pytest.approx(0.5)
    assert lu["nature"]["ecarts"] == [
        {"cible": "message", "reponse": "question", "probabilite": pytest.approx(0.88)}
    ]
    assert lu["skill"]["reponses"] == 1
    assert lu["skill"]["part_accords"] == pytest.approx(0.0)
    assert lu["skill"]["ecarts"] == [
        {"cible": "message", "reponse": "bilan", "probabilite": pytest.approx(0.81)}
    ]


def test_l_accord_de_nature_est_binaire_et_celui_de_la_composition_est_l_egalite(projet):
    # Bug attrapé : « question » contre « autre » compté comme un écart (le code ne distingue
    # que « support » du reste), « support » contre « autre » compté comme un accord, ou la
    # composition (spec 56) absente des décisions ou comptée à l'envers.
    mois = "sections[0].diapositives[1].graphiques[0]"
    ecrire_jev(
        projet.dossier,
        [
            jev("nature", "message", "question", 0.9, "autre"),
            jev("nature", "message", "analyse", 0.9, "autre"),
            jev("nature", "message", "support", 0.9, "support"),
            jev("nature", "message", "retouche", 0.9, "support"),
            jev("nature", "message", "support", 0.9, "autre"),
            jev("nature", "message", "question", 0.9, "support"),
            jev("composition", mois, "courbe", 0.9, "courbe"),
            jev("composition", mois, "barres", 0.7, "courbe"),
        ],
    )

    lu = agir(projet.racine, action="lire_decisions_jev", projet=projet.id)["resultat"]

    assert lu["nature"]["reponses"] == 6
    assert lu["nature"]["part_accords"] == pytest.approx(4 / 6)
    assert [e["reponse"] for e in lu["nature"]["ecarts"]] == ["question", "support"]
    assert lu["composition"]["reponses"] == 2
    assert lu["composition"]["part_accords"] == pytest.approx(0.5)
    assert lu["composition"]["ecarts"] == [
        {"cible": mois, "reponse": "barres", "probabilite": pytest.approx(0.7)}
    ]
