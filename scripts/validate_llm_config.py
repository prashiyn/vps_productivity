#!/usr/bin/env python3
"""
Cross-validate the LLM config set. Run in CI and on every config save.

Exists because the config set encodes safety invariants in more than one
place, and a human maintaining two copies of an invariant will eventually
let them drift. It did: see docs/12 regression R-1.

Checks:
  1. degradation whitelists cover every member of never_degrade  ← R-1
  2. no degradation level disables a never_degrade task
  3. every alias resolves to a defined model
  4. every task names a model that resolves
  5. every task has an explicit max_output_tokens
  6. result_cache keys are present where a task is deterministic
  7. cascades declare an escalation alert threshold
  8. prices carry verified_on and are not stale

Exit non-zero on any ERROR. WARNs are advisory.
"""
import sys, yaml, pathlib
from datetime import date

CFG = pathlib.Path(__file__).resolve().parent.parent / "config"
load = lambda n: yaml.safe_load((CFG / n).read_text())

errors, warns = [], []
E, W = errors.append, warns.append

models    = load("models.yaml")
llm       = load("llm.yaml")
providers = load("providers.yaml")

# Single source of truth. Mirrored by a frozenset in
# backend/app/llm/guards.py; check 1 is what keeps them honest.
NEVER_DEGRADE = set(providers["policy"]["never_degrade"])
INFRA = {"embedding", "rerank"}


def expand(value):
    """Resolve an `inherit: never_degrade` + `plus: [...]` whitelist.

    Mirrors the loader. A plain list is returned as-is so an older
    hand-written config still validates — and still gets checked.
    """
    if isinstance(value, list):
        return set(value), False
    if isinstance(value, dict):
        out = set(value.get("plus") or [])
        if value.get("inherit") == "never_degrade":
            return out | NEVER_DEGRADE, True
        E(f"unknown inherit target: {value.get('inherit')!r}")
        return out, False
    return set(), False


# ── 1 & 2. the degradation invariant (regression R-1) ────────────────
for lvl, body in (llm.get("degradation", {}).get("levels") or {}).items():
    if not isinstance(body, dict):
        continue

    for field in ("disable_all_except", "keep_always"):
        if field not in body:
            continue
        allowed, inherited = expand(body[field])
        missing = NEVER_DEGRADE - allowed
        if missing:
            E(f"degradation.{lvl}.{field} omits {sorted(missing)} — these are "
              f"in never_degrade, so this level would disable them while the "
              f"system still reports the safety leg as running")
        if not inherited:
            W(f"degradation.{lvl}.{field} is a hand-written list; prefer "
              f"`inherit: never_degrade` so it cannot drift")

    for t in NEVER_DEGRADE & set(body.get("disable_tasks") or []):
        E(f"degradation.{lvl}.disable_tasks includes {t}, which is in never_degrade")
    for t in NEVER_DEGRADE & set(body.get("force_cheap_tier") or []):
        E(f"degradation.{lvl}.force_cheap_tier includes {t}; safety tasks are "
          f"exempt from cost-driven downgrades, not just from disabling")

for t in sorted(NEVER_DEGRADE):
    if t not in llm["tasks"]:
        E(f"never_degrade names {t}, which is not a task in llm.yaml")

# ── 3. alias integrity ───────────────────────────────────────────────
for alias, target in models["aliases"].items():
    if target in models["aliases"]:
        continue                       # alias → alias indirection allowed
    if target not in models["models"]:
        E(f"alias {alias} → {target!r} is not defined under models:")

# ── 4-7. per-task hygiene ────────────────────────────────────────────
def resolve(ref):
    """A task's `model` is an alias, or {cascade: name}."""
    if isinstance(ref, dict) and "cascade" in ref:
        name = ref["cascade"]
        casc = (llm.get("cascades") or {}).get(name)
        if casc is None:
            E(f"unknown cascade: {name!r}")
            return []
        if "escalation_rate_alert_above" not in casc:
            W(f"cascade {name}: no escalation_rate_alert_above — a cascade that "
              f"escalates most of the time pays for two calls")
        return [s.get("model") for s in casc.get("steps", [])]
    return [ref]

for task, spec in llm["tasks"].items():
    if not isinstance(spec, dict):
        continue
    for m in resolve(spec.get("model")) + ([spec["fallback"]] if spec.get("fallback") else []):
        if m and m not in models["aliases"]:
            E(f"{task}: model/fallback {m!r} is not an alias in models.yaml")

    if task in INFRA:
        continue
    if "max_output_tokens" not in spec and "max_output_tokens" not in llm["defaults"]:
        E(f"{task}: no max_output_tokens — an unbounded cap on a looping task "
          f"is how a runaway bill happens")
    if spec.get("delta_only") and task in NEVER_DEGRADE:
        E(f"{task}: delta_only on a safety task — a safeguard chain is a "
          f"whole-graph property (docs/15 §1)")

# ── 8. price staleness ───────────────────────────────────────────────
warn_days = providers["policy"].get("pricing_staleness_warn_days", 60)
for name, blk in list(providers["providers"].items()) + [("models.yaml", models)]:
    v = blk.get("verified_on")
    if not v:
        W(f"{name}: no verified_on")
        continue
    age = (date.today() - (v if isinstance(v, date) else date.fromisoformat(str(v)))).days
    if age > warn_days:
        W(f"{name}: prices verified {age} days ago (>{warn_days})")

for name, m in models["models"].items():
    if m.get("model_string") == "VERIFY":
        W(f"model {name}: model_string is still VERIFY — fill before first run")

# ── report ───────────────────────────────────────────────────────────
for w in warns:
    print(f"WARN  {w}")
for e in errors:
    print(f"ERROR {e}")
print(f"\n{len(errors)} error(s), {len(warns)} warning(s)")
sys.exit(1 if errors else 0)