"""
NEXTEST AI — HuggingFace Inference Client
==========================================
Two modes, both free:

MODE 1 — LOCAL (default, truly 100% free forever):
  Downloads model to your machine once (~14GB for 7B), then runs offline.
  No internet needed after first download. No rate limits. No API key.
  Set: HF_MODE=local  (default)

MODE 2 — API (free monthly credits from HuggingFace):
  Uses HF Inference Providers API. Free tier gives monthly credits.
  Hits a 402 when credits run out. Good for trying without a GPU.
  Set: HF_MODE=api

Fine-tuning output:
  After fine-tuning, set HF_LOCAL_MODEL_PATH=./finetuning/output/final
  and your custom model will be used automatically.
"""

import os
import json
import re
import asyncio
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────
HF_MODE             = os.getenv("HF_MODE", "local")          # "local" or "api"
HF_TOKEN            = os.getenv("HF_TOKEN", "")              # only needed for gated models
HF_LOCAL_MODEL_PATH = os.getenv("HF_LOCAL_MODEL_PATH", "")   # set after fine-tuning
HF_TEMPERATURE      = float(os.getenv("HF_TEMPERATURE", "0.2"))
HF_MAX_TOKENS       = int(os.getenv("HF_MAX_TOKENS", "2048"))

# Best model for coding — 7B fits on 8GB VRAM or 16GB RAM (slow but works on CPU)
# After fine-tuning, this path will point to your custom NEXTEST model
DEFAULT_LOCAL_MODEL = HF_LOCAL_MODEL_PATH or os.getenv(
    "HF_MODEL", "Qwen/Qwen2.5-Coder-7B-Instruct"
)

# For HF API mode — larger model, no local resources needed
DEFAULT_API_MODEL = os.getenv("HF_API_MODEL", "Qwen/Qwen2.5-Coder-32B-Instruct")

# CPU fallback — small model that runs on any machine
CPU_FALLBACK_MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"


class LocalHFClient:
    """
    Runs model directly on your machine using HuggingFace transformers.
    100% free, unlimited, works offline after first download.
    """
    _pipeline = None
    _loaded_model = None

    def load(self, model_path: str):
        """Download (first time) and load model into memory."""
        if self._pipeline is not None and self._loaded_model == model_path:
            return  # already loaded

        import torch
        from transformers import pipeline, BitsAndBytesConfig

        logger.info(f"Loading model: {model_path}")
        logger.info("First run will download the model — this may take a few minutes...")

        device    = "cuda" if torch.cuda.is_available() else "cpu"
        has_gpu   = device == "cuda"
        bnb_cfg   = None

        if has_gpu:
            # 4-bit quantization — runs 7B on 6GB VRAM
            bnb_cfg = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=torch.float16,
                bnb_4bit_use_double_quant=True,
            )
            logger.info("GPU detected — using 4-bit quantization")
        else:
            logger.info("No GPU — running on CPU (slower, but works)")

        try:
            self._pipeline = pipeline(
                "text-generation",
                model=model_path,
                model_kwargs={"quantization_config": bnb_cfg} if bnb_cfg else {},
                device_map="auto" if has_gpu else None,
                torch_dtype="auto" if has_gpu else None,
                token=HF_TOKEN or None,
                trust_remote_code=True,
            )
            self._loaded_model = model_path
            logger.info(f"Model loaded on {device.upper()}")
        except Exception as e:
            # If 7B is too big for this machine, fall back to 1.5B
            if model_path != CPU_FALLBACK_MODEL:
                logger.warning(f"Failed to load {model_path}: {e}")
                logger.info(f"Falling back to smaller model: {CPU_FALLBACK_MODEL}")
                self.load(CPU_FALLBACK_MODEL)
            else:
                raise

    async def chat(self, system_prompt: str, user_prompt: str,
                   max_tokens: int = HF_MAX_TOKENS, expect_json: bool = False) -> str:
        """Run inference locally — no internet required."""
        self.load(DEFAULT_LOCAL_MODEL)

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_prompt},
        ]

        try:
            tok = self._pipeline.tokenizer
            pad_token_id = tok.eos_token_id if tok.pad_token_id is None else tok.pad_token_id

            result = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: self._pipeline(
                    messages,
                    max_new_tokens=max_tokens,
                    temperature=HF_TEMPERATURE,
                    do_sample=HF_TEMPERATURE > 0,
                    pad_token_id=pad_token_id,
                    return_full_text=False,
                )
            )
            out = result[0]
            text = out.get("generated_text", "")
            if isinstance(text, list):
                text = text[-1].get("content", "") if text else ""
            if isinstance(text, dict):
                text = text.get("content", str(text))
            text = str(text) if text is not None else ""

            return _extract_json(text) if expect_json else text.strip()

        except Exception as e:
            logger.error(f"Local inference error: {e}")
            return "[]" if expect_json else ""


class APIHFClient:
    """
    Uses HuggingFace Inference Providers API.
    Free monthly credits — hits 402 when exhausted.
    Get token at: huggingface.co/settings/tokens
    """

    async def chat(self, system_prompt: str, user_prompt: str,
                   max_tokens: int = HF_MAX_TOKENS, expect_json: bool = False) -> str:
        from huggingface_hub import InferenceClient

        client = InferenceClient(token=HF_TOKEN or None)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_prompt},
        ]

        models_to_try = [DEFAULT_API_MODEL, "meta-llama/Llama-3.3-70B-Instruct",
                         "mistralai/Mistral-Small-3.1-24B-Instruct-2503",
                         "Qwen/Qwen2.5-Coder-7B-Instruct"]

        for model in models_to_try:
            try:
                resp = await asyncio.get_event_loop().run_in_executor(
                    None,
                    lambda m=model: client.chat.completions.create(
                        model=m,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=HF_TEMPERATURE,
                    )
                )
                text = resp.choices[0].message.content
                return _extract_json(text) if expect_json else text.strip()

            except Exception as e:
                msg = str(e)
                if "402" in msg:
                    logger.error("HF monthly credits exhausted — switch to HF_MODE=local")
                    break
                if "429" in msg or "503" in msg:
                    logger.warning(f"Rate limited on {model}, trying next...")
                    await asyncio.sleep(3)
                    continue
                logger.warning(f"API error on {model}: {e}")
                continue

        return "[]" if expect_json else ""


def _extract_json(text: str) -> str:
    """Strip markdown fences and extract clean JSON from model output."""
    cleaned = re.sub(r"```(?:json)?\s*", "", text).strip().rstrip("```").strip()
    # Prefer whichever JSON value starts first, so {"a": [1, 2]} is returned
    # whole instead of just its inner array.
    candidates = []
    for pattern in (r"(\[[\s\S]*\])", r"(\{[\s\S]*\})"):
        m = re.search(pattern, cleaned)
        if m:
            candidates.append(m)
    for m in sorted(candidates, key=lambda c: c.start(1)):
        try:
            json.loads(m.group(1))
            return m.group(1)
        except json.JSONDecodeError:
            pass
    return cleaned


# ── Singleton — pick mode based on env var ────────────────────────────────────
def _make_client():
    if HF_MODE == "api":
        logger.info("HF_MODE=api — using HuggingFace Inference Providers (free credits)")
        return APIHFClient()
    else:
        logger.info(f"HF_MODE=local — running model locally: {DEFAULT_LOCAL_MODEL}")
        logger.info("Model will be downloaded on first request (~14GB for 7B)")
        return LocalHFClient()

hf_client = _make_client()
