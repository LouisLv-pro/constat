# 0019 : Un réglage du harnais peut être modifié dans l'app, dans un fichier de l'utilisateur

Date : 2026-12-13. Statut : acceptée. Amende le principe « tout réglage est dans `config.py`,
surchargé par `CONSTAT_<NOM>` » : une troisième source s'ajoute, entre les deux.

## Contexte

`config.py` lit l'environnement une fois, à l'import. La rubrique Général affiche douze réglages
en lecture seule et renvoie à `config.py` ou à une variable d'environnement. Changer une valeur
demande donc d'éditer un fichier et de relancer le serveur.

Tout le code lit `config.<NOM>` au moment de l'appel (jamais `from constat.config import
<NOM>`), pour que les tests puissent modifier une valeur. Changer l'attribut du module suffit
donc à changer le comportement dès l'appel suivant.

## Décision

1. **Un fichier de l'utilisateur** : `$CONSTAT_DATA_DIR/reglages.json`, un objet
   `{"<NOM>": valeur}`. Il ne porte que des réglages de la liste blanche de `reglages.py`.
2. **Ordre : environnement, puis fichier, puis défaut.** Une variable `CONSTAT_<NOM>` posée
   l'emporte toujours : c'est par elle que les evals et les tests fixent un modèle ou un
   plafond, et un fichier ne doit pas pouvoir les fausser. L'interface affiche alors le réglage
   comme « fixé par l'environnement » et ne propose pas de le modifier.
3. **Application sans redémarrage** : à l'enregistrement, la valeur est validée (type et
   bornes déclarés avec le réglage), écrite dans le fichier, puis posée sur le module `config`.
   Elle vaut dès le message suivant. Au démarrage, `config.py` applique le fichier après
   l'environnement.
4. **Seule la liste blanche est modifiable.** Les autres réglages de `config.py` (budgets du
   contexte, modes de Jev, contrôles) restent des réglages de développeur : fichier ou
   environnement.
5. **Un fichier illisible ou une valeur hors bornes est ignoré**, réglage par réglage, et
   l'interface le dit. Le serveur démarre toujours. Amendé par la spec 94 : le modèle par défaut
   d'un fournisseur non connecté n'est pas ignoré, sa clé n'étant peut-être pas encore chargée.

L'ordre diffère de celui des clés (décision 0018, où le trousseau l'emporte sur le `.env`) :
une clé saisie dans l'app remplace une clé, alors qu'une variable `CONSTAT_<NOM>` est un choix
délibéré de celui qui lance le serveur.

## Écarté

- **Le fichier l'emporte sur l'environnement** : `CONSTAT_MODEL=… pnpm evals constat` ne
  testerait plus le modèle demandé.
- **Tous les réglages de `config.py` dans l'interface** (une centaine) : la plupart n'ont de
  sens que pour un développeur, et plusieurs coupent des garde-fous.
- **Un réglage par projet** : aucun besoin aujourd'hui ; le modèle du projet existe déjà
  (spec 33).
- **Relancer le serveur à chaque changement** : c'est le défaut que la demande veut corriger.
