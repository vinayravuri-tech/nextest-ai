## NEXTEST AI Script Fine-Tuning

This folder is for **training and evaluating** a custom model that generates high-quality automation scripts aligned with your company standards (Selenium, Playwright, then Cypress).

The goal is:

- **Input**: requirement + scenarios + framework + base URL (+ optional codebase context).
- **Output**: a JSON object mapping **file paths → file contents** for a complete, runnable test project.

The Python `ai-engine` already supports this via Qwen coder models. After fine-tuning, point:

- `HF_MODE=local`
- `HF_LOCAL_MODEL_PATH=./finetuning/output/final`

and the engine will automatically switch to your custom model.

---

## 1. Training data format (`scripts-train.jsonl`)

Use a **chat-style JSONL** file where each line is one training example:

```json
{"messages": [
  {
    "role": "system",
    "content": "You are a test automation architect who generates high-quality, enterprise-grade test projects for Selenium, Playwright, and Cypress. Follow NEXTEST standards and company coding guidelines."
  },
  {
    "role": "user",
    "content": "Framework: selenium-java\nBase URL: https://example-app.example.com\nRequirement: <plain English requirement here>\nScenarios JSON: <JSON array of scenarios here>\nCodebase context: <optional JSON summary of existing project/test structure>"
  },
  {
    "role": "assistant",
    "content": "{\n  \"pom.xml\": \"<complete Maven config...>\",\n  \"src/test/java/pages/LoginPage.java\": \"<page object code...>\",\n  \"src/test/java/tests/LoginTest.java\": \"<TestNG/JUnit test...>\",\n  \"src/test/resources/testng.xml\": \"<suite config...>\",\n  \"README.md\": \"<how to run the suite...>\"\n}"
  }
]}
```

Guidelines:

- Keep **system prompt** consistent across examples.
- Use `Framework:` to distinguish:
  - `selenium-java`
  - `playwright-ts`
  - `playwright-python`
  - `cypress-js`
- For **assistant content**, always return **ONE plain JSON object** (no markdown fences) whose keys are file paths and values are full file contents.
- Try to use **real, cleaned-up scripts** from `automation/` and from successful NEXTEST runs as the assistant output.

Put your curated training data in:

- `ai-training/scripts-train.jsonl`

This file is intentionally **not** created by default; you will build it from your best examples.

---

## 2. Evaluation data format (`scripts-eval.jsonl`)

Same structure as training, but kept separate for measuring quality:

- `ai-training/scripts-eval.jsonl`

Use:

- Hard/edge cases,
- Critical business flows (login, payments, complex forms),
- Cross-browser or multi-role scenarios.

You can run offline evaluation by:

1. Calling the fine-tuned model with the **user content**.
2. Comparing the generated JSON object against the **gold assistant content**:
   - Are all key files present?
   - Do class names and locators follow your conventions?
   - Does it compile/run (optional: run a smoke test job)?

---

## 3. Using company Selenium/Playwright patterns

You mentioned `automation/` contains your existing Selenium assets. To leverage them:

- Pick **high-quality, representative suites** (login, core flows, regression packs).
- For each one, reconstruct the **input context**:
  - What is the requirement?
  - What are the test scenarios (in structured JSON)?
  - What framework is used?
- Use the **existing project files** as the **assistant output** JSON map.

This makes the model learn:

- Your **folder structure**,
- Page Object design,
- Assertion style,
- Naming conventions,
- Data/fixtures patterns.

---

## 4. Wiring to NEXTEST

Once a fine-tuned checkpoint exists and you set `HF_LOCAL_MODEL_PATH`, all calls from:

- `/generate/scenarios`
- `/generate/scripts`

that go through the Python `ai-engine` will begin using your custom model. The Node backend (`aiService.generateScripts`) already prefers the engine and only falls back to its own prompts or templates if the engine fails.

You can keep iterating:

1. Generate scripts via NEXTEST.
2. Manually clean them up to match company standards.
3. Append new `messages` examples to `scripts-train.jsonl`.
4. Re-fine-tune Qwen and update `HF_LOCAL_MODEL_PATH`.

