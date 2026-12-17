# AI engine

Python 3.11 + FastAPI service that analyses code and generates test scenarios, scripts and
selector fixes.

**Model: Qwen only.** This service has no Claude or OpenAI code.

| `HF_MODE` | Model |
|---|---|
| `api` | `Qwen/Qwen2.5-Coder-32B-Instruct` via Hugging Face (`HF_TOKEN`) |
| `local` | `Qwen/Qwen2.5-Coder-7B-Instruct`, or your fine-tuned adapter via `HF_LOCAL_MODEL_PATH` |

To use Claude or OpenAI for NEXTEST, leave `AI_ENGINE_URL` empty in the backend and set
`LLM_PROVIDER` there. See [docs/MODELS.md](../docs/MODELS.md).

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness |
| `POST` | `/analyze/codebase` | Repository summary |
| `POST` | `/analyze/ast` | AST analysis |
| `POST` | `/generate/scenarios` | Test scenarios |
| `POST` | `/generate/scripts` | Test scripts |
| `POST` | `/generate/continuation` | Extend an existing suite |
| `POST` | `/heal/selectors` | Repair selectors |

## Layout

| Path | Purpose |
|---|---|
| `main.py` | FastAPI app |
| `models/hf_client.py` | **The only LLM client**: Hugging Face API or local Qwen |
| `generators/` | Scenario, script and continuation generators |
| `analyzers/` | Codebase and AST analysis |
| `finetuning/` | QLoRA fine-tuning of Qwen ([guide](finetuning/README.md)) |

## Run

```bash
pip install -r requirements.txt   # add requirements-local.txt for offline Qwen
python main.py        # http://localhost:8000
```
