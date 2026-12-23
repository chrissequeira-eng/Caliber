caliber/
├── README.md
├── pyproject.toml           ← project metadata and dependencies (uv manages this)
├── uv.lock                  ← exact resolved versions, committed to git
├── .python-version          ← pins the Python version
├── .gitignore               ← ignores .venv/, .env and caches
├── .env.example
├── docker-compose.yml
├── docker/
│   └── postgres/
├── docs/
│   ├── SRS.md
│   ├── SPEC.md
│   ├── EVALS.md
│   ├── LABELING_GUIDE.md
│   ├── ITERATIONS.md
│   ├── DECISIONS.md
│   └── FAILURE_ANALYSIS.md
├── src/caliber/
│   ├── config.py
│   ├── db/
│   ├── tools/
│   ├── agent/
│   ├── api/
│   └── ui/
├── evals/
│   ├── datasets/
│   ├── metrics/
│   ├── runs/
│   └── run_eval.py
├── tests/
└── .venv/                   ← created by uv, never committed