"""
NEXTEST AI — Build full fine-tuning dataset from ai-engine + automation repo
=============================================================================
Merges:
  1. Existing finetuning/data/train.jsonl and eval.jsonl
  2. finetuning/data/automation_sample_train.jsonl and automation_sample_eval.jsonl
  3. New examples scanned from the automation/AutomationFramework folder (Java, pom.xml, TestNG XMLs)

Full-context: use --full-context so file contents are not truncated; then run finetune.py with --max-seq-len 8192+.

Run from ai-engine directory:
  python finetuning/build_full_dataset.py
  python finetuning/build_full_dataset.py --automation-dir ../automation/AutomationFramework
  python finetuning/build_full_dataset.py --full-context
"""
import json
import argparse
from pathlib import Path

# Max characters per content; 0 = no limit (full context for training).
DEFAULT_MAX_CONTEXT_CHARS = 64 * 1024  # 64k

SYSTEM = (
    "You are NEXTEST AI, an expert QA automation engineer. "
    "You generate production-ready E2E test scenarios, Playwright/Selenium/Cypress scripts, "
    "Page Object Models, and analyse codebases to find test coverage gaps. "
    "Always output clean, runnable code. When outputting JSON, return ONLY the JSON."
)

AUTOMATION_SYSTEM = (
    "You are NEXTEST AI, an expert QA automation engineer. "
    "You generate production-ready Selenium/Playwright/Cypress automation code following our company standards. "
    "When asked to output code, return clean, runnable code in the requested language/framework."
)


def load_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="ignore").strip().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def save_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
        encoding="utf-8",
    )


def _cap_content(content: str, max_chars: int) -> str:
    """Return content truncated to max_chars; if max_chars <= 0, return full content."""
    if max_chars <= 0:
        return content
    return content[:max_chars]


def scan_automation(root: Path, max_java: int = 40, max_xml: int = 15, max_context_chars: int = DEFAULT_MAX_CONTEXT_CHARS) -> list:
    """Build message-list examples from automation repo (Java + pom + TestNG XMLs). Full context when max_context_chars <= 0."""
    examples = []
    if not root.exists():
        return examples

    # Java files: prompt = write this class/file
    java_files = list(root.rglob("*.java"))
    def order_j(p: Path):
        s = str(p).lower()
        if "base" in s:
            return 0
        if "page" in s or "pages" in s:
            return 1
        if "api" in s or "utils" in s:
            return 2
        return 3
    java_files.sort(key=order_j)

    for p in java_files[:max_java]:
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if len(content) < 200:
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        name = p.stem
        for line in content.splitlines():
            if "class " in line and " extends " in line:
                break
            if "public class " in line:
                name = line.split("public class ")[-1].split(" ")[0].split("{")[0].strip()
                break
        user = f"Write the Selenium Java class `{name}` (file: {rel}) as used in our company AO automation framework."
        assistant = _cap_content(content, max_context_chars)
        examples.append({
            "messages": [
                {"role": "system", "content": AUTOMATION_SYSTEM},
                {"role": "user", "content": user},
                {"role": "assistant", "content": assistant},
            ]
        })

    # pom.xml
    for pom in root.rglob("pom.xml"):
        try:
            content = pom.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if len(content) < 150:
            continue
        rel = str(pom.relative_to(root)).replace("\\", "/")
        examples.append({
            "messages": [
                {"role": "system", "content": AUTOMATION_SYSTEM},
                {"role": "user", "content": f"Write the Maven pom.xml for our Selenium framework (file: {rel})."},
                {"role": "assistant", "content": _cap_content(content, max_context_chars)},
            ]
        })
        break

    # TestNG / suite XMLs
    suite_xmls = []
    for p in root.rglob("*.xml"):
        if "testng" in p.name.lower() or "suite" in p.name.lower() or "TestRunner" in str(p):
            suite_xmls.append(p)
    suite_xmls.sort(key=lambda p: len(str(p)))
    for p in suite_xmls[:max_xml]:
        try:
            content = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if len(content) < 100:
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        examples.append({
            "messages": [
                {"role": "system", "content": AUTOMATION_SYSTEM},
                {"role": "user", "content": f"Write the TestNG suite XML (file: {rel}) for our Selenium test runs."},
                {"role": "assistant", "content": _cap_content(content, max_context_chars)},
            ]
        })

    return examples


def main():
    parser = argparse.ArgumentParser(description="Build full train/eval dataset from ai-engine + automation")
    parser.add_argument("--data-dir", default="./finetuning/data", help="Directory containing train.jsonl, eval.jsonl, automation_sample_*.jsonl")
    parser.add_argument("--automation-dir", default=None, help="Path to AutomationFramework root (default: ../automation/AutomationFramework from ai-engine)")
    parser.add_argument("--max-automation-java", type=int, default=40)
    parser.add_argument("--max-automation-xml", type=int, default=15)
    parser.add_argument("--eval-ratio", type=float, default=0.12, help="Fraction of combined examples to put in eval (default 12%%)")
    parser.add_argument("--full-context", action="store_true", help="No truncation; use full file content (use with finetune.py --max-seq-len 8192+)")
    parser.add_argument("--max-context-chars", type=int, default=None, help="Max chars per content (0=no limit; default 64k or full if --full-context)")
    args = parser.parse_args()

    max_ctx = args.max_context_chars if args.max_context_chars is not None else (0 if args.full_context else DEFAULT_MAX_CONTEXT_CHARS)
    if args.full_context or max_ctx == 0:
        print("  Full-context mode: no truncation (run finetune.py with --max-seq-len 8192 or 16384)")

    base = Path(__file__).resolve().parent.parent
    data_dir = (Path(args.data_dir) if Path(args.data_dir).is_absolute() else base / args.data_dir.strip("/").strip("\\"))
    auto_root = Path(args.automation_dir) if args.automation_dir else base.parent / "automation" / "AutomationFramework"

    all_examples = []

    # 1) Existing train and eval
    train_path = data_dir / "train.jsonl"
    eval_path = data_dir / "eval.jsonl"
    for path in (train_path, eval_path):
        all_examples.extend(load_jsonl(path))

    # 2) Automation sample files
    for name in ("automation_sample_train.jsonl", "automation_sample_eval.jsonl"):
        all_examples.extend(load_jsonl(data_dir / name))

    # 3) Scan automation repo (full context when max_ctx <= 0)
    from_automation = scan_automation(auto_root, max_java=args.max_automation_java, max_xml=args.max_automation_xml, max_context_chars=max_ctx)
    all_examples.extend(from_automation)
    print(f"  From automation repo: {len(from_automation)} examples")

    # Dedupe by first user message content (simple)
    seen = set()
    unique = []
    for ex in all_examples:
        msgs = ex.get("messages", [])
        if not msgs:
            continue
        first_user = next((m.get("content", "") for m in msgs if m.get("role") == "user"), "")
        key = first_user[:200]
        if key in seen:
            continue
        seen.add(key)
        unique.append(ex)

    # Split train / eval
    n = len(unique)
    n_eval = max(1, int(n * args.eval_ratio))
    n_train = n - n_eval
    train_rows = unique[:n_train]
    eval_rows = unique[n_train:] if n_eval else unique[:1]

    save_jsonl(train_path, train_rows)
    save_jsonl(eval_path, eval_rows)

    print(f"\n  Combined dataset: {len(unique)} unique examples")
    print(f"  Train: {len(train_rows)} → {train_path}")
    print(f"  Eval:  {len(eval_rows)} → {eval_path}")
    print("\n  Next: python finetuning/finetune.py --base-model Qwen/Qwen2.5-Coder-7B-Instruct")


if __name__ == "__main__":
    main()
