# Backend

Node 20 + Express API for NEXTEST AI: projects, auth, the generation pipeline, queued test
runs, selector healing, visual regression and reports. It also serves live status over
Socket.IO.

**Model:** configurable. Set `LLM_PROVIDER` to `huggingface` (Qwen, default), `openai`,
`anthropic` (Claude) or `ollama`. For scenario and script generation it first tries the
[AI engine](../ai-engine) (Qwen) when `AI_ENGINE_URL` is set, then this provider. Full flow
and defaults: [docs/MODELS.md](../docs/MODELS.md).

## Layout

| Path | Purpose |
|---|---|
| `src/index.js` | Server, routes, Socket.IO |
| `src/services/aiService.js` | **All LLM calls**; provider switch and AI-engine client |
| `src/services/pipelineService.js` | Explore, analyse, generate, run |
| `src/services/executorService.js` | Runs generated tests with Playwright |
| `src/services/visualRegressionService.js` | Baselines and pixel diffs |
| `src/services/requirementAnalyzerService.js` | Requirement text to scenarios |
| `src/routes/` | REST routes (`ai`, `heal`, `explore`, `pipeline`, `reports`, ...) |
| `src/db/` | PostgreSQL and Redis connections |

## Run

```bash
cp ../.env.example ../.env     # set provider and keys
npm install
npm run dev                    # http://localhost:3001
```

Needs PostgreSQL 15 and Redis 7 (`make up` in the repo root starts them).
