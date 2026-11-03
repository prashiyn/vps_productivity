# 13 — Phase 2: Business Threads (current spec)

This is the **current Phase 2 spec**. `10_PHASE2_BUSINESS_THREADS_SPEC.md` is the earlier
slice plan; where they differ, follow this document and the shipped code. `11` and `12`
remain the specs for finance and purchase orders.

Phase 2 turns a classified, owned object into a case someone can finish inside WCT:
tasks, a dated follow-up, a waiting register, confirmed commitments, and a History view
of every load-bearing change.

## 1. What is already shipped

Do not rebuild these.

- **Taxonomy.** The classifier label is `business_object.primary_category`. The summary
  prompt family is `summary_family` (`docs/08`, `docs/09`). There is no `category_bucket`
  and no `category_label`. Family ids such as `engineering_project` and
  `commercial_business` are prompt families, not object types and not classifier outputs.
- **Object types** (`backend/app/models/enums.py`): `rfq`, `service_request`,
  `supplier_quote`, `meeting`, `event`, `information`, `task`, `purchase`,
  `purchase_order`, `finance_accounts`, `engineering`. Do not add `engineering_project`.
- **Category → type** (manual-only labels are not auto-created):

  | Classifier label | Object type |
  |---|---|
  | `RFQ` | `rfq` |
  | `INQUIRY` | `information` |
  | `SERVICE_REQUEST` | `service_request` |
  | `SUPPLIER_COMMUNICATION` | `supplier_quote` |
  | `PURCHASE` | `purchase` |
  | `PURCHASE_ORDER` | `purchase_order` |
  | `COMMERCIAL`, `INVOICE`, `FINANCE_ACCOUNTS` | `finance_accounts` |
  | `ENGINEERING`, `PROJECT` | `engineering` |
  | `MEETING` | `meeting` |
  | `EVENT` | `event` |
  | `PUBLICATION`, `DUBIOUS` | `information` (`DUBIOUS` stays on the Work List) |
  | `IGNORE` | no object (manual only) |

- **Owners.** The accountable owner is an `assignee` (`owner_id`). A task assignee and a
  follow-up owner are login users (`app_user`). My Work matches the signed-in user to
  assignee rows by email.
- **Thread enrichment** with confirm-before-apply, including category-aware re-summary
  (`summarize` already receives `primary_category`).
- **Follow-up tag** and the quotation-silence job that sets and clears it.
- **At-risk** from overdue, inactivity, and long external waits, using Admin
  `waiting_external_days` (default 5).
- **Commitment rows** stored when enrichment is confirmed, and shown on the thread.
- **My Work** “Tasks assigned to me”, and Control Tower waiting counts.
- **`audit_log`** written on load-bearing changes. It is not yet shown.

## 2. What this phase adds

```mermaid
flowchart LR
  thread[BusinessThread]
  tasks[TaskLifecycle]
  follow[DatedFollowUp]
  waiting[WaitingRegister]
  commits[CommitmentViews]
  history[AuditHistory]
  thread --> tasks
  thread --> follow
  thread --> waiting
  thread --> commits
  thread --> history
```

### 2.1 Schema

On `business_object` only:

| Column | Meaning |
|---|---|
| `waiting_since` | Set when status enters `waiting_internal` or `waiting_external`. Cleared on any other status. |
| `follow_up_at` | When to chase. |
| `follow_up_note` | Why. |
| `follow_up_owner_id` | `app_user`. Who chases. |

No new object type. No `category_bucket`.

### 2.2 Tasks

On the parent thread the user can create, edit, complete, and block a child task, and
promote one task’s title to the parent’s `next_action`. Create writes a `task_created`
activity and an audit row. Complete writes `task_completed` and sets the task status to
`done` and the universal status to `completed`. Block sets `task_status=blocked` and
stores `blocked_reason`. The assignee is an `app_user`.

### 2.3 Follow-ups

The tag remains the marker. The three columns are the schedule.

- Setting a date also sets the `follow_up` tag.
- Clearing the tag clears `follow_up_at`, `follow_up_note`, and `follow_up_owner_id`.
- The quotation-silence job keeps setting and clearing the tag. When it sets the tag and
  the date is empty, it fills `follow_up_at` from the object due date, or three days out.
- A follow-up is **not** a commitment.
- Due and overdue follow-ups owned by the signed-in user appear in My Work and in at-risk
  when `follow_up_at` is past.
- One action promotes the note into `next_action`. Another converts it into a child task
  and clears the schedule.

### 2.4 Waiting register

A screen grouped into internal and external, with days waiting (from `waiting_since`,
falling back to last activity for rows that predate the column), owner, and last activity.
External includes supplier waits (`customer_or_supplier = supplier`).

At-risk uses the existing Admin `waiting_external_days` for both directions, measured from
`waiting_since` when it is set. There is no second threshold.

Control Tower waiting counts open this screen.

### 2.5 Commitments

`extract_commitments` suggests `{party, text, due}` from the thread. Nothing is written
until the user confirms. The thread list stays the `commitment` table.

Two cross-object views:

- **What did we promise?** `party = vps`, open.
- **What did they promise?** `party in (customer, supplier)`, open.

An open VPS commitment with `due_at` in the past marks its object at-risk and is counted
in the management digest.

### 2.6 History

The thread has a History view over `audit_log` for that object: who, when, old value, new
value, reason. Filterable by field.

## 3. Out of this phase

Ask VPS, outbound mail, calendar write-back, a new engineering type, and the publications
export.

## 4. Acceptance

Ownership in tests is an assignee matched by email to the login user (`docs/10` §13).

Exit check: one live RFQ and one live service case run to completion inside WCT — a call
log, a file, tasks, a waiting state, and commitments — with every load-bearing change
visible in History.
