# Caliber: Design Reference

**Version:** 0.1 (draft) | **Date:** 23 Dec 2026

An eval-driven tool-calling agent. This file is the single reference for the project structure, tool list, API, data model, graph and configuration. The SRS and SPEC hold the requirements and the plan; this file holds the concrete names and shapes you build against.

Items marked **(proposed)** have not been confirmed yet. Section 8 lists the open decisions.

---

## 1. Project structure

```
caliber/
├── README.md
├── pyproject.toml           # project metadata and dependencies (managed by uv)
├── uv.lock                  # exact resolved versions, committed
├── .python-version          # pinned Python version
├── .gitignore               # .venv/, .env, caches
├── .env.example
├── docker-compose.yml
├── docker/
│   └── postgres/            # init script creating the databases
├── docs/
│   ├── SRS.md
│   ├── SPEC.md
│   ├── REFERENCE.md         # this file
│   ├── EVALS.md             # metrics, scoring rules, run protocol
│   ├── LABELING_GUIDE.md    # rules for ambiguous cases
│   ├── ITERATIONS.md        # per-iteration change, hypothesis, metrics
│   ├── DECISIONS.md         # project journal
│   └── FAILURE_ANALYSIS.md
├── src/caliber/
│   ├── config.py            # settings and the run configuration
│   ├── db/                  # schema, seed fixture, connection, reset
│   ├── tools/               # FastMCP server
│   ├── agent/               # graph, state, prompts/
│   ├── api/                 # FastAPI app
│   └── ui/                  # Streamlit app
├── evals/
│   ├── datasets/            # versioned golden dataset and splits
│   ├── metrics/             # scoring functions
│   ├── runs/                # run configs and result summaries
│   └── run_eval.py          # command-line entry point
└── tests/
```

**Rules behind the layout**

- `evals/` sits outside `src/`: the application never imports evaluation code.
- Prompts are versioned files under `agent/prompts/` (for example `v0/system.md`), so each iteration is a readable diff.
- `tests/` checks that code is correct (deterministic). `evals/` checks how well the model behaves (statistical).
- Datasets are versioned in git like code.
- `.venv/` is created by uv and never committed.

---

## 2. Data model (proposed)

Three Postgres databases on one container: app data, eval data, and LangGraph checkpoints. The app and eval databases share the same schema.

| Table | Columns |
|---|---|
| events | id, title, start_at, end_at, attendees (text list) |
| tasks | id, title, due_date (nullable), priority (low, medium, high), status (open, done) |
| notes | id, title (nullable), body, created_at |
| contacts | id, name, email |
| drafts | id, to_email, subject, body, created_at |
| outbox | id, draft_id, queued_at |

**Seed fixture.** A fixed set of rows loaded by the reset function. IDs are identical on every reset (counters restarted), so labels like "delete event 3" stay valid. The fixture is versioned, and its version is recorded with each run.

**Reset.** Truncate all tables with counters restarted, then reload the fixture. The eval harness uses its own database and never touches app data.

---

## 3. Tool list (FastMCP server)

14 tools. The class column drives the approval gate.

| Tool | Parameters | Returns | Class |
|---|---|---|---|
| get_current_datetime | none | now (ISO 8601), weekday, timezone | Read-only |
| list_events | start_date, end_date | events in range | Read-only |
| create_event | title, start, end, attendees? | created event | Reversible |
| update_event | event_id, title?, start?, end? | updated event | Reversible |
| delete_event | event_id | deletion confirmation | **Consequential** |
| list_tasks | status? (open, done, all; default open), due_before? | tasks | Read-only |
| create_task | title, due_date?, priority? | created task | Reversible |
| complete_task | task_id | updated task | Reversible |
| search_notes | query | matching notes | Read-only |
| add_note | body, title? | created note | Reversible |
| delete_note | note_id | deletion confirmation | **Consequential** |
| find_contact | name | matching contacts (name, email) | Read-only |
| draft_email | to, subject, body | draft with draft_id | Reversible |
| send_draft | draft_id | outbox record | **Consequential** |

**Parameter types.** Ids are integers. `start`, `end` and `due_before`/`due_date` use ISO 8601 (datetimes for events, dates for tasks). `attendees` is a list of strings. `to` is an email address.

**Conventions**

- **Result shape (proposed):** success returns `{"ok": true, "data": ...}`. Failure returns `{"ok": false, "error": {"code": ..., "message": ...}}`.
- **Error codes (proposed):** `not_found`, `invalid_argument`, `conflict`.
- **Dates:** tool arguments are ISO 8601 only. Converting "next Friday at 3" is the model's job and is measured by the evals.
- **`send_draft` never sends anything.** It writes a row to the outbox table. The README must say so clearly.
- **Approval:** the three consequential tools always pause for human approval. For `send_draft` the approval prompt shows the full draft contents.
- **Tool class metadata:** MCP tool annotations (such as read-only and destructive hints) can carry the class. Check what your FastMCP version supports; a simple registry of tool names is the fallback.
- **Deliberate overlap:** `add_note` vs `create_task`, and `create_event` vs `create_task`, for phrasings like "remind me to...". The labeling guide will define the correct tool for each phrasing.

---

## 4. API (FastAPI)

| Method and path | Purpose |
|---|---|
| GET /health | Liveness. Returns `{"status": "ok"}` |
| GET /ready | Readiness: database, model server and tool server reachable. 200 or 503 |
| GET /tools | The tool catalog with classes |
| POST /chat | Send a message; run the agent |
| POST /threads/{thread_id}/approve | Approve or reject a paused consequential call |
| GET /threads/{thread_id} | Full thread state |
| GET /threads | List threads |
| POST /admin/reset | Reset the app database to the fixture (dev only, behind a setting) |

**POST /chat**

- Request: `thread_id` (optional; a new thread is created if absent), `message`.
- Response: `thread_id`, `status`, `reply`, `tool_calls`, `pending_approval`, plus the settings used (`model`, `thinking_mode`, `prompt_version`).
- `status` is `completed` or `awaiting_approval`. A third value, `needs_clarification`, depends on an open decision (section 8).
- `tool_calls`: list of `{id, name, args, result, ok}` for this turn.
- `pending_approval` (when awaiting): `{tool_call_id, tool, args, summary}`. For `send_draft`, `summary` carries the draft's recipient, subject and body.

**POST /threads/{thread_id}/approve**

- Request: `decision` (`approve` or `reject`), `note` (optional).
- Response: same shape as POST /chat.
- On `reject`, the rejection is returned to the agent as the tool result. The agent acknowledges and stops, with no retries.

**GET /threads/{thread_id}**

- Returns `thread_id`, `status`, `messages`, `tool_call_log`, `pending_approval`, and the `run_config` snapshot.

**GET /threads**

- Returns a list of `{thread_id, created_at, last_message_preview, status}`.

**Error responses**

| Code | When |
|---|---|
| 404 | Thread not found |
| 409 | Approve called on a thread that is not awaiting approval |
| 422 | Invalid request body |
| 503 | Not ready (database, model server or tool server down) |

Evals run from the command line (`evals/run_eval.py`), not through the API, so measuring the agent never depends on the web layer.

---

## 5. Agent graph and state

**Baseline graph (three nodes)**

1. **Agent node:** calls the model with the tools bound (native tool calling). The model answers, asks a clarifying question, or returns tool calls.
2. **Approval check:** if any requested call is consequential, the graph pauses with LangGraph's `interrupt`. The paused state is saved in the Postgres checkpointer, so approval can happen later through the API.
3. **Tool node:** runs approved calls through the FastMCP tools and returns the results to the agent node. The loop ends with a final answer or when MAX_STEPS is reached.

**State**

| Field | Purpose |
|---|---|
| messages | Conversation and tool results |
| pending_approval | The call waiting for a decision |
| tool_call_log | Structured record of every call and result, used for scoring later |
| run_config | Snapshot of the configuration used |
| step_count | For the MAX_STEPS cap |

**Thinking mode.** When on, the model returns its reasoning with its answer. The reasoning is kept in the trace for debugging, but it is not added to the conversation history and not scored as part of the answer.

---

## 6. Configuration

### 6.1 Run configuration

These settings determine how the agent behaves. They live in one typed object shared by the app and the eval harness, and every result records them. The eval harness builds its own run configuration for each experiment instead of reading the environment.

| Setting | Default | Purpose |
|---|---|---|
| MODEL_NAME | qwen3:4b | qwen3:4b for iteration, qwen3:8b for full-flow tests |
| THINKING_MODE | off | Qwen3 thinking on or off |
| TEMPERATURE | 0 (proposed) | Sampling randomness; low or zero for evals |
| PROMPT_VERSION | v0 | Which prompt files under `agent/prompts/` to load |
| MAX_STEPS | 8 (proposed) | Cap on agent loop iterations |
| FROZEN_NOW | 2026-03-02T09:00:00 (proposed, a Monday) | Fixed "today" for get_current_datetime |
| TIMEZONE | UTC (proposed) | Time zone for dates and times |

### 6.2 Infrastructure settings (`.env`)

| Setting | Purpose |
|---|---|
| POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_PORT | Container credentials and port |
| DATABASE_URL | App database |
| EVAL_DATABASE_URL | Eval database, separate from the app database |
| CHECKPOINT_DATABASE_URL | LangGraph checkpointer |
| OLLAMA_BASE_URL | Local model server address |
| MCP_SERVER_URL | Where the FastMCP server runs (if served over HTTP) |
| API_HOST, API_PORT | FastAPI binding |
| API_BASE_URL | Where the Streamlit UI finds the API |
| ENABLE_ADMIN | Enables POST /admin/reset (dev only) |
| LANGSMITH_TRACING, LANGSMITH_API_KEY, LANGSMITH_PROJECT | Tracing |

### 6.3 Versioning

- Each iteration gets a git tag (v0, v1, and so on).
- Every run records the git commit hash and the run configuration.
- `PROMPT_VERSION` covers the prompt files only. Tool descriptions and schemas live in the tool server, so the commit hash and tag are what pin them.

---

## 7. Build order

| Step | What you build | Done when |
|---|---|---|
| 1. Foundation | uv project, structure, Docker Compose with Postgres, `.env.example`, `config.py` with the run configuration | `docker compose up` works, config loads, all three databases connect |
| 2. Database layer | Schema, seed fixture, reset function | Reset and seed give identical IDs every time |
| 3. Tool server | The 14 tools with typed schemas, typed errors and class flags | Each tool works by hand through an MCP client |
| 4. Agent graph | Agent node, approval interrupt, tool node, checkpointer, MAX_STEPS | A script runs a request end to end, including one approve and one reject |
| 5. API | The endpoints in section 4 | Chat, approve and thread state work with curl |
| 6. Streamlit UI | Chat, approval buttons, tool-call trace, thread list, model selector | The whole app works from the browser |
| 7. Tracing | LangSmith on | Traces appear for a full run |
| 8. Smoke test | About 15 hand-written prompts on 4B and 8B | You have a feel for the failures (this is not the eval) |

The evals (dataset, metrics, protocol) come after step 8.

**Eval-ready hooks to build in from the start:** the structured `tool_call_log`, the shared run configuration object, the reset-and-seed function, the frozen clock, and typed tool errors.

---

## 8. Open decisions

1. **How "ask a clarifying question" is detected.** Plain text cannot be reliably told apart from a normal answer. Options: give the agent a graph-level `ask_user` action (not one of the 14 tools) so the behavior is explicit and easy to score, or classify clarifications afterwards with a judge. This decides whether `needs_clarification` exists as a status.
2. ~~Time zone handling.~~ **Decided:** UTC for the baseline. Times are stored as `TIMESTAMPTZ` in UTC, tool arguments and results use ISO 8601 with an offset, and `TIMEZONE=UTC` in the run configuration. Reading phrases like "3pm" in a local zone is a possible later iteration.
3. **Overlapping events.** Should `create_event` return a `conflict` error when it overlaps an existing event, or allow it? A conflict error makes harder, more realistic cases.
4. **Streaming.** Whether `/chat` streams the response (for the UI) or returns it whole.
5. **FastMCP transport.** Run the tool server as a separate process over HTTP, or start it from the agent process.
6. **Where tool class lives.** MCP annotations or a registry of tool names.
