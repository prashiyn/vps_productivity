# WCT roles & RBAC (frozen)

Source of truth for login roles, member My Work, and Admin user management.
Supersedes ad-hoc notes; implement against this doc.

## Identity model

| Table | Purpose |
|-------|---------|
| `app_user` | Login identity (Google OAuth). Holds `role`. |
| `assignee` | Work ownership / mailbox people. **No role column.** |

Match login → ownership by **email equality** (case-insensitive).

### Option C (Admin UX)

- **Users (login)** is the only place to set/edit `app_user.role`.
- **Assignable owners** show a read-only **Login role** chip when an `app_user` exists for that email, plus **Edit in Users**.
- **Enable login** on an assignee creates `app_user` (default `member`) if missing. Do not enable login for shared/group mailboxes unless intentional.

`admin` and `manager` have the same capabilities for now (`admin` ≡ `manager`).

## Auth

- Google OAuth only (local bypass when `GOOGLE_CLIENT_ID` is empty).
- Allowed email domain: `GOOGLE_ALLOWED_DOMAIN` (production: `vpstechnics.in`).
- New OAuth users default to `member` unless an Admin already created the row with another role.
- Local no-OAuth shared `dev@…` user remains `manager` for diagnostics.

## Roles

### Manager / Admin

- Full nav: Triage, Work List, My Work, Control Tower, Admin.
- Full object visibility and mutations (existing behaviour).
- Management digests + personal digests.

### Member

**Nav / home**

- Only **My Work** (`/my-work`). Other app routes redirect there.
- Home (`/`) redirects to `/my-work`.
- Global filters: company, keyword, date range — **no mailbox filter**.

**Visibility** (API-enforced)

An object is visible if any of:

1. `owner_id` → assignee email matches the member, or
2. `next_action_owner_id` = member’s `app_user.id`, or
3. Task assigned: `task_details.assignee_id` = member’s `app_user.id` (task object and, when opening context, its parent).

**My Work page** (single page — not separate list routes)

1. Bucket sections: Overdue, Today, This week, Waiting, New (owned / next-action items).
2. **Tasks assigned to me** section (open tasks where `task_details.assignee_id` = me).
3. Simplified work table below:
   - Category chips at top — only categories present in the member’s visible set.
   - Columns: Id, Category, Title, company, status, priority, next, due (display), last email date.
   - Search via global filters (no mailbox).

No “Mark done” / status shortcuts on the member list.

**Object detail**

| Area | Member |
|------|--------|
| Owner / status / priority | Display only |
| Classification | Hidden (no change) |
| Email chain | **Shown** |
| Next step | Editable (direct save OK) |
| Due date | Change **only** via Enrichment confirm, together with next step (Q9) |
| Type details | Editable |
| Enrichment | Allowed; confirm applies only permitted fields (Q5-a) |
| Tags / quotation-sent / reassign | Manager only |

Due colours: **orange** when due today; **red** when overdue.

**Mutations (API)**

Allowed patch fields: `next_action` only (plus type-details PATCH).

Forbidden: `owner_id`, `status`, `priority`, `due_at` (direct), classification, party/company unless already allowed elsewhere for managers.

Enrichment confirm may apply: `next_action`, `due_at`, and non-load-bearing detail fields.  
Must **not** apply: `owner_id`, `status`, `priority`.  
If `due_at` is applied, the same confirm must also apply a non-empty `next_action` (or leave an already non-empty next_action unchanged only when `next_action` is explicitly included in the confirm set).

**Digests**

Members receive personal digests for their visible work. No management digest.

## Manager checklist (unchanged product surfaces)

Triage, Work List, Control Tower, Admin masters, full object edit, email chain, enrichment without field strip (beyond existing load-bearing audit).
