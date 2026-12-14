# -*- coding: utf-8 -*-
# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║         NEXTEST AI — DEFINITIVE FINE-TUNING SCRIPT                         ║
# ║         Google Colab T4 GPU · QLoRA 4-bit · Qwen2.5-Coder-7B              ║
# ║                                                                              ║
# ║  WHAT THIS DOES:                                                             ║
# ║  Fine-tunes Qwen2.5-Coder on your Selenium Java automation framework so     ║
# ║  the model generates code that exactly matches your project structure:      ║
# ║    • Package names, base classes, imports, naming conventions               ║
# ║    • DriverManager/DriverSetup ThreadLocal pattern                          ║
# ║    • BasePage / BaseTest / TestBase extension                                ║
# ║    • By locators as private static final fields                              ║
# ║    • WaitUtils FluentWait patterns                                           ║
# ║    • ExtentReports, TestNGListener, RetryAnalyzer, AnnotationTransformer    ║
# ║    • ExcelUtils Apache POI data-driven patterns                              ║
# ║    • ConfigReader/ConfigManager properties loading                           ║
# ║    • Fluent page method chaining returning page objects                      ║
# ║    • Playwright JS/TS, Cypress, scenario JSON, self-healing selectors        ║
# ║                                                                              ║
# ║  HOW TO RUN:                                                                 ║
# ║  1. Open Google Colab: https://colab.research.google.com                    ║
# ║  2. Runtime → Change runtime type → T4 GPU                                  ║
# ║  3. New notebook → paste this file as one code cell (or run cell by cell)   ║
# ║  4. Run all cells top to bottom                                              ║
# ║  Expected time: ~45 min on T4 GPU                                            ║
# ╚══════════════════════════════════════════════════════════════════════════════╝

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CELL 1 ── UPLOAD nextest-ai.zip
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
from google.colab import files
import zipfile, os, sys

print("📁 Upload nextest-ai.zip from your outputs folder")
uploaded = files.upload()

zip_name = list(uploaded.keys())[0]
print(f"Unzipping {zip_name} ...")
with zipfile.ZipFile(zip_name, 'r') as z:
    z.extractall('.')

# Auto-detect project root
candidates = [d for d in os.listdir('.') if os.path.isdir(d) and 'nextest' in d.lower()]
project_dir = candidates[0] if candidates else '.'
engine_dir  = os.path.join(project_dir, 'ai-engine')
if not os.path.exists(engine_dir):
    engine_dir = project_dir   # fallback if structure differs
os.chdir(engine_dir)

print(f"✅ Working dir: {os.getcwd()}")
print(f"   Finetuning files: {os.listdir('finetuning')}")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CELL 2 ── INSTALL DEPENDENCIES (pinned versions — stable on Colab T4)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
import subprocess

def run(cmd, show=False):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if show or r.returncode != 0:
        out = (r.stdout + r.stderr).strip()
        if out: print(out[-400:])
    return r.returncode == 0

print("📦 Installing dependencies (this takes ~2 min) ...")

# Core
run("pip install -q -U pip setuptools wheel")

# Pin exact versions known to work together on T4/Colab
run("pip install -q 'torch>=2.1.0' --index-url https://download.pytorch.org/whl/cu121")
run("pip install -q "
    "'transformers==4.44.0' "
    "'trl==0.9.4' "
    "'peft==0.11.1' "
    "'accelerate==0.33.0' "
    "'bitsandbytes>=0.43.1' "
    "'datasets>=2.20.0' "
    "'huggingface_hub>=0.24.0'")

# Verify
import importlib
REQUIRED = ['torch','transformers','peft','trl','datasets','bitsandbytes','accelerate']
missing  = [p for p in REQUIRED if not importlib.util.find_spec(p)]
if missing:
    print(f"❌ Still missing: {missing}")
    sys.exit(1)

import torch
print(f"\n✅ Dependencies ready")
print(f"   torch        : {torch.__version__}")
print(f"   CUDA available: {torch.cuda.is_available()}")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CELL 3 ── HUGGINGFACE LOGIN
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
from huggingface_hub import login

# ╔══════════════════════════════════════════════════════╗
# ║  REPLACE WITH YOUR TOKEN                             ║
# ║  Get it: https://huggingface.co/settings/tokens     ║
# ║  Type: Read  (Write only needed for --push-to-hub)  ║
# ╚══════════════════════════════════════════════════════╝
HF_TOKEN = "hf_YOUR_TOKEN_HERE"    # ← REPLACE THIS

os.environ["HF_TOKEN"] = HF_TOKEN
login(HF_TOKEN, add_to_git_credential=False)
print("✅ HuggingFace login successful")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CELL 4 ── GPU CHECK + MODEL SELECTION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
import torch

if torch.cuda.is_available():
    gpu_name = torch.cuda.get_device_name(0)
    vram_gb  = torch.cuda.get_device_properties(0).total_memory / 1e9
    print(f"✅ GPU : {gpu_name}")
    print(f"   VRAM: {vram_gb:.1f} GB")

    if vram_gb >= 14:
        BASE_MODEL  = "Qwen/Qwen2.5-Coder-7B-Instruct"
        MAX_SEQ_LEN = 2048
        LORA_R      = 32
        LORA_ALPHA  = 64
        BATCH_SIZE  = 1
        GRAD_ACCUM  = 8
        print("   Strategy: 7B model, QLoRA 4-bit, seq=2048 — best quality")
    elif vram_gb >= 8:
        BASE_MODEL  = "Qwen/Qwen2.5-Coder-7B-Instruct"
        MAX_SEQ_LEN = 1536
        LORA_R      = 16
        LORA_ALPHA  = 32
        BATCH_SIZE  = 1
        GRAD_ACCUM  = 8
        print("   Strategy: 7B model, QLoRA 4-bit, seq=1536 — good quality")
    else:
        BASE_MODEL  = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
        MAX_SEQ_LEN = 1024
        LORA_R      = 16
        LORA_ALPHA  = 32
        BATCH_SIZE  = 2
        GRAD_ACCUM  = 4
        print("   Strategy: 1.5B model (VRAM < 8GB)")
else:
    print("⚠  No GPU detected — using 1.5B CPU mode (very slow)")
    BASE_MODEL  = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
    MAX_SEQ_LEN = 512
    LORA_R      = 8
    LORA_ALPHA  = 16
    BATCH_SIZE  = 1
    GRAD_ACCUM  = 4

EPOCHS   = 3
LR       = 2e-4
USE_4BIT = torch.cuda.is_available()

print(f"\n   Base model : {BASE_MODEL}")
print(f"   LoRA r/α   : {LORA_R}/{LORA_ALPHA}")
print(f"   Seq length : {MAX_SEQ_LEN}")
print(f"   Epochs     : {EPOCHS}")
print(f"   4-bit QLoRA: {USE_4BIT}")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CELL 5 ── BUILD TRAINING DATASET
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# The dataset is already baked into build_dataset.py + selenium_java_framework.py
# No external data needed. Covers:
#  • 4 full-project examples (complete multi-file Selenium Java projects)
#  • 13 per-layer examples (DriverManager, BaseTest, BasePage, Utils, Listeners etc.)
#  • Scenario JSON, Playwright, Cypress, self-healing selectors, codebase analysis

result = subprocess.run(
    "python finetuning/build_dataset.py --output ./finetuning/data",
    shell=True, capture_output=True, text=True, cwd=os.getcwd()
)
print(result.stdout)
if result.returncode != 0:
    print("STDERR:", result.stderr[:500])
    raise RuntimeError("Dataset build failed")

import json
train_lines = open("finetuning/data/train.jsonl").readlines()
eval_lines  = open("finetuning/data/eval.jsonl").readlines()
print(f"✅ Dataset ready:")
print(f"   train.jsonl : {len(train_lines)} examples")
print(f"   eval.jsonl  : {len(eval_lines)} examples")

# Show a sample so you can verify the training data looks correct
sample = json.loads(train_lines[0])["messages"]
print(f"\n── Sample example ──────────────────────────────────")
print(f"   USER (first 120 chars): {sample[1]['content'][:120]}")
print(f"   ASST (first 200 chars): {sample[2]['content'][:200]}")
print(f"────────────────────────────────────────────────────")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CELL 6 ── FINE-TUNE  (the main training loop)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
import json, logging
from pathlib import Path
from datasets import Dataset
from transformers import (
    AutoModelForCausalLM, AutoTokenizer,
    BitsAndBytesConfig, TrainingArguments,
)
from peft import LoraConfig, get_peft_model, TaskType, prepare_model_for_kbit_training
from trl import SFTTrainer

logging.basicConfig(level=logging.WARNING)   # suppress verbose HF logs

OUTPUT_DIR = Path("./finetuning/output")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
FINAL_DIR  = OUTPUT_DIR / "final"

print(f"\n{'='*62}")
print(f"  NEXTEST AI — Fine-Tuning")
print(f"  Model   : {BASE_MODEL}")
print(f"  Device  : {'CUDA (QLoRA 4-bit NF4)' if USE_4BIT else 'CPU (fp32)'}")
print(f"  LoRA    : r={LORA_R}, alpha={LORA_ALPHA}, target=all-linear")
print(f"  Seq len : {MAX_SEQ_LEN}")
print(f"  Epochs  : {EPOCHS}  |  LR: {LR}  |  eff-batch: {BATCH_SIZE*GRAD_ACCUM}")
print(f"{'='*62}\n")


# ── Step 1: Quantization config ──────────────────────────────────────────────
compute_dtype = torch.float16
bnb_cfg = None
if USE_4BIT:
    bnb_cfg = BitsAndBytesConfig(
        load_in_4bit              = True,
        bnb_4bit_quant_type       = "nf4",       # nf4 is better than fp4 for LLMs
        bnb_4bit_compute_dtype    = compute_dtype,
        bnb_4bit_use_double_quant = True,         # double quant saves extra VRAM
    )
    print("✅ QLoRA: 4-bit NF4 + double quantization enabled")


# ── Step 2: Tokenizer ────────────────────────────────────────────────────────
print(f"📥 Loading tokenizer: {BASE_MODEL} ...")
tokenizer = AutoTokenizer.from_pretrained(
    BASE_MODEL,
    token          = HF_TOKEN,
    trust_remote_code = True,
)
# Qwen2 uses <|endoftext|> as pad — this is correct
if not tokenizer.pad_token:
    tokenizer.pad_token = tokenizer.eos_token
tokenizer.padding_side = "right"   # MUST be right for SFTTrainer
print(f"   Vocab size   : {tokenizer.vocab_size:,}")
print(f"   Pad token    : {repr(tokenizer.pad_token)}")
print(f"   Chat template: {'✅' if tokenizer.chat_template else '❌ (will use manual fallback)'}")


# ── Step 3: Model ────────────────────────────────────────────────────────────
print(f"\n📥 Loading model: {BASE_MODEL} ...")
print("   (first run downloads ~14GB — subsequent runs use cache)")

model = AutoModelForCausalLM.from_pretrained(
    BASE_MODEL,
    quantization_config  = bnb_cfg,
    device_map           = "auto" if torch.cuda.is_available() else "cpu",
    torch_dtype          = compute_dtype if torch.cuda.is_available() else torch.float32,
    token                = HF_TOKEN,
    trust_remote_code    = True,
    attn_implementation  = "eager",  # change to "flash_attention_2" if supported
)
model.config.use_cache      = False   # required for gradient checkpointing
model.config.pretraining_tp = 1

# Prepare for k-bit training — adds cast hooks so LoRA grads flow correctly
if bnb_cfg:
    model = prepare_model_for_kbit_training(
        model,
        use_gradient_checkpointing=True
    )
    print("✅ Model prepared for k-bit training")


# ── Step 4: LoRA adapter ─────────────────────────────────────────────────────
lora_config = LoraConfig(
    r              = LORA_R,
    lora_alpha     = LORA_ALPHA,
    lora_dropout   = 0.05,
    bias           = "none",
    task_type      = TaskType.CAUSAL_LM,
    target_modules = "all-linear",   # targets all Q/K/V/O/FFN — best for code
)
model = get_peft_model(model, lora_config)
trainable, total = model.get_nb_trainable_parameters()
print(f"\n✅ LoRA adapter added")
print(f"   Trainable params : {trainable:,}  ({100*trainable/total:.2f}% of {total:,})")


# ── Step 5: Dataset ──────────────────────────────────────────────────────────
def load_jsonl(path):
    rows = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    return Dataset.from_list(rows)

def to_text(example):
    """
    Apply the model's native chat template so training format
    exactly matches inference format.
    If the model has no template, fall back to Qwen ChatML manually.
    """
    msgs = example.get("messages", [])
    try:
        text = tokenizer.apply_chat_template(
            msgs,
            tokenize              = False,
            add_generation_prompt = False,
        )
    except Exception:
        # Manual Qwen2 ChatML fallback
        text = ""
        for m in msgs:
            text += f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n"
    return {"text": text}

print("\n📊 Preparing datasets ...")
train_ds = load_jsonl("finetuning/data/train.jsonl").map(to_text, remove_columns=["messages"])
eval_ds  = load_jsonl("finetuning/data/eval.jsonl").map(to_text,  remove_columns=["messages"])
print(f"   Train: {len(train_ds)} examples")
print(f"   Eval : {len(eval_ds)} examples")

# Show one formatted sample — verify it looks right before training
sample_text = train_ds[0]["text"]
print(f"\n── Formatted sample (first 500 chars) ──────────────")
print(sample_text[:500])
print("────────────────────────────────────────────────────")


# ── Step 6: Training arguments ───────────────────────────────────────────────
has_bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()

training_args = TrainingArguments(
    output_dir                  = str(OUTPUT_DIR),

    # Epochs + batch
    num_train_epochs            = EPOCHS,
    per_device_train_batch_size = BATCH_SIZE,
    per_device_eval_batch_size  = BATCH_SIZE,
    gradient_accumulation_steps = GRAD_ACCUM,  # effective batch = BATCH*ACCUM
    gradient_checkpointing      = True,         # saves ~40% VRAM

    # Optimizer — paged_adamw_32bit is specifically designed for QLoRA
    optim                       = "paged_adamw_32bit",
    max_grad_norm               = 0.3,
    weight_decay                = 0.001,

    # Learning rate schedule
    learning_rate               = LR,
    warmup_ratio                = 0.05,
    lr_scheduler_type           = "cosine",     # cosine decay works best for code

    # Precision — bf16 if available (A100), else fp16 (T4)
    bf16                        = has_bf16,
    fp16                        = not has_bf16 and torch.cuda.is_available(),

    # Logging + saving
    logging_steps               = 5,
    save_steps                  = 25,
    eval_steps                  = 25,
    eval_strategy               = "steps",
    save_strategy               = "steps",
    save_total_limit            = 2,
    load_best_model_at_end      = True,
    metric_for_best_model       = "eval_loss",
    greater_is_better           = False,

    # Speed optimisations
    group_by_length             = True,    # batch similar-len seqs → faster
    dataloader_num_workers      = 2,

    # No external logging
    report_to                   = "none",

    # Distributed training
    ddp_find_unused_parameters  = False,
)

print(f"\n✅ Training args configured")
print(f"   Effective batch size : {BATCH_SIZE * GRAD_ACCUM}")
print(f"   Precision            : {'bf16' if has_bf16 else 'fp16' if torch.cuda.is_available() else 'fp32'}")
print(f"   Save every           : {training_args.save_steps} steps")


# ── Step 7: SFTTrainer ───────────────────────────────────────────────────────
trainer = SFTTrainer(
    model              = model,
    tokenizer          = tokenizer,
    args               = training_args,
    train_dataset      = train_ds,
    eval_dataset       = eval_ds,
    dataset_text_field = "text",
    max_seq_length     = MAX_SEQ_LEN,
    packing            = False,   # False = each example is independent, safer for code
)

print("\n✅ Trainer ready — starting training ...\n")
print("Progress appears below. Each step shows loss — watch it decrease.")
print("Expected total time: ~45 min on T4 GPU\n")

if torch.cuda.is_available():
    torch.cuda.empty_cache()

# ── Step 8: TRAIN ────────────────────────────────────────────────────────────
train_result = trainer.train()

# Print training summary
print(f"\n{'='*62}")
print(f"  ✅ Training complete!")
print(f"  Total steps    : {train_result.global_step}")
print(f"  Training loss  : {train_result.training_loss:.4f}")
print(f"  Runtime        : {train_result.metrics.get('train_runtime', 0)/60:.1f} min")
print(f"{'='*62}")


# ── Step 9: Save model ───────────────────────────────────────────────────────
print(f"\n💾 Saving model to {FINAL_DIR} ...")
trainer.save_model(str(FINAL_DIR))
tokenizer.save_pretrained(str(FINAL_DIR))

# Save training config for reproducibility
import dataclasses
config_log = {
    "base_model"   : BASE_MODEL,
    "lora_r"       : LORA_R,
    "lora_alpha"   : LORA_ALPHA,
    "max_seq_len"  : MAX_SEQ_LEN,
    "epochs"       : EPOCHS,
    "lr"           : LR,
    "train_examples": len(train_ds),
    "eval_examples" : len(eval_ds),
    "final_train_loss": train_result.training_loss,
}
(FINAL_DIR / "nextest_finetune_config.json").write_text(json.dumps(config_log, indent=2))
print("✅ Model + tokenizer + config saved")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CELL 7 ── INFERENCE TEST  (verify the model works before downloading)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
from transformers import AutoModelForCausalLM, AutoTokenizer, pipeline as hf_pipeline

print("\n🧪 Loading fine-tuned model for inference test ...")

# Free training memory first
del model, trainer
if torch.cuda.is_available():
    torch.cuda.empty_cache()

inf_tok = AutoTokenizer.from_pretrained(str(FINAL_DIR), trust_remote_code=True)
inf_mdl = AutoModelForCausalLM.from_pretrained(
    str(FINAL_DIR),
    torch_dtype  = torch.float16 if torch.cuda.is_available() else torch.float32,
    device_map   = "auto" if torch.cuda.is_available() else "cpu",
    trust_remote_code = True,
)
pipe = hf_pipeline("text-generation", model=inf_mdl, tokenizer=inf_tok)

SYSTEM_PROMPT = (
    "You are NEXTEST AI, an expert QA automation engineer. "
    "When generating Selenium Java code always use the NEXTEST framework conventions: "
    "extend BasePage/BaseTest, use DriverManager.getDriver(), By locators as private static final fields, "
    "TestNG annotations, ExtentReports, Log4j2, WaitUtils, ConfigReader. "
    "Always output clean, runnable code. When outputting JSON, return ONLY the JSON."
)

# ── Test 1: Selenium Java Page Object ────────────────────────────────────────
print("\n" + "="*62)
print("TEST 1: Selenium Java LoginPage Page Object")
print("="*62)

messages_1 = [
    {"role": "system",  "content": SYSTEM_PROMPT},
    {"role": "user",    "content":
        "Write LoginPage.java for a Selenium Java framework. "
        "Use private static final By locators for email, password, loginButton, errorMessage. "
        "Methods: navigate(), enterEmail(String), enterPassword(String), "
        "clickLogin(), loginAs(String email, String password) returning DashboardPage, "
        "isErrorDisplayed(), getErrorMessage(), isOnLoginPage(). "
        "Extend BasePage. Use WaitUtils. Log all actions with log.info()."},
]
r1 = pipe(messages_1, max_new_tokens=700, temperature=0.1, do_sample=True, return_full_text=False)
out1 = r1[0]["generated_text"]
if isinstance(out1, list): out1 = out1[-1].get("content","")
print(out1[:1800])

# Quality checks
checks_1 = [
    ("extends BasePage",              "extends BasePage"),
    ("private static final By",       "private static final By"),
    ("By.cssSelector",                "By.cssSelector or By.id"),
    ("waitForVisible",                "waitForVisible or wait.until"),
    ("log.info",                      "log.info logging"),
    ("DashboardPage",                 "returns DashboardPage"),
    ("return this",                   "fluent builder"),
]
print(f"\n── Quality checks ──────────────────────────────────")
score1 = 0
for snippet, desc in checks_1:
    found = snippet.lower() in out1.lower()
    score1 += int(found)
    print(f"  {'✅' if found else '❌'} {desc}")
print(f"Score: {score1}/{len(checks_1)}")


# ── Test 2: Scenario JSON ────────────────────────────────────────────────────
print("\n" + "="*62)
print("TEST 2: Scenario JSON generation")
print("="*62)

messages_2 = [
    {"role": "system", "content": SYSTEM_PROMPT},
    {"role": "user",   "content":
        "Generate E2E test scenarios for a checkout page with: "
        "shipping address form, payment card form, order review, and place order button. "
        "Return JSON only — array of TC objects with id, name, type, priority, steps, expectedResult, locators."},
]
r2 = pipe(messages_2, max_new_tokens=600, temperature=0.1, do_sample=True, return_full_text=False)
out2 = r2[0]["generated_text"]
if isinstance(out2, list): out2 = out2[-1].get("content","")
print(out2[:1000])

# Validate JSON
import re, json as _json
try:
    clean = re.sub(r"```json|```","", out2).strip()
    match = re.search(r"\[[\s\S]*\]", clean)
    if match:
        parsed = _json.loads(match.group(0))
        print(f"\n✅ Valid JSON — {len(parsed)} test cases generated")
        print(f"   First TC: {parsed[0].get('id')} — {parsed[0].get('name')}")
    else:
        print("⚠  No JSON array found in output")
except Exception as e:
    print(f"⚠  JSON parse warning: {e}")


# ── Test 3: Self-healing selector ────────────────────────────────────────────
print("\n" + "="*62)
print("TEST 3: Self-healing selector")
print("="*62)

messages_3 = [
    {"role": "system", "content": SYSTEM_PROMPT},
    {"role": "user",   "content":
        "Selector '#checkout-btn' broke. "
        "Current DOM: <button data-testid='place-order-btn' class='btn-primary btn-lg' type='submit'>Place Order</button>. "
        "Return JSON with: primary, confidence, reasoning, alternatives, recommendation."},
]
r3 = pipe(messages_3, max_new_tokens=200, temperature=0.1, do_sample=True, return_full_text=False)
out3 = r3[0]["generated_text"]
if isinstance(out3, list): out3 = out3[-1].get("content","")
print(out3)

try:
    clean3 = re.sub(r"```json|```","", out3).strip()
    match3 = re.search(r"\{[\s\S]*\}", clean3)
    if match3:
        parsed3 = _json.loads(match3.group(0))
        print(f"\n✅ Valid JSON — primary: {parsed3.get('primary')} | confidence: {parsed3.get('confidence')}")
except: pass


# ── Overall score ────────────────────────────────────────────────────────────
print(f"\n{'='*62}")
print(f"  INFERENCE TEST SUMMARY")
print(f"  Test 1 (Java POM) : {score1}/{len(checks_1)} patterns correct")
print(f"  Test 2 (JSON)     : {'✅ valid JSON' if 'parsed' in dir() else '⚠ check output'}")
print(f"  Test 3 (healing)  : {'✅ valid JSON' if 'parsed3' in dir() else '⚠ check output'}")
print(f"{'='*62}")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CELL 8 ── DOWNLOAD MODEL
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
import tarfile
from google.colab import files as colab_files

print("\n📦 Packaging model for download ...")
tgz_name = "nextest-finetuned-model.tgz"

with tarfile.open(tgz_name, "w:gz") as tar:
    tar.add(str(FINAL_DIR), arcname="final")

size_mb = os.path.getsize(tgz_name) / 1e6
print(f"   Package size : {size_mb:.0f} MB")
print(f"   Downloading  : {tgz_name}")
colab_files.download(tgz_name)

print(f"""
╔══════════════════════════════════════════════════════════╗
║  ✅ FINE-TUNING COMPLETE                                 ║
║                                                          ║
║  To use your model in NEXTEST:                           ║
║  1. Extract nextest-finetuned-model.tgz                  ║
║  2. In your .env file set:                               ║
║       HF_MODE=local                                      ║
║       HF_LOCAL_MODEL_PATH=/path/to/extracted/final       ║
║  3. docker compose up --build                            ║
║                                                          ║
║  The model will now generate Selenium Java code that     ║
║  matches your framework: BasePage, BaseTest,             ║
║  private static final By locators, TestNG, ExtentReport  ║
╚══════════════════════════════════════════════════════════╝
""")
