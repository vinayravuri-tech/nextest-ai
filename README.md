<div align="center">

<img src="docs/assets/banner.svg" alt="NEXTEST AI" width="100%">

<br>

[![CI](https://img.shields.io/github/actions/workflow/status/vinayravuri-tech/nextest-ai/ci.yml?branch=main&style=for-the-badge&label=CI)](https://github.com/vinayravuri-tech/nextest-ai/actions/workflows/ci.yml)
![Node](https://img.shields.io/badge/Node-20%2B-339933?style=for-the-badge&logo=node.js&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?style=for-the-badge&logo=react&logoColor=black)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7-DC382D?style=for-the-badge&logo=redis&logoColor=white)

![Qwen](https://img.shields.io/badge/Qwen2.5--Coder-6366F1?style=flat-square)
![Claude](https://img.shields.io/badge/Claude-F97316?style=flat-square)
![OpenAI](https://img.shields.io/badge/OpenAI-412991?style=flat-square&logo=openai&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-000000?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)

[Quick start](#quick-start) · [Architecture](#architecture) · [Models](#which-model-runs-where) · [Fine-tuning](#fine-tuning-qwen) · [APEX](#apex-agent-tool) · [Contributing](CONTRIBUTING.md)

</div>

---

## About

NEXTEST AI reads your repository, understands its structure, and uses an LLM to generate
test scenarios and runnable test scripts that follow **your** conventions. It then runs
them, streams progress to a live dashboard, produces reports, and repairs broken
selectors when the UI changes.

It is built as three small services plus a database and a queue, and it works with a
hosted model, a local open-weight model, or a model you fine-tuned on your own tests.

## Import cases from your tool, raise a PR

Connect Azure DevOps / TFS, TestRail, or paste cases from any tool; NEXTEST AI learns your repo's conventions, writes the scripts to match, and opens a **draft pull request** (GitHub, GitLab or Azure DevOps Git). Open and extensible: add a provider by dropping in one file. See [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## Features

| Capability | What it does |
|---|---|
| **Codebase analysis** | Static and AST analysis of a repository to find components, routes and flows |
| **Scenario generation** | Turns the analysis, or a plain-language requirement, into test scenarios |
| **Script generation** | Writes executable test scripts in the style of your existing tests |
| **Continuation generation** | Extends an existing suite to cover branches it misses |
| **Self-healing selectors** | Re-discovers selectors when a locator breaks |
| **Visual regression** | Baselines screenshots and pixel-diffs them (`pixelmatch`) with AI comparison |
| **Requirement analysis** | Extracts testable scenarios from requirement text |
| **Live pipeline** | Queue-backed runs with real-time status over WebSockets |
| **Reporting** | Per-run reports and a project dashboard |
| **Provider-agnostic LLM** | Hugging Face (Qwen and others), OpenAI, Anthropic or local Ollama; switch with one env var |

## Architecture

```mermaid
flowchart LR
    UI["Frontend<br/>React + Vite"] -- REST / Socket.IO --> API["Backend API<br/>Node + Express"]
    API -- jobs --> Q[("Redis<br/>Bull queue")]
    API -- state --> DB[("PostgreSQL")]
    API -- /analyze /generate /heal --> AI["AI engine<br/>FastAPI"]
    AI --> LLM{{"LLM provider<br/>HF · OpenAI · Anthropic · Ollama · local Qwen"}}
    API -- runs tests --> EXE["Executor<br/>Playwright"]
```

| Service | Path | Stack | Default port |
|---|---|---|---|
| Frontend | [`frontend/`](frontend) | React 18, TypeScript, Vite, Tailwind, Zustand, Recharts | 5173 (dev), 5174 (Docker) |
| Backend | [`backend/`](backend) | Node 20, Express, Socket.IO, Bull, `pg`, `redis`, Playwright | 3001 |
| AI engine | [`ai-engine/`](ai-engine) | Python 3.11, FastAPI, Transformers, PEFT/TRL | 8000 |
| Database | [`database/`](database) | PostgreSQL 15 migrations | 5432 |
| Queue / cache | n/a | Redis 7 | 6379 |

## Repository layout

```
.
├── frontend/        React dashboard
├── backend/         REST API, pipeline, queue, executor, reports
├── ai-engine/       FastAPI service, generators, analyzers, Qwen fine-tuning
├── ai-training/     Export existing automation code to JSONL training data
├── database/        SQL migrations
├── scripts/         Setup and helper scripts
├── apex/     APEX, a standalone agent-driven test tool (see below)
├── docker-compose.yml        Full stack
├── docker-compose.dev.yml    Dev overrides
└── Makefile                  Common tasks (make help)
```

## Quick start

**Prerequisites:** Node 20+, Python 3.11+, Docker (recommended), and an LLM option from
[LLM providers](#llm-providers).

### Docker (everything)

```bash
cp .env.example .env        # add your LLM key / token and a strong JWT_SECRET
make up                     # postgres, redis, ai-engine, backend, frontend
make health                 # check all services
```

Open the dashboard at <http://localhost:5174>.

### Local development

```bash
cp .env.example .env
npm install                          # installs frontend + backend workspaces
npm run dev                          # frontend (5173) and backend (3001)

# in a second terminal
cd ai-engine
pip install -r requirements.txt
python main.py                       # AI engine on :8000
```

Open <http://localhost:5173>. Run `make help` for the other tasks (`logs`, `down`,
`reset`, `shell-backend`, `shell-ai`, `shell-db`).

## Configuration

Copy [`.env.example`](.env.example) to `.env`. The most important settings:

| Variable | Purpose | Example |
|---|---|---|
| `LLM_PROVIDER` | Which model backend to use | `huggingface` · `openai` · `anthropic` · `ollama` |
| `LLM_API_KEY`, `LLM_MODEL` | Key and model for OpenAI / Anthropic | `gpt-4o-mini` |
| `HF_MODE` | `api` (hosted) or `local` (offline) | `api` |
| `HF_TOKEN`, `HF_MODEL` | Hugging Face token and model | `Qwen/Qwen2.5-Coder-32B-Instruct` |
| `HF_LOCAL_MODEL_PATH` | Path to a fine-tuned model or adapter | `./ai-engine/finetuning/output/final` |
| `DATABASE_URL`, `REDIS_URL` | Data stores | see `.env.example` |
| `AI_ENGINE_URL` | Backend to AI engine | `http://localhost:8000` |
| `JWT_SECRET` | Signing key. **Change it for any real deployment** | n/a |

See [`KEY_GUIDE.md`](KEY_GUIDE.md) for how to get each key. Never commit `.env`.

## LLM providers

Switching providers needs no code change; set `LLM_PROVIDER` and restart.

| Provider | Models | Needs a key | Runs offline |
|---|---|---|---|
| `huggingface` (default) | Qwen2.5-Coder, Mistral, others | Token in `api` mode | Yes, in `local` mode |
| `openai` | `gpt-4o-mini` and others | Yes | No |
| `anthropic` | Claude models | Yes | No |
| `ollama` | Any local model | No | Yes |

## Which model runs where

The repo has two independent AI flows. They do not share a model or a key.

<p align="center"><img src="docs/assets/models-overview.svg" alt="Which model runs where" width="900"></p>

Full detail, switching recipes and the call order: **[docs/MODELS.md](docs/MODELS.md)**. Each folder also has its own README (`backend/`, `ai-engine/`, `frontend/`, `apex/`).

| Flow | Where | Models | Switchable? |
|---|---|---|---|
| **NEXTEST backend** | `backend/src/services/aiService.js` | Qwen2.5-Coder via Hugging Face (default), OpenAI (`gpt-4o-mini`), **Claude** (`claude-haiku-4-5`), or any Ollama model | Yes, `LLM_PROVIDER` |
| **NEXTEST AI engine** | `ai-engine/` (`models/hf_client.py`) | **Qwen only**: `Qwen2.5-Coder-32B` via the HF API, `Qwen2.5-Coder-7B` locally, or your fine-tuned adapter | `HF_MODE` = `api` or `local` |
| **APEX** | `apex/` | **Claude only**: Sonnet (`claude-sonnet-4-6`) for reasoning and code, Haiku (`claude-haiku-4-5`) for fast navigation, Sonnet vision for screenshots | Model names via `APEX_MODEL_*` |

APEX also uses optional services for specific jobs: OpenAI for embeddings and speech-to-text,
ElevenLabs for voice output, and Gemini for session-video analysis. Each is skipped if its
key is not set.

Fine-tuning applies to **Qwen only**. Claude models are used as-is through the API.

## AI engine API

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness |
| `POST` | `/analyze/codebase` | Summarise a repository |
| `POST` | `/analyze/ast` | AST analysis of source |
| `POST` | `/generate/scenarios` | Test scenarios |
| `POST` | `/generate/scripts` | Runnable test scripts |
| `POST` | `/generate/continuation` | Extend an existing suite |
| `POST` | `/heal/selectors` | Repair broken selectors |

## Fine-tuning (Qwen)

[`ai-engine/finetuning/`](ai-engine/finetuning) fine-tunes
**Qwen2.5-Coder-7B-Instruct** with QLoRA on your own automation code so generated tests
match your framework.

```bash
cd ai-engine
python finetuning/build_dataset.py --scan-tests /path/to/your/tests
python finetuning/finetune.py              # GPU; add --small-model for CPU
HF_MODE=local HF_LOCAL_MODEL_PATH=./finetuning/output/final python main.py
```

A Colab notebook-style script (`nextest_finetune_colab.py`) is included for a free T4 GPU.
Model weights and generated datasets are intentionally **not** committed.

> **Status:** the pipeline has been verified end to end with a very small smoke-test run
> only. Train on a real dataset and evaluate before relying on the adapter.

## APEX (agent tool)

[`apex/`](apex) is a separate Python tool that drives a browser with Claude
agents. It executes a test case, verifies each step with screenshots, analyses bugs,
generates a Java test, reviews it, and writes reports. It has its own
[README](apex/README.md) and `.env.example`.

## Project status

This is an actively developed project, not a finished product.

- Backend and AI engine syntax-check cleanly; the stack has not been load-tested.
- There is no automated test suite yet. Adding one is the top priority.
- Fine-tuning has only been smoke-tested (see above).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Secrets live in `.env` only and must never be
committed.

## License

MIT. See [LICENSE](LICENSE).
