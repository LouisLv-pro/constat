"""Spec 112, « Jev, deux décisions, à la création seulement » : la forme d'une vignette et la trame de la
demande. Jev est remplacé, le modèle aussi ; ni réseau ni clé.

Hypothèses de ces tests, au-delà de la spec :
- le classifieur est celui de `build_agent`, comme pour les supports : `composer` n'en dit rien au contrat ;
- la question de la trame s'appelle `trame` dans la batterie du tour, dans `decisions_du_tour` et au
  journal, comme `nature` ou `skill` ; ses options sont les ids des trames permises et `aucune` ;
- le choix d'une forme est noté au journal comme celui d'un support (décision `composition`, spec 56) ;
- quand l'utilisateur nomme une forme dans sa demande, aucune vignette de l'appel n'est posée à Jev.

Le projet et les aides sont ceux de `test_spec_112_agent.py`, chargés par chemin (mode importlib).
"""

import asyncio
import importlib.util
import json
import sys
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_typesafe import ChoiceAnswer, ClassifierResponse, NoulAnswer
from langchain_typesafe.client import TypeSafeAPIConnectionError
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, projets, rendu, requetes
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

_CHEMIN = Path(__file__).with_name("test_spec_112_agent.py")
_spec = importlib.util.spec_from_file_location("t112_aides_jev", _CHEMIN)
assert _spec is not None and _spec.loader is not None
t: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["t112_aides_jev"] = t
_spec.loader.exec_module(t)

base_figee, p = t.base_figee, t.p  # les fixtures du projet

PAR_PRODUIT = t.vignette("par-produit", "Montant par produit")
# Ce que dessine la règle du moteur, et ce que répond le faux Jev.
REGLE = {"Montant par zone": "barres", "Montant par mois": "courbe"}
CHOIX = {"Montant par zone": "barres_classees", "Montant par mois": "barres"}


# --- Jev et le modèle, remplacés ---------------------------------------------------------------------


def cle(texte: str) -> str:
    """Un id ou un nom de trame, comparable : `Suivi mensuel` et `suivi_mensuel`."""
    decompose = unicodedata.normalize("NFD", texte.casefold())
    mots = "".join(c if c.isalnum() else " " for c in decompose if not unicodedata.combining(c))
    return " ".join(mots.split())


class FauxJev(Runnable[dict, ClassifierResponse]):
    """À une question de forme, la première de `formes` qui est permise ; à celle de la trame,
    `trame` ; dans le sujet, et non à tout le reste. Garde chaque requête."""

    def __init__(
        self,
        formes: Sequence[str] = ("barres_classees", "barres"),
        trame: str = "aucune",
        confiance: float = 0.9,
        erreur: Exception | None = None,
    ) -> None:
        self.formes, self.trame = tuple(formes), trame
        self.confiance, self.erreur = confiance, erreur
        self.requetes: list[dict[str, Any]] = []

    def requetes_de_formes(self) -> list[dict[str, Any]]:
        """Celles qui portent au moins une question de forme."""
        return [
            r
            for r in self.requetes
            if any(set(options(q)) <= set(rendu.COMPOSITIONS) for q in choix(r))
        ]

    def options_de_formes(self) -> list[set[str]]:
        """Les options de chaque question de forme, toutes requêtes confondues."""
        return [set(options(q)) for r in self.requetes_de_formes() for q in choix(r)]

    def questions_de_trame(self) -> list[Any]:
        return [r["questions"]["trame"] for r in self.requetes if "trame" in r["questions"]]

    def _repondre(self, id_question: str, question: Any) -> Any:
        if question.type == "noul":
            return NoulAnswer(type="noul", noul=0.9 if id_question == "perimetre" else 0.05)
        proposees = options(question)
        voulues = [cle(self.trame)] if id_question == "trame" else [cle(f) for f in self.formes]
        permises = [o for v in voulues for o in proposees if cle(o) == v]
        assert permises, f"{voulues} absent des options {proposees}"
        reste = (1 - self.confiance) / max(len(proposees) - 1, 1)
        return ChoiceAnswer(
            type="choice",
            choice=permises[0],
            probabilities={o: self.confiance if o == permises[0] else reste for o in proposees},
            confidence=self.confiance,
        )

    def invoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        self.requetes.append(input)
        if self.erreur is not None:
            raise self.erreur
        reponses = {i: self._repondre(i, q) for i, q in input["questions"].items()}
        return ClassifierResponse(model="faux-jev-112", answers=reponses)

    async def ainvoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        return self.invoke(input, config, **kwargs)


def choix(requete: dict[str, Any]) -> list[Any]:
    return [q for q in requete["questions"].values() if q.type == "choice"]


def options(question: Any) -> list[str]:
    return list(question.criteria)


def en_panne() -> FauxJev:
    return FauxJev(erreur=TypeSafeAPIConnectionError("TypeSafe injoignable"))


def texte_de(requetes: Any) -> str:
    """Tout ce qui part chez Jev, consignes et options comprises."""
    return json.dumps(
        requetes,
        ensure_ascii=False,
        default=lambda o: o.model_dump() if hasattr(o, "model_dump") else str(o),
    )


class Echange(NamedTuple):
    etat: dict[str, Any]
    queue: str


Mener = Callable[..., Echange]


@pytest.fixture
def mener(p: Any, faux_modele: Any) -> Mener:
    """`mener(jev, message(...), texte="...")` : un tour complet ; rend l'état et la queue du tour."""
    reprise = InMemorySaver()

    def tour(
        jev: FauxJev | None,
        *messages: AIMessage,
        texte: str = "Fais ce qu'on a dit.",
        nom: str = "fil-jev",
        asynchrone: bool = False,
        **etat: Any,
    ) -> Echange:
        modele = faux_modele(*messages, AIMessage(content="Voici."))
        agent = build_agent(modele, reprise, racine=p.racine, classifieur=jev)
        demande = t.entree(p, texte, **etat)
        if asynchrone:
            final = asyncio.run(agent.ainvoke(demande, t.fil(nom)))
        else:
            final = agent.invoke(demande, t.fil(nom))
        (queue,) = [
            str(m.content) for m in modele.recus[0] if str(m.content).startswith(t.OUVERTURE_QUEUE)
        ]
        return Echange(final, queue)

    return tour


@pytest.fixture(autouse=True)
def reglages(monkeypatch: pytest.MonkeyPatch) -> None:
    """La forme en `actif`, comme dans `langgraph.json` ; la trame coupée, sauf dans ses tests."""
    monkeypatch.setattr(config, "DECISIONS_ACTIVES", True)
    monkeypatch.setattr(config, "SEUIL_HORS_SUJET", 0.15)
    monkeypatch.setattr(config, "MIN_CARACTERES_GARDE", 12)
    monkeypatch.setattr(config, "JEV_COMPOSITION", "actif")
    monkeypatch.setattr(config, "SEUIL_JEV_COMPOSITION", 0.6)
    monkeypatch.setattr(config, "JEV_TRAME", "coupe", raising=False)
    monkeypatch.setattr(config, "SEUIL_JEV_TRAME", 0.6, raising=False)


def rendre_sensible(p: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Un projet sensible, avec un modèle local et sans traces : l'agent peut lui répondre."""
    for variable in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        monkeypatch.delenv(variable, raising=False)
    connexion = {
        "nom": "local",
        "adresse": "http://localhost:11434/v1",
        "modeles": [{"id": "essai", "nom": "Essai", "outils": True}],
    }
    (p.racine / "connexions.json").write_text(json.dumps([connexion]), encoding="utf-8")
    monkeypatch.setattr(config, "MODEL", "local:essai")
    projets.definir_sensibilite(p.racine, p.id, True)


def compose(onglets: Any, **facultatifs: Any) -> AIMessage:
    return t.message(v1=t.composer("Suivi", onglets, **facultatifs))


def formes(p: Any, tableau: str) -> dict[str, str]:
    """La forme dessinée de chaque vignette, par titre, tous onglets confondus."""
    return {
        v["titre"]: v["graphique"]["composition"]
        for vignettes in p.vignettes(tableau).values()
        for v in vignettes
    }


def journal_jev(p: Any, decision: str) -> list[dict[str, Any]]:
    fichier = p.dossier / "journal.jsonl"
    lignes = fichier.read_text("utf-8").splitlines() if fichier.exists() else []
    evenements = [json.loads(ligne) for ligne in lignes if ligne]
    return [
        e["details"]
        for e in evenements
        if e["type"] == "jev" and e["details"]["decision"] == decision
    ]


# --- La forme d'une vignette ---------------------------------------------------------------------------


def test_la_forme_choisie_par_jev_est_gardee_dans_la_definition_et_dessinee(
    p: Any, mener: Mener
) -> None:
    # Bug attrapé : la réponse de Jev lue mais jamais écrite, donc perdue à la première lecture ; ou une
    # requête par vignette, qui fait attendre autant de fois le service.
    jev = FauxJev()
    etat = mener(jev, compose(t.ZONES_ET_MOIS)).etat

    tableau = t.reference(etat)["tableau"]
    assert formes(p, tableau) == CHOIX
    definition = (p.dossier / t.DOSSIER / tableau / "v1.json").read_text("utf-8")
    assert all(f'"{forme}"' in definition for forme in CHOIX.values())
    assert len(jev.requetes_de_formes()) == 1
    assert len(jev.options_de_formes()) == 2


def test_jev_choisit_parmi_les_graphiques_que_la_regle_permet_et_jamais_un_tableau(
    p: Any, mener: Mener
) -> None:
    # Bug attrapé : les dix-neuf compositions proposées, dont des impossibles ; ou `tableau`, qui
    # remplacerait un graphique valable.
    jev = FauxJev()
    etat = mener(jev, compose([t.ZONES_ET_MOIS[1]])).etat

    (reference,) = etat["tableaux_de_bord"].values()
    (vignette,) = p.lire(reference["tableau"])["vignettes"]
    permises = set(vignette["graphique"]["candidates"]) - {"tableau"}
    assert len(permises) >= 2 and permises < set(rendu.COMPOSITIONS)
    assert jev.options_de_formes() == [permises]


@pytest.mark.parametrize(
    ("cas", "requetes_attendues"),
    [
        ("confiance-basse", 1),
        ("panne", 1),
        ("ombre", 1),
        ("coupe", 0),
        ("projet-sensible", 0),
        ("sans-cle", 0),
    ],
)
def test_sans_reponse_sure_de_jev_la_regle_du_moteur_reste_sans_un_mot(
    p: Any,
    mener: Mener,
    monkeypatch: pytest.MonkeyPatch,
    cas: str,
    requetes_attendues: int,
) -> None:
    # Bug attrapé : une panne de Jev qui refuse le tableau ou s'affiche dans la réponse, un choix hésitant
    # appliqué quand même, ou les titres d'un projet sensible envoyés à un service externe.
    jev = {"confiance-basse": FauxJev(confiance=0.5), "panne": en_panne()}.get(cas, FauxJev())
    if cas in ("ombre", "coupe"):
        monkeypatch.setattr(config, "JEV_COMPOSITION", cas)
    if cas == "projet-sensible":
        rendre_sensible(p, monkeypatch)

    etat = mener(None if cas == "sans-cle" else jev, compose(t.ZONES_ET_MOIS)).etat

    assert formes(p, t.reference(etat)["tableau"]) == REGLE
    assert "jev" not in str(t.retour(etat).content).casefold()
    assert len(jev.requetes_de_formes()) == requetes_attendues


@pytest.mark.parametrize("cas", ["forme-demandee", "un-seul-graphique", "valeur-sensible"])
def test_une_vignette_sans_choix_a_faire_ou_confidentielle_n_est_pas_posee_a_jev(
    p: Any, mener: Mener, cas: str
) -> None:
    # Bug attrapé : la forme voulue par l'agent remplacée par celle de Jev, une question à une seule
    # réponse, ou le nom d'un client sensible, lu dans un titre, envoyé à un service externe. L'autre
    # vignette du même appel, elle, est bien posée.
    ecartee = {
        "forme-demandee": t.vignette("mensuel", "Montant par mois", forme="courbe"),
        "un-seul-graphique": t.vignette("total", "Montant total"),
        "valeur-sensible": t.vignette("mensuel", "Montant de Nordqx par mois"),
    }[cas]
    total = "SELECT sum(montant) AS montant FROM ventes"
    assert requetes.interroger(p.racine, p.id, total, "total", "Total").ok
    if cas == "valeur-sensible":
        p.marquer_sensible("zone")
    jev = FauxJev()

    etat = mener(
        jev, compose([t.onglet("Tout", ecartee, PAR_PRODUIT)]), analyses=[*t.ANALYSES, "total"]
    ).etat

    assert len(jev.options_de_formes()) == 1
    envoye = texte_de(jev.requetes_de_formes())
    assert "Montant par produit" in envoye
    assert ecartee["titre"] not in envoye
    assert "Nordqx" not in envoye
    lues = p.vignettes(t.reference(etat)["tableau"])["Tout"]
    dessinees = [v["graphique"]["composition"] for v in lues]
    assert dessinees[0] == ("chiffre_cle" if cas == "un-seul-graphique" else "courbe")
    assert dessinees[1] == "barres_classees"


def test_une_forme_nommee_par_l_utilisateur_n_est_pas_soumise_a_jev(mener: Mener) -> None:
    # Bug attrapé : l'agent oublie `forme` et Jev décide à la place de l'utilisateur, qui l'a dite. Ou, à
    # l'inverse, « tableau de bord » lu par `forme_dans_message` comme la forme `tableau` : Jev n'est
    # alors plus jamais consulté.
    onglets = [t.ZONES_ET_MOIS[1]]
    muet, nomme = FauxJev(), FauxJev()
    muette = mener(muet, compose(onglets), texte="Un tableau de bord du montant par mois.", nom="a")
    nommee = mener(
        nomme, compose(onglets), texte="Un tableau de bord, le montant par mois en barres.", nom="b"
    )

    assert [t.retour(e.etat).status for e in (muette, nommee)] == ["success", "success"]
    assert len(muet.requetes_de_formes()) == 1
    assert nomme.requetes_de_formes() == []


@pytest.mark.parametrize(
    "repondu", [True, False], ids=["jev-avait-choisi", "la-regle-avait-choisi"]
)
def test_une_vignette_gardee_par_son_id_garde_sa_forme_sans_etre_reposee(
    p: Any, mener: Mener, repondu: bool
) -> None:
    # Bug attrapé : ajouter une vignette fait rejuger toutes les autres, et une courbe devient des barres
    # sans que personne ne l'ait demandé. Même quand Jev n'avait rien pu dire à la création.
    premier = FauxJev() if repondu else en_panne()
    avant = t.reference(mener(premier, compose(t.ZONES_ET_MOIS)).etat)["tableau"]
    autre_avis = FauxJev(formes=("anneau", "aire", "kpi_tendance"))
    gardees = t.onglet("Tout", {"vignette": "v1"}, {"vignette": "v2"}, PAR_PRODUIT)

    etat = mener(autre_avis, compose([gardees], tableau=avant), nom="suite").etat

    assert t.reference(etat)["version"] == 2
    assert len(autre_avis.options_de_formes()) == 1
    assert "Montant par produit" in texte_de(autre_avis.requetes_de_formes())
    gardes = CHOIX if repondu else REGLE
    assert formes(p, avant) == {**gardes, "Montant par produit": "anneau"}


def test_jev_ne_recoit_ni_valeur_de_cellule_ni_donnee_dans_sa_consigne(mener: Mener) -> None:
    # Bug attrapé : le titre envoyé tel quel (une zone y est nommée), un aperçu des lignes joint à la
    # question, ou le titre glissé dans la consigne, où il serait lu comme un ordre.
    jev = FauxJev()
    vignette = t.vignette("par-zone", "Montant, dont Nordqx")
    etat = mener(jev, compose([t.onglet("Zones", vignette)])).etat

    assert t.retour(etat).status == "success"
    (requete,) = jev.requetes_de_formes()
    assert t.fuites(texte_de(requete)) == []
    assert "Montant, dont" in texte_de(requete)
    assert "Montant, dont" not in texte_de(choix(requete))


@pytest.mark.parametrize("mode", ["ombre", "actif"])
def test_le_choix_d_une_forme_est_note_au_journal_sans_titre_ni_valeur(
    p: Any, mener: Mener, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    # Bug attrapé : rien au journal, donc aucun moyen de comparer Jev à la règle ; ou le titre écrit
    # avec le choix.
    monkeypatch.setattr(config, "JEV_COMPOSITION", mode)
    vignette = t.vignette("par-zone", "Montant, dont Nordqx")

    assert t.reference(mener(FauxJev(), compose([t.onglet("Zones", vignette)])).etat)

    (note,) = journal_jev(p, "composition")
    assert (note["reponse"], note["code"]) == ("barres_classees", "barres")
    assert note["probabilite"] == pytest.approx(0.9)
    assert "Montant" not in json.dumps(note, ensure_ascii=False)
    assert t.fuites(note) == []


def test_aucune_lecture_ni_aucun_geste_sur_un_tableau_ne_consulte_jev(p: Any, mener: Mener) -> None:
    # Bug attrapé : la forme redemandée à chaque clic sur un filtre : elle change sous les yeux de
    # l'utilisateur, et chaque lecture attend un service externe.
    jev = FauxJev()
    etat = mener(jev, compose(t.ZONES_ET_MOIS, filtres=t.FILTRES)).etat
    tableau = t.reference(etat)["tableau"]
    lu = p.lire(tableau)
    premier, second = (o["id"] for o in lu["onglets"])
    secteur = lu["filtres"][0]["id"]
    consultations = len(jev.requetes)

    def agir(action: str, **arguments: Any) -> None:
        demande: Any = {"action": action, "projet": p.id, "tableau": tableau, **arguments}
        sortie = build_graphe_projet(p.racine, classifieur=jev).invoke(demande)
        assert sortie["ok"] is True, sortie
        assert len(jev.requetes) == consultations, action
        assert formes(p, tableau) == CHOIX, action

    agir("lire_tableau_de_bord", onglet=second)
    agir("lire_tableau_de_bord", filtres={secteur: {"valeurs": ["Nordqx", "Sudqx"]}})
    agir("grille_tableau_de_bord", onglet=premier, grille="deux_colonnes")
    agir("retablir_tableau_de_bord", version=1)
    p.deposer(t.VENTES, [(*li[:3], li[3] + 7000003, li[4]) for li in t.LIGNES])
    agir("lire_tableau_de_bord")


# --- La trame de la demande ----------------------------------------------------------------------------

DEMANDE = "Fais-moi un tableau de bord des montants."


@pytest.fixture
def trame_active(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_TRAME", "actif", raising=False)


def test_la_trame_par_jev_est_en_ombre_tant_qu_on_ne_change_pas_le_reglage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Bug attrapé : `actif` écrit comme défaut du code, donc aussi dans les tests et le bac ; ou la variable
    # d'environnement qui n'est lue par personne.
    spec = importlib.util.spec_from_file_location("config_jev_112", config.__file__)
    assert spec is not None and spec.loader is not None
    lus = []
    for valeur in (None, "actif"):
        monkeypatch.delenv("CONSTAT_JEV_TRAME", raising=False)
        if valeur:
            monkeypatch.setenv("CONSTAT_JEV_TRAME", valeur)
        copie = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(copie)
        lus.append(vars(copie).get("JEV_TRAME"))

    assert lus == ["ombre", "actif"]
    serveur = Path(__file__).parents[2] / "langgraph.json"
    # Activée par le réglage du serveur seulement : eval à 10 sur 10.
    assert json.loads(serveur.read_text("utf-8"))["env"].get("CONSTAT_JEV_TRAME") == "actif"


@pytest.mark.parametrize("asynchrone", [False, True], ids=["sync", "async"])
def test_en_actif_la_trame_choisie_par_jev_arrive_en_entier_a_la_place_des_douze(
    p: Any, mener: Mener, trame_active: None, asynchrone: bool
) -> None:
    # Bug attrapé : la réponse lue mais jamais montrée au modèle, seul son nom écrit, la liste des douze
    # laissée à côté ; ou l'effet absent du chemin async, celui du serveur.
    (palmares,) = [x for x in t.trames_de(p) if x["nom"] == "Palmarès"]
    jev = FauxJev(trame="Palmarès")

    queue = t.plat(mener(jev, texte=DEMANDE, asynchrone=asynchrone).queue)

    montres = [v["montre"] for o in palmares["onglets"] for v in o["vignettes"]]
    attendus = [*(o["titre"] for o in palmares["onglets"]), *montres, *palmares["filtres"]]
    assert [x for x in attendus if t.plat(x) not in queue] == []
    assert "Palmarès" in queue
    assert [nom for nom in t.SUIVIS if nom in queue] == []


@pytest.mark.parametrize(
    "cas", ["ombre", "coupe", "aucune", "sous-le-seuil", "panne", "projet-sensible"]
)
def test_sans_trame_sure_de_jev_la_queue_du_tour_est_la_meme_que_sans_lui(
    p: Any, mener: Mener, monkeypatch: pytest.MonkeyPatch, trame_active: None, cas: str
) -> None:
    # Bug attrapé : un effet en mode ombre, « aucune » lue comme une trame, la queue vide quand Jev ne
    # répond pas, ou la demande d'un projet sensible envoyée chez lui.
    jev = {
        "aucune": FauxJev(trame="aucune", confiance=0.99),
        "sous-le-seuil": FauxJev(trame="Palmarès", confiance=0.59),
        "panne": en_panne(),
    }.get(cas, FauxJev(trame="Palmarès"))
    if cas in ("ombre", "coupe"):
        monkeypatch.setattr(config, "JEV_TRAME", cas, raising=False)
    if cas == "projet-sensible":
        rendre_sensible(p, monkeypatch)

    temoin = mener(None, texte=DEMANDE, nom="sans-jev").queue
    queue = mener(jev, texte=DEMANDE, nom="avec-jev").queue

    assert len(t.lignes_de_trames(p, temoin)) == 12
    assert queue == temoin
    assert len(jev.questions_de_trame()) == (0 if cas in ("coupe", "projet-sensible") else 1)
    assert len(jev.requetes) == (0 if cas == "projet-sensible" else 1)


def test_en_ombre_la_reponse_est_au_journal_et_dans_l_etat_sans_la_demande(
    p: Any, mener: Mener, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : l'ombre sans trace, donc rien pour décider de passer à `actif` ; ou la demande de
    # l'utilisateur recopiée dans le journal.
    monkeypatch.setattr(config, "JEV_TRAME", "ombre", raising=False)
    jev = FauxJev(trame="Palmarès", confiance=0.8)

    etat = mener(jev, texte=f"{DEMANDE[:-1]} marqueur-qzx.").etat

    (note,) = journal_jev(p, "trame")
    assert cle(str(note["reponse"])) == "palmares"
    assert note["probabilite"] == pytest.approx(0.8)
    lue = etat["decisions_du_tour"]["trame"]
    assert (lue["mode"], cle(lue["reponse"])) == ("ombre", "palmares")
    assert "marqueur-qzx" not in (p.dossier / "journal.jsonl").read_text("utf-8")


@pytest.mark.parametrize("cas", ["trame-nommee", "tableau-ouvert", "autre-demande"])
def test_jev_n_est_pas_interroge_sur_la_trame_quand_elle_est_connue_ou_sans_objet(
    p: Any, mener: Mener, trame_active: None, cas: str
) -> None:
    # Bug attrapé : la trame que l'utilisateur a nommée remplacée par celle de Jev, une trame imposée
    # pendant qu'on retouche un tableau ouvert, ou une question de plus à chaque message.
    demande = {
        "trame-nommee": "Crée un tableau de bord avec la trame Suivi mensuel.",
        "tableau-ouvert": "Ajoute un onglet Produits à ce tableau de bord.",
        "autre-demande": "Quel est le montant total des ventes ?",
    }[cas]
    ouvert = None
    if cas == "tableau-ouvert":
        ouvert = t.reference(mener(None, compose(t.ZONES_ET_MOIS), nom="ailleurs").etat)["tableau"]
    jev = FauxJev(trame="Palmarès")
    mener(jev, texte=DEMANDE, nom="temoin")
    assert len(jev.questions_de_trame()) == 1  # témoin : cette demande-là pose la question

    sans = mener(None, texte=demande, nom="sans-jev", tableau_ouvert=ouvert).queue
    avec = mener(jev, texte=demande, nom="avec-jev", tableau_ouvert=ouvert).queue

    assert len(jev.questions_de_trame()) == 1
    assert avec == sans


def test_jev_ne_choisit_que_parmi_les_trames_permises_et_aucune(
    p: Any, mener: Mener, trame_active: None
) -> None:
    # Bug attrapé : les trente-six trames proposées, et un suivi mensuel choisi pour un fichier sans date.
    p.deposer(t.VENTES[1:4], [li[1:4] for li in t.LIGNES])
    permises = {cle(x["id"]) for x in t.trames_de(p) if x["possible"]}
    jev = FauxJev(trame="aucune")

    mener(jev, texte=DEMANDE, analyses=())

    (question,) = jev.questions_de_trame()
    assert cle("suivi_mensuel") not in permises
    assert {cle(o) for o in options(question)} == {*permises, "aucune"}
