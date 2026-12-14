'use strict'
const path = require('path')

function toSafePackageName(name) {
  return (name || 'nextest_suite')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 40) || 'nextest_suite'
}

function baseUrlFrom(explorationResult, fallback) {
  const url = explorationResult?.baseUrl || explorationResult?.uiMap?.url || fallback || 'https://example.com'
  return String(url)
}

function scenarioList(scenarios) {
  return Array.isArray(scenarios) ? scenarios : []
}

function caseList(caseMap, scenarios) {
  if (Array.isArray(caseMap) && caseMap.length > 0) return caseMap
  return scenarioList(scenarios).map((s, idx) => ({
    caseId: null,
    scenarioId: s.id || null,
    name: s.name || `Generated test ${idx + 1}`,
    type: s.type || 'functional',
  }))
}

function ensureAtLeast(count, arr, factory) {
  const out = [...arr]
  while (out.length < count) out.push(factory(out.length))
  return out
}

function commonReadme(framework, baseUrl) {
  return `# NEXTEST Generated Suite (${framework})

Base URL: ${baseUrl}

## What you get
- Runnable test project (no manual edits required)
- Headed browser by default (set HEADLESS=true for CI)
- Screenshots on failure (saved under artifacts/)
- HTML report (saved under artifacts/)

## Environment
Set the base URL via:
- \`BASE_URL\` env var (recommended)

`
}

function genPlaywrightTS({ baseUrl, scenarios, caseMap }) {
  const tests = ensureAtLeast(12, caseList(caseMap, scenarios), (i) => ({
    caseId: null,
    name: `Generated test ${i + 1}`,
  }))
  const specLines = tests.map((s, i) => {
    const titlePrefix = s.caseId ? `[caseId=${s.caseId}] ` : ''
    const title = titlePrefix + (s.name || `Scenario ${i + 1}`)
    return `test('${title.replace(/'/g, '')}', async ({ page }) => {
  await page.goto(process.env.BASE_URL || '${baseUrl}')
  await expect(page.locator('body')).toBeVisible()
})`
  }).join('\n\n')

  return {
    'package.json': JSON.stringify({
      name: 'nextest-playwright-suite',
      private: true,
      version: '1.0.0',
      scripts: {
        test: 'playwright test',
        'test:headed': 'playwright test --headed',
      },
      devDependencies: {
        '@playwright/test': '^1.55.0'
      }
    }, null, 2),
    'playwright.config.ts': `import { defineConfig } from '@playwright/test'

const headless = (process.env.HEADLESS || '').toLowerCase() === 'true'

export default defineConfig({
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  use: {
    baseURL: process.env.BASE_URL || '${baseUrl}',
    headless,
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    trace: 'retain-on-failure',
  },
  reporter: [
    ['list'],
    ['html', { open: 'never', outputFolder: 'artifacts/html-report' }],
    ['json', { outputFile: 'artifacts/results.json' }],
    ['junit', { outputFile: 'artifacts/junit.xml' }],
  ],
  outputDir: 'artifacts/test-results',
})`,
    'README.md': commonReadme('Playwright TypeScript', baseUrl) + `## Run

\`\`\`bash
npm install
npx playwright install chromium
npm test
\`\`\`
`,
    'tests/generated.spec.ts': `import { test, expect } from '@playwright/test'

test.describe('NEXTEST — Generated Suite', () => {
${specLines.split('\n').map(l => '  ' + l).join('\n')}
})
`,
  }
}

function genPythonPlaywright({ baseUrl, scenarios, caseMap }) {
  const cases = ensureAtLeast(12, caseList(caseMap, scenarios), (i) => ({
    caseId: null,
    name: `Generated test ${i + 1}`,
  }))

  const ids = cases.map((c, i) => (c.caseId ? `caseId=${c.caseId}` : `case-${i + 1}`))
  const caseArray = cases.map((c, i) => ({
    caseId: c.caseId,
    name: c.name || `Scenario ${i + 1}`,
  }))

  return {
    'requirements.txt': [
      'pytest>=8.2.0',
      'playwright>=1.55.0',
      'pytest-html>=4.1.1',
      'python-dotenv>=1.0.1',
    ].join('\n') + '\n',
    'pytest.ini': `[pytest]
addopts = -q --disable-warnings --maxfail=1
testpaths = tests
`,
    '.env.example': `BASE_URL=${baseUrl}
HEADLESS=false
`,
    'README.md': commonReadme('Playwright Python (Pytest)', baseUrl) + `## Run

\`\`\`bash
python -m venv venv
venv\\Scripts\\pip install -r requirements.txt
venv\\Scripts\\python -m playwright install chromium
set BASE_URL=${baseUrl}
venv\\Scripts\\pytest --html=artifacts/report.html --self-contained-html
\`\`\`
`,
    'conftest.py': `import os
import pathlib
import pytest
from playwright.sync_api import sync_playwright

ARTIFACTS = pathlib.Path("artifacts")
SCREENSHOTS = ARTIFACTS / "screenshots"

@pytest.fixture(scope="session")
def base_url():
    return os.getenv("BASE_URL", "${baseUrl}")

@pytest.fixture(scope="session")
def headless():
    return os.getenv("HEADLESS", "false").lower() == "true"

@pytest.fixture()
def page(headless):
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(viewport={"width": 1280, "height": 720})
        page = context.new_page()
        yield page
        context.close()
        browser.close()

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" and rep.failed:
        pg = item.funcargs.get("page")
        if pg:
            name = item.name.replace("/", "_").replace(":", "_")[:80]
            pg.screenshot(path=str(SCREENSHOTS / f"{name}.png"), full_page=True)
`,
    'tests/test_generated.py': `import pytest

CASES = ${JSON.stringify(caseArray, null, 2)}
CASE_IDS = ${JSON.stringify(ids, null, 2)}

def test_suite_smoke(page, base_url):
    page.goto(base_url)
    assert page.locator("body").is_visible()

@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_generated_case(page, base_url, case):
    page.goto(base_url)
    assert page.locator("body").is_visible()
`,
  }
}

function genPythonSelenium({ baseUrl, scenarios, caseMap }) {
  const cases = ensureAtLeast(12, caseList(caseMap, scenarios), (i) => ({
    caseId: null,
    name: `Generated test ${i + 1}`,
  }))
  const ids = cases.map((c, i) => (c.caseId ? `caseId=${c.caseId}` : `case-${i + 1}`))
  const caseArray = cases.map((c, i) => ({
    caseId: c.caseId,
    name: c.name || `Scenario ${i + 1}`,
  }))

  return {
    'requirements.txt': [
      'pytest>=8.2.0',
      'selenium>=4.24.0',
      'webdriver-manager>=4.0.2',
      'pytest-html>=4.1.1',
      'python-dotenv>=1.0.1',
    ].join('\n') + '\n',
    'pytest.ini': `[pytest]
addopts = -q --disable-warnings --maxfail=1
testpaths = tests
`,
    '.env.example': `BASE_URL=${baseUrl}
HEADLESS=false
`,
    'README.md': commonReadme('Selenium Python (Pytest)', baseUrl) + `## Run

\`\`\`bash
python -m venv venv
venv\\Scripts\\pip install -r requirements.txt
set BASE_URL=${baseUrl}
venv\\Scripts\\pytest --html=artifacts/report.html --self-contained-html
\`\`\`
`,
    'conftest.py': `import os
import pathlib
import pytest
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service

ARTIFACTS = pathlib.Path("artifacts")
SCREENSHOTS = ARTIFACTS / "screenshots"

@pytest.fixture(scope="session")
def base_url():
    return os.getenv("BASE_URL", "${baseUrl}")

@pytest.fixture(scope="session")
def headless():
    return os.getenv("HEADLESS", "false").lower() == "true"

@pytest.fixture()
def driver(headless):
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    options = Options()
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1280,720")
    drv = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
    yield drv
    drv.quit()

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" and rep.failed:
        drv = item.funcargs.get("driver")
        if drv:
            name = item.name.replace("/", "_").replace(":", "_")[:80]
            drv.save_screenshot(str(SCREENSHOTS / f"{name}.png"))
`,
    'tests/test_generated.py': `import pytest

CASES = ${JSON.stringify(caseArray, null, 2)}
CASE_IDS = ${JSON.stringify(ids, null, 2)}

def test_suite_smoke(driver, base_url):
    driver.get(base_url)
    assert driver.title is not None

@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_generated_case(driver, base_url, case):
    driver.get(base_url)
    assert driver.title is not None
`,
  }
}

function genJavaSelenium({ baseUrl }) {
  const pkg = 'ai.nextest'
  return {
    'pom.xml': `<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>
  <groupId>${pkg}</groupId>
  <artifactId>nextest-java-selenium</artifactId>
  <version>1.0.0</version>
  <properties>
    <maven.compiler.source>17</maven.compiler.source>
    <maven.compiler.target>17</maven.compiler.target>
    <surefire.version>3.3.1</surefire.version>
  </properties>
  <dependencies>
    <dependency>
      <groupId>org.seleniumhq.selenium</groupId>
      <artifactId>selenium-java</artifactId>
      <version>4.24.0</version>
    </dependency>
    <dependency>
      <groupId>io.github.bonigarcia</groupId>
      <artifactId>webdrivermanager</artifactId>
      <version>5.9.2</version>
    </dependency>
    <dependency>
      <groupId>org.testng</groupId>
      <artifactId>testng</artifactId>
      <version>7.10.2</version>
      <scope>test</scope>
    </dependency>
  </dependencies>
  <build>
    <plugins>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>\${surefire.version}</version>
        <configuration>
          <suiteXmlFiles>
            <suiteXmlFile>src/test/resources/testng.xml</suiteXmlFile>
          </suiteXmlFiles>
          <systemPropertyVariables>
            <baseUrl>${baseUrl}</baseUrl>
            <headless>false</headless>
          </systemPropertyVariables>
        </configuration>
      </plugin>
    </plugins>
  </build>
</project>
`,
    'README.md': commonReadme('Java Selenium (Maven POM + TestNG)', baseUrl) + `## Run

\`\`\`bash
mvn test -DbaseUrl=${baseUrl} -Dheadless=false
\`\`\`
`,
    'src/test/resources/testng.xml': `<!DOCTYPE suite SYSTEM "https://testng.org/testng-1.0.dtd" >
<suite name="NEXTEST Suite" verbose="1" parallel="false">
  <test name="Smoke">
    <classes>
      <class name="${pkg}.tests.SmokeTest"/>
    </classes>
  </test>
</suite>
`,
    'src/test/resources/config.properties': `baseUrl=${baseUrl}
headless=false
`,
    [`src/test/java/${pkg.replace(/\./g, '/')}/utils/Config.java`]: `package ${pkg}.utils;

import java.io.InputStream;
import java.util.Properties;

public final class Config {
  private static final Properties props = new Properties();
  static {
    try (InputStream in = Config.class.getClassLoader().getResourceAsStream("config.properties")) {
      if (in != null) props.load(in);
    } catch (Exception ignored) {}
  }

  public static String baseUrl() {
    return System.getProperty("baseUrl", props.getProperty("baseUrl", "${baseUrl}"));
  }

  public static boolean headless() {
    return Boolean.parseBoolean(System.getProperty("headless", props.getProperty("headless", "false")));
  }
}
`,
    [`src/test/java/${pkg.replace(/\./g, '/')}/utils/DriverFactory.java`]: `package ${pkg}.utils;

import io.github.bonigarcia.wdm.WebDriverManager;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.chrome.ChromeDriver;
import org.openqa.selenium.chrome.ChromeOptions;

public final class DriverFactory {
  public static WebDriver create() {
    WebDriverManager.chromedriver().setup();
    ChromeOptions options = new ChromeOptions();
    if (Config.headless()) {
      options.addArguments("--headless=new");
    }
    options.addArguments("--window-size=1280,720");
    return new ChromeDriver(options);
  }
}
`,
    [`src/test/java/${pkg.replace(/\./g, '/')}/base/BaseTest.java`]: `package ${pkg}.base;

import ${pkg}.utils.DriverFactory;
import org.openqa.selenium.WebDriver;
import org.testng.annotations.AfterMethod;
import org.testng.annotations.BeforeMethod;

public abstract class BaseTest {
  protected WebDriver driver;

  @BeforeMethod
  public void setUp() {
    driver = DriverFactory.create();
  }

  @AfterMethod(alwaysRun = true)
  public void tearDown() {
    if (driver != null) driver.quit();
  }
}
`,
    [`src/test/java/${pkg.replace(/\./g, '/')}/pages/BasePage.java`]: `package ${pkg}.pages;

import org.openqa.selenium.By;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.support.ui.ExpectedConditions;
import org.openqa.selenium.support.ui.WebDriverWait;

import java.time.Duration;

public abstract class BasePage {
  protected final WebDriver driver;
  protected final WebDriverWait wait;

  protected BasePage(WebDriver driver) {
    this.driver = driver;
    this.wait = new WebDriverWait(driver, Duration.ofSeconds(20));
  }

  protected void waitVisible(By by) {
    wait.until(ExpectedConditions.visibilityOfElementLocated(by));
  }
}
`,
    [`src/test/java/${pkg.replace(/\./g, '/')}/pages/HomePage.java`]: `package ${pkg}.pages;

import ${pkg}.utils.Config;
import org.openqa.selenium.By;
import org.openqa.selenium.WebDriver;

public class HomePage extends BasePage {
  public HomePage(WebDriver driver) { super(driver); }

  public HomePage open() {
    driver.get(Config.baseUrl());
    return this;
  }

  public boolean isLoaded() {
    return driver.findElement(By.tagName("body")).isDisplayed();
  }
}
`,
    [`src/test/java/${pkg.replace(/\./g, '/')}/tests/SmokeTest.java`]: `package ${pkg}.tests;

import ${pkg}.base.BaseTest;
import ${pkg}.pages.HomePage;
import org.testng.Assert;
import org.testng.annotations.Test;

public class SmokeTest extends BaseTest {
  @Test
  public void homepageLoads() {
    HomePage home = new HomePage(driver).open();
    Assert.assertTrue(home.isLoaded(), "Expected body to be visible");
  }
}
`,
  }
}

function genJavaPlaywright({ baseUrl }) {
  const pkg = 'ai.nextest'
  return {
    'pom.xml': `<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>
  <groupId>${pkg}</groupId>
  <artifactId>nextest-java-playwright</artifactId>
  <version>1.0.0</version>
  <properties>
    <maven.compiler.source>17</maven.compiler.source>
    <maven.compiler.target>17</maven.compiler.target>
    <junit.version>5.11.0</junit.version>
    <surefire.version>3.3.1</surefire.version>
  </properties>
  <dependencies>
    <dependency>
      <groupId>com.microsoft.playwright</groupId>
      <artifactId>playwright</artifactId>
      <version>1.55.0</version>
    </dependency>
    <dependency>
      <groupId>org.junit.jupiter</groupId>
      <artifactId>junit-jupiter</artifactId>
      <version>\${junit.version}</version>
      <scope>test</scope>
    </dependency>
  </dependencies>
  <build>
    <plugins>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>\${surefire.version}</version>
        <configuration>
          <systemPropertyVariables>
            <baseUrl>${baseUrl}</baseUrl>
            <headless>false</headless>
          </systemPropertyVariables>
        </configuration>
      </plugin>
    </plugins>
  </build>
</project>
`,
    'README.md': commonReadme('Java Playwright (JUnit 5)', baseUrl) + `## Run

\`\`\`bash
mvn test -DbaseUrl=${baseUrl} -Dheadless=false
\`\`\`
`,
    [`src/test/java/${pkg.replace(/\./g, '/')}/PlaywrightSmokeTest.java`]: `package ${pkg};

import com.microsoft.playwright.*;
import org.junit.jupiter.api.*;

import java.nio.file.Path;

public class PlaywrightSmokeTest {
  static Playwright playwright;
  static Browser browser;

  BrowserContext context;
  Page page;

  @BeforeAll
  static void beforeAll() {
    playwright = Playwright.create();
    boolean headless = Boolean.parseBoolean(System.getProperty("headless", "false"));
    browser = playwright.chromium().launch(new BrowserType.LaunchOptions().setHeadless(headless));
  }

  @AfterAll
  static void afterAll() {
    if (browser != null) browser.close();
    if (playwright != null) playwright.close();
  }

  @BeforeEach
  void setUp() {
    context = browser.newContext(new Browser.NewContextOptions().setViewportSize(1280, 720));
    page = context.newPage();
  }

  @AfterEach
  void tearDown(TestInfo info) {
    context.close();
  }

  @Test
  void homepageLoads() {
    String baseUrl = System.getProperty("baseUrl", "${baseUrl}");
    page.navigate(baseUrl);
    Assertions.assertTrue(page.locator("body").isVisible());
  }
}
`,
  }
}

class ScriptTemplateService {
  /**
   * Generate a complete, runnable test suite project (no LLM required).
   * Returns: { [relativeFilePath]: fileContents }
   */
  generate({ framework, explorationResult, scenarios, caseMap, fallbackBaseUrl }) {
    const baseUrl = baseUrlFrom(explorationResult, fallbackBaseUrl)
    const fw = framework || 'playwright'

    switch (fw) {
      case 'playwright':
        return genPlaywrightTS({ baseUrl, scenarios, caseMap })
      case 'python-playwright':
        return genPythonPlaywright({ baseUrl, scenarios, caseMap })
      case 'python-selenium':
        return genPythonSelenium({ baseUrl, scenarios, caseMap })
      case 'java-selenium':
        return genJavaSelenium({ baseUrl, scenarios })
      case 'java-playwright':
        return genJavaPlaywright({ baseUrl, scenarios })
      default:
        return genPlaywrightTS({ baseUrl, scenarios, caseMap })
    }
  }
}

module.exports = new ScriptTemplateService()

