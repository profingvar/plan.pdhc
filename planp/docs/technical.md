# plan.pdhc — Technical Manual

*Audience: integrators and operators. Grounded in the code under
`planp/` (Flask app factory `app/__init__.py`, `app/config.py`, the
`app/api/*` blueprints, `app/models/*`, and `migrations/`). For the
authoring/product overview see `user_manual.md`; for endpoint payload
detail see `api_reference.md`.*

---

## 1. What the service is

plan.pdhc is the **PlanDefinition authoring service** of the PDHC platform: a
Flask + SQLAlchemy + Postgres app that lets authors create clinical **Concepts**,
**PlanDefinitions** (goals + activities + transactions), **Questionnaires/Forms**,
and **ValueSets**, and publishes all of it as a conformant **FHIR R5 terminology
service**. It also hosts an opt-in, feature-flagged **guided-authoring assistant**
(epic #516).

It is a Flask app built by `create_app()` in `app/__init__.py` (blueprints
registered there), configured by `app/config.py`, migrated by Flask-Migrate
(Alembic) under `migrations/versions/`.

- **App port:** `9030` (gunicorn binds `127.0.0.1:9030`)
- **DB port:** `9031` (Postgres, loopback-only `127.0.0.1:9031:5432`)
- **Containers:** `pdhc_app` (Flask/gunicorn) and `pdhc_db` (postgres:16), per
  `docker-compose.yml`
- **Database name:** `pdhc_gateway` — a **legacy** name retained for data
  continuity (rollup #325 / #336); do not rename the volume.
- **Health:** `GET /api/health` → `{status, database, service, version}`,
  HTTP 200 when the DB is reachable and **503** when `degraded`. Rate-limit
  exempt; emits `Access-Control-Allow-Origin: https://www.pdhc.se` so
  `services.html` can read the real DB dot.

All API blueprints are mounted under `/api/v1`. Web (server-rendered) blueprints
are mounted at root.

---

## 2. Data model (~21 tables)

Confirmed from `app/models/*` and `migrations/`. GUID rule (Rule 18): every
entity has a `guid` (UUID v4); **all** cross-references are by GUID, never
integer id.

**Core terminology / concepts** (`concept_models.py`)
- `concepts` — the central resource: `response_type`, `unit`, `valueset`,
  `canonical_lib` + `canonical_refnumber` (terminology binding — on bulk import
  a **blank** `canonical_lib` binds the concept to the local library, while an
  unrecognised non-blank value is rejected; see below), `range_low/high`,
  `anchor_*`, `status` (default `draft`). One CHECK constraint `ck_concept_range`
  (`range_low ≤ range_high`).
- `values_catalog` — reusable coded values.
- `valuesets` — bound answer sets.
- `valueset_values` — valueset↔value membership (with `sort_order`; unique
  `(valueset_guid, value_guid)`).

**Lookup tables** (`concept_models.py`) — author-editable, GUID-keyed:
- `canonical_libs`, `concept_types`, `response_types`, `units`, `plandef_types`,
  `intended_uses`.

**PlanDefinition** (`fhir_models.py` + `activity_models.py`)
- `plan_definitions` — FHIR R5 PlanDefinition (has `fhir_id`, `fhir_data` JSON,
  plus `goal`/`action` JSON columns).
- `plandefinition_goals` — goal rows (concept ref + target range/operator/value).
- `activities`, `plandefinition_activities` (join), `transactions` — the data
  points an activity collects (`concept_guid` + optional `unit`, ranges).

**Forms / Questionnaires** (`forms_models.py`)
- `questionnaires`, `questionnaire_items`, `questionnaire_responses`,
  `form_definitions`, `form_definition_items`.

**Auth** (`user_models.py`)
- `users` — local bootstrap/superuser row (used by `AUTH_DISABLED` auto-login and
  first-run SU bootstrap).

That is 21 tables. `concept_guid` is the universal anchor: one concept GUID
resolves canonical lib, concept type, response type, unit, and value set — none
of which is duplicated into a plan (see `db_schema_snapshot.md`).

### The unit-lives-on-concept invariant

The canonical measurement unit is stored on `concepts.unit`. Downstream code and
plans resolve the unit **via the concept**, not via `Transaction.unit` /
`Goal.target_unit` (those free-string columns exist but are duplicates). The
validator flags divergence with `W-UNIT-CONTRADICTS`. Do not treat a
transaction-level unit as authoritative.

---

## 3. Authoring / CRUD API (`/api/v1`)

Server-rendered web routes exist for all of these; the JSON API is what
integrators use.

- **Concepts** (`app/api/concepts.py`): `GET/POST /concepts`,
  `GET/PUT/DELETE /concepts/<guid>`, `POST /concepts/import`,
  `GET/POST /concepts/<guid>/values`, `DELETE /concepts/<guid>/values/<value_guid>`.
- **Lookup values/valuesets** (`app/api/lookup_tables.py`, prefix
  `/api/v1/lookup`): full CRUD for `/values` and `/valuesets`, plus valueset
  membership `/valuesets/<guid>/values[/<value_guid>]`.
- **PlanDefinitions** (`app/api/plandefinitions.py`): `GET/POST /plandefinitions`,
  `GET/PUT/DELETE /plandefinitions/<guid>`.
- **Forms** (`app/api/forms.py`): `/forms`, `/forms/produce`,
  `/forms/<guid>/questionnaire`, `/forms/<guid>/publish` (publish → immutable),
  `/forms/<guid>/render-ready`, `/forms/<guid>/immutability`, `/forms/<guid>/versions`.
- **Form definitions** (`app/api/form_definitions.py`): CRUD under
  `/form-definitions` and `/form-definitions/<guid>/items`.

### Clinical Note — T-0011 (`app/services/clinical_note.py`)

The canonical free-text concept `00000000-0000-4000-8000-00000000c101` is a
constant shared by every PDHC service. Migration `e1c101a0b0c1` adds
`concepts.max_length` and `activities.note_header` (both nullable) and seeds
the concept on the existing `Free text` response type (else `Text`; created
as `Free text` only where neither exists); `flask seed-clinical-note` creates or repairs it by hand
(idempotent, the same rows). `validate_actions()` runs on all four save paths
after the continuous-timing check and is not overridable. `note_header` is
stored as typed, in both the `action` JSON and the `activities` row, so
templates must escape it.

### Derived Clinical Note concepts — T-0023 (`app/services/note_extract.py`)

Six concepts that cdr1's deterministic note extractor states about a Clinical
Note. The guids are constants shared with cdr, mirror, dashboard and analyse;
the prefix is `00000000-0000-4000-8000-00000000`.

| Concept | Name | Response type | Value set | Values (guid: code) |
|---|---|---|---|---|
| `c201` | Note: Symptom Worsening | Boolean | – | – |
| `c202` | Note: Medication Adherence Issue | Boolean | – | – |
| `c203` | Note: Follow-up Requested | Boolean | – | – |
| `c204` | Note: Red Flag Mentioned | Boolean | – | – |
| `c205` | Note: Length Bucket | Single choice | `c250` | `c251`: `short`, `c252`: `medium`, `c253`: `long` |
| `c206` | Note: Origin Type | Single choice | `c260` | `c261`: `scheduled`, `c262`: `spontaneous` |

Migration `e2c201a0b0c2` (rows only) seeds them in the `local` library on the
existing response types; a type is created only where the database has none.
`flask seed-note-extract-concepts` creates or repairs the same rows by hand
(idempotent). A value's code is its `canonical_refnumber`. The downgrade
removes only the rows it created that nothing refers to.

The PlanDefinition and FormDefinition builders do not offer these six, so nobody
schedules one by mistake; a plan that already uses one keeps it selectable. They
are not archived: `/api/v1/concepts` and the FHIR terminology endpoints return
them as usual.

### Diagnosis-review steps — #984 (`app/services/diagnosis_review.py`)

A PlanDefinition action with `is_diagnosis_review: true` and a `code_scope`
(ICD-11 MMS stem-code prefixes) is a clinician step that opens an icd11.pdhc
diagnosis session; contract `~/workspace/plans/984_diagnosis_review_contract.md`.
`validate_actions()` runs on all four save paths (web create/edit, API
POST/PUT) before anything is mutated; a bad step is refused by name (flash /
HTTP 422 `diagnosis_review_invalid`) and is **not** overridable by an admin,
because the scope bounds what icd11 may write. `to_fhir_action()` emits
type `update`, the icd11 ActivityDefinition canonical, participant
practitioner, one `diagnosis-code-scope` extension per prefix, and the same
`timingTiming` as forms (`FHIRService.form_timing_timing`). Like form actions,
the step is stored whole in the `action` JSON and also gets an `activities`
row; `_build_existing_data` returns it unenriched so the builder round-trip
keeps `code_scope`. The builder has a matching "Diagnosgenomgång (ICD-11)"
step whose JS regex is pinned to the Python one by a test.

### Save enforcement — GA-5 fail-closed (`app/services/save_guard.py`)

Concept/plandef saves run the deterministic validators and **block** on
`error`-severity issues (warnings pass). Gated by `PLANDEF_VALIDATION_ENFORCED`
(default **on**; kill-switch). An admin/SU may force with
`override_validation=1` (JSON key or form field), which is written to the app log
as an audit trail. On a block, the web route flashes and the JSON API returns
**HTTP 422** with the structured issues (`SaveBlocked.as_dict()`).

---

## 4. FHIR R5 terminology profile (`/api/v1`) — LIVE

Additive to the CRUD JSON (does not replace it). Canonical URLs are
`https://plan.pdhc.se/fhir/{Resource}/{id}` (a FHIR identifier — routes stay under
`/api/v1`). `$`-operations are also registered under the `%24`-escaped path for
clients that encode `$`.

**ValueSet** (`app/api/fhir_valueset.py`)
- `GET /ValueSet`, `GET /ValueSet/<guid>`
- `GET /ValueSet/<guid>/$expand`, `POST /ValueSet/$expand`
- `GET /ValueSet/<guid>/$validate-code`, `POST /ValueSet/$validate-code`

**CodeSystem** — local id `plan-pdhc-local` (`app/api/fhir_codesystem.py`)
- `GET /CodeSystem`, `GET /CodeSystem/<id>`
- `GET/POST /CodeSystem/$lookup`
- **The local CodeSystem `code` is the `Concept.guid`** (ADR D1). Each entry
  carries the concept's `canonical-lib` / `canonical-ref` / `status` as
  properties; external systems delegate lookups to termbank.

**ConceptMap** — local id `plan-pdhc-canonical-bindings`
(`app/api/fhir_conceptmap.py`)
- `GET /ConceptMap`, `GET /ConceptMap/<id>`
- `GET/POST /ConceptMap/$translate` — translate local concept ↔ external canonical
  code (LOINC/SNOMED/…).

**Terminology surface** (`app/api/terminology.py`): a `$validate-code` entry point
plus termbank proxies (`/termbank/concept/<system>/<code>`, `/termbank/search`).

### Adoption granularity — what `result: true` actually means (#872)

`$validate-code` answers **two different questions** depending on the canonical
library, and the response does not look different unless you read one field.

| library kind | `result: true` means | basis |
|---|---|---|
| measurement vocabulary (the default) | a `Concept` or `ValueCatalog` row exists for this exact code | the row, returned as `display` + `ref_guid` |
| **classification** (`whole_system_answer_space = true`) | the whole **code system** is adopted; this code was never checked individually | the library, returned as `ref_via: CanonicalLib` |

The second kind also carries **`whole_system: true`** and a message naming who
*does* verify per-code existence. **If you need to know which of the two answers
you got, read `whole_system`** — `result: true` alone does not distinguish them.

**Why the second kind exists.** An ICD-11 or ICD-10 diagnosis is chosen from
~85 000 codes at the point of care. plan holds no copy of such a classification,
so the per-code question has no meaningful answer here and asking it anyway
returns a *false negative* rather than a fact.

**Check order, which matters:** `Concept` → `ValueCatalog` → whole-system. The
flag is the **fallback**, so a code that *does* have a row still answers per code,
with its display and ref_guid — strictly more information than "the system is
adopted". Flipping the flag changes the answer only for a code with **no** row,
from `false` to `true`.

**Flagged libraries** (`canonical_libs.whole_system_answer_space`):

| library | flagged | since |
|---|---|---|
| `icd11-mms` | yes | 2026-10-21 (#857) |
| `icd10` | yes | **2026-11-02 (#872)** |
| everything else (`loinc`, `snomed`, `atc`, `local`, …) | no | — |

A measurement vocabulary must **never** be flagged: for LOINC the per-code
question is exactly the right one, and a flag there would turn every typo into
an accepted code.

**Who checks existence instead.** For `icd11-mms`, icd11.pdhc validates against
WHO's `codeinfo` at entry. For `icd10` there is no equivalent entry-point
validator today — see #874.

**Consumers should record which basis they got.** cdr.pdhc does: it writes a row
to `cdr_audit_whole_system_accept` for every coding accepted on the whole-system
branch, the mirror of `cdr_audit_plan_miss`. Read together they answer "on what
grounds is this code in the repository?". Both capability surfaces
(`/api/v1/metadata` and `/api/v1/capability-statement`) state this rule, its
reason and the required action.

**What this does NOT give you.** The flag is per **library**, so it accepts any
code of that classification for any **purpose**, diagnosis or not. The scoped
path cannot narrow it either: `scoped_validate_code` enumerates `values_catalog`
rows, so a ValueSet can express "one of these twelve codes" but never "any code
of this classification". Per-release acceptance is also untouched — nothing here
stops a code being used after it stops being nationally accepted.

**FHIR PlanDefinition read** (`app/api/fhir_plandefinitions.py`):
`GET /PlanDefinition`, `GET /PlanDefinition/<fhir_id>`,
`GET /PlanDefinition/<fhir_id>/$expand`.

---

## 5. Authoring assistant (epic #516) — opt-in

Blueprint `app/api/authoring.py`, prefix `/api/v1`. All endpoints are
`@requires_role('read_write')` and **none of them mutate data**. Gated by
`AUTHORING_ASSISTANT_ENABLED` (default **false**); when off every endpoint
returns `{"enabled": false}` and existing save paths are untouched.

- `GET  /authoring/models` — allowlisted Claude models + whether a key is set.
- `POST /authoring/validate` — run Layer-1 validators on a `concept` or `plandef`
  draft; returns structured issues. Works with **no** API key.
- `POST /authoring/assist` — Layer-2 Claude suggestion for a plain-language
  `intent`, self-checked against Layer 1. Requires an intent; degrades to
  validation-only without a key.
- `POST /authoring/openehr-realisable` — proxy to rosetta.pdhc's realisability
  check; degrades gracefully (`available:false` + reason) when rosetta is
  unconfigured/unreachable.

**Two layers** (design doc `plandef_authoring_assistant_design.md`):
- **Layer 1 — `app/services/plandef_validation.py`**: pure, deterministic,
  shared by web + API. Invariant codes include `E-UNIT-REQUIRED`,
  `E-VALUESET-REQUIRED`, `E-RESPONSE-TYPE-UNKNOWN`, `E-DANGLING-REF`,
  `E-RANGE-INVERTED` (errors) and `W-TERM-MISSING`, `W-TERM-UNVERIFIED`,
  `W-UNIT-CONTRADICTS`, `W-EMPTY-PLANDEF` (warnings). This is the actual safety
  floor and is used by GA-5 (§3).
- **Layer 2 — `app/services/plandef_assistant.py`**: Anthropic Messages API call.
  Model is caller-selected from `AUTHORING_ASSISTANT_MODELS` (default
  `claude-sonnet-5`, allowlist also `claude-opus-4-8`, `claude-haiku-4-5-*`); a
  non-allowlisted model is rejected. Searches existing concepts/termbank first,
  runs Layer 1 on its own proposal, never auto-commits, never raises. No PHI is
  sent — only concept/terminology metadata + the author's intent.

MDR note: PlanDef thresholds flow to request.pdhc's data-driven alerts, so Layer
1 is the reviewed, deterministic guarantee; the assistant is a reviewed-draft
helper on top of it.

---

## 6. Authentication & authorization

Two paths, both in `app/api/auth.py`.

### SSO (interactive users)

- Login redirect + callback: `/api/v1/auth/{login,callback,logout,me}`. On
  callback the JWT is validated with SSO and the bearer stored in the session.
- **No blob caching (Rule 11 / #49).** Every protected request re-validates the
  stored bearer against `sso.pdhc /api/auth/me/service`
  (`app/services/sso_service.validate_token`). `session['sso_user']` is a
  **display-only** cache refreshed on each validation and is *never* trusted for
  authorization. A revoked/flushed token 401s on the very next call.
- Forced password change (`must_change_password`) → 403 with a
  `change_password_url` (API) or redirect to SSO change-password (web).
- **Role mapping** (`requires_role`), levels read_only(1) < read_write(2) <
  admin(3):
  - `read_only` — any authenticated session.
  - `read_write` — `user_type == "professional"` **and** `"planning"` in the
    session's phases, **or** an SU admin.
  - `admin` — `is_su_admin`.
- **Phases:** `_phases()` prefers the reform-canonical **`session_phases`**
  (M0 #421) and falls back to legacy **`effective_phases`** for pre-reform
  tokens. The `planning` gate value is identical in both.
- **SU bypass:** `is_su_admin` short-circuits all role checks.
- **Web write pages:** `sso_write_required` demands the same `read_write` role
  as the API; `POST /api/v1/PlanDefinition/<guid>/dispatch` needs a session or a
  service key (`read_only`).
- **Local dev:** `AUTH_DISABLED=true` bypasses auth entirely and auto-logs-in the
  local `admin` user. **Never ship this to prod.**

### Service key (trusted siblings)

`X-Source-Service` + `X-Service-Key` headers let a recognised sibling call
without an SSO session (`_service_key_outcome()`). Each entry in
`KNOWN_SERVICES` maps a name to the config variable holding its key AND the
role that key grants (#912); the role is compared against `min_role` exactly as
an SSO user's is. Recognised sources:

| source | env var | role |
|---|---|---|
| `sim.pdhc` | `SIM_PDHC_SERVICE_KEY` | read_only |
| `alert.pdhc` | `ALERT_PDHC_SERVICE_KEY` | read_write |
| `request.pdhc`, `cdr.pdhc`, `cdr2.pdhc`, `cdr3.pdhc`, `dashboard.pdhc`, `onboard.pdhc`, `contract.pdhc`, `analyse.pdhc` | `<NAME>_PDHC_SERVICE_KEY` | read_only (#931) |
| `provider1.pdhc` | `PROVIDER1_PDHC_SERVICE_KEY` | read_only (#1011) |
| `record.pdhc` | `RECORD_PDHC_SERVICE_KEY` | read_only (#1060: `ConceptMap/$translate` for the EEHRxF lab-report export) |

~~`loader.pdhc`~~ was retired 2026-10-05 (no repo, a live never-rotated key).

An unknown source, missing key, or wrong key returns **403**; an unset key
admits nobody. Only a VERIFIED key bypasses the rate limiter (#931) — a header
that merely names a known service does not.

### Which reads are open (#1011, stage 3 of #931)

Every API read needs a credential — a session, a service key, or (forms only)
the forms `API_KEY` — except the set that is public by decision:

`/api/health`, `/api/v1/metadata`, `/api/v1/capability-statement`,
`/api/v1/endpoints`, `/api/v1/docs[/<file>]`, `/api/v1/auth/*`, and
`ValueSet/$validate-code` (#913: a yes/no about a code the caller holds).

That set is `PUBLIC_BY_DECISION` in `app/api/read_shadow.py`, and
`tests/test_read_gate_1011.py` walks every GET rule and fails if anything
outside it answers without a credential, and if the capability statement's
`auth_required` disagrees. `read_shadow` still logs every unauthenticated or
bad-key read (WARNING, logger `plan.read_shadow`), now as the record of who is
being refused.

---

## 7. Configuration (`app/config.py` / `.env`)

Key env vars (see `.env.example`):

| Var | Purpose |
|-----|---------|
| `DATABASE_URL` | Postgres DSN (default DB `pdhc_gateway` on `:9031`) |
| `AUTH_DISABLED` | `true` = bypass auth (local dev only). Unset means `false` (auth enforced) |
| `SSO_BASE_URL` / `SSO_CLIENT_ID` / `SSO_CLIENT_SECRET` / `SSO_CALLBACK_URL` | SSO integration |
| `SIM_PDHC_SERVICE_KEY` | trusted-sibling service key (`PLAN_LOADER_SERVICE_KEY` retired 2026-10-05) |
| `AUTHORING_ASSISTANT_ENABLED` | master flag for `/api/v1/authoring/*` (default false) |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_API_BASE` | Layer-2 assistant (no key ⇒ validation-only) |
| `AUTHORING_ASSISTANT_MODELS` / `_DEFAULT_MODEL` / `_MAX_TOKENS` / `_TIMEOUT_SECONDS` | model allowlist + bounds |
| `PLANDEF_VALIDATION_ENFORCED` | GA-5 fail-closed on save (default true; kill-switch) |
| `ROSETTA_BASE_URL` / `ROSETTA_SERVICE_KEY` | openEHR-realisable proxy |
| ~~`CDR6_BASE_URL` / `CDR6_SERVICE_KEY` / `CDR_TRANSFER_TARGETS`~~ | **REMOVED 2026-10-07 (#786 item 4)** — the #530 Transfer page was retired along with its two blueprints, template and config. Moving data is not authoring; plan is a design workbench, and the route duplicated machinery owned by sim.pdhc and the CDRs. Tombstoned in `config.py` so a stale `.env` carrying these does not look meaningful. |
| `RATELIMIT_DEFAULT` (`200/minute`) / `RATELIMIT_STORAGE_URI` | Flask-Limiter |
| `BOOTSTRAP_SU_USERNAME` / `BOOTSTRAP_SU_PASSWORD` | first-run SU bootstrap |
| `APP_VERSION` | reported by `/api/health` |

---

## 8. CLI & operations

- **SU bootstrap:** on first run `create_app()` creates a superuser from
  `BOOTSTRAP_SU_USERNAME` / `BOOTSTRAP_SU_PASSWORD` if no users exist (Rule 23).
- **Bulk concept import (#134):** `flask import-concepts <path.xlsx|.csv>
  [--operator NAME] [--dry-run] [--json-out]`. Parses, validates, and imports
  concepts; reports created/updated/rejected with per-row reasons; exit code 1 if
  any row is rejected.
  #951: `--category` (batch default), optional columns `category` and
  `concept_explain`, an immutable `concept_imports` record per real run,
  `n_unchanged` (no version bump), and `flask export-concepts` for the round
  trip. Categories: `concept_categories` + join table `concept_category_links`
  (many per concept), resolved only through `app/services/concept_categories.py`.
  See `docs/concept_import.md`.

    **Blank `canonical_lib` = LOCAL (#786 item 2).** An empty cell is read as
    *"this term is ours"* and binds the concept to the local library via
    `ensure_local_lib`. It used to raise, which made a spreadsheet of purely
    local concepts — a clinic authoring its own — impossible to import without
    typing `local` into every row.

    An unrecognised **non-blank** value still raises, and the asymmetry is
    deliberate: blank is a decision, `snomd` is a typo, and silently resolving a
    typo to a local binding would attach a wrong terminology claim to clinical
    data. `canonical_lib` and `canonical_refnumber` remain identity fields — a
    row that changes either on an existing concept is reported as a conflict
    rather than overwriting.
- **Migrations:** `flask db upgrade` (Alembic). Note: `alembic_version` is
  `varchar(32)` — keep revision ids short.
- **Docker:** `docker compose up -d --build` (Dockerfiles `COPY . .`, so a plain
  restart runs stale code — rebuild or verify). Build context is the repo root so
  root-level docs get baked into the image (Colima virtiofs can't bind-mount
  `/usr/local/www`).
- **Health check:** `curl -s https://plan.pdhc.se/api/health` — expect 200 +
  `"database":"connected"`.

---

## 9. Notes for integrators

- Address every resource by **GUID**; never match on integer id across services
  (Rule 18).
- To read the authored terminology programmatically, prefer the FHIR operations
  in §4 (`$expand`, `$validate-code`, `$lookup`, `$translate`) — they reflect
  live authoring with no cache to invalidate.
- The service-key path (§6) is the supported way for `sim.pdhc`
  to write/resolve without an SSO session; other callers must use SSO.
- Do not rely on `Transaction.unit` / `Goal.target_unit` as the unit of record —
  resolve the unit from the concept (§2).

## Port Allocation

All ports bind to `127.0.0.1` (loopback only); external traffic arrives
via the reverse proxy.

| Port | Service |
|------|---------|
| 9030 | Flask application (Gunicorn) |
| 9031 | PostgreSQL database |
