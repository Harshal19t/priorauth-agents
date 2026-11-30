# 003. Build the project in Python on Cloudflare Workers

Status: Accepted
Date: 2026-11-30

## Context

The project began in TypeScript (Hono, Zod, Vitest). The author prefers
Python, and most AI engineering tooling and examples (Pydantic, FastAPI,
pytest) are Python-first. Only Day 1 existed
in TypeScript, so switching cost about an hour.

Cloudflare now supports Python Workers, including bindings to Workers AI,
D1 and Workflows. Python Workflows was documented as beta when this was
decided.

## Decision

Write the whole project in Python, deployed as a Python Worker with
`pywrangler` and managed with `uv`. Pydantic replaces Zod, pytest replaces
Vitest, and FastAPI may replace Hono if routing grows beyond a few paths.

Only `src/entry.py` imports the Cloudflare runtime. Agents, schemas and
rules live in the pure-Python `priorauth` package, so tests run on a normal
machine without the Workers runtime.

## Alternatives considered

- Stay in TypeScript, which is the best-documented path on Cloudflare.
  Rejected: the author prefers Python, and AI tooling is Python-first.
- Python with a different host (a container or a separate server).
  Rejected: it would give up the single-platform, free-tier setup.

## Consequences

Easier: standard Python AI tooling, Pydantic validation and pytest.

Harder: Workers runs Python on WebAssembly, so `threading` and
`multiprocessing` do not work and only pure-Python or Pyodide-supported
packages can be used. There are fewer examples for this exact stack, and
Python Workflows may still be beta.

Revisit if: Python Workflows blocks Day 4. The fallback is to orchestrate
the steps in plain Python inside the Worker and move to Workflows once it
is stable, recorded in a new ADR.
