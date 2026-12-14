"""Chrome WebDriver factory.

We keep this small and explicit. webdriver-manager handles binary download
once and caches it. Headless mode is configurable via ``APEX_HEADLESS``.
"""
from __future__ import annotations

from typing import Optional

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager

from apex.config import get_config
from apex.utils.logger import get_logger

_log = get_logger("BROWSER")


def build_driver(
    *,
    headless: Optional[bool] = None,
    window_size: str = "1920,1080",
    download_dir: Optional[str] = None,
) -> webdriver.Chrome:
    """Create a Chrome WebDriver configured for APEX runs."""
    cfg = get_config()
    use_headless = cfg.headless if headless is None else headless

    options = Options()
    if use_headless:
        # The 'new' headless mode renders identically to a real browser, which
        # matters because we feed screenshots into a vision model.
        options.add_argument("--headless=new")
    options.add_argument(f"--window-size={window_size}")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-notifications")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    if download_dir:
        options.add_experimental_option(
            "prefs",
            {
                "download.default_directory": download_dir,
                "download.prompt_for_download": False,
                "safebrowsing.enabled": True,
            },
        )

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    driver.set_page_load_timeout(60)
    driver.implicitly_wait(0)  # we use explicit waits exclusively
    _log.info("Chrome WebDriver started (headless=%s)", use_headless)
    return driver
