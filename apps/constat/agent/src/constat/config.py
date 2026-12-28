"""Réglages de l'agent. Le modèle se choisit ici et nulle part ailleurs.

Les réglages sont lus dans l'environnement à l'import du module : `CONSTAT_<NOM>` surcharge
chaque valeur par défaut. Les autres modules lisent `config.<NOM>` au moment de l'appel
(jamais `from constat.config import <NOM>`), pour que les tests puissent les modifier.
"""

import os
from pathlib import Path

from constat import avertissements as _avertissements


def _texte(nom: str, defaut: str) -> str:
    brut = os.environ.get(f"CONSTAT_{nom}")
    if brut is None or not brut.strip():
        return defaut
    return brut.strip()


def _liste(nom: str, defaut: list[str]) -> list[str]:
    """Liste séparée par des virgules : `CONSTAT_REGLES_BLOQUANTES="A,B"`."""
    brut = os.environ.get(f"CONSTAT_{nom}")
    if brut is None or not brut.strip():
        return list(defaut)
    return [element.strip() for element in brut.split(",") if element.strip()]


def _entier(nom: str, defaut: int) -> int:
    brut = os.environ.get(f"CONSTAT_{nom}")
    if brut is None or not brut.strip():
        return defaut
    try:
        return int(brut)
    except ValueError:
        raise ValueError(f"CONSTAT_{nom} doit être un entier, reçu : {brut!r}") from None


def _decimal(nom: str, defaut: float) -> float:
    brut = os.environ.get(f"CONSTAT_{nom}")
    if brut is None or not brut.strip():
        return defaut
    try:
        return float(brut.replace(",", "."))
    except ValueError:
        raise ValueError(f"CONSTAT_{nom} doit être un nombre, reçu : {brut!r}") from None


def _decimal_facultatif(nom: str) -> float | None:
    """Spec 33 : un nombre (virgule française acceptée), ou `None` quand le réglage est vide."""
    brut = os.environ.get(f"CONSTAT_{nom}")
    if brut is None or not brut.strip():
        return None
    return _decimal(nom, 0.0)


def _permis_du_manifeste(dossier: Path) -> list[str]:
    """Spec 33 : les `id` de statut `courant` du manifeste des modèles (livré, puis fichier de
    l'utilisateur dans le dossier des données)."""
    from constat import modeles  # import différé : `modeles` lit `config` à l'appel

    return [e["id"] for e in modeles.manifeste(dossier)[0] if modeles.est_actif(e)]


def _dossier(nom: str, defaut: Path) -> Path:
    brut = os.environ.get(f"CONSTAT_{nom}")
    if brut is None or not brut.strip():
        return defaut
    return Path(brut).expanduser()


# Spec 01 : projets et sources.
DATA_DIR = _dossier("DATA_DIR", Path.home() / ".constat")
MAX_SOURCE_MO = _entier("MAX_SOURCE_MO", 20)
# Spec 91 : pièces jointes à un message.
MAX_PIECES_PAR_MESSAGE = _entier("MAX_PIECES_PAR_MESSAGE", 5)
MAX_COLONNES = _entier("MAX_COLONNES", 200)
MAX_SOURCES_PAR_PROJET = _entier("MAX_SOURCES_PAR_PROJET", 20)
MAX_GLOSSAIRE_CARACTERES = _entier("MAX_GLOSSAIRE_CARACTERES", 8000)
# Spec 21 : lignes de données au plus d'une feuille `.xlsx` (le Parquet : MAX_LIGNES_PARQUET).
MAX_LIGNES_CLASSEUR = _entier("MAX_LIGNES_CLASSEUR", 200_000)
# Spec 21, amendée par la spec 84 : lignes d'un fichier Parquet (les feuilles .xlsx gardent
# MAX_LIGNES_CLASSEUR).
MAX_LIGNES_PARQUET = _entier("MAX_LIGNES_PARQUET", 2_000_000)
# Cellules lues au plus dans une feuille `.xlsx` (vides comprises, jusqu'à la dernière cellule de
# chaque ligne) ; feuilles visibles au plus dans un classeur.
MAX_CELLULES_CLASSEUR = _entier("MAX_CELLULES_CLASSEUR", 5_000_000)
MAX_FEUILLES_CLASSEUR = _entier("MAX_FEUILLES_CLASSEUR", 50)

# Spec 02 : analyse et support.
# Format `fournisseur:modèle`, lu par `init_chat_model`.
# - OpenRouter : `openrouter:<éditeur>/<modèle>` (identifiants sur https://openrouter.ai/models)
# - DeepSeek en direct : `deepseek:deepseek-chat` (`deepseek-reasoner` n'appelle pas d'outils)
MODEL = _texte("MODEL", "openrouter:anthropic/claude-sonnet-5.5")
MAX_TOKENS_SORTIE = _entier("MAX_TOKENS_SORTIE", 32_000)
MAX_APPELS_MODELE_PAR_TOUR = _entier("MAX_APPELS_MODELE_PAR_TOUR", 30)
MAX_APPELS_OUTILS_PAR_TOUR = _entier("MAX_APPELS_OUTILS_PAR_TOUR", 60)
# Spec 97 : rappels du modèle, par tour, après un appel d'outil au JSON illisible.
REPRISES_APPEL_ILLISIBLE = _entier("REPRISES_APPEL_ILLISIBLE", 2)
BUDGET_TOKENS_PAR_FIL = _entier("BUDGET_TOKENS_PAR_FIL", 3_000_000)
# Spec 23 : chaque section de la tête (`<contexte_projet>`) a son propre budget ; relations et
# sources partagent celui-ci.
MAX_SOURCES_CARACTERES = _entier("MAX_SOURCES_CARACTERES", 12_000)
# Spec 23 : queue du tour (`<contexte_tour>`), rangs 1 à 4 (date, analyses…) ; les documents
# cités ont leur plafond propre, qui s'ajoute.
MAX_QUEUE_CARACTERES = _entier("MAX_QUEUE_CARACTERES", 6000)
# Analyses listées dans la queue, au plus (les suivantes sont comptées, pas nommées).
MAX_ANALYSES_LISTEES = _entier("MAX_ANALYSES_LISTEES", 50)
# Spec 24 : index des valeurs (`sources/<table>.valeurs.json`), valeurs gardées par colonne de
# texte ; liste complète dans la tête pour une dimension d'au plus `MAX_VALEURS_FERMEES`
# valeurs ; valeurs reconnues dans la demande (queue du tour) et taille de leur section.
MAX_VALEURS_INDEXEES = _entier("MAX_VALEURS_INDEXEES", 1000)
MAX_VALEURS_FERMEES = _entier("MAX_VALEURS_FERMEES", 12)
MAX_VALEURS_RECONNUES = _entier("MAX_VALEURS_RECONNUES", 8)
MAX_RECONNUS_CARACTERES = _entier("MAX_RECONNUS_CARACTERES", 1500)
# Spec 112 : section des tableaux de bord et des trames ; le reste de la queue va aux analyses.
MAX_TABLEAUX_CARACTERES = _entier("MAX_TABLEAUX_CARACTERES", 4500)
# Spec 36 : tête réduite, lignes complètes de colonnes redonnées dans la queue, au plus.
MAX_COLONNES_DETAILLEES = _entier("MAX_COLONNES_DETAILLEES", 12)
# Spec 24 : mots de la demande lus pour la reconnaissance (les suivants sont ignorés).
MAX_MOTS_DEMANDE = _entier("MAX_MOTS_DEMANDE", 60)
# Spec 26 : métriques nommées par projet, au plus ; budget de leur section de la tête (rang 4).
MAX_METRIQUES = _entier("MAX_METRIQUES", 50)
MAX_METRIQUES_CARACTERES = _entier("MAX_METRIQUES_CARACTERES", 2000)
# Spec 23 : point de cache en fin de tête. `auto` : selon le champ `cache` du manifeste des
# modèles (spec 33, `explicite` seulement) ; pour un modèle absent du manifeste, seulement en
# `openrouter:anthropic/…` ; `oui` : toujours, à réserver à un fournisseur qui accepte
# `cache_control` (jamais essayé avec DeepSeek) ; `non` : jamais.
POINT_DE_CACHE = _texte("POINT_DE_CACHE", "auto").lower()
if POINT_DE_CACHE not in {"auto", "oui", "non"}:
    raise ValueError(
        f"CONSTAT_POINT_DE_CACHE doit valoir auto, oui ou non, reçu : {POINT_DE_CACHE!r}"
    )
# Spec 58 (décision 0017), modèles `anthropic:` seulement. `RETRAIT_REFLEXION` : les blocs de
# réflexion des tours passés ne sont pas renvoyés. `LIAISON_REFLEXION` : l'API écarte un bloc
# devenu invalide, pour un modèle dont l'entrée du manifeste porte `reflexion_liee`. `non` coupe
# le mécanisme : sert à prouver chacun seul.
RETRAIT_REFLEXION = _texte("RETRAIT_REFLEXION", "oui").lower()
LIAISON_REFLEXION = _texte("LIAISON_REFLEXION", "oui").lower()
for _nom, _valeur in (
    ("RETRAIT_REFLEXION", RETRAIT_REFLEXION),
    ("LIAISON_REFLEXION", LIAISON_REFLEXION),
):
    if _valeur not in {"oui", "non"}:
        raise ValueError(f"CONSTAT_{_nom} doit valoir oui ou non, reçu : {_valeur!r}")
# Spec 104 (décision 0033) : la file de `langgraph dev` est réveillée par l'arrivée d'un run, au lieu
# de dormir 500 ms entre deux regards. `CONSTAT_FILE_REACTIVE=0` rend le comportement d'origine.
FILE_REACTIVE = _texte("FILE_REACTIVE", "1").lower() not in {"0", "false", "non", "no"}
# Taille du texte renvoyé au modèle par `interroger`, mention « aperçu coupé » comprise.
MAX_CARACTERES_APERCU = _entier("MAX_CARACTERES_APERCU", 4000)
# Requêtes DuckDB (outil `interroger`).
MEMOIRE_REQUETE_MO = _entier("MEMOIRE_REQUETE_MO", 512)
THREADS_REQUETE = _entier("THREADS_REQUETE", 2)
DELAI_REQUETE_S = _entier("DELAI_REQUETE_S", 10)
MAX_LIGNES_ANALYSE = _entier("MAX_LIGNES_ANALYSE", 200)
MAX_LIGNES_APERCU = _entier("MAX_LIGNES_APERCU", 30)
# Spec 112 : un tableau de bord. Le délai vaut pour toutes les requêtes d'un onglet, chacune gardant
# le sien (`DELAI_REQUETE_S`) ; au-delà de `MAX_VALEURS_FILTRE`, une colonne ne se filtre pas.
DELAI_ONGLET_S = _entier("DELAI_ONGLET_S", 20)
MAX_ONGLETS = _entier("MAX_ONGLETS", 6)
MAX_VIGNETTES = _entier("MAX_VIGNETTES", 12)
MAX_FILTRES = _entier("MAX_FILTRES", 6)
MAX_VALEURS_FILTRE = _entier("MAX_VALEURS_FILTRE", 1000)
# Spec 45 : nom du projet d'exemple (un suffixe numérique est ajouté si le nom est pris).
NOM_EXEMPLE = "Exemple : ventes"
# Spec 84 : second projet d'exemple, marque fictive complète et données liées.
NOM_EXEMPLE_RICHE = "Exemple : Orvane"
# Spec 03 : marque du projet (fichier design ou marque.json, logo), en Ko.
MAX_MARQUE_KO = _entier("MAX_MARQUE_KO", 512)
MAX_LOGO_KO = _entier("MAX_LOGO_KO", 1024)
# Spec 07 (R16) : plus grand entier nu exempté comme rang (« top 10 »), même sur une longue table.
MAX_RANG_EXEMPTE = _entier("MAX_RANG_EXEMPTE", 24)
# Spec 101 : un nombre absent d'une diapositive est cherché dans les autres analyses du support, puis
# de la conversation, et l'analyse trouvée est rattachée au texte. Coupé : le refus d'avant ; les
# versions déjà publiées gardent leurs analyses rattachées.
PREUVE_RATTACHEE = _texte("PREUVE_RATTACHEE", "1").lower() in {"1", "true", "oui", "yes"}
# Spec 55 : règles de constat qui refusent un support ; une règle retirée ne fait qu'avertir.
REGLES_BLOQUANTES = _liste(
    "REGLES_BLOQUANTES",
    [
        "TITLE_NUMBER_UNVERIFIED",
        "TITRE_TROP_LONG",
        "COMMENTAIRE_TROP_LONG",
        "ACTION_TROP_LONGUE",
        "TROP_DE_CLES",
    ],
)
# Spec 55 : limites d'un support. Bloquantes (titre en caractères, commentaire et action en
# mots, diapositives `cle`), puis seuils d'avertissement.
MAX_TITRE_CARACTERES = _entier("MAX_TITRE_CARACTERES", 140)
MAX_COMMENTAIRE_MOTS = _entier("MAX_COMMENTAIRE_MOTS", 60)
MAX_ACTION_MOTS = _entier(
    "MAX_ACTION_MOTS", 33
)  # spec 101 : ce que dessinent deux lignes (25 avant)
MAX_CLES = _entier("MAX_CLES", 3)
# Spec 85 : un support d'au moins ce nombre de diapositives de contenu, sans synthèse envoyée,
# reçoit une synthèse construite par le moteur.
MIN_DIAPOSITIVES_SYNTHESE = _entier("MIN_DIAPOSITIVES_SYNTHESE", 3)
# Spec 85 : plafond d'un refus groupé rendu au modèle (caractères) ; au-delà, les dernières lignes
# de la famille la plus longue sont résumées. Cellules d'une colonne parcourues pour reconnaître
# un nombre refusé comme l'écart de deux cellules (« A contre B »).
MAX_REFUS_CARACTERES = _entier("MAX_REFUS_CARACTERES", 4000)
MAX_LIGNES_ECART_REFUS = _entier("MAX_LIGNES_ECART_REFUS", 60)
AVERT_TITRE_CARACTERES = _entier("AVERT_TITRE_CARACTERES", 90)
AVERT_COMMENTAIRE_MOTS = _entier("AVERT_COMMENTAIRE_MOTS", 30)
AVERT_ACTION_MOTS = _entier("AVERT_ACTION_MOTS", 15)
AVERT_PREUVES_SECTION = _entier("AVERT_PREUVES_SECTION", 5)
# Spec 55 : contrôle d'une marque (`marque.controler`). Contrastes WCAG, écart CIE76 sous lequel
# une couleur de la marque se confond avec une couleur de sens, côté minimal d'un logo en pixels.
MIN_CONTRASTE_TEXTE = _decimal("MIN_CONTRASTE_TEXTE", 4.5)
MIN_CONTRASTE_GRAPHIQUE = _decimal("MIN_CONTRASTE_GRAPHIQUE", 3.0)
MIN_ECART_SENS = _decimal("MIN_ECART_SENS", 20.0)
# Spec 88 : écart CIE76 minimal entre deux séries d'un graphique, en vision normale, puis après
# simulation de protanopie et de deutéranopie (Machado 2009, le min des deux).
MIN_ECART_SERIES = _decimal("MIN_ECART_SERIES", 25.0)
MIN_ECART_SERIES_DALTONISME = _decimal("MIN_ECART_SERIES_DALTONISME", 8.0)
MIN_LOGO_PX = _entier("MIN_LOGO_PX", 64)
# Spec 55 : bornes des compositions d'un support (`rendu.resoudre`, lues à l'appel).
MAX_CATEGORIES = _entier("MAX_CATEGORIES", 20)
MAX_CATEGORIES_GROUPEES = _entier("MAX_CATEGORIES_GROUPEES", 12)
MAX_SERIES = _entier("MAX_SERIES", 5)
# Spec 77 : modalités d'une répétition (`repeter_par`) et des petits multiples.
MAX_REPETITIONS = _entier("MAX_REPETITIONS", 8)
MAX_LIGNES_TABLEAU_SUPPORT = _entier("MAX_LIGNES_TABLEAU_SUPPORT", 12)
# Barres d'une série temporelle : points comptés après l'ajout des périodes manquantes.
MAX_POINTS_BARRES = _entier("MAX_POINTS_BARRES", 12)
# Rapport maximal entre les plus grandes valeurs absolues de mesures qui partagent un axe.
RAPPORT_ECHELLE_MAX = _decimal("RAPPORT_ECHELLE_MAX", 10.0)
# Spec 57 : écart toléré entre la somme des contributions et la différence des totaux d'une
# cascade, en part du plus grand total.
TOLERANCE_CASCADE = _decimal("TOLERANCE_CASCADE", 0.005)
# Spec 57 : mots qui font d'une colonne un objectif (cherchés parmi les mots de son nom).
MOTS_OBJECTIF = _liste(
    "MOTS_OBJECTIF", ["objectif", "cible", "budget", "prevu", "prevision", "plan", "target"]
)
# Spec 87 : un encadré ou un héros passe en notation compacte (« 16,9 M € ») dès ce seuil, en
# valeur absolue ; la valeur exacte reste dans les preuves.
SEUIL_COMPACT_ENCADRE = _entier("SEUIL_COMPACT_ENCADRE", 100_000)
# Spec 87 : sigles écrits en capitales dans un libellé tiré d'un nom de colonne (« CA 2024 »).
SIGLES_LIBELLES = _liste(
    "SIGLES_LIBELLES",
    [
        *("ca", "ht", "ttc", "tva", "pm", "kpi", "roi", "nps"),
        *("mape", "rmse", "mae", "auc", "rul", "hr", "ic", "ic95", "rte", "mw"),  # spec 113
    ],
)
# Spec 86 : plafond des décimales d'une étiquette de graphique (`encodage.decimales`), et écart
# (en part de la plus grande barre) sous lequel des barres paraissent égales (ECARTS_INVISIBLES).
MAX_DECIMALES_ETIQUETTE = _entier("MAX_DECIMALES_ETIQUETTE", 3)
SEUIL_ECARTS_INVISIBLES = _decimal("SEUIL_ECARTS_INVISIBLES", 0.05)

# Spec 04 : mémoire du projet, en caractères.
MAX_MEMOIRE_CARACTERES = _entier("MAX_MEMOIRE_CARACTERES", 4000)
MAX_NOTE_CARACTERES = _entier("MAX_NOTE_CARACTERES", 300)

# Spec 108 : où partent les traces, `{prefixe}` selon la région du compte (`eu.`, vide aux États-Unis…).
ADRESSE_LANGSMITH = _texte("ADRESSE_LANGSMITH", "https://{prefixe}api.smith.langchain.com")

# Spec 05 : décisions typées (Jev, `langchain-typesafe`, clé `TYPESAFE_API_KEY`).
# Identifiant figé, jamais `jev-latest` : les seuils ci-dessous se calibrent par modèle.
MODELE_DECISION = _texte("MODELE_DECISION", "jev-1.13.0")
# `CONSTAT_DECISIONS_ACTIVES=0` coupe la garde de périmètre et la polarité.
DECISIONS_ACTIVES = _texte("DECISIONS_ACTIVES", "1").lower() not in {"0", "false", "non", "no"}
# Probabilité de oui sous laquelle une demande est jugée hors sujet (bas : un doute passe).
SEUIL_HORS_SUJET = _decimal("SEUIL_HORS_SUJET", 0.15)
# Un message plus court (« ok », « oui ») n'est pas classé.
MIN_CARACTERES_GARDE = _entier("MIN_CARACTERES_GARDE", 12)
# Confiance sous laquelle une polarité devient NEUTRAL_CATEGORICAL, « à confirmer ».
SEUIL_CONFIANCE_POLARITE = _decimal("SEUIL_CONFIANCE_POLARITE", 0.6)

# Spec 42 : batteries Jev du tour (`nature`, `memoire`, `skill`) et du dépôt (`sensible`, `role`,
# `additivite`). Un mode par décision : `coupe` (pas posée), `ombre` (posée et journalisée, sans
# effet : défaut) ou `actif` (l'effet de la spec). `CONSTAT_JEV_<DECISION>`.
MODES_JEV = ("coupe", "ombre", "actif")


def _mode_jev(nom: str) -> str:
    brut = os.environ.get(f"CONSTAT_{nom}")
    if brut is None or not brut.strip():
        return "ombre"
    mode = brut.strip().lower()
    if mode not in MODES_JEV:
        raise ValueError(f"CONSTAT_{nom} doit valoir coupe, ombre ou actif, reçu : {brut!r}")
    return mode


JEV_NATURE = _mode_jev("JEV_NATURE")
# Spec 92 : l'aiguillage de ce qui est à enregistrer (`a_enregistrer`, puis `destination`).
JEV_A_ENREGISTRER = _mode_jev("JEV_A_ENREGISTRER")
# Spec 114 : une note ou un événement à ajouter est-il déjà dans le projet, ou le contredit-il.
JEV_DOUBLON = _mode_jev("JEV_DOUBLON")
SEUIL_JEV_DOUBLON = _decimal("SEUIL_JEV_DOUBLON", 0.7)
JEV_SKILL = _mode_jev("JEV_SKILL")
JEV_SENSIBLE = _mode_jev("JEV_SENSIBLE")
JEV_ROLE = _mode_jev("JEV_ROLE")
JEV_ADDITIVITE = _mode_jev("JEV_ADDITIVITE")


# Spec 75 : mode de chaque avertissement (`coupe`, `ombre`, `actif`), comme Jev (spec 42).
# `CONSTAT_AVERT_<CODE>` ; sans réglage, le mode par défaut écrit dans le registre.
def _mode_avert(code: str) -> str:
    nom = f"AVERT_{code}"
    brut = os.environ.get(f"CONSTAT_{nom}")
    if brut is None or not brut.strip():
        return _avertissements.mode_defaut(code)
    mode = brut.strip().lower()
    if mode not in MODES_JEV:
        raise ValueError(f"CONSTAT_{nom} doit valoir coupe, ombre ou actif, reçu : {brut!r}")
    return mode


for _code in _avertissements.REGISTRE:
    globals()[f"AVERT_{_code}"] = _mode_avert(_code)
# Seuils des effets en mode `actif` : `nature` (confiance d'au moins, pour refuser
# `composer_support` sous « question » ou « analyse »), `sensible` (au-dessus), `role` et
# `additivite` (confiance d'au moins). Spec 92 : `a_enregistrer` (à partir de, la queue du tour nomme
# la destination ; mesuré, décision 0028).
SEUIL_JEV_NATURE = _decimal("SEUIL_JEV_NATURE", 0.8)
SEUIL_JEV_A_ENREGISTRER = _decimal("SEUIL_JEV_A_ENREGISTRER", 0.3)
SEUIL_JEV_SENSIBLE = _decimal("SEUIL_JEV_SENSIBLE", 0.7)
SEUIL_JEV_ROLE = _decimal("SEUIL_JEV_ROLE", 0.7)
SEUIL_JEV_ADDITIVITE = _decimal("SEUIL_JEV_ADDITIVITE", 0.7)
# Spec 56 : Jev choisit la composition d'un graphique parmi les candidates de la règle. Même
# convention de modes ; en `actif`, sa réponse est publiée si sa confiance atteint le seuil.
JEV_COMPOSITION = _mode_jev("JEV_COMPOSITION")
SEUIL_JEV_COMPOSITION = _decimal("SEUIL_JEV_COMPOSITION", 0.6)
# Spec 112 : Jev choisit la trame d'une demande de tableau de bord. En `actif`, à confiance
# suffisante, la queue du tour la donne en entier, à la place des douze proposées.
JEV_TRAME = _mode_jev("JEV_TRAME")
SEUIL_JEV_TRAME = _decimal("SEUIL_JEV_TRAME", 0.6)
# Spec 78 : Jev choisit le gabarit d'une diapositive parmi les valides, et lit dans le message
# les demandes de composition et de répétition. Même convention de modes ; `ombre` par défaut.
JEV_GABARIT = _mode_jev("JEV_GABARIT")
SEUIL_JEV_GABARIT = _decimal("SEUIL_JEV_GABARIT", 0.6)
JEV_COMPOSITION_DEMANDEE = _mode_jev("JEV_COMPOSITION_DEMANDEE")
JEV_REPETITION_DEMANDEE = _mode_jev("JEV_REPETITION_DEMANDEE")

# Spec 16 : journal d'événements datés. Plafond de la section « Contexte métier » du contexte.
MAX_EVENEMENTS = _entier("MAX_EVENEMENTS", 200)
MAX_EVENEMENTS_CARACTERES = _entier("MAX_EVENEMENTS_CARACTERES", 1200)

# Spec 17 : base de connaissances. Taille d'un document déposé (Ko) et de son texte extrait.
MAX_DOCUMENT_KO = _entier("MAX_DOCUMENT_KO", 5000)
MAX_TEXTE_DOCUMENT = _entier("MAX_TEXTE_DOCUMENT", 200_000)
# Diapositives d'un `.pptx` et pages d'un `.pdf` lues au plus ; la suite est ignorée.
MAX_DIAPOSITIVES = _entier("MAX_DIAPOSITIVES", 500)
MAX_PAGES_DOCUMENT = _entier("MAX_PAGES_DOCUMENT", 500)
# Section « Documents du projet » de la tête (index).
MAX_INDEX_DOCUMENTS_CARACTERES = _entier("MAX_INDEX_DOCUMENTS_CARACTERES", 800)
# Section « Documents cités » de la queue (hors `MAX_QUEUE_CARACTERES`) : par document, puis en
# tout.
MAX_DOCUMENT_CARACTERES = _entier("MAX_DOCUMENT_CARACTERES", 4000)
MAX_DOCUMENTS_CARACTERES = _entier("MAX_DOCUMENTS_CARACTERES", 8000)
# Spec 35 : un passage de document tient sous `MAX_PASSAGE_CARACTERES` ; au-delà de
# `MAX_PASSAGES_PAR_DOCUMENT`, la fin du document n'est pas découpée (`passages_omis`).
MAX_PASSAGE_CARACTERES = _entier("MAX_PASSAGE_CARACTERES", 1200)
MAX_PASSAGES_PAR_DOCUMENT = _entier("MAX_PASSAGES_PAR_DOCUMENT", 400)
# Spec 18 : section « Skills » de la tête (index, nom et description).
MAX_INDEX_SKILLS_CARACTERES = _entier("MAX_INDEX_SKILLS_CARACTERES", 600)
# Taille lue d'un fichier de skill, en Ko de 1024 octets ; au-delà, le fichier est ignoré.
MAX_SKILL_KO = _entier("MAX_SKILL_KO", 64)
# Probabilité de oui (Jev) au-dessus de laquelle un document est jugé utile à la demande.
SEUIL_DOCUMENT_UTILE = _decimal("SEUIL_DOCUMENT_UTILE", 0.7)

# Spec 19 : marque à partir de liens. Délai d'une lecture d'adresse (s), taille lue (Ko de 1024
# octets), adresses par appel. `CONSTAT_LIENS_ACTIFS=0` coupe toute lecture d'adresse.
DELAI_LIEN_S = _entier("DELAI_LIEN_S", 10)
MAX_LIEN_KO = _entier("MAX_LIEN_KO", 2000)
MAX_LIENS = _entier("MAX_LIENS", 5)
LIENS_ACTIFS = _texte("LIENS_ACTIFS", "1").lower() not in {"0", "false", "non", "no"}

# Spec 20 : assistants intégrés (graphe `assistant`) et agents de l'utilisateur.
# Tokens de sortie de l'unique appel d'un assistant ; taille du message de données envoyé.
MAX_TOKENS_ASSISTANT = _entier("MAX_TOKENS_ASSISTANT", 8000)
MAX_ENTREE_ASSISTANT_CARACTERES = _entier("MAX_ENTREE_ASSISTANT_CARACTERES", 12_000)
# Spec 34 : connexions déclarées dans `$CONSTAT_DATA_DIR/connexions.json` (au-delà, fichier
# ignoré). Avant `MODELES_PERMIS` : le manifeste lit aussi les modèles des connexions.
MAX_CONNEXIONS = _entier("MAX_CONNEXIONS", 10)
# Modèles que la conversation, un projet ou un agent peuvent choisir (format de `MODEL`, lu par
# `init_chat_model`). Spec 33 : par défaut, les `id` de statut `courant` du manifeste
# (`constat/modeles.json`, puis `$CONSTAT_DATA_DIR/modeles.json`), lus au démarrage.
MODELES_PERMIS = _liste("MODELES_PERMIS", _permis_du_manifeste(DATA_DIR))
# Spec 60 : `MODELES_PERMIS` n'est qu'un instantané de l'import. `modeles.permis` relit le
# manifeste à chaque contrôle, sauf si la liste est fixée : variable d'environnement posée, ou
# `MODELES_PERMIS` remplacée par un autre objet que celui de l'import (une surcharge).
_MODELES_PERMIS_IMPORT = MODELES_PERMIS
MODELES_PERMIS_FIXES = bool(os.environ.get("CONSTAT_MODELES_PERMIS", "").strip())
# Taille d'un fichier `agents/<nom>.json`, en Ko de 1024 octets ; au-delà, l'agent vaut absent.
MAX_AGENT_KO = _entier("MAX_AGENT_KO", 16)

# Spec 33 : modèles et coût. Niveau de raisonnement : vide (défaut du fournisseur) ou un niveau
# du profil du modèle retenu (sinon ignoré). Budget en coût d'un fil, en dollars (spec 54 et 81 :
# 5 par défaut ; `0` le coupe, et le budget en tokens joue alors). Journal d'usage (`usage.jsonl`) :
# au-delà de cette taille, il devient `usage.1.jsonl`.
NIVEAU_RAISONNEMENT = _texte("NIVEAU_RAISONNEMENT", "")
BUDGET_COUT_PAR_FIL = _decimal("BUDGET_COUT_PAR_FIL", 5.0)
MAX_JOURNAL_USAGE_MO = _entier("MAX_JOURNAL_USAGE_MO", 5)

# Spec 54 : compaction d'un fil (décision 0013). Élagage des aperçus anciens d'`interroger` au-delà
# de `SEUIL_ELAGAGE_TOKENS` (taille du contexte du dernier appel), les `GARDER_APERCUS` plus
# récents gardés, par paliers de `PALIER_ELAGAGE` ; `CONSTAT_ELAGAGE=0` le coupe. Relais proposé
# au-delà de `SEUIL_RELAIS_TOKENS` : texte écrit par le code, sous `MAX_RELAIS_CARACTERES`, avec
# les `DEMANDES_DU_RELAIS` dernières demandes. Un appel dont le contexte dépasserait
# `MAX_CONTEXTE_APPEL_TOKENS` (borné par la fenêtre du modèle moins son plafond de sortie
# effectif, spec 81) n'est pas envoyé. Résumé par un modèle au relais : coupé par défaut
# (`CONSTAT_RESUME_PAR_MODELE=1`).
SEUIL_ELAGAGE_TOKENS = _entier("SEUIL_ELAGAGE_TOKENS", 40_000)
GARDER_APERCUS = _entier("GARDER_APERCUS", 6)
PALIER_ELAGAGE = _entier("PALIER_ELAGAGE", 8)
ELAGAGE = _texte("ELAGAGE", "1") != "0"
SEUIL_RELAIS_TOKENS = _entier("SEUIL_RELAIS_TOKENS", 60_000)
MAX_RELAIS_CARACTERES = _entier("MAX_RELAIS_CARACTERES", 3000)
DEMANDES_DU_RELAIS = _entier("DEMANDES_DU_RELAIS", 5)
MAX_CONTEXTE_APPEL_TOKENS = _entier("MAX_CONTEXTE_APPEL_TOKENS", 120_000)
RESUME_PAR_MODELE = _texte("RESUME_PAR_MODELE", "0").lower() in {"1", "true", "oui", "yes"}

# Spec 08 : relations entre sources. Part minimale des valeurs distinctes de la colonne de
# départ présentes dans la colonne d'arrivée pour proposer une relation.
SEUIL_INCLUSION_RELATION = _decimal("SEUIL_INCLUSION_RELATION", 0.9)

# Spec 27 : qualité déclarée et dérive au dépôt. Tests déclarés au plus par source ; dépôts
# gardés dans le journal ; part de lignes (de 0 à 1) au-delà de laquelle un redépôt est une
# dérive ; durée (secondes) qui borne ensemble les étapes 6 à 10 d'un dépôt.
MAX_TESTS_PAR_SOURCE = _entier("MAX_TESTS_PAR_SOURCE", 30)
# Spec 53 : un contrat importé est une donnée non fiable (nœuds YAML et profondeur au plus) ;
# l'archive OKF exportée (Ko au plus).
MAX_NOEUDS_IMPORT = _entier("MAX_NOEUDS_IMPORT", 20_000)
PROFONDEUR_IMPORT = _entier("PROFONDEUR_IMPORT", 20)
MAX_BUNDLE_KO = _entier("MAX_BUNDLE_KO", 20_000)
MAX_DEPOTS_JOURNALISES = _entier("MAX_DEPOTS_JOURNALISES", 20)
SEUIL_DERIVE_LIGNES = _decimal("SEUIL_DERIVE_LIGNES", 0.10)
DELAI_DEPOT_S = _entier("DELAI_DEPOT_S", 60)
# Spec 30 : requêtes certifiées par projet, au plus ; relancées au plus à chaque dépôt (les
# suivantes sont `a_relancer`) ; exemples de la queue du tour et taille de leur section.
MAX_REQUETES_CERTIFIEES = _entier("MAX_REQUETES_CERTIFIEES", 100)
MAX_RELANCES_AU_DEPOT = _entier("MAX_RELANCES_AU_DEPOT", 20)
MAX_EXEMPLES = _entier("MAX_EXEMPLES", 3)
MAX_EXEMPLES_CARACTERES = _entier("MAX_EXEMPLES_CARACTERES", 2400)

# Spec 39 : inférence au dépôt. Part des valeurs non vides (de 0 à 1) qui doivent passer le motif
# d'un type sémantique sans que le nom aide (80 % avec un nom qui correspond : constante du code) ;
# durée (secondes) au-delà de laquelle les calculs restants sont sautés (`inference_partielle`).
SEUIL_TYPE_SEMANTIQUE = _decimal("SEUIL_TYPE_SEMANTIQUE", 0.95)
DELAI_INFERENCE_S = _entier("DELAI_INFERENCE_S", 20)

# Spec 28 : contrôles de justesse d'une requête. Un `count` sous ce seuil dans un groupe est un
# petit effectif ; part de manquants (de 0 à 1) d'une colonne sommée ou moyennée qui avertit ;
# lignes « À vérifier » au plus sous l'aperçu.
SEUIL_PETIT_EFFECTIF = _entier("SEUIL_PETIT_EFFECTIF", 5)
SEUIL_MANQUANTS_ALERTE = _decimal("SEUIL_MANQUANTS_ALERTE", 0.1)
MAX_AVERTISSEMENTS_APERCU = _entier("MAX_AVERTISSEMENTS_APERCU", 5)

# Spec 38 : garde-fous statistiques. Requêtes de plus au plus par `interroger` (sous un délai total
# égal à `DELAI_REQUETE_S`) ; `CONSTAT_CONTROLES_STATISTIQUES=0` les coupe toutes.
MAX_REQUETES_DE_CONTROLE = _entier("MAX_REQUETES_DE_CONTROLE", 6)
CONTROLES_STATISTIQUES = _texte("CONTROLES_STATISTIQUES", "1") != "0"

# Spec 40 : contrôle des nombres de la réponse finale de chaque tour (signalement, jamais un
# blocage). `CONSTAT_CONTROLE_CONVERSATION=0` le coupe : rien n'est calculé ni posé.
CONTROLE_CONVERSATION = _texte("CONTROLE_CONVERSATION", "1") != "0"
# Spec 75 : plafond des calculs de réconciliation sans libellé cité ; quand la phrase cite les
# libellés des lignes opérandes, le calcul reste permis quel que soit le nombre de lignes.
MAX_LIGNES_RECONCILIEES = _entier("MAX_LIGNES_RECONCILIEES", 6)

# Spec 37 : décomposition d'un écart (`/pourquoi`). Modalités gardées par dimension (les suivantes
# sont réunies en `autres`), dimensions prises par défaut, valeurs distinctes au plus d'une
# dimension prise par défaut, taille de la section de la queue du tour.
DECOMPOSITION_MODALITES = _entier("DECOMPOSITION_MODALITES", 12)
DECOMPOSITION_DIMENSIONS = _entier("DECOMPOSITION_DIMENSIONS", 6)
DECOMPOSITION_VALEURS_MAX = _entier("DECOMPOSITION_VALEURS_MAX", 50)
MAX_DECOMPOSITION_CARACTERES = _entier("MAX_DECOMPOSITION_CARACTERES", 1500)

# Spec 31 : sens du texte d'un support. `avertissement` (défaut : publié, signalé dans la fiche),
# `bloquant` (un constat de direction, de superlatif ou de pic refuse le texte du modèle) ou
# `coupe` (rien n'est contrôlé). Une autre valeur vaut `avertissement`.
CONTROLE_SENS = _texte("CONTROLE_SENS", "avertissement").lower()
# Décision 0009 : Jev lit les phrases sans verbe du lexique (sans leurs nombres). Coupé par défaut.
SENS_PAR_JEV = _texte("SENS_PAR_JEV", "0").lower() in {"1", "true", "oui", "yes"}
SEUIL_CONFIANCE_SENS = _decimal("SEUIL_CONFIANCE_SENS", 0.7)
# Spec 50, partie 2 (décision 0011, proposée) : `interroger` accepte une `mesure` que le code
# compile en SQL. Coupée par défaut : le schéma de l'outil et la tête restent ceux d'avant.
MESURE_COMPILEE = _texte("MESURE_COMPILEE", "0").lower() in {"1", "true", "oui", "yes"}
# Bornes d'une `mesure` : filtres par appel, valeurs par filtre.
# Spec 79 (décision 0023) : le compositeur reprend la mise en scène du support (plan, analyses
# dérivées, une critique) dans `composer_support`. Coupé par défaut : activer est une décision de
# l'auteur (coût). Lu à la construction des outils, comme `MESURE_COMPILEE`.
COMPOSITEUR = _texte("COMPOSITEUR", "0").lower() in {"1", "true", "oui", "yes"}
# Analyses dérivées que le compositeur peut écrire par support, plan et révision réunis.
MAX_ANALYSES_COMPOSITEUR = _entier("MAX_ANALYSES_COMPOSITEUR", 2)
MAX_FILTRES_MESURE = _entier("MAX_FILTRES_MESURE", 5)
MAX_VALEURS_FILTRE_MESURE = _entier("MAX_VALEURS_FILTRE_MESURE", 50)

# Spec 32 : journal des corrections (`journal.jsonl` du projet), en Mo ; au-delà, il devient
# `journal.1.jsonl` (un seul ancien fichier gardé).
MAX_JOURNAL_MO = _entier("MAX_JOURNAL_MO", 5)
# Spec 44 : nombre de questions de départ proposées par `suggestions.suggerer`.
MAX_SUGGESTIONS = _entier("MAX_SUGGESTIONS", 5)
# Spec 32 : interrupteurs d'ablation, pour le banc et les evals (pas pour l'usage). Chaque nom
# retire sa section du contexte (tête ou queue). Vide par défaut ; un nom inconnu est refusé ici.
SECTIONS_ABLATION = (
    "glossaire",
    "metriques",
    "relations",
    "valeurs",
    "exemples",
    "evenements",
    "contrat",
)
CONTEXTE_SANS = _liste("CONTEXTE_SANS", [])
if inconnus := [nom for nom in CONTEXTE_SANS if nom not in SECTIONS_ABLATION]:
    raise ValueError(
        f"CONSTAT_CONTEXTE_SANS : nom inconnu {', '.join(inconnus)} ; "
        f"noms permis : {', '.join(SECTIONS_ABLATION)}."
    )

# Spec 52 : relecture d'un support (assistant `relire`). Remarques gardées au plus et longueur
# d'une remarque ; les tableaux montrés au relecteur suivent `MAX_LIGNES_APERCU`. Dans le message
# de données : longueur d'un texte du support, d'une cellule, constats du code et événements de
# la période au plus.
MAX_REMARQUES_RELECTURE = _entier("MAX_REMARQUES_RELECTURE", 12)
LONGUEUR_REMARQUE_RELECTURE = _entier("LONGUEUR_REMARQUE_RELECTURE", 300)
LONGUEUR_TEXTE_RELECTURE = _entier("LONGUEUR_TEXTE_RELECTURE", 600)
LONGUEUR_CELLULE_RELECTURE = _entier("LONGUEUR_CELLULE_RELECTURE", 40)
MAX_CONSTATS_RELECTURE = _entier("MAX_CONSTATS_RELECTURE", 20)
MAX_EVENEMENTS_RELECTURE = _entier("MAX_EVENEMENTS_RELECTURE", 10)


# Spec 62 (décision 0019) : `$CONSTAT_DATA_DIR/reglages.json` s'applique en dernier, après
# l'environnement (une variable `CONSTAT_<NOM>` posée l'emporte). Fichier illisible ou valeur
# refusée : ignorés et listés dans `REGLAGES_IGNORES`, jamais une exception.
def _appliquer_reglages_utilisateur() -> tuple[dict, list]:
    from constat import reglages_defs  # import différé : sans `config`, à l'appel seulement

    valeurs, ignores = reglages_defs.charger(DATA_DIR)
    globals().update(valeurs)
    return valeurs, ignores


REGLAGES_UTILISATEUR, REGLAGES_IGNORES = _appliquer_reglages_utilisateur()
