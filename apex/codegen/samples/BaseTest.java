package com.example.automation.tests;

import java.time.Duration;
import java.util.Properties;

import org.openqa.selenium.WebDriver;
import org.openqa.selenium.chrome.ChromeDriver;
import org.openqa.selenium.chrome.ChromeOptions;
import org.openqa.selenium.support.ui.WebDriverWait;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.testng.annotations.AfterMethod;
import org.testng.annotations.BeforeMethod;
import org.testng.annotations.BeforeSuite;

import com.example.automation.config.AppConfig;

/**
 * Base class for all TestNG automation tests.
 *
 * Subclasses get a configured {@link WebDriver}, an explicit {@link WebDriverWait},
 * a logger, and convenience access to {@link AppConfig}. Subclasses must NOT
 * call Thread.sleep — use the supplied wait or page-object-level conditions.
 */
public abstract class BaseTest {

    protected static final Logger log = LoggerFactory.getLogger(BaseTest.class);

    protected static final Duration DEFAULT_WAIT = Duration.ofSeconds(15);

    protected WebDriver driver;
    protected WebDriverWait wait;
    protected AppConfig appConfig;

    @BeforeSuite
    public void loadConfiguration() {
        Properties props = AppConfig.loadFromClasspath("config/app.properties");
        this.appConfig = new AppConfig(props);
        log.info("Loaded application configuration for environment={}", appConfig.environment());
    }

    @BeforeMethod
    public void launchBrowser() {
        ChromeOptions options = new ChromeOptions();
        options.addArguments("--window-size=1920,1080");
        if (appConfig.headless()) {
            options.addArguments("--headless=new");
        }
        this.driver = new ChromeDriver(options);
        this.wait = new WebDriverWait(driver, DEFAULT_WAIT);
        driver.get(appConfig.productUrl());
        log.debug("Opened {} for test class {}", appConfig.productUrl(), getClass().getSimpleName());
    }

    @AfterMethod(alwaysRun = true)
    public void teardown() {
        if (driver != null) {
            try {
                driver.quit();
            } catch (Exception ex) {
                log.warn("Error while quitting driver: {}", ex.getMessage());
            }
        }
    }
}
