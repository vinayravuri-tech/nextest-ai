"""SmartLocator — selector resolution with vision fallback.

Resolution order:
  1. data-testid attribute (most stable)
  2. Provided CSS selector
  3. Provided XPath
  4. Heuristic searches (id / name matching the description)
  5. Vision AI fallback (asks Claude Vision for a selector)

A successful match is cached on the locator instance so repeated lookups
inside one step don't hammer the DOM. Healing happens at the Navigator/Healer
layer; this class just resolves what it's asked for.
"""
from __future__ import annotations

import re
from typing import List, Optional

from selenium.common.exceptions import NoSuchElementException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from apex.brain.claude_vision import ClaudeVisionClient
from apex.brain.prompt_library import PromptLibrary
from apex.utils.logger import get_logger


class ElementNotFoundError(WebDriverException):
    """Raised when none of the resolution strategies locate the element."""


_TESTID_RE = re.compile(r"data-testid\s*=\s*['\"]([^'\"]+)['\"]")


class SmartLocator:
    """Resolves descriptions/selectors to ``WebElement`` instances."""

    def __init__(
        self,
        driver: WebDriver,
        *,
        timeout: float = 10.0,
        vision_client: Optional[ClaudeVisionClient] = None,
        page_object_index: Optional["object"] = None,
    ):
        self.driver = driver
        self.timeout = timeout
        self._vision = vision_client
        self._pom_index = page_object_index  # codegen.PageObjectIndex; optional
        self._po_log = get_logger("BROWSER-POM")

    # ── Public API ──────────────────────────────────────────────────────
    def find(
        self,
        *,
        description: str,
        css: Optional[str] = None,
        xpath: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> WebElement:
        """Locate an element using the strategy chain.

        ``description`` is required and is used both as a heuristic input
        (it may contain a data-testid mention) and as the prompt to the
        vision fallback.
        """
        wait_timeout = timeout if timeout is not None else self.timeout

        # 1. Pull a data-testid out of the description if the planner mentioned one.
        testid_match = _TESTID_RE.search(description) if description else None
        if testid_match:
            elem = self._try_css(f"[data-testid='{testid_match.group(1)}']", wait_timeout)
            if elem is not None:
                return elem

        # 2. Provided CSS.
        if css:
            elem = self._try_css(css, wait_timeout)
            if elem is not None:
                return elem

        # 3. Provided XPath.
        if xpath:
            elem = self._try_xpath(xpath, wait_timeout)
            if elem is not None:
                return elem

        # 4. Page Object lookup. THE TEAM'S CANONICAL LOCATORS BEAT ANY
        # AI-or-heuristic guess. If the team's existing Page Object code
        # has a @FindBy for an element matching this description, use it.
        # Ordering this BEFORE heuristics matters: heuristics like
        # ``[id*='tile']`` are so loose they'd match a random footer div and
        # short-circuit the chain before the PO ever got a turn.
        elem = self._page_object_lookup(description, wait_timeout)
        if elem is not None:
            return elem

        # 5. Heuristic — id/name keywords from the description.
        for candidate in self._heuristic_selectors(description):
            elem = self._try_css(candidate, max(1.0, wait_timeout / 4))
            if elem is not None:
                return elem

        # 6. Text-label fallback — deterministic XPath matches across common
        # clickable tags. Handles cases like <a id="btnLogin">Sign In</a>
        # where the AI's CSS guess assumes <button>.
        # CRITICAL: when a text match returns a leaf node (e.g. a <span>
        # holding the label text inside a tile), we walk UP the DOM to find
        # the real clickable container — the parent that actually has the
        # click handler. Clicking the inner text often does nothing on
        # modern web apps; the route handler lives on the wrapper.
        for by, expr in self._text_label_candidates(description):
            try_fn = self._try_xpath if by == By.XPATH else self._try_css
            elem = try_fn(expr, max(1.0, wait_timeout / 4))
            if elem is not None:
                clickable = self._promote_to_clickable_ancestor(elem)
                return clickable or elem

        # 7. DOM enumeration → vision fallback. We hand vision the list of
        # actually-clickable elements on the page so it picks from real
        # options, not from guesses about CSS structure.
        if self._vision is not None:
            elem = self._vision_fallback(description, wait_timeout)
            if elem is not None:
                return elem

        raise ElementNotFoundError(
            f"Could not locate element. description={description!r} css={css!r} xpath={xpath!r}"
        )

    # ── Resolution strategies ───────────────────────────────────────────
    def _try_css(self, selector: str, timeout: float) -> Optional[WebElement]:
        try:
            return WebDriverWait(self.driver, timeout).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, selector))
            )
        except (NoSuchElementException, WebDriverException):
            return None

    def _try_xpath(self, expr: str, timeout: float) -> Optional[WebElement]:
        try:
            return WebDriverWait(self.driver, timeout).until(
                EC.presence_of_element_located((By.XPATH, expr))
            )
        except (NoSuchElementException, WebDriverException):
            return None

    def _heuristic_selectors(self, description: str) -> List[str]:
        if not description:
            return []
        words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]+", description) if len(w) > 2]
        candidates: List[str] = []
        for w in words[:6]:
            candidates.append(f"#{w}")
            candidates.append(f"[id*='{w}']")
            candidates.append(f"[name='{w}']")
            candidates.append(f"[name*='{w}']")
        return candidates

    # ── Text-label fallback ─────────────────────────────────────────────
    # Verb-aware label extractor. Critical not to use a "stopword splitter"
    # here: words like ``in`` and ``on`` are commonly PART of button labels
    # ("Sign In", "Log On"), so stopword splitting would mangle them.
    _LABEL_PAT = re.compile(
        r"""
        \b(?:click|press|tap|select|choose|hit|open|toggle|enable|disable|pick|check|verify|navigate)\b
        (?:\s+(?:on|to))?
        (?:\s+(?:the|a|an))?              # absorb leading article
        \s+
        (?P<label>[A-Za-z][\w'\- ]*?)
        \s*
        (?:
            \b(?:button|link|icon|tile|tab|menu|option|switch|toggle|field|checkbox|dropdown)\b
            |
            \s(?:to|if|when|on|from|for|with|and|that|into)\s
            |
            $
        )
        """,
        re.IGNORECASE | re.VERBOSE,
    )
    _GENERIC_LABELS = frozenset({
        "a", "an", "the", "it", "this", "that", "form", "page", "screen",
    })

    @classmethod
    def _extract_labels(cls, description: str) -> List[str]:
        """Extract likely button/link labels from a free-form description.

        Examples:
            "Click the Sign In (or Login) button"  → ["Sign In", "Login"]
            "Click on the RM tile"                → ["RM"]
            "Press Save"                            → ["Save"]
            "Click the Sign In button to submit"    → ["Sign In"]
            "Toggle the Combined Forecast switch"   → ["Combined Forecast"]
            "Sign In button"                        → ["Sign In"]
        """
        if not description:
            return []
        labels: List[str] = []

        # 1. Quoted strings are exact labels.
        for quoted in re.findall(r"['\"]([^'\"]+)['\"]", description):
            quoted = quoted.strip()
            if quoted and quoted.lower() not in cls._GENERIC_LABELS:
                labels.append(quoted)

        # 2. Parenthetical alternatives: "Sign In (or Login)" → also "Login".
        paren_match = re.search(r"\(([^)]+)\)", description)
        stripped_desc = description
        if paren_match:
            inner = paren_match.group(1)
            inner = re.sub(r"^(?:or|and)\s+", "", inner, flags=re.IGNORECASE).strip()
            if inner and inner.lower() not in cls._GENERIC_LABELS:
                labels.append(inner)
            stripped_desc = description[: paren_match.start()] + " " + description[paren_match.end():]

        # 3. Verb-aware extraction: "click/press/etc. (the) LABEL (suffix)".
        for m in cls._LABEL_PAT.finditer(stripped_desc):
            label = (m.group("label") or "").strip(" -")
            # Strip any leading article that snuck past the regex absorption.
            label = re.sub(r"^(?:the|a|an)\s+", "", label, flags=re.IGNORECASE).strip()
            # Reject extraction-failures that picked up entire clauses
            # (4+ words is almost certainly a sign we matched too greedily).
            if len(label.split()) > 4:
                continue
            if label and len(label) >= 2 and label.lower() not in cls._GENERIC_LABELS:
                labels.append(label)

        # 4. Fallback for descriptions with NO verb (e.g. "Sign In button"):
        # match anything before "button/link/icon".
        if not labels:
            tail_match = re.search(
                r"^\s*([A-Za-z][\w'\- ]*?)\s+(?:button|link|icon|tile|tab|menu)\b",
                description,
                re.IGNORECASE,
            )
            if tail_match:
                labels.append(tail_match.group(1).strip())

        # Dedupe (case-insensitive) preserving order; cap at 4.
        seen: set = set()
        deduped: List[str] = []
        for label in labels:
            key = label.lower()
            if key in seen:
                continue
            seen.add(key)
            deduped.append(label)
        return deduped[:4]

    @classmethod
    def _text_label_candidates(cls, description: str) -> List[tuple]:
        """Build (By, selector) candidates for the description's text labels.

        Tries every label across the common clickable tag set, with exact
        and contains matches. Costs nothing — these are deterministic DOM
        queries via Selenium.
        """
        candidates: List[tuple] = []
        clickable_tags = ("a", "button", "input", "span", "div", "li")
        for label in cls._extract_labels(description):
            # XPath text matches — most reliable for visible buttons regardless of tag.
            safe = label.replace("'", "\\'")
            # Exact normalized text match across any tag.
            candidates.append((By.XPATH, f"//*[normalize-space(.)='{safe}']"))
            # input value (for <input type='submit' value='Sign In'>).
            candidates.append((By.XPATH, f"//input[@value='{safe}']"))
            candidates.append((By.XPATH, f"//input[contains(@value, '{safe}')]"))
            # Per-tag exact + contains matches. We don't lower-case here —
            # XPath text() is case-sensitive; vision typically passes the
            # visible label as-is.
            for tag in clickable_tags:
                candidates.append((By.XPATH, f"//{tag}[normalize-space(.)='{safe}']"))
                candidates.append((By.XPATH, f"//{tag}[contains(normalize-space(.), '{safe}')]"))
        return candidates

    def _vision_fallback(self, description: str, timeout: float) -> Optional[WebElement]:
        """DOM-aware Vision fallback.

        Critical for cases where the test description uses an acronym ("RM")
        but the UI shows the full name ("Revenue Management"). We give
        Vision both the screenshot AND a structured list of every visible
        clickable element on the page so it can match semantically — even
        when the strings don't share characters.
        """
        log = get_logger("BROWSER-LOCATOR")
        try:
            png = self.driver.get_screenshot_as_png()
            import base64
            screenshot_b64 = base64.b64encode(png).decode("ascii")

            # Enumerate clickable DOM elements with enough metadata for
            # Vision to pick from real candidates rather than invent selectors.
            candidates = self._enumerate_clickables()
            user_prompt = PromptLibrary.user_healer(
                element_description=description,
                original_selector="(none)",
            )
            if candidates:
                lines = ["", "Candidate clickable elements on the current page:"]
                for i, c in enumerate(candidates[:40], 1):
                    lines.append(
                        f"  {i}. <{c['tag']}>"
                        f" text={c['text']!r}"
                        f" id={c['id']!r}"
                        f" data-testid={c['testid']!r}"
                        f" class={c['cls']!r}"
                        f" href={c['href']!r}"
                    )
                lines.append("")
                lines.append(
                    "When you return selectors, you MAY reference the element by its actual "
                    "id, data-testid, class, or visible text from the list above. Acronyms in "
                    "the description (e.g. 'RM') often map to expanded names on the page "
                    "(e.g. 'Revenue Management'). Match semantically using both the "
                    "screenshot AND the candidate list."
                )
                user_prompt = user_prompt + "\n" + "\n".join(lines)

            result = self._vision.analyse_screenshot(
                system=PromptLibrary.HEALER_SYSTEM,
                user=user_prompt,
                screenshot_b64=screenshot_b64,
            )
            for sel in result.get("selectors", []) or []:
                strategy = (sel.get("strategy") or "").lower()
                value = sel.get("value") or ""
                if not value:
                    continue
                elem = self._resolve_strategy(strategy, value, max(1.0, timeout / 2))
                if elem is not None:
                    log.info("Vision fallback matched (%s) %s", strategy, value)
                    promoted = self._promote_to_clickable_ancestor(elem)
                    return promoted or elem
        except Exception as exc:  # vision is best-effort
            log.debug("Vision fallback errored: %s", exc)
        return None

    def _resolve_strategy(self, strategy: str, value: str, timeout: float) -> Optional[WebElement]:
        """Dispatch Vision-returned + @FindBy strategy strings to the right By.

        Supports the full Selenium strategy set so Page Object locators work
        regardless of how the team declared them.
        """
        s = (strategy or "").lower()
        if s in {"xpath"}:
            return self._try_xpath(value, timeout)
        if s == "id":
            return self._try_css(f"#{value.lstrip('#')}", timeout)
        if s == "name":
            return self._try_css(f"[name='{value}']", timeout)
        if s == "data-testid":
            sel = value if value.startswith("[") else f"[data-testid='{value}']"
            return self._try_css(sel, timeout)
        if s == "classname":
            return self._try_css("." + value.lstrip("."), timeout)
        if s == "tagname":
            return self._try_css(value, timeout)
        if s == "linktext":
            try:
                return WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((By.LINK_TEXT, value))
                )
            except WebDriverException:
                return None
        if s == "partiallinktext":
            try:
                return WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((By.PARTIAL_LINK_TEXT, value))
                )
            except WebDriverException:
                return None
        # Default (css, or unrecognized strategy): try as a CSS selector.
        return self._try_css(value, timeout)

    # ── Page Object lookup ──────────────────────────────────────────────
    def _page_object_lookup(self, description: str, timeout: float) -> Optional[WebElement]:
        """Try locators from the team's existing Page Objects.

        Strategy:
          1. Ask PageObjectIndex for top-N Page Objects relevant to the
             description + current URL (cast a wider net than 3 because
             Page-object naming clusters by domain, e.g. many RM*Page
             classes — most are API stubs with 0 fields).
          2. Filter out POs that declare zero @FindBy fields — they can't
             possibly contain the locator we need.
          3. For each surviving PO, pick the best-matching field by name +
             selector token overlap. Take the FIRST PO whose best field
             actually resolves on the live DOM.

        No-op when the PO index isn't configured. Costs one Chroma query
        per call (sub-millisecond once the embedder is warm).
        """
        if self._pom_index is None:
            return None
        try:
            available = getattr(self._pom_index, "available", False)
            if not available:
                return None
            try:
                url = self.driver.current_url
            except WebDriverException:
                url = ""
            query = f"{description} | {url}"
            # Pull a wider candidate pool — many enterprise repos have
            # families of name-similar PO classes where only a few have
            # the real UI fields.
            page_objects = self._pom_index.retrieve_relevant(query_text=query, n_results=8)
        except Exception as exc:
            self._po_log.debug("PO retrieval errored: %s", exc)
            return None

        if not page_objects:
            return None

        # Skip POs with zero @FindBy fields — they're typically API/REST
        # wrappers with no UI locators to offer.
        with_fields = [po for po in page_objects if po.fields]
        if not with_fields:
            self._po_log.debug("PO retrieval returned %d POs but all had 0 fields", len(page_objects))
            return None

        for po in with_fields:
            try:
                fld = self._pom_index.retrieve_field_for(description=description, page_object=po)
            except Exception:
                continue
            if fld is None or not fld.selector:
                continue
            elem = self._resolve_strategy(fld.strategy, fld.selector, max(1.0, timeout / 3))
            if elem is not None:
                self._po_log.info(
                    "Page-object hit: %s.%s (@FindBy %s='%s')",
                    po.class_name, fld.name, fld.strategy, fld.selector[:60],
                )
                # PO selector might still match a child text/icon node;
                # promote to the clickable container if one exists.
                promoted = self._promote_to_clickable_ancestor(elem)
                return promoted or elem
        return None

    # ── Clickable ancestor finder ───────────────────────────────────────
    # Modern web apps put click handlers on container elements (tile cards,
    # menu items, nav links) and let CHILD text/icon nodes inherit pointer
    # events visually only. A locator that matches the inner text node will
    # find an element that "exists" but clicking it does nothing — the
    # handler is on the parent. This walks the DOM up to the real clickable.
    _CLICKABLE_ANCESTOR_JS = r"""
    const el = arguments[0];
    const MAX_DEPTH = 12;
    const CLICKABLE_TAGS = new Set(['a', 'button', 'input', 'select', 'textarea', 'label']);
    const CLICKABLE_ROLES = new Set(['button', 'link', 'tab', 'menuitem', 'menuitemradio', 'menuitemcheckbox', 'option', 'checkbox', 'switch']);
    const CLICKABLE_CLASS_RE = /\b(clickable|tile|card|panel|btn|menu-item|nav-item|product-tile|module-tile|module|action)\b/i;
    function isClickable(node) {
        if (!node || node.nodeType !== 1) return false;
        const tag = node.tagName.toLowerCase();
        if (CLICKABLE_TAGS.has(tag)) return true;
        const role = node.getAttribute('role');
        if (role && CLICKABLE_ROLES.has(role)) return true;
        if (node.hasAttribute('onclick')) return true;
        if (node.hasAttribute('href')) return true;
        if (node.hasAttribute('ng-click')) return true;
        if (node.hasAttribute('(click)')) return true;
        const cls = (node.className || '').toString();
        if (cls && CLICKABLE_CLASS_RE.test(cls)) return true;
        try {
            const cursor = window.getComputedStyle(node).cursor;
            if (cursor === 'pointer') return true;
        } catch (e) {}
        return false;
    }
    // If the original is already clickable, return it (caller treats this as "no change needed").
    if (isClickable(el)) return el;
    let current = el.parentElement;
    let depth = 0;
    while (current && current !== document.body && depth < MAX_DEPTH) {
        if (isClickable(current)) return current;
        current = current.parentElement;
        depth++;
    }
    return null;
    """

    def _promote_to_clickable_ancestor(self, elem: WebElement) -> Optional[WebElement]:
        """Return a clickable ancestor of ``elem``, or None if the element is
        already clickable / no clickable parent exists.

        Use this immediately after a text-XPath or vision match — those often
        return inner text/icon nodes, but the click handler lives on a tile
        container several levels up the DOM.
        """
        try:
            ancestor = self.driver.execute_script(self._CLICKABLE_ANCESTOR_JS, elem)
        except WebDriverException as exc:
            self._po_log.debug("clickable-ancestor JS failed: %s", exc)
            return None
        if ancestor is None:
            return None
        try:
            # Sanity: only promote if the ancestor is a different element than
            # what we already had. If it's the same element, no promotion is
            # needed — caller uses the original.
            if ancestor.id == elem.id:
                return None
        except Exception:
            pass
        try:
            self._po_log.info(
                "Promoted to clickable ancestor: <%s> (was <%s>)",
                ancestor.tag_name, elem.tag_name,
            )
        except WebDriverException:
            pass
        return ancestor

    # ── DOM enumeration ─────────────────────────────────────────────────
    _ENUM_JS = r"""
    const tags = ['a', 'button', 'input', 'div', 'span', 'li', '[role=button]'];
    const seen = new Set();
    const out = [];
    function visible(el) {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return false;
        const s = window.getComputedStyle(el);
        return s && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
    }
    for (const sel of tags) {
        for (const el of document.querySelectorAll(sel)) {
            if (seen.has(el)) continue;
            seen.add(el);
            if (!visible(el)) continue;
            const text = ((el.innerText || el.value || el.alt || '') + '').replace(/\s+/g, ' ').trim();
            const id = el.id || '';
            const testid = el.getAttribute('data-testid') || el.getAttribute('data-test') || '';
            const cls = (el.className || '').toString().substring(0, 60);
            const href = el.getAttribute('href') || '';
            // Skip containers with no useful identification.
            if (!text && !id && !testid && !href) continue;
            // Drop very long-text elements (usually entire panels/articles).
            if (text.length > 120) continue;
            out.push({
                tag: el.tagName.toLowerCase(),
                text: text.substring(0, 80),
                id: id,
                testid: testid,
                cls: cls,
                href: href.substring(0, 80),
            });
            if (out.length >= 80) return out;
        }
    }
    return out;
    """

    def _enumerate_clickables(self):
        """Visible clickable elements on the current page as metadata dicts.

        Best-effort — returns ``[]`` if the JS fails or the page isn't ready.
        Capped at 80 elements; sorted naturally by DOM order.
        """
        try:
            return self.driver.execute_script(self._ENUM_JS) or []
        except Exception:
            return []
