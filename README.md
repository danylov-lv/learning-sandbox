# learning-sandbox

A project-based learning sandbox for developing data and systems engineering skills through practical exercises in SQL optimization, modeling, storage, and streaming.

## What this is

Every module is a set of mini-projects, each with:

- a realistic backstory (you inherited a system, you're on call, a migration went sideways),
- seeded, deterministic data generation at a chosen scale,
- automated, objective tests/validators,
- tiered hints (`hint-1.md` direction, `hint-2.md` more specific, `hint-3.md` concrete approach).

There are **no reference solutions anywhere in this repository**. Only hints and tests. You write all the code yourself; the tests and validators tell you whether it's correct (and, where relevant, whether it's fast enough).

## How to work with it

- At one evening per week, use the effort estimates in the module README to plan your sessions. Most tasks take 1–2 evenings, and capstones span several evenings.
- Follow the module README for setup and prerequisites. Most modules that need services ship a Compose stack, and the Kubernetes track uses a local kind cluster.
- Python modules use `uv sync` to install dependencies and `uv run` for scripts and tests. Rust and TypeScript tracks use their own toolchains.
- Fill in that task's `NOTES.md` after finishing it — what you tried, what broke, what you'd do differently. This is your own record, not graded by anything.

## Recommended order + estimated effort

| Order | Module | One-liner | Est. evenings |
|---|---|---|---|
| 1 | 01-sql-for-analytics | SQL for Analytics: joins, window functions, CTEs, and time-bucketed reports on 3–5M rows | 12–16 |
| 2 | 02-sql-optimization | **PRIORITY**: inherited wrecked marketplace DB — EXPLAIN, indexing, partitioning, bloat, locking, N+1; capstone audit | 15–21 |
| 3 | 03-postgresql-writes-and-transactions | PostgreSQL writes, atomic batches, upserts, isolation, locks, and retries | 10–13 |
| 4 | 04-data-modeling | Design a price-tracking platform schema: normalization, SCD2, temporal history, star schema | 6–9 |
| 5 | 05-storage-and-formats | Parquet vs CSV/JSON, pyarrow, predicate pushdown, partitioned datasets, Delta Lake, S3 on SeaweedFS | 10–15 |
| 6 | 06-distributed-processing-spark | PySpark DataFrame API, shuffles/skew, broadcast joins, Spark UI, polars calibration task | 9–13 |
| 7 | 07-pipelines-and-orchestration | Airflow ETL with idempotency/backfill, dbt, Prefect comparison, pandera data contracts | 9 + capstone |
| 8 | 08-streaming | Kafka (redpanda) for an RMQ practitioner: log vs queue, offsets, exactly-once, compacted topics | 9–11 + capstone |
| 9 | 09-cdc-debezium | Postgres → Debezium → Kafka → downstream mart; schema evolution, convergence validation | 7–9 + capstone |
| 10 | 10-olap-clickhouse-duckdb | MergeTree, materialized views, Postgres-vs-ClickHouse at 50M rows, DuckDB on Parquet | 4–5 |
| 11 | 11-nosql-patterns | Redis beyond cache (rate limiter, locks, dedup, streams), MongoDB vs Postgres JSONB | 5–6 |
| 12 | 12-python-concurrency | Event-loop internals, broken-code rescues, cancellation, backpressure, GIL benchmarks, py-spy | 5–6 |
| 13 | 13-api-engineering | Own FastAPI stack: cursor pagination, Redis caching, rate limiting, background jobs, streaming exports, plus a security block (SQLi, JWT auth, secrets) and a load-test bottleneck hunt | 6–7 |
| 14 | 14-scraping-at-scale | Hostile local target site; data-quality platform, change detection, selector resilience, cost model, Prometheus/Grafana | 7–8 |
| 15 | 15-stats-and-ml-foundations | numpy/pandas/viz, applied stats on scraped prices, sklearn + PyTorch taste | 6–7 |
| 16 | 16-llm-in-pipelines | Local Ollama 7B: structured extraction, enrichment, embedding dedup, mini-RAG | 4–5 |
| 17 | 17-testing-engineering | Inverted: you write the tests against a given impl, graded by mutant-killing — Hypothesis property/stateful tests, testcontainers (Postgres/Redis), contract tests, cosmic-ray mutation testing | 5–6 |
| 18 | 18-system-design | Six written design exercises (crawl capacity, price-history storage, SLA delivery, multi-tenancy, an outage postmortem, capstone design review) graded on two gates: a structurally checked design doc plus a numerically checked capacity model; hostile-interviewer questions to defend against (ongoing, alongside other modules) | 6–7 |
| any | 19-rust-track | 7–8 projects: CSV→Parquet converter, URL health checker, TUI dashboard, bitcask KV store, toy interpreter | independent pace |
| any | 20-ts-track | Advanced type system: type-challenges progression, zod-validated SDK for a module-13-shaped API, contract-first monorepo capstone | 6–9 |
| any | 21-kubernetes | Manifests from zero → own Helm charts → ops/debugging → networking/state → Argo CD internals → optional operator on kopf; kind cluster | 20–25 + 5–7 optional |
| — | ci-meta | GitHub Actions CI for the sandbox itself: changed-module detection + service containers | 1 |

Start with SQL for Analytics (01), then prioritize SQL Optimization (02). Practice PostgreSQL Writes and Transactions (03) before Data Modeling. Continue with 04–07 for modeling, storage, and batch pipelines, then 08–11 for streaming and serving. Later modules cover application engineering, applied ML, and testing (12–17). Work through system design (18) alongside other modules. Rust (19), TypeScript (20), and Kubernetes (21) are independent tracks.

- Module 07's Spark task builds on concepts from 06 and runs Spark inside its own Airflow container. Its dbt task requires a running, seeded Postgres from module 02. [Module 07 prerequisites](07-pipelines-and-orchestration/README.md#cross-module-ties)
- Module 09 builds on module 08's streaming patterns. Each ships its own stack, with its own broker. [Module 09 prerequisites](09-cdc-debezium/README.md#cross-module-ties)

## Verification philosophy

- Checks are objective: pytest suites, validator scripts, or measurable metrics — never "does this look right to you."
- Structural checks are preferred over timing checks wherever possible: e.g. "the EXPLAIN plan must not contain `Seq Scan` on this table," or "the aggregate result must match the reference computation," rather than "this must run in under N ms."
- Where timing genuinely matters (query optimization, streaming throughput), a baseline script benchmarks the task on *your* machine first and later checks are expressed relative to that local baseline, not an absolute number.

## Continuous integration

Every module ships an unsolved stub with no reference solution, so a task validator failing is the expected starting state, not something CI can treat as red — it would never turn green until a human actually solved it. Instead, `ci-meta` (the repo's own CI, see `ci-meta/README.md`) detects which module a push or PR touched and asserts that module's *authoring contract*: the scaffold is intact, no solution has leaked, and python lock files are valid. For the modules whose `docker-compose.yml` is just Postgres/Redis/Mongo, it also boots those service containers and waits for them to reach healthy.

## k8s bonus levels

Modules **07**, **08**, and **14** (and optionally **06**) include an optional `k8s-bonus/` level: deploy that module's project to a local `kind`/`k3d` cluster using your own Helm chart, with HPA, PodDisruptionBudgets, and resource limits derived from what you actually measured earlier in the module.

Module **21-kubernetes** is the real k8s track — the bonus levels above stay as light exercises. Recommendation: complete module 21's Arc 1–2 (raw manifests, your own Helm chart) before attempting the k8s-bonus levels of 07/08/14.

## Toolkit track

A separate family of small, tool-fluency modules (3–6 single-evening tasks each, no capstones) about using tools well, as opposed to the main modules' engineering topics. **Dip in anytime, no prescribed order** — with one exception: do **t1's task 01** (project memory) early, since a good `AGENTS.md` improves every other task in the repo. These modules are non-Docker and use no host ports; each still ships its own `pyproject.toml` + `uv.lock` and objective validators.

| Module | One-liner | Est. evenings |
|---|---|---|
| t1-ai-assisted-engineering | Advanced Codex practice: project memory, custom subagents, hooks/guardrails, headless `codex exec --json` + CI, a hand-built MCP server, and reviewing plausible-but-flawed AI patches | 3–4 |
| t2-modern-python-toolchain | uv (project + tool management), ruff (lint + format), `mypy --strict`, pre-commit wiring, packaging an internal library with a src layout — every check runs the real tool | 2–3 |
| t3-cli-data-toolkit | Explore/fix data from the terminal: jq on nested JSON, ripgrep/fd fluency, the DuckDB CLI over Parquet/CSV, honest hyperfine micro-benchmarks, GNU parallel batch processing | 2–3 |
| t4-git-advanced | Beyond add/commit/push: interactive rebase cleanup, `git bisect` regression hunt, worktrees for parallel work, reflog rescue, and a commit-history policy writeup | 2–3 |

## Planned modules (second wave)

Not yet scheduled, one-liners only:

- **Network layer for scraping** — TLS fingerprinting (JA3), how anti-bot systems see clients, HTTP/1.1 vs HTTP/2 semantics, connection pooling internals, DNS, traffic analysis with mitmproxy.
- **Deep AI track** (after 14–15) — fine-tuning small models for extraction, building evals, local serving and inference optimization.
- **IaC / Terraform** — infrastructure as code, if/when work moves cloudward.

## Authoring documentation

Use the `$add-new-module` skill to design and add a module. [Skill instructions](.agents/skills/add-new-module/SKILL.md)

Course design and authoring status are in the [specification](docs/authoring/SPEC.md), [conventions](docs/authoring/CONVENTIONS.md), and [generation state](docs/authoring/GENERATION_STATE.md). Exercise completion is tracked in [learner progress](docs/PROGRESS.md).

Agent collaboration rules are in [AGENTS.md](AGENTS.md).
