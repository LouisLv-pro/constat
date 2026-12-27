# Articles scientifiques

Les 31 articles arXiv référencés dans le projet, et la partie de Constat qu'ils ont nourrie.

« Résumé » : seul le résumé a été lu.

## Écrire du SQL juste

| Article                                                                                                                                                                | Utilisé dans                                                                      |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| [Text-to-SQL Empowered by Large Language Models: A Benchmark Evaluation](https://arxiv.org/abs/2308.15363) (DAIL-SQL), Gao et al., 2023                                | Requêtes certifiées                                                               |
| [CHESS: Contextual Harnessing for Efficient SQL Synthesis](https://arxiv.org/abs/2405.16755), Talaei et al., 2024                                                      | Liaison aux valeurs                                                               |
| [CodeS: Towards Building Open-source Language Models for Text-to-SQL](https://arxiv.org/abs/2402.16347), Li et al., 2024                                               | Liaison aux valeurs                                                               |
| [The Death of Schema Linking? Text-to-SQL in the Age of Well-Reasoned Language Models](https://arxiv.org/abs/2408.07702), Maamari et al., 2024                         | Détail gradué des colonnes                                                        |
| [E-SQL: Direct Schema Linking via Question Enrichment in Text-to-SQL](https://arxiv.org/abs/2409.16751), Caferoğlu et al., 2024                                        | Détail gradué des colonnes                                                        |
| [NL2SQL-BUGs: A Benchmark for Detecting Semantic Errors in NL2SQL Translation](https://arxiv.org/abs/2503.11984), Liu et al., 2025                                     | Contrôles de justesse                                                             |
| [Can AI Agents Answer Your Data Questions? A Benchmark for Data Agents](https://arxiv.org/abs/2603.20576), Ma et al., 2026                                             | Contrôles de justesse                                                             |
| [Semantic Layers for Reliable LLM-Powered Data Analytics: A Paired Benchmark of Accuracy and Hallucination](https://arxiv.org/abs/2604.25149), Rumiantsau et al., 2026 | Métriques nommées, [décision 0011](decisions/0011-mesure-compilee-par-le-code.md) |

## Prouver un chiffre, ne pas trop en dire

| Article                                                                                                                                                        | Utilisé dans                |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------- |
| [Proof-Carrying Numbers (PCN): A Protocol for Trustworthy Numeric Answers from LLMs via Claim Verification](https://arxiv.org/abs/2509.06902), Solatorio, 2025 | Chiffres de la conversation |
| [DataNarrative: Automated Data-Driven Storytelling with Visualizations and Texts](https://arxiv.org/abs/2408.05346), Islam et al., 2024                        | Sens du texte               |
| [Are UFOs Driving Innovation? The Illusion of Causality in Large Language Models](https://arxiv.org/abs/2410.11684), Carro et al., 2024                        | Sens du texte               |
| [Ice Cream Doesn't Cause Drowning: Benchmarking LLMs Against Statistical Pitfalls in Causal Inference](https://arxiv.org/abs/2505.13770), Du et al., 2025      | Garde-fous statistiques     |
| [Can LLM Coding Agents Reason About Time Series?](https://arxiv.org/abs/2606.16545), Rechtorík et al., 2026. Résumé                                            | Garde-fous statistiques     |

## Expliquer un écart, retrouver un passage

| Article                                                                                                                                          | Utilisé dans             |
| ------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------ |
| [InsightBench: Evaluating Business Analytics Agents Through Multi-Step Insight Generation](https://arxiv.org/abs/2407.06423), Sahu et al., 2024  | Décomposition d'un écart |
| [A Unified Approach to Interpretable Causal Root Cause Attribution](https://arxiv.org/abs/2608.29735), Zhou et al., 2026                         | Décomposition d'un écart |
| [BEIR: A Heterogenous Benchmark for Zero-shot Evaluation of Information Retrieval Models](https://arxiv.org/abs/2104.08663), Thakur et al., 2021 | Passages de documents    |

## Tenir le contexte, tenir la sécurité

| Article                                                                                                                                                                         | Utilisé dans                                              |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| [The Complexity Trap: Simple Observation Masking Is as Efficient as LLM Summarization for Agent Context Management](https://arxiv.org/abs/2508.21433), Lindenbauer et al., 2025 | [Décision 0013](decisions/0013-compaction-par-le-code.md) |
| [LongDS-Bench: On the Failure of Long-Horizon Agentic Data Analysis](https://arxiv.org/abs/2605.30434), Xu et al., 2026. Résumé                                                 | [Décision 0013](decisions/0013-compaction-par-le-code.md) |
| [The Attacker Moves Second: Stronger Adaptive Attacks Bypass Defenses Against LLM Jailbreaks and Prompt Injections](https://arxiv.org/abs/2510.09023), Nasr et al., 2025        | Durcissement                                              |

## La mémoire d'un agent

Lus en résumé, pour préparer une mémoire à deux niveaux (par projet et commune à tous) qui n'est pas encore codée.

- [Reflexion: Language Agents with Verbal Reinforcement Learning](https://arxiv.org/abs/2303.11366), Shinn et al., 2023
- [Generative Agents: Interactive Simulacra of Human Behavior](https://arxiv.org/abs/2304.03442), Park et al., 2023
- [Cognitive Architectures for Language Agents](https://arxiv.org/abs/2309.02427) (CoALA), Sumers et al., 2023
- [MemGPT: Towards LLMs as Operating Systems](https://arxiv.org/abs/2310.08560), Packer et al., 2023
- [Evaluating Very Long-Term Conversational Memory of LLM Agents](https://arxiv.org/abs/2402.17753) (LoCoMo), Maharana et al., 2024
- [LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory](https://arxiv.org/abs/2410.10813), Wu et al., 2024
- [Zep: A Temporal Knowledge Graph Architecture for Agent Memory](https://arxiv.org/abs/2501.13956), Rasmussen et al., 2025
- [A-MEM: Agentic Memory for LLM Agents](https://arxiv.org/abs/2502.12110), Xu et al., 2025
- [Memory Injection Attacks on LLM Agents via Query-Only Interaction](https://arxiv.org/abs/2503.03704) (MINJA), Dong et al., 2025
- [Mem0: Building Production-Ready AI Agents with Scalable Long-Term Memory](https://arxiv.org/abs/2504.19413), Chhikara et al., 2025
- [Memory in the Age of AI Agents](https://arxiv.org/abs/2512.13564), Hu et al., 2025
- [From Untrusted Input to Trusted Memory: A Systematic Study of Memory Poisoning Attacks in LLM Agents](https://arxiv.org/abs/2606.04329), Dash et al., 2026
