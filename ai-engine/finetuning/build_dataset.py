"""
NEXTEST AI — Fine-Tuning Dataset Builder
Builds training data in HuggingFace chat format for E2E testing context.
Supports full-context training so the model is aware of complete code/files.

Run:
  python finetuning/build_dataset.py
  python finetuning/build_dataset.py --scan-tests ./existing-tests/
  python finetuning/build_dataset.py --scan-automation /path/to/automation/root
  python finetuning/build_dataset.py --full-context   # no truncation (use with --max-seq-len in finetune.py)
"""
import json
import argparse
from pathlib import Path

# Max characters per content block; None = no limit (full context). Use with finetune --max-seq-len 8192+.
DEFAULT_MAX_CONTEXT_CHARS = 64 * 1024  # 64k chars for full-context training

SYSTEM = (
    "You are NEXTEST AI, an expert QA automation engineer. "
    "You generate production-ready E2E test scenarios, Playwright/Selenium/Cypress scripts, "
    "Page Object Models, and analyse codebases to find test coverage gaps. "
    "Always output clean, runnable code. When outputting JSON, return ONLY the JSON."
)

EXAMPLES = [
    {
        "input": "Generate E2E test scenarios for a login page at https://app.example.com/login",
        "output": '[{"id":"TC-001","name":"Login with valid credentials","type":"functional","priority":"high","preconditions":[],"steps":["Go to /login","Enter valid email","Enter valid password","Click Login"],"expectedResult":"Redirected to /dashboard","locators":{"email":"[data-testid=email]","password":"[data-testid=password]","submit":"[data-testid=login-btn]"}},{"id":"TC-002","name":"Login fails with wrong password","type":"negative","priority":"high","preconditions":[],"steps":["Go to /login","Enter valid email","Enter wrong password","Click Login"],"expectedResult":"Error shown, stays on /login","locators":{"error":"[data-testid=error-msg]"}},{"id":"TC-003","name":"Empty form shows validation","type":"boundary","priority":"high","preconditions":[],"steps":["Go to /login","Click Login without filling"],"expectedResult":"Required errors on both fields","locators":{}},{"id":"TC-004","name":"Invalid email format rejected","type":"boundary","priority":"medium","preconditions":[],"steps":["Enter notanemail","Tab to password"],"expectedResult":"Email format error shown","locators":{}},{"id":"TC-005","name":"Forgot password link works","type":"functional","priority":"medium","preconditions":[],"steps":["Click Forgot password"],"expectedResult":"Navigated to /forgot-password","locators":{}}]'
    },
    {
        "input": "Write a Playwright Page Object Model for a login page",
        "output": """// pages/LoginPage.js
import { expect } from '@playwright/test'

export class LoginPage {
  constructor(page) {
    this.page          = page
    this.emailInput    = page.locator('[data-testid="email"]')
    this.passwordInput = page.locator('[data-testid="password"]')
    this.loginBtn      = page.locator('[data-testid="login-btn"]')
    this.errorMsg      = page.locator('[data-testid="error-msg"]')
  }
  async navigate()              { await this.page.goto('/login'); await this.page.waitForLoadState('networkidle') }
  async login(email, password)  { await this.emailInput.fill(email); await this.passwordInput.fill(password); await this.loginBtn.click() }
  async expectError(msg)        { await expect(this.errorMsg).toBeVisible(); if (msg) await expect(this.errorMsg).toContainText(msg) }
  async expectDashboard()       { await this.page.waitForURL('**/dashboard', { timeout: 10_000 }) }
}"""
    },
    {
        "input": "Write a complete Playwright test file for login: valid login, wrong password, empty form",
        "output": """// tests/login.spec.js
import { test, expect } from '@playwright/test'
import { LoginPage } from '../pages/LoginPage'

test.describe('Login', () => {
  let loginPage
  test.beforeEach(async ({ page }) => { loginPage = new LoginPage(page); await loginPage.navigate() })
  test.afterEach(async ({ page }, info) => { if (info.status !== info.expectedStatus) await page.screenshot({ path: `screenshots/${info.title}.png` }) })

  test('TC-001: Login with valid credentials', async ({ page }) => {
    await loginPage.login('user@example.com', 'correct')
    await loginPage.expectDashboard()
  })

  test('TC-002: Login fails with wrong password', async ({ page }) => {
    await loginPage.login('user@example.com', 'wrong')
    await loginPage.expectError('Invalid credentials')
    await expect(page).toHaveURL(/\\/login/)
  })

  test('TC-003: Empty form shows validation', async ({ page }) => {
    await loginPage.loginBtn.click()
    await expect(loginPage.emailInput).toHaveAttribute('aria-invalid', 'true')
  })
})"""
    },
    {
        "input": "Analyze this React component for missing tests:\nexport function Cart({ userId }) {\n  const [items, setItems] = useState([])\n  const [loading, setLoading] = useState(true)\n  useEffect(() => { fetch(`/api/cart/${userId}`).then(r=>r.json()).then(setItems).finally(()=>setLoading(false)) }, [userId])\n  if (loading) return <Spinner data-testid='loading' />\n  if (!items.length) return <Empty data-testid='empty-cart' />\n  return <CartList items={items} />\n}",
        "output": """Missing tests for Cart component:

TC-NEW-001: Loading spinner shown while fetching
```js
test('Shows loading spinner during API call', async ({ page }) => {
  await page.route('**/api/cart/**', async route => { await new Promise(r => setTimeout(r, 300)); route.continue() })
  await page.goto('/cart')
  await expect(page.locator('[data-testid="loading"]')).toBeVisible()
})
```

TC-NEW-002: Cart items render on success
```js
test('Renders cart items on API success', async ({ page }) => {
  await page.route('**/api/cart/**', r => r.fulfill({ json: [{ id: 1, name: 'Widget', qty: 2, price: 9.99 }] }))
  await page.goto('/cart')
  await expect(page.locator('[data-testid="loading"]')).not.toBeVisible()
})
```

TC-NEW-003: Empty state when cart is empty
```js
test('Shows empty cart state', async ({ page }) => {
  await page.route('**/api/cart/**', r => r.fulfill({ json: [] }))
  await page.goto('/cart')
  await expect(page.locator('[data-testid="empty-cart"]')).toBeVisible()
})
```"""
    },
    {
        "input": "Selector '#buy-now' broke. DOM has: <button data-testid='purchase-btn' class='btn-primary'>Buy Now</button>",
        "output": '{"primary":"[data-testid=\'purchase-btn\']","confidence":98,"reasoning":"data-testid is a stable test attribute that survives CSS changes","alternatives":["button:has-text(\'Buy Now\')","button.btn-primary"],"recommendation":"Replace all #buy-now references with [data-testid=\'purchase-btn\']"}'
    },
    {
        "input": "Continue from TC-004 for checkout. Last test: test('TC-004: Order number shown', async({page})=>{ await checkout.submit(); await expect(page.locator('[data-testid=\"order-id\"]')).toBeVisible() })",
        "output": """
  test('TC-005: Confirmation email shown on success', async ({ page }) => {
    await checkout.submit()
    await expect(page.locator('[data-testid="confirm-email"]')).toContainText('@')
  })

  test('TC-006: Order appears in account history', async ({ page }) => {
    await checkout.submit()
    const orderId = await page.locator('[data-testid="order-id"]').textContent()
    await page.goto('/account/orders')
    await expect(page.locator(`text=${orderId?.trim()}`)).toBeVisible()
  })"""
    },
    {
        "input": "Generate Playwright config for https://staging.myapp.com with Chrome, Firefox, mobile",
        "output": """// playwright.config.js
import { defineConfig, devices } from '@playwright/test'
export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  retries: process.env.CI ? 2 : 1,
  reporter: [['html', { outputFolder: 'reports', open: 'never' }], ['list']],
  use: {
    baseURL: process.env.BASE_URL || 'https://staging.myapp.com',
    headless: true,
    screenshot: 'only-on-failure',
    trace: 'on-first-retry',
    actionTimeout: 10_000,
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'firefox',  use: { ...devices['Desktop Firefox'] } },
    { name: 'mobile',   use: { ...devices['Pixel 5'] } },
  ],
})"""
    },
    {
        "input": "Write Playwright API tests for POST /api/users",
        "output": """// tests/api/users.spec.js
import { test, expect } from '@playwright/test'

test.describe('POST /api/users', () => {
  test('Creates user with valid data returns 201', async ({ request }) => {
    const res = await request.post('/api/users', { data: { name: 'Jane', email: 'jane@example.com' } })
    expect(res.status()).toBe(201)
    const body = await res.json()
    expect(body.id).toBeDefined()
    expect(body.password).toBeUndefined()
  })

  test('Duplicate email returns 409', async ({ request }) => {
    await request.post('/api/users', { data: { name: 'A', email: 'dup@example.com' } })
    const res = await request.post('/api/users', { data: { name: 'B', email: 'dup@example.com' } })
    expect(res.status()).toBe(409)
  })

  test('Missing required fields returns 400', async ({ request }) => {
    const res = await request.post('/api/users', { data: { name: 'No Email' } })
    expect(res.status()).toBe(400)
  })
})"""
    },
    {
        "input": "Generate E2E Playwright tests for a checkout flow with cart, shipping, payment, and order summary pages.",
        "output": """// tests/checkout.spec.ts
import { test, expect } from '@playwright/test'

test.describe('Checkout flow', () => {
  test('TC-CHK-001: Guest user completes checkout', async ({ page }) => {
    await page.goto('/products')
    await page.getByTestId('product-card-123').click()
    await page.getByTestId('add-to-cart').click()
    await page.getByTestId('view-cart').click()
    await expect(page.getByTestId('cart-total')).toContainText('$')

    await page.getByTestId('proceed-to-shipping').click()
    await page.getByTestId('shipping-name').fill('John Doe')
    await page.getByTestId('shipping-address').fill('123 Main St')
    await page.getByTestId('shipping-city').fill('Dallas')
    await page.getByTestId('shipping-continue').click()

    await page.getByTestId('card-number').fill('4111111111111111')
    await page.getByTestId('card-exp').fill('12/29')
    await page.getByTestId('card-cvv').fill('123')
    await page.getByTestId('pay-now').click()

    await expect(page.getByTestId('order-confirmation')).toBeVisible()
    await expect(page.getByTestId('order-id')).toContainText('ORD-')
  })

  test('TC-CHK-002: Validation errors for empty shipping form', async ({ page }) => {
    await page.goto('/cart')
    await page.getByTestId('proceed-to-shipping').click()
    await page.getByTestId('shipping-continue').click()
    await expect(page.getByTestId('shipping-name-error')).toBeVisible()
  })
})"""
    },
    {
        "input": "Write Cypress tests for a dashboard with filters (status, date range) and export to CSV button.",
        "output": """// cypress/e2e/dashboard.cy.ts
describe('Dashboard filters and exports', () => {
  beforeEach(() => {
    cy.visit('/dashboard')
  })

  it('TC-DASH-001: Filters by status and date range', () => {
    cy.get('[data-testid=status-filter]').click()
    cy.contains('Active').click()
    cy.get('[data-testid=date-from]').type('2024-01-01')
    cy.get('[data-testid=date-to]').type('2024-01-31')
    cy.get('[data-testid=apply-filters]').click()
    cy.get('[data-testid=table-row]').should('have.length.greaterThan', 0)
  })

  it('TC-DASH-002: Exports current view to CSV', () => {
    cy.get('[data-testid=export-csv]').click()
    cy.readFile('cypress/downloads/report.csv').should('contain', 'Status')
  })
})"""
    },
    {
        "input": "Generate Selenium Java Page Object for an Orders page with table, filter input, and details drawer.",
        "output": """// src/main/java/com/example/pages/OrdersPage.java
package com.example.pages;

import org.openqa.selenium.By;
import org.openqa.selenium.WebDriver;

public class OrdersPage {
    private final WebDriver driver;

    private final By filterInput = By.cssSelector(\"[data-testid='orders-filter']\");
    private final By firstRow = By.cssSelector(\"[data-testid='orders-row']:first-child\");
    private final By detailsDrawer = By.cssSelector(\"[data-testid='order-details']\");

    public OrdersPage(WebDriver driver) {
        this.driver = driver;
    }

    public void open() {
        driver.get(\"/orders\");
    }

    public void filter(String query) {
        driver.findElement(filterInput).clear();
        driver.findElement(filterInput).sendKeys(query);
    }

    public void openFirstOrder() {
        driver.findElement(firstRow).click();
    }

    public boolean isDetailsVisible() {
        return driver.findElement(detailsDrawer).isDisplayed();
    }
}"""
    },
    {
        "input": "Write TestNG tests for the OrdersPage Page Object to verify filter and open details functionality.",
        "output": """// src/test/java/com/example/tests/OrdersPageTest.java
package com.example.tests;

import com.example.pages.OrdersPage;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.chrome.ChromeDriver;
import org.testng.Assert;
import org.testng.annotations.AfterClass;
import org.testng.annotations.BeforeClass;
import org.testng.annotations.Test;

public class OrdersPageTest {
    private WebDriver driver;
    private OrdersPage ordersPage;

    @BeforeClass
    public void setUp() {
        driver = new ChromeDriver();
        ordersPage = new OrdersPage(driver);
    }

    @AfterClass
    public void tearDown() {
        if (driver != null) {
            driver.quit();
        }
    }

    @Test
    public void testFilterAndOpenDetails() {
        ordersPage.open();
        ordersPage.filter(\"PENDING\");
        ordersPage.openFirstOrder();
        Assert.assertTrue(ordersPage.isDetailsVisible(), \"Order details drawer should be visible\");
    }
}"""
    },
]


def to_chat_format(examples):
    return [{"messages": [
        {"role": "system",    "content": SYSTEM},
        {"role": "user",      "content": ex["input"]},
        {"role": "assistant", "content": ex["output"]},
    ]} for ex in examples]


def scan_existing_tests(test_dir, max_context_chars: int = DEFAULT_MAX_CONTEXT_CHARS):
    examples = []
    cap = None if max_context_chars <= 0 else max_context_chars
    for spec in Path(test_dir).rglob("*.spec.*"):
        try:
            content = spec.read_text(encoding="utf-8", errors="ignore")
            if len(content) < 300:
                continue
            examples.append({
                "input":  f"Write a test file for: {spec.stem}",
                "output": content if cap is None else content[:cap],
            })
        except Exception:
            pass
    print(f"  Scanned {len(examples)} existing test files")
    return examples


def _safe_read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _java_class_hint(path: Path, content: str) -> str:
    # best-effort class name extraction for better prompts
    import re
    m = re.search(r"\bclass\s+([A-Za-z0-9_]+)\b", content)
    cls = m.group(1) if m else path.stem
    pkg = ""
    pm = re.search(r"^\s*package\s+([a-zA-Z0-9_.]+)\s*;\s*$", content, re.MULTILINE)
    if pm:
        pkg = pm.group(1)
    if pkg:
        return f"{pkg}.{cls}"
    return cls


def scan_automation_projects(root_dir: str, max_files: int = 250, max_context_chars: int = DEFAULT_MAX_CONTEXT_CHARS) -> list[dict]:
    """
    Build additional training pairs from an existing automation framework repo.
    Uses full file content when max_context_chars is large (full-context training).

    We intentionally create *many small, high-signal* examples such as:
      - "Write the Selenium Java base test class ..."
      - "Write the Page Object class ..."
      - "Write the Maven pom.xml ..."
      - "Write the TestNG suite XML ..."

    This helps the model learn your company structure, naming, imports,
    helper utilities, and patterns, which improves script quality.
    """
    root = Path(root_dir)
    if not root.exists():
        print(f"  Automation root not found: {root}")
        return []

    examples: list[dict] = []
    cap = None if max_context_chars <= 0 else max_context_chars

    # Prioritize typical Java Selenium projects
    java_files = list(root.rglob("*.java"))
    xml_files = list(root.rglob("*.xml"))
    pom_files = [p for p in root.rglob("pom.xml")]

    # Heuristic ordering: base/page classes first
    def score(p: Path) -> int:
        s = str(p).lower()
        if "base" in s:
            return 0
        if "page" in s or "pages" in s:
            return 1
        if "test" in s:
            return 2
        return 3

    java_files.sort(key=score)

    # Java classes → prompt = "Write this class" (full context)
    for p in java_files[:max_files]:
        content = _safe_read(p)
        if len(content) < 300:
            continue
        fqcn = _java_class_hint(p, content)
        examples.append({
            "input": f"Write the Selenium Java class `{fqcn}` exactly as used in our company automation framework.",
            "output": content if cap is None else content[:cap],
        })

    # pom.xml files
    for p in pom_files[:10]:
        content = _safe_read(p)
        if len(content) < 200:
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        examples.append({
            "input": f"Write a Maven `pom.xml` for our Selenium Java framework (file: {rel}).",
            "output": content if cap is None else content[:cap],
        })

    # TestNG suite XMLs (common in enterprise Selenium)
    suite_xmls = [p for p in xml_files if "testng" in p.name.lower() or "suite" in p.name.lower()]
    suite_xmls.sort(key=lambda p: len(str(p)))
    for p in suite_xmls[:25]:
        content = _safe_read(p)
        if len(content) < 200:
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        examples.append({
            "input": f"Write the TestNG suite XML (file: {rel}) used to run our Selenium framework suites.",
            "output": content if cap is None else content[:cap],
        })

    print(f"  Scanned automation repo: {len(examples)} examples from {root}")
    return examples


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output",     default="./finetuning/data")
    parser.add_argument("--scan-tests", default=None)
    parser.add_argument("--scan-automation", default=None, help="Path to existing company automation repo (Selenium/Playwright/Cypress)")
    parser.add_argument("--max-automation-files", type=int, default=250)
    parser.add_argument("--full-context", action="store_true", help="Use full file/content context (no truncation; use with finetune.py --max-seq-len 8192+)")
    parser.add_argument("--max-context-chars", type=int, default=None, help=f"Max chars per content block (default {DEFAULT_MAX_CONTEXT_CHARS}; 0 = no limit)")
    args = parser.parse_args()

    max_ctx = args.max_context_chars if args.max_context_chars is not None else (0 if args.full_context else DEFAULT_MAX_CONTEXT_CHARS)
    if args.full_context and max_ctx == 0:
        print("  Full-context mode: no truncation (use finetune.py --max-seq-len 8192 or 16384)")

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    all_ex = list(EXAMPLES)
    if args.scan_tests:
        all_ex.extend(scan_existing_tests(args.scan_tests, max_context_chars=max_ctx))
    if args.scan_automation:
        all_ex.extend(scan_automation_projects(args.scan_automation, max_files=args.max_automation_files, max_context_chars=max_ctx))

    formatted = to_chat_format(all_ex)
    split     = max(1, int(len(formatted) * 0.9))
    train, val = formatted[:split], formatted[split:] or formatted[:1]

    (out / "train.jsonl").write_text("\n".join(json.dumps(r) for r in train))
    (out / "eval.jsonl").write_text("\n".join(json.dumps(r) for r in val))

    print(f"\nDataset: {len(train)} train, {len(val)} eval")
    print(f"   Output:  {out}/")
    print(f"\nNext: python finetuning/finetune.py")

if __name__ == "__main__":
    main()
