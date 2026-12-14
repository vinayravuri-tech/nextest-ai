package com.example.automation.tests.leases;

import java.time.Duration;

import org.openqa.selenium.By;
import org.openqa.selenium.WebElement;
import org.openqa.selenium.support.ui.ExpectedConditions;
import org.openqa.selenium.support.ui.WebDriverWait;
import org.testng.Assert;
import org.testng.annotations.Test;

import com.example.automation.pages.LeaseRenewalPage;
import com.example.automation.pages.LoginPage;
import com.example.automation.tests.BaseTest;

/**
 * Verifies the standard lease-renewal happy path for a tenant in good standing.
 *
 * Why this test exists: lease renewal is a P1 revenue flow. A regression here
 * costs the property tens of thousands per missed renewal; this test gates the
 * renewal CTA in production.
 */
public class LeaseRenewalTest extends BaseTest {

    private static final String TENANT_USERNAME = "tenant.qa@example.test";
    private static final String TENANT_PASSWORD = "Q@-secret-not-real";

    @Test(description = "Tenant in good standing can submit a 12-month renewal")
    public void tenantCanSubmitTwelveMonthRenewal() {
        LoginPage loginPage = new LoginPage(driver);
        loginPage.loginAs(TENANT_USERNAME, TENANT_PASSWORD);

        LeaseRenewalPage renewalPage = new LeaseRenewalPage(driver, wait);
        renewalPage.openRenewalsTab();
        Assert.assertTrue(
            renewalPage.isRenewalOfferVisible(),
            "Expected an active renewal offer to be visible for the test tenant"
        );

        renewalPage.selectTwelveMonthTerm();
        renewalPage.acceptOffer();

        WebElement confirmation = new WebDriverWait(driver, Duration.ofSeconds(20))
            .until(ExpectedConditions.visibilityOfElementLocated(
                By.cssSelector("[data-testid='renewal-confirmation-banner']")));

        Assert.assertEquals(
            confirmation.getText().trim(),
            "Renewal submitted successfully.",
            "Confirmation banner text did not match the expected success copy"
        );
        log.info("Renewal submission confirmed for tenant {}", TENANT_USERNAME);
    }
}
