"""
NEXTEST AI — Local Fine-Tuning Script (100% Free)
==================================================
Uses QLoRA (4-bit quantization) + HuggingFace TRL SFTTrainer.
Runs entirely on YOUR machine — no cloud, no cost, no API limits.

Hardware requirements:
  GPU (recommended): 8GB+ VRAM for 7B model with 4-bit
  CPU (slow but works): 16GB+ RAM, use 1.5B model

Steps:
  1. Build dataset:   python finetuning/build_dataset.py
  2. Fine-tune:       python finetuning/finetune.py
  3. Use your model:  HF_LOCAL_MODEL_PATH=./finetuning/output/final python main.py
"""
import os, json, argparse, logging
import ssl
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def _configure_network_trust():
    """
    Corporate environments often MITM TLS with a custom root CA, causing:
      SSL: CERTIFICATE_VERIFY_FAILED (self-signed certificate in chain)

    Supported options (set via environment variables):
      - SSL_CERT_FILE / REQUESTS_CA_BUNDLE: path to corporate CA bundle (recommended)
      - HF_DISABLE_SSL_VERIFY=1: last-resort workaround (disables TLS verification for HF downloads)
      - HTTPS_PROXY / HTTP_PROXY / NO_PROXY: proxy support (used by requests/httpx)

    Note: Disabling TLS verification is insecure; only use it if your environment requires it.
    """
    disable = os.getenv("HF_DISABLE_SSL_VERIFY", "").strip().lower() in {"1", "true", "yes"}
    if disable:
        # huggingface_hub honors this env var; we also patch ssl context for any underlying calls.
        os.environ["HF_HUB_DISABLE_SSL_VERIFICATION"] = "1"
        try:
            ssl._create_default_https_context = ssl._create_unverified_context  # type: ignore[attr-defined]
        except Exception:
            pass


@dataclass
class Config:
    # 7B = good quality, needs 8GB VRAM (4-bit) or 16GB RAM (CPU)
    # 1.5B = fast, works on any machine with 4GB RAM
    base_model:        str   = "Qwen/Qwen2.5-Coder-7B-Instruct"
    local_model_path:  Optional[str] = None  # e.g. ./finetuning/models/Qwen2.5-Coder-1.5B-Instruct
    train_file:        str   = "./finetuning/data/train.jsonl"
    eval_file:    str   = "./finetuning/data/eval.jsonl"
    output_dir:   str   = "./finetuning/output"
    epochs:       int   = 3
    batch_size:   int   = 1
    grad_accum:   int   = 8        # effective batch = 8
    lr:           float = 2e-4
    max_seq_len:  int   = 8192    # full-context: 8192 or 16384 (Qwen2.5-Coder supports 32K)
    lora_r:       int   = 16
    lora_alpha:   int   = 32
    use_4bit:     bool  = True
    push_to_hub:  bool  = False
    hub_repo:     Optional[str] = None


def load_jsonl(path):
    from datasets import Dataset
    rows = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    return Dataset.from_list(rows)


def format_example(ex, tokenizer):
    msgs = ex.get("messages", [])
    try:
        text = tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=False)
    except Exception:
        text = "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in msgs)
    return {"text": text}


def main(cfg: Config):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, TrainingArguments
    from peft import LoraConfig, get_peft_model, TaskType
    from trl import SFTTrainer

    _configure_network_trust()

    hf_token = os.getenv("HF_TOKEN", "")
    has_gpu  = torch.cuda.is_available()
    device   = "cuda" if has_gpu else "cpu"

    print(f"\n{'='*55}")
    print("  NEXTEST AI - Fine-Tuning (Free, Local)")
    print(f"  Model:  {cfg.base_model}")
    print(f"  Device: {device.upper()} {'(QLoRA 4-bit)' if has_gpu and cfg.use_4bit else '(fp32)'}")
    print(f"{'='*55}\n")

    if device == "cpu":
        print("WARNING: No GPU - this will be slow. Consider:")
        print("   - Google Colab free tier (T4 GPU)")
        print("   - Using smaller model: Qwen/Qwen2.5-Coder-1.5B-Instruct\n")

    # Quantization
    bnb = None
    if cfg.use_4bit and has_gpu:
        bnb = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_use_double_quant=True,
        )

    # Load model + tokenizer (use local path when set — no network during finetune)
    load_from_local = getattr(cfg, "local_model_path", None) and Path(cfg.local_model_path).exists()
    model_path = cfg.local_model_path if load_from_local else cfg.base_model
    if load_from_local:
        print(f"Loading from local model (no network): {model_path}")
    else:
        print(f"Loading {model_path} ...")

    tokenizer = AutoTokenizer.from_pretrained(
        model_path,
        token=hf_token or None,
        trust_remote_code=True,
        local_files_only=load_from_local,
    )
    if not tokenizer.pad_token:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        model_path,
        quantization_config=bnb,
        device_map="auto" if has_gpu else "cpu",
        torch_dtype=torch.float16 if has_gpu else torch.float32,
        token=hf_token or None,
        trust_remote_code=True,
        local_files_only=load_from_local,
    )
    model.config.use_cache = False

    # LoRA
    lora_cfg = LoraConfig(
        r=cfg.lora_r, lora_alpha=cfg.lora_alpha, lora_dropout=0.05,
        bias="none", task_type=TaskType.CAUSAL_LM, target_modules="all-linear",
    )
    model = get_peft_model(model, lora_cfg)
    model.print_trainable_parameters()

    # Dataset
    print(f"\nLoading dataset ...")
    train_ds = load_jsonl(cfg.train_file).map(lambda x: format_example(x, tokenizer))
    eval_ds  = load_jsonl(cfg.eval_file ).map(lambda x: format_example(x, tokenizer))
    print(f"   Train: {len(train_ds)} | Eval: {len(eval_ds)}")

    # Training
    out = Path(cfg.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # Older Transformers/TRL versions on this machine don't support
    # some of the newer training arguments (like evaluation_strategy).
    # Keep the config minimal and compatible.
    args = TrainingArguments(
        output_dir=str(out),
        num_train_epochs=cfg.epochs,
        per_device_train_batch_size=cfg.batch_size,
        gradient_accumulation_steps=cfg.grad_accum,
        learning_rate=cfg.lr,
        warmup_ratio=0.05,
        lr_scheduler_type="cosine",
        bf16=has_gpu,
        logging_steps=5,
        save_steps=50,
        save_total_limit=2,
        report_to="none",
        push_to_hub=cfg.push_to_hub,
        hub_model_id=cfg.hub_repo,
        hub_token=hf_token or None,
    )

    # TRL SFTTrainer signature varies by version; use a minimal, compatible set
    trainer = SFTTrainer(
        model=model,
        args=args,
        train_dataset=train_ds,
        eval_dataset=eval_ds,
    )

    print("\nTraining started ...\n")
    trainer.train()

    final = out / "final"
    trainer.save_model(str(final))
    tokenizer.save_pretrained(str(final))

    if cfg.push_to_hub and hf_token:
        trainer.push_to_hub(commit_message="NEXTEST AI fine-tuned on E2E testing")
        print(f"\nPushed to HuggingFace Hub: https://huggingface.co/{cfg.hub_repo}")

    print(f"\nFine-tuning complete! Model saved to: {final}")
    print(f"\nUse your fine-tuned model:")
    print(f'   HF_MODE=local HF_LOCAL_MODEL_PATH={final} python main.py')


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--base-model",  default="Qwen/Qwen2.5-Coder-7B-Instruct")
    p.add_argument("--train-file",  default="./finetuning/data/train.jsonl")
    p.add_argument("--eval-file",   default="./finetuning/data/eval.jsonl")
    p.add_argument("--output-dir",  default="./finetuning/output")
    p.add_argument("--epochs",      type=int,   default=3)
    p.add_argument("--max-seq-len", type=int,   default=8192, help="Max sequence length for full-context training (default 8192; use 16384 for longer context)")
    p.add_argument("--lr",          type=float, default=2e-4)
    p.add_argument("--lora-r",      type=int,   default=16)
    p.add_argument("--no-4bit",     action="store_true")
    p.add_argument("--push-to-hub", action="store_true")
    p.add_argument("--hub-repo",    default=None, help="e.g. yourname/nextest-ai-coder")
    p.add_argument("--small-model", action="store_true", help="Use 1.5B model for CPU")
    p.add_argument("--local-model", default=None, help="Path to already-downloaded model (enables offline finetune)")
    a = p.parse_args()

    if a.small_model and not a.local_model:
        a.base_model = "Qwen/Qwen2.5-Coder-1.5B-Instruct"

    main(Config(
        base_model=a.base_model,
        local_model_path=a.local_model,
        train_file=a.train_file,
        eval_file=a.eval_file,
        output_dir=a.output_dir,
        epochs=a.epochs,
        max_seq_len=a.max_seq_len,
        lr=a.lr,
        lora_r=a.lora_r,
        use_4bit=not a.no_4bit,
        push_to_hub=a.push_to_hub,
        hub_repo=a.hub_repo,
    ))
