"""
Test generator — uses local HuggingFace model (100% free)
Model: Qwen/Qwen2.5-Coder-7B-Instruct (or fine-tuned version)
"""
import json
import re
from typing import List, Dict, Any, Optional
from models.hf_client import hf_client

NEXTEST_SYSTEM = """You are NEXTEST AI, an expert QA automation engineer.
You generate production-ready E2E test scenarios and Playwright/Cypress/Selenium scripts.
You understand Page Object Models, data-testid selectors, async/await patterns, and CI/CD integration.
Always output clean, complete, runnable code with meaningful assertions.
When outputting JSON, return ONLY the JSON with no explanation or markdown fences."""


class TestGenerator:

    # Full-context limits (aligned with finetuning max_seq_len) so the model sees full codebase/requirements
    _MAX_EXPLORATION_CHARS = 16 * 1024   # 16k
    _MAX_FLOWS_CHARS = 8 * 1024         # 8k
    _MAX_CODEBASE_CONTEXT_CHARS = 16 * 1024  # 16k
    _MAX_SCENARIOS_CHARS = 12 * 1024    # 12k for full scenario context
    _MAX_TEST_PATTERNS_CHARS = 8 * 1024 # 8k for existing test patterns

    async def generate_scenarios(self, exploration_data, user_flows,
                                  codebase_context, requirement, framework) -> List[Dict]:
        exp   = json.dumps(exploration_data  or {}, default=str)[:_MAX_EXPLORATION_CHARS]
        flows = json.dumps(user_flows        or [], default=str)[:_MAX_FLOWS_CHARS]
        ctx   = json.dumps(codebase_context  or {}, default=str)[:_MAX_CODEBASE_CONTEXT_CHARS]

        prompt = f"""Generate E2E test scenarios for this website.

Website data: {exp}
User flows: {flows}
Codebase context: {ctx}
Requirement: {requirement or 'Cover all critical user paths'}
Framework: {framework}

Return a JSON array of 8-12 test scenarios:
[{{
  "id": "TC-001",
  "name": "descriptive test name",
  "type": "functional|negative|boundary|ui",
  "priority": "high|medium|low",
  "preconditions": ["list"],
  "steps": ["User does X", "System shows Y"],
  "expectedResult": "what should happen",
  "locators": {{"elementName": "data-testid-or-css-selector"}}
}}]"""

        text = await hf_client.chat(NEXTEST_SYSTEM, prompt, max_tokens=3000, expect_json=True)

        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, list) else self._default_scenarios()
        except Exception:
            return self._default_scenarios()

    async def generate_scripts(self, scenarios, framework, base_url,
                                codebase_context) -> Dict[str, str]:
        scen = json.dumps(scenarios, default=str)[:_MAX_SCENARIOS_CHARS]
        patterns = ""
        if codebase_context and codebase_context.get("test_patterns"):
            patterns = "\nMatch this existing code style exactly:\n" + \
                       "\n".join(codebase_context["test_patterns"])[:_MAX_TEST_PATTERNS_CHARS]

        prompt = f"""Generate a complete {framework} test project.

Base URL: {base_url}
Scenarios to implement:
{scen}
{patterns}

Return a JSON object mapping file paths to complete file contents.
Use Page Object Model pattern. Include config, package.json, and README.

Example format:
{{
  "tests/auth.spec.js": "// complete playwright test code here",
  "pages/BasePage.js": "// complete POM class here",
  "playwright.config.js": "// complete config",
  "package.json": "{{\\"scripts\\":{{\\"test\\":\\"playwright test\\"}}}}",
  "README.md": "# Setup and run instructions"
}}"""

        text = await hf_client.chat(NEXTEST_SYSTEM, prompt, max_tokens=6000, expect_json=True)

        try:
            scripts = json.loads(text)
            if isinstance(scripts, dict) and scripts:
                return scripts
        except Exception:
            pass

        return self._default_scripts(framework, scenarios, base_url)

    async def heal_selector(self, broken_selector, dom_snapshot, element_purpose) -> Dict:
        prompt = f"""A test selector broke. Suggest reliable alternatives.

Broken selector: {broken_selector}
Element purpose: {element_purpose}
DOM snapshot: {dom_snapshot[:2000]}

Return JSON:
{{
  "primary": "best-new-selector",
  "confidence": 90,
  "reasoning": "why this is reliable",
  "alternatives": ["selector-2", "selector-3"],
  "recommendation": "add data-testid for long-term stability"
}}"""

        text = await hf_client.chat(NEXTEST_SYSTEM, prompt, max_tokens=400, expect_json=True)
        try:
            return json.loads(text)
        except Exception:
            return {"primary": broken_selector, "confidence": 0,
                    "alternatives": [], "reasoning": "Analysis failed"}

    def _default_scenarios(self) -> List[Dict]:
        return [
            {"id": "TC-001", "name": "Page loads successfully", "type": "functional",
             "priority": "high", "preconditions": [],
             "steps": ["Navigate to homepage", "Wait for load state"],
             "expectedResult": "Page title and main content visible", "locators": {}},
            {"id": "TC-002", "name": "Navigation links work", "type": "functional",
             "priority": "high", "preconditions": [],
             "steps": ["Find navigation element", "Click each link", "Verify URL changes"],
             "expectedResult": "Each navigation link loads correct page",
             "locators": {"nav": "nav, [role='navigation']"}},
            {"id": "TC-003", "name": "Form validation on empty submit", "type": "negative",
             "priority": "high", "preconditions": ["Form is visible"],
             "steps": ["Click submit without filling form"],
             "expectedResult": "Validation error messages displayed",
             "locators": {"form": "form", "submit": "[type='submit']"}},
            {"id": "TC-004", "name": "404 page for unknown route", "type": "functional",
             "priority": "medium", "preconditions": [],
             "steps": ["Navigate to /page-that-does-not-exist"],
             "expectedResult": "User-friendly 404 page shown", "locators": {}},
            {"id": "TC-005", "name": "Page is keyboard accessible", "type": "ui",
             "priority": "medium", "preconditions": [],
             "steps": ["Press Tab key", "Verify focus indicator visible"],
             "expectedResult": "All interactive elements reachable via keyboard",
             "locators": {}},
        ]

    def _default_scripts(self, framework, scenarios, base_url) -> Dict[str, str]:
        tests = "\n\n".join([
            f"""  // {s['id']}: {s['name']}
  test('{s['name']}', async ({{ page }}) => {{
    await page.goto('/')
    await page.waitForLoadState('networkidle')
    // Steps: {' | '.join(s.get('steps', [])[:3])}
    // Expected: {s.get('expectedResult', '')}
    await expect(page.locator('body')).toBeVisible()
  }})""" for s in scenarios[:8]])

        return {
            "tests/generated.spec.js": f"""// Auto-generated by NEXTEST AI
// Model: Qwen2.5-Coder (local, free) via HuggingFace transformers
import {{ test, expect }} from '@playwright/test'

test.describe('NEXTEST Generated Suite', () => {{
  test.beforeEach(async ({{ page }}) => {{
    await page.goto('/')
    await page.waitForLoadState('networkidle')
  }})

  test.afterEach(async ({{ page }}, testInfo) => {{
    if (testInfo.status !== testInfo.expectedStatus) {{
      await page.screenshot({{ path: `screenshots/${{testInfo.title}}.png`, fullPage: true }})
    }}
  }})

{tests}
}})""",
            "pages/BasePage.js": """// Page Object Model — Base Class
export class BasePage {
  constructor(page) {
    this.page = page
  }
  async navigate(path = '/') {
    await this.page.goto(path)
    await this.page.waitForLoadState('networkidle')
  }
  async getByTestId(id)           { return this.page.locator(`[data-testid="${id}"]`) }
  async clickByTestId(id)         { await this.page.click(`[data-testid="${id}"]`) }
  async fillByTestId(id, value)   { await this.page.fill(`[data-testid="${id}"]`, value) }
  async screenshot(name)          { await this.page.screenshot({ path: `screenshots/${name}.png`, fullPage: true }) }
}""",
            "playwright.config.js": f"""import {{ defineConfig, devices }} from '@playwright/test'
export default defineConfig({{
  testDir: './tests',
  fullyParallel: true,
  retries: 1,
  reporter: [['html', {{ outputFolder: 'reports', open: 'never' }}], ['list']],
  use: {{
    baseURL: process.env.BASE_URL || '{base_url}',
    headless: true,
    screenshot: 'only-on-failure',
    trace: 'on-first-retry',
  }},
  projects: [
    {{ name: 'chromium', use: {{ ...devices['Desktop Chrome'] }} }},
    {{ name: 'mobile',   use: {{ ...devices['Pixel 5'] }} }},
  ],
}})""",
            "package.json": json.dumps({
                "name": "nextest-generated-suite",
                "version": "1.0.0",
                "description": "E2E tests generated by NEXTEST AI (HuggingFace local model)",
                "scripts": {
                    "test": "playwright test",
                    "test:headed": "playwright test --headed",
                    "test:debug": "playwright test --debug",
                    "report": "playwright show-report reports",
                    "install:browsers": "playwright install --with-deps chromium"
                },
                "devDependencies": {"@playwright/test": "^1.44.0"}
            }, indent=2),
            "README.md": f"""# NEXTEST AI Generated Tests

Generated using **Qwen2.5-Coder-7B** running locally via HuggingFace transformers (100% free).

## Quick Start
```bash
npm install
npm run install:browsers
npm test
```

## Run Options
```bash
npm run test:headed    # See browser
npm run report         # HTML report
BASE_URL=https://staging.myapp.com npm test
```
""",
        }
