# Architecture

One Cloudflare Worker serves the HTTP API. One Cloudflare Workflow runs each case step by step and waits for a person. D1 (SQLite) stores cases, the audit log, rate-limit counters and model usage. Workers AI provides the model, through AI Gateway. Everything except `src/entry.py` is plain Python with no Cloudflare imports, so it is tested offline.

## The system

```mermaid
flowchart LR
    client([Client<br/>client token]) -->|POST /cases| W
    reviewer([Reviewer<br/>reviewer token]) -->|POST /cases/:id/decision<br/>GET /stats| W

    subgraph CF[Cloudflare]
      W[Worker<br/>auth, roles, rate limits,<br/>daily cap, validation]
      WF[[Workflow<br/>one instance per case]]
      DB[(D1<br/>cases, events,<br/>rate_limits, model_usage)]
      AI[Workers AI<br/>Llama 3.3 70B<br/>via AI Gateway]
      LOGS[(Workers Logs<br/>JSON lines)]
    end

    W -->|create instance| WF
    W -->|send approval event| WF
    W <--> DB
    WF <--> DB
    WF -->|intake, coding, appeal draft| AI
    W -. request lines .-> LOGS
    WF -. step lines .-> LOGS
```

## One case, end to end

```mermaid
sequenceDiagram
    participant C as Client
    participant W as Worker
    participant F as Workflow
    participant M as Model
    participant R as Reviewer
    C->>W: POST /cases (service, notes)
    W->>W: token, role, limits, daily cap, schema
    W->>F: start instance (case id)
    W-->>C: 202 {case_id, RECEIVED}
    F->>M: intake: extract facts
    F->>F: grounding: keep only facts the rules also find in the note
    F->>M: coding: pick one ICD-10 from the allowed list (CPT is looked up)
    F->>F: policy rules decide (code, not the model)
    F->>F: AWAITING_APPROVAL, then wait up to 24 hours
    R->>W: POST /cases/:id/decision
    W->>F: approval event
    F->>F: build packet, simulated payer reviews it
    alt payer denies a criterion our records show as met
        F->>M: draft an appeal from packet facts only
        F->>F: check the letter (numbers, words, criteria); one retry, then fail closed
    end
    C->>W: GET /cases/:id (state, data, full history)
```

## The case lifecycle

Every change of state goes through one table (`src/priorauth/state.py`) and is written together with an append-only audit event, so an illegal move such as approving twice cannot happen.

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> INTAKE_DONE
    INTAKE_DONE --> CODED
    CODED --> POLICY_CHECKED
    POLICY_CHECKED --> AWAITING_APPROVAL
    AWAITING_APPROVAL --> APPROVED: reviewer approves
    AWAITING_APPROVAL --> REJECTED: reviewer rejects
    AWAITING_APPROVAL --> EXPIRED: no decision in 24 h
    APPROVED --> PAYER_APPROVED
    APPROVED --> PAYER_DENIED
    PAYER_DENIED --> APPEAL_DRAFTED: grounds found, letter checked
    PAYER_DENIED --> DENIED_NO_APPEAL: no grounds
    PAYER_APPROVED --> [*]
    APPEAL_DRAFTED --> [*]
    DENIED_NO_APPEAL --> [*]
    REJECTED --> [*]
    EXPIRED --> [*]
    note right of RECEIVED: Any unfinished state can move to FAILED.<br/>A step that cannot produce a valid,<br/>grounded answer stops, and a person looks.
```

## Who decides what

| Decision | Made by | Why |
|---|---|---|
| Which facts are in the note | Model proposes, rules confirm (grounding) | A fact is kept only if independent rules also find it, not negated. Injected or invented facts are dropped. |
| CPT code | Lookup from the requested service | Not a judgement call, so the model is not asked. |
| ICD-10 code | Model, from a short allowed list | Checked against the code tables; anything else fails closed. |
| Likely approve / deny / needs info | Policy rules in code | Auditable and deterministic. |
| Submit to the payer | A person | Every case waits for a reviewer, whatever the policy says. |
| Whether to appeal | Code | Only when the payer disputes a criterion our records show as met. |
| The appeal letter's wording | Model | Checked by code against the packet; one retry, then fail closed. |

## Where the code lives

| Path | What |
|---|---|
| `src/entry.py` | The only file that imports the Cloudflare runtime: Worker and Workflow classes. Tested with fakes in `test/test_entry.py`. |
| `src/priorauth/app.py` | The whole HTTP surface: auth, roles, rate limits, daily cap, routing. |
| `src/priorauth/api.py` | Request handlers (create, read, decide). |
| `src/priorauth/workflow.py` | Resumable steps: safe to re-run after a crash, never repeats a finished step. |
| `src/priorauth/agents.py`, `grounding.py`, `heuristics.py` | Intake and coding agents, grounding rules, the offline stand-in model. |
| `src/priorauth/policy.py`, `packet.py`, `payer.py`, `appeal.py` | Policy rules, packet builder, simulated payer, appeal agent and letter checks. |
| `src/priorauth/workersai.py` | The real model client (Workers AI), never raises for model or network faults. |
| `src/priorauth/state.py`, `store.py`, `sqlstore.py`, `d1.py` | Lifecycle table, case store with optimistic concurrency, D1 adapter. |
| `src/priorauth/security.py`, `ratelimit.py` | Tokens and roles, rate limits in D1. |
| `src/priorauth/usage.py` | Structured logs, per-step model usage and cost, `GET /stats`. |
| `migrations/` | D1 schema. Applied automatically by the deploy workflow. |
| `evals/` | Golden cases (34) and the offline and real-model runners. |

Decisions and their trade-offs are in [`docs/adr/`](adr/).
