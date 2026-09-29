---
name: wct-mvp-build
description: Builds the VPS Work Control Tower MVP one vertical slice at a time per docs/07. Use when scaffolding, implementing slices 0–11, or when the user asks to build, continue, or ship the next slice of WCT.
---

# WCT MVP Build (Slice Workflow)

## Before any code

1. Identify the **current slice** (0–11) from `/docs/07_CURSOR_BUILD_PLAN.md` §3–§4. Ask the user if unclear.
2. Read only the docs that slice needs (use skill `wct-consult-docs`).
3. Do not implement later slices or Phase 2+ features.

## Per-slice checklist

Copy and track:

```
Slice N Progress:
- [ ] Scope understood from 07 §4
- [ ] Relevant docs read (00–07 as needed)
- [ ] Implementation matches schema/contracts/screens
- [ ] Definition-of-done checks pass
- [ ] No future-phase scaffolding added
```

## Slice map (short)

| Slice | Focus | Key docs |
|-------|--------|----------|
| 0 | Monorepo, compose, auth, health | 04, 07 |
| 1 | Schema + object engine + audit | 05, 01 |
| 2 | Gmail → raw_email (no classify) | 06 §2–3, skill `wct-gmail-workspace` |
| 3 | Classify + extract + apply ★ | 06, 05 |
| 4 | Triage UI + API | 02 Screen 1 |
| 5 | Business Thread (read) | 02 Screen 3 |
| 6 | Work List + presets | 02 Screen 2, 05 §10 |
| 7 | My Work + Control Tower | 02 Screens 4–5 |
| 8 | Enrichment (notes/calls) | 02 §5, 06 §7.3 |
| 9 | Masters/Admin + routing | 02 Screen 6 |
| 10 | Notifications + digests | 02 §8 |
| 11 | Acceptance harness | 02 §9 |

## Cursor prompt source

Prefer the paste-ready prompt in `/docs/07` for the current slice; adapt paths to this repo (`vps_productivity`).

## Done means

Slice **definition-of-done** in `07` §4 is met. For MVP ship: slices 0–11 **and** eight criteria in `02` §9.
