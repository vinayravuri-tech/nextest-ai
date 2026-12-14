"""APEX browser layer.

Named ``browser`` rather than ``selenium`` because a local package called
``selenium`` would shadow the installed Selenium SDK and break imports.
"""
from apex.browser.apex_driver import build_driver
from apex.browser.screen_capture import ScreenCapture
from apex.browser.smart_locator import SmartLocator, ElementNotFoundError

__all__ = ["build_driver", "ScreenCapture", "SmartLocator", "ElementNotFoundError"]
