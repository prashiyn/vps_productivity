---
name: wct-consult-docs
description: Routes agent reading to the correct VPS WCT specification docs. Use when clarifying product behaviour, domain fields, schema, AI contracts, screens, roadmap scope, or before implementing a feature.
---

# Consult WCT Docs

`/docs` is the source of truth. Read the minimum set for the question; do not invent fields or screens.

## Doc router

| Question about… | Read |
|-----------------|------|
| Problem, principles, MVP boundary, success bar | `00_PRODUCT_CHARTER.md` |
| Entities, statuses, ownership, threads, masters | `01_DOMAIN_MODEL.md` |
| Screens, flows, acceptance tests, deferred UX | `02_MVP_FUNCTIONAL_SPEC.md` |
| Phase order / what not to build yet | `03_ROADMAP.md` |
| Stack, topology, adapters, auth, env | `04_ARCHITECTURE_AND_BUILD_DECISION.md` |
| Tables, enums, indexes, derived states | `05_DATA_SCHEMA.md` |
| Gmail, classify/extract, confidence, prompts | `06_EMAIL_INTELLIGENCE_AND_AI_SPEC.md` |
| Repo layout, slice order, DoD, prompts | `07_CURSOR_BUILD_PLAN.md` |
| Index / naming | `README.md` |

## Conflict resolution

1. Principles in `00` override convenience.
2. Domain in `01` + schema in `05` override ad-hoc columns.
3. Screen behaviour in `02` overrides UI inventiveness.
4. AI contracts in `06` override free-form model output.
5. Build order in `07` overrides "build everything" urges.

## Architecture note

Green-field is **decided** (`04`). Ignore Frappe path A/C recommendations remaining in `00` §7 as historical; implement Next.js + FastAPI + Postgres.
