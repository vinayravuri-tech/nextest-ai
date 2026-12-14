# NEXTEST AI — Fine-Tuning Guide (100% Free, Local)

Fine-tune `Qwen2.5-Coder-7B-Instruct` on your own E2E testing data.
Everything runs on **your machine** — no cloud accounts, no API costs.

---

## How It Works

```
Your test files  ──┐
Curated examples ──┼──► build_dataset.py ──► train.jsonl
                      ↓
                   finetune.py  (QLoRA, local GPU/CPU)
                      ↓
                   ./output/final/   ← your custom model
                      ↓
                   HF_LOCAL_MODEL_PATH=./output/final python main.py
```

---

## Step 1 — Build Training Dataset

```bash
cd ai-engine

# Use built-in NEXTEST examples only:
python finetuning/build_dataset.py

# Also scan your existing test files (recommended!):
python finetuning/build_dataset.py --scan-tests /path/to/your/tests/
```

This creates `finetuning/data/train.jsonl` and `finetuning/data/eval.jsonl`.

### Full-context training (recommended)

To train the model so it is **aware of full context** (complete files, codebase, requirements), use no truncation when building the dataset and a larger sequence length when fine-tuning:

```bash
cd ai-engine

# Build dataset with full file content (no truncation):
python finetuning/build_dataset.py --full-context
# Or with automation repo:
python finetuning/build_full_dataset.py --full-context

# Fine-tune with long context (8192 or 16384 tokens; Qwen2.5-Coder supports 32K):
python finetuning/finetune.py --max-seq-len 8192
# For even longer context (needs more VRAM):
python finetuning/finetune.py --max-seq-len 16384
```

The inference pipeline (test generator) is configured to pass larger context (exploration data, flows, codebase) so the fine-tuned model can use it.

### Build full dataset (ai-engine + automation repo)

To merge built-in examples with **all Java/XML from the automation repo** into one train/eval set:

```bash
cd ai-engine
python finetuning/build_full_dataset.py
# Or point to automation explicitly:
python finetuning/build_full_dataset.py --automation-dir ../automation/AutomationFramework
# Full context (no truncation):
python finetuning/build_full_dataset.py --full-context
```

This overwrites `finetuning/data/train.jsonl` and `eval.jsonl` with a combined, de-duplicated set (many more examples for better fine-tuning).

---

## Step 2 — Download base model (once, for offline fine-tune)

If your network blocks Hugging Face or you want to run training without internet:

```bash
cd ai-engine

# Optional: set if you're behind corporate SSL/proxy
# $env:HF_DISABLE_SSL_VERIFY="1"

# Download 1.5B (small, CPU-friendly) into finetuning/models/
python finetuning/download_model.py

# Or download 7B for better quality (needs GPU):
# python finetuning/download_model.py --model 7B
```

Model is saved under `finetuning/models/Qwen2.5-Coder-1.5B-Instruct` (or 7B). Then run Step 3 with `--local-model` so training uses only local files.

---

## Step 3 — Fine-Tune

### Offline (using downloaded model):
```bash
cd ai-engine
python finetuning/finetune.py --local-model ./finetuning/models/Qwen2.5-Coder-1.5B-Instruct
```

### With a GPU (fast, ~30 mins on T4), online:
```bash
python finetuning/finetune.py
```

### On CPU only (slow but works), online:
```bash
# Use 1.5B model — fast enough on CPU
python finetuning/finetune.py --small-model

# Or force CPU with 7B (very slow, but possible):
python finetuning/finetune.py --no-4bit
```

### On Google Colab (free T4 GPU):
1. Open https://colab.research.google.com
2. Upload this `ai-engine/` folder
3. Runtime → Change runtime type → **T4 GPU**
4. Run the fine-tuning script

---

## Step 4 — Use Your Fine-Tuned Model

```bash
# Point NEXTEST to your fine-tuned model
export HF_MODE=local
export HF_LOCAL_MODEL_PATH=./finetuning/output/final
python main.py
```

Or in `.env`:
```env
HF_MODE=local
HF_LOCAL_MODEL_PATH=./finetuning/output/final
```

---

## Optional: Push to HuggingFace Hub (free)

Share your model or use it from any machine:

```bash
python finetuning/finetune.py \
  --push-to-hub \
  --hub-repo YOUR_USERNAME/nextest-ai-coder
```

Then use it anywhere:
```env
HF_MODE=api
HF_TOKEN=hf_your_token
HF_API_MODEL=YOUR_USERNAME/nextest-ai-coder
```

---

## Hardware Reference

| Setup | Model | Time | Cost |
|---|---|---|---|
| GPU 8GB VRAM (RTX 3070+) | 7B 4-bit | ~30 min | Free |
| GPU 4GB VRAM | 1.5B 4-bit | ~10 min | Free |
| CPU (16GB RAM) | 1.5B | ~2 hrs | Free |
| Google Colab free T4 | 7B 4-bit | ~45 min | Free |
| Google Colab Pro A100 | 32B 4-bit | ~45 min | ~$10 |

---

## Add More Training Examples

Edit `finetuning/build_dataset.py` and add to the `EXAMPLES` list:

```python
{
    "input": "Generate Playwright tests for our checkout page at /checkout",
    "output": """// your ideal output here
test('TC-001: ...', async ({ page }) => {
  ...
})"""
},
```

The more examples matching your specific app's patterns, selectors, and
coding style — the better the fine-tuned model will perform.
