# Models and flows

This repo contains **two separate AI systems**. They use different models, different keys and
different config. This page is the single reference for which is which.

| System | Folder | Model family | Choose the model with |
|---|---|---|---|
| **NEXTEST** (web platform) | `frontend/`, `backend/`, `ai-engine/` | Qwen by default; OpenAI, Claude or Ollama optional | `LLM_PROVIDER`, `HF_MODE` |
| **APEX** (agent tool) | `apex/` | **Claude only** | `APEX_MODEL_*` |

<p align="center"><img src="assets/models-overview.svg" alt="Which model runs where" width="900"></p>

## 1. NEXTEST: how a request reaches a model

```mermaid
flowchart TD
    UI[Frontend] --> BE[Backend aiService]
    BE -->|1. if AI_ENGINE_URL is set| AE[AI engine<br/>FastAPI]
    AE --> QWEN[["Qwen2.5-Coder<br/>HF API 32B · local 7B · fine-tuned adapter"]]
    BE -->|2. engine unset or failed| PROV{LLM_PROVIDER}
    PROV --> HF[Hugging Face · Qwen / Mistral]
    PROV --> OAI[OpenAI]
    PROV --> ANT[Anthropic · Claude]
    PROV --> OLL[Ollama · local]
    BE -->|3. scripts only, all models failed| TPL[Built-in template suite<br/>no model]
```

Order of attempts for **scenario and script generation**:

1. **AI engine** (`ai-engine/`), when `AI_ENGINE_URL` is set. It always uses **Qwen**.
2. **The provider in `LLM_PROVIDER`**, called directly from the backend.
3. For scripts only: a deterministic template suite that needs no model.

Other backend features (codebase analysis, selector healing, requirement analysis, visual
comparison) call the backend's provider directly.

### Provider matrix (backend)

| `LLM_PROVIDER` | Default model | Key variable | Offline |
|---|---|---|---|
| `huggingface` (default) | `Qwen/Qwen2.5-Coder-32B-Instruct` (`HF_MODE=api`) | `HF_TOKEN` | Yes with `HF_MODE=local` |
| `openai` | `gpt-4o-mini` | `LLM_API_KEY` | No |
| `anthropic` | `claude-haiku-4-5-20251001` | `LLM_API_KEY` | No |
| `ollama` | whatever you pulled | none | Yes |

### AI engine (Qwen only)

| `HF_MODE` | Model | Needs |
|---|---|---|
| `api` | `Qwen/Qwen2.5-Coder-32B-Instruct` through Hugging Face | `HF_TOKEN` |
| `local` | `Qwen/Qwen2.5-Coder-7B-Instruct` | about 14 GB download, GPU recommended |
| `local` + `HF_LOCAL_MODEL_PATH` | your **fine-tuned** adapter | the adapter folder |

The AI engine has no Claude or OpenAI code. To use Claude in NEXTEST, leave `AI_ENGINE_URL`
empty and set `LLM_PROVIDER=anthropic`.

### Fine-tuning

Applies to **Qwen only**, in `ai-engine/finetuning/`. Claude and OpenAI models are used
as-is. See [`ai-engine/finetuning/README.md`](../ai-engine/finetuning/README.md).

## 2. APEX: Claude only

| Role | Default model | Override |
|---|---|---|
| Reasoning, bug analysis, Java generation, reports | `claude-sonnet-4-6` | `APEX_MODEL_SONNET` |
| Fast navigation decisions | `claude-haiku-4-5` | `APEX_MODEL_HAIKU` |
| Screenshot analysis (vision) | `claude-sonnet-4-6` | `APEX_MODEL_VISION` |

Needs `ANTHROPIC_API_KEY`. Verify it with `python -m apex.main doctor`; the
`anthropic_live` check makes a real call.

Optional extras, each skipped when its key is missing:

| Job | Service |
|---|---|
| Embeddings, speech-to-text | OpenAI |
| Voice output | ElevenLabs |
| Session-video analysis | Gemini |
| Local embeddings fallback | sentence-transformers (no key) |

## 3. Switching, at a glance

| I want | Set |
|---|---|
| Qwen through the hosted API | `LLM_PROVIDER=huggingface`, `HF_MODE=api`, `HF_TOKEN=...` |
| Qwen fully offline | `HF_MODE=local` |
| My fine-tuned Qwen | `HF_MODE=local`, `HF_LOCAL_MODEL_PATH=./ai-engine/finetuning/output/final` |
| Claude in NEXTEST | `LLM_PROVIDER=anthropic`, `LLM_API_KEY=...`, empty `AI_ENGINE_URL` |
| OpenAI in NEXTEST | `LLM_PROVIDER=openai`, `LLM_API_KEY=...`, empty `AI_ENGINE_URL` |
| A local model via Ollama | `LLM_PROVIDER=ollama` |
| Claude in APEX | `ANTHROPIC_API_KEY` in `apex/.env` (always on) |

> Model names above are the defaults in code at the time of writing. Check
> `backend/src/services/aiService.js`, `ai-engine/models/hf_client.py` and
> `apex/config.py` for the current values.
