"""
NEXTEST AI — Complete Selenium Java Framework Training Data
============================================================
Mirrors the exact structure of AutomationFramework:

  src/
    main/java/
      base/           BaseTest, DriverManager, BrowserFactory
      pages/          BasePage + all page objects
      components/     Reusable UI components (Header, Modal, Table, Form)
      utils/          WaitUtils, JavaScriptUtils, ScreenshotUtils, ExcelUtils, ConfigReader
      listeners/      TestNGListener, ExtentReportListener, RetryAnalyzer
      models/         Data model POJOs (UserData, ProductData, OrderData)
      constants/      AppConstants, ElementConstants, MessageConstants
      enums/          Browser, Environment, UserRole, Status
    test/java/
      tests/          Test classes (Login, Register, Cart, Checkout, Search, Dashboard)
      dataproviders/  TestNG DataProviders
    resources/
      config/         config.properties, test-data.xlsx
      testng.xml
      log4j.properties

Each example below is a complete, production-grade Java file.
The model learns the EXACT patterns: imports, annotations, naming, structure.
"""

# Every example is: input = "description of what to generate"
#                   output = complete Java file content

SELENIUM_JAVA_FRAMEWORK = [

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 1: BASE / DRIVER MANAGEMENT
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Write the DriverManager class for a Selenium Java framework that uses ThreadLocal for parallel test execution, supports Chrome/Firefox/Edge/Safari, headless mode, and remote WebDriver (Selenium Grid).",
        "output": """\
// src/main/java/base/DriverManager.java
package base;

import enums.Browser;
import io.github.bonigarcia.wdm.WebDriverManager;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.chrome.ChromeDriver;
import org.openqa.selenium.chrome.ChromeOptions;
import org.openqa.selenium.edge.EdgeDriver;
import org.openqa.selenium.edge.EdgeOptions;
import org.openqa.selenium.firefox.FirefoxDriver;
import org.openqa.selenium.firefox.FirefoxOptions;
import org.openqa.selenium.remote.RemoteWebDriver;
import org.openqa.selenium.safari.SafariDriver;
import utils.ConfigReader;

import java.net.MalformedURLException;
import java.net.URL;
import java.time.Duration;

/**
 * Thread-safe WebDriver manager for parallel test execution.
 * Each thread gets its own WebDriver instance via ThreadLocal.
 */
public class DriverManager {

    private static final Logger log = LogManager.getLogger(DriverManager.class);
    private static final ThreadLocal<WebDriver> driverThread = new ThreadLocal<>();

    private DriverManager() {}

    public static WebDriver getDriver() {
        if (driverThread.get() == null) {
            throw new IllegalStateException("WebDriver not initialized. Call initDriver() first.");
        }
        return driverThread.get();
    }

    public static void initDriver(Browser browser) {
        WebDriver driver;
        boolean headless  = Boolean.parseBoolean(ConfigReader.get("headless", "false"));
        boolean useGrid   = Boolean.parseBoolean(ConfigReader.get("use.grid", "false"));
        String  gridUrl   = ConfigReader.get("grid.url", "http://localhost:4444/wd/hub");

        log.info("Initializing {} driver | headless={} | grid={}", browser, headless, useGrid);

        try {
            if (useGrid) {
                driver = createRemoteDriver(browser, headless, gridUrl);
            } else {
                driver = createLocalDriver(browser, headless);
            }

            driver.manage().window().maximize();
            driver.manage().timeouts().pageLoadTimeout(Duration.ofSeconds(
                Long.parseLong(ConfigReader.get("page.load.timeout", "30"))
            ));
            driver.manage().timeouts().implicitlyWait(Duration.ofSeconds(
                Long.parseLong(ConfigReader.get("implicit.wait", "0"))
            ));

            driverThread.set(driver);
            log.info("Driver initialized: {}", driver.getClass().getSimpleName());

        } catch (Exception e) {
            log.error("Failed to initialize driver: {}", e.getMessage());
            throw new RuntimeException("Driver initialization failed", e);
        }
    }

    private static WebDriver createLocalDriver(Browser browser, boolean headless) {
        return switch (browser) {
            case CHROME -> {
                WebDriverManager.chromedriver().setup();
                ChromeOptions opts = buildChromeOptions(headless);
                yield new ChromeDriver(opts);
            }
            case FIREFOX -> {
                WebDriverManager.firefoxdriver().setup();
                FirefoxOptions opts = new FirefoxOptions();
                if (headless) opts.addArguments("--headless");
                yield new FirefoxDriver(opts);
            }
            case EDGE -> {
                WebDriverManager.edgedriver().setup();
                EdgeOptions opts = new EdgeOptions();
                if (headless) opts.addArguments("--headless");
                yield new EdgeDriver(opts);
            }
            case SAFARI -> new SafariDriver();
        };
    }

    private static WebDriver createRemoteDriver(Browser browser, boolean headless, String gridUrl)
            throws MalformedURLException {
        return switch (browser) {
            case CHROME  -> new RemoteWebDriver(new URL(gridUrl), buildChromeOptions(headless));
            case FIREFOX -> {
                FirefoxOptions opts = new FirefoxOptions();
                if (headless) opts.addArguments("--headless");
                yield new RemoteWebDriver(new URL(gridUrl), opts);
            }
            case EDGE -> {
                EdgeOptions opts = new EdgeOptions();
                if (headless) opts.addArguments("--headless");
                yield new RemoteWebDriver(new URL(gridUrl), opts);
            }
            default -> throw new IllegalArgumentException("Browser not supported on Grid: " + browser);
        };
    }

    private static ChromeOptions buildChromeOptions(boolean headless) {
        ChromeOptions opts = new ChromeOptions();
        if (headless) {
            opts.addArguments("--headless=new");
        }
        opts.addArguments(
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--window-size=1920,1080",
            "--disable-extensions",
            "--disable-infobars",
            "--disable-notifications",
            "--remote-allow-origins=*"
        );
        // Disable save-password popup
        opts.setExperimentalOption("excludeSwitches", java.util.List.of("enable-automation"));
        opts.setExperimentalOption("useAutomationExtension", false);
        return opts;
    }

    public static void quitDriver() {
        if (driverThread.get() != null) {
            try {
                driverThread.get().quit();
                log.info("Driver quit successfully");
            } catch (Exception e) {
                log.warn("Error quitting driver: {}", e.getMessage());
            } finally {
                driverThread.remove();
            }
        }
    }
}"""
    },

    {
        "input": "Write the BaseTest class for a Selenium Java TestNG framework with @BeforeSuite, @BeforeMethod, @AfterMethod, @AfterSuite, using DriverManager, ConfigReader, and ExtentReportManager.",
        "output": """\
// src/main/java/base/BaseTest.java
package base;

import com.aventstack.extentreports.Status;
import enums.Browser;
import listeners.ExtentReportManager;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.WebDriver;
import org.testng.ITestResult;
import org.testng.annotations.*;
import utils.ConfigReader;
import utils.ScreenshotUtils;

/**
 * Base class for all test classes.
 * Manages driver lifecycle, reporting, and test setup/teardown.
 */
public class BaseTest {

    protected static final Logger log = LogManager.getLogger(BaseTest.class);

    @BeforeSuite(alwaysRun = true)
    public void suiteSetup() {
        log.info("========== TEST SUITE STARTED ==========");
        ExtentReportManager.initReports();
    }

    @BeforeMethod(alwaysRun = true)
    @Parameters({"browser", "environment"})
    public void setUp(
        @Optional("chrome")      String browserParam,
        @Optional("staging")     String environment
    ) {
        Browser browser = Browser.valueOf(browserParam.toUpperCase());
        ConfigReader.setEnvironment(environment);

        log.info("Setting up test | browser={} | env={}", browser, environment);
        DriverManager.initDriver(browser);

        // Navigate to base URL
        String baseUrl = ConfigReader.get("base.url");
        getDriver().get(baseUrl);
        log.info("Navigated to: {}", baseUrl);
    }

    @AfterMethod(alwaysRun = true)
    public void tearDown(ITestResult result) {
        String testName = result.getMethod().getMethodName();

        switch (result.getStatus()) {
            case ITestResult.SUCCESS -> {
                log.info("✅ PASS: {}", testName);
                ExtentReportManager.logStatus(Status.PASS, "Test passed: " + testName);
            }
            case ITestResult.FAILURE -> {
                log.error("❌ FAIL: {} — {}", testName, result.getThrowable().getMessage());
                String screenshotPath = ScreenshotUtils.capture(getDriver(), testName);
                ExtentReportManager.logStatus(Status.FAIL,
                    "Test failed: " + result.getThrowable().getMessage());
                ExtentReportManager.attachScreenshot(screenshotPath);
            }
            case ITestResult.SKIP -> {
                log.warn("⚠ SKIP: {}", testName);
                ExtentReportManager.logStatus(Status.SKIP, "Test skipped: " + testName);
            }
        }

        DriverManager.quitDriver();
    }

    @AfterSuite(alwaysRun = true)
    public void suiteTearDown() {
        ExtentReportManager.flushReports();
        log.info("========== TEST SUITE FINISHED ==========");
    }

    /**
     * Convenience method — access driver without static import.
     */
    protected WebDriver getDriver() {
        return DriverManager.getDriver();
    }

    /**
     * Pause test execution for debugging (use sparingly).
     */
    protected void sleep(long millis) {
        try {
            Thread.sleep(millis);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}"""
    },

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 2: BASE PAGE + WAIT UTILS
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Write a complete BasePage class for a Selenium Java Page Object Model framework with explicit waits, JavaScript executor helpers, scroll methods, dropdown handling, and element interaction methods.",
        "output": """\
// src/main/java/pages/BasePage.java
package pages;

import base.DriverManager;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.*;
import org.openqa.selenium.interactions.Actions;
import org.openqa.selenium.support.ui.*;
import utils.JavaScriptUtils;
import utils.WaitUtils;

import java.time.Duration;
import java.util.List;
import java.util.stream.Collectors;

/**
 * BasePage — parent of every Page Object.
 * Provides all common Selenium interactions with built-in waits and logging.
 */
public abstract class BasePage {

    protected final Logger log = LogManager.getLogger(getClass());
    protected WebDriver driver;
    protected WebDriverWait wait;
    protected Actions actions;

    protected BasePage() {
        this.driver  = DriverManager.getDriver();
        this.wait    = new WebDriverWait(driver, Duration.ofSeconds(15));
        this.actions = new Actions(driver);
    }

    // ── Navigation ────────────────────────────────────────────────────────────

    protected void navigateTo(String path) {
        String url = driver.getCurrentUrl().replaceAll("/[^/]*$", "") + path;
        driver.get(url);
        waitForPageLoad();
        log.info("Navigated to: {}", url);
    }

    protected void waitForPageLoad() {
        wait.until(d -> ((JavascriptExecutor) d)
            .executeScript("return document.readyState").equals("complete"));
    }

    protected String getCurrentUrl() { return driver.getCurrentUrl(); }
    protected String getPageTitle()  { return driver.getTitle(); }

    // ── Click ─────────────────────────────────────────────────────────────────

    protected void click(By locator) {
        WebElement el = waitForClickable(locator);
        scrollIntoView(el);
        try {
            el.click();
        } catch (ElementClickInterceptedException e) {
            log.warn("Normal click intercepted, using JS click: {}", locator);
            JavaScriptUtils.click(driver, el);
        }
        log.debug("Clicked: {}", locator);
    }

    protected void click(WebElement element) {
        waitForClickable(element);
        scrollIntoView(element);
        try {
            element.click();
        } catch (ElementClickInterceptedException e) {
            JavaScriptUtils.click(driver, element);
        }
    }

    // ── Type / Fill ───────────────────────────────────────────────────────────

    protected void type(By locator, String text) {
        WebElement el = waitForVisible(locator);
        el.clear();
        el.sendKeys(text);
        log.debug("Typed '{}' into: {}", text, locator);
    }

    protected void type(WebElement element, String text) {
        waitForVisible(element);
        element.clear();
        element.sendKeys(text);
    }

    protected void clearAndType(By locator, String text) {
        WebElement el = waitForVisible(locator);
        el.sendKeys(Keys.CONTROL + "a");
        el.sendKeys(Keys.DELETE);
        el.sendKeys(text);
    }

    protected void pressEnter(By locator) {
        waitForVisible(locator).sendKeys(Keys.ENTER);
    }

    // ── Select / Dropdown ─────────────────────────────────────────────────────

    protected void selectByText(By locator, String visibleText) {
        new Select(waitForVisible(locator)).selectByVisibleText(visibleText);
        log.debug("Selected '{}' from: {}", visibleText, locator);
    }

    protected void selectByValue(By locator, String value) {
        new Select(waitForVisible(locator)).selectByValue(value);
    }

    protected String getSelectedOption(By locator) {
        return new Select(waitForVisible(locator)).getFirstSelectedOption().getText().trim();
    }

    // ── Checkbox / Radio ──────────────────────────────────────────────────────

    protected void check(By locator) {
        WebElement el = waitForClickable(locator);
        if (!el.isSelected()) el.click();
    }

    protected void uncheck(By locator) {
        WebElement el = waitForClickable(locator);
        if (el.isSelected()) el.click();
    }

    protected boolean isChecked(By locator) {
        return waitForVisible(locator).isSelected();
    }

    // ── Get Text / Attribute ──────────────────────────────────────────────────

    protected String getText(By locator) {
        return waitForVisible(locator).getText().trim();
    }

    protected String getAttribute(By locator, String attr) {
        return waitForVisible(locator).getAttribute(attr);
    }

    protected String getValue(By locator) {
        return getAttribute(locator, "value");
    }

    protected List<String> getAllTexts(By locator) {
        return driver.findElements(locator).stream()
            .map(el -> el.getText().trim())
            .collect(Collectors.toList());
    }

    // ── Visibility / Presence ─────────────────────────────────────────────────

    protected boolean isDisplayed(By locator) {
        try {
            return waitForVisible(locator).isDisplayed();
        } catch (TimeoutException | NoSuchElementException e) {
            return false;
        }
    }

    protected boolean isDisplayed(By locator, int timeoutSecs) {
        try {
            new WebDriverWait(driver, Duration.ofSeconds(timeoutSecs))
                .until(ExpectedConditions.visibilityOfElementLocated(locator));
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    protected boolean isEnabled(By locator) {
        return driver.findElement(locator).isEnabled();
    }

    protected int getElementCount(By locator) {
        return driver.findElements(locator).size();
    }

    // ── Waits ─────────────────────────────────────────────────────────────────

    protected WebElement waitForVisible(By locator) {
        return wait.until(ExpectedConditions.visibilityOfElementLocated(locator));
    }

    protected WebElement waitForVisible(WebElement element) {
        return wait.until(ExpectedConditions.visibilityOf(element));
    }

    protected WebElement waitForClickable(By locator) {
        return wait.until(ExpectedConditions.elementToBeClickable(locator));
    }

    protected WebElement waitForClickable(WebElement element) {
        return wait.until(ExpectedConditions.elementToBeClickable(element));
    }

    protected void waitForInvisible(By locator) {
        wait.until(ExpectedConditions.invisibilityOfElementLocated(locator));
    }

    protected void waitForText(By locator, String text) {
        wait.until(ExpectedConditions.textToBePresentInElementLocated(locator, text));
    }

    protected void waitForUrl(String urlFragment) {
        wait.until(ExpectedConditions.urlContains(urlFragment));
    }

    // ── Scroll ────────────────────────────────────────────────────────────────

    protected void scrollIntoView(WebElement element) {
        JavaScriptUtils.scrollIntoView(driver, element);
    }

    protected void scrollIntoView(By locator) {
        scrollIntoView(driver.findElement(locator));
    }

    protected void scrollToTop()    { JavaScriptUtils.scrollTo(driver, 0, 0); }
    protected void scrollToBottom() { JavaScriptUtils.scrollToBottom(driver); }

    // ── Mouse Actions ─────────────────────────────────────────────────────────

    protected void hover(By locator) {
        actions.moveToElement(waitForVisible(locator)).perform();
    }

    protected void hoverAndClick(By hoverTarget, By clickTarget) {
        actions.moveToElement(waitForVisible(hoverTarget)).perform();
        WaitUtils.sleep(300);
        click(clickTarget);
    }

    protected void dragAndDrop(By source, By target) {
        actions.dragAndDrop(
            waitForVisible(source),
            waitForVisible(target)
        ).perform();
    }

    // ── Alert ─────────────────────────────────────────────────────────────────

    protected void acceptAlert() {
        wait.until(ExpectedConditions.alertIsPresent()).accept();
    }

    protected void dismissAlert() {
        wait.until(ExpectedConditions.alertIsPresent()).dismiss();
    }

    protected String getAlertText() {
        return wait.until(ExpectedConditions.alertIsPresent()).getText();
    }

    // ── Frame ─────────────────────────────────────────────────────────────────

    protected void switchToFrame(By locator) {
        driver.switchTo().frame(waitForVisible(locator));
    }

    protected void switchToDefaultContent() {
        driver.switchTo().defaultContent();
    }

    // ── Window ────────────────────────────────────────────────────────────────

    protected void switchToNewWindow() {
        String current = driver.getWindowHandle();
        wait.until(d -> d.getWindowHandles().size() > 1);
        driver.getWindowHandles().stream()
            .filter(h -> !h.equals(current))
            .findFirst()
            .ifPresent(h -> driver.switchTo().window(h));
    }

    protected void closeCurrentWindowAndSwitch() {
        driver.close();
        driver.switchTo().window(driver.getWindowHandles().iterator().next());
    }
}"""
    },

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 3: UTILITIES
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Write WaitUtils, JavaScriptUtils, and ScreenshotUtils utility classes for a Selenium Java framework.",
        "output": """\
// src/main/java/utils/WaitUtils.java
package utils;

import base.DriverManager;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.*;
import org.openqa.selenium.support.ui.*;
import java.time.Duration;

public class WaitUtils {
    private static final Logger log = LogManager.getLogger(WaitUtils.class);

    private WaitUtils() {}

    public static WebElement waitForVisible(By locator, int timeoutSecs) {
        return new WebDriverWait(DriverManager.getDriver(), Duration.ofSeconds(timeoutSecs))
            .until(ExpectedConditions.visibilityOfElementLocated(locator));
    }

    public static WebElement waitForClickable(By locator, int timeoutSecs) {
        return new WebDriverWait(DriverManager.getDriver(), Duration.ofSeconds(timeoutSecs))
            .until(ExpectedConditions.elementToBeClickable(locator));
    }

    public static boolean waitForInvisible(By locator, int timeoutSecs) {
        try {
            return new WebDriverWait(DriverManager.getDriver(), Duration.ofSeconds(timeoutSecs))
                .until(ExpectedConditions.invisibilityOfElementLocated(locator));
        } catch (TimeoutException e) {
            return false;
        }
    }

    public static void waitForPageLoad() {
        new WebDriverWait(DriverManager.getDriver(), Duration.ofSeconds(30))
            .until(d -> ((JavascriptExecutor) d)
                .executeScript("return document.readyState").equals("complete"));
    }

    public static void waitForAjax() {
        new WebDriverWait(DriverManager.getDriver(), Duration.ofSeconds(15))
            .until(d -> {
                Object jQueryActive = ((JavascriptExecutor) d)
                    .executeScript("return (typeof jQuery !== 'undefined') ? jQuery.active : 0");
                return "0".equals(String.valueOf(jQueryActive));
            });
    }

    public static void waitForSpinnerToDisappear(By spinnerLocator) {
        try {
            new WebDriverWait(DriverManager.getDriver(), Duration.ofSeconds(3))
                .until(ExpectedConditions.visibilityOfElementLocated(spinnerLocator));
        } catch (TimeoutException ignored) {}
        waitForInvisible(spinnerLocator, 30);
    }

    public static void sleep(long millis) {
        try {
            Thread.sleep(millis);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/utils/JavaScriptUtils.java
package utils;

import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.*;

public class JavaScriptUtils {
    private static final Logger log = LogManager.getLogger(JavaScriptUtils.class);

    private JavaScriptUtils() {}

    private static JavascriptExecutor js(WebDriver driver) {
        return (JavascriptExecutor) driver;
    }

    public static void click(WebDriver driver, WebElement element) {
        js(driver).executeScript("arguments[0].click();", element);
    }

    public static void scrollIntoView(WebDriver driver, WebElement element) {
        js(driver).executeScript(
            "arguments[0].scrollIntoView({block: 'center', inline: 'center'});", element);
        WaitUtils.sleep(200);
    }

    public static void scrollTo(WebDriver driver, int x, int y) {
        js(driver).executeScript("window.scrollTo(arguments[0], arguments[1]);", x, y);
    }

    public static void scrollToBottom(WebDriver driver) {
        js(driver).executeScript("window.scrollTo(0, document.body.scrollHeight);");
    }

    public static void highlightElement(WebDriver driver, WebElement element) {
        String original = element.getAttribute("style");
        js(driver).executeScript("arguments[0].style.border='3px solid red';", element);
        WaitUtils.sleep(500);
        js(driver).executeScript("arguments[0].setAttribute('style', arguments[1]);", element, original);
    }

    public static void setValue(WebDriver driver, WebElement element, String value) {
        js(driver).executeScript("arguments[0].value=arguments[1];", element, value);
    }

    public static Object executeScript(WebDriver driver, String script, Object... args) {
        return js(driver).executeScript(script, args);
    }

    public static boolean isElementInViewport(WebDriver driver, WebElement element) {
        return (Boolean) js(driver).executeScript(
            "var rect = arguments[0].getBoundingClientRect();" +
            "return (rect.top >= 0 && rect.left >= 0 && " +
            "rect.bottom <= window.innerHeight && rect.right <= window.innerWidth);",
            element
        );
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/utils/ScreenshotUtils.java
package utils;

import base.DriverManager;
import org.apache.commons.io.FileUtils;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.*;
import java.io.File;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;

public class ScreenshotUtils {
    private static final Logger log  = LogManager.getLogger(ScreenshotUtils.class);
    private static final String DIR  = System.getProperty("screenshot.dir", "test-output/screenshots");
    private static final String DATE = new SimpleDateFormat("yyyyMMdd").format(new Date());

    private ScreenshotUtils() {}

    public static String capture(WebDriver driver, String testName) {
        String safeName = testName.replaceAll("[^a-zA-Z0-9._-]", "_");
        String timestamp = new SimpleDateFormat("HHmmss_SSS").format(new Date());
        String fileName  = safeName + "_" + timestamp + ".png";
        String filePath  = DIR + "/" + DATE + "/" + fileName;

        try {
            File src  = ((TakesScreenshot) driver).getScreenshotAs(OutputType.FILE);
            File dest = new File(filePath);
            dest.getParentFile().mkdirs();
            FileUtils.copyFile(src, dest);
            log.info("Screenshot saved: {}", filePath);
            return dest.getAbsolutePath();
        } catch (IOException e) {
            log.error("Screenshot failed for {}: {}", testName, e.getMessage());
            return null;
        }
    }

    public static String captureElement(WebElement element, String name) {
        String filePath = DIR + "/" + DATE + "/" + name + "_element.png";
        try {
            File src  = element.getScreenshotAs(OutputType.FILE);
            File dest = new File(filePath);
            dest.getParentFile().mkdirs();
            FileUtils.copyFile(src, dest);
            return dest.getAbsolutePath();
        } catch (IOException e) {
            log.error("Element screenshot failed: {}", e.getMessage());
            return null;
        }
    }
}"""
    },

    {
        "input": "Write ConfigReader and ExcelUtils utility classes for a Selenium Java automation framework — ConfigReader reads config.properties by environment, ExcelUtils reads test data from Excel using Apache POI.",
        "output": """\
// src/main/java/utils/ConfigReader.java
package utils;

import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import java.io.*;
import java.util.HashMap;
import java.util.Map;
import java.util.Properties;

/**
 * Reads configuration from:
 *   src/test/resources/config/config.properties
 *   src/test/resources/config/{environment}.properties  (overrides)
 * System properties take highest priority.
 */
public class ConfigReader {

    private static final Logger log    = LogManager.getLogger(ConfigReader.class);
    private static final Map<String, Properties> cache = new HashMap<>();
    private static String currentEnvironment = "staging";

    private ConfigReader() {}

    public static void setEnvironment(String env) {
        currentEnvironment = env.toLowerCase();
        log.info("Environment set to: {}", currentEnvironment);
    }

    public static String get(String key) {
        String value = System.getProperty(key);
        if (value != null) return value;

        value = getEnvProperties().getProperty(key);
        if (value != null) return value;

        value = getBaseProperties().getProperty(key);
        if (value == null) {
            throw new RuntimeException("Property not found: " + key +
                " (checked config.properties + " + currentEnvironment + ".properties)");
        }
        return value;
    }

    public static String get(String key, String defaultValue) {
        try {
            return get(key);
        } catch (RuntimeException e) {
            return defaultValue;
        }
    }

    private static Properties getBaseProperties() {
        return cache.computeIfAbsent("base", k -> loadFile("config/config.properties"));
    }

    private static Properties getEnvProperties() {
        return cache.computeIfAbsent(currentEnvironment, k ->
            loadFile("config/" + currentEnvironment + ".properties"));
    }

    private static Properties loadFile(String relativePath) {
        Properties props = new Properties();
        String fullPath = "src/test/resources/" + relativePath;
        try (InputStream is = new FileInputStream(fullPath)) {
            props.load(is);
            log.debug("Loaded: {}", fullPath);
        } catch (FileNotFoundException e) {
            log.debug("Config file not found (ok if optional): {}", fullPath);
        } catch (IOException e) {
            log.error("Error loading {}: {}", fullPath, e.getMessage());
        }
        return props;
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/utils/ExcelUtils.java
package utils;

import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.apache.poi.ss.usermodel.*;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import java.io.*;
import java.util.*;

/**
 * Reads test data from Excel .xlsx files.
 * Column headers in row 1 become map keys.
 * Usage:
 *   List<Map<String,String>> data = ExcelUtils.readSheet("test-data.xlsx", "LoginData");
 *   for (Map<String,String> row : data) {
 *       String email = row.get("email");
 *   }
 */
public class ExcelUtils {

    private static final Logger log = LogManager.getLogger(ExcelUtils.class);
    private static final String BASE_PATH = "src/test/resources/testdata/";

    private ExcelUtils() {}

    public static List<Map<String, String>> readSheet(String fileName, String sheetName) {
        List<Map<String, String>> data    = new ArrayList<>();
        String filePath = BASE_PATH + fileName;

        try (FileInputStream fis = new FileInputStream(filePath);
             Workbook workbook   = new XSSFWorkbook(fis)) {

            Sheet sheet = workbook.getSheet(sheetName);
            if (sheet == null) throw new RuntimeException("Sheet not found: " + sheetName);

            Row headerRow = sheet.getRow(0);
            if (headerRow == null) throw new RuntimeException("Header row is missing in: " + sheetName);

            int colCount = headerRow.getLastCellNum();

            for (int r = 1; r <= sheet.getLastRowNum(); r++) {
                Row row = sheet.getRow(r);
                if (isRowEmpty(row)) continue;

                Map<String, String> rowData = new LinkedHashMap<>();
                for (int c = 0; c < colCount; c++) {
                    String header = getCellValue(headerRow.getCell(c));
                    String value  = getCellValue(row == null ? null : row.getCell(c));
                    rowData.put(header.trim(), value.trim());
                }
                data.add(rowData);
            }
            log.info("Read {} rows from {}:{}", data.size(), fileName, sheetName);

        } catch (IOException e) {
            throw new RuntimeException("Failed to read Excel file: " + filePath, e);
        }
        return data;
    }

    /**
     * Convert sheet data to Object[][] for TestNG @DataProvider.
     */
    public static Object[][] toDataProvider(String fileName, String sheetName) {
        List<Map<String, String>> rows = readSheet(fileName, sheetName);
        Object[][] result = new Object[rows.size()][1];
        for (int i = 0; i < rows.size(); i++) {
            result[i][0] = rows.get(i);
        }
        return result;
    }

    private static String getCellValue(Cell cell) {
        if (cell == null) return "";
        return switch (cell.getCellType()) {
            case STRING  -> cell.getStringCellValue();
            case NUMERIC -> DateUtil.isCellDateFormatted(cell)
                ? cell.getLocalDateTimeCellValue().toString()
                : String.valueOf((long) cell.getNumericCellValue());
            case BOOLEAN -> String.valueOf(cell.getBooleanCellValue());
            case FORMULA -> cell.getCellFormula();
            default      -> "";
        };
    }

    private static boolean isRowEmpty(Row row) {
        if (row == null) return true;
        for (int c = row.getFirstCellNum(); c < row.getLastCellNum(); c++) {
            Cell cell = row.getCell(c);
            if (cell != null && cell.getCellType() != CellType.BLANK &&
                !getCellValue(cell).isEmpty()) return false;
        }
        return true;
    }
}"""
    },

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 4: LISTENERS & REPORTING
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Write an ExtentReportManager and TestNG ITestListener for a Selenium Java framework that generates HTML reports with screenshots on failure.",
        "output": """\
// src/main/java/listeners/ExtentReportManager.java
package listeners;

import com.aventstack.extentreports.ExtentReports;
import com.aventstack.extentreports.ExtentTest;
import com.aventstack.extentreports.MediaEntityBuilder;
import com.aventstack.extentreports.Status;
import com.aventstack.extentreports.reporter.ExtentSparkReporter;
import com.aventstack.extentreports.reporter.configuration.Theme;
import utils.ConfigReader;
import java.text.SimpleDateFormat;
import java.util.Date;

public class ExtentReportManager {

    private static ExtentReports extent;
    private static final ThreadLocal<ExtentTest> testThread = new ThreadLocal<>();

    private ExtentReportManager() {}

    public static void initReports() {
        String timestamp  = new SimpleDateFormat("yyyyMMdd_HHmmss").format(new Date());
        String reportPath = "test-output/reports/NEXTEST_Report_" + timestamp + ".html";

        ExtentSparkReporter spark = new ExtentSparkReporter(reportPath);
        spark.config().setTheme(Theme.DARK);
        spark.config().setDocumentTitle("NEXTEST Automation Report");
        spark.config().setReportName("Test Execution Report");
        spark.config().setTimeStampFormat("MMM dd, yyyy HH:mm:ss");

        extent = new ExtentReports();
        extent.attachReporter(spark);
        extent.setSystemInfo("Environment", ConfigReader.get("environment", "staging"));
        extent.setSystemInfo("Browser",     ConfigReader.get("browser", "chrome"));
        extent.setSystemInfo("OS",          System.getProperty("os.name"));
        extent.setSystemInfo("Java",        System.getProperty("java.version"));
        extent.setSystemInfo("Tester",      System.getProperty("user.name"));
    }

    public static void createTest(String testName, String description) {
        ExtentTest test = extent.createTest(testName, description);
        testThread.set(test);
    }

    public static void logStatus(Status status, String message) {
        if (testThread.get() != null) {
            testThread.get().log(status, message);
        }
    }

    public static void logInfo(String message) {
        logStatus(Status.INFO, message);
    }

    public static void attachScreenshot(String screenshotPath) {
        if (testThread.get() != null && screenshotPath != null) {
            testThread.get().fail("Failure screenshot",
                MediaEntityBuilder.createScreenCaptureFromPath(screenshotPath).build());
        }
    }

    public static void flushReports() {
        if (extent != null) {
            extent.flush();
            testThread.remove();
        }
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/listeners/TestNGListener.java
package listeners;

import com.aventstack.extentreports.Status;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.testng.*;
import utils.ScreenshotUtils;
import base.DriverManager;

public class TestNGListener implements ITestListener, ISuiteListener {

    private static final Logger log = LogManager.getLogger(TestNGListener.class);

    @Override
    public void onStart(ISuite suite) {
        log.info("▶ Suite started: {}", suite.getName());
        ExtentReportManager.initReports();
    }

    @Override
    public void onFinish(ISuite suite) {
        ExtentReportManager.flushReports();
        log.info("■ Suite finished: {}", suite.getName());
    }

    @Override
    public void onTestStart(ITestResult result) {
        String name = result.getMethod().getMethodName();
        String desc = result.getMethod().getDescription();
        log.info("▶ Test started: {}", name);
        ExtentReportManager.createTest(name, desc);
        ExtentReportManager.logInfo("Starting test: " + name);
    }

    @Override
    public void onTestSuccess(ITestResult result) {
        log.info("✅ PASS: {}", result.getMethod().getMethodName());
        ExtentReportManager.logStatus(Status.PASS, "Test passed");
    }

    @Override
    public void onTestFailure(ITestResult result) {
        String testName = result.getMethod().getMethodName();
        log.error("❌ FAIL: {} | {}", testName, result.getThrowable().getMessage());

        try {
            String path = ScreenshotUtils.capture(DriverManager.getDriver(), testName);
            ExtentReportManager.logStatus(Status.FAIL,
                "FAILED: " + result.getThrowable().getMessage());
            ExtentReportManager.attachScreenshot(path);
        } catch (Exception e) {
            log.warn("Could not attach screenshot: {}", e.getMessage());
        }
    }

    @Override
    public void onTestSkipped(ITestResult result) {
        log.warn("⚠ SKIP: {}", result.getMethod().getMethodName());
        ExtentReportManager.logStatus(Status.SKIP,
            "Skipped: " + (result.getThrowable() != null ? result.getThrowable().getMessage() : ""));
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/listeners/RetryAnalyzer.java
package listeners;

import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.testng.IRetryAnalyzer;
import org.testng.ITestResult;
import utils.ConfigReader;

/**
 * Retries flaky tests up to MAX_RETRY times.
 * Usage: @Test(retryAnalyzer = RetryAnalyzer.class)
 */
public class RetryAnalyzer implements IRetryAnalyzer {

    private static final Logger log = LogManager.getLogger(RetryAnalyzer.class);
    private static final int MAX_RETRY = Integer.parseInt(
        ConfigReader.get("retry.count", "1")
    );
    private int retryCount = 0;

    @Override
    public boolean retry(ITestResult result) {
        if (retryCount < MAX_RETRY) {
            retryCount++;
            log.warn("Retrying '{}' ({}/{})",
                result.getMethod().getMethodName(), retryCount, MAX_RETRY);
            return true;
        }
        return false;
    }
}"""
    },

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 5: ENUMS + CONSTANTS + MODELS
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Write Browser enum, Environment enum, UserRole enum, AppConstants, and data model classes (UserData, ProductData, OrderData) for a Selenium Java framework.",
        "output": """\
// src/main/java/enums/Browser.java
package enums;

public enum Browser {
    CHROME, FIREFOX, EDGE, SAFARI;

    public static Browser fromString(String name) {
        try {
            return Browser.valueOf(name.toUpperCase());
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException("Unsupported browser: " + name +
                ". Supported: CHROME, FIREFOX, EDGE, SAFARI");
        }
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/enums/Environment.java
package enums;

public enum Environment {
    DEV("dev"), QA("qa"), STAGING("staging"), PRODUCTION("production");

    private final String value;
    Environment(String value) { this.value = value; }
    public String getValue()  { return value; }

    public static Environment fromString(String env) {
        for (Environment e : values()) {
            if (e.value.equalsIgnoreCase(env)) return e;
        }
        throw new IllegalArgumentException("Unknown environment: " + env);
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/enums/UserRole.java
package enums;

public enum UserRole {
    ADMIN, EDITOR, VIEWER, GUEST;
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/constants/AppConstants.java
package constants;

public final class AppConstants {

    private AppConstants() {}

    // Timeouts (seconds)
    public static final int IMPLICIT_WAIT   = 0;
    public static final int EXPLICIT_WAIT   = 15;
    public static final int PAGE_LOAD       = 30;
    public static final int FLUENT_POLLING  = 500;

    // Test data
    public static final String TEST_USER_EMAIL    = "testuser@example.com";
    public static final String TEST_USER_PASSWORD = "Test@12345";
    public static final String ADMIN_EMAIL        = "admin@example.com";
    public static final String ADMIN_PASSWORD     = "Admin@12345";

    // Paths
    public static final String SCREENSHOT_DIR     = "test-output/screenshots/";
    public static final String REPORT_DIR         = "test-output/reports/";
    public static final String TEST_DATA_DIR      = "src/test/resources/testdata/";
    public static final String DOWNLOAD_DIR       = "test-output/downloads/";
    public static final String TEST_DATA_FILE     = "test-data.xlsx";

    // Messages
    public static final String LOGIN_SUCCESS_MSG  = "Welcome";
    public static final String LOGIN_FAILED_MSG   = "Invalid credentials";
    public static final String REQUIRED_FIELD_MSG = "This field is required";
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/models/UserData.java
package models;

/**
 * POJO for user test data — populated from Excel or DataProvider.
 */
public class UserData {
    private String name;
    private String email;
    private String password;
    private String role;
    private boolean active;

    // No-args constructor (for Excel deserialization)
    public UserData() {}

    public UserData(String name, String email, String password, String role) {
        this.name     = name;
        this.email    = email;
        this.password = password;
        this.role     = role;
        this.active   = true;
    }

    // Getters / Setters
    public String  getName()        { return name;     }
    public String  getEmail()       { return email;    }
    public String  getPassword()    { return password; }
    public String  getRole()        { return role;     }
    public boolean isActive()       { return active;   }
    public void setName(String n)   { this.name = n;   }
    public void setEmail(String e)  { this.email = e;  }
    public void setPassword(String p){ this.password = p; }
    public void setRole(String r)   { this.role = r;   }
    public void setActive(boolean a){ this.active = a; }

    @Override
    public String toString() {
        return "UserData{email='" + email + "', role='" + role + "'}";
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/models/OrderData.java
package models;

import java.util.List;

public class OrderData {
    private List<String> productIds;
    private String       shippingAddress;
    private String       paymentMethod;
    private String       couponCode;
    private double       expectedTotal;

    public OrderData() {}

    public List<String> getProductIds()      { return productIds; }
    public String       getShippingAddress() { return shippingAddress; }
    public String       getPaymentMethod()   { return paymentMethod; }
    public String       getCouponCode()      { return couponCode; }
    public double       getExpectedTotal()   { return expectedTotal; }

    public void setProductIds(List<String> ids)  { this.productIds = ids; }
    public void setShippingAddress(String addr)  { this.shippingAddress = addr; }
    public void setPaymentMethod(String method)  { this.paymentMethod = method; }
    public void setCouponCode(String code)       { this.couponCode = code; }
    public void setExpectedTotal(double total)   { this.expectedTotal = total; }
}"""
    },

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 6: COMPLETE PAGE OBJECTS
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Write a complete LoginPage and DashboardPage Java Page Object using the framework's BasePage, with By locators as private static final fields, and all interactions as public methods.",
        "output": """\
// src/main/java/pages/LoginPage.java
package pages;

import org.openqa.selenium.By;

public class LoginPage extends BasePage {

    // ── Locators ──────────────────────────────────────────────────────────────
    private static final By EMAIL_INPUT     = By.cssSelector("[data-testid='email']");
    private static final By PASSWORD_INPUT  = By.cssSelector("[data-testid='password']");
    private static final By LOGIN_BTN       = By.cssSelector("[data-testid='login-btn']");
    private static final By ERROR_MSG       = By.cssSelector("[data-testid='error-msg']");
    private static final By FORGOT_PWD_LINK = By.cssSelector("[data-testid='forgot-password']");
    private static final By REMEMBER_ME_CHK = By.cssSelector("[data-testid='remember-me']");
    private static final By LOADING_SPINNER = By.cssSelector("[data-testid='loading-spinner']");
    private static final By PAGE_HEADING    = By.cssSelector("h1");

    // ── Actions ───────────────────────────────────────────────────────────────

    public LoginPage navigate() {
        navigateTo("/login");
        waitForVisible(LOGIN_BTN);
        log.info("Navigated to Login page");
        return this;
    }

    public LoginPage enterEmail(String email) {
        type(EMAIL_INPUT, email);
        log.info("Entered email: {}", email);
        return this;
    }

    public LoginPage enterPassword(String password) {
        type(PASSWORD_INPUT, password);
        log.info("Entered password");
        return this;
    }

    public LoginPage checkRememberMe() {
        check(REMEMBER_ME_CHK);
        return this;
    }

    public LoginPage clickLogin() {
        click(LOGIN_BTN);
        waitForSpinnerToDisappear();
        return this;
    }

    /**
     * Full login flow — combines all steps.
     * Returns DashboardPage if successful, stays on LoginPage if failed.
     */
    public DashboardPage loginAs(String email, String password) {
        enterEmail(email);
        enterPassword(password);
        clickLogin();
        waitForUrl("/dashboard");
        log.info("Login successful as: {}", email);
        return new DashboardPage();
    }

    public DashboardPage loginAs(models.UserData user) {
        return loginAs(user.getEmail(), user.getPassword());
    }

    // ── Assertions ────────────────────────────────────────────────────────────

    public boolean isErrorDisplayed() {
        return isDisplayed(ERROR_MSG, 5);
    }

    public String getErrorMessage() {
        return getText(ERROR_MSG);
    }

    public boolean isOnLoginPage() {
        return getCurrentUrl().contains("/login");
    }

    public boolean isLoginButtonEnabled() {
        return isEnabled(LOGIN_BTN);
    }

    public String getEmailFieldValue() {
        return getValue(EMAIL_INPUT);
    }

    public boolean isEmailFieldInvalid() {
        return "true".equals(getAttribute(EMAIL_INPUT, "aria-invalid"));
    }

    // ── Helper ────────────────────────────────────────────────────────────────

    private void waitForSpinnerToDisappear() {
        utils.WaitUtils.waitForSpinnerToDisappear(LOADING_SPINNER);
    }

    public ForgotPasswordPage clickForgotPassword() {
        click(FORGOT_PWD_LINK);
        return new ForgotPasswordPage();
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/pages/DashboardPage.java
package pages;

import org.openqa.selenium.By;
import java.util.List;

public class DashboardPage extends BasePage {

    // ── Locators ──────────────────────────────────────────────────────────────
    private static final By WELCOME_BANNER  = By.cssSelector("[data-testid='welcome-banner']");
    private static final By USER_MENU       = By.cssSelector("[data-testid='user-menu']");
    private static final By LOGOUT_BTN      = By.cssSelector("[data-testid='logout-btn']");
    private static final By NAV_LINKS       = By.cssSelector("[data-testid='nav-link']");
    private static final By KPI_CARDS       = By.cssSelector("[data-testid='kpi-card']");
    private static final By NOTIFICATIONS   = By.cssSelector("[data-testid='notification-bell']");
    private static final By NOTIFICATION_COUNT = By.cssSelector("[data-testid='notification-count']");
    private static final By SEARCH_BOX      = By.cssSelector("[data-testid='global-search']");
    private static final By PAGE_HEADING    = By.cssSelector("[data-testid='page-heading']");

    // ── Verification ──────────────────────────────────────────────────────────

    public boolean isLoaded() {
        try {
            waitForVisible(USER_MENU);
            waitForUrl("/dashboard");
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    public String getWelcomeMessage() {
        return getText(WELCOME_BANNER);
    }

    public String getPageHeading() {
        return getText(PAGE_HEADING);
    }

    // ── Navigation ────────────────────────────────────────────────────────────

    public LoginPage logout() {
        hover(USER_MENU);
        click(LOGOUT_BTN);
        waitForUrl("/login");
        log.info("Logged out successfully");
        return new LoginPage();
    }

    public void navigateTo(String linkLabel) {
        List<String> navTexts = getAllTexts(NAV_LINKS);
        log.info("Available nav links: {}", navTexts);
        driver.findElements(NAV_LINKS).stream()
            .filter(el -> el.getText().trim().equalsIgnoreCase(linkLabel))
            .findFirst()
            .ifPresentOrElse(
                el -> { click(el); log.info("Navigated to: {}", linkLabel); },
                ()  -> { throw new RuntimeException("Nav link not found: " + linkLabel); }
            );
    }

    // ── KPI Cards ─────────────────────────────────────────────────────────────

    public int getKpiCardCount() {
        return getElementCount(KPI_CARDS);
    }

    public String getKpiValue(String cardTitle) {
        return getText(By.xpath(
            "//[data-testid='kpi-card'][.//text()='" + cardTitle + "']" +
            "//*[@data-testid='kpi-value']"
        ));
    }

    // ── Notifications ─────────────────────────────────────────────────────────

    public int getNotificationCount() {
        if (!isDisplayed(NOTIFICATION_COUNT, 2)) return 0;
        try {
            return Integer.parseInt(getText(NOTIFICATION_COUNT));
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    // ── Search ────────────────────────────────────────────────────────────────

    public void globalSearch(String query) {
        type(SEARCH_BOX, query);
        pressEnter(SEARCH_BOX);
        log.info("Global search: {}", query);
    }
}"""
    },

    {
        "input": "Write a complete SearchPage Java Page Object for a Selenium framework covering search input, filters (category, price range, rating), sort dropdown, results grid, and pagination.",
        "output": """\
// src/main/java/pages/SearchPage.java
package pages;

import org.openqa.selenium.By;
import java.util.List;
import java.util.stream.Collectors;

public class SearchPage extends BasePage {

    // ── Locators ──────────────────────────────────────────────────────────────
    private static final By SEARCH_INPUT     = By.cssSelector("[data-testid='search-input']");
    private static final By SEARCH_BTN       = By.cssSelector("[data-testid='search-btn']");
    private static final By RESULT_COUNT     = By.cssSelector("[data-testid='result-count']");
    private static final By RESULT_ITEMS     = By.cssSelector("[data-testid='product-card']");
    private static final By NO_RESULTS_MSG   = By.cssSelector("[data-testid='no-results']");
    private static final By LOADING_OVERLAY  = By.cssSelector("[data-testid='loading-overlay']");

    // Filters
    private static final By CATEGORY_FILTER  = By.cssSelector("[data-testid='filter-category']");
    private static final By PRICE_MIN        = By.cssSelector("[data-testid='price-min']");
    private static final By PRICE_MAX        = By.cssSelector("[data-testid='price-max']");
    private static final By APPLY_FILTERS    = By.cssSelector("[data-testid='apply-filters']");
    private static final By CLEAR_FILTERS    = By.cssSelector("[data-testid='clear-filters']");
    private static final By RATING_STARS     = By.cssSelector("[data-testid='rating-filter']");

    // Sort
    private static final By SORT_DROPDOWN    = By.cssSelector("[data-testid='sort-select']");

    // Pagination
    private static final By PAGINATION       = By.cssSelector("[data-testid='pagination']");
    private static final By NEXT_PAGE_BTN    = By.cssSelector("[data-testid='next-page']");
    private static final By PREV_PAGE_BTN    = By.cssSelector("[data-testid='prev-page']");
    private static final By PAGE_NUM_ACTIVE  = By.cssSelector("[data-testid='page-num'].active");

    // ── Search Actions ────────────────────────────────────────────────────────

    public SearchPage navigate() {
        navigateTo("/search");
        return this;
    }

    public SearchPage search(String query) {
        clearAndType(SEARCH_INPUT, query);
        click(SEARCH_BTN);
        waitForLoadingToComplete();
        log.info("Searched for: '{}'", query);
        return this;
    }

    public SearchPage searchByEnter(String query) {
        clearAndType(SEARCH_INPUT, query);
        pressEnter(SEARCH_INPUT);
        waitForLoadingToComplete();
        return this;
    }

    // ── Filter Actions ────────────────────────────────────────────────────────

    public SearchPage filterByCategory(String category) {
        selectByText(CATEGORY_FILTER, category);
        waitForLoadingToComplete();
        log.info("Category filter: {}", category);
        return this;
    }

    public SearchPage filterByPriceRange(double min, double max) {
        clearAndType(PRICE_MIN, String.valueOf((int) min));
        clearAndType(PRICE_MAX, String.valueOf((int) max));
        click(APPLY_FILTERS);
        waitForLoadingToComplete();
        log.info("Price filter: ${} - ${}", min, max);
        return this;
    }

    public SearchPage filterByRating(int stars) {
        driver.findElements(RATING_STARS).stream()
            .filter(el -> el.getAttribute("data-value") != null &&
                          Integer.parseInt(el.getAttribute("data-value")) == stars)
            .findFirst()
            .ifPresent(this::click);
        waitForLoadingToComplete();
        return this;
    }

    public SearchPage clearFilters() {
        if (isDisplayed(CLEAR_FILTERS, 3)) {
            click(CLEAR_FILTERS);
            waitForLoadingToComplete();
        }
        return this;
    }

    // ── Sort Actions ──────────────────────────────────────────────────────────

    public SearchPage sortBy(String option) {
        selectByText(SORT_DROPDOWN, option);
        waitForLoadingToComplete();
        log.info("Sort by: {}", option);
        return this;
    }

    // ── Pagination ────────────────────────────────────────────────────────────

    public SearchPage nextPage() {
        click(NEXT_PAGE_BTN);
        waitForLoadingToComplete();
        return this;
    }

    public SearchPage goToPage(int pageNumber) {
        By pageBtn = By.cssSelector("[data-testid='page-num'][data-page='" + pageNumber + "']");
        click(pageBtn);
        waitForLoadingToComplete();
        return this;
    }

    public int getCurrentPage() {
        try {
            return Integer.parseInt(getText(PAGE_NUM_ACTIVE));
        } catch (Exception e) {
            return 1;
        }
    }

    public boolean hasNextPage() {
        return isEnabled(NEXT_PAGE_BTN) && isDisplayed(NEXT_PAGE_BTN, 2);
    }

    // ── Result Assertions ─────────────────────────────────────────────────────

    public int getResultCount() {
        try {
            String text = getText(RESULT_COUNT);        // e.g. "Showing 1-10 of 243 results"
            return Integer.parseInt(text.replaceAll("[^0-9].*", "").trim().split("\\s+")[0]);
        } catch (Exception e) {
            return getResultItemCount();
        }
    }

    public int getResultItemCount() {
        return getElementCount(RESULT_ITEMS);
    }

    public boolean isNoResultsMessageDisplayed() {
        return isDisplayed(NO_RESULTS_MSG, 5);
    }

    public boolean isResultsDisplayed() {
        return getResultItemCount() > 0;
    }

    public List<String> getResultTitles() {
        return driver.findElements(By.cssSelector("[data-testid='product-title']"))
            .stream().map(el -> el.getText().trim()).collect(Collectors.toList());
    }

    public List<Double> getResultPrices() {
        return driver.findElements(By.cssSelector("[data-testid='product-price']"))
            .stream()
            .map(el -> Double.parseDouble(el.getText().replace("$", "").replace(",", "").trim()))
            .collect(Collectors.toList());
    }

    public boolean arePricesInAscendingOrder() {
        List<Double> prices = getResultPrices();
        for (int i = 0; i < prices.size() - 1; i++) {
            if (prices.get(i) > prices.get(i + 1)) return false;
        }
        return true;
    }

    // ── Helper ────────────────────────────────────────────────────────────────

    private void waitForLoadingToComplete() {
        utils.WaitUtils.waitForSpinnerToDisappear(LOADING_OVERLAY);
        utils.WaitUtils.waitForAjax();
    }
}"""
    },

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 7: COMPLETE TEST CLASSES
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Write a complete LoginTest TestNG test class using the framework's BaseTest, LoginPage, DashboardPage, ConfigReader, UserData, ExcelUtils, RetryAnalyzer. Cover all login scenarios including data-driven with Excel.",
        "output": """\
// src/test/java/tests/LoginTest.java
package tests;

import base.BaseTest;
import constants.AppConstants;
import listeners.RetryAnalyzer;
import models.UserData;
import org.testng.Assert;
import org.testng.annotations.*;
import pages.DashboardPage;
import pages.LoginPage;
import utils.ExcelUtils;
import java.util.Map;

@Listeners(listeners.TestNGListener.class)
public class LoginTest extends BaseTest {

    private LoginPage loginPage;

    @BeforeMethod(alwaysRun = true)
    public void navigateToLogin() {
        loginPage = new LoginPage();
        loginPage.navigate();
    }

    // ── TC-001 Happy path ─────────────────────────────────────────────────────

    @Test(
        description = "TC-001: Login with valid admin credentials",
        groups = {"smoke", "regression"},
        retryAnalyzer = RetryAnalyzer.class
    )
    public void testValidAdminLogin() {
        DashboardPage dashboard = loginPage.loginAs(
            AppConstants.ADMIN_EMAIL,
            AppConstants.ADMIN_PASSWORD
        );
        Assert.assertTrue(dashboard.isLoaded(),
            "Dashboard should load after valid login");
        String welcomeMsg = dashboard.getWelcomeMessage();
        Assert.assertTrue(
            welcomeMsg.toLowerCase().contains("welcome") || welcomeMsg.contains("admin"),
            "Welcome message not shown: " + welcomeMsg
        );
    }

    @Test(
        description = "TC-002: Login with valid regular user credentials",
        groups = {"smoke", "regression"}
    )
    public void testValidUserLogin() {
        DashboardPage dashboard = loginPage.loginAs(
            AppConstants.TEST_USER_EMAIL,
            AppConstants.TEST_USER_PASSWORD
        );
        Assert.assertTrue(dashboard.isLoaded(),
            "Dashboard should load for regular user");
    }

    // ── TC-003 Negative ───────────────────────────────────────────────────────

    @Test(
        description = "TC-003: Login fails with wrong password",
        groups = {"regression"}
    )
    public void testLoginWithWrongPassword() {
        loginPage.enterEmail(AppConstants.TEST_USER_EMAIL)
                 .enterPassword("WrongPassword@999")
                 .clickLogin();

        Assert.assertTrue(loginPage.isErrorDisplayed(),
            "Error message should be visible");
        Assert.assertTrue(
            loginPage.getErrorMessage().toLowerCase().contains("invalid"),
            "Error should mention 'invalid': " + loginPage.getErrorMessage()
        );
        Assert.assertTrue(loginPage.isOnLoginPage(),
            "Should remain on login page");
    }

    @Test(
        description = "TC-004: Login fails with non-existent email",
        groups = {"regression"}
    )
    public void testLoginWithNonExistentEmail() {
        loginPage.enterEmail("nobody_123@nowhere.com")
                 .enterPassword("AnyPass@123")
                 .clickLogin();

        Assert.assertTrue(loginPage.isErrorDisplayed(), "Error should appear");
        Assert.assertTrue(loginPage.isOnLoginPage(),    "Should stay on login page");
    }

    @Test(
        description = "TC-005: Empty form submission shows validation errors",
        groups = {"regression"}
    )
    public void testEmptyFormValidation() {
        loginPage.clickLogin();

        Assert.assertTrue(loginPage.isErrorDisplayed() || loginPage.isEmailFieldInvalid(),
            "Validation error should appear on empty submission");
        Assert.assertTrue(loginPage.isOnLoginPage(),
            "Should remain on login page");
    }

    @Test(
        description = "TC-006: Invalid email format shows validation",
        groups = {"regression"}
    )
    public void testInvalidEmailFormat() {
        loginPage.enterEmail("notanemail")
                 .enterPassword("SomePass@123")
                 .clickLogin();

        Assert.assertTrue(loginPage.isEmailFieldInvalid() || loginPage.isErrorDisplayed(),
            "Email format validation should trigger");
    }

    @Test(
        description = "TC-007: Forgot password link navigates correctly",
        groups = {"regression"}
    )
    public void testForgotPasswordNavigation() {
        loginPage.clickForgotPassword();
        Assert.assertTrue(
            loginPage.getCurrentUrl().contains("forgot-password"),
            "Should navigate to /forgot-password, actual URL: " + loginPage.getCurrentUrl()
        );
    }

    @Test(
        description = "TC-008: Password field is masked",
        groups = {"regression"}
    )
    public void testPasswordIsMasked() {
        Assert.assertEquals(
            loginPage.getAttribute(
                org.openqa.selenium.By.cssSelector("[data-testid='password']"), "type"),
            "password",
            "Password field should have type='password'"
        );
    }

    @Test(
        description = "TC-009: SQL injection attempt blocked",
        groups = {"security"}
    )
    public void testSqlInjectionBlocked() {
        loginPage.enterEmail("' OR '1'='1")
                 .enterPassword("anything")
                 .clickLogin();

        Assert.assertFalse(
            new DashboardPage().isLoaded(),
            "SQL injection should not grant access"
        );
    }

    // ── TC-010 Data-driven from Excel ─────────────────────────────────────────

    @DataProvider(name = "loginCredentials")
    public Object[][] loginCredentials() {
        return ExcelUtils.toDataProvider(AppConstants.TEST_DATA_FILE, "LoginData");
    }

    @Test(
        dataProvider = "loginCredentials",
        description = "TC-010: Data-driven login tests from Excel",
        groups = {"data-driven"}
    )
    public void testLoginDataDriven(Map<String, String> row) {
        String email         = row.get("email");
        String password      = row.get("password");
        String expectedResult = row.get("expectedResult");    // "pass" or "fail"
        String expectedMsg   = row.get("expectedMessage");    // optional error message text

        log.info("Data-driven test | email={} | expected={}", email, expectedResult);

        loginPage.enterEmail(email)
                 .enterPassword(password)
                 .clickLogin();

        if ("pass".equalsIgnoreCase(expectedResult)) {
            Assert.assertTrue(new DashboardPage().isLoaded(),
                "Expected login success for: " + email);
        } else {
            Assert.assertTrue(loginPage.isErrorDisplayed(),
                "Expected error for: " + email);
            if (expectedMsg != null && !expectedMsg.isEmpty()) {
                Assert.assertTrue(
                    loginPage.getErrorMessage().toLowerCase()
                        .contains(expectedMsg.toLowerCase()),
                    "Error should contain '" + expectedMsg + "', actual: " +
                        loginPage.getErrorMessage()
                );
            }
        }
    }
}"""
    },

    {
        "input": "Write a complete CheckoutTest TestNG class using BaseTest, LoginPage, CartPage, CheckoutPage, OrderConfirmationPage with Page Object chaining. Cover happy path, invalid card, expired card, empty cart redirect.",
        "output": """\
// src/test/java/tests/CheckoutTest.java
package tests;

import base.BaseTest;
import constants.AppConstants;
import listeners.RetryAnalyzer;
import models.OrderData;
import org.testng.Assert;
import org.testng.annotations.*;
import pages.*;

@Listeners(listeners.TestNGListener.class)
public class CheckoutTest extends BaseTest {

    private LoginPage     loginPage;
    private CartPage      cartPage;
    private CheckoutPage  checkoutPage;

    @BeforeMethod(alwaysRun = true)
    public void setUp() {
        // Login first
        loginPage = new LoginPage();
        DashboardPage dashboard = loginPage.navigate()
            .loginAs(AppConstants.TEST_USER_EMAIL, AppConstants.TEST_USER_PASSWORD);
        Assert.assertTrue(dashboard.isLoaded(), "Login prerequisite failed");

        // Add product to cart via API / direct navigation (avoids brittle UI setup)
        getDriver().get(utils.ConfigReader.get("base.url") + "/cart?seed=test-product-001");
        cartPage = new CartPage();
    }

    // ── TC-001 Happy Path ─────────────────────────────────────────────────────

    @Test(
        description = "TC-001: Complete checkout with valid card — end-to-end",
        groups = {"e2e", "smoke"},
        retryAnalyzer = RetryAnalyzer.class
    )
    public void testSuccessfulCheckout() {
        checkoutPage = cartPage.proceedToCheckout();

        // Step 1: Shipping
        checkoutPage.fillShippingAddress(
            "Jane Doe", "123 Main Street", "", "New York", "NY", "10001", "US"
        );
        checkoutPage.clickNext();

        // Step 2: Payment
        checkoutPage.fillPaymentDetails("4242 4242 4242 4242", "12/26", "123");
        checkoutPage.clickNext();

        // Step 3: Review
        Assert.assertTrue(checkoutPage.isOrderSummaryVisible(),
            "Order summary not visible on review step");
        double total = checkoutPage.getOrderTotal();
        Assert.assertTrue(total > 0, "Order total should be > 0");

        // Step 4: Place Order
        OrderConfirmationPage confirmation = checkoutPage.placeOrder();

        Assert.assertTrue(confirmation.isLoaded(),
            "Confirmation page not loaded after checkout");
        Assert.assertNotNull(confirmation.getOrderNumber(),
            "Order number should be visible");
        Assert.assertFalse(confirmation.getOrderNumber().isEmpty(),
            "Order number should not be empty");

        log.info("Order placed successfully. Order #: {}", confirmation.getOrderNumber());
    }

    // ── TC-002 Invalid Card ───────────────────────────────────────────────────

    @Test(
        description = "TC-002: Invalid card number rejected",
        groups = {"regression"}
    )
    public void testInvalidCardRejected() {
        checkoutPage = cartPage.proceedToCheckout();
        checkoutPage.fillShippingAddress("Jane", "123 St", "", "NYC", "NY", "10001", "US");
        checkoutPage.clickNext();

        checkoutPage.fillPaymentDetails("1234 5678 9012 3456", "12/26", "123");
        checkoutPage.clickNext();

        Assert.assertTrue(checkoutPage.isPaymentErrorDisplayed(),
            "Invalid card error should be shown");
        Assert.assertFalse(checkoutPage.isOnReviewStep(),
            "Should NOT advance to review step with invalid card");
    }

    // ── TC-003 Expired Card ───────────────────────────────────────────────────

    @Test(
        description = "TC-003: Expired card rejected",
        groups = {"regression"}
    )
    public void testExpiredCardRejected() {
        checkoutPage = cartPage.proceedToCheckout();
        checkoutPage.fillShippingAddress("Jane", "123 St", "", "NYC", "NY", "10001", "US");
        checkoutPage.clickNext();

        checkoutPage.fillPaymentDetails("4242 4242 4242 4242", "01/20", "123");
        checkoutPage.clickNext();

        String error = checkoutPage.getPaymentErrorMessage();
        Assert.assertTrue(
            error.toLowerCase().contains("expir"),
            "Should mention expiry, got: " + error
        );
    }

    // ── TC-004 Empty required fields on shipping ──────────────────────────────

    @Test(
        description = "TC-004: Shipping form required fields show validation",
        groups = {"regression"}
    )
    public void testShippingValidationErrors() {
        checkoutPage = cartPage.proceedToCheckout();
        checkoutPage.clickNext();    // submit without filling

        Assert.assertTrue(checkoutPage.isShippingValidationVisible(),
            "Shipping validation errors should appear");
        Assert.assertTrue(checkoutPage.isOnShippingStep(),
            "Should remain on shipping step");
    }

    // ── TC-005 Empty cart redirects ───────────────────────────────────────────

    @Test(
        description = "TC-005: Navigating to checkout with empty cart redirects to cart",
        groups = {"regression"}
    )
    public void testEmptyCartRedirectsFromCheckout() {
        // Clear cart
        getDriver().get(utils.ConfigReader.get("base.url") + "/api/cart/clear");
        getDriver().get(utils.ConfigReader.get("base.url") + "/checkout");

        Assert.assertTrue(
            getDriver().getCurrentUrl().contains("/cart"),
            "Empty cart should redirect from /checkout to /cart"
        );
    }

    // ── TC-006 Back button preserves data ────────────────────────────────────

    @Test(
        description = "TC-006: Back button from payment preserves shipping data",
        groups = {"regression"}
    )
    public void testBackButtonPreservesData() {
        checkoutPage = cartPage.proceedToCheckout();
        checkoutPage.fillShippingAddress("Jane Doe", "123 Main", "", "NYC", "NY", "10001", "US");
        checkoutPage.clickNext();    // go to payment
        checkoutPage.clickBack();   // back to shipping

        Assert.assertEquals(
            checkoutPage.getShippingNameValue(), "Jane Doe",
            "Shipping name should be preserved after back navigation"
        );
    }
}"""
    },

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 8: TESTNG XML + pom.xml + config.properties
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Generate the complete testng.xml, pom.xml with all dependencies, config.properties, and staging.properties for a Selenium Java framework with TestNG, Extent Reports, Log4j2, Apache POI, and WebDriverManager.",
        "output": """\
<!-- testng.xml -->
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE suite SYSTEM "http://testng.org/testng-1.0.dtd">

<suite name="NEXTEST Automation Suite" parallel="classes" thread-count="3" verbose="1">

  <parameter name="browser"      value="chrome"/>
  <parameter name="environment"  value="staging"/>

  <listeners>
    <listener class-name="listeners.TestNGListener"/>
    <listener class-name="io.qameta.allure.testng.AllureTestNg"/>
  </listeners>

  <!-- Smoke — quick validation on every deployment -->
  <test name="Smoke Tests" enabled="true">
    <groups>
      <run>
        <include name="smoke"/>
      </run>
    </groups>
    <classes>
      <class name="tests.LoginTest"/>
      <class name="tests.DashboardTest"/>
    </classes>
  </test>

  <!-- Full regression — nightly -->
  <test name="Regression Tests" enabled="true">
    <classes>
      <class name="tests.LoginTest"/>
      <class name="tests.SearchTest"/>
      <class name="tests.CartTest"/>
      <class name="tests.CheckoutTest"/>
      <class name="tests.UserProfileTest"/>
      <class name="tests.DashboardTest"/>
    </classes>
  </test>

  <!-- Security tests -->
  <test name="Security Tests" enabled="true">
    <groups>
      <run>
        <include name="security"/>
      </run>
    </groups>
    <classes>
      <class name="tests.LoginTest"/>
      <class name="tests.RegistrationTest"/>
    </classes>
  </test>

</suite>

---

<!-- pom.xml -->
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>

  <groupId>com.nextest</groupId>
  <artifactId>nextest-selenium-java</artifactId>
  <version>1.0.0</version>
  <packaging>jar</packaging>
  <name>NEXTEST Selenium Java Framework</name>

  <properties>
    <maven.compiler.source>17</maven.compiler.source>
    <maven.compiler.target>17</maven.compiler.target>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
    <!-- Dependency versions — pin for reproducible builds -->
    <selenium.version>4.20.0</selenium.version>
    <testng.version>7.10.2</testng.version>
    <extent.version>5.1.1</extent.version>
    <wdm.version>5.8.0</wdm.version>
    <allure.version>2.27.0</allure.version>
    <poi.version>5.2.5</poi.version>
    <log4j.version>2.23.1</log4j.version>
    <!-- Runtime parameters -->
    <browser>chrome</browser>
    <environment>staging</environment>
    <headless>true</headless>
    <retry.count>1</retry.count>
  </properties>

  <dependencies>
    <!-- Selenium -->
    <dependency>
      <groupId>org.seleniumhq.selenium</groupId>
      <artifactId>selenium-java</artifactId>
      <version>${selenium.version}</version>
    </dependency>

    <!-- WebDriverManager — auto driver binary download -->
    <dependency>
      <groupId>io.github.bonigarcia</groupId>
      <artifactId>webdrivermanager</artifactId>
      <version>${wdm.version}</version>
    </dependency>

    <!-- TestNG -->
    <dependency>
      <groupId>org.testng</groupId>
      <artifactId>testng</artifactId>
      <version>${testng.version}</version>
    </dependency>

    <!-- ExtentReports -->
    <dependency>
      <groupId>com.aventstack</groupId>
      <artifactId>extentreports</artifactId>
      <version>${extent.version}</version>
    </dependency>

    <!-- Allure TestNG -->
    <dependency>
      <groupId>io.qameta.allure</groupId>
      <artifactId>allure-testng</artifactId>
      <version>${allure.version}</version>
    </dependency>

    <!-- Apache POI — Excel test data -->
    <dependency>
      <groupId>org.apache.poi</groupId>
      <artifactId>poi-ooxml</artifactId>
      <version>${poi.version}</version>
    </dependency>

    <!-- Log4j2 -->
    <dependency>
      <groupId>org.apache.logging.log4j</groupId>
      <artifactId>log4j-core</artifactId>
      <version>${log4j.version}</version>
    </dependency>
    <dependency>
      <groupId>org.apache.logging.log4j</groupId>
      <artifactId>log4j-api</artifactId>
      <version>${log4j.version}</version>
    </dependency>
    <dependency>
      <groupId>org.apache.logging.log4j</groupId>
      <artifactId>log4j-slf4j-impl</artifactId>
      <version>${log4j.version}</version>
    </dependency>

    <!-- Apache Commons -->
    <dependency>
      <groupId>commons-io</groupId>
      <artifactId>commons-io</artifactId>
      <version>2.16.1</version>
    </dependency>
  </dependencies>

  <build>
    <plugins>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>3.2.5</version>
        <configuration>
          <suiteXmlFiles>
            <suiteXmlFile>${project.basedir}/src/test/resources/testng.xml</suiteXmlFile>
          </suiteXmlFiles>
          <systemPropertyVariables>
            <browser>${browser}</browser>
            <environment>${environment}</environment>
            <headless>${headless}</headless>
            <retry.count>${retry.count}</retry.count>
          </systemPropertyVariables>
          <forkCount>1</forkCount>
          <reuseForks>false</reuseForks>
        </configuration>
      </plugin>
      <plugin>
        <groupId>io.qameta.allure</groupId>
        <artifactId>allure-maven</artifactId>
        <version>2.12.0</version>
      </plugin>
    </plugins>
  </build>
</project>

---

# src/test/resources/config/config.properties
# ── Common settings across all environments ──────────────────────────────────
implicit.wait=0
explicit.wait=15
page.load.timeout=30
headless=false
use.grid=false
grid.url=http://localhost:4444/wd/hub
retry.count=1
screenshot.dir=test-output/screenshots
browser=chrome

# ── Test data ─────────────────────────────────────────────────────────────────
admin.email=admin@example.com
admin.password=Admin@12345
test.user.email=testuser@example.com
test.user.password=Test@12345

---

# src/test/resources/config/staging.properties
# ── Staging environment — overrides config.properties ─────────────────────────
base.url=https://staging.myapp.com
api.url=https://api.staging.myapp.com
headless=true
implicit.wait=0
explicit.wait=20"""
    },

    # ═══════════════════════════════════════════════════════════════════════════
    # LAYER 9: COMPONENTS (reusable — Header, Modal, DataTable)
    # ═══════════════════════════════════════════════════════════════════════════

    {
        "input": "Write reusable Java Selenium component classes for a framework: HeaderComponent (nav, user menu, notifications), ModalComponent (title, body, confirm, cancel), and DataTableComponent (rows, sort, search, pagination).",
        "output": """\
// src/main/java/components/HeaderComponent.java
package components;

import base.DriverManager;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.*;
import org.openqa.selenium.support.ui.*;
import java.time.Duration;

/**
 * Reusable Header component — included in all page objects that have a nav header.
 * Usage:
 *   HeaderComponent header = new HeaderComponent();
 *   header.logout();
 */
public class HeaderComponent {

    private static final Logger log = LogManager.getLogger(HeaderComponent.class);
    private final WebDriver driver;
    private final WebDriverWait wait;

    private static final By USER_MENU_BTN       = By.cssSelector("[data-testid='user-menu']");
    private static final By LOGOUT_LINK         = By.cssSelector("[data-testid='logout-btn']");
    private static final By PROFILE_LINK        = By.cssSelector("[data-testid='profile-link']");
    private static final By NOTIFICATION_BELL   = By.cssSelector("[data-testid='notification-bell']");
    private static final By NOTIFICATION_COUNT  = By.cssSelector("[data-testid='notification-count']");
    private static final By NOTIFICATION_PANEL  = By.cssSelector("[data-testid='notification-panel']");
    private static final By NOTIFICATION_ITEMS  = By.cssSelector("[data-testid='notification-item']");
    private static final By GLOBAL_SEARCH       = By.cssSelector("[data-testid='global-search']");
    private static final By APP_LOGO            = By.cssSelector("[data-testid='app-logo']");

    public HeaderComponent() {
        this.driver = DriverManager.getDriver();
        this.wait   = new WebDriverWait(driver, Duration.ofSeconds(10));
    }

    public void logout() {
        openUserMenu();
        wait.until(ExpectedConditions.elementToBeClickable(LOGOUT_LINK)).click();
        wait.until(ExpectedConditions.urlContains("/login"));
        log.info("Logged out via header");
    }

    public void goToProfile() {
        openUserMenu();
        driver.findElement(PROFILE_LINK).click();
        wait.until(ExpectedConditions.urlContains("/profile"));
    }

    public void openUserMenu() {
        wait.until(ExpectedConditions.elementToBeClickable(USER_MENU_BTN)).click();
        wait.until(ExpectedConditions.visibilityOfElementLocated(LOGOUT_LINK));
    }

    public int getNotificationCount() {
        try {
            String text = driver.findElement(NOTIFICATION_COUNT).getText().trim();
            return Integer.parseInt(text.replaceAll("[^0-9]", ""));
        } catch (Exception e) { return 0; }
    }

    public void openNotifications() {
        driver.findElement(NOTIFICATION_BELL).click();
        wait.until(ExpectedConditions.visibilityOfElementLocated(NOTIFICATION_PANEL));
    }

    public int getNotificationItemCount() {
        openNotifications();
        return driver.findElements(NOTIFICATION_ITEMS).size();
    }

    public boolean isLogoDisplayed() {
        return driver.findElement(APP_LOGO).isDisplayed();
    }

    public void clickLogo() {
        driver.findElement(APP_LOGO).click();
        wait.until(ExpectedConditions.urlContains("/dashboard"));
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/components/ModalComponent.java
package components;

import base.DriverManager;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.*;
import org.openqa.selenium.support.ui.*;
import java.time.Duration;

/**
 * Generic modal dialog component.
 * Usage:
 *   ModalComponent modal = new ModalComponent();
 *   Assert.assertTrue(modal.isOpen());
 *   modal.confirm();   // click OK/Confirm
 *   modal.cancel();    // click Cancel/Close
 */
public class ModalComponent {

    private static final Logger log = LogManager.getLogger(ModalComponent.class);
    private final WebDriver driver;
    private final WebDriverWait wait;

    private static final By MODAL_CONTAINER = By.cssSelector("[data-testid='modal']");
    private static final By MODAL_TITLE     = By.cssSelector("[data-testid='modal-title']");
    private static final By MODAL_BODY      = By.cssSelector("[data-testid='modal-body']");
    private static final By CONFIRM_BTN     = By.cssSelector("[data-testid='modal-confirm']");
    private static final By CANCEL_BTN      = By.cssSelector("[data-testid='modal-cancel']");
    private static final By CLOSE_BTN       = By.cssSelector("[data-testid='modal-close']");

    public ModalComponent() {
        this.driver = DriverManager.getDriver();
        this.wait   = new WebDriverWait(driver, Duration.ofSeconds(10));
    }

    public boolean isOpen() {
        try {
            wait.until(ExpectedConditions.visibilityOfElementLocated(MODAL_CONTAINER));
            return true;
        } catch (TimeoutException e) { return false; }
    }

    public boolean isClosed() {
        try {
            wait.until(ExpectedConditions.invisibilityOfElementLocated(MODAL_CONTAINER));
            return true;
        } catch (TimeoutException e) { return false; }
    }

    public String getTitle() {
        return wait.until(ExpectedConditions.visibilityOfElementLocated(MODAL_TITLE)).getText().trim();
    }

    public String getBodyText() {
        return driver.findElement(MODAL_BODY).getText().trim();
    }

    public void confirm() {
        wait.until(ExpectedConditions.elementToBeClickable(CONFIRM_BTN)).click();
        isClosed();
        log.info("Modal confirmed");
    }

    public void cancel() {
        wait.until(ExpectedConditions.elementToBeClickable(CANCEL_BTN)).click();
        isClosed();
        log.info("Modal cancelled");
    }

    public void close() {
        wait.until(ExpectedConditions.elementToBeClickable(CLOSE_BTN)).click();
        isClosed();
    }

    public void waitForModal() {
        wait.until(ExpectedConditions.visibilityOfElementLocated(MODAL_CONTAINER));
    }
}

// ─────────────────────────────────────────────────────────────────────────────

// src/main/java/components/DataTableComponent.java
package components;

import base.DriverManager;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;
import org.openqa.selenium.*;
import org.openqa.selenium.support.ui.*;
import java.time.Duration;
import java.util.*;
import java.util.stream.Collectors;

/**
 * Generic reusable component for HTML data tables with sort, search, pagination.
 * Constructor accepts the table's root data-testid selector.
 * Usage:
 *   DataTableComponent table = new DataTableComponent("users-table");
 *   int rows = table.getRowCount();
 *   table.sortByColumn("Name");
 *   table.searchTable("Alice");
 *   table.clickRowAction(0, "edit");
 */
public class DataTableComponent {

    private static final Logger log = LogManager.getLogger(DataTableComponent.class);
    private final WebDriver driver;
    private final WebDriverWait wait;
    private final By tableRoot;

    public DataTableComponent(String tableTestId) {
        this.driver    = DriverManager.getDriver();
        this.wait      = new WebDriverWait(driver, Duration.ofSeconds(10));
        this.tableRoot = By.cssSelector("[data-testid='" + tableTestId + "']");
    }

    private WebElement getTable() {
        return wait.until(ExpectedConditions.visibilityOfElementLocated(tableRoot));
    }

    public int getRowCount() {
        return getTable().findElements(By.cssSelector("[data-testid='table-row']")).size();
    }

    public List<Map<String, String>> getAllRows() {
        WebElement table  = getTable();
        List<WebElement> headers = table.findElements(By.cssSelector("th"));
        List<WebElement> rows    = table.findElements(By.cssSelector("tbody tr"));

        List<Map<String, String>> result = new ArrayList<>();
        for (WebElement row : rows) {
            List<WebElement> cells = row.findElements(By.cssSelector("td"));
            Map<String, String> rowData = new LinkedHashMap<>();
            for (int i = 0; i < Math.min(headers.size(), cells.size()); i++) {
                rowData.put(headers.get(i).getText().trim(), cells.get(i).getText().trim());
            }
            result.add(rowData);
        }
        return result;
    }

    public List<String> getColumnValues(String columnHeader) {
        return getAllRows().stream()
            .map(row -> row.getOrDefault(columnHeader, ""))
            .collect(Collectors.toList());
    }

    public void sortByColumn(String columnHeader) {
        getTable().findElements(By.cssSelector("th")).stream()
            .filter(th -> th.getText().trim().equalsIgnoreCase(columnHeader))
            .findFirst()
            .ifPresent(WebElement::click);
        waitForTableRefresh();
        log.info("Sorted table by column: {}", columnHeader);
    }

    public void searchTable(String query) {
        WebElement searchInput = getTable().findElement(
            By.cssSelector("[data-testid='table-search']"));
        searchInput.clear();
        searchInput.sendKeys(query);
        waitForTableRefresh();
    }

    public void clickRowAction(int rowIndex, String actionName) {
        List<WebElement> rows = getTable().findElements(By.cssSelector("tbody tr"));
        if (rowIndex >= rows.size())
            throw new IndexOutOfBoundsException("Row " + rowIndex + " not found");
        rows.get(rowIndex)
            .findElement(By.cssSelector("[data-testid='action-" + actionName + "']"))
            .click();
        log.info("Clicked '{}' on row {}", actionName, rowIndex);
    }

    public boolean isEmpty() {
        return getTable().findElements(By.cssSelector("[data-testid='table-empty']")).size() > 0
            || getRowCount() == 0;
    }

    public void goToNextPage() {
        WebElement next = getTable().findElement(By.cssSelector("[data-testid='next-page']"));
        if (next.isEnabled()) { next.click(); waitForTableRefresh(); }
    }

    private void waitForTableRefresh() {
        try {
            new WebDriverWait(driver, Duration.ofSeconds(2))
                .until(ExpectedConditions.stalenessOf(getTable()));
        } catch (Exception ignored) {}
        wait.until(ExpectedConditions.visibilityOfElementLocated(tableRoot));
    }
}"""
    },
]


# Export for import into build_dataset.py
if __name__ == "__main__":
    print(f"Selenium Java Framework examples: {len(SELENIUM_JAVA_FRAMEWORK)}")
    for i, ex in enumerate(SELENIUM_JAVA_FRAMEWORK):
        lines = ex["output"].count("\n")
        print(f"  [{i+1}] {ex['input'][:70]}... ({lines} lines)")
