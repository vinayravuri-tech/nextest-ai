# -*- coding: utf-8 -*-
"""
NEXTEST AI — Google Colab Fine-Tuning Script
=============================================
Trains on AutomationFramework patterns so the model generates code
that matches your exact framework: com.example.automation package, DriverSetup
ThreadLocal, TestBase, BasePage with @FindBy + PageFactory, WaitUtils
FluentWait, ExtentManager, TestListener, AnnotationTransformer, RetryAnalyzer,
ExcelUtils POI, ConfigManager, tc_xx_001 naming, smoke/regression/sanity groups.

HOW TO USE:
  Runtime → Change runtime type → T4 GPU (free tier)
  Run cells top to bottom.
"""

# ═══════════════════════════════════════════════════════════════════════
# CELL 1 — Upload nextest-ai.zip
# ═══════════════════════════════════════════════════════════════════════
from google.colab import files
import zipfile, os

print("Upload nextest-ai.zip")
uploaded = files.upload()

zip_name = list(uploaded.keys())[0]
print(f"Unzipping {zip_name}...")
with zipfile.ZipFile(zip_name, 'r') as z:
    z.extractall('.')

# Find the extracted folder
candidates = [d for d in os.listdir('.') if os.path.isdir(d) and 'nextest' in d.lower()]
project_dir = candidates[0] if candidates else '.'
engine_dir = os.path.join(project_dir, 'ai-engine')
os.chdir(engine_dir)
print(f"Working directory: {os.getcwd()}")
print("Files:", os.listdir('finetuning'))

# ═══════════════════════════════════════════════════════════════════════
# CELL 2 — Install pinned dependencies (versions that work on Colab T4)
# ═══════════════════════════════════════════════════════════════════════
import subprocess

def run(cmd, check=True):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0 and check:
        print(f"WARN [{cmd[:40]}]: {r.stderr[:150]}")
    return r

print("Installing dependencies...")
run("pip install -q -U pip")
run("pip install -q -r requirements.txt")
# Pin exact versions that are stable together on T4
run("pip install -q 'transformers==4.44.0' 'trl==0.9.4' 'accelerate==0.33.0' 'peft==0.11.1'")
run("pip install -q 'bitsandbytes>=0.43.1' 'datasets>=2.20.0'")
print("✅ Dependencies ready")

# ═══════════════════════════════════════════════════════════════════════
# CELL 3 — HuggingFace login
# ═══════════════════════════════════════════════════════════════════════
from huggingface_hub import login
import os

# ╔═══════════════════════════════════════════════════════╗
# ║  REPLACE THIS WITH YOUR TOKEN                        ║
# ║  https://huggingface.co/settings/tokens              ║
# ╚═══════════════════════════════════════════════════════╝
HF_TOKEN = "hf_YOUR_TOKEN_HERE"   # ← replace

os.environ["HF_TOKEN"] = HF_TOKEN
login(HF_TOKEN, add_to_git_credential=False)
print("✅ HuggingFace login done")

# ═══════════════════════════════════════════════════════════════════════
# CELL 4 — Check GPU and pick model
# ═══════════════════════════════════════════════════════════════════════
import torch

if torch.cuda.is_available():
    gpu  = torch.cuda.get_device_name(0)
    vram = torch.cuda.get_device_properties(0).total_memory / 1e9
    print(f"✅ GPU: {gpu} | VRAM: {vram:.1f} GB")
    BASE_MODEL = "Qwen/Qwen2.5-Coder-7B-Instruct" if vram >= 8 else "Qwen/Qwen2.5-Coder-1.5B-Instruct"
else:
    print("⚠  No GPU — using 1.5B model")
    BASE_MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"

print(f"Model: {BASE_MODEL}")

# ═══════════════════════════════════════════════════════════════════════
# CELL 5 — Build dataset  (41 examples: 4 full-project + 14 AO + 13 per-layer + others)
# ═══════════════════════════════════════════════════════════════════════
result = subprocess.run(
    "python finetuning/build_dataset.py --output ./finetuning/data",
    shell=True, capture_output=True, text=True
)
print(result.stdout)
if result.returncode != 0:
    print("STDERR:", result.stderr[:300])

train_count = len(open("finetuning/data/train.jsonl").readlines())
eval_count  = len(open("finetuning/data/eval.jsonl").readlines())
print(f"✅ Dataset: {train_count} train | {eval_count} eval")

# ═══════════════════════════════════════════════════════════════════════
# CELL 6 — Fine-tune
#   Key settings:
#   --lora-r 32        better capacity for code (was 16)
#   --lora-alpha 64    always 2x lora-r
#   --max-seq-len 2048 full test files fit (was 1024)
#   --epochs 3         sweet spot — more = overfitting risk
# ═══════════════════════════════════════════════════════════════════════
cmd = (
    f"python finetuning/finetune.py "
    f"--base-model {BASE_MODEL} "
    f"--train-file ./finetuning/data/train.jsonl "
    f"--eval-file  ./finetuning/data/eval.jsonl "
    f"--output-dir ./finetuning/output "
    f"--epochs 3 "
    f"--lora-r 32 "
    f"--lora-alpha 64 "
    f"--max-seq-len 2048 "
    f"--lr 2e-4"
)
print(f"Running:\n{cmd}\n")

process = subprocess.Popen(
    cmd, shell=True, stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT, text=True
)
for line in process.stdout:
    print(line, end='')
process.wait()

if process.returncode == 0:
    print("\n✅ Training complete!")
else:
    print(f"\n❌ Training failed (exit {process.returncode})")

# ═══════════════════════════════════════════════════════════════════════
# CELL 7 — Quick inference test: verify AO framework style
# ═══════════════════════════════════════════════════════════════════════
from pathlib import Path

final_path = Path("./finetuning/output/final")
if final_path.exists():
    print("Loading fine-tuned model for inference test...\n")
    from transformers import AutoModelForCausalLM, AutoTokenizer, pipeline

    tok = AutoTokenizer.from_pretrained(str(final_path), trust_remote_code=True)
    mdl = AutoModelForCausalLM.from_pretrained(
        str(final_path),
        torch_dtype=torch.float16 if torch.cuda.is_available() else torch.float32,
        device_map="auto" if torch.cuda.is_available() else "cpu",
        trust_remote_code=True,
    )
    pipe = pipeline("text-generation", model=mdl, tokenizer=tok)

    # Test: ask for AO-style login page  
    test_prompt = [
        {"role": "system", "content":
            "You are NEXTEST AI, an expert QA automation engineer. "
            "When generating Selenium Java code always use the NEXTEST framework conventions: "
            "com.example.automation package, extend BasePage/TestBase, use @FindBy PageFactory locators, "
            "DriverSetup.getDriver(), ConfigManager, WaitUtils FluentWait, ExtentManager, TestListener."},
        {"role": "user", "content":
            "Write LoginPage.java for com.example.automation — "
            "use @FindBy for email, password, loginButton, errorMessage. "
            "Add enterEmail, enterPassword, clickLogin, loginWithValidCredentials methods."}
    ]

    result = pipe(test_prompt, max_new_tokens=600, temperature=0.2,
                  do_sample=True, return_full_text=False)
    output = result[0]["generated_text"]
    if isinstance(output, list):
        output = output[-1].get("content", "")

    print("=" * 55)
    print("MODEL OUTPUT (first 1200 chars):")
    print("=" * 55)
    print(output[:1200])

    # Check AO patterns in output
    framework_checks = [
        "com.example.automation",
        "@FindBy(",
        "extends BasePage",
        "WaitUtils",
        "ConfigManager",
    ]
    hits = sum(1 for c in framework_checks if c in output)
    print(f"\n{'='*55}")
    print(f"Framework pattern check: {hits}/{len(framework_checks)} patterns found in output")
    for c in framework_checks:
        print(f"  {'✅' if c in output else '❌'} {c}")
else:
    print("❌ Model output directory not found")

# ═══════════════════════════════════════════════════════════════════════
# CELL 8 — Download model
# ═══════════════════════════════════════════════════════════════════════
import tarfile
from google.colab import files

print("Packaging model...")
output_tgz = "nextest-finetuned-model.tgz"
with tarfile.open(output_tgz, "w:gz") as tar:
    tar.add("finetuning/output/final", arcname="final")

size_mb = os.path.getsize(output_tgz) / 1e6
print(f"Size: {size_mb:.0f} MB — downloading...")
files.download(output_tgz)

print("\n✅ Done! To use in NEXTEST, set in .env:")
print("   HF_MODE=local")
print("   HF_LOCAL_MODEL_PATH=/path/to/extracted/final")
