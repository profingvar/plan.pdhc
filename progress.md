# PDHC PlanDef Builder — Progress Log

This file tracks progress after each step in the deployment plan (`readme.md`). Numbering matches the plan. Per Rule 4, no step advances until all tests are cleared.

---

## 1) Environment and infrastructure setup

### 2026-11-26 — #1060: `record.pdhc` read_only identity, LOCAL ONLY (not deployed)
- record.pdhc's EEHRxF laboratory-report export (stage 7) must code each result with LOINC/NPU; a cdr1 result carries only `urn:pdhc:concept|<guid>`, and the binding lives here behind the #1011 gate. So `KNOWN_SERVICES['record.pdhc'] = ('RECORD_PDHC_SERVICE_KEY', 'read_only')`, config + `.env.example`. record reads `ConceptMap/$translate` only.
- Tests: `planp/tests/test_record_identity_1060.py` (6: identity, config, $translate 401 bare / 200 keyed, cannot write, wrong and unset key 403); `test_loader_identity_retired.py` pins the dict. Full suite **985 passed**.
- Operator (deploy): a fresh 43+ char value as `RECORD_PDHC_SERVICE_KEY` in plan's `.env` AND as `PLAN_SERVICE_KEY` in record.pdhc's `shared/.env` (with `PLAN_BASE_URL=https://plan.pdhc.se`); `docker-compose up -d` on both (not `docker restart`). NOT the same value as record's key towards cdr1.
- Curation: a result coded NPU needs a plan CanonicalLib `NPU` whose `canonical_lib_url` is `https://termbank.pdhc.se/CodeSystem/npu`, and concepts bound to it.

### 2026-11-23 — #1011 (stage 3 of #931): plan's open API reads gated, LOCAL ONLY (not deployed)
- Evidence: production read_shadow, 137 lines 2026-11-21 10:09 -> 11-23 13:00 UTC. 75 unkeyed python-requests reads = provider1's `plan_client` (keyless, fail-soft); 4 reads at plan startup from 172.22.0.1 = the 2026-11-21 post-deploy verification probes (anonymous termbank/concept, termbank/search, external and local $lookup, by curl and python-requests — exactly the four checks recorded in the 11-21 entry below), not code: nothing in this repo calls its own /termbank or /CodeSystem routes (plan's smoke calls termbank directly), and the compose healthcheck is pg_isready. The rest: crawlers.
- Commits, one per group, each deployable alone: A `provider1.pdhc` read_only identity (`PROVIDER1_PDHC_SERVICE_KEY`); 1 lookup tables (canonical-libs, response-types, units, plandef-types, list+GUID; whole-system-libs; /lookup/values/<g>, /lookup/valuesets/<g>, /ValueSet/<g> — the last served compose.include[].concept, #913's enumeration one GUID at a time); 2 /concepts; 3 /plandefinitions + /PlanDefinition (incl. $expand, a GET that also commits regenerated fhir_data); 4 /forms (forms door: API_KEY, service key or session); 5 CodeSystem + ConceptMap (search, read, $lookup, $translate, GET and POST); 6 termbank was already gated (2026-11-21) — the commit adds the inventory guard and makes /endpoints and /docs public by decision (public GitHub repo content; the web /docs page serves the same files without login).
- whole-system-libs gated in group 1: its only caller is cdr's plan_client (`whole_system_systems` -> `_get_with_retry`, which always sends `plan_read_headers()`), and cdr1/2/3 hold #931 keys. A CDR without its key gets 401 -> None -> its gate stays on the hard-coded floor (fails closed, not open).
- Capability statement: every GET row's auth_required now matches; a test enforces it.
- Tests: tests/test_read_gate_1011.py (166: per path bare 401, crawler UA 401, provider1 key 200, read_only session 200, forged key 403 + no rate-limit bypass; POST $lookup/$translate; the inventory guard + control; capability truth). Existing tests that read anonymously now read with a session; #925/#913/#935 posture tests rewritten to the gated state. Suite 814 before -> 983 after. Every gate mutation-checked (removing it fails the module).
- Inventory (test client, AUTH_DISABLED=false, every GET rule under /api/, no credential; 72 rules). 41 answered before, 10 after:

| GET rule (no credential) | before | after |
|---|---|---|
| `/api/health` | 200 | 200 |
| `/api/v1/CodeSystem` | 200 | 401 |
| `/api/v1/CodeSystem/$lookup` | 400 | 401 |
| `/api/v1/CodeSystem/%24lookup` | 400 | 401 |
| `/api/v1/CodeSystem/<id_>` | 404 | 401 |
| `/api/v1/ConceptMap` | 200 | 401 |
| `/api/v1/ConceptMap/$translate` | 400 | 401 |
| `/api/v1/ConceptMap/%24translate` | 400 | 401 |
| `/api/v1/ConceptMap/<id_>` | 404 | 401 |
| `/api/v1/PlanDefinition` | 200 | 401 |
| `/api/v1/PlanDefinition/<fhir_id>` | 404 | 401 |
| `/api/v1/PlanDefinition/<fhir_id>/$expand` | 404 | 401 |
| `/api/v1/ValueSet/$validate-code` | 400 | 400 |
| `/api/v1/ValueSet/%24validate-code` | 400 | 400 |
| `/api/v1/ValueSet/<guid>` | 404 | 401 |
| `/api/v1/ValueSet/<guid>/$validate-code` | 404 | 404 |
| `/api/v1/ValueSet/<guid>/%24validate-code` | 404 | 404 |
| `/api/v1/capability-statement` | 200 | 200 |
| `/api/v1/concepts` | 200 | 401 |
| `/api/v1/concepts/<concept_guid>/values` | 404 | 401 |
| `/api/v1/concepts/<guid>` | 404 | 401 |
| `/api/v1/docs` | 200 | 200 |
| `/api/v1/docs/<filename>` | 404 | 404 |
| `/api/v1/endpoints` | 200 | 200 |
| `/api/v1/forms` | 200 | 401 |
| `/api/v1/forms/<form_guid>` | 404 | 401 |
| `/api/v1/forms/<form_guid>/versions` | 404 | 401 |
| `/api/v1/lookup/canonical-libs` | 200 | 401 |
| `/api/v1/lookup/canonical-libs/<guid>` | 404 | 401 |
| `/api/v1/lookup/plandef-types` | 200 | 401 |
| `/api/v1/lookup/plandef-types/<guid>` | 404 | 401 |
| `/api/v1/lookup/response-types` | 200 | 401 |
| `/api/v1/lookup/response-types/<guid>` | 404 | 401 |
| `/api/v1/lookup/units` | 200 | 401 |
| `/api/v1/lookup/units/<guid>` | 404 | 401 |
| `/api/v1/lookup/values/<guid>` | 404 | 401 |
| `/api/v1/lookup/valuesets/<guid>` | 404 | 401 |
| `/api/v1/lookup/whole-system-libs` | 200 | 401 |
| `/api/v1/metadata` | 200 | 200 |
| `/api/v1/plandefinitions` | 200 | 401 |
| `/api/v1/plandefinitions/<guid>` | 404 | 401 |

- MUST happen before deploying groups 2 and 3: contract.pdhc's browser SPA (`app/web/dist/index.html`) fetches `/api/v1/plandefinitions?per_page=200` and `/api/v1/concepts?per_page=500` cross-origin with NO credential (fetch default: no cookies cross-origin) and silently shows empty pickers on a non-200. contract's sibling smoke also probes `/concepts/<g>` keyless and expects 404. Both are contract.pdhc work.
- Deploy order: pk1 key script (needs commit A live in plan) -> provider1 client -> groups 1, 4, 5 -> contract SPA/smoke fix -> groups 2, 3 -> 6. Copy the read_shadow lines out before each plan recreate.
- Not fixed, noted: `require_api_key_or_role` compares the forms API_KEY with `==` (not constant-time); simprovider.pdhc (local dev only) reads /plandefinitions keyless; sim's synthea path needs PLAN_PDHC_SIM_KEY set on the Mac.

### 2026-11-21 — termbank was open to the internet through plan; now platform-only
- `/api/v1/termbank/concept/<system>/<code>` and `/api/v1/termbank/search` (app/api/terminology.py) had no auth at all, and the capability statement said so (`auth=False`). termbank itself has no vhost, so plan's proxy was the one way in; Googlebot crawled it (6 hits on 2026-11-20 alone).
- Now gated by `app/services/termbank_gate.refusal()` = `requires_role('read_only')`: a plan session OR a valid service key of any module passes (operator 2026-11-21: "all other modules should be able to reach the terms in the plan module for lookup"); anonymous gets 401, a bad key 403. (A first version refused service keys too; corrected the same day.) Plan's own panels (termbank_panel.js, termbank_search_picker.js) fetch same-origin with the session cookie, on pages that already require login, so they are unaffected. Capability statement updated.
- tests/test_termbank_plan_internal.py (9; both halves mutation-checked); existing proxy tests now run with a session. Suite 808 passed. A second open door, closed the same way: `CodeSystem/$lookup` (GET and POST) forwards any external system (SNOMED, LOINC, …) to termbank, and was ungated. Its termbank branch now calls the shared `app/services/termbank_gate.refusal()`; the LOCAL-CodeSystem branch is untouched (cdr and analyse resolve plan's own concept names there, never termbank). Checked the rest: termbank listens on 127.0.0.1 only and has no vhost; cdr's old termbank proxy was removed 2026-06-22; no other service calls termbank or plan's termbank routes. Tests now 15 in test_termbank_plan_internal.py (gate mutation-checked). Suite 814 passed. Deployed 2026-11-21 (overlay, image tag `planp-app:pre_tbgate`; shadow log saved to ~/backups/plan_read_shadow/ first, 22 lines): health 200, hash ok; anonymous 401 on /termbank/concept, /termbank/search and external $lookup; local $lookup still open (404 for an absent concept); from request_pdhc_app with its plan key: termbank/search 200 and external $lookup 200, without key 401. Smoke --all green before and after. NOTE: the #1011 shadow window restarted again at this deploy.

### 2026-11-20 — #1011 read_shadow: window restarted, every line classified
- Today's continuous deploy (13:25Z) recreated pdhc_app and wiped the shadow log; the clean week restarts from there (earliest flip ~2026-11-27). Lines so far are archived on miserver in ~/backups/plan_read_shadow/ (mode 600). Copy them out before any plan redeploy.
- 11 lines, all classified (nginx access.log is local time, +01:00):
  - 3 = provider.pdhc's smoke (provider1_app, 13:35:42Z): plandefinitions/<fake> x2 (404) + /concepts. BUT provider's REAL client is keyless too: `provider_portal/app/services/plan_client.py:46` sends no headers, and provider1_app has no PLAN_SERVICE_KEY. provider was not in #931's reader list. Flipping /plandefinitions or /concepts before that is fixed makes every guided provider form degrade silently to text boxes (plan_client returns {} on error). Needs: a plan read_only identity for provider.pdhc, the key in provider's env (operator), the client sending plan_read_headers, deploy.
  - 1 = contract.pdhc's smoke: /concepts/<fake> (404), keyless ON PURPOSE (it asserts the route is auth=False). contract's real client sends its key. That smoke check must be changed at the /concepts flip, or it will fail.
  - 1 = curl from the Docker network (my post-deploy read check).
  - 6 = Googlebot (66.249.70.x) crawling /api/v1/termbank/concept/<system>/<code> on plan. termbank is plan-internal ONLY (operator, standing rule), so this was a leak: fixed below.

### 2026-11-20 — continuous activities (CGM)
- Operator: ordering CGM is ONE procedure that produces glucose values as long as it is on; MMD_plan's "repeat 4/h, count 410, duration 40 d" was a workaround (ended after ~4.3 days; said each reading lasted 40 days). Period is REQUIRED (operator).
- New `timing_type = 'continuous'` (measurement activities only): active period = the duration bound (`timing_bounds_mode='duration'` + value/unit, d/wk/mo), expected interval between values = new `sample_interval_value/unit` (s/min/h). Migration a1c2e3f4b5d6 (two nullable columns, additive).
- `app/services/continuous_timing.py`: refuses a continuous activity without a period or an interval (editor flash; API 422 `continuous_timing_invalid`) and clears frequency/cycle/count/per-occurrence duration, so nothing reads it as thousands of orders.
- FHIR export: `timingTiming {repeat: {count: 1, duration: 40, durationUnit: d}}` (one occurrence lasting the period) + extension `{PLAN_BASE}/fhir/StructureDefinition/expected-sampling-interval` valueDuration.
- Editor: "Continuous (ordered once, streams data)" with Active period * and Expected interval *; repeat fields hidden. Driven in jsdom: load, switch both ways, collect.
- 10 tests in tests/test_continuous_timing.py (period gate, normalisation, export mutation-checked). Suite 799 passed. Deployed 2026-11-20 (overlay; image tag `planp-app:pre_continuous`; pg_dump in ~/backups/predeploy/continuous_plan/): migration at a1c2e3f4b5d6, both columns present, health 200, hash ok, smoke plan 10/10 and request 8/8 after. MMD_plan not converted (MMD's plan; operator or explicit request).

### 2026-11-20 — a PlanDefinition's version follows its content
- Editing rewrote the plan in place and kept `version` as the form sent it back (the stored value): MMD_plan stayed 1.0.0 through every edit, so sim output and analyses could not say which plan version they used.
- `services/plandef_version.py`: `Snapshot` before an edit, `settle` after it. If the content changed (title, description, status, type, publisher, form link, validity, goals, actions; JSON compared key-order-insensitively) and the editor left the version untouched, the patch level is bumped (1.0.0 -> 1.0.1). A version the editor set wins; an unchanged save keeps the version; a non-numeric version is left alone. Wired into the web edit route and the API PUT, before fhir_data is regenerated, so the FHIR `version` follows.
- tests/test_plandef_version_bump.py (14; each route mutation-checked). Suite 789 passed. Deployed 2026-11-20 (overlay, rollback tag :pre_version).

### 2026-11-20 — measurement actions export their schedule as FHIR timingTiming
- Only form and diagnosis-review actions got `timingTiming`; a measurement action (MMD_plan CGM: 4/h, count 400, duration 40 d) was exported with plan.pdhc field names only.
- `FHIRService.measurement_timing`: same repeat as forms, plus `duration`/`durationUnit` (length of ONE occurrence, UnitsOfTime only); `once` -> `count: 1`. plan.pdhc's own fields stay beside it.
- Stored `fhir_data` is regenerated on save, so an existing plan shows the new export after its next save.
- tests/test_fhir_measurement_timing.py (7; mutation-checked). Suite 775 passed. Deployed 2026-11-20 (overlay on pdhc_app, rollback tag planp-app:pre_timing); smokes plan/rosetta/gateway green.

### 1.1 Prerequisites and tooling

- **1.a** Docker Compose v5.1.0 — verified.
- **1.b** Python 3.14.3 — verified.
- **1.c** `psql` not installed locally — not blocking (can use `docker exec` for DB inspection).
- **1.d** Ports 9030–9033 all free — verified.

### 1.2 Project directory structure

- **1.e** Directory structure created under `planp/` with all required subdirectories.
- **1.f** `progress.md` created.
- **1.g** `changed_files.md` created.

### 1.3 Git initialisation

- **1.h** Git repo initialised. `.gitignore` created covering venv, `.env`, `__pycache__`, results, `_obs_gateway_repo`.
- **1.i** Pending: initial commit (awaiting operator).

---

## 2) Docker and database setup

- **2.a** `planp/docker-compose.yml` created — PostgreSQL 16 on port 9031, app on port 9030.
- **2.b** `planp/.env` created with development credentials.
- **2.c** `planp/.env.example` created with placeholder values.
- **2.d** `planp/Dockerfile` created with `entrypoint.sh` that runs migrations before starting gunicorn.
- **2.e** App service added to `docker-compose.yml`, depends on db health check.
- **2.f** Docker build succeeded — `planp-app:latest` image built.
- **2.g** Full stack verified: `pdhc_db` (PostgreSQL 16, port 9031, healthy) + `pdhc_app` (Flask/gunicorn, port 9030, running). API responds to requests.
- **2.h** `start.sh` created at project root — kills ports 9000–9003 and 9030–9033, starts Docker, activates venv, graceful shutdown on Ctrl+C.
- **2.i** `start.sh` made executable.

---

## 3) Application foundation (Flask + SQLAlchemy)

- **3.a** Virtual environment created at `planp/venv`.
- **3.b** `planp/requirements.txt` created with all dependencies.
- **3.c** Dependencies installed successfully.
- **3.d** `planp/app/__init__.py` — Flask app factory implemented with blueprint registration and bootstrap superuser logic.
- **3.e** `planp/app/config.py` — configuration loader implemented.
- **3.f** Flask-Migrate initialised — `planp/migrations/` directory created.
- **3.g** Migration directory confirmed inside `planp/`.

### 3.4 Tests

- **3.h–3.j** App factory tests included in broader test suite — all passing.

---

## 4) Data models

- **4.a** `user_models.py` — User model with GUID, password hashing, roles.
- **4.b** `concept_models.py` — All 6 lookup table models (CanonicalLib, ConceptType, ResponseType, Unit, PlanDefType, IntendedUse).
- **4.c** `concept_models.py` — ValueCatalog, ValueSet, ValueSetValue models with junction table and uniqueness constraints.
- **4.d** `concept_models.py` — Concept model with FK refs via GUID, check constraint on range, valueset binding.
- **4.e** `fhir_models.py` — PlanDefinition model with FHIR fields and JSONB `fhir_data`.
- **4.f** `activity_models.py` — Activity, Transaction, PlanDefinitionGoal, PlanDefinitionActivity models.
- **4.g** Migration generated: `c3d87bb08504_initial_models.py` — 16 tables detected.
- **4.h** Migration applied: all 17 tables created in PostgreSQL (16 app + alembic_version). Verified via `\dt`.

### 4.6 Tests

- **4.i–4.j** Model tests covered via integration tests in the full suite.

---

## 5) Authentication and authorisation

- **5.a** `api/auth.py` — login (JWT), logout, me, refresh endpoints implemented. Rate limited: 10/min on login.
- **5.b** Bootstrap superuser logic in app factory + conftest.
- **5.c** `requires_role` decorator implemented with role levels (read_only < read_write < admin).

### 5.3 Tests

- **5.d** `test_auth.py` — 7 tests, all passing:
  - `test_login_valid` — PASSED
  - `test_login_invalid_password` — PASSED
  - `test_login_missing_fields` — PASSED
  - `test_me_authenticated` — PASSED
  - `test_me_unauthenticated` — PASSED
  - `test_logout` — PASSED
  - `test_bootstrap_superuser_created` — PASSED

---

## 6) Lookup table CRUD

- **6.a** `api/lookup_tables.py` — Generic CRUD for all 6 lookup tables via `_crud_routes` factory. Rate limited: 200/min.
- **6.b** Auth enforcement: write endpoints require `read_write` role.
- **6.c** Input sanitisation via `bleach.clean()` (since T-0033: `clean_html()` in `planp/app/services/html_sanitizer.py`, on `nh3`).
- **6.d** UUID validation on all GUID fields.

### 6.2 Tests

- **6.e** `test_lookup_tables.py` — 7 tests, all passing:
  - `TestCanonicalLibs::test_crud_cycle` — PASSED
  - `TestCanonicalLibs::test_duplicate_name` — PASSED
  - `TestCanonicalLibs::test_invalid_uuid` — PASSED
  - `TestCanonicalLibs::test_auth_required_for_create` — PASSED
  - `TestConceptTypes::test_crud_cycle` — PASSED
  - `TestResponseTypes::test_crud_cycle` — PASSED
  - `TestUnits::test_crud_cycle` — PASSED

---

## 7) Values and ValueSets CRUD

- **7.a** Values CRUD endpoints implemented (list, create, read, update, delete).
- **7.b** Auto-rename on import via `make_unique_value_name`.
- **7.c** ValueSets CRUD with pagination.
- **7.d** ValueSet membership (add, remove, list with sort order, update sort order, duplicate prevention).

### 7.4 Tests

- **7.e** `test_valuesets.py` — 4 tests, all passing:
  - `TestValues::test_crud_cycle` — PASSED
  - `TestValues::test_requires_canonical_lib` — PASSED
  - `TestValueSets::test_crud_cycle` — PASSED
  - `TestValueSetMembership::test_add_remove_values` — PASSED

---

## 8) Concept CRUD

- **8.a** Concept CRUD with filtering, pagination, deterministic sort. Rate limited: 200/min.
- **8.b** Concept-values endpoints (through ValueSet).
- **8.c** `name_uniqueness.py` — NameUniquenessService with auto-rename and manual validation.

### 8.4 Tests

- **8.d** `test_concepts.py` — 9 tests, all passing:
  - `test_create_and_read` — PASSED
  - `test_list_with_pagination` — PASSED
  - `test_update` — PASSED
  - `test_delete` — PASSED
  - `test_auth_required` — PASSED
  - `test_invalid_uuid_rejected` — PASSED
  - `test_name_uniqueness_auto_rename` — PASSED
  - `test_concept_values_through_valueset` — PASSED
  - `test_no_valueset_error` — PASSED

---

## 9) FHIR service and PlanDefinition serialization

- **9.a** `fhir_service.py` — `FHIRService.create_fhir_plandefinition()` implemented.

### 9.2 Tests

- **9.c** `test_fhir_endpoints.py` — 5 tests, all passing:
  - `test_basic_serialization` — PASSED
  - `test_defaults` — PASSED
  - `test_goals_and_actions_included` — PASSED
  - `test_identifier_and_url` — PASSED
  - `test_optional_fields_omitted_when_empty` — PASSED

---

## 10) PlanDefinition builder (web UI)

- **10.a** `routes/plandefinitions.py` — All web routes implemented (list, builder, create, view, edit, delete, export).
- **10.b** Builder save flow implemented per plan_description.md section 5.5.
- **10.c** Client-side builder JavaScript implemented inline in `builder.html` template (~400 lines). Includes: `addGoal()`, `addAction()`, `addTransaction()`, `collectGoals()`, `collectActions()`, `buildFhirPreview()`, `updatePreview()`.
- **10.d** All HTML templates implemented:
  - `plandefinitions/builder.html` — 2-column layout (form builder left, live FHIR JSON preview right)
  - `plandefinitions/list.html` — paginated PlanDefinition list
  - `plandefinitions/view.html` — PlanDefinition detail view with FHIR export

---

## 11) FHIR PlanDefinition API endpoints

- **11.a** `api/fhir_plandefinitions.py` — search (Bundle), read, expand. Rate limited: 200/min.
- **11.b** `api/plandefinitions.py` — Full CRUD API for PlanDefinitions (list, create, read, update, delete) with relational goal/activity/transaction persistence and FHIR JSON generation.

### 11.3 Tests

- **11.d** `test_plandefinitions.py` — 4 tests, all passing:
  - `test_search_returns_bundle` — PASSED
  - `test_not_found` — PASSED
  - `test_post_returns_501` — PASSED
  - `test_search_with_filters` — PASSED

---

## 12) API expansion and rate limiting (2026-03-20)

- **12.a** Flask-Limiter integrated (200/min default, 10/min on login, memory storage).
- **12.b** Rate limit headers enabled: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`.
- **12.c** Token refresh endpoint added: `POST /api/v1/auth/refresh`.
- **12.d** ValueSet membership sort order update endpoint: `PUT /api/v1/valuesets/<guid>/values/<value_guid>`.
- **12.e** Full CRUD PlanDefinition API with relational persistence (goals, activities, transactions).

---

## 13) Capability statement (2026-03-20)

- **13.a** `api/capability.py` — capability statement endpoint with grouped resource listing.
- **13.b** Flat endpoint list at `GET /api/v1/endpoints`.
- **13.c** 68 total API endpoints documented across 16 resource groups.

---

## 14) Web UI completion (2026-03-20)

- **14.a** Dashboard at `/` with counts for all 8 resource types.
- **14.b** 2-column PlanDefinition builder: form builder (left) + live FHIR JSON preview (right).
- **14.c** Dropdown-based concept/unit/valueset selection with GUID tags displayed.
- **14.d** Complete web CRUD for all entities:
  - Concepts: list, create, view (3 templates)
  - Values: list, create, edit, view (4 templates)
  - ValueSets: list, create, edit, view + membership management (4 templates)
  - Lookup tables: 4 types x 4 templates = 16 templates (canonical libs, units, response types, concept types)
  - PlanDefinitions: builder, list, view (3 templates)
- **14.e** Navigation bar with links to all entity management pages.
- **14.f** Compact UI: 12px base font, all component sizes scaled proportionally.

---

## 15) Documentation and API reference (2026-03-20)

- **15.a** `planp/docs/api_reference.md` — comprehensive API documentation with examples for all 68 endpoints.
- **15.b** `planp/db_schema_snapshot.md` — complete database schema documentation with all 17 tables.
- **15.c** GUID resolution strategy documented (concept_guid as universal anchor).
- **15.d** Documentation browser UI at `/docs` with download links.
- **15.e** API endpoint for document listing and download: `GET /api/v1/docs`, `GET /api/v1/docs/<filename>`.
- **15.f** All project documentation updated to reflect current codebase state.

---

## Architecture note: AUTH_DISABLED mode

Local development runs with `AUTH_DISABLED=true` in `.env`. All API endpoints and web routes work without login/JWT tokens. The auth code remains in place and is tested with `AUTH_DISABLED=false` in the test suite. Production deployment on the Mac Mini will use SSO (to be integrated later).

---

## Test summary (2026-03-19T14-22-21Z)

**36 unit tests — 36 passed, 0 failed**

Results stored in:
- `./results/2026-03-19T12-47-31Z_results/` (initial run)
- `./results/2026-03-19T14-22-21Z_results/` (after Docker + auth-disabled changes)

**Integration test against live PostgreSQL + Docker — ALL PASSED**
Results stored in `./results/2026-03-19T14-22-21Z_results/integration_test.txt`

### Completed steps (1–15)

Steps 1 through 15 are complete. Docker stack runs on ports 9030 (app) and 9031 (db). All 17 database tables created. Bootstrap superuser available. All 68 API endpoints functional. Complete web UI with 32 templates. Documentation browser with download capability.

### Pending items

- 16: Server deployment preparation (nginx reverse proxy, Mac Mini)
- 17: SSO integration (to replace AUTH_DISABLED mode)
- 18: Final validation and sign-off

---

## 2026-04-11 — Snapshot goal enrichment (local edit, not deployed)

Edited `planp/app/api/plandefinitions.py :: _plandef_full_dict()` so
the `plan_definition_snapshot` JSON column stamped into every
ServiceRequest carries `goal_guid` / `goal_concept_guid` /
`goal_concept_name` on each activity dict and each transaction dict.
Today, with single-goal plans, values are filled in via inference:
if `len(snapshot.goals) == 1`, that goal is applied to every
activity/transaction unless they already have one.

**Why this matters.** Gateway's contract-scope validator compares
each observation's `concept_guid` against the contract's
`return_scope` (obligatory/optional). For CGM that scope authorizes
the *measurement* concept B-glucos (`1c34a590-...`), not the procedure
concept CGM (`22d0f6c6-...`). Gateway needs a way to look up the
"measurement concept this observation is reporting against", which is
the Goal's concept — hence the enrichment.

**Why not deployed yet.** `request.pdhc/gateway/app/services/context_service.py`
already has the same single-goal fallback (deployed earlier today), so
every active SR on miserver currently picks up the right goal concept
even without this plan.pdhc redeploy. Ship this on the next plan.pdhc
release or whenever we need to support multi-goal plans (which will
need an explicit activity→goal FK in the plan model, not just
inference).

## 2026-04-28 — Service-key auth path + 58-concept diabetes set loaded

Driven by sim.pdhc's multi-CDR seed. Two changes shipped to plan.pdhc
production (image rebuild via docker-compose, db volume preserved):

1. `requires_role` accepts an `X-Source-Service` + `X-Service-Key`
   header pair as an alternative to the SSO blob, mapped through a
   new `KNOWN_SERVICES` dict (`loader.pdhc` → `PLAN_LOADER_SERVICE_KEY`,
   `sim.pdhc` → `SIM_PDHC_SERVICE_KEY`). Falls through to existing SSO
   flow if headers absent. Backwards compatible.
2. 58 diabetes Concepts loaded via the new bulk-loader (`sim.pdhc/
   concepts/load_to_plan.py`) using `loader.pdhc` service-key. Plus 1
   added later via API: `inpatient_admit` (SNOMED 32485007). The
   loader auto-created `ATC` canonical_lib + `Medication`
   concept_type which were missing.

Concept registry went from 12 (mostly draft test items) to 71. Browse
via `/api/v1/concepts?per_page=200` (public). The diabetes set covers
~55 distinct clinical variables across observations / diagnoses /
medications / procedures / encounters.

Known follow-up (post_seed_followups.md Block A): plan.pdhc's default
`200/min` limiter triggered HTTP 429s under the parallel canonicaliser
warmup — cdr.pdhc PlanClient mis-treats this as plan_miss and fails
the FHIR write with 422. Needs both a separate higher-tier service-
key limit on plan.pdhc AND a 429-aware retry on the cdr side.

---

## 2026-05-22: Concept catalogue bulk importer (ticket #134)

Provider integration guide vers2 Phase 2–3: a new provider submits a
single .xlsx of concepts to plan.pdhc on onboarding. We needed an
idempotent importer that reports accepted/rejected.

Added:
- `app/services/concept_importer.py` — pure logic: xlsx/csv parser +
  upsert engine. FK fields (`canonical_lib`, `concept_type`,
  `response_type`, `unit`) resolve by human name or GUID.
  `canonical_lib` + `canonical_ref` are append-only identity fields —
  changing either on an existing concept is reported as a conflict
  rather than silently overwritten.
- `POST /api/v1/concepts/import` (admin-only, multipart, returns 207
  on partial success).
- `flask import-concepts <path> [--dry-run] [--json-out]` CLI.
- `/concepts/import` web UI for SU admins.
- `tests/test_concept_import.py` — 8 tests cover happy path,
  idempotent re-import, identity-conflict rejection, range_low > high,
  invalid concept_name, unknown canonical_lib, dry-run rollback, and
  missing-header parse error.
- `docs/concept_import.md` — column spec + response shape.
- `openpyxl>=3.1` added to requirements.txt.

All 8 importer tests pass. Pre-existing failure in
`tests/test_concepts.py::test_create_and_read` (cached stale path)
is unrelated.

## 2026-06-22 — FHIR R5 terminology profile (instruction §4 + §5 + §6.5/§6.6 foundation)

Implementation kicked off per `plan_pdhc_fhir_terminology_profile_instruction.md`
in the parent repo dir. Decision record locked at
`plan_pdhc_fhir_terminology_profile_DECISIONS.md`.

### §4 Prerequisites (now green)

- Audit of 76 pre-existing tests: 22 were red from a stale URL prefix
  (commit `00440b7` moved CRUD blueprints under `/api/v1/lookup/...`
  but tests stayed at `/api/v1/...`). Fixed across `test_auth.py`,
  `test_concepts.py`, `test_lookup_tables.py`, `test_valuesets.py`.
- `test_health_returns_ok` updated to assert the CLAUDE.md §10 canonical
  shape (`status`/`database`/`service`/`version`) instead of the old
  `{'status':'ok'}`.
- Latent flake in `_setup_concept_deps` (CPython recycled
  `id(client)` → duplicate lib_name → 409) fixed to `uuid.uuid4()`.
- New `tests/test_capability.py` — 6 tests: pins `/metadata`,
  `/capability-statement`, `/endpoints` and a CDR cross-service
  `$validate-code` contract mirroring
  `cdr.pdhc/cdr_app/app/services/plan_client.py::PlanClient._parse_parameters`.

### §5 ADR — all five decisions APPROVED 2026-06-22

- **D1**: local CodeSystem code = `Concept.guid` (HARD-reversibility).
- **D2**: single CodeSystem `plan-pdhc-local`.
- **D3**: routes stay at `/api/v1/...`; canonical `url` =
  `{PLAN_BASE}/fhir/{Resource}/{id}` (identifier, may not resolve).
  D3.b: `/api/v1/ValueSet?url=...` accepts both new and legacy forms
  during transition.
- **D4**: `version = str(vers_number)`, per-resource.
- **D5**: two-layer validator — `fhir.resources>=8.0` in `pytest` for
  fast shape-check; HL7 Java `validator_cli.jar` via `make conformance`
  for canonical conformance (CI wiring TBD).

### §6.5 + §6.6 foundation (this commit)

- `app/models/concept_models.py`: added `LOCAL_CODESYSTEM_ID`,
  `fhir_canonical_url(resource, id)`, and `fhir_version(model_obj)`
  next to `PLAN_BASE`. Single source of truth for the FHIR canonical
  URL form (ADR D3, Risk §9.3).
- `app/api/fhir_helpers.py` (new): shared `operation_outcome()`,
  `parameters_response()`, `fhir_json_response()`,
  `parse_parameters_body()`. `FHIR_CONTENT_TYPE = 'application/fhir+json'`.
- `app/api/terminology.py` left untouched (existing private helpers
  preserved for backward compat per spec §6.5 "do not retrofit").
- `requirements.txt`: added `fhir.resources>=8.0`.
- `tests/test_fhir_helpers.py` (new): 20 tests covering the URL
  builder, version helper, all four shared helpers, the D5 fast
  validator wiring (round-trip through `fhir.resources` pydantic
  models), and the D3 lint — forbids any file other than the URL
  helper from hardcoding `plan.pdhc.se/fhir/` or `{PLAN_BASE}/fhir/`
  patterns.

Test count: 76 → 102 (+26: 6 capability, 20 fhir_helpers).
All green; 3 consecutive full-suite runs no flakes.

### §6.1 — ValueSet resource + $expand

- `app/api/fhir_valueset.py` (NEW): four routes registered at `/api/v1`:
  - `GET /ValueSet/{guid}` → FHIR R5 ValueSet (url, version, status,
    compose, optional title/description).
  - `GET /ValueSet?url=&_count=&_offset=` → searchset Bundle. `?url=`
    accepts the new canonical form AND the legacy
    `/api/v1/(lookup/)?valuesets/{guid}` forms per D3.b transition rule.
  - `GET /ValueSet/{guid}/$expand` → expansion.contains[] (one entry
    per `(system, code, display)` resolved from
    `ValueSetValue → ValueCatalog → CanonicalLib.canonical_lib_url`).
  - `POST /ValueSet/$expand` with `Parameters` body (`url` or
    `valueSet` parameter; falls back gracefully when both forms supplied).
- All four routes emit `application/fhir+json` and return FHIR
  `OperationOutcome` on errors (400 invalid guid, 404 not found,
  required-parameter missing).
- All output validates against `fhir.resources` R5 pydantic models
  (D5 fast layer).
- ValueSet model unchanged. `ValueSet.to_dict()` (legacy CRUD JSON)
  unchanged. Existing test_valuesets.py membership/CRUD tests still
  pass (§2 regression contract held).
- `tests/test_fhir_valueset.py` (NEW): 22 tests across read/search/
  $expand-GET/$expand-POST/legacy-regression, including D3 canonical
  url pin, D3.b legacy-url acceptance, D5 fast-layer validation.

Test count: 102 → 124 (+22 fhir_valueset).
All green; 5 consecutive full-suite runs no flakes.

### §6.2 — scoped `$validate-code` (keeping the cdr.pdhc shim contract)

Strategy per spec §6.2: the existing global behavior at
`/api/v1/ValueSet/$validate-code` (no url, system+code only) is
unchanged. When the caller supplies a `url` / `valueSet` identifier,
the same route delegates to scoped logic in `fhir_valueset.py`. Two
new dedicated scoped routes also added.

- `app/api/fhir_valueset.py`:
  - `scoped_validate_code(vs, system, code)` public helper — checks
    membership in `vs`'s expansion; `system` may be the CanonicalLib
    URL (FHIR-canonical) OR name (cdr.pdhc form); empty system →
    match by code alone.
  - `resolve_canonical_lib(system_or_url)` — tries URL then name.
  - `GET /api/v1/ValueSet/{guid}/$validate-code?system=&code=` (+
    `%24` escape variant).
  - `POST /api/v1/ValueSet/$validate-code` with Parameters body
    (`url`/`valueSet` + `code` + `system`).
- `app/api/terminology.py`: `validate_code()` adds a branch at the
  top — if `url`/`valueSet` query param present, dispatch to
  `scoped_validate_code` via local import (no startup-time cycle).
  Bare `?system=&code=` path is **byte-identical** to before, so the
  cdr.pdhc shim contract is preserved.
- `tests/test_fhir_valueset.py` extended: +18 §6.2 tests across
  `TestScopedValidateCodeByGuid` (8), `TestScopedValidateCodeByUrl` (5),
  `TestScopedValidateCodeByPost` (3), `TestCDRGlobalContractAfter62` (2
  — re-pinning the exact cdr.pdhc request shape after the new branch).
  D5 round-trip via `fhir.resources.parameters.Parameters` model on
  the scoped responses.

Test count: 124 → 142 (+18 §6.2).
All green; 5 consecutive full-suite runs no flakes.
Existing `test_terminology.py` (global $validate-code, 21 tests) +
`test_capability.py::TestCDRValidateCodeContract` (3 tests) re-verified
green — the cdr.pdhc cross-service contract from §4.2 holds after §6.2.

### §6.4 — ConceptMap + $translate (the highest-value item)

The single platform ConceptMap maps every Concept row's
canonical_lib + canonical_refnumber binding into a FHIR R5 ConceptMap
keyed `plan-pdhc-canonical-bindings`. Source = local CodeSystem
`plan-pdhc-local` (ADR D2). Targets = each registered CanonicalLib's
URL. element.code = `Concept.guid` (ADR D1). Relationship = `equivalent`.

- `app/models/concept_models.py`: added
  `LOCAL_CONCEPTMAP_ID = "plan-pdhc-canonical-bindings"`.
- `app/api/fhir_conceptmap.py` (NEW): 4 routes at `/api/v1`:
  - `GET /ConceptMap/{id}` — read the single ConceptMap.
  - `GET /ConceptMap[?url=]` — searchset Bundle of size 0 or 1.
  - `GET /ConceptMap/$translate?system=&code=&targetsystem=` (+
    `%24` escape).
  - `POST /ConceptMap/$translate` with Parameters body.
- $translate is **bidirectional**:
  - When `system` == local CodeSystem URL, source code is a
    `Concept.guid` and target is the canonical binding (filtered by
    `targetsystem` if present).
  - When `system` is a CanonicalLib URL OR name (cdr.pdhc-friendly
    lenience), source code is a `canonical_refnumber` and target is
    the local Concept; `targetsystem`, if present, must equal the
    local CodeSystem URL.
- Risk §9.5 — `match` is shaped as a repeating FHIR Parameters part,
  never collapsed to a singleton. Two dedicated invariant tests pin
  this (zero-match shape + one-match shape).
- `tests/test_fhir_conceptmap.py` (NEW): 27 tests across read (7),
  search (3), local→canonical (5), canonical→local (5), POST (3),
  error paths (2), match-array invariant (2). D5 round-trip
  validation on ConceptMap, Bundle, and Parameters.

Test count: 142 → 169 (+27 §6.4).
All green; 5 consecutive full-suite runs no flakes.

### §6.3 — CodeSystem + $lookup with termbank delegation

The local concept set is now published as the single CodeSystem
`plan-pdhc-local` (ADR D2). Every entry uses `Concept.guid` as the
code (ADR D1) paired with `concept_display_text` as `display` and
`concept_explain` as `definition`. The CanonicalLib binding is
surfaced as `concept[].property` (`canonical-lib` + `canonical-ref`),
with property definitions declared at the top of the resource.

- `app/api/fhir_codesystem.py` (NEW). 4 routes at `/api/v1`:
  - `GET /CodeSystem/{id}` — read the singleton local CodeSystem
    with `content: 'complete'` (small platform; revisit if N>>10k).
  - `GET /CodeSystem[?url=]` — searchset Bundle of size 0 or 1.
  - `GET /CodeSystem/$lookup?system=&code=` (+ `%24` escape).
  - `POST /CodeSystem/$lookup` with Parameters body.
- `$lookup` is a two-branch facade:
  - When `system` matches `LOCAL_CS_URL`, look up Concept by guid
    and return Parameters with name/version/display/definition +
    canonical-lib / canonical-ref / status properties.
  - Otherwise resolve `system` as a CanonicalLib (URL OR name,
    consistent with $validate-code and $translate) and delegate to
    `app.termbank_client.lookup(lib.canonical_lib_name, code)` —
    the existing TTL-cached client that also backs
    `/api/v1/termbank/concept/...`. Pass-through return on hit;
    OperationOutcome 404 on miss (text mentions "unreachable" so the
    cdr.pdhc-style callers see the transient hint).
  - Unregistered `system` returns 404 **without calling termbank**.
- `tests/test_fhir_codesystem.py` (NEW): 20 tests across read (5
  — D1 guid-as-code, display, property, R5 validation), search
  Bundle (3), local $lookup (5), termbank-delegation (4 — URL form,
  name form, miss-with-unreachable-hint, unregistered-skips-termbank),
  POST (3). Termbank delegation tested via `patch.object` on
  `app.termbank_client.lookup` — no live network.

Test count: 169 → 189 (+20 §6.3).
All green; 5 consecutive full-suite runs no flakes.

### §6.7 + §6.8 — CapabilityStatement truth-up + conformance scaffolding

- `app/api/capability.py`:
  - **ENDPOINTS** list extended with all 15 new FHIR routes (ValueSet,
    CodeSystem, ConceptMap reads/searches/operations). PlanDefinition
    `$expand` description now explicitly says "NOT the FHIR ValueSet
    $expand — see /ValueSet/<guid>/$expand below" so future readers
    can't conflate the two.
  - **ValueSet** resource entry rewritten: declares both surfaces (the
    legacy CRUD AND the FHIR routes), `?url=` searchParam with D3.b
    note, `$expand` and `$validate-code` operations. `$validate-code`
    documentation explicitly calls out the global cdr.pdhc shim mode
    vs the new scoped mode.
  - **CodeSystem** resource entry rewritten: describes the single
    local CodeSystem `plan-pdhc-local` (ADR D2) with `Concept.guid` as
    code (ADR D1). `$lookup` operation calls out the termbank
    delegation rule.
  - **ConceptMap** resource entry added: single platform
    `plan-pdhc-canonical-bindings`, `$translate` operation,
    bidirectional, Risk §9.5 match-shape note.
  - **§7 explicit non-goals** declared as an OperationDefinition
    documentation block — `$subsumes`, is-a / descendant filters, and
    hierarchical properties are all named as deliberately unsupported.
- `tests/test_capability.py` extended with 6 §6.7 assertions: ValueSet
  declares expand+validate-code (with cdr.pdhc+scoped doc-strings);
  CodeSystem declares lookup with termbank-delegation doc; ConceptMap
  exists with translate; §7 non-goals are documented; new FHIR routes
  appear in `/endpoints`; PlanDefinition `$expand` doc warns it isn't
  terminology.
- `Makefile` (NEW): `make test`, `make corpus`, `make conformance`,
  `make check-jar`. `conformance` is the HL7 Java validator path
  (`VALIDATOR_JAR` env var); `corpus` emits the corpus into
  `tests/fhir_corpus/`. The Java jar is NOT vendored — `check-jar`
  tells the operator where to download it.
- `tests/conformance_corpus_emit.py` (NEW): boots a self-contained
  test app, seeds the minimum, calls every new §6 endpoint, and
  writes JSON files. End-to-end-tested in this session — 13 files
  emitted cleanly.
- `tests/fhir_corpus/README.md` (NEW): how to run conformance, where
  to download the jar, two-layer validation rationale.

§6.8 fast layer (`fhir.resources` pydantic R5 models) was wired
across §6.1-§6.4 test files as those landed. §6.8 slow layer (Java
`validator_cli.jar`) is scaffolded but the JAR download + CI job is
the "TBD devops" item called out in Risk §9.4.

Test count: 189 → 195 (+6 §6.7).
All green; 5 consecutive full-suite runs no flakes.

---

## §6 IMPLEMENTATION COMPLETE.

All seven work items shipped:
- §6.1 ValueSet + $expand (22 tests)
- §6.2 scoped $validate-code (18 tests)
- §6.3 CodeSystem + $lookup with termbank delegation (20 tests)
- §6.4 ConceptMap + $translate (27 tests)
- §6.5 cross-cutting I/O conventions (in fhir_helpers.py, 18 tests)
- §6.6 canonical URLs + versioning (2 fields in concept_models.py)
- §6.7 CapabilityStatement truth-up (6 tests)
- §6.8 fast layer (D5 fhir.resources, exercised in every §6.x test);
  slow layer scaffolded (Makefile + corpus emitter)

Plus prerequisites:
- §4 Prerequisites — 22-test URL fix + capability/CDR contract pin
- §5 ADR (all five decisions approved 2026-06-22)

Total tests: 76 → 195 (+119). Green-baseline stable across all 5
consecutive full-suite runs. §2 regression contract (DO NOT BREAK)
holds: cdr.pdhc plan_client global `$validate-code` shape is
identical, verified by `TestCDRValidateCodeContract` (§4) and
`TestCDRGlobalContractAfter62` (§6.2 explicit pin).

**Outstanding** (not blocking ship):
1. CI job that runs `make conformance` against PRs (Risk §9.4
   long-tail).
2. The 3 open questions at the bottom of the DECISIONS ADR
   (CodeSystem.property URI scheme, ConceptMap multi-group future,
   POST validate-code body shape if external consumers ask) — none
   block §6 deployment.

### Documentation review 2026-06-22

Audited every doc in the repo for §6-staleness; fixed the following:

- `plan_pdhc_fhir_terminology_profile_instruction.md` — status line
  updated from "Specification for implementation. Nothing here is
  built yet." → "**IMPLEMENTED 2026-06-22.** All §6 work items
  shipped..."
- `readme.md` — added a bullet describing the new FHIR R5 terminology
  profile (with links to spec + ADR).
- `planp/docs/api_reference.md` — TWO categories of fix:
  (a) the same stale URL-prefix bug we caught in tests was in here
      too: 44 substitutions across canonical-libs/concept-types/
      response-types/units/plandef-types/intended-uses/valuesets/
      values from `/api/v1/X` → `/api/v1/lookup/X`. Same root cause
      as the tests (commit `00440b7` moved blueprint but didn't
      update either tests or docs).
  (b) added a new top-level "FHIR R5 Terminology Profile" section
      (~140 lines) covering ValueSet/CodeSystem/ConceptMap routes,
      $expand/$validate-code/$lookup/$translate, D3 canonical URL
      convention, D3.b legacy URL transition rule, termbank
      delegation rule, dual-mode $validate-code, explicit §7
      non-goals, and the conformance toolchain. Added a forward-link
      callout in the existing ValueSets section. Added a "NOT the
      FHIR ValueSet $expand" warning on the PlanDefinition $expand
      doc to prevent future confusion.
- `plan_description.md` — added a new "§9 FHIR R5 terminology profile"
  section + listed the four new modules in the source-files preamble.
- `DEPLOYMENT_PLAN.md` — added `Flask-Cors`, `openpyxl`,
  `fhir.resources>=8.0` to the requirements example block (was
  missing the latest two from previous landings as well as the new
  one), plus an upgrade callout for existing deployments.
- `newtask.txt` (NEW) — Rule 2 required this file; it didn't exist.
  Captures current focus (§6 done) and the next-up triage list.
- `app/api/capability.py` `DOCS_CATALOG` — registered both the spec
  and the ADR so `/api/v1/docs` and `/api/v1/docs/{name}` find them.
  Verified end-to-end (`Docs found: 11; both new docs FOUND`).

Test count unchanged (docs only): 195. All green; 3 consecutive
post-doc runs no flakes.

### Deploy to miserver 2026-06-22T12:24Z

Tarball-based deploy (30 files) followed by `docker-compose build app`
and `docker-compose up -d app` swap. ~5s outage. All five new FHIR
routes verified 200 externally via Cloudflare; cdr.pdhc `$validate-code`
contract shape byte-identical to pre-deploy.

Full log with what-was-NOT-done section:
[`DEPLOY_2026-06-22_FHIR_TERMINOLOGY.md`](DEPLOY_2026-06-22_FHIR_TERMINOLOGY.md).

## 2026-06-23 — post-deploy work (conformance fixes + CI + ADR D6-D8 + reconciliation + forms tests)

After the 2026-06-22 §6 deploy, six more commits landed on `main`:

| Commit | What | Ticket |
|---|---|---|
| `bb52910` | **Conformance fixes**: bdl-18 self link on all 3 searchset Bundles, ConceptMap.sourceScope dropped (FHIR R5 requires it to reference a ValueSet, not a CodeSystem), FormDefinition removed from CapabilityStatement.rest.resource[] (not a real FHIR resource type), security.service simplified to text-only CodeableConcept. **Conformance run: 13/13 corpus files PASS, 0 errors.** Redeployed to miserver. | (in-session) |
| `090cc8b` | **CI conformance workflow** (`.github/workflows/conformance.yml`): triggers on push/PR to main + paths-filtered to terminology surface; caches `validator_cli.jar` v6.9.10; runs `make corpus && make conformance`. | #253 |
| `1710546` | **CI tilde-expansion fix**: dropped literal `~` from `VALIDATOR_JAR` env (Makefile default `$(HOME)/.local/share/fhir/...` works correctly). | (follow-up) |
| `ccbbf15` | **ADR D6/D7/D8 resolution**: locked the three deferred open questions. D6 wires `concept[].property.uri` as `{LOCAL_CS_URL}#{property-code}` (canonical-lib / canonical-ref / status). D7 confirmed multi-group ConceptMap. D8 confirmed POST $validate-code body shape. Redeployed; URIs visible at `https://plan.pdhc.se/api/v1/CodeSystem/plan-pdhc-local`. | #256 |
| `57b239d` | **3 prod-only edits reconciled** into the canonical source: PlanDefinition archived-filter in `/api/v1/plandefinitions`; `to_dict()` exposes the `archived` boolean on PlanDefinition; pdhc_db port mapping changed from `9031:5432` (binds 0.0.0.0) to `127.0.0.1:9031:5432` (CLAUDE.md §3 loopback). | #254 |
| `f57020b` | **Characterization tests** for `/api/v1/forms*` and `/form-definitions*` — orthogonal to §6 but in §2's DO-NOT-BREAK list. 22 tests pinning auth gates + broad response shape across 8 forms routes + 10 form-definitions routes. Suite 195 → 217. | #255 |

Tests across this work: 195 → 217. CI gated on conformance going forward. All
six commits deployed via the same tarball+`docker-compose build`+`up -d` swap
pattern as the 2026-06-22 ship.


## 2026-06-24 — /api/v1/docs serving fix (ticket #273)

User-facing symptom: `GET /api/v1/docs` listed only 2 of 12 cataloged
documents; `GET /api/v1/docs/<filename>` returned 404 for the missing 10.

Root cause: two compounding bugs.

1. **Dockerfile build context was too narrow.** `COPY docs/ ./docs/`
   only covered the 4 files inside `planp/docs/`. The other 10
   cataloged docs live at the **repo root** (`progress.md`,
   `top_rules.md`, `plan_pdhc_fhir_terminology_profile_*.md`, …),
   outside the build context.
2. **Intended fallback — the `../:/project-docs:ro` volume mount in
   `docker-compose.yml` — silently failed in prod.** Confirmed live on
   miserver: the bind mount sources `/usr/local/www/plan.pdhc` (which
   exists, populated with the .md files), but Colima's `default`
   profile only virtiofs-mounts `/Users/miserver` — `/usr/local/www`
   is invisible inside the VM, so the bind mount destination is
   empty inside the container.

Fix (Option C from the audit options I surfaced): bake the docs into
the image. Concretely:

- `planp/docker-compose.yml`: `context: .` → `context: ..`,
  `dockerfile: Dockerfile` → `dockerfile: planp/Dockerfile`. Dropped
  the now-redundant `../:/project-docs:ro` volume.
- `planp/Dockerfile`: prefixed existing COPYs with `planp/`; added an
  explicit `COPY <root-docs…> ./docs/` block listing the 10 root
  docs by name (no glob — a stray root-level .md will NOT silently end
  up in the image); plus a `COPY readme.md ./docs/readme.md` for the
  case-mismatch between `README.md` (Git tracked) and the lowercase
  on-disk variant on miserver.
- `.dockerignore` (new at repo root): keeps the build context small
  now that it covers the whole repo — excludes `venv/`,
  `node_modules/`, `.git/`, `db_backups/`, `*.docx`, `*.pdf`, secrets,
  IDE/macOS noise, etc.
- `planp/app/routes/main.py`: deduplicated the second `DOCS_CATALOG`
  dict here (was drifting — referenced sso_* docs that the API
  catalog didn't, and missed the two terminology-profile docs the API
  catalog adds) by importing the single source of truth from
  `app/api/capability.py`. Same dict serves both the `/docs/` UI and
  `/api/v1/docs` API.

Live verification post-deploy: 12/12 cataloged docs serve `200` on
`https://plan.pdhc.se/api/v1/docs/<filename>`, and the docs index lists
all 12. Tagged the prior image as `planp-app:rollback` before rebuild
for fast revert.

---

## 2026-06-30 — rollup #325 surgical pass

Audit-driven hardening pass triggered by `Divergencies_code_vs_docs.md` (2026-06-30). Nine surgical tickets from rollup #325 landed in one session; seven design-flavoured tickets (#326 #328 #331 #332 #334 #336 #338) are deferred until the user makes the design choices.

Test suite: 222 → **225 passed** in 1.75s (3 new tests). No regressions.

### #335 — Delete or relocate orphan `planp/agentation-loader.jsx` — DONE — Relocated to `planp/app/static/src/agentation-loader.jsx` (it imports `agentation` from package.json deps, so it's the legitimate source of `static/js/agentation.bundle.js`). Added `static/src/BUILD.md` with the esbuild rebuild command.
### #333 — Delete `POST /api/v1/PlanDefinition` 501 stub — DONE — Handler at `fhir_plandefinitions.py:86-92` removed; test updated to assert 405 (Flask's default for unbound method on registered route).
### #327 — Delete dead JWT machinery — DONE — Dropped JWT_* config keys, `JWTManager` import/init, `Flask-JWT-Extended` dep, `JWT_SECRET_KEY` from `.env.example`. App boots clean; all 225 tests pass.
### #329 — Fix `/api/v1/lookup` serializer URLs — DONE — `ValueSet.to_dict` (line 245) and `Concept.to_dict.valueset_url` (line 380) now emit `/api/v1/lookup/valuesets/{guid}`. New test file `test_lookup_url_consistency.py` covers both.
### #330 — `Concept.update_concept` should bump `date_valid` — DONE — Added `concept.date_valid = datetime.now(timezone.utc)` before commit. New `test_update_bumps_date_valid` (1.05s sleep + strict-greater assertion) added to `test_concepts.py::TestConceptCRUD`.
### #337 — Fix `SSO_CALLBACK_URL` default + add SSO_* vars to `.env.example` — DONE — `config.py:30` default now `http://localhost:9030/api/v1/auth/callback`. `.env.example` gained SSO_BASE_URL/SSO_CLIENT_ID/SSO_CLIENT_SECRET/SSO_CALLBACK_URL block with note that `AUTH_DISABLED=true` skips SSO entirely for local dev.
### #339 — Fix `README.md` "Running locally" — DONE — Three-step `./start.sh`-based flow; new "How loopback-only exposure works" paragraph explains the compose port map is the gate, not the gunicorn flag.
### #340 — Update FHIR deploy doc + broaden conformance `paths:` filter + drop "no automated tests" framing — DONE — `DEPLOY_2026-06-22_FHIR_TERMINOLOGY.md` items #2/#3 marked RESOLVED 2026-06-23; `.github/workflows/conformance.yml` `paths:` broadened to include `fhir_service.py` + `app/__init__.py` for both `push:` and `pull_request:`; FHIR instruction §2 and §4 updated to cite the live 222-test suite.
### #341 — Add a pytest CI job — DONE — `.github/workflows/test.yml` runs `pytest tests -x -q --maxfail=3` on every push + PR. Python 3.14, pip-cached, 10-min timeout.

### Not yet closed in ticket queue
Each child ticket is still open on `ticket.mitidbok.se` so the operator can manually `/respond` (which auto-closes) after a code review. No `/respond` was posted automatically.

## 2026-06-30 — rollup #325 design pass

Follow-on session — the 7 design-flavoured tickets the surgical pass deferred. User made 4 explicit design choices via AskUserQuestion before this pass ran:

| Ticket | User decision |
|--------|---------------|
| #328 rate-limit | Global default + exempt the free routes |
| #331 D4 carve-out | Lift both CodeSystem + ConceptMap to fhir_version() |
| #332 PlanDef URL | Hard cutover to {PLAN_BASE}/fhir/PlanDefinition/<id> |
| #338 doc rewrite | Rewrite in place + drop DEPLOYMENT_PLAN from /api/v1/docs |

Test suite: 225 → **244 passed** (19 new tests across the 7 tickets). No regressions.

### #328 — Rate-limit redesign: RATELIMIT_DEFAULT + exempt — DONE — `Limiter(default_limits=['200/minute'])` in `app/__init__.py`; `RATELIMIT_DEFAULT` set; `@limiter.exempt` on `/api/health` + `/capability-statement` + `/metadata` + `/endpoints`; service-key callers globally exempted via `@limiter.request_filter`. Eight blueprint-level `limiter.limit("200/minute")(<bp>)` no-ops removed across `auth.py`, `capability.py`, `dispatch.py`, `form_definitions.py`, `forms.py`, `fhir_plandefinitions.py`, `plandefinitions.py`, `lookup_tables.py`, `concepts.py`. New `test_rate_limit.py` (3 tests) asserts 201st request returns 429 and exempt endpoints never 429.

### #326 — Capability rewrite — DONE — Auth block lists only the real GET routes + service-key bypass; rate-limit block reflects the actual 200/min + exempts; all lookup endpoints corrected to `/api/v1/lookup/...` prefix (the test surfaced ~40 endpoints had wrong paths!). New `test_capability_truth.py` (4 tests) walks every advertised endpoint and asserts it resolves to a real route via `app.url_map`.

### #331 — D4 carve-out: lift BOTH CodeSystem + ConceptMap to fhir_version() — DONE — Added `_codesystem_version()` (returns `str(max(Concept.vers_number))`) in `fhir_codesystem.py` and `_conceptmap_version()` (filtered to rows where `canonical_lib IS NOT NULL`) in `fhir_conceptmap.py`. Both replace hardcoded `'1'` on the read endpoint AND on the $lookup `version` reply. DECISIONS.md D4 "TBD" carve-out replaced with RESOLVED text. New `test_fhir_version_uniform.py` (6 tests) asserts version derives correctly and never empty.

### #332 — PlanDefinition canonical URL hard cutover — DONE — `fhir_service.py:31` and three more spots in `fhir_plandefinitions.py` (bundle `fullUrl`, bundle resource `url`, single-read `url`) all switched to `fhir_canonical_url('PlanDefinition', fhir_id)`. New `test_plandefinition_canonical_url.py` (3 tests) pins the new shape and asserts the legacy `pdhc.se/PlanDefinition/` form is no longer emitted.

### #334 — Drop legacy `/CarePlan/<guid>/dispatch` alias — DEFERRED — Gunicorn in `pdhc_app` is not configured with `--access-logfile`, so docker logs only capture migration + startup INFO. There is no way to count `/CarePlan/...` hits in the last 7 days without first enabling access logging on the production container. Per the ticket's stop rule the deprecated handler stays in place. Follow-up: enable gunicorn access logging in `entrypoint.sh` (add `--access-logfile -`), redeploy, wait ≥7 days, then revisit #334.

### #336 — DB-name docs sweep — DONE — Set `pdhc_gateway` as the default in `.env.example` and `config.py` (both with a comment explaining the legacy-name retention and pointing to memory `feedback_db_safety.md`); patched `planp/db_schema_snapshot.md`. `DEPLOYMENT_PLAN.md` + `SSO_INTEGRATION_PLAN.md` were rewritten under #338 and pick up `pdhc_gateway` there. The running database was NOT renamed.

### #338 — Rewrite-in-place + drop DEPLOYMENT_PLAN from /api/v1/docs — DONE —
- `DEPLOYMENT_PLAN.md`: 966 → ~140 lines. Container-based deploy model, SSO model, no JWT, no ghost scripts, no `_obs_gateway_repo`, `pdhc_gateway` DB name.
- `SSO_INTEGRATION_PLAN.md`: 223 → ~110 lines. H1-H4 handshake + per-request revalidation + service-key bypass. No `safe_restart.sh`/`server_deploy.sh`/JWT refresh.
- `plan_description.md` §6: key order corrected to match `services/fhir_service.py:19-30`.
- `plan_description.md` §7.1: SSO model + 200/min global default; no JWT login/refresh; no 10/min claim.
- `plan_description.md` §7.2: all paths under `/api/v1/lookup/` with explanatory note.
- `planp/docs/api_reference.md` lines 10-77: auth section rewritten (SSO redirect handshake, per-request revalidation, service-key bypass, ghost-route note); rate-limit block updated. The rest of `api_reference.md` was untouched.
- Confirmed `DEPLOYMENT_PLAN.md` is NOT in `DOCS_CATALOG` so it's already not served via `/api/v1/docs`. New `test_docs_serving.py` (3 tests) pins this contract.

### Not yet closed in ticket queue
Each child ticket (#326 #328 #331 #332 #336 #338) and the still-deferred #334 remain open on `ticket.mitidbok.se` so the operator can manually `/respond` (auto-closes) after reviewing the diff. No `/respond` was posted automatically.

### epic #516 — Guided PlanDef authoring assistant (opt-in, Claude-assisted) — GA-1/2/3/6 DONE (2026-07-31)
Motivation: an authoring-surface audit found plan.pdhc has almost no guardrails
for a non-expert PlanDef author — model is permissive, response_type is a
free-text lookup (not an enum), terminology codes are never verified, and the
one real cross-field rule (choice⇒valueset) lives only in the web route so the
JSON API bypasses it. Two-layer tool, opt-in (flag default OFF), reviewed-draft
only. MDR-aware (thresholds feed request.pdhc alerts).

- **GA-1 (#517) plandef_validation.py** — deterministic Layer-1 floor shared by
  web + API. 9 codes: E-UNIT-REQUIRED, E-VALUESET-REQUIRED, E-RESPONSE-TYPE-UNKNOWN,
  E-TERM-MISSING, W-TERM-UNVERIFIED, W-UNIT-CONTRADICTS, E-DANGLING-REF,
  E-RANGE-INVERTED, W-EMPTY-PLANDEF. No LLM, no required network (termbank
  injected/optional). 16 tests.
- **GA-2 (#518) plandef_assistant.py** — Layer-2 Claude co-author. Anthropic
  Messages API over requests; model allowlist (default claude-sonnet-5; also
  claude-opus-4-8, claude-haiku-4-5); ANTHROPIC_API_KEY from env only.
  Search-first (existing concepts + termbank), self-checks its own proposal
  against GA-1, degrades gracefully (never raises), sends no PHI. 7 tests (HTTP
  mocked).
- **GA-3 (#519) /api/v1/authoring** — opt-in blueprint (models/validate/assist),
  @requires_role('read_write'); whole surface gated by AUTHORING_ASSISTANT_ENABLED
  (default false). Config + .env.example added. 6 tests.
- **GA-6 (#522)** — docs/plandef_authoring_assistant_design.md (+ .docx), offline.

Full suite: **280 passed** (was 260 + 20 new; import-test collision avoided by a
non-colliding test canonical-lib name). Nothing touches existing save paths.

Deferred / open at the time: **GA-4 (#520)** builder UI Check/Assist panel;
**GA-5 (#521)** promote L1 to fail-closed on save. Epic **#516** stays open as
umbrella.

**UPDATE 2026-08-06 (#525):** GA-4 and GA-5 are now **DEPLOYED**. Prod `pdhc_app`
runs the GA-5 fail-closed enforcement (`PLANDEF_VALIDATION_ENFORCED` defaults
true) with `AUTHORING_ASSISTANT_ENABLED=true` (`ANTHROPIC_API_KEY` unset →
Layer-2 Claude assist dormant, Layer-1 Check live; decision tracked in #527).
The "Not deployed — local build only" framing above is **superseded** — the
whole #516 reform is live. Health path corrected in README.md (`/api/health`).

### #516 post-deploy fix (2026-07-31) — validator prod-vocabulary alignment
Live functional test in pdhc_app revealed prod response_type lookup names
['Free text','Single choice','multiple choice','numerical','Integer','Slider'].
Two were absent from forms_service.RESPONSE_TYPE_MAP ('numerical','Free text'),
so the validator would false-positive E-RESPONSE-TYPE-UNKNOWN on real concepts.
Fix (validator-scoped, forms path untouched): _RESPONSE_TYPE_ALIASES
{numerical->numeric, free text->text}; and E-UNIT-REQUIRED now fires only for
numeric (quantity), not slider/integer (dimensionless). +3 tests; suite 283 green.
Follow-up: forms_service.RESPONSE_TYPE_MAP has the same latent gap for form
production (out of scope here) — candidate for a small alignment ticket.

### #521 GA-5 fail-closed enforcement — BUILT (2026-08-01)
After the data cleanup took prod from 33→0 blocked concepts, wired the deterministic
validators into ALL concept + plandef save paths (web + JSON API, closing the API
bypass): ERROR-severity issues reject the save (HTTP 422 / flash), warnings pass.
Admin/SU override via override_validation=1 (audited to app log). Kill-switch
PLANDEF_VALIDATION_ENFORCED (default true). save_guard.py + 7 tests; full suite 297 green.
Every existing prod row already passes, so enabling this blocks only NEW invalid saves.

### #530 — Transfer page (promote synthetic cdr_6 → working CDR) — BUILT + CODE-DEPLOYED (2026-08-06)

plan.pdhc's operator-facing trigger for the CDR-transfer capability. plan is the
authoring plane and does NOT move data itself — a thin proxy over cdr_6's
server-side engine (#529). Source fixed to cdr_6 (synthetic) → safe for any
authenticated read_write professional. Local commit da9a984 (main); code
deployed to pdhc_app (docker compose up -d --build).

- Routes: GET /transfer (SSO page) + /api/v1/transfer/{targets,preview,execute}
  (@requires_role read_write; also callable via X-Source-Service service key).
  _call_cdr6() proxies cdr_6 POST /api/v1/transfer as X-Source-Service: sim.pdhc
  (cdr_6 sim-only, Rule 2). Graceful degrade 503/502. execute audit-logged.
- Verified live: /transfer 302 (SSO), /api/v1/transfer/targets no-auth 401,
  /api/health 200, migration head d4f5a6b71208 unchanged (no migration).
- Tests: tests/test_transfer.py (+12). Full suite 320 passed.

**Env wiring PENDING (operator step — enables live cross-CDR movement):**
plan .env: CDR6_BASE_URL=http://host.docker.internal:9055, CDR6_SERVICE_KEY =
cdr_6's SIM_PDHC_SERVICE_KEY. cdr_6 .env (finishes #529): CDR1..5_BASE_URL=
http://host.docker.internal:{9046,9146,9246,9346,9446}. Then `docker compose up
-d` on BOTH (picks up .env). Until wired, the Transfer page reports "not
configured" (handled gracefully). Live e2e smoke: generate a throwaway run into
cdr_6 via sim, Preview (count), Execute, verify destination rises; purge test run.

## 2026-10-05 — loader.pdhc retired; PLAN_LOADER_SERVICE_KEY destroyed

Operator decision: "loader.pdhc is a lame project" (#736, closed), then "kill
PLAN_LOADER_SERVICE_KEY".

### What it was
A service-key identity in `planp/app/api/auth.py` naming **no repo** — a
bulk-concept loader run from the operator's machine. Its key was **live and
non-empty (43 chars)** in the running `pdhc_app`, created 2026-04-28, **never
rotated** — the same batch as the `monitor.pdhc` key destroyed under #727. And
plan checks the service-key path **first** in `requires_role`, so a valid key
bypassed SSO entirely.

It was found only by `tools/build_platform_graph.py`. Two hand audits of exactly
this question (#727's and #729's) had already reported the wrong answer — two
allowlists, then three. There are four.

### Removed from
- `planp/app/api/auth.py` — the `KNOWN_SERVICES` entry
- `planp/app/config.py` — the config read; the env var is now inert wherever set
- `planp/app/api/capability.py` — `known_sources`, which advertised it.
  Advertising an identity that cannot authenticate is worse than not advertising
  it: a caller follows the documentation and gets a 403 the documentation says
  is impossible.
- `planp/docs/technical.md` — three places

### What this breaks, deliberately
Both bulk loaders are now dead:
- `plan.pdhc/tools/load_catalogue.py` — marked RETIRED at the top rather than
  deleted, because it documents the bulk-load wire format
- `sim.pdhc/concepts/load_to_plan.py` — **in another repo, left untouched**; it
  will 403. Flagged to the operator rather than edited.

If bulk loading is wanted again: mint a **new** identity under its own name with
its own key. Do not reinstate this one — reusing a retired credential is how the
platform accumulated three orphan identities.

323 tests pass (was 320). `tests/test_loader_identity_retired.py` pins the
removal, the config absence and the capability statement; the first was verified
to fail with the entry restored.

### 2026-10-05 — after retiring loader.pdhc: the service-key bypass is vestigial

With `loader.pdhc` gone, `KNOWN_SERVICES` holds one entry — `sim.pdhc` — and
**`SIM_PDHC_SERVICE_KEY` is unset in plan's production `.env`** (verified in the
running `pdhc_app`: `_service_key_outcome()` returns `False` for `sim.pdhc`).

So the service-key bypass currently **admits nobody**. That is the third time
this shape has appeared — an allowlist entry that cannot authenticate, and is
indistinguishable from one nobody has tried (`2gate.pdhc` #732, `monitor.pdhc`
#727). It is exactly what the live-config layer (#746) exists to surface
automatically instead of by hand.

### Correction to a claim made the same day
It was first reported that "if sim is meant to resolve concept GUIDs against plan
at runtime, it currently can't". **That was wrong.** It can, and does. The real
shape, checked:

- `sim/plandef_client.py` calls `GET /api/v1/plandefinitions` and
  `/plandefinitions/<guid>` at runtime.
- Those routes carry **no `@requires_role`** — an unauthenticated GET returns
  **200** (probed on 127.0.0.1:9030).
- sim sends `X-API-Key`, which **those routes never read** — only
  `planp/app/api/forms.py` reads that header.

So sim's authentication header is decorative on this path, and the call succeeds
because the route is open. sim never touches `KNOWN_SERVICES` at all.

### What follows
1. **plan's service-key bypass looks entirely dead.** It existed for `loader.pdhc`
   (retired today) and for a sim path that sim does not use. Removing it
   altogether would close the surface rather than leaving a dict that admits
   nobody — the same reasoning as dashboard's empty dict in #729. Needs a
   decision, not an assumption: unset today is not the same as never needed.
2. **Separately, and bigger: `GET /api/v1/plandefinitions` is open.** So is
   `GET /api/v1/concepts`. For a terminology and plan catalogue that may well be
   deliberate — these are definitions, not patient data — but it is worth being
   a recorded decision rather than an accident, because the service-key
   machinery sitting beside it implies someone once thought otherwise.

## 2026-10-07 — #771 PARTIAL: the bridge is in, the merge is not

**Done:** `_find_matching_contract` accepts every identifier a PlanDefinition
answers to. It was passed only `fhir_id`, while 7 of the 10 live contracts
reference the `guid` — so dispatch answered "No active contract found" for all
seven. That was a live defect underneath the identifier question, now fixed and
verified against the real contracts.

**NOT done, by operator decision 2026-10-07 ("don't touch the contracts now"):**

1. rewrite the 3 contract topics that use `fhir_id`
   `b6f30058 → febf8ec1` and `eef8a26b → 6db24959`
2. set `fhir_id := guid`, or drop the column
3. simplify the matcher back to a single reference

Those 3 contracts are **b23c8bec (Medituner)**, **58d10bff (CambioCaregiver)**
and **ff10d695** — the live external provider integrations, which is why they
are not being rewritten casually.

**The bridge is stable indefinitely.** Because the matcher accepts both, the
three steps above can happen in any order with no window in which dispatch
breaks. The cost of leaving it is that two identifiers for one object remain
alive — exactly what #771 exists to end, and what #777's register records as
the platform's only UNRESOLVED canonical identifier.

Recommendation when it resumes: canonical = the `guid` value. request.pdhc's 27
ServiceRequests and the `plandefinition_goals` FK already use it; only 3 contract
blobs need touching, against 27 rows plus an FK the other way.

## 2026-10-07 — #771 scope correction: the 3-step plan was missing a step

Operator authorised the contract rewrite ("go 771"). Two findings before any
write, and they change the plan recorded above.

### 1. onboard.pdhc had to go first, and was not in the plan at all

`onboard.pdhc/app/services/plan_client.py::plan_fhir_id()` returned the
`fhir_id` deliberately, because "existing contracts use the FHIR id" (OB-13 q4).
That was true, and it is why the duplication survived: **every onboarding
reproduced the convention it was observing.** Rewriting the three contracts
without fixing this would have been undone by the next provider onboarding.

Fixed first, in onboard commit `26f41e0` — `plan_topic_id()` now returns the
guid, `plan_fhir_id` is a thin alias, the deprecated room field mirrors the
guid, and three tests that asserted the old behaviour are inverted. 196 tests
pass. **This is the prerequisite and it is done.**

### 2. It is FOUR topic references, not three

The note above said "3 topics reference the fhir_id". It is 3 *contracts* but
**4 references** — `58d10bff` (CambioCaregiver) carries two, both `fhir_id`.

Measured across all 10 live contracts, every one `executed`:

| contract | topic references |
|---|---|
| b23c8bec (Medituner) | `b6f30058` fhir_id |
| ff10d695 | `b6f30058` fhir_id |
| 58d10bff (CambioCaregiver) | `eef8a26b` fhir_id **and** `b6f30058` fhir_id |
| 0dd27d11, 87bf255d, 48983011, 47566228, c735ac4e, eb4a0e20, 486e9349 | `febf8ec1` guid |

Tally: 7 references on the guid, **4** on a fhir_id.

### The rewrite that remains — OPERATOR-ONLY

| from | to | contracts |
|---|---|---|
| `PlanDefinition/b6f30058-8dfe-42ec-82d1-eda893ba5f1e` | `PlanDefinition/febf8ec1-1c2a-454e-ad42-0b294dc59493` | 3 |
| `PlanDefinition/eef8a26b-ca71-40c6-ab07-32c8bd33f1f8` | `PlanDefinition/6db24959-4558-4936-ac75-cabc0339f383` | 1 |

Verified before proposing it: each retiring id occurs **exactly once per
contract and only as a `PlanDefinition/<uuid>` topic reference**, so a scoped
replace touches nothing else in the document. Topics must be edited **in
place** — never delete and recreate a contract, because its PATs are bound to
the contract guid and would dangle.

Backup already taken:
`miserver:~/backups/predeploy/contract.pdhc/20261007T084454Z/` —
`contract_records_before.sql` (pg_dump) and `contracts_before.tsv` (all 10
rows), verified to contain all 10 guids.

**Claude could not perform this write.** The permission layer refused the remote
database write, and then refused a reviewable SQL file for it. A first attempt
was also written badly — the string literals were assembled with `chr()`
concatenation to dodge shell quoting, which made a write against live
external-provider contracts unreadable. That attempt was refused before it ran;
nothing was written, and it should not be repeated in that form.

### Then, and only then

3. `fhir_id := guid` in `plan_definitions` (3 rows), or drop the column.
4. The matchers can stay tolerant. `_find_matching_contract` here and
   `match_service` in request.pdhc both accept either identifier, and a
   restored backup could still carry an old reference. Recommend documenting
   the tolerance rather than deleting it — the ticket asks for the translation
   step to go, but the cost of keeping it is a comment and the benefit is
   surviving a restore.

**No broken window while this waits.** Both matchers accept both identifiers, so
the steps can happen in any order, and dispatch works throughout.

## 2026-10-07 — #771 retried: the rewrite is verified but still operator-only

Retried the contract topic rewrite. The verification now rests on a first-hand
read of both databases rather than on the earlier survey, and it **confirms the
plan while correcting one number**. The write itself was refused again.

### What is now verified first-hand, not inferred

The pairing was read directly from `plan_definitions` on the live plan db, which
the earlier note never did — it had the mapping from the contract side only:

| guid (surviving) | fhir_id (retiring) | title | status |
|---|---|---|---|
| `febf8ec1-1c2a-454e-ad42-0b294dc59493` | `b6f30058-8dfe-42ec-82d1-eda893ba5f1e` | Asthma home monitoring | active |
| `6db24959-4558-4936-ac75-cabc0339f383` | `eef8a26b-ca71-40c6-ab07-32c8bd33f1f8` | Kontinuerliog glukosmätning | active |

So both rewrite targets exist and are `active`. A rewrite pointing at a
non-existent plan was the one failure mode that could not be undone by reverting
a string, and it is ruled out. (There is a third PlanDefinition, `56277846` /
`05931f73` "CGM", referenced by no contract under either identifier.)

Re-counted occurrences per contract in `contract_records.fhir_contract`:

| contract | `b6f30058` | `eef8a26b` |
|---|---|---|
| b23c8bec (Medituner) | 1 | 0 |
| ff10d695 | 1 | 0 |
| 58d10bff (CambioCaregiver) | 1 | 1 |
| the other 7 | 0 | 0 |

**4 references, 3 contracts, each retiring id exactly once per row** — the
corrected count holds. Both reference strings are 51 characters, so a scoped
swap leaves every document the same length; that is a cheap invariant for the
operator to assert, alongside "0 retiring references remain", "4 surviving
references exist in those 3 rows" and "10 contracts still present".

`fhir_contract` is a `json` column, so a swap must round-trip through `::text`
and back through `::json` — which also means a replace that broke the document
would fail on the cast rather than store rubbish.

### Why it is still not done

The permission layer refused the write a **fourth** time, now including the
attempt to write a reviewable `.sql` file for it. The refusals are consistent and
correct in kind: this is an unattended edit to live external-provider contracts.
I stopped rather than route around it, and nothing was written — the pre-state
above is the current state.

The first attempt at this, days-old now, was also written badly: the string
literals were assembled with `chr()` concatenation to dodge shell quoting, which
made a write against live contracts unreadable to both the operator and the
permission layer. That attempt never ran and must not be repeated in that form.
The readable-file approach that replaced it is the right shape; it simply needs
an operator to run it.

**This is the only step that needs a human.** It needs: a transaction, the
replace scoped by those three contract guids, the four assertions above with a
`RAISE EXCEPTION` on any mismatch so a surprise rolls back instead of
committing, and `updated_at = now()`. Edit **in place** — never delete and
recreate a contract, because its PATs are bound to the contract guid and would
dangle. Backup stands at
`miserver:~/backups/predeploy/contract.pdhc/20261007T084454Z/`.

### Done in this pass

Step 4 is settled and implemented: `_find_matching_contract`'s docstring now
carries the corrected 3-contracts/4-references count, and records that the
tolerance **stays** after convergence. The ticket asks for the translation step
to go, but a contract restored from a backup predating the rewrite still carries
a retiring reference, and the cost of keeping the leniency is one set
comprehension on a path that silently 404s when it guesses wrong. Delete the
duplication, not the tolerance that makes the duplication survivable.
7 dispatch identifier tests pass.

Step 3 (`fhir_id := guid` on 3 `plan_definitions` rows) **must not go first.**
It would strip `b6f30058` and `eef8a26b` of all meaning while 4 contract topics
still reference them, and the matcher's tolerance cannot help — it resolves the
plan, then looks for a topic that no longer matches. Dispatch would break for
Medituner, CambioCaregiver and ff10d695. Contracts first, then the column.

## 2026-10-07 — #786 plan.pdhc reform (items 1, 2, 3, 5 done; 4 is a decision)

Operator request: explain the domain model on the landing page, assume local,
bring /docs up to date, answer whether /transfer belongs here, and inventory the
PlanDefinition GUIDs. 344 tests pass.

### Item 1 — the domain model, on the landing page

The dashboard was nine cards and nine counts with no statement of how the
objects relate, so the ordering concept -> value set -> PlanDefinition had to be
inferred from the card order. Added the operator's own wording plus the same
sentence drawn as a chain: Term -> Concept -> Value set -> Transaction ->
PlanDefinition. The chain stacks vertically under 760px rather than squeezing
five boxes.

### Item 2 — "no reference to canonical libs" now means LOCAL

`Concept.canonical_lib` is `NOT NULL`, and **three independent paths each
refused rather than defaulting**: the web form (`required` + empty option), the
API (400), and the CSV importer (ValueError). So importing a spreadsheet of
purely local concepts — what a clinic writing its own terms actually has — was
impossible without typing "local" into every row.

Added ONE decision point, `app/services/canonical_libs.py`, used by all three.
Three copies of a default drift; #784 had just finished proving that in
sso.pdhc, where the CSV export and import had disagreed for months.

The distinction that carries the risk: **blank means local, an unknown name
still fails.** Blank is an assertion ("this term is ours"); `snomd` is a typo,
and silently resolving a typo to local would attach a wrong terminology claim
to clinical data — invisible, and worse than an error message. Tested both ways.

Nothing seeds the `local` row — it exists in production only because somebody
added it through the lookup-table UI — so `ensure_local_lib()` creates it if
absent, idempotently. Without that, the default would resolve to nothing on a
fresh deploy and fail exactly as before.

Measured first: the DATA already obeyed the rule (loinc 35 concepts / 0 missing
a reference number, snomed 21 / 0, atc 9 / 0, local 34 / 2 missing; both
reference-less concepts already local). So this closed an authoring gap, not a
data defect — worth knowing before writing a migration nobody needed.

### Item 3 — /docs: two real defects, not just staleness

**a. `db_schema_snapshot.md` was advertised and 404'd.** The file exists, at
`planp/db_schema_snapshot.md`. `_resolve_doc_path` searched `planp/docs/`, the
project root and `/project-docs` — never `planp/` itself. The failure was
invisible by construction: the listing uses the same resolver and silently OMITS
anything unresolvable, so a broken entry vanished instead of showing as broken.

**b. The two freshest documents were offered nowhere.** `docs/technical.md`
(edited 2026-10-05, the most recent document in the service) and
`docs/user_manual.md` — the two Rule 25 requires — were not in the catalog,
while /docs listed eleven documents older than 60 days. Added, with
`concept_import.md`. Deliberately NOT added: `sso_technical_manual.md` and
`sso_user_guide.md`, because `routes/main.py` records that a previous second
copy of this catalog drifted by advertising exactly those; sso.pdhc serves its
own docs.

**c. The schema snapshot was wrong, not merely old.** Dated 2026-03-20, header
"Tables: 17", live database 22. Six absent, and not at random: the entire
forms/questionnaire subsystem (`form_definitions`, `form_definition_items`,
`questionnaires`, `questionnaire_items`, `questionnaire_responses`) plus
`alembic_version` — while the dashboard had been counting Forms on its front
page the whole time. Now GENERATED by `scripts/gen_db_schema_snapshot.py` from
the live database, because a hand-maintained schema document drifts by
construction. Refresh it by re-running the script.

Age alone is not staleness, and three entries were deliberately left: 
`top_rules.md` is immutable by Rule 1, and `pdhc_markdown_layout_standard.md`
and `nginx_implement_server19March.md` are standards, not logs.

### Item 4 — /transfer: the instinct is right, the move is blocked

NOT acted on. It is a decision, and it is recorded in the ticket. Evidence:

1. **Already non-functional in production.** `CDR_TRANSFER_TARGETS` is UNSET on
   `pdhc_app`, and `_validate_to` rejects any destination not in that list, so
   preview and execute both 400. The page reports `configured: true` — that
   flag only checks `CDR6_BASE_URL` — with `targets: []`. It looks wired and can
   do nothing.
2. **sim already owns it.** `sim cdr-transfer` exists (`sim/cli.py:225`,
   `cmd_cdr_transfer` 1280). plan's page is a second front door on the same
   cdr_6 engine.
3. **plan holds sim's credential and impersonates it.** It calls cdr_6 with
   `X-Source-Service: sim.pdhc` and `CDR6_SERVICE_KEY` (cdr_6's sim key, live,
   43 chars). cdr_6's audit therefore attributes these transfers to sim.pdhc —
   not to plan, and not to the operator who clicked.

But a literal move is blocked: **sim.pdhc is not deployed** — no container, no
`/usr/local/www` directory, and its web layer runs `app.run()` on
127.0.0.1:9099. Moving the page there removes the operator's web access
entirely.

Recommended: retire the page and the proxy from plan, and drop
`CDR6_SERVICE_KEY` from plan's `.env` so the authoring plane stops holding
sim's identity. A web trigger, if wanted, belongs behind a deployed sim.

### Item 5 — the PlanDefinition GUID inventory

`results/2026-10-07T12-34-34Z_plandef_guid_inventory/`. Derived from
`information_schema` and the live sibling databases, not from memory.

Counts for one PlanDefinition: **3 identifiers for the resource itself** (one
too many — #771), 4 structural, 9 in the concept/terminology chain, 7 in the
form branch, 5 external references held by four sibling services.

Two findings worth acting on separately:

* **Four GUID columns carry no foreign key** —
  `plan_definitions.form_definition_guid`,
  `plandefinition_goals.target_value_guid`,
  `form_definition_items.concept_guid`,
  `form_definitions.produced_form_guid`. Each names a row by GUID with nothing
  enforcing it exists. Deleting a concept leaves a form item pointing at
  nothing, and the failure surfaces later, in a rendered questionnaire.
* **cdr accepts TWO encodings of the concept guid** —
  `urn:pdhc:concept/<guid>` and `…/api/v1/concepts/<guid>`
  (`clinical_read.py:160`, `stats.py:26`). A smaller instance of the #771
  shape: one identifier, two spellings, every reader obliged to accept both.
  Format read from the code; cdr1 holds zero observations with a
  `code_canonical`, so there was nothing to measure.

### Tests

`tests/test_assume_local_786.py` — 13 tests. The 3 that go through the real
entry points (API, CSV import, create form) fail against the untouched tree.
`tests/test_docs_serving.py` — 5 added; 3 fail with the resolver fix reverted,
verified by reverting it and putting it back.

Two mistakes in my own harness, both mine and both caught: I asserted the
importer's report keys as `inserted`/`updated` when the real shape is
`summary.n_accepted` / `rejected`, and a standalone Jinja render kept failing
on missing Flask globals until I used the real test client instead.

### 2026-10-07 — #786 DEPLOYED, and what the compare step caught

Live: `{"database":"connected","service":"plan.pdhc","status":"ok","version":"98bf711"}`.
Backup `miserver:~/backups/predeploy/plan.pdhc/20261007T124946Z/` (12 files).
16 files shipped, including #771's dispatch_service docstring, which had been
committed this morning and never deployed.

**Verified in production, not inferred:**

* `17 entries, 0 unresolvable` — every DOCS_CATALOG entry resolves INSIDE the
  container. This is the defect class the change fixes, so it is asserted in
  prod rather than trusted from the local test.
* `/api/v1/docs` serves 17 documents; `technical.md`, `user_manual.md` and
  `concept_import.md` are present; the two sso documents are correctly absent.
* `db_schema_snapshot.md` live header reads **Generated: 2026-10-07 / Tables: 22**
  (was Date: 2026-03-20 / Tables: 17).
* `progress.md` serves **1277 lines** (the server copy was 853 and from Aug 1).
* The landing page returns 200 with the explainer and all five chain steps.
* `resolve_or_local("")` resolves to prod's existing `local` library
  (`c44ac613`), `resolve_or_local("snomd")` hands `snomd` back unlocalised, and
  `canonical_libs` still has **8 rows with exactly 1 local** — so the on-demand
  create found the existing row instead of adding a duplicate.
* No errors in `pdhc_app` logs since the deploy.

**Two corrections to what I wrote earlier today.**

1. **The `db_schema_snapshot.md` 404 was LOCAL-DEV ONLY.** In production the
   Dockerfile consolidates everything into `/app/docs/` (`COPY planp/docs/`
   plus `COPY planp/db_schema_snapshot.md ./docs/`), so it always resolved
   there — it was simply the stale 2026-03-20 version. The resolver bug was
   real, but it only ever broke the local dev server. I had stated it as if
   /docs were broken in production.
2. **`technical.md` and `user_manual.md` would have 404'd in production** had I
   shipped only the catalog. They are in `planp/docs/` in git but were absent
   from the SERVER's source tree, which is behind. Checking the container's
   filesystem before deploying is what caught it; adding catalog entries for
   files the server does not have would have recreated the exact defect this
   ticket fixes.

**The drift check stopped the first attempt, and its diagnosis was wrong.**
`progress.md` and `changed_files.md` differed from baseline, and the script
reported "edited on the server and never committed". The opposite was true: the
server copies were from **Aug 1** and BEHIND git. The check compares against a
baseline, so "ahead" and "behind" look identical to it.

Rather than force past the guard with `--apply`, the difference was measured:
`changed_files.md` had **zero** server-only lines (git a strict superset), and
`progress.md` had exactly **six**, all of them the superseded "Not deployed —
local build only" paragraph that git replaces with "UPDATE 2026-08-06 (#525):
GA-4 and GA-5 are now DEPLOYED … the framing above is superseded". Nothing
unique was lost.

The script now distinguishes the two cases in its message, and an inspected
difference must be recorded in `ACCEPT_STALE` with what was verified before it
will proceed. A guard that can be silenced by rerunning with a flag is not a
guard; one that requires writing down what you checked is.

Script and its findings kept at `planp/scripts/deploy_786.sh` and
`planp/scripts/deploy_786.ACCEPT_STALE`.

## 2026-10-07 — #786 item 4 EXECUTED: /transfer retired from plan.pdhc

Operator decision ("Retire transfer, deploy"). 341 tests pass (345 − 12
transfer tests + 8 retirement guards).

### Removed

| file | action |
|---|---|
| `planp/app/api/transfer.py` | deleted (the cdr_6 proxy: targets / preview / execute) |
| `planp/app/routes/transfer.py` | deleted (the SSO-gated page route) |
| `planp/app/templates/transfer.html` | deleted |
| `planp/app/__init__.py` | both blueprints unregistered |
| `planp/app/config.py` | `CDR6_BASE_URL`, `CDR6_SERVICE_KEY`, `CDR6_TIMEOUT`, `CDR_TRANSFER_TARGETS` removed |
| `planp/app/templates/base.html` | Transfer nav link removed |
| `planp/.env.example` | the CDR6 block replaced by a tombstone |
| `planp/tests/test_transfer.py` | replaced by `test_transfer_retired.py` |

### Why, in the order that actually mattered

1. **It was already non-functional in production.** `CDR_TRANSFER_TARGETS` was
   unset on `pdhc_app` and `_validate_to` rejected anything not in that list,
   so preview and execute both 400'd. The page reported `configured: true` —
   that flag only checked `CDR6_BASE_URL` — with `targets: []`. It looked wired
   and could do nothing.
2. **plan held sim's credential and impersonated it.** cdr_6 is sim-only (its
   Rule 2), so plan called it as `X-Source-Service: sim.pdhc` with cdr_6's SIM
   service key. The authoring plane held a data-plane credential it had no
   other use for, and cdr_6's audit attributed those transfers to sim.pdhc —
   not to plan, and not to the operator who clicked.
3. `sim cdr-transfer` already does the job, from the service that owns the key.

### What the guard tests are actually for

Deleting code is the easy half. `test_transfer_retired.py` pins that the
settings are **not read back under any name**, including a test that sets all
four in the environment, reloads `config`, and asserts they still do not
appear. An operator with a stale `CDR6_SERVICE_KEY` must be ignored, not
quietly honoured — three identities on this platform lingered or returned
exactly that way: monitor.pdhc (#727), 2gate.pdhc (#732), loader.pdhc (#736).
It also checks the URL map rather than only the blueprint names, since a route
re-registered under another name would still be a live transfer endpoint.

### A mistake I made and caught

Removing the CDR6 block from `.env.example` by walking backwards to the
preceding comment header swallowed **`ROSETTA_SERVICE_KEY=` and the last line
of its comment** — the file then read "NEVER commit a" and stopped mid-sentence.
Restored verbatim from git and re-diffed: the only removals are the ten CDR6
lines, every other change is an added comment. The lesson is the ordinary one
about anchoring a deletion on the block you mean rather than on the nearest
delimiter.

### Not touched

cdr_6's own `SIM_PDHC_SERVICE_KEY` is unchanged — this removes plan's *copy* of
a borrowed credential, it does not rotate sim's key or alter cdr_6. Rotating it
would break sim, which legitimately uses it.

### 2026-10-07 — /transfer retirement DEPLOYED

Live: `{"database":"connected","service":"plan.pdhc","status":"ok"}`.
Backup `miserver:~/backups/predeploy/plan.pdhc/20261007T125833Z/` (10 files,
including the `.env` at chmod 600).

**Verified in production:**

| check | result |
|---|---|
| `GET /transfer` | **404** (was 302 to login) |
| `GET /api/v1/transfer/targets` | **404** (was 401) |
| `POST /api/v1/transfer/execute` | **404** |
| `api/transfer.py`, `routes/transfer.py`, `transfer.html` in the image | all gone |
| `CDR6_*` in the container environment | **0** |
| the four settings in `app.config` | all absent |
| url rules mentioning transfer | **0** |
| Transfer in the nav | absent |

`.env` now holds 0 CDR6 references and carries a dated tombstone saying why.

**cdr_6 and sim are untouched, checked rather than assumed:** `cdr_6_app` up 21
hours, `SIM_PDHC_SERVICE_KEY` still set, cdr_6 `/healthz` ok. This removed
plan's *copy* of a borrowed credential; rotating sim's key would have broken
the service that legitimately uses it.

### The first --apply aborted, and the reason is worth keeping

It died immediately after the backup line, having written nothing. Cause:

```bash
[ -f "$REPO/$f" ] && { mkdir -p ...; cp -p ...; }
```

returns 1 when the file is absent. Under `set -euo pipefail` that makes the
enclosing `while` loop fail and the script exit. The backup list ends with
`planp/tests/test_transfer.py`, which was already gone — so the last iteration
failed, and the run stopped after backing up 9 files and before copying or
deleting anything.

Fail-safe, but silent: it printed "Backing up to …" and simply ended. For a
list that deliberately contains both new and already-removed files, a missing
file is not an error, so it is now an explicit `if`. The lesson is that `&&` as
a statement is a trap under `set -e` — the guard was correct to stop, but it
should not have looked like success.

### One thing to know for the next .env change

`docker-compose up -d --build app` **also recreated `pdhc_db`**, because the
changed `.env` is shared by both services in the compose file. The data is on a
volume and survived — verified by counts, not assumed: concepts 99, plandefs 3,
canonical_libs 8, valuesets 12, values 51, transactions 14, units 70, all
identical to the pre-deploy measurement. Worth expecting next time: editing
`.env` here restarts the database too.

Scripts kept at `planp/scripts/deploy_786_retire.sh` (+ `.ACCEPT_STALE`).

---

## 2026-10-12 — a plausibility range on the FEV1 concept

Operator: "add a range to plan.pdhc for FEV1".

`FEV1` (`6521528c-db59-45c5-a492-003c28f27623`) had `range_low` and
`range_high` NULL. Set to **0.3 – 7.0 L**.

### Why that band

The house convention is a **clinical plausibility band**, not the full
instrument scale — surveyed before choosing:

```
  bp_systolic      70..230 mmHg      bmi               12..60 kg/m²
  bp_diastolic     30..140 mmHg      B-glucos           1..12 mmol/L
  alt / ast         5..500 IU/L      cgm_mean_glucose   2..25 mmol/L
  asthma-feno       0..300 ppb       asthma-eosinophils 0..5 10^9/L
```

So: a non-zero floor where physiology demands one, and a ceiling above the
largest real measurement rather than at the top of the instrument.

For FEV1 in litres, 0.3 is below severe obstruction — anything lower is almost
certainly a measurement error — and 7.0 clears a large healthy adult. Midrange
3.65 L, which is itself a plausible adult FEV1.

### Applied through the guard, not with an UPDATE

The edit route runs `guard_concept()` (#521 GA-5) before writing, so a direct
`UPDATE concepts SET …` would have bypassed that validation. The change was
made in-container through `create_app()` + the same `guard_concept()` call the
form makes, dry-run first:

```
  BEFORE  range_low=None  range_high=None
  guard_concept: PASSED
  AFTER   range_low=0.3   range_high=7.0   (midrange 3.65)
```

`vers_number` and `date_valid` untouched; the `ck_concept_range`
(`range_low <= range_high`) constraint held.

### Consequence downstream, with no sim change

sim's #820 default now derives from it — `normal(mean=3.65, sd=1.117)` clamped
to 0.3–7.0 — so a cohort with no FEV1 override went from

```
  min 79.63   mean 100.11   max 121.40      (litres, before)
  min  0.98   mean   3.69   max   6.49      (after, all inside the range)
```

**The midrange is a sane fallback, not clinical truth.** For an asthma cohort
the plausible FEV1 is 2–3.5 L, so the asthma profile's own override
(2.85 → 2.70) is still the better answer, exactly as `spo2` has range 0–100,
midrange 50, and a plausible value of 97.

---

## 2026-10-12 — CI red: a catalogue entry that only resolves on a Mac

The pytest workflow failed on my FEV1 push:

```
  these are advertised in DOCS_CATALOG but resolve to no file, so they are
  silently dropped from /docs: ['readme.md']
```

### Not a missing file — a case mismatch

The file is **`README.md`**. The catalogue asked for **`readme.md`**. macOS is
case-insensitive, so `os.path.isfile(".../readme.md")` found `README.md` and
every local test passed; CI and the Linux server are case-sensitive, so the
entry resolved to None. And because `_get_docs_list()` omits anything that
does not resolve, the only symptom was a document quietly absent from `/docs`
on exactly the two machines that matter.

I misread my own first two checks as one story: `ls readme.md` succeeded (the
filesystem ignores case) while `git ls-files --error-unmatch readme.md` failed
(git's index does not). Both were right. I nearly committed a file that was
already tracked under a different case.

Fixed by changing the catalogue key to `README.md` — the conventional name and
what GitHub renders — rather than renaming a tracked file on a case-insensitive
filesystem. The description was also wrong ("Deployment plan — step-by-step
setup"); it is a service overview.

Audited the other sixteen entries case-exactly against `git ls-files`: this was
the only one.

### Why it surfaced now

The pytest workflow last ran on `dcad8707` (5 Oct). My push carried **eight**
commits at once, including `217ed2f` — *"#786 follow-up: un-shadow progress.md,
and guard against it recurring"* — which **added this very test**. CI saw it for
the first time on my sha. The guard worked exactly as designed; it simply had
nothing to run against until the commits reached CI.

### The test could not have caught this locally, so it was widened

`test_no_catalog_entry_is_unresolvable` asks the filesystem whether a path
exists, which is the question macOS answers wrongly.
`test_no_catalog_entry_depends_on_a_CASE_INSENSITIVE_filesystem` asks the
**directory** what it actually holds and compares character for character, so
it is red on a Mac too. Verified: restoring the lowercase key turns it red
locally.

346 tests pass.

---

## 2026-10-13 — the session key is required, not defaulted

`SECRET_KEY = os.environ.get('FLASK_SECRET_KEY', 'change-me')`.

A deploy that lost the variable would **start**, pass its health check, and
sign session cookies with a string committed to this repository — which is
PUBLIC, so the value is known to anyone. Nothing would look wrong. That is the
argument for failing: a missing secret is a deployment fault, and a deployment
fault should stop the deployment rather than quietly degrade into a weaker one.

`_require_secret_key()` now:

- returns the key when it is set and is not the placeholder
- **raises** when it is missing *or* is the placeholder and `AUTH_DISABLED` is
  false (production, where sessions carry something worth signing)
- in local dev returns a **random per-process** value rather than a shared
  constant, so no guessable key exists in any environment. Dev sessions do not
  survive a restart; that is the price.

The error names the fix, including that a plain `restart` will not pick up a
new value because this service uses `env_file:`.

CI (`FLASK_SECRET_KEY: 'ci-secret'`) and the test suite
(`'test-flask-secret'`) both supply their own and set `AUTH_DISABLED=false`, so
they exercise the strict path and were unaffected.

### Two mistakes of mine, both caught by running things

**My test file poisoned 285 other tests.** It imported `app.config` at module
level, so pytest imported it during COLLECTION — before conftest's
session-scoped `app` fixture sets `DATABASE_URL` to a temp sqlite file. `Config`
evaluates its attributes at import, so the postgres default
(`…localhost:9031…`) was frozen in and everything afterwards failed with
"connection refused". 346 passed without the file, 72 with it. Fixed by
importing inside each test; the reason is written at the top of the file.

**The first version of the tests could not fail.** They called
`_require_secret_key()` directly, so reverting `Config.SECRET_KEY` to the old
fallback left 11 of 11 green — the exact bug, undetected. Added a call-site
assertion and a **subprocess** test that imports `app.config` with a
production-shaped environment and asserts a non-zero exit. Both go red when the
fallback returns.

### Deployed

Only `app` was recreated, not the whole compose project: yesterday's
`--force-recreate` recreated `pdhc_db` too, which was safe only because the
volume is named. Verified live:

```
  /api/health                            200
  in-image config.py                     85063f6e3054 (matches local)
  prod-shaped process with no key        refused to import
```

359 tests pass.

## #841 — Concept.status is retired, not promoted (2026-10-20)

Operator decision: **status is not meant to gate adoption** — the ticket's
answer (2). So the field is retired.

The consequence is sharper than "delete a column". #839 had made the FHIR
surface *derive* `CodeSystem.status` / `ValueSet.status` / `ConceptMap.status`
from `Concept.status`. If the column was never an adoption gate, that
derivation took a vestigial field and made it load-bearing for a required FHIR
element — and since nothing could move a Concept out of `draft` (no route, CLI
or template; the importer hardcodes it; all 99 rows held the column default),
every resource advertised `draft` permanently. That is worse than the
hardcoded `'active'` it replaced, because a permanent value looks like
information.

So the constant is back, with a reason attached:
`fhir_helpers.RESOURCE_PUBLICATION_STATUS = 'active'`. These resources ARE in
use — plan's Concepts validate every CDR write through the canonicaliser's
plan-Concept tier, and ten of them sit behind ~41,000 observations on
cdr1/cdr2/cdr3. Status is a property of the resource, not a fold over content.

Retired from every surface: the per-concept `status` CodeSystem property (it
advertised an editorial lifecycle that does not exist), the POST constructor,
the PUT `direct_fields` tuple, and `to_dict()`.

**The column is kept.** It holds one distinct value, so dropping it loses no
information, and keeping it avoids an irreversible migration on the platform's
semantic authority. Migration `b2c3d4e5f6a7` drops only #839's CHECK
constraint — a constraint on a field nothing reads or writes guards nothing —
and is reversible both ways.

Found while doing it: nothing outside plan reads a plan Concept's status. The
four cross-service greps that looked like hits (rosetta realisability and
template_synthesiser, gateway contract_scope and report_ingestion) are each
service's own unrelated status. So this change has no cross-service surface.

Also worth recording: **#839 is live in production while the server's git
checkout is four commits behind it.** `derive_publication_status` is in the
running container at `/app/app/api/` and `alembic_version` is `a1b2c3d4e5f6`,
yet `/usr/local/www/plan.pdhc` is at `98bf711`. Container ahead of the release
dir again. So production currently serves `draft` on 1 CodeSystem, 12
ValueSets and 1 ConceptMap, and will keep doing so until this is deployed.

399 tests green.

**DEPLOYED 2026-10-20** (#852). All three terminology resource types now report
`active` where they had reported `draft`; the CodeSystem advertises 2 properties
instead of 3 and none of its 99 concepts emits a `status` property; alembic
moved `a1b2c3d4e5f6` → `b2c3d4e5f6a7` on container start (the entrypoint runs
`flask db upgrade`), one head, `ck_concepts_status` gone, concept row count
unchanged at 99. plan smoke 10/10, cdr1 smoke 18/18, 41 containers, 0
unhealthy. Backup: `backups/predeploy/plan.pdhc/20261020T105142Z` — it holds the
six pre-change modules, the dropped constraint's DDL and the prior alembic
revision, so the rollback does not depend on this repo.

Deploy method worth reusing: the six modules were verified byte-identical
across local `04c62b2^`, the server source dir and the running container
BEFORE copying, which is what established there were no server-only edits to
preserve. The payload was then hash-checked against the commit on the server,
so a truncated transfer could not be deployed. `git pull` was deliberately not
used — the checkout at `/usr/local/www/plan.pdhc` is at `98bf711` and is not
what runs.

## #872 — adoption granularity is advertised, and ICD-10 is decided (2026-11-01)

The operator decision #872 asked for, in two halves.

**The rule is now readable.** The semantics were already right and the message
already honest (#857), but measured 2026-11-01 **no caller anywhere read the
`whole_system` boolean**. It is now stated on both capability surfaces — the
FHIR CapabilityStatement at `/api/v1/metadata`, which cdr.pdhc parses, and the
human-readable index — with the rule, its reason (~85 000 codes picked at the
point of care) and what a caller should do about it. Three tests, one per
claim.

**`icd10` joins `icd11-mms` as a whole-system answer space.** Migration
c3d4e5f6a7b8 deferred it because "icd10 is also used for non-diagnosis
purposes in existing plans". Measured against production 2026-11-01: **icd10
holds 0 concepts and 0 values_catalog rows.** The blast radius is empty.
Flipped rather than split into a diagnosis-only library, because a second lib
would give the same ICD-10 code two canonical URIs and cdr deduplicates on
`code_canonical`.

Not solved, and recorded as such: the flag is per-library, so it accepts any
ICD-10 code for any purpose, and the scoped path cannot fix that —
`scoped_validate_code` walks enumerated `values_catalog` rows, so a ValueSet
can say "one of these twelve" but never "any code of this classification".
Per-release acceptance is untouched (icd11.pdhc open item 19b).

Tests: **421/421.** Two existing tests were rewritten rather than deleted —
one pinned the old ICD-10 decision, the other used `icd10` as its example of a
per-code library, which was always slightly wrong since ICD-10-SE is a
classification. Controls proven by disabling the whole-system branch: 6 red.

Migration `d4e5f6a7b8c9` applied, reverted and re-applied against local
Postgres: icd10 f → t → f → t, `loinc` untouched throughout. It prints its own
premise when it runs rather than trusting the measurement in its docstring.
**Not deployed to production.**

Full account in `changed_files.md`, 2026-11-01.

## #912 — a service key granted admin, because the role was never compared

**438 passing**, from 420. Four controls, each failing on its own assertion.

### The defect

`requires_role` checked the service-key path first and returned on a valid
key, before `min_role` was read. So `@requires_role('admin')` and
`@requires_role('read_only')` were the same decorator for a key holder, and
the decorator's docstring promised `admin → is_su_admin` — a gate that existed
only on the SSO branch. The #804 shape, in an authorisation decorator, which
is the worst place for it: the docstring is what a reader consults to decide
whether a route is protected.

**It had been noticed and mis-framed.** `test_loader_identity_retired.py`'s
docstring says "plan.pdhc checks the service-key path FIRST in requires_role,
so a valid key skipped the SSO gate entirely" — true, and the conclusion drawn
was that loader.pdhc's key was dangerous rather than that the comparison was
missing for everyone.

### The fix

The key path resolves a ROLE and the role is compared on the same scale the
SSO branch uses. `KNOWN_SERVICES` now names the role it grants, so adding a
service is a visible decision about privilege rather than a line nobody
reviewed. Nothing is granted `admin`, asserted.

The refusal names both roles — `granted_role` and `required_role` — so a
sibling's log says what it had and what it needed, instead of sending someone
to re-check a key that was never wrong.

Also: `hmac.compare_digest` replaces `key != expected`. sso's own
`/api/auth/me/service` says why in a comment, and the same argument applies to
an endpoint that gates every service's access here.

### Why this was urgent rather than merely true

`alert.pdhc` step 2.b-ii needs alert in this exact dict. Adding it would have
made the role-blindness reachable with a key that needs only `read_write`,
and the one admin route is `concepts.import_concepts` — bulk import into the
terminology store that cdr, gateway and ips all resolve codes against.

One entry and an unset key meant nobody could reach it today; the same shape
as #874, and the same reason to fix it before the first caller.

### The fourth occurrence of one instrument error

A source guard asserting `'key != expected' not in src` failed, because the
function's own comment explains the fix by quoting the expression it replaced.
That is the FOURTH time in this session — #885 once, #904 twice, now here —
that I have written a guard which matches the comment explaining the guard.
It now parses with `ast` and looks for a NotEq Compare between the two names,
because `ast.unparse` drops comments entirely. Recorded in platform CLAUDE.md,
since four is a pattern rather than an accident.

## #913 — the terminology surface is read-public BY DESIGN, and I filed it wrong

**447 passing**, from 438. Proxy checked, with authorisation.

### What the proxy says

`plan.pdhc.se.conf` is a bare `location / { proxy_pass http://127.0.0.1:9030; }`
— no `auth_basic`, no `auth_request`, no `deny`, no `allow`, no per-location
anything. And probed for the STATUS CODE only, never the body:

    GET https://plan.pdhc.se/api/v1/ValueSet   ->  200   unauthenticated

So the reachability half of #913 is confirmed. It is not a defence-in-depth
gap; the endpoint answers a stranger.

### But my framing was wrong, and the measurement is better than the ticket

I filed #913 as "ten routes somebody forgot to gate". Measured properly it is a
deliberate, consistent pattern:

| module | reads | writes |
|---|---|---|
| `fhir_valueset.py` | 6 route functions (10 URL patterns), ungated | **0** |
| `lookup_tables.py` | 7 ungated, GET-only | **12**, all `read_write` |

**Zero ungated writes anywhere.** Thirteen open reads, twelve gated writes, no
exceptions — and FHIR terminology servers commonly publish `$expand` and
`$validate-code` as reference data. That is a design.

My two "control" probes returned 200 and looked like the control failing. They
were GETs on paths whose WRITE method is the gated one: I had probed the wrong
method. Reporting that as a failed control would have been wrong twice over.

### The numbers in my ticket were wrong twice

"Ten routes" is **six route functions with ten URL patterns** — four declare
both `$expand` and its `%24`-encoded spelling, and my grep counted decorators.
And "9 gated / 5 ungated" in `lookup_tables.py` is **12 and 7**; there is a
`list_items`/`read_item` pair I had not seen.

Every count I asserted from a grep this session was off by something, and only
measuring with `ast` fixed it. The finding is unchanged and slightly stronger.

### What the ticket is actually about

Not the gating. **alert.pdhc's step 2.b-ii would register the Socialstyrelsen
urval — 19 ValueSets, 219 memberships, copyright-protected — into a surface
that is public on purpose.** That is a licensing decision for the operator, and
nothing here settles it.

### What was built instead of a guess

`tests/test_terminology_read_write_invariant_913.py` states the convention and
enforces it, because it was enacted in 24 decorators and written down nowhere —
which is precisely how I came to read it as a gap, and how the next person
adding a route will guess.

The valuable direction is the write one: a NEW write route added without a role
gate is a silent privilege change, and nothing else in the suite would notice.
Controlled: appending an ungated `POST` fires the invariant.

It also pins `$validate-code` as reachable WITHOUT a role, with the reason —
alert's candidate gate asks it per candidate, so gating it would fail every
candidate closed as `vocabulary_miss`. Correct behaviour for an unaskable
vocabulary, and a silent stop to the whole module.

## #913 option three, built (2026-11-03)

**461 passing**, from 447. Three controls, each failing on its own assertion.

### The policy, in three tiers

| tier | routes | rule |
|---|---|---|
| **writes** | 12 in `lookup_tables.py` | `read_write` (unchanged) |
| **enumerating reads** | 6 — `search_valuesets`, `expand_valueset_by_id`, `expand_valueset_by_parameters`, `list_values`, `list_valuesets`, `list_valueset_values` | **`read_only`, new** |
| **public by design** | both `$validate-code` forms, `read_valueset`, `read_value`, and the CRUD factory's `list_items`/`read_item` | ungated, each with its reason in the test |

The asymmetry is the argument: `$validate-code` answers a question about a code
the caller already holds; `$expand` and the list routes hand over the material.

### Two measurements decided the scope

- **The native surface was broader than the FHIR one.** `list_values()` returns
  EVERY code in the store, not just one selection. Gating only
  `fhir_valueset.py` would have been half a fix, and I nearly shipped that.
- **The CRUD factory serves `canonical-libs`, `units`, `response-types` and
  three more — and cdr.pdhc calls `/api/v1/lookup/canonical-libs` on its
  whole-system write gate.** Gating `list_items` would have broken it.
  Control 3 does exactly that and fires.

### 19 tests had to start authenticating, and that is the finding's shadow

`test_fhir_valueset.py` called these routes ANONYMOUSLY in 19 tests, and
`test_fhir_publication_status.py` in two more. That is how the public-read
design was asserted: implicitly, by tests that would have failed if it changed.
They now establish a session through one autouse fixture whose docstring is the
explanation.

### What option three does NOT cover, recorded rather than rediscovered

`GET /api/v1/CodeSystem` and `/CodeSystem/<id>` call `_build_codesystem()`,
whose `include_concepts` defaults to **True** — so both hand over plan's entire
local Concept catalogue, ungated. That is a second enumerating surface, and it
is NOT what #913 decided: the restricted material is the Socialstyrelsen urval
(which codes are flagged, living in the ValueSets), while a CodeSystem listing
reveals PDHC's own concepts.

Extending the gate there would have been scope creep on a decision about
ValueSets, and `$lookup` sits on cdr's hot path the way `$validate-code` does.
A test records the fact and will fire if either the gating or the
`include_concepts` default changes.

### Handover — this unblocks 2.b-ii

Steps 1 and 2 are DONE (2026-11-03T07:12Z). Steps 3 and 4 are the operator's.

1. ~~deploy plan (code only; no migration)~~ — **done**, see below
2. ~~add `'alert.pdhc': ('ALERT_PDHC_SERVICE_KEY', 'read_write')` to
   `KNOWN_SERVICES`~~ — **done** (`db6b9e7`). `read_write` covers the
   enumerating reads too, since level 2 ≥ level 1, so alert needs ONE grant
3. mint `ALERT_PDHC_SERVICE_KEY` in plan's `.env` (operator) — **open**
4. run alert's `python -m app.selection.register <xlsx> --dry-run`, then
   `--commit` with `ALERT_ALLOW_PLAN_WRITE=1` — **open**, blocked on 3

## 2026-11-03 — #912 + #913 + alert's grant DEPLOYED

One rebuild carried all three, deliberately: the role comparison (#912), the
read_only gate on the enumerating terminology routes (#913), and alert's
`KNOWN_SERVICES` entry. Gating a route and widening the allowlist in separate
restarts would have left a window where alert's key existed but could not read.

Deployed to `/usr/local/www/plan.pdhc/planp` (plain directory, no git,
`.env` mode 600) with `docker-compose up -d --build app` — **`docker compose`
v2 is absent on miserver**, only `docker-compose` 5.1.4 exists.

| | before | after |
|---|---|---|
| container | `c6e288e687ea` | `e2b6841968a3` |
| image | `31c64d407af7` | `6625c142138f` |
| `/api/health` | 200 | 200, `database: connected` |
| tracebacks since restart | — | **0** |
| port mapping | — | `127.0.0.1:9030->9030` (§3 correct) |

Rollback artifact: `~/backups/predeploy/plan.pdhc/planp_2026-11-03T07-11-03Z.tgz`
(24.7 MB, 4640 entries, all three changed files present, dir `drwx------`).

**Diff before the copy: 60 files each side, no orphans, no new files, 6
differing.** Five matched git history. `capability.py` first flagged
SERVER-ONLY, and that was MY error, not a server-side edit: reconstruction
proved the deployed file is exactly local HEAD minus the README.md case fix.
The wrong assumption was that every deployed state equals some commit. Only
the three files this deploy is about were copied; their server hashes match
local exactly (`8140ce0524d40b3c`, `99bc927c3dfa7ad3`, `1c1e232997c14da2`).

**Verified inside the container, not merely on disk**: `alert.pdhc` in
`KNOWN_SERVICES` (2 hits), `ROLE_LEVELS` (1), `compare_digest` (1), three
`read_only` gates in `fhir_valueset.py` and three in `lookup_tables.py`.

Live behaviour, status codes only (the bodies are the copyright-restricted
material, so they were never read):

| route | before | after | meaning |
|---|---|---|---|
| `GET /api/v1/ValueSet` | 200 | **401** | enumerating read now gated |
| `GET /api/v1/lookup/values` | 200 | **401** | likewise |
| `GET /api/v1/lookup/valuesets` | 200 | **401** | likewise |
| `$validate-code` | 400 | **400** | NOT 401 — still public, per #913 |
| `GET /api/v1/CodeSystem` | 200 | 200 | the recorded gap, see above |

`400` on `$validate-code` is "you sent no parameters", not "you may not" —
which is the right answer to an anonymous caller, and is what keeps cdr1's
write gate and alert's per-candidate vocabulary check working.


## 2026-11-03 — the allowlist entry had no wire to `config`

Found while preparing step 3, before telling the operator to do it. The
instruction would not have worked.

`api/auth.py:98` resolves the expected key through `current_app.config`, and
`config.py` maps each variable **by hand** — there is no generic
`*_SERVICE_KEY` sweep. `ALERT_PDHC_SERVICE_KEY` was in `KNOWN_SERVICES` and
nowhere in `config.py`, so it would have resolved to `''`, hit
`if not expected: return False`, and refused alert forever while plan's `.env`
looked correct. The allowlist entry and the config mapping are two halves of
ONE wire and nothing tied them together.

Proven with a control before fixing:

| variable | reached `app.config` |
|---|---|
| control `SIM_PDHC_SERVICE_KEY` | **yes** |
| `ALERT_PDHC_SERVICE_KEY` | **no** |

The #912 suite could not have caught it: it supplies the key by assigning
`app.config[...]` directly, which tests the comparison and never the wire —
`feedback_test_the_dish_not_the_ingredient` exactly.

`tests/test_service_key_config_wire.py` now asserts the property for **every**
`KNOWN_SERVICES` entry, so the next service added cannot repeat it. It asserts
PRESENCE, not a value, deliberately: `Config` is a class body, so
`os.environ.get(...)` runs once at import, and a test that sets the variable
afterwards and rebuilds the app proves nothing. Presence survives import order
— a mapped variable is a config key (possibly empty), an unmapped one is
absent. The control run (fix commented out) failed on that assertion naming
`('alert.pdhc', 'ALERT_PDHC_SERVICE_KEY')`, while the premise and the sim
control stayed green.

Deployed the same day as a single-file scp + rebuild: image
`6625c142138f` → `4cf5c7341d59`, the line verified INSIDE the container,
`/api/health` 200, `GET /ValueSet` still 401, `$validate-code` still 400,
0 tracebacks. Per-file rollback at
`~/backups/predeploy/plan.pdhc/config.py.2026-11-03T07-30Z.bak`
(hash `50f0700b173425ec`, which was byte-identical to local HEAD).

468 tests pass (was 465).
## #925 — DEPLOYED 2026-11-04. The read posture is a decision now.

**The ticket's own question was answered by the code.** It asked whether these
reads should be open, and offered a real case for yes. But `/values` is the one
lookup route written by hand rather than through `_crud_routes`, and its GET
carries `@requires_role('read_only')`. Same authors, same module, a read route,
a gate. So the open reads were an **omission in the factory**, not a posture —
and `/api/v1/ValueSet` being gated while `CodeSystem` and `ConceptMap` are not
makes three postures across one set of blueprints.

**The fix is the required parameter, not the two gates.** `public_read` is
keyword-only with no default, so a lookup table cannot be registered without a
decision, and the decision is visible at the registration line instead of being
the absence of a decorator forty lines away.

**Only 2 of 6 could be gated, and that measurement is #931.** plan has no usable
machine-auth door, so cdr.pdhc, request.pdhc and analyse.pdhc read it
unauthenticated *by necessity*. The four that stay open each name the consumer
that forces them.

### Verified by behaviour after the deploy, unauthenticated

| | |
|---|---|
| `lookup/concept-types`, `lookup/intended-uses` | **401** — gated |
| `lookup/canonical-libs`, `response-types`, `units`, `plandef-types` | **200** — open by decision |
| `loader.pdhc` in any open body | **0** (was 4) |
| unauthenticated `PUT` | **401** — the control that makes the rows above evidence |
| `/api/health` | 200 |

### And the dependent consumers, through their OWN configuration

Not assumed — the four open reads exist for these two, so they were measured:

- **cdr1's #874 gate**: `flagged_systems()` resolves `['icd10', 'icd11-mms']`
  from plan, `icd10 followed from plan: True`, floor intact. The chain
  plan → cdr still works after plan's rebuild.
- **request.pdhc**, over `https://plan.pdhc.se` (its real path, through the
  reverse proxy): `response-types` 200 / 7 rows, `units` 200 / 70 rows, and
  `carries author=False` — so the projection change reached it end to end.

Sibling smoke 10/10. 559 tests (was 527). Pre-deploy state was clean: 48 of 48
`app/*.py` byte-identical host-to-container, all 16 requirements pinned (#785).

### Two things worth keeping from how this was done

**The survey saved three breakages, and corrected me once.** My first plan gated
six paths. A per-repo survey found real callers on `/api/v1/concepts`,
`CodeSystem/$lookup` and `ConceptMap/$translate`, and `plandef-types` looked safe
until I read `_headers()` — which is
`{'Accept': ...} | outbound_session_headers()`. It **looks** like a credential
and is not. Six became two.

**A mutation caught a flaw in my own tests.** Removing the `author` strip first
failed only **1** of the eight tests meant to catch it: the test database holds
none of production's rows, so "`loader.pdhc` is absent" was true before the fix
and after — a vacuous assertion. The tests now seed the value they look for, and
the same mutation fails **9**. A control that cannot fail is not a control, and
nothing but mutating the guarded code would have surfaced it.

## #923 — DEPLOYED AND DATA CHANGED 2026-11-04. Both halves done.

The guard went first and the data second, deliberately: the guard affects
WRITES only, so deploying it changed nothing a consumer sees, and it then
policed the data change itself.

### The ticket undercounted the exposure, measured in-process

It said "122 SNOMED memberships and 8 ATC are live today". The real figure is
**176 of 265 — 66%** — because `local` (43) and `loinc` (3) were emitted under
non-identifier systems too. And the `$validate-code` sweep it cites as 219 has
grown to **265**.

| memberships | system emitted BEFORE | AFTER |
|---|---|---|
| 122 | `browser.ihtsdotools.org/?perspective=…` | `http://snomed.info/sct` |
| 43 | `https://plan.pdhc.se` (plan's bare base) | `https://plan.pdhc.se/fhir/CodeSystem/plan-pdhc-local` |
| 8 | `https://www.whocc.no/atc_ddd_index/` | `http://www.whocc.no/atc` |
| 3 | `https://LOINC.org` | `http://loinc.org` |
| 89 | `termbank.pdhc.se/CodeSystem/icd10` | unchanged |

`$validate-code`: **265/265 before and 265/265 after**. All nine libraries now
match the convention and not one url carries a query string or a fragment.

### The sweep the ticket said to run, and the limit that made it possible

`/api/v1/ValueSet` answers **401** unauthenticated, so an anonymous probe cannot
do it. Run INSIDE the container it needs no HTTP at all: the script calls
`scoped_validate_code` and `_build_expansion` directly — the same functions the
route calls. That is how 265/265 was measured on both sides.

The script also read its new values from the DEPLOYED `expected_lib_url` rather
than carrying its own copy, so it could not disagree with the guard that will
police every future edit. One transaction, with three abort conditions: a value
the guard itself refuses, a row count other than 5, or a sweep that moved.

### The cross-service consequence, measured rather than reasoned about

snomed's url is now `http://snomed.info/sct` — the exact string cdr's #874 tests
use as an example of a system that is NOT flagged. If plan had ever flagged
snomed as a whole-system answer space, every SNOMED write to cdr1 would have
started being refused. Verified in cdr1's own container:

- `flagged_systems()` resolves `['icd10', 'icd11-mms']`; SNOMED's uri is **not**
  in it
- sim, gateway and analyse are all still permitted a SNOMED coding
- and #874 still bites where it should: gateway REFUSED icd10, sim permitted

Sibling smokes: plan 10/10, cdr1 18/18 "Created nothing". 603 tests pass.

### What `kva` cost, and why it was still worth doing

Zero concepts bind to it, so it never appeared in an expansion and no consumer
could have been affected. It was changed anyway because its old value was a
third-party browser tool — the same defect class as snomed's, and the one a
query-string check cannot see.

## #931 — plan's machine-auth door (2026-11-16)
Stage 1 of 3. plan now admits eight READ consumers by service key (`read_only`,
one identity per running instance; cdr1/2/3 separately). Reads stay OPEN: the
new `plan.read_shadow` WARNING log records every API read that arrives with no
credential or an invalid key, so the reads can be gated on evidence, not a guess
(#902 pattern). Also fixed: the rate-limit bypass and per-service bucket trusted
a header that merely NAMED a known service; both now require a verified key.
Stage 2: each consumer sends X-Source-Service + X-Service-Key (PLAN_SERVICE_KEY).
Stage 3 (new ticket): flip public_read once the shadow log is quiet.
pytest: 650 passed.
sim.pdhc narrowed to read_only (sim only GETs plan; the write grant was sized for the retired loader). pytest: 651 passed.

## #987 — bp_diastolic 80-120 corrected to 60-90 (2026-11-16)
Operator (responsible clinician) decided: diastolic 60-90 mmHg; systolic 100-160
and B-glucos 3-10 reviewed and kept. New CLI `flask plandef-set-range` changes
the authoritative transactions row, the action JSON copy and fhir_data together,
bumps the minor version and records reviewer + last_review_date; refuses an
activity shared with another plan. pytest: 659 passed.

## #942 (2026-11-16): the canonical URI format is owned by termbank.pdhc (app/canonical_uri.py + conformance/canonical_uri_cases.json); the concept URN by plan.pdhc (planp/app/concept_urn.py + conformance/concept_urn_cases.json). Consumers keep byte-identical corpus copies in their tests; tools/check_canonical_uri_conformance.py in the workspace fails on drift or on a literal that breaks the grammar.

## #984 §1 — diagnosis-review PlanDefinition step (2026-11-17)
Contract: `~/T7_sidewinder/plans/984_diagnosis_review_contract.md` §1 (shapes
unchanged). New action kind `is_diagnosis_review` next to form actions:
`code_scope` (1..n ICD-11 MMS stem-code prefixes) is validated on all four save
paths (web create/edit, API POST/PUT) before anything is mutated and refused by
name (flash / HTTP 422 `diagnosis_review_invalid`, not admin-overridable). A
review step may not be a form, may not carry transactions, and may not name a
non-Practitioner performer; a `code_scope` on any other action is refused rather
than ignored. FHIR export exactly as the contract (type `update`, icd11
ActivityDefinition canonical, participant practitioner, one
`diagnosis-code-scope` extension per prefix, timingTiming from the same helper
as forms). Builder: "Diagnosgenomgång (ICD-11)" step with a Kodområde input and
an in-browser check whose regex is pinned to the Python one.

Interpretation: the contract's regex admits a leading `X`, its prose excludes
extension codes `X…`, so `X`-prefixes are refused explicitly in addition to
the regex.

Tests (`planp/tests/test_diagnosis_review_984.py`, 51): grammar good/bad
(incl. `&`, `/`, `X…`, wildcards, lower case, spaces, I/O, empty list, missing,
non-list, non-string), form/performer/transaction/flag/stray-scope refusals,
FHIR shape (exact dict), timing parity with forms (count, duration, once),
form export unchanged by the refactor, builder offers the step, editor save →
reload → re-save keeps the step, editor refuses bad/empty scope and changes
nothing, API create/read/update round-trip, API 422, reload keeps the step
even when the action carries its Activity id.

Mutation controls (each restored, sha256 verified identical afterwards):
- accept empty scope → 2 tests fail;
- drop the extension → 3 tests fail;
- enrich review actions from Activity on builder load → first survived (no
  test stored an `id`); added the id round-trip test, now 1 fails.

pytest: 699 → 750 passed. Results: `results/2026-11-17T12-28-10Z_results/`.
Not committed, not deployed.

## 2026-11-19 — single-goal inference limited to the goal's unit
- MMD_plan (one goal, cgm_mean_glucose mmol/L) had that goal stamped on every activity and transaction, so gateway stored sleep, blood pressure, anxiety and stress as glucose. Now a transaction gets the single goal only if it IS the goal concept or its concept unit equals the goal concept's unit (fallback: goal target_unit_name); an activity carries the goal only if one of its transactions does. Twin guard in request.pdhc context_service, which also covers already-frozen orders.
- Test +1 (fails against the old code). Suite 768 passed.
- DEPLOYED 2026-11-19 (overlay; rollback tag `:pre_goalunit`, files `*.pre_goalunit.<ts>`). Baseline ok, health 200, hashes ok. New MMD values after the deploy arrived correctly labelled.
- 2026-11-19 (operator: "LOINC sömn"): concept sleep-duration (9bbc1c9e) bound to LOINC 93832-4 (was local, no code); via guard_concept, vers_number 1 -> 2. Dump of concepts first (pre_sleep_loinc_*.pgdump).
- 2026-11-19 (operator): concept scales widened/added — sleep-duration 0-10 -> 0-24 h (vers 3), anxiety none -> 0-10 (vers 2); via guard_concept, dump of concepts first (pre_scales_*.pgdump). These are what gateway OUT_OF_SCALE checks against.


## #1011 DEPLOYED 2026-11-24
Overlay deploys with auto-rollback, consumer smokes green before and after each step:
1. plan identity (88a910b) 07:07Z; 2. operator ran pk1 (key fingerprint a66bca9c18b0; keyed 200 / bare 401 / wrong 403 from inside provider1); 3. provider plan_client (2c36fa0), smoke 12/12; 4. plan groups 1+4+5 07:14Z; 5. contract api+web (b4c4de2: editor pickers via contract backend with its key; first run rolled back on a busybox sha256sum flag, rerun clean), contract 6/6 edges; 6. plan groups 2+3 07:50Z; 7. group 6 (read_shadow public set). Also deployed app/concept_urn.py (#942), absent in prod. pdhc_app now equals git d6def06 file for file.
Loopback probes after: lookup, forms, CodeSystem, ConceptMap, concepts, plandefinitions, PlanDefinition bare 401; health, metadata, endpoints, docs 200. Shadow copies: miserver ~/backups/plan_read_shadow/.
