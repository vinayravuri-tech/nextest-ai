"""
NEXTEST AI — Download base model for offline fine-tuning
========================================================
Saves the model under ai-engine/finetuning/models/ so you can run
finetune.py with --local-model and no network access during training.

Run once (e.g. from a network that can reach Hugging Face, or with proxy):
  cd ai-engine
  python finetuning/download_model.py
  python finetuning/download_model.py --model 7B   # optional: download 7B instead

Then fine-tune locally without touching the network:
  python finetuning/finetune.py --local-model ./finetuning/models/Qwen2.5-Coder-1.5B-Instruct
"""
import os
import argparse
from pathlib import Path

# Reuse same SSL workaround as finetune.py
def _configure_network_trust():
    disable = os.getenv("HF_DISABLE_SSL_VERIFY", "").strip().lower() in {"1", "true", "yes"}
    if disable:
        os.environ["HF_HUB_DISABLE_SSL_VERIFICATION"] = "1"
        try:
            import ssl
            ssl._create_default_https_context = ssl._create_unverified_context  # type: ignore[attr-defined]
        except Exception:
            pass


def main():
    _configure_network_trust()

    parser = argparse.ArgumentParser(description="Download Qwen base model for offline fine-tuning")
    parser.add_argument(
        "--model",
        choices=["1.5B", "7B"],
        default="1.5B",
        help="Model size to download (1.5B = small, CPU-friendly; 7B = better quality, needs GPU)",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Directory to save the model (default: ./finetuning/models/<model_name>)",
    )
    args = parser.parse_args()

    repo_id = "Qwen/Qwen2.5-Coder-1.5B-Instruct" if args.model == "1.5B" else "Qwen/Qwen2.5-Coder-7B-Instruct"
    default_dir = Path(__file__).resolve().parent / "models" / repo_id.split("/")[-1]
    out_dir = Path(args.output_dir) if args.output_dir else default_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"\nDownloading {repo_id} to {out_dir}")
    print("   (First run may take several minutes; later runs use cache.)\n")

    from huggingface_hub import snapshot_download

    snapshot_download(
        repo_id=repo_id,
        local_dir=str(out_dir),
        local_dir_use_symlinks=False,
        token=os.getenv("HF_TOKEN") or None,
    )

    print(f"\nModel saved to: {out_dir}")
    print(f"\nFine-tune offline with:")
    print(f"   python finetuning/finetune.py --local-model \"{out_dir}\"")


if __name__ == "__main__":
    main()
