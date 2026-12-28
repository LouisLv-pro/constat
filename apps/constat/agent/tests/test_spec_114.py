"""Spec 114 (une information déjà enregistrée ne l'est pas deux fois), décision 0040 : doublons certains
refusés par le code, notes et événements proches jugés par Jev, carte pour une contradiction.
Par l'agent (`build_agent`), avec un faux modèle et un faux classifieur : ni réseau ni clé."""

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_typesafe import ChoiceAnswer, ClassifierResponse, NoulAnswer
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from constat import config, decisions, enregistrements, evenements, journal, projets
from constat.graph import build_agent

UNITE = "- 2026-11-02 : Arrondir à l'unité."
MONTANTS = "- 2026-11-03 : Montants en k€."
PANNE = {
    "debut": "2026-03-12",
    "fin": "2026-03-13",
    "titre": "Panne de paiement",
    "description": "Prestataire coupé.",
    "mesures": ["ventes.ca"],
}
FIL: RunnableConfig = {"configurable": {"thread_id": "fil-114"}}


class FauxJev(Runnable[dict, ClassifierResponse]):
    """Répond `relation` pour l'élément existant dont le texte contient `vise`, `autre` sinon."""

    def __init__(
        self,
        relation: str = "autre",
        vise: str = "",
        confiance: float = 0.95,
        erreur: Exception | None = None,
    ) -> None:
        self.relation, self.vise, self.confiance, self.erreur = relation, vise, confiance, erreur
        self.comparaisons: list[dict[str, Any]] = []

    def invoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        questions = input["questions"]
        if not any(q.startswith("doublon_") for q in questions):  # garde de périmètre
            nouls: dict[str, Any] = {i: NoulAnswer(type="noul", noul=0.9) for i in questions}
            return ClassifierResponse(model="faux-jev-114", answers=nouls)
        self.comparaisons.append(input)
        if self.erreur is not None:
            raise self.erreur
        reponses = {}
        for element in input["state"]["existants"]:
            choix = self.relation if self.vise in element["texte"] else "autre"
            confiance = self.confiance if choix != "autre" else 0.9
            reste = {r: (1 - confiance) / 2 for r in decisions.CRITERES_DOUBLON if r != choix}
            reponses[f"doublon_{element['numero']}"] = ChoiceAnswer(
                type="choice",
                choice=choix,
                probabilities={choix: confiance, **reste},
                confidence=confiance,
            )
        return ClassifierResponse(model="faux-jev-114", answers=reponses)

    async def ainvoke(
        self, input: dict, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        return self.invoke(input, config, **kwargs)


@pytest.fixture(autouse=True)
def jev_actif(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_DOUBLON", "actif")


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def projet(racine: Path) -> str:
    """Deux notes, un événement et un terme qui a un synonyme."""
    id_projet = projets.creer_projet(racine, "Ventes")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", b"ville,ca\nParis,100\nLyon,80\n")
    projets.definir_memoire(racine, id_projet, f"{UNITE}\n{MONTANTS}\n")
    evenements.definir(racine, id_projet, [PANNE])
    terme = {"terme": "Ville active", "definition": "45 commandes.", "synonymes": ["ville vivante"]}
    projets.definir_termes(racine, id_projet, [terme])
    return id_projet


def note(texte: str) -> AIMessage:
    return appel("memoriser", {"note": texte})


def evenement(**contenu: Any) -> AIMessage:
    return appel("enregistrer", {"objet": "evenement", "contenu": contenu})


_rang = iter(range(10**6))


def appel(nom: str, args: dict[str, Any]) -> AIMessage:
    demande = {"name": nom, "args": args, "id": f"a{next(_rang)}", "type": "tool_call"}
    return AIMessage(content="", tool_calls=[demande])


def agent_avec(faux_modele: Any, racine: Path, jev: Any, *reponses: Any) -> Any:
    return build_agent(faux_modele(*reponses), InMemorySaver(), racine=racine, classifieur=jev)


def demander(agent: Any, id_projet: str, texte: str = "Voici une information.") -> dict[str, Any]:
    return agent.invoke({"messages": [HumanMessage(texte)], "projet": id_projet}, FIL)


def dernier_retour(etat: dict[str, Any]) -> ToolMessage:
    return [m for m in etat["messages"] if isinstance(m, ToolMessage)][-1]


def cartes(agent: Any) -> int:
    return sum(len(i.value["action_requests"]) for i in agent.get_state(FIL).interrupts)


def decider(agent: Any, decision: str) -> dict[str, Any]:
    return agent.invoke(Command(resume={"decisions": [{"type": decision}]}), FIL)


def suivi(agent: Any) -> dict[str, Any]:
    return list(agent.get_state(FIL).values["enregistrements"].values())[-1]


def memoire(racine: Path, id_projet: str) -> list[str]:
    return projets.lire_memoire(racine, id_projet).splitlines()


# --- Doublons certains, par le code ---------------------------------------------------------------


@pytest.mark.parametrize("texte", ["Montants en k€.", "montants  en k€"])
def test_la_meme_note_un_autre_jour_est_refusee_sans_jev(faux_modele, racine, projet, texte):
    # Bug attrapé : la date entre dans la comparaison, la note redite est écrite une seconde fois.
    agent = agent_avec(faux_modele, racine, None, note(texte), "Déjà noté.")

    retour = dernier_retour(demander(agent, projet))

    assert memoire(racine, projet) == [UNITE, MONTANTS]
    assert retour.status == "error"
    assert "Montants en k€." in str(retour.content)


def test_une_note_differente_est_ecrite_sans_jev(faux_modele, racine, projet):
    # Bug attrapé : la comparaison trop large (début du texte, date seule) refuse une note neuve.
    agent = agent_avec(faux_modele, racine, None, note("Montants en k€ hors taxes."), "Noté.")

    demander(agent, projet)

    lignes = memoire(racine, projet)
    assert lignes[:2] == [UNITE, MONTANTS]
    assert lignes[2].endswith(" : Montants en k€ hors taxes.")


@pytest.mark.parametrize(
    "contenu",
    [
        pytest.param({"terme": "Ville vivante"}, id="nom-deja-synonyme"),
        pytest.param({"terme": "Cité", "synonymes": ["ville active"]}, id="synonyme-deja-terme"),
    ],
)
def test_un_terme_connu_sous_un_autre_nom_est_refuse_et_le_refus_le_nomme(racine, projet, contenu):
    # Bug attrapé : deux entrées du glossaire pour le même mot.
    contenu = {"definition": "Beaucoup de commandes.", **contenu}

    prevu = enregistrements.prevoir(racine, projet, "terme", contenu)

    assert prevu["nature"] == "refus"
    assert "« Ville active »" in prevu["raison"]


def test_completer_un_terme_qui_a_des_synonymes_reste_possible(racine, projet):
    # Bug attrapé : le terme se reconnaît lui-même comme doublon et ne se modifie plus.
    contenu = {"terme": "Ville active", "synonymes": ["ville vivante", "ville animée"]}

    assert enregistrements.prevoir(racine, projet, "terme", contenu)["nature"] == "modification"


# --- Informations proches, par Jev ------------------------------------------------------------------


def test_une_note_reformulee_n_est_pas_ecrite_et_le_modele_lit_l_existante(
    faux_modele, racine, projet
):
    # Bug attrapé : la reformulation écrite en double ; ou un refus muet, que l'agent ne peut pas dire.
    jev = FauxJev("meme", "k€")
    agent = agent_avec(faux_modele, racine, jev, note("Euros en milliers."), "C'est déjà noté.")

    retour = dernier_retour(demander(agent, projet))

    assert cartes(agent) == 0
    assert memoire(racine, projet) == [UNITE, MONTANTS]
    assert "Déjà enregistré : « Montants en k€. »" in str(retour.content)
    (envoi,) = jev.comparaisons
    assert envoi["state"]["nouvelle"] == "Euros en milliers."
    assert [e["texte"] for e in envoi["state"]["existants"]] == [
        "Arrondir à l'unité.",
        "Montants en k€.",
    ]


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_une_note_qui_en_contredit_une_autre_la_remplace_apres_accord(
    faux_modele, racine, projet, decision
):
    # Bug attrapé : la correction jetée comme un doublon, ou écrite à côté de la règle contraire ;
    # la mauvaise ligne remplacée ; une carte refusée qui écrit quand même.
    jev = FauxJev("contredit", "l'unité")
    agent = agent_avec(faux_modele, racine, jev, note("Arrondir à la dizaine."), "Fait.")
    demander(agent, projet)
    assert cartes(agent) == 1
    assert memoire(racine, projet) == [UNITE, MONTANTS]
    assert suivi(agent)["avant"] == {"note": "Arrondir à l'unité."}
    assert suivi(agent)["apres"] == {"note": "Arrondir à la dizaine."}

    decider(agent, decision)

    lignes = memoire(racine, projet)
    assert len(lignes) == 2
    assert lignes[1] == MONTANTS
    attendu = "Arrondir à la dizaine." if decision == "approve" else "Arrondir à l'unité."
    assert lignes[0].endswith(f" : {attendu}")


def test_un_evenement_corrige_remplace_l_ancien_sans_garder_sa_date_de_fin(
    faux_modele, racine, projet
):
    # Bug attrapé : un second événement à côté du faux ; ou l'ancienne fin, avant le nouveau début.
    jev = FauxJev("contredit", "Panne")
    corrige = evenement(debut="2026-03-14", titre="Coupure du paiement")
    agent = agent_avec(faux_modele, racine, jev, corrige, "Fait.")
    demander(agent, projet)

    decider(agent, "approve")

    (seul,) = evenements.lire(racine, projet)
    assert (seul["debut"], seul["fin"], seul["titre"]) == (
        "2026-03-14",
        None,
        "Coupure du paiement",
    )
    assert (seul["description"], seul["mesures"]) == ("Prestataire coupé.", ["ventes.ca"])
    assert jev.comparaisons[0]["state"]["existants"][0]["texte"] == (
        "2026-03-12 au 2026-03-13, Panne de paiement : Prestataire coupé."
    )


@pytest.mark.parametrize("relation", ["meme", "contredit"])
def test_au_message_suivant_l_utilisateur_peut_garder_les_deux(
    faux_modele, racine, projet, relation
):
    # Bug attrapé : Jev bloque l'utilisateur pour toujours ; ou l'agent contourne le refus en
    # rappelant l'outil dans le même tour, sans que l'utilisateur ait rien dit.
    jev = FauxJev(relation, "k€")
    premier = [note("Euros en milliers."), note("Euros en milliers !"), "Déjà noté."]
    if relation == "contredit":
        premier = [note("Euros en milliers."), "D'accord."]
    agent = agent_avec(faux_modele, racine, jev, *premier, note("Euros en milliers."), "Noté.")
    demander(agent, projet)
    if relation == "contredit":
        decider(agent, "reject")
    assert memoire(racine, projet) == [UNITE, MONTANTS]

    demander(agent, projet, "Garde les deux.")
    assert cartes(agent) == 1
    decider(agent, "approve")

    lignes = memoire(racine, projet)
    assert lignes[:2] == [UNITE, MONTANTS]
    assert lignes[2].endswith(" : Euros en milliers.")


def test_une_correction_apres_une_redite_remplace_encore_l_ancienne(faux_modele, racine, projet):
    # Bug attrapé : l'élément déjà signalé une fois ne se remplace plus de la conversation ; la
    # correction est écrite à côté de la règle contraire.
    jev = FauxJev("meme", "k€")
    agent = agent_avec(
        faux_modele, racine, jev, note("Euros en milliers."), "Déjà.", note("En millions."), "Fait."
    )
    demander(agent, projet)
    jev.relation = "contredit"

    demander(agent, projet, "Finalement, en millions.")
    assert suivi(agent)["nature"] == "modification"
    decider(agent, "approve")

    lignes = memoire(racine, projet)
    assert lignes[0] == UNITE
    assert len(lignes) == 2
    assert lignes[1].endswith(" : En millions.")


def test_deux_corrections_de_la_meme_note_sont_gardees_toutes_les_deux(faux_modele, racine, projet):
    # Bug attrapé : la première remplace la ligne, la seconde, approuvée aussi, échoue et se perd.
    double = note("Arrondir à la dizaine.")
    double.tool_calls.extend(note("Montants arrondis au million.").tool_calls)
    agent = agent_avec(faux_modele, racine, FauxJev("contredit", "l'unité"), double, "Fait.")
    demander(agent, projet)
    assert cartes(agent) == 2

    agent.invoke(Command(resume={"decisions": [{"type": "approve"}] * 2}), FIL)

    textes = [li.split(" : ", 1)[1] for li in memoire(racine, projet)]
    assert textes == ["Arrondir à la dizaine.", "Montants en k€.", "Montants arrondis au million."]


def test_une_redite_dans_le_meme_tour_n_est_pas_annoncee_comme_un_doublon(
    faux_modele, racine, projet
):
    # Bug attrapé : l'agent apprend à l'utilisateur que ce qu'il vient de dire était déjà noté.
    projets.definir_memoire(racine, projet, "")
    agent = agent_avec(
        faux_modele,
        racine,
        FauxJev("meme", "k€"),
        note("Montants en k€."),
        note("Euros en milliers."),
        "Noté.",
    )

    retour = dernier_retour(demander(agent, projet))

    assert len(memoire(racine, projet)) == 1
    assert "dans ce tour" in str(retour.content)
    assert "Déjà enregistré" not in str(retour.content)


def test_la_correction_vise_le_bon_evenement_et_garde_sa_fin(faux_modele, racine, projet):
    # Bug attrapé : deux événements de même date et même titre (import CSV) : le premier est écrasé
    # à la place du second ; ou la période raccourcie alors que seul le titre change.
    courte = {"debut": "2026-04-01", "fin": "2026-04-15", "titre": "Promo", "description": "Nord"}
    longue = {**courte, "fin": "2026-04-30", "description": "Sud"}
    evenements.definir(racine, projet, [courte, longue])
    corrige = evenement(debut="2026-04-01", titre="Soldes")
    agent = agent_avec(faux_modele, racine, FauxJev("contredit", "Sud"), corrige, "Fait.")
    demander(agent, projet)

    decider(agent, "approve")

    lus = [(e["titre"], e["fin"], e["description"]) for e in evenements.lire(racine, projet)]
    assert lus == [("Promo", "2026-04-15", "Nord"), ("Soldes", "2026-04-30", "Sud")]


@pytest.mark.parametrize("objet", ["note", "evenement"])
def test_un_element_modifie_pendant_la_carte_n_est_pas_remplace(faux_modele, racine, projet, objet):
    # Bug attrapé : l'accord porte sur l'« avant » de la carte, mais écrase une version que
    # l'utilisateur a corrigée entre-temps dans les Paramètres.
    jev = FauxJev("contredit", "Panne" if objet == "evenement" else "l'unité")
    corrige = evenement(debut="2026-03-14", titre="Coupure")
    corrige = corrige if objet == "evenement" else note("Arrondir à la dizaine.")
    agent = agent_avec(faux_modele, racine, jev, corrige, "Rien n'a changé.")
    demander(agent, projet)
    assert cartes(agent) == 1
    evenements.definir(racine, projet, [{**PANNE, "description": "Corrigé à la main."}])
    projets.definir_memoire(racine, projet, "- 2026-11-02 : Arrondir au centime.\n")

    retour = dernier_retour(decider(agent, "approve"))

    assert retour.status == "error"
    assert "a changé entre-temps" in str(retour.content)
    (seul,) = evenements.lire(racine, projet)
    assert (seul["titre"], seul["description"]) == ("Panne de paiement", "Corrigé à la main.")
    assert memoire(racine, projet) == ["- 2026-11-02 : Arrondir au centime."]


@pytest.mark.parametrize("cas", ["sous-le-seuil", "panne", "ombre", "coupe", "autre"])
def test_dans_le_doute_l_information_est_gardee(faux_modele, racine, projet, monkeypatch, cas):
    # Bug attrapé : une réponse peu sûre, une panne ou le mode ombre fait perdre l'information.
    jev = {
        "sous-le-seuil": FauxJev("meme", "k€", confiance=0.6),
        "panne": FauxJev(erreur=RuntimeError("hors service")),
        "autre": FauxJev(),
    }.get(cas, FauxJev("meme", "k€"))
    if cas in ("ombre", "coupe"):
        monkeypatch.setattr(config, "JEV_DOUBLON", cas)
    agent = agent_avec(faux_modele, racine, jev, note("Euros en milliers."), "Noté.")

    demander(agent, projet)

    assert cartes(agent) == 0
    assert memoire(racine, projet)[2].endswith(" : Euros en milliers.")
    assert len(jev.comparaisons) == (0 if cas == "coupe" else 1)


def test_un_projet_sensible_n_envoie_rien_a_jev(faux_modele, racine, projet, monkeypatch):
    # Bug attrapé : les notes d'un projet sensible quittent le poste.
    for variable in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        monkeypatch.delenv(variable, raising=False)
    connexion = {
        "nom": "local",
        "adresse": "http://localhost:11434/v1",
        "modeles": [{"id": "essai", "nom": "Essai", "outils": True}],
    }
    (racine / "connexions.json").write_text(json.dumps([connexion]), encoding="utf-8")
    monkeypatch.setattr(config, "DATA_DIR", racine)
    monkeypatch.setattr(config, "MODEL", "local:essai")
    projets.definir_sensibilite(racine, projet, True)
    jev = FauxJev("meme", "k€")
    agent = agent_avec(faux_modele, racine, jev, note("Euros en milliers."), "Noté.")

    demander(agent, projet)

    assert memoire(racine, projet)[2].endswith(" : Euros en milliers.")
    assert jev.comparaisons == []


def test_sans_element_du_meme_type_jev_n_est_pas_appele(faux_modele, racine, projet):
    # Bug attrapé : une requête payée pour rien, ou une note comparée aux événements.
    projets.definir_memoire(racine, projet, "")
    jev = FauxJev("meme")
    agent = agent_avec(faux_modele, racine, jev, note("Euros en milliers."), "Noté.")

    demander(agent, projet)

    assert len(memoire(racine, projet)) == 1
    assert jev.comparaisons == []


def test_trente_deux_elements_au_plus_sont_compares_dont_le_plus_proche():
    # Bug attrapé : au-delà de la limite de l'API, la requête échoue, ou les premiers venus sont
    # comparés et le doublon passe.
    existants = [(f"cle-{i}", f"Règle numéro {i}.") for i in range(60)]
    existants.append(("la-bonne", "Montants en milliers d'euros."))
    jev = FauxJev("meme", "Montants")

    jugee = decisions.comparer(jev, "Écrire les montants en milliers.", existants)

    assert len(jev.comparaisons[0]["questions"]) == 32
    assert jugee is not None
    assert (jugee.relation, jugee.cle) == ("meme", "la-bonne")


def test_le_journal_compte_la_decision_sans_aucun_texte(faux_modele, racine, projet):
    # Bug attrapé : la décision absente de la rubrique Journal, ou une note recopiée au journal.
    agent = agent_avec(
        faux_modele, racine, FauxJev("meme", "k€"), note("Euros en milliers."), "Déjà noté."
    )

    demander(agent, projet)

    bilan = journal.lire_decisions_jev(racine, projet)["doublon"]
    assert bilan["reponses"] == 1
    assert bilan["ecarts"] == [
        {"cible": "note", "reponse": "meme", "probabilite": pytest.approx(0.95)}
    ]
    brut = (racine / "projets" / projet / "journal.jsonl").read_text(encoding="utf-8")
    assert "milliers" not in brut
    assert "k€" not in brut
