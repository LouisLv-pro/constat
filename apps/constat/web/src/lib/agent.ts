// Serveur LangGraph local, lancé par `langgraph dev`.
// `VITE_AGENT_URL` (environnement de Vite) vise un autre serveur : le bac à sable (décision 0032).
export const AGENT_URL: string = import.meta.env.VITE_AGENT_URL ?? "http://localhost:2024";
// Nom du graphe de conversation dans `langgraph.json`.
export const ASSISTANT_ID = "agent";
// Graphe sans modèle qui gère les projets, appelé par `lib/projets.ts` seulement.
export const PROJET_ASSISTANT_ID = "projet";
// Graphe `assistant` (spec 20) : un appel au modèle sans fil, qui propose sans rien écrire.
export const ASSISTANT_ASSISTANT_ID = "assistant";
