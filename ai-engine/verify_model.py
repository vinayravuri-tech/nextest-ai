#!/usr/bin/env python3
"""
Verify the AI engine model is working.
Run from ai-engine/:  python verify_model.py
Or from project root:  python ai-engine/verify_model.py
"""
import asyncio
import os
import sys

# Ensure ai-engine is on path (works when run from project root or ai-engine/)
_script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _script_dir)
os.chdir(_script_dir)  # run from ai-engine so imports resolve

from dotenv import load_dotenv
load_dotenv()
parent_env = os.path.join(os.path.dirname(__file__), "..", ".env")
if os.path.isfile(parent_env):
    load_dotenv(parent_env)


async def main():
    from models.hf_client import hf_client, HF_MODE, DEFAULT_LOCAL_MODEL, DEFAULT_API_MODEL

    model = DEFAULT_LOCAL_MODEL if HF_MODE == "local" else DEFAULT_API_MODEL
    print(f"HF_MODE={HF_MODE}  model={model}")
    print("Running minimal inference...")

    try:
        result = await hf_client.chat(
            system_prompt="You are a helpful assistant. Reply briefly.",
            user_prompt="Say 'OK' in exactly 2 words.",
            max_tokens=20,
            expect_json=False,
        )
        ok = result and len(result.strip()) > 0
        if ok:
            print(f"✓ Model OK — response: {result[:80]!r}")
        else:
            print("✗ Model returned empty response")
            sys.exit(1)
    except Exception as e:
        print(f"✗ Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
