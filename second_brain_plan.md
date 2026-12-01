# Building the Company Second Brain

*One trusted system where decisions, goals, knowledge, and tasks are captured once
and retrievable in seconds.*
*Written for a common early-stage setup: a founder who holds it all in their head, a
monthly-moving North Star, recorded-but-never-reviewed meetings, and two product
lines that must never blur.*

> **The one principle everything rests on.** Capture has to be *passive* or it rots — people will not file things. And the LLM may **extract**, but only deterministic code may **write**: every fact enters the brain carrying its source link and is deduped on the way in. That discipline — proven in a personal second-brain system I built and run daily — is what separates a trusted store from a graveyard of stale AI summaries.

---

## The spine — Capture → Extract → Route → Canonical store → Retrieve

```mermaid
flowchart TD
  A[Meetings · Email · Chat · Founder voice memo] --> B[Raw ingest queue<br/>webhook · timestamp · source]
  B --> C[LLM extractor — strict JSON only]
  C --> D{Router<br/>dedup · provenance · tag line}
  D -. audit log .-> L[(Ledger · safe re-runs)]
  D --> S[Staging buffer<br/>HUMAN promotes keepers]
  S --> CO[(Company-wide)]
  S --> CN[(Consumer line)]
  S --> CL[(Clinical line<br/>access-controlled)]
  CO --> QF[Query gate<br/>access-filtered · line-scoped]
  CN --> QF
  CL --> QF
  QF --> R[FTS · semantic · entity graph<br/>+ AI answer · cited to source]
  classDef store fill:#E8F3EF,stroke:#0E7C66,color:#103B45;
  classDef human fill:#FBE7C6,stroke:#C2872B,color:#7A4F12;
  classDef locked fill:#F6E4E4,stroke:#B5524A,color:#7A2E28;
  classDef ledger fill:#F4F6F5,stroke:#9AA8A3,stroke-dasharray:4 3,color:#5B6B66;
  class CO,CN store;
  class S human;
  class CL locked;
  class L ledger;
```

The LLM reads each meeting or thread and emits **only** strict JSON —
`{decisions, action_items, glossary_terms, insights}`, never prose. Code then
writes each discrete fact into a canonical document with a link back to its source
and a fuzzy-dedup check so the same decision is never logged twice. A ledger of
processed items makes the whole pipeline safe to re-run. Unbounded LLM prose dumped
into the store is the #1 cause of rot; this split keeps every entry auditable and
bounded.

## 1 · Capture — friction to zero

- **Meetings auto-transcribe on join.** A recorder (Fathom / Granola / Otter) wired
  to the calendar — no one opts in. Transcript + summary land in a `#brain-ingest`
  channel within minutes of hang-up.
- **One inbox, not five.** Decisions and asks reach the brain via a single
  `/log [decision|action|context]` Slack shortcut and an email `brain` label.
  *If routing requires a human to file it, it will not happen* — so we make the act
  one click.
- **De-risk the founder.** A weekly 15-minute founder voice memo ("what changed,
  what I keep repeating in my head") is treated as a meeting and auto-transcribed —
  this is how tacit, in-the-head context leaves the single point of failure.
- **Hallway rule.** Any verbal decision that changes behavior gets dropped into
  `#brain-ingest` within 24h by whoever was in the room. One sentence. Without this,
  the brain misses ~40% of what actually runs the company.

## 2 · Organize — two lines, one structure

Two axes: a small set of **canonical document types**, crossed with a **namespace**
per product line. The more specific namespace wins.

| Canonical doc type | What it holds |
|---|---|
| **Decision Log** | Dated decision · rationale · owner · open/closed |
| **North Star Log** | Strategy snapshots — append-only, never overwritten |
| **Action Items** | Task · owner · due · source meeting |
| **Glossary** | Term → definition, *namespaced per line*, source-cited |
| **Meeting Facts** | Structured distillation of one meeting (never prose) |
| **Project pages** | A view that links the above for one initiative |

| Namespace | Scope | Precedence |
|---|---|---|
| `company/` | North Star, hiring, fundraising, anything cross-cutting | base layer |
| `consumer/` | High-performance product — growth, UX, brand, retention | wins over company |
| `clinical/` | Regulated product — evidence, trials, protocols, ops | **wins, access-controlled** |

**Why this keeps the lines straight:** the same word means different things across
lines — *trial* (A/B test vs. IRB study), *endpoint* (funnel step vs. efficacy
measure), *recovery* (athletic vs. post-procedure). Per-line glossaries resolve the
ambiguity; a fact touching both lines gets a `bridge` tag and a one-line note saying
which interpretation applies — **never** a merged definition. Auto-tagging is
conservative: low confidence routes to staging for a human, because a misrouted
clinical fact is far costlier than an untagged one.

## 3 · Retrieve — an answer in 10 seconds

Three layers over the canonical store, with an AI answer endpoint on top:

1. **Keyword (full-text)** — exact, auditable, zero hallucination.
2. **Semantic (embeddings)** — finds the right fact even when the words differ.
3. **Entity graph** — *"which decisions involve Dr. Chen and the clinical line?"*

The **AI "ask" front door** (a Slack `/ask` bot or Notion AI) retrieves from the
canonical store *first*, then answers **only** from that context and **cites the
source meeting and date** every time. If the store has no fact, it says so rather
than inventing one. Search is line-scoped — a clinical query never surfaces consumer
A/B results. Only *promoted* facts are searchable; staging is excluded, which is what
keeps answer quality high.

## 4 · Maintain — what stops it rotting

The anti-rot guarantees are structural, not heroic: **provenance** on every write,
**dedup** at write time, a **ledger** for safe re-runs, and a **staging → human
promotion** gate so the trusted layer is never polluted by raw extractions. Schema
changes are versioned and logged — no silent drift. On top of that, light rituals:

| Ritual | Owner | Cadence |
|---|---|---|
| Promote staged facts (the keep-alive job) | rotating **Librarian** | weekly, 15 min |
| Log the North Star — *even if unchanged* | Founder | monthly |
| Glossary + taxonomy prune | Librarian + 1 | quarterly |
| Archive (don't delete) untouched docs | Librarian | rolling, 6 mo |

The **Librarian** rotates monthly and needs no domain expertise — just the promotion
bar: *is it factual, is the source cited, is the line tag right?* No librarian ⇒
staging rots ⇒ the brain dies. That one role is the whole maintenance story.

## 5 · Rollout — first 30 days, without overwhelming anyone

- **Week 1 — Capture only.** Wire the recorder + `#brain-ingest`, the Slack
  shortcut, the email label. Nothing else. Let raw material accumulate; build the habit.
- **Week 2 — Extraction.** Run the LLM extract-to-JSON job nightly into a staging
  database. Tune the prompt against real meetings. No one "uses" the brain yet.
- **Week 3 — Structure + first promotions.** Stand up the doc types and the two
  namespaces; the founder/Librarian does the first batch promotion; seed the
  glossaries; enforce the consumer/clinical split from day one.
- **Week 4 — Retrieval + onboarding.** Turn on `/ask` over promoted docs; run one
  live "let's query the brain" moment in a team meeting; assign the first Librarian
  rotation. Week 5 is steady state.

---

> **Clinical guardrails (set up on day one — impossible to retrofit after a breach).**
> PHI never enters the shared index — patient identifiers, full IRB protocols, and
> adverse-event data stay in their systems of record; the brain stores only pointers
> and summaries. The `clinical/` namespace is read-restricted to clinical/regulatory/
> founder, and a 2-minute redaction pass strips identifiers before any clinical
> transcript is sent to an LLM. Done early this costs almost nothing; done late it is
> a company-ending event.

## Consultant's notes

**Risks I'm watching.** (1) Staging discipline is an organizational commitment, not a
feature — it needs a named owner and a weekly SLA. (2) Namespace mis-tags compound
downstream, so the router stays conservative. (3) The brain must not become a
status-update graveyard — the extractor ignores status chatter and keeps only
decisions, commitments, and definitions.

**Side benefits.** The dated North Star Log doubles as a coherent
investor narrative ("we moved from X to Y because Z") and as **regulatory audit
infrastructure** — *"show me every decision that touched Protocol X"* becomes a
one-query export instead of a crisis. And the two-product problem is a *vocabulary*
problem first: a 45-minute founder write-up of where consumer and clinical terms
diverge is the cheapest, highest-leverage first artifact.

**Next steps.** Auto-generate weekly digests from the Decision and Action
logs; add embeddings-backed "related decisions" links; instrument retrieval to learn
which questions go unanswered and feed that back into capture.

---

*Reference stack: Fathom / Granola for
meeting capture / Slack for the ingest front door / an LLM for extraction / Notion or
Google Drive as the canonical store / FTS + embeddings + a `/ask` bot for retrieval.
The architecture and the four operating principles are drawn from a working personal
second-brain system, generalized here from one machine to a company.*
