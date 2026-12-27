# 0032 : Essais de bout en bout avec Playwright, sur un bac à sable et un faux modèle

Date : 2026-12-24. Statut : acceptée.

## Contexte

Les tests existants s'arrêtent à la frontière de chaque moitié : pytest joue l'agent sans
interface, vitest joue les composants sans agent. Rien ne vérifie qu'un clic produit son effet
jusqu'au fichier écrit. Les défauts de l'essai réel du 2026-12-22 (chat, rechargement) étaient tous
sur cette frontière. Les preuves dans le navigateur se faisaient à la main, avec une modification
locale de `lib/agent.ts` à annuler ensuite.

## Décision

1. **`@playwright/test`**, dépendance de développement de `apps/constat/web`. Les essais sont dans
   `apps/constat/web/e2e/`, en fichiers `*.e2e.ts` (vitest ne les ramasse pas).
2. **Un bac à sable** (`e2e/bac/`) : le vrai agent (`langgraph dev`) et la vraie interface (Vite),
   sur des ports libres, avec un dossier des données, un dossier personnel et un trousseau
   jetables. Il refuse les ports 2024 et 1420. La même commande (`pnpm bac`) sert à piloter l'app à la main.
3. **Un faux modèle** : un serveur local compatible avec l'API d'OpenAI, déclaré comme connexion
   locale (spec 34, `connexions.json`). Aucun code de l'agent ne change pour les essais. Il choisit
   sa réponse d'après le dernier message reçu, sans compteur : un rechargement ou une reprise
   retombe sur la bonne étape.
4. **`VITE_AGENT_URL`** : l'interface lit l'adresse de l'agent dans l'environnement de Vite, avec
   `http://localhost:2024` par défaut. Aucun fichier `.env`.
5. **Hors de `pnpm check`** : `pnpm e2e`, à lancer avant une PR qui touche l'interface.

## Écarté

- **Dans `pnpm check`** : plusieurs minutes et deux serveurs de plus à chaque push. À revoir si les essais restent stables et courts.
- **Un faux modèle dans l'agent** (variable qui remplace `init_chat_model`) : du code de production
  qui ne sert qu'aux essais, et le pilote `compatible` ne serait pas essayé.
- **Simuler l'agent dans le navigateur** (`page.route`) : ne prouve pas la frontière, qui est le but.
- **Le vrai modèle** : coût, réseau, réponses variables. Les evals s'en chargent.
- **`playwright-cli` seul** : bon pour explorer, sans suite rejouable.

## Conséquences

- Playwright télécharge son Chromium (`pnpm --filter constat exec playwright install
chromium-headless-shell`), une fois par version.
- Un essai de bout en bout ne dit rien de la qualité des réponses du modèle.
- Jev et LangSmith restent coupés dans le bac : aucune clé n'y entre.
