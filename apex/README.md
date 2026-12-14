# APEX — Autonomous Product Experience Agent

> **Model: Claude only.** Sonnet (`claude-sonnet-4-6`) for reasoning, code and reports; Haiku
> (`claude-haiku-4-5`) for fast navigation; Sonnet vision for screenshots. Needs
> `ANTHROPIC_API_KEY`. APEX does **not** use Qwen. Qwen belongs to the NEXTEST platform in the
> parent repo. See [docs/MODELS.md](../docs/MODELS.md) for the full picture.

APEX reads test cases from Azure Test Plans (or a local fixture), executes them on a live web product, finds bugs with AI vision, generates production-quality TestNG Java scripts, raises Azure DevOps PRs, files bug tickets, and produces three audience-specific reports — plus an interactive HTML dashboard — all autonomously.

This repository is the **complete six-phase build** of the original APEX spec. Every agent in the spec is implemented; agents that need optional external services (OpenAI, Google, ElevenLabs, Azure DevOps, ChromaDB) **degrade gracefully** when those services aren't configured, so a single Anthropic API key is enough to demo the core pipeline end-to-end.

---

## Capabilities by phase

| Phase | Capability | Status |
| ----- | ---------- | ------ |
| 1 | Foundation — config, models, brain clients, prompt library, browser layer | ✅ |
| 2 | Navigator + Analyser + TFS read + Orchestrator + CLI | ✅ |
| 3 | CoderAgent (Java + AI review) + three audience reports + HTML dashboard | ✅ |
| 4 | MemoryAgent (Chroma + embeddings) + PredictorAgent (XGBoost) + HealerAgent + AdversaryAgent | ✅ |
| 5 | Azure DevOps write (TFS + Boards + Repos + PR) + Gemini video + Whisper + ElevenLabs + voice I/O | ✅ |
| 6 | APScheduler nightly runner + full CLI surface + this README | ✅ |

---

## Quick start (Anthropic key only)

```powershell
# 1. Virtualenv + install
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r apex\requirements.txt

# 2. Drop your key in
copy apex\.env.example apex\.env
notepad apex\.env       # set ANTHROPIC_API_KEY

# 3. Run the offline demo
python -m apex.main run --testcase TC-DEMO
```

That run exercises the full Phase 1–3 pipeline (navigation, vision verdicts, exploratory ideas, deep bug analysis, Java generation, AI code review, three reports, HTML dashboard). With only an Anthropic key, Phase 4 memory and Phase 5 integrations are skipped silently.

---

## Layered architecture

```
apex/
├── main.py                       CLI entry point (run / suite / predict / redteam / ask / voice / schedule)
├── config.py                     Typed settings, multi-location .env discovery
├── orchestrator/
│   └── apex_orchestrator.py      Master coordinator — wires every agent together
├── agents/
│   ├── navigator_agent.py        Selenium driver via AI navigation decisions
│   ├── analyser_agent.py         Vision-based deep bug analysis
│   ├── coder_agent.py            Convention learning → Java generation → AI review
│   ├── reporter_agent.py         3 audience reports in parallel + HTML dashboard
│   ├── memory_agent.py           Chroma-backed run/bug memory + Q&A
│   ├── predictor_agent.py        XGBoost failure prediction + plain-English explanation
│   ├── healer_agent.py           Vision-driven selector healing
│   ├── adversary_agent.py        Bounded red-team probes (safety interlock built in)
│   └── integrator_agent.py       All Azure DevOps interactions (read + write)
├── brain/
│   ├── claude_sonnet.py          Reasoning / code gen / reports
│   ├── claude_haiku.py           Fast navigation decisions
│   ├── claude_vision.py          Multimodal screenshot analysis
│   ├── prompt_library.py         All 15 system prompts
│   ├── predictor_model.py        XGBoost classifier + synthetic-data trainer + observation log
│   ├── openai_embeddings.py      text-embedding-3-small client
│   ├── openai_whisper.py         Speech-to-text
│   ├── elevenlabs_voice.py       Text-to-speech
│   └── gemini_video.py           Full-session video analysis
├── memory/
│   ├── embedding_client.py       Provider chain: OpenAI → sentence-transformers → none
│   └── chroma_store.py           Persistent vector store (apex_runs + apex_bugs collections)
├── codegen/
│   ├── convention_learner.py     Sonnet pass over Java samples → conventions doc
│   ├── script_generator.py       JAVA_GENERATION prompt + post-processing
│   ├── code_reviewer.py          Deterministic + AI review
│   └── samples/                  Bundled BaseTest + LeaseRenewalTest (sample style)
├── reporting/
│   ├── leadership_report.py      Exec audience
│   ├── engineering_report.py     Technical audience
│   ├── product_report.py         PM/UX audience
│   └── html_builder.py           6-tab dark dashboard, single self-contained HTML
├── browser/
│   ├── apex_driver.py            Chrome WebDriver factory
│   ├── screen_capture.py         Per-step screenshots + session video
│   └── smart_locator.py          Selector resolution + vision fallback
├── ado/
│   ├── test_plans_client.py      Test case + suite reads
│   ├── boards_client.py          Bug work-item creation + screenshot attachment
│   ├── repos_client.py           Branch creation + file commit
│   └── pr_client.py              PR creation + AI review thread
├── voice/
│   ├── voice_input.py            Mic capture → Whisper
│   └── voice_output.py           Sonnet briefing → ElevenLabs/gTTS
├── scheduler/
│   └── nightly_runner.py         APScheduler cron job over fixtures/nightly.json
├── models/                       Six dataclasses (TestCase, ExecutionStep, BugFinding, ApexRunResult, …)
├── utils/                        Logging, retry, file helpers
├── fixtures/                     Local TestCase fixtures + nightly target list
└── output/
    ├── reports/                  Run JSONs + HTML dashboards
    ├── screenshots/              Per-session per-step PNGs
    ├── videos/                   Session MP4s
    ├── generated/                Generated Java scripts
    ├── models/                   XGBoost predictor + observation log
    └── logs/                     Rotating apex.log
```

---

## CLI surface

| Command | Description |
| ------- | ----------- |
| `run --testcase TC-XXXX`             | Execute a fixture or Azure test case end-to-end. |
| `run --goal "..."`                    | Synthesise a TestCase from English, then execute. |
| `run --with-adversary --testcase TC`  | Adds parallel AdversaryAgent (refused on prod URL or without interlock). |
| `suite --plan ID --suite ID`          | Run every test case in an Azure suite. Requires Azure. |
| `predict --testcase TC`               | XGBoost failure probability + plain-English explanation. |
| `redteam --testcase TC --i-understand`| Run as adversary-only. Refuses if URL contains `prod`. |
| `schedule`                            | Start the APScheduler nightly cron loop. |
| `schedule --once`                     | Run the configured nightly targets immediately. |
| `ask "..."`                           | Natural-language Q&A over historical runs (MemoryAgent). |
| `voice`                               | Speak a goal; Whisper transcribes; orchestrator runs it. |

---

## Spec deviations

Two directories were renamed to avoid Python import shadowing:
- `selenium/` → `browser/` (would shadow the installed Selenium SDK)
- `azure/` → `ado/`        (would shadow the `azure-devops` SDK)

All other names match the spec.

---

## Corporate-network notes

APEX is designed for on-prem Azure DevOps Server (for example `tfs.example.com`) and a web product under test (for example `app.example.com`). Two friction points you'll hit on a tight enterprise network:

### 1. Hugging Face is often blocked

The local sentence-transformers embedder (used for memory + RAG when no `OPENAI_API_KEY` is set) tries to refresh model metadata from `huggingface.co` on each cold-start. On a network that blocks HF, this surfaces as `SSL: CERTIFICATE_VERIFY_FAILED` or `Connection forcibly closed`. The model itself is cached locally after the first successful download, so the simple fix is:

```powershell
$env:HF_HUB_OFFLINE = "1"
python -m apex.main run --testcase 1001
```

Or set it permanently in `apex/.env`:
```
HF_HUB_OFFLINE=1
```

### 2. Azure DevOps Server (TFS on-prem) vs Services (cloud)

If your test plans live at `https://tfs.<company>.com/tfs/<collection>/<project>/...` rather than `https://dev.azure.com/<org>/<project>/...`, you're on Azure DevOps Server. Configure it like so in `.env`:

```
AZURE_ORG=                # leave blank for on-prem
AZURE_BASE_URL=https://tfs.<company>.com/tfs/<collection>
AZURE_PROJECT=<project name>
AZURE_PAT=<your PAT>
AZURE_API_VERSION=7.1     # try 7.0 or 6.0 if you see HTTP 404 on endpoints
```

### 3. PAT scopes

For full integration (TFS read + bug filing + PR raising), your PAT needs:
- **Work Items: Read & write**       — for bug filing + test-case comment posting
- **Code: Read & write**             — for branch creation + commit + PR raising
- **Test Plans: Read**               — for fetching test cases from suites

A read-only PAT will let APEX execute and generate Java but every TFS write returns 401. Errors are categorised in logs so the failure mode is clear.

### 4. Internal CA bundle

If your TFS endpoint uses a certificate signed by an internal corporate CA, set:
```
REQUESTS_CA_BUNDLE=C:/path/to/corporate-ca-bundle.pem
```
APEX uses `requests` for all ADO calls and will honour this.

---

## Operator runbook (daily production use)

### Before first run

1. **Configure `apex/.env`** (see `.env.example`):
   - `ANTHROPIC_API_KEY` (required)
   - `APEX_LOCAL_REPO_PATH` (your `*Test.java` + `*Page.java` source repo)
   - `APEX_PRODUCT_URL` + `APEX_USERNAME` + `APEX_PASSWORD` (non-prod env)
   - `AZURE_BASE_URL` + `AZURE_PROJECT` + `AZURE_PAT` (for TFS read/write)
   - `HF_HUB_OFFLINE=1` if your network blocks Hugging Face
2. **Build indexes once**: `python -m apex.main index`
   - Indexes both `*Test.java` (RAG) and `*Page.java` (POM-aware)
   - Takes ~2–3 min for ~700 Java files
3. **Verify PAT scopes** — must include `Work Items: Read & write` and (for PR raising) `Code: Read & write`. Without these, every write op returns HTTP 401 and APEX logs a clear diagnostic.

### Per nightly run

```powershell
# Optional: pre-warm to avoid first-run cold-start latency
python -m apex.main warmup

# Single test case from TFS
python -m apex.main run --testcase 1001

# Whole TFS suite
python -m apex.main suite --plan 281026 --suite 1314469

# Or via the scheduler (APScheduler nightly cron)
python -m apex.main schedule --once
```

### What APEX produces per run

```
apex/output/reports/APEX-<session>.json   ← machine-readable run record
apex/output/reports/APEX-<session>.html   ← interactive 6-tab dashboard (~30-60 MB)
apex/output/screenshots/APEX-<session>/   ← per-step screenshots (~2 MB each)
apex/output/videos/APEX-<session>.mp4     ← session recording
apex/output/generated/Apex<Module><Scenario>Test.java   ← TestNG class using your real PO classes
apex/output/logs/apex.log                 ← rotating log file
```

### How to interpret a run result

| Step state | Meaning | Action |
|------------|---------|--------|
| **PASS** | Vision verdict + no error + state changed as expected | None — test moved forward |
| **PASS HEALED RECOVERED** | Original selector broke; APEX picked a replacement, re-clicked, and post-state vision verified the page transitioned | Investigate which `@FindBy` needs updating in your team's Page Object |
| **FAIL (no heal)** | Locator never resolved AND vision couldn't bridge the gap | Add a fixture or update the test description; likely product-flow ambiguity |
| **FAIL HEALED RECOVERED** | APEX clicked SOMETHING via a healed selector but the page state never reached the expected outcome — even after 3 reflective retries | A real navigation issue (e.g. Angular routerLink edge case, in-pane scroll required, framework-specific click handler). Read the agent's reflection in the run JSON to understand what it tried. |

### When to trust the generated Java

The Java file in `output/generated/` is always written. Trust signal hierarchy:
- **Code-review confidence 90%+ + all steps PASS** → safe to PR with light review
- **Code-review confidence 70-90% + some steps healed** → review the healed selectors; the @FindBy locators may have drifted in production
- **Code-review confidence < 70% OR any step failed** → treat as a draft; review the run dashboard for what APEX could NOT verify

### Memory + indexes maintenance

- **`apex index`** weekly (or via cron after every merge to the automation repo) — keeps PO + test RAG fresh
- **`apex index --force`** when you've materially restructured Page Objects — re-embeds everything
- **`apex ask "..."`** — natural-language queries over historical runs (works once `chromadb` + an embedder are installed)
- The XGBoost predictor model in `apex/output/models/predictor.joblib` retrains automatically every 25 real-run observations

### Cost calibration

| Run shape | Approx Anthropic spend |
|-----------|------------------------|
| All steps PASS clean (no heal, no reflect) | $0.30–$0.50 |
| Steps with heal but successful recovery | $0.50–$0.80 |
| Steps requiring reflective retry (3 attempts each) | $1.50–$3.00 |
| Nightly suite of 30 typical tests | $15–$30 |

Prompt caching on the system prompt cuts repeated-call cost ~70% (active within a 5-min window).

### When APEX bug-files in TFS

After fixing the PAT scopes:
- Every analysed BugFinding becomes a **Bug** work item in Azure Boards
- Linked to the originating Test Case via `System.LinkTypes.Related`
- Screenshot evidence attached
- Severity mapped: CRITICAL → "1 - Critical", HIGH → "2 - High", etc.
- Tagged `apex-generated` so your team can filter

### When APEX raises a PR

If `AZURE_REPO_NAME` is set and the PAT has Code read/write:
- Branch named `apex/<tc-id>-<slug>-<sid>`
- Single commit with the generated Java under `src/test/java/com/example/automation/tests/apex/`
- PR opened against `AZURE_TARGET_BRANCH` (default `main`)
- AI review summary posted as the first thread on the PR
- Label `apex-generated` applied

### Safety: AdversaryAgent

Never runs by default. To enable:
1. Confirm target URL is NON-production (no `prod` substring)
2. Set `APEX_ADVERSARY_ALLOWED=true` in `.env`
3. Pass `--i-understand` on the CLI

If either condition fails, the agent raises `AdversaryRefused` at construction time — fail-closed.

---

## What every agent does when the dependency is missing

APEX is designed so a partially-configured environment still produces useful output:

| Missing | Effect |
| ------- | ------ |
| `OPENAI_API_KEY`              | MemoryAgent falls back to local `sentence-transformers/all-MiniLM-L6-v2`; if that's also absent, memory + `apex ask` become no-ops. Voice input is disabled. |
| `GOOGLE_API_KEY`              | GeminiVideoClient.available is False; full-session video analysis is skipped. |
| `ELEVENLABS_API_KEY`          | VoiceOutput falls back to gTTS, then to `print`. |
| `AZURE_*`                     | TFS update / bug filing / PR creation are silent no-ops; test cases load from local fixtures. |
| `chromadb` not installed      | MemoryAgent.available = False. Search/store become no-ops. |
| `xgboost` not installed       | PredictorAgent returns probability=0.0, band=UNKNOWN. |
| `pyaudio` not installed       | `apex voice` exits with a clear instruction; rest of APEX unaffected. |
| `apscheduler` not installed   | `apex schedule` raises a clear error; `apex schedule --once` works without scheduling. |

The CLI never silently uses a degraded path without logging it.

---

## Adversary safety interlock

`AdversaryAgent` runs SQLi/XSS/boundary/race probes against form fields. It refuses to run unless **all** of the following are true:

1. `APEX_PRODUCT_URL` does **not** contain `prod` (case-insensitive; `preprod`/`non-prod` are allowed).
2. `APEX_ADVERSARY_ALLOWED=true` in `.env`.
3. The CLI was invoked with `--i-understand` (or the orchestrator's `adversary_acknowledged=True`).

The agent never submits forms unless `submit_forms=True` is passed explicitly. Probes are bounded (≤8 input fields per page, ≤10 sequential clicks for race tests) and never use destructive verbs.

---

## Cost notes

Per-run Anthropic spend on the TC-DEMO scale:

- Phase 1+2 only: ~$0.10–0.20
- + Phase 3 (code-gen + 3 reports): ~$0.20–0.40
- + Phase 4 (memory synthesis + predictor explanation): ~$0.22–0.45
- + Phase 5 (voice briefing + Gemini video, OpenAI/Google billed separately if used)

Real-product runs with longer flows scale linearly with step count. The code review step is the largest single Sonnet call (~6K output tokens).

---

## Smoke test

Syntax-only sanity:

```powershell
python -m compileall apex
```

Full structural dry-run (no API calls; verifies post-processing, reviewer rules, markdown converter, dashboard render, etc.):

```powershell
# See the test snippets at the bottom of each Phase checkpoint in the build history.
```
