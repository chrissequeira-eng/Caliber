# Caliber Journal

A dated log of discussions, decisions and brainstorming for the second resume project (the eval-driven project), kept for the end-of-project user story and timeline.

## Entry 1: 23 Dec 2026, Choosing the second project

**Where things stood.** The plan was to build the second project from the reference brief: a cloud/ops assistant that investigates alerts safely (a DevOps / Incident Response Copilot).

**Decision 1: scrap the cloud/ops assistant.** There is no budget or cloud credit to practice cloud/MLOps work, and an ops assistant is hard to demonstrate convincingly without real infrastructure to investigate. The project was dropped.

**Decision 2: the job-search + ATS-scoring agent stays as project three.** It runs fully on local qwen3:4b / qwen3:8b with no cloud spend, and it covers the whole stack: LangGraph, FastMCP, FastAPI, LangSmith and LangMem. Human approval fits it naturally, for example before the agent saves or submits anything.

**Decision 3: project two will be built around LLM evals.** The goal is a project where evals visibly improve the application: a versioned golden dataset, a baseline run, one change per iteration, and a results table showing the metric change at each step.

**Brainstorm: candidate projects discussed.**

- Text-to-SQL analyst agent: execution accuracy against gold queries, schema-linking errors, safe-SQL checks, and an approval gate before any write query.
- Customer-support triage and resolution agent: classification F1, groundedness, escalation precision and recall, and LLM-as-judge calibrated against human labels.
- Tool-calling reliability agent over FastMCP tools: tool-selection accuracy, argument correctness, trajectory evals, and a 4B vs 8B comparison.
- Code-review assistant: bugs caught against false alarms (precision and recall), though small local models may make gains harder to show.

**Open at the end of this entry.** Which candidate to build (or which mix) is still undecided.

## Entry 2: 23 Dec 2026, Direction, scope and documents

**Discussion. Reviewed the tool-calling reliability agent idea in detail**: a FastMCP assistant over local tools, measured on tool selection, argument correctness, trajectory quality, clarification behavior and approval compliance, with a qwen3:4b vs qwen3:8b comparison.

**Decision 1.** Project two will specifically showcase LLM evals. The app exists to be evaluated, and results lead the README and the resume bullets.

**Decision 2.** Multi-agent is not in the baseline. Evaluating a multi-agent design complicates attribution and compounds errors on small models. The plan is a single-agent baseline first, with multi-agent added only as an iteration the evals justify.

**Output.** Drafted the SRS and the project specification. Project name, final tool set, dataset size and judge approach remain open.

## Entry 3: 23 Dec 2026, Naming the project

**Decision. The project is named Caliber.**

**Why.** Caliber means quality and shares its root with calibrate and caliper, so the name fits a project about measuring and improving an agent. It pairs with Verity (Verity checks answers against sources, Caliber checks tool use against labeled cases), and it works as a short repo name.

**Output.** Updated the SRS and the project specification with the name and its rationale, and removed the name from the open decisions.

## Entry 4: 23 Dec 2026, Stack and structure decisions

**Working style.** The project is built by me, for learning. Claude explains, reviews and guides, and writes code only when asked.

**Decision 1: Postgres instead of SQLite.** Closer to a production setup, and it can reuse the Docker setup from Verity. Separate databases for app data, eval data and LangGraph checkpoints. The eval database is reset before every case (truncate, then reload the seed fixture), so IDs stay identical across runs.

**Decision 2: Streamlit for the UI.** It will call the FastAPI service rather than the graph directly.

**Decision 3: repo structure approved.** `src/caliber` package with tools, agent, api, db and ui. `evals/` kept outside `src/` so the app never depends on evaluation code. Prompts stored as versioned files so each iteration is a readable diff. Datasets versioned in git.

**Decision 4: uv for package management.** `pyproject.toml`, a committed `uv.lock` and `.python-version` give reproducible environments.

**Still open.** Tool list sign-off, agent design, approval flow, dataset and labeling, metrics, run protocol.

## Entry 5: 23 Dec 2026, Agent design and approval flow

**Decision 1: tool list final at 14 tools.** `send_draft` stays, implemented as outbox-only (writes a row, sends nothing). It gives the approval gate a realistic action, makes trajectories multi-step, and adds a third consequential tool to measure.

**Decision 2: native tool calling for the baseline.** FastMCP tools are loaded into LangChain/LangGraph and bound to the model. Prompt-based tool calling stays an optional later comparison.

**Decision 3: Qwen3 thinking mode is configurable and defaults to off.** Off keeps eval runs fast on 4B and gives a clean floor. Thinking on becomes a later iteration, judged on accuracy against latency and token cost.

**Decision 4: one typed run configuration** (model, thinking mode, temperature, prompt version, max steps, frozen date) shared by the app and the evals, recorded with every result.

**Decision 5: reject behavior.** A rejected consequential call is returned to the agent as the tool result. The agent acknowledges and stops, with no retries, which keeps behavior predictable and easy to score.

**Still open.** Dataset and labeling, metrics, run protocol, Streamlit scope, later iterations.
## Entry 6: 23 Dec 2026, Build the app first, evals second

**Decision.** Build the working application first (foundation, database, tool server, agent graph, API, Streamlit UI, tracing, smoke test), then add the evals.

**Why.** Same approach as Verity. A working app makes the eval design concrete, and the failures seen in the smoke test seed the golden dataset.

**Eval-ready hooks built in from the start.** Structured tool-call log in the graph state, a shared run configuration object, a reset-and-seed database function, a frozen clock, and typed tool errors.

**Paused until the app works.** Dataset and labeling, metrics, and the run protocol.
## Entry 7: 23 Dec 2026, Design reference drafted

**Output.** Drafted `docs/REFERENCE.md`, a single reference covering the project structure (with the uv files), the 14-tool list with parameters and classes, the API endpoints and response shapes, the data model, the agent graph and state, the run configuration and infrastructure settings, and the 8-step build order.

**Open decisions recorded in the file.** How clarifying questions are detected (leaning towards an explicit `ask_user` graph action), time zone handling, overlap behavior for `create_event`, streaming, FastMCP transport, and where tool classes are stored.

**Still to update.** The SRS and SPEC still mention SQLite and the older structure.