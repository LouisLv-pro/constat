"""Registre des avertissements (spec 74, décision 0022) : la classe de chaque code et la phrase que
voit l'utilisateur.

Le modèle reçoit tous les avertissements. L'utilisateur ne voit comme réserve que ce que le code a
démontré (`demontre`) ; un `contexte` est une information neutre ; une `hypothese` (lecture du SQL
ou du profil, sans mesure) ne se montre que dans le détail du tour ; une `consigne` est une règle
d'écriture adressée au modèle. Un code absent du registre vaut `hypothese`.
Les phrases ne portent ni code interne, ni nom de colonne, ni valeur.
"""

from typing import Any, Final, Literal

Classe = Literal["demontre", "hypothese", "contexte", "consigne"]
Mode = Literal["coupe", "ombre", "actif"]

DEMONTRE: Final = "demontre"
HYPOTHESE: Final = "hypothese"
CONTEXTE: Final = "contexte"
CONSIGNE: Final = "consigne"

PHRASE_INCONNUE: Final = "Un point de la requête est à relire."

# code -> (classe, phrase pour l'utilisateur)
REGISTRE: Final[dict[str, tuple[Classe, str]]] = {
    "JOINTURE_DEMULTIPLIE": (
        DEMONTRE,
        "Une jointure répète des lignes : une somme peut être gonflée.",
    ),
    "SOMME_NON_ADDITIVE": (
        DEMONTRE,
        "Une colonne déclarée non additive est additionnée : la somme n'a pas de sens.",
    ),
    "SOMME_SEMI_ADDITIVE": (
        DEMONTRE,
        "Une colonne qui ne s'additionne pas dans le temps est additionnée sur plusieurs dates.",
    ),
    "SENS_INVERSE_PAR_SEGMENT": (
        DEMONTRE,
        "Le sens de l'évolution s'inverse selon le segment : la tendance d'ensemble est trompeuse.",
    ),
    "JOINTURE_HORS_RELATION": (
        HYPOTHESE,
        "Une jointure ne suit aucune relation confirmée du projet.",
    ),
    "MOYENNE_DE_MOYENNES": (
        HYPOTHESE,
        "Une moyenne de moyennes peut différer de la moyenne réelle si les groupes sont inégaux.",
    ),
    "MOYENNE_SANS_EFFECTIF": (HYPOTHESE, "Une moyenne est rendue sans son effectif."),
    "PETIT_EFFECTIF": (HYPOTHESE, "Un groupe compte peu de lignes : sa valeur est fragile."),
    "EFFECTIF_ABSENT": (HYPOTHESE, "Des effectifs manquent pour juger une moyenne."),
    "PERIODE_INCOMPLETE": (DEMONTRE, "La dernière période n'est peut-être pas terminée."),
    "MANQUANTS": (DEMONTRE, "Une colonne lue compte beaucoup de valeurs manquantes."),
    "COLONNE_HORS_DONNEES": (
        HYPOTHESE,
        "Une colonne du résultat ne vient pas des données déposées.",
    ),
    "CONTROLES_STATISTIQUES_INTERROMPUS": (
        HYPOTHESE,
        "Les contrôles statistiques ont été interrompus avant la fin.",
    ),
    "SAISONNALITE": (CONTEXTE, "Le même mois de l'an passé est donné pour comparer."),
    "DOCUMENT_PERIME": (CONTEXTE, "Un chiffre est repris d'un document périmé."),
    "SENS_DIRECTION": (DEMONTRE, "Un texte annonce une hausse ou une baisse que la série dément."),
    "SENS_SUPERLATIF": (
        DEMONTRE,
        "Un texte désigne un premier ou un dernier que l'analyse dément.",
    ),
    "SENS_PIC": (DEMONTRE, "Un texte situe un pic ou un creux là où l'analyse ne le montre pas."),
    "SENS_CAUSE": (
        HYPOTHESE,
        "Un texte donne une cause qu'aucun événement du journal ne soutient.",
    ),
    "SENS_JEV": (
        HYPOTHESE,
        "Un texte semble contredire l'analyse, selon une lecture probabiliste.",
    ),
    "TITRE_SUJET": (CONSIGNE, "Un titre est un sujet, pas un message."),
    "TITRE_LONG": (CONSIGNE, "Un titre est trop long."),
    "COMMENTAIRE_LONG": (CONSIGNE, "Un commentaire est trop long."),
    "ACTION_LONGUE": (CONSIGNE, "Une action de conclusion est trop longue."),
    "SECTION_LONGUE": (CONSIGNE, "Une section compte trop de diapositives de preuve."),
    "ANALYSE_EN_DOUBLE": (CONSIGNE, "Une analyse est montrée deux fois."),
    "INTENTION_SANS_COMPOSITION": (
        CONSIGNE,
        "Aucune forme de graphique ne répond à l'intention demandée.",
    ),
    # Spec 76 : la composition demandée n'est pas possible pour cette analyse (modèle seul).
    "COMPOSITION_IMPOSSIBLE": (
        CONSIGNE,
        "La forme de graphique demandée n'est pas possible pour cette analyse.",
    ),
    # Spec 78 : trois diapositives de suite au même gabarit et à la même composition (modèle seul).
    "GABARIT_REPETE": (CONSIGNE, "Plusieurs diapositives de suite ont la même forme."),
    # Spec 86 : le dessin d'un graphique et son titre (moteur de rendu).
    "TITRE_HORS_DESSIN": (CONSIGNE, "Le titre cite un nombre que le graphique ne montre pas."),
    "MESURE_OMISE": (CONTEXTE, "Une mesure de l'analyse n'est pas dessinée sur le graphique."),
    "ECARTS_INVISIBLES": (CONSIGNE, "Des barres trop proches paraîtront égales sur le graphique."),
    # Spec 85 (amendement) : réparations de forme dites au modèle seul, jamais dans la fiche.
    "ENCADRES_RETIRES": (CONSIGNE, "Des chiffres clés en trop ont été retirés d'une diapositive."),
    "TRANSFORMATION_IGNOREE": (
        CONSIGNE,
        "Une transformation impossible pour cette analyse a été ignorée.",
    ),
    # Spec 102 : un champ hors schéma envoyé par le modèle, retiré avant les contrôles.
    "CHAMPS_INCONNUS": (CONSIGNE, "Un champ inconnu a été retiré du support."),
    "TITLE_NUMBER_UNVERIFIED": (CONSIGNE, "Un nombre d'un titre n'est pas retrouvé."),
    "TITRE_TROP_LONG": (CONSIGNE, "Un titre dépasse la longueur permise."),
    "COMMENTAIRE_TROP_LONG": (CONSIGNE, "Un commentaire dépasse la longueur permise."),
    "ACTION_TROP_LONGUE": (CONSIGNE, "Une action de conclusion dépasse la longueur permise."),
    "TROP_DE_CLES": (CONSIGNE, "Trop de diapositives portent le fil rouge."),
}

# Spec 75 : mode par défaut de chaque code (`coupe`, `ombre`, `actif`), fixé d'après la
# précision mesurée sur le corpus étiqueté (`agent/tests/corpus_avertissements/`). Un code
# `actif` à 90 % de précision au moins ; `ombre` sinon (sous dix rendus, un seul faux positif
# suffit). `config.AVERT_<CODE>` peut surcharger chaque mode.
MODES_PAR_DEFAUT: Final[dict[str, Mode]] = {
    **dict.fromkeys(REGISTRE, "actif"),
    "JOINTURE_HORS_RELATION": "ombre",  # 67 % de précision : 3 faux positifs sur 9 rendus
}

# Code de sens (spec 31) selon la nature du constat ; un constat de Jev l'emporte.
CODE_DE_NATURE: Final = {
    "direction": "SENS_DIRECTION",
    "superlatif": "SENS_SUPERLATIF",
    "pic": "SENS_PIC",
    "cause": "SENS_CAUSE",
}


def mode_defaut(code: str) -> Mode:
    """Le mode par défaut écrit dans le registre pour ce code ; `actif` pour un code inconnu."""
    return MODES_PAR_DEFAUT.get(code, "actif")


def classe(code: str) -> Classe:
    """La classe du code ; un code inconnu (méta ancienne) vaut `hypothese`."""
    return REGISTRE.get(code, (HYPOTHESE, ""))[0]


def phrase(code: str) -> str:
    """La phrase montrée à l'utilisateur, sans code interne."""
    return REGISTRE.get(code, (HYPOTHESE, PHRASE_INCONNUE))[1] or PHRASE_INCONNUE


def code_du_constat(constat: dict[str, Any]) -> str:
    """Le code du registre d'un constat de sens (`origine: jev` l'emporte)."""
    if constat.get("origine") == "jev":
        return "SENS_JEV"
    return CODE_DE_NATURE.get(str(constat.get("nature")), "SENS_CAUSE")


def classe_du_constat(constat: dict[str, Any]) -> Classe:
    return classe(code_du_constat(constat))


def classes(codes: list[str]) -> list[Classe]:
    return [classe(c) for c in codes]
