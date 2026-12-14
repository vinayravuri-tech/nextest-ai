import json
import os
from pathlib import Path
from typing import Dict, List


"""
Quick helper to bootstrap training data for script generation from your
existing automation projects (Selenium / Playwright / Cypress).

How it works (initial, simple version):
1. You configure one or more source folders that contain complete projects
   (for example your Selenium Java AutomationFramework).
2. For each folder, we:
   - Walk all files with code extensions (.java, .ts, .js, .py).
   - Build a JSON object: { "relative/path": "full file contents", ... }.
   - Wrap that as the assistant's answer in a chat-style JSONL entry.
3. We write all entries to ai-training/scripts-train.jsonl.

You can then:
 - Open scripts-train.jsonl,
 - Refine the "Requirement" / "Scenarios JSON" text for each example,
 - Duplicate or trim examples as needed before fine-tuning.

NOTE: This script is intentionally conservative and does not try to infer
requirements or scenarios from your code – that part still benefits from
your domain knowledge.
"""


PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Adjust these paths/framework tags to match your environment.
# Paths are relative to the project root (where this repo lives).
SOURCES = [
    {
        "name": "Automation Selenium Java",
        "framework": "selenium-java",
        "root": PROJECT_ROOT.parent / "automation" / "AutomationFramework",
        # You should edit these fields in the generated JSONL later with
        # real requirements and scenario JSON for best training quality.
        "requirement_hint": "Core regression / sanity suite.",
    },
    # You can add more entries here for Playwright / Cypress projects, for example:
    # {
    #     "name": "My Playwright TS Suite",
    #     "framework": "playwright-ts",
    #     "root": PROJECT_ROOT.parent / "automation" / "MyPlaywrightProject",
    #     "requirement_hint": "E2E tests for <your app/feature>.",
    # },
]

CODE_EXTENSIONS = {".java", ".ts", ".js", ".py"}


def collect_files(root: Path) -> Dict[str, str]:
    files: Dict[str, str] = {}
    if not root.exists():
        print(f"[WARN] Root not found, skipping: {root}")
        return files

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in CODE_EXTENSIONS:
            continue
        try:
            rel = str(path.relative_to(root)).replace(os.sep, "/")
        except ValueError:
            # Fallback: best-effort relative path
            rel = str(path)
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            print(f"[WARN] Could not read {path}: {e}")
            continue
        files[rel] = content
    return files


def make_messages(framework: str, requirement_hint: str, files: Dict[str, str], project_name: str) -> List[Dict[str, str]]:
    """
    Construct a chat-style message list suitable for fine-tuning Qwen.
    The assistant content is a single JSON object mapping file paths to contents.
    """
    system_content = (
        "You are a test automation architect who generates high-quality, "
        "enterprise-grade test projects for Selenium, Playwright, and Cypress. "
        "Follow NEXTEST standards and your team's coding guidelines. "
        "Always return a single JSON object mapping file paths to complete file contents."
    )

    user_content = (
        f"Project: {project_name}\n"
        f"Framework: {framework}\n"
        "Base URL: <fill in the main app URL here>\n"
        f"Requirement: {requirement_hint}\n"
        "Scenarios JSON: <fill in a JSON array of scenarios that this project covers>\n"
        "Codebase context: <optional JSON summary of existing services or pages>\n\n"
        "Generate the full automation project as a JSON object where keys are file paths and "
        "values are file contents."
    )

    assistant_content = json.dumps(files, ensure_ascii=False, indent=2)

    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
        {"role": "assistant", "content": assistant_content},
    ]


def main() -> None:
    out_path = PROJECT_ROOT / "ai-training" / "scripts-train.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    all_examples: List[Dict[str, List[Dict[str, str]]]] = []

    for src in SOURCES:
        root = src["root"]
        framework = src["framework"]
        requirement_hint = src.get("requirement_hint", "")
        project_name = src.get("name", str(root))

        print(f"[INFO] Collecting from: {root} (framework={framework})")
        files = collect_files(root)
        if not files:
            print(f"[WARN] No code files found under {root}, skipping.")
            continue

        messages = make_messages(framework, requirement_hint, files, project_name)
        all_examples.append({"messages": messages})

    if not all_examples:
        print("[WARN] No examples collected. Nothing to write.")
        return

    with out_path.open("w", encoding="utf-8") as f:
        for ex in all_examples:
            f.write(json.dumps(ex, ensure_ascii=False) + "\n")

    print(f"[OK] Wrote {len(all_examples)} example(s) to {out_path}")
    print("Next:")
    print("  - Open scripts-train.jsonl")
    print("  - Replace placeholders (Base URL, Requirement, Scenarios JSON) with real values")
    print("  - Duplicate or add more SOURCES above as needed")


if __name__ == "__main__":
    main()

