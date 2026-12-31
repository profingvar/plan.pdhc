# plan.pdhc — User Manual

*Audience: clinical and terminology authors who use the tool. No coding
knowledge assumed.*

---

## 1. What plan.pdhc is

**plan.pdhc is the authoring service for the PDHC platform.** It is where you
*design* the clinical building blocks that every other service later uses to
collect, store, and act on patient data. Nothing here treats a patient — it is
a design workbench. Think of it as the "master library" of the platform:

- **Concepts** — the individual things you can measure or record (e.g. *Systolic
  blood pressure*, *Pain level*, *Diagnosis*). A concept says what data type is
  expected, what unit it uses, what answer options it allows, and which standard
  terminology code (LOINC, SNOMED, ICD-10, KVÅ …) it maps to.
- **PlanDefinitions** — a structured clinical plan built from concepts. A plan
  bundles together **goals** (targets/thresholds to reach), **activities**
  (things to do, e.g. "Measure BP"), and **transactions** (the specific data
  points each activity should collect).
- **Questionnaires / Forms** — authored forms built on top of concepts, produced
  and published as FHIR Questionnaires for data capture.
- **ValueSets and Values** — the reusable answer sets that coded concepts point
  at (e.g. a *Severity* value set of Mild / Moderate / Severe).

**The landing page states this model, rather than listing links.** Since #786
the first thing the service tells you is what a concept, a plan, a form and a
value set *are* and how they relate — because the four nouns above are the
whole service, and a newcomer who has not been told them cannot use any screen
here. If you are reading this manual to learn the model, the landing page now
says the same thing in shorter form.

**`/transfer` is gone** (#786, retired 2026-10-07). It was a page that proxied
data to cdr_6. Moving data is not authoring, and plan is a design workbench —
the route sat outside the service's purpose and duplicated machinery that
belongs to sim.pdhc and the CDRs. Its configuration (`CDR6_*`,
`CDR_TRANSFER_TARGETS`) was removed with it. If you used that page, the
equivalent now lives with the transfer tooling rather than here.

Everything you author is versioned and identified by a stable GUID, so
downstream services always reference exactly the concept you built.

Why it matters: a PlanDefinition's thresholds flow onward to `request.pdhc`,
which applies them and raises data-driven alerts. **A wrong unit or a wrong
threshold authored here is a patient-safety issue, not a cosmetic one.** The
tool is deliberately built with guardrails (see §6) for that reason.

---

## 2. The core idea: the unit lives on the concept

This is the single most important modelling rule to understand as an author.

**A concept carries its own canonical unit.** When you say "Systolic blood
pressure is measured in mmHg", you set that unit *once*, on the concept. Every
goal, threshold, activity, and transaction that refers to that concept inherits
the unit from the concept — you do not (and should not) re-type the unit on each
plan.

The plan-building forms deliberately do **not** offer a per-transaction unit
picker. If a stray unit *does* end up on a transaction or a goal target that
disagrees with the concept's own unit, the validator flags it
(`W-UNIT-CONTRADICTS`) so it can be corrected. Set the unit on the concept and
let everything else resolve to it — that keeps a plan automatically in sync when
terminology is later updated.

The same "resolve from the concept" principle applies to code system, concept
type, response type, and bound value set: one concept GUID resolves the whole
tree, so none of it has to be duplicated into the plan.

---

## 3. What you author, step by step

A typical authoring flow:

1. **Create or reuse a Concept.** Give it a name and display text, pick its
   **response type** (numeric quantity, single/multiple choice, free text …),
   set its **unit** if it is a quantity, and bind it to a terminology code
   (`canonical_lib` + `canonical_refnumber`, e.g. LOINC `8480-6`). For coded
   concepts, attach a **ValueSet** of allowed answers.
2. **Build a ValueSet** (if needed) from reusable **Values**, ordered with a
   sort order, and bind it to the concept.
3. **Create a PlanDefinition.** Add:
   - **Goals** — what the plan aims for, optionally with a numeric target,
     operator, range, or a categorical target value.
   - **Activities** — the actions in the plan, each with optional timing
     (frequency/period/duration).
   - **Transactions** — the concrete data points an activity collects, each
     pointing at a concept.
   - **Diagnosgenomgång (ICD-11)** — a step for the clinician (never the
     patient) to review the patient's diagnoses in icd11.pdhc. Enter the
     **Kodområde** as comma-separated ICD-11 stem-code prefixes, e.g.
     `5A1, 5A2`; the session may change diagnoses only inside that area.
     Clusters (`&`, `/`), extension codes (`X…`), wildcards and lower case
     are refused by name, and a step without a code area cannot be saved.
     Timing works as for forms (e.g. once a year: repeat, 1 per 1 år).
4. **Author a Form / Questionnaire** over your concepts when you need a capture
   form, then **publish** it (published questionnaires become immutable).
5. **Save.** On save the platform runs the deterministic validators; if
   fail-closed enforcement is on, saves with blocking errors are rejected with a
   clear list of what to fix (see §6).

Concepts have a `status` (`draft` by default), so you can work up a draft before
it is relied upon.

### Working on many concepts at once

Tick concepts in the concept list, then:

- **Assign to groups** adds them to every subset and category you choose (and,
  optionally, to a new subset). Existing memberships stay.
- **Archive** hides them from the list and from new picks. They still resolve
  through the API, and plans that already use them keep them. Find them under
  *Show → Archived* to unarchive.
- **Delete** is permanent. A concept used by a PlanDefinition or form
  definition is kept, and you are told which.

Changing data needs the planning role (or SU admin).

### Bulk import

Terminology authors can bulk-load concepts from a spreadsheet. An operator runs
`flask import-concepts <file.xlsx|.csv>` (with an optional `--dry-run` to
validate without committing). Rejected rows are reported with the reason, so a
large curation batch can be cleaned up before it lands.

#### A blank `canonical_lib` means the term is LOCAL

Since #786, leaving the `canonical_lib` column **empty** is read as a
statement: *"this term is ours."* The concept is bound to the local library and
the row is accepted.

Before that it was rejected, which made the common case — a clinic authoring
its own concepts — impossible to import without typing `local` into every row.

**An unrecognised non-blank value still fails.** That distinction is the point:
blank is a decision, while `snomd` is a typo, and quietly turning a typo into a
local binding would attach a wrong terminology claim to clinical data. So the
importer accepts silence and refuses nonsense.

#### Categories, export, and what an import left behind (#951)

A concept can belong to **several categories**, for example the guideline its
terms came from. Create a category first (Lookup → Concept categories); an
import never invents one, so a typo cannot become a category.

- **Tag a whole file:** give the category on the import page (or
  `--category` on the command line). Every row without its own value gets it.
  If the category does not exist, the whole file is refused.
- **Tag per row:** add a `category` column; several names are separated by
  `;`. A row's own value wins over the file's. An unknown name rejects just
  that row.
- An import only **adds** categories. To remove one, edit the concept.
- `concept_explain` can now be imported too. Use it for where the term came
  from, such as a guideline section.
- **Find by category:** `?category=<name>` on the concept list.
- **Export:** `GET /api/v1/concepts/export.xlsx` (login required) or `flask
  export-concepts out.xlsx`. The file has the import format, so you can edit it
  and import it again. Re-importing it unchanged changes nothing: no row is
  counted as updated and no version moves.
- **What did a file do?** Every real import is recorded permanently: who ran
  it, the file and its checksum, and the counts. `GET /api/v1/concept-imports`
  lists the imports; a single import also lists the concepts it created.

Since 2026-11-17 the concept type `Diagnsosis ICD10` is called **Diagnosis**.
It is the same type with the same GUID.

#### Loading a whole catalogue in one file

For a full instrument — all its concepts, value sets and values together —
there is a single-file catalogue loader rather than three separate imports.
Two worked examples ship in `tools/`:

| catalogue | what it contains |
|---|---|
| **EQ-5D-5L** | the five dimensions, the VAS, and their value sets |
| **asthma home monitoring** | baseline characteristics plus the monitoring concepts, with the GINA step and inhaler device coded |

Each ships with a committed name-to-GUID map, so a later run refers to the same
concepts rather than creating a second set under the same names.

---

## 4. Signing in and what you are allowed to do

Access is via the platform single sign-on (SSO). Your permissions come from your
SSO account, in three levels:

| Level | Who | Can do |
|-------|-----|--------|
| **read_only** | any signed-in user | browse concepts, plans, value sets, forms |
| **read_write** | a professional whose session includes the **planning** phase (or a superuser) | create/edit/delete concepts, plans, value sets, forms; use the authoring assistant |
| **admin** | a platform superuser | everything, including forcing a save past validation errors (audited) |

You always see the freshest version of your permissions: the tool re-checks your
session with SSO on **every** request, so if your access is changed or revoked
centrally it takes effect immediately — there is no stale cached copy of your
rights.

If SSO asks you to change your password, the tool sends you to the SSO
change-password page before letting you continue.

---

## 5. The FHIR R5 terminology service (for the people who consume your work)

Everything you author is also published, live, as a standards-based **FHIR R5
terminology service** at `/api/v1/`. You do not have to operate this — it is how
other systems read the library you build — but it is useful to know it exists:

- **ValueSet `$expand`** — hand a system your value set and it returns the full
  list of allowed answers.
- **ValueSet `$validate-code`** — check whether a given code is a legal answer in
  one of your value sets.

  **One caveat worth knowing (#872).** For a *classification* — a coding system
  so large that nobody can list it in advance, like ICD-10 or ICD-11 diagnoses —
  the honest answer is not "yes, that code is in my list" but "we have adopted
  that whole coding system". A diagnosis is picked from roughly 85 000 codes in
  the consultation room, so there is no row here per code, and answering per
  code would mean saying *no* to perfectly valid diagnoses. For those systems
  the service answers yes and adds a marker (`whole_system`) saying which kind
  of yes it gave, plus who *does* check that the individual code exists. If you
  are building something that depends on the difference, read that marker — a
  bare yes does not tell the two apart. Your own measurement vocabularies
  (LOINC and the like) are unaffected and still answer per code.
- **CodeSystem `$lookup`** — look up one of your local concepts and get its
  display text and terminology binding back. (Locally, a concept's *code* is its
  GUID.)
- **ConceptMap `$translate`** — translate between your local concept and its
  external standard code (LOINC/SNOMED/…).

The practical benefit for you: the moment you curate a concept or a value set,
downstream services see the change through these operations — you are the single
source of truth for platform terminology.

---

## 6. The authoring assistant and the guardrails (opt-in)

plan.pdhc includes an **opt-in guided-authoring assistant** designed so that
someone who is *not* a terminology specialist can still build a correct plan. It
is two distinct layers:

### Layer 1 — the deterministic checker (always the floor)

A fixed set of rules, identical for every author and every path, that catches the
mistakes a novice makes. Examples of what it flags:

- a quantity concept with **no unit** (`E-UNIT-REQUIRED`)
- a single/multiple-choice concept with **no answer set** (`E-VALUESET-REQUIRED`)
- an **unknown response type** name (`E-RESPONSE-TYPE-UNKNOWN`)
- a **dangling reference** — a goal/transaction pointing at a concept that
  doesn't exist (`E-DANGLING-REF`)
- an **inverted range** where low > high (`E-RANGE-INVERTED`)
- warnings for a **missing** or **unverified** terminology code, a **unit that
  contradicts the concept's unit**, or an **empty plan**

Each issue comes back with a plain-language message telling you what is wrong.
When fail-closed enforcement is switched on, an `error`-level issue blocks the
save; `warning`s always inform but never block. (An admin can force a save past
errors, and that override is written to the audit log.)

### Layer 2 — the Claude-assisted co-author (the helper)

When enabled and configured, you can describe what you want in plain language
("resting systolic blood pressure, adult") and the assistant proposes a complete,
correct concept: the right response type, unit, terminology code, and any answer
set — and it **searches for an existing concept first** so you don't re-create
one that already exists. It then runs the Layer-1 checker on its own proposal and
shows you the result, so it can never quietly hand you something invalid.

Important properties:

- The assistant **only proposes** — it pre-fills the form for you to review and
  confirm. It never saves on its own.
- It is **off by default** and must be switched on by an operator. When off, the
  assistant endpoints simply report "disabled" and nothing about normal
  authoring changes.
- No patient data is ever involved — only concept/terminology metadata and your
  typed intent.
- The operator can pick which Claude model backs it (a cheaper one for quick
  checks, a stronger one for the hardest terminology calls). Without a key, the
  tool still runs Layer 1 (validation-only) and never breaks.
- **The API key is supplied per session and is never stored in the service**
  (#571/#527). You paste it into the assistant panel when you start working and
  it lives in that browser session only — it is not in the code, not in the
  database and not in a config file on the server.

    That is a deliberate trade: it means re-entering the key when you come back,
    and in exchange a key never sits anywhere that a backup, a log, a container
    image or a git history could carry it off. The usual way these leak is not
    an attack — it is a config file that got committed.

There is also a "Check openEHR export" helper that asks rosetta.pdhc whether your
concept set can be exported to openEHR, degrading quietly if that service isn't
configured.

---

## 7. Quick reference

- **Where:** `https://plan.pdhc.se`
- **Sign-in:** platform SSO; your role (read-only / read-write / admin) comes
  from your SSO account and the *planning* phase.
- **What you build:** Concepts → ValueSets/Values → PlanDefinitions (goals +
  activities + transactions) → Questionnaires/Forms.
- **Golden rule:** set the **unit on the concept**; everything else resolves to
  it.
- **Safety:** the deterministic validator is the floor; the assistant is the
  helper. The assistant proposes, you dispose.
- **Clinical Notes (T-0011, T-0023):** A canonical **Clinical Note** concept (`00000000-0000-4000-8000-00000000c101`, LOINC `34109-9`, up to 1,024 characters) is built in and can be scheduled in any PlanDefinition with a custom heading (`note_header`, up to 120 characters). Six machine-derived analytics concepts (`c201`–`c206`) also exist for secondary-use extraction inside `cdr1` and are deliberately hidden from PlanDefinition and FormDefinition pickers so they are not scheduled by mistake.

For the API surface, deployment, and configuration, see `technical.md`.
