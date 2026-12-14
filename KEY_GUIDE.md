# NEXTEST AI — API Keys & Configuration Guide

Everything you need to configure, in one place.

---

## Where keys go

**Only one file:** `.env` in the project root.

```
nextest-ai/
└── .env          ← PUT ALL KEYS HERE (copy from .env.example)
```

Keys are read by:
- `backend/src/services/aiService.js` via `process.env.*`
- `ai-engine/models/hf_client.py` via `os.getenv()`
- `docker-compose.yml` passes them into every container

**Never commit `.env` to git** — it is already in `.gitignore`.

---

## Step 1 — Copy the template

```bash
cp .env.example .env
```

---

## Step 2 — Choose ONE LLM provider and get a key

Set `LLM_PROVIDER=` to one of these:

### Option A — HuggingFace (recommended free start)

```env
LLM_PROVIDER=huggingface
HF_MODE=api
HF_TOKEN=hf_xxxxxxxxxxxxxxxxxxxx
HF_MODEL=Qwen/Qwen2.5-Coder-32B-Instruct
```

**Get your token:**
1. Go to https://huggingface.co/settings/tokens
2. Click **New token** → type: **Read**
3. Copy it into `HF_TOKEN=`

Free quota resets monthly. No credit card needed.

---

### Option B — OpenAI

```env
LLM_PROVIDER=openai
LLM_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxx
LLM_MODEL=gpt-4o-mini
```

**Get your key:**
1. Go to https://platform.openai.com/api-keys
2. Click **Create new secret key**
3. Copy it into `LLM_API_KEY=`

`gpt-4o-mini` costs ~$0.15 per million tokens — very cheap.

---

### Option C — Anthropic Claude

```env
LLM_PROVIDER=anthropic
LLM_API_KEY=sk-ant-xxxxxxxxxxxxxxxxxxxxxxxx
LLM_MODEL=claude-haiku-4-5-20251001
```

**Get your key:**
1. Go to https://console.anthropic.com/settings/keys
2. Click **Create Key**
3. Copy it into `LLM_API_KEY=`

---

### Option D — Ollama (100% free, no key, runs locally)

```env
LLM_PROVIDER=ollama
LLM_MODEL=llama3.2
```

**Setup (no key needed):**
```bash
# Install from https://ollama.com/download, then:
ollama pull llama3.2
ollama serve
```

---

### Option E — OpenRouter (200+ models, one key)

```env
LLM_PROVIDER=openai
LLM_API_KEY=sk-or-xxxxxxxxxxxxxxxxxxxxxxxx
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_MODEL=meta-llama/llama-3.2-3b-instruct:free
```

**Get your key:** https://openrouter.ai/keys
Many models are free tier on OpenRouter.

---

## Step 3 — Start (one connected portal)

**Easiest:**  
- **If the batch file doesn’t open the app:** Right‑click **`launch-portal.ps1`** → **Run with PowerShell**.  
- Or double‑click **`launch-portal.bat`**.  
Both start the full stack and open the UI at **http://localhost:5174**. If the browser doesn’t open, go to that URL manually.

Or manually:

```bash
# Docker (recommended) — one portal at http://localhost:5174
docker compose up -d --build
# Then open: http://localhost:5174

# Or local dev
cd backend  && npm install && npm run dev
cd frontend && npm install && npm run dev
cd ai-engine && pip install -r requirements.txt && uvicorn main:app --reload
```

---

## What each key does inside the app

| Variable | Used by | Purpose |
|---|---|---|
| `LLM_API_KEY` | `aiService.js` | Call OpenAI / Anthropic API |
| `HF_TOKEN` | `aiService.js`, `hf_client.py` | Call HuggingFace Inference API |
| `JWT_SECRET` | `middleware/auth.js` | Sign login tokens — must be random in prod |
| `AI_ENGINE_SECRET` | `main.py` verify header | Internal backend ↔ AI engine auth |
| `DB_PASS` | `db/connection.js` | PostgreSQL password |

---

## PentAGI-inspired agent memory — no extra key needed

The agent memory system (which recalls past test patterns across runs) uses only PostgreSQL — no external API needed. It stores plain text in the `agent_memories` table.

If you later want vector similarity search, swap to pgvector (already in `docker-compose.yml` as a comment).

---

## Verify AI model is working

The AI engine (ai-engine/) uses HuggingFace models. Verify the model before running pipelines:

```bash
# Option 1: Run verification script
cd ai-engine && python verify_model.py

# Option 2: Start AI engine and hit endpoints
cd ai-engine && uvicorn main:app --reload
# Then: GET http://localhost:8000/model/status   (config, no inference)
#       GET http://localhost:8000/model/verify   (runs minimal inference)
```

| Endpoint | Purpose |
|----------|---------|
| `GET /model/status` | Returns model config (HF_MODE, model name) — safe, no API call |
| `GET /model/verify` | Runs a minimal inference to confirm the model responds |

For `HF_MODE=api`: set `HF_TOKEN` in `.env`. For `HF_MODE=local`: first run may download the model (~14GB for 7B).

---

## Scenarios & scripts generation

The pipeline generates **test scenarios** and **test scripts** in two ways:

1. **AI Engine (preferred)** — When the stack runs with Docker, the backend calls the Python AI engine at `AI_ENGINE_URL` for scenario and script generation. Ensure:
   - `AI_ENGINE_URL` is set (e.g. `http://ai-engine:8000` in Docker).
   - `AI_ENGINE_SECRET` matches between backend and ai-engine (default `nextest-secret`).
   - The AI engine has a working model (`GET /model/verify` returns success).

2. **Backend LLM fallback** — If the AI engine is unavailable or returns no result, the backend uses `LLM_PROVIDER` (HuggingFace/OpenAI/Anthropic/Ollama) to generate scenarios/scripts, then falls back to built-in templates if the LLM fails.

So for **reliable scenario/script generation**: run the full stack (so the AI engine is up), set `HF_TOKEN` (for HF API mode) or use a local model, and use the portal to run the pipeline.

---

## Fine-tune the model for top performance

To make the AI **master** E2E test generation and deliver the best results for your stack, you can fine-tune it on your own examples. Everything is already set up under `ai-engine/finetuning/`.

### When to fine-tune

- You want **consistent JSON** (scenarios array, scripts map) with your schema.
- You want **your** coding style (e.g. specific Page Object patterns, selectors).
- You want better coverage of **your** app’s flows (login, checkout, etc.).

### Quick steps

1. **Build training data** (add your own examples in `ai-engine/finetuning/build_dataset.py` or scan existing tests):
   ```bash
   cd ai-engine
   python finetuning/build_dataset.py
   python finetuning/build_dataset.py --scan-tests /path/to/your/playwright-or-pytest-tests
   ```

2. **Run fine-tuning** (GPU recommended; CPU works with `--small-model`):
   ```bash
   python finetuning/finetune.py
   # Or on CPU:  python finetuning/finetune.py --small-model
   ```

3. **Use the fine-tuned model**:
   - Local: set `HF_MODE=local` and `HF_LOCAL_MODEL_PATH=./finetuning/output/final` in `.env` (or in ai-engine when running standalone).
   - Or push to HuggingFace and set `HF_API_MODEL=YOUR_USERNAME/nextest-ai-coder` with `HF_MODE=api`.

Full details, hardware notes, and Colab instructions: **`ai-engine/finetuning/README.md`**.

---

## Troubleshooting

| Error | Fix |
|---|---|
| `401 Unauthorized` | Wrong or expired `LLM_API_KEY` / `HF_TOKEN` |
| `402 Payment Required` (HuggingFace) | Monthly HF quota used up — switch `HF_MODE=local` or use another provider |
| `503 Model loading` (HuggingFace) | Model is cold-starting — retry in 20s or switch model |
| `ECONNREFUSED localhost:8000` | AI engine not running — `cd ai-engine && uvicorn main:app --reload` |
| `JWT malformed` | `JWT_SECRET` mismatch between restarts — keep it stable |
| Model returns empty / verification fails | Check `HF_TOKEN` (API mode) or GPU/RAM (local mode); run `python ai-engine/verify_model.py` |
| Scenarios/scripts not generating | Ensure full stack is up (backend + ai-engine); check backend logs for "AI Engine returned N scenarios"; ensure `AI_ENGINE_URL` and `AI_ENGINE_SECRET` are set in backend env |
