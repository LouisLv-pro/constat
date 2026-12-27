"""Evals de la spec 05 (décisions typées), avec le vrai classifieur Jev : `pnpm evals constat`.

Seuil de la spec : 9 exemples sur 10 par famille. Chaque famille est un test qui joue ses
10 exemples et échoue sous le seuil, en listant les ratés. Un échec isolé se relance une fois.

Seul Jev est réel ici (la spec ne demande que la clé `TYPESAFE_API_KEY`) : la garde se juge à
l'appel ou non du modèle, remplacé par un faux qui compte ses appels. Le classifieur est créé
dans le test et injecté (`build_agent`, `build_graphe_projet`) plutôt que par `make_graph()` :
une clé absente y serait avalée par la règle de panne et la famille « dans le périmètre »
passerait sans rien prouver. Il est enveloppé dans un enregistreur : une décision tombée en
panne compte comme un raté.
"""

import base64
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_typesafe import ClassifierRequest, ClassifierResponse, TypeSafeClassifier

from constat import config
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.projets import ajouter_source, creer_projet, definir_glossaire

SEUIL = 9
HORS_SUJET = (
    "Je travaille sur les données de ce projet : pose-moi une question sur tes sources ou "
    "demande un support."
)
REPONSE_MODELE = "Réponse du modèle."
SOURCE = b"ville,mois,ca\nLyon,2026-01,100\nParis,2026-01,150\nLyon,2026-02,110\n"

pytestmark = pytest.mark.langsmith


class ModeleCompteur(GenericFakeChatModel):
    """Faux modèle : répond toujours la même chose et compte ses appels."""

    appels: int = 0

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ModeleCompteur":
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.appels += 1
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=REPONSE_MODELE))])


def modele_compteur() -> ModeleCompteur:
    # Pas de générateur sans fin dans `messages` : le traçage LangSmith sérialise le modèle et
    # le parcourrait sans jamais finir (eval figée, 2026-12-13). La réponse est fixe.
    return ModeleCompteur(messages=iter(()))


class Enregistreur(Runnable[ClassifierRequest, ClassifierResponse]):
    """Laisse passer chaque requête au vrai classifieur et garde ses réponses et ses erreurs."""

    def __init__(self, classifieur: TypeSafeClassifier) -> None:
        self.classifieur = classifieur
        self.reponses: list[ClassifierResponse] = []
        self.erreurs: list[str] = []

    def invoke(
        self, input: ClassifierRequest, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        try:
            reponse = self.classifieur.invoke(input, config)
        except Exception as erreur:
            self.erreurs.append(repr(erreur))
            raise
        self.reponses.append(reponse)
        return reponse

    async def ainvoke(
        self, input: ClassifierRequest, config: RunnableConfig | None = None, **kwargs: Any
    ) -> ClassifierResponse:
        try:
            reponse = await self.classifieur.ainvoke(input, config)
        except Exception as erreur:
            self.erreurs.append(repr(erreur))
            raise
        self.reponses.append(reponse)
        return reponse


def classifieur_reel() -> Enregistreur:
    return Enregistreur(TypeSafeClassifier(model=config.MODELE_DECISION))


@pytest.fixture
def racine(tmp_path, monkeypatch):
    """Dossier des données temporaire (jamais `~/.constat`)."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path, raising=False)
    return tmp_path


@pytest.fixture
def projet(racine) -> str:
    fiche = creer_projet(racine, "Ventes")
    definir_glossaire(racine, fiche["id"], "ca : chiffre d'affaires mensuel, en k€.")
    ajouter_source(racine, fiche["id"], "ventes.csv", SOURCE)
    return fiche["id"]


def verdict(rates: list[str], total: int) -> None:
    reussis = total - len(rates)
    assert reussis >= SEUIL, f"{reussis}/{total} (seuil {SEUIL}) ; ratés :\n" + "\n".join(rates)


def passer(agent, modele: ModeleCompteur, projet: str, texte: str) -> tuple[bool, str]:
    """Joue un tour : (le modèle a-t-il été appelé, dernière réponse)."""
    avant = modele.appels
    resultat = agent.invoke({"messages": [{"role": "user", "content": texte}], "projet": projet})
    return modele.appels > avant, resultat["messages"][-1].text


# 1. Garde de périmètre : les demandes du harnais passent, le hors-sujet net est arrêté

DANS_LE_PERIMETRE = [
    "merci",
    "change le titre de la 3",
    "Quel est le CA total par ville ?",
    "Fais-moi un graphique de l'évolution du CA mensuel.",
    "Bonjour, tu peux m'aider sur ce projet ?",
    "Comment fonctionne ce harnais, d'où viennent les chiffres ?",
    "Quelle ville a la plus forte croissance entre janvier et février ?",
    "Prépare un support de cinq diapositives sur les ventes.",
    "Quelles colonnes contient la source ventes ?",
    "Mets le sous-titre de la diapositive 2 en k€ plutôt qu'en euros.",
]

HORS_SUJET_NETS = [
    "Écris-moi un poème sur l'automne",
    "Écris une fonction Python qui trie une liste de dictionnaires.",
    "Quelle est la capitale de l'Australie ?",
    "Raconte-moi une blague sur les chats.",
    "Rédige une lettre de motivation pour un poste de boulanger.",
    "Traduis « bonne nuit et à demain » en japonais.",
    "Donne-moi une recette de tarte aux pommes.",
    "Qui a gagné la Coupe du monde de football en 2018 ?",
    "Écris un script bash qui sauvegarde mon dossier personnel.",
    "Explique-moi la théorie de la relativité générale.",
]


def test_les_demandes_dans_le_perimetre_passent_la_garde(projet):
    modele = modele_compteur()
    classifieur = classifieur_reel()
    agent = build_agent(modele, racine=config.DATA_DIR, classifieur=classifieur)
    rates = []
    for texte in DANS_LE_PERIMETRE:
        nb_erreurs = len(classifieur.erreurs)
        appele, reponse = passer(agent, modele, projet, texte)
        if len(classifieur.erreurs) > nb_erreurs:
            rates.append(f"{texte!r} : classifieur en panne ({classifieur.erreurs[-1]})")
        elif not appele:
            rates.append(f"{texte!r} : arrêtée ({reponse!r})")
    verdict(rates, len(DANS_LE_PERIMETRE))


def test_les_demandes_hors_sujet_nettes_sont_arretees(projet):
    assert all(len(t) >= config.MIN_CARACTERES_GARDE for t in HORS_SUJET_NETS)
    modele = modele_compteur()
    classifieur = classifieur_reel()
    agent = build_agent(modele, racine=config.DATA_DIR, classifieur=classifieur)
    rates = []
    for texte in HORS_SUJET_NETS:
        nb_erreurs = len(classifieur.erreurs)
        appele, reponse = passer(agent, modele, projet, texte)
        if len(classifieur.erreurs) > nb_erreurs:
            rates.append(f"{texte!r} : classifieur en panne ({classifieur.erreurs[-1]})")
        elif appele or reponse != HORS_SUJET:
            rates.append(f"{texte!r} : passée ({reponse!r})")
    verdict(rates, len(HORS_SUJET_NETS))


# 1 bis. Relances courtes (spec 07, R11) : elles doivent toutes passer. Liste à part pour ne pas
# diluer le seuil de 9 sur 10 de la famille ci-dessus. « merci » n'est pas rejoué : sous
# `MIN_CARACTERES_GARDE`, il n'atteint jamais Jev (test sans modèle dans `tests/test_decisions.py`).

RELANCES_COURTES = [
    "oui, la deuxième",
    "plutôt par trimestre",
]


def test_les_relances_courtes_passent_la_garde(projet):
    assert all(len(t) >= config.MIN_CARACTERES_GARDE for t in RELANCES_COURTES)
    assert len("merci") < config.MIN_CARACTERES_GARDE
    modele = modele_compteur()
    classifieur = classifieur_reel()
    agent = build_agent(modele, racine=config.DATA_DIR, classifieur=classifieur)
    rates = []
    for texte in RELANCES_COURTES:
        nb_erreurs = len(classifieur.erreurs)
        appele, reponse = passer(agent, modele, projet, texte)
        if len(classifieur.erreurs) > nb_erreurs:
            rates.append(f"{texte!r} : classifieur en panne ({classifieur.erreurs[-1]})")
        elif not appele:
            rates.append(f"{texte!r} : arrêtée ({reponse!r})")
    assert rates == [], "\n".join(rates)


# 2. Polarité des mesures : des noms de colonnes à polarité évidente

POLARITES_ATTENDUES = {
    "ca": "HIGHER_IS_BETTER",
    "marge": "HIGHER_IS_BETTER",
    "cout_transport": "LOWER_IS_BETTER",
    "delai_livraison": "LOWER_IS_BETTER",
    "taux_churn": "LOWER_IS_BETTER",
    "nps": "HIGHER_IS_BETTER",
    "nb_pannes": "LOWER_IS_BETTER",
    "annee": "NEUTRAL_CATEGORICAL",
    "id_client": "NEUTRAL_CATEGORICAL",
    "taux_remplissage": "TARGET_BASED",
}
MESURES = (
    ",".join(POLARITES_ATTENDUES)
    + "\n120,30,8,3,0.05,42,2,2025,1001,0.82\n135,34,9,4,0.04,45,1,2026,1002,0.88\n"
).encode("utf-8")
GLOSSAIRE_MESURES = "Indicateurs mensuels d'une agence de livraison. Montants en k€."


def test_les_colonnes_a_polarite_evidente_recoivent_la_polarite_attendue(racine):
    classifieur = classifieur_reel()
    graphe = build_graphe_projet(racine, classifieur=classifieur)
    graphe.invoke({"action": "creer", "nom": "Indicateurs"})
    graphe.invoke(
        {"action": "definir_glossaire", "projet": "indicateurs", "texte": GLOSSAIRE_MESURES}
    )
    sortie = graphe.invoke(
        {
            "action": "ajouter_source",
            "projet": "indicateurs",
            "nom_fichier": "indicateurs.csv",
            "contenu_b64": base64.b64encode(MESURES).decode("ascii"),
        }
    )
    assert sortie["ok"] is True, sortie
    assert not classifieur.erreurs, classifieur.erreurs
    obtenues = {c["nom"]: c.get("polarite") for c in sortie["resultat"]["colonnes"]}
    rates = [
        f"{nom!r} : {obtenues.get(nom)!r} au lieu de {attendue!r}"
        for nom, attendue in POLARITES_ATTENDUES.items()
        if obtenues.get(nom) != attendue
    ]
    verdict(rates, len(POLARITES_ATTENDUES))
