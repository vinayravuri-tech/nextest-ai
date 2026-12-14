'use strict'
const logger = require('../utils/logger')
const path = require('path')
const fs = require('fs/promises')

class ExplorerService {
  /**
   * Explore a website and map its structure
   * Feature 1: Crawl Any Website Automatically
   * Feature 2: UI Element Extraction (structured JSON)
   * Feature 3: Locator Intelligence (testId→id→name→aria→css→xpath)
   * Feature 4: Page Detection (login/signup/contact/etc.)
   */
  /**
   * @param {string} targetUrl - URL to explore after optional login
   * @param {{ log: Function, auth?: {
   *   loginUrl?: string,
   *   username?: string,
   *   password?: string,
   *   usernameSelector?: string,
   *   passwordSelector?: string,
   *   submitSelector?: string
   * } }} options
   */
  async explore(targetUrl, { log, auth }) {
    await log(`🌐 Navigating to ${targetUrl}`)
    let result

    try {
      result = await this.playwrightExplore(targetUrl, { log, auth })
    } catch (err) {
      logger.warn('Playwright unavailable, using HTTP exploration:', err.message)
      result = await this.httpExplore(targetUrl, { log })
    }

    return result
  }

  /**
   * Feature 4: Detect page type from page structure
   */
  detectPageType(inputs, buttons, forms, url = '') {
    const urlLower = url.toLowerCase()
    const inputTypes = inputs.map(i => (i.type || '').toLowerCase())
    const inputNames = inputs.map(i => (i.name || i.id || i.placeholder || '').toLowerCase())
    const buttonTexts = buttons.map(b => (b.text || '').toLowerCase())
    const allText = [...inputNames, ...buttonTexts].join(' ')

    // Login page detection
    if (
      (urlLower.includes('login') || urlLower.includes('signin') || urlLower.includes('sign-in')) ||
      (inputTypes.includes('password') && inputTypes.some(t => t === 'email' || t === 'text') &&
        buttonTexts.some(t => t.includes('login') || t.includes('sign in') || t.includes('log in')))
    ) return 'login'

    // Signup page detection
    if (
      urlLower.includes('signup') || urlLower.includes('register') || urlLower.includes('sign-up') ||
      (inputTypes.includes('password') && allText.includes('confirm') && buttonTexts.some(t => t.includes('sign up') || t.includes('register') || t.includes('create')))
    ) return 'signup'

    // Contact form detection
    if (
      urlLower.includes('contact') ||
      (inputTypes.includes('email') && inputs.some(i => (i.name || '').toLowerCase().includes('message') || (i.type || '').toLowerCase() === 'textarea') && forms.length > 0)
    ) return 'contact'

    // Checkout / payment detection
    if (
      urlLower.includes('checkout') || urlLower.includes('payment') || urlLower.includes('cart') ||
      allText.includes('credit card') || allText.includes('billing')
    ) return 'checkout'

    // Search page detection
    if (
      urlLower.includes('search') || inputs.some(i => (i.name || '').toLowerCase() === 'q' || (i.placeholder || '').toLowerCase().includes('search'))
    ) return 'search'

    // Profile / account page
    if (
      urlLower.includes('profile') || urlLower.includes('account') || urlLower.includes('settings')
    ) return 'profile'

    // Dashboard / home
    if (urlLower === '' || urlLower === '/' || urlLower.includes('dashboard') || urlLower.includes('home')) return 'dashboard'

    return 'general'
  }

  /**
   * Locator Intelligence — Feature 3
   * Priority: data-testid > id > name > aria-label > CSS > XPath
   */
  getBestLocator(el) {
    if (el.testId) return { selector: `[data-testid="${el.testId}"]`, strategy: 'data-testid' }
    if (el.id)     return { selector: `#${el.id}`, strategy: 'id' }
    if (el.name)   return { selector: `[name="${el.name}"]`, strategy: 'name' }
    if (el.ariaLabel) return { selector: `[aria-label="${el.ariaLabel}"]`, strategy: 'aria-label' }
    if (el.css)    return { selector: el.css, strategy: 'css' }
    if (el.xpath)  return { selector: el.xpath, strategy: 'xpath' }
    return { selector: el.css || 'body', strategy: 'fallback' }
  }

  async playwrightExplore(targetUrl, { log, auth }) {
    const { chromium } = require('playwright')

    const headless = (process.env.NEXTEST_HEADLESS || '').toLowerCase() === 'true'
    await log(`🚀 Browser auto-launched (Chromium ${headless ? 'headless' : 'headed'})`)
    const browser = await chromium.launch({ headless })
    const context = await browser.newContext({
      userAgent: 'Mozilla/5.0 (compatible; NexTestBot/1.0)',
      viewport: { width: 1280, height: 720 },
    })
    const page = await context.newPage()

    const pagesVisited = new Set()
    const forms = []
    const buttons = []
    const inputs = []
    const navigation = []
    const links = []
    const pages = []
    let screenshotPath = null

    try {
      // Optional auth-aware login flow
      // If auth details are provided, first navigate to loginUrl (or targetUrl)
      // and perform a basic username/password login before exploration.
      if (auth && auth.username && auth.password) {
        const loginUrl = auth.loginUrl || targetUrl
        const userSel = auth.usernameSelector || 'input[name="username"], input[name="email"], input[type="email"]'
        const passSel = auth.passwordSelector || 'input[type="password"], input[name="password"]'
        const submitSel = auth.submitSelector || 'button[type="submit"], button[data-testid="login"], [data-testid="login-btn"]'

        await log(`🔐 Performing login at ${loginUrl}`)
        await page.goto(loginUrl, { waitUntil: 'networkidle', timeout: 30000 })

        try {
          const usernameInput = await page.locator(userSel).first()
          const passwordInput = await page.locator(passSel).first()
          const submitButton = await page.locator(submitSel).first()

          await usernameInput.fill(auth.username)
          await passwordInput.fill(auth.password)
          await submitButton.click()

          await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {})
          await log('✅ Login step completed (network idle)')
        } catch (loginErr) {
          await log(`⚠ Login flow failed: ${loginErr.message}`, 'warn')
        }

        // After login, if targetUrl is different from loginUrl, navigate there
        if (targetUrl && targetUrl !== loginUrl) {
          await page.goto(targetUrl, { waitUntil: 'networkidle', timeout: 30000 })
        }
      } else {
        await page.goto(targetUrl, { waitUntil: 'networkidle', timeout: 30000 })
      }
      const pageTitle = await page.title()
      await log(`✓ Page loaded: ${pageTitle}`)

      // Take screenshot of the main page
      try {
        const uploadsDir = path.join(__dirname, '../../uploads/screenshots')
        await fs.mkdir(uploadsDir, { recursive: true })
        const fileName = `explore_${Date.now()}_${Math.random().toString(16).slice(2)}.png`
        const diskPath = path.join(uploadsDir, fileName)
        await page.screenshot({ path: diskPath, fullPage: false })
        screenshotPath = `/uploads/screenshots/${fileName}`
        await log(`📸 Screenshot captured`)
      } catch { screenshotPath = null }

      // Collect forms
      const formData = await page.evaluate(() =>
        Array.from(document.forms).map(f => ({
          action: f.action, method: f.method,
          fields: Array.from(f.elements).map(el => ({
            type: el.type, name: el.name, id: el.id,
            placeholder: el.placeholder || '',
          })).filter(el => el.type !== 'submit'),
        }))
      )
      forms.push(...formData)
      await log(`Found ${formData.length} forms`)

      // Collect interactive elements with locator intelligence
      const interactives = await page.evaluate(() => {
        const getCssPath = (el) => {
          if (!(el instanceof Element)) return ''
          const path = []
          while (el.nodeType === Node.ELEMENT_NODE) {
            let selector = el.nodeName.toLowerCase()
            if (el.id) {
              selector += '#' + el.id
              path.unshift(selector)
              break
            } else {
              let sib = el, nth = 1
              while (sib = sib.previousElementSibling) {
                if (sib.nodeName.toLowerCase() == selector) nth++
              }
              if (nth != 1) selector += ':nth-of-type(' + nth + ')'
            }
            path.unshift(selector)
            el = el.parentNode
          }
          return path.join(' > ')
        }

        const getXPath = (el) => {
          if (el.id !== '') return 'id("' + el.id + '")'
          if (el === document.body) return el.tagName
          let ix = 0
          let siblings = el.parentNode ? el.parentNode.childNodes : []
          for (let i = 0; i < siblings.length; i++) {
            let sibling = siblings[i]
            if (sibling === el) return getXPath(el.parentNode) + '/' + el.tagName + '[' + (ix + 1) + ']'
            if (sibling.nodeType === 1 && sibling.tagName === el.tagName) ix++
          }
          return ''
        }

        const mapElement = (el) => ({
          text: el.textContent?.trim().slice(0, 50),
          id: el.id || '',
          name: el.name || '',
          type: el.type || '',
          testId: el.dataset?.testid || '',
          ariaLabel: el.getAttribute('aria-label') || '',
          placeholder: el.placeholder || '',
          href: el.href || '',
          css: getCssPath(el),
          xpath: '/' + getXPath(el).toLowerCase(),
        })

        return {
          buttons: Array.from(document.querySelectorAll('button, [role="button"], input[type="submit"]'))
            .slice(0, 50).map(mapElement),
          inputs: Array.from(document.querySelectorAll('input, textarea, select'))
            .slice(0, 50).map(mapElement),
          links: Array.from(document.querySelectorAll('a[href]'))
            .slice(0, 30).map(mapElement).filter(l => l.href.startsWith(document.location.origin)),
          navItems: Array.from(document.querySelectorAll('nav a, [role="navigation"] a'))
            .slice(0, 20).map(mapElement),
        }
      })

      buttons.push(...interactives.buttons)
      inputs.push(...interactives.inputs)
      navigation.push(...interactives.navItems)
      links.push(...interactives.links)

      // Apply locator intelligence — add bestLocator to each element
      const enriched = (arr) => arr.map(el => ({ ...el, bestLocator: this.getBestLocator(el) }))

      await log(`Found ${buttons.length} buttons, ${inputs.length} inputs, ${navigation.length} nav items`)

      // Detect page type — Feature 4
      const pageType = this.detectPageType(inputs, buttons, forms, targetUrl)
      await log(`🔍 Page type detected: ${pageType.toUpperCase()}`)

      // Crawl discovered links
      pagesVisited.add(targetUrl)
      pages.push({ url: targetUrl, title: pageTitle, type: pageType })

      for (const link of interactives.links.slice(0, 8)) {
        if (!pagesVisited.has(link.href)) {
          try {
            pagesVisited.add(link.href)
            await page.goto(link.href, { waitUntil: 'domcontentloaded', timeout: 10000 })
            const title = await page.title()
            // detect type for sub-pages too
            const subPageInputs = await page.evaluate(() =>
              Array.from(document.querySelectorAll('input')).map(el => ({ type: el.type, name: el.name, id: el.id, placeholder: el.placeholder || '' }))
            ).catch(() => [])
            const subPageBtns = await page.evaluate(() =>
              Array.from(document.querySelectorAll('button')).map(el => ({ text: el.textContent?.trim() || '' }))
            ).catch(() => [])
            const subType = this.detectPageType(subPageInputs, subPageBtns, [], link.href)
            pages.push({ url: link.href, title, type: subType })
            await log(`Crawled: ${link.href} [${subType}]`)
          } catch { /* skip failed pages */ }
        }
      }

      await browser.close()

      const enrichedButtons = enriched(buttons)
      const enrichedInputs = enriched(inputs)
      const enrichedLinks = enriched(links)
      const enrichedNav = enriched(navigation)

      // Feature 2: structured JSON UI map
      const uiMap = {
        url: targetUrl,
        pageType,
        pages: pages.length,
        forms: forms.map(f => ({
          action: f.action,
          method: f.method,
          fields: f.fields,
        })),
        buttons: enrichedButtons.map(b => ({
          text: b.text,
          type: b.type,
          bestLocator: b.bestLocator,
        })),
        inputs: enrichedInputs.map(i => ({
          type: i.type,
          name: i.name,
          placeholder: i.placeholder,
          bestLocator: i.bestLocator,
        })),
        links: enrichedLinks.map(l => ({
          href: l.href,
          text: l.text,
          bestLocator: l.bestLocator,
        })),
        navigation: enrichedNav.map(n => ({
          href: n.href,
          text: n.text,
          bestLocator: n.bestLocator,
        })),
      }

      return {
        baseUrl: targetUrl,
        pagesCount: pages.length,
        elementsCount: buttons.length + inputs.length,
        pageType,
        pages,
        forms,
        buttons: enrichedButtons,
        inputs: enrichedInputs,
        navigation: enrichedNav,
        links: enrichedLinks,
        screenshotPath,
        uiMap,  // Feature 2: full structured JSON map
      }
    } catch (err) {
      await browser.close()
      throw err
    }
  }

  async httpExplore(targetUrl, { log }) {
    const axios = require('axios')
    await log('Using HTTP-based exploration (headless browser unavailable)')

    try {
      const res = await axios.get(targetUrl, {
        timeout: 15000,
        headers: { 'User-Agent': 'Mozilla/5.0 (compatible; NextestBot/1.0)' },
      })
      const html = res.data

      const titleMatch = html.match(/<title[^>]*>([^<]+)<\/title>/i)
      const pageTitle = titleMatch ? titleMatch[1].trim() : 'Homepage'

      const inputRegex = /<input([^>]*)>/gi
      const inputs = []
      let inputMatch
      while ((inputMatch = inputRegex.exec(html)) !== null) {
        const attrs = inputMatch[1]
        const type = (attrs.match(/type=["']([^"']+)["']/i) || [])[1] || 'text'
        const name = (attrs.match(/name=["']([^"']+)["']/i) || [])[1] || ''
        const id = (attrs.match(/id=["']([^"']+)["']/i) || [])[1] || ''
        const placeholder = (attrs.match(/placeholder=["']([^"']+)["']/i) || [])[1] || ''
        const testId = (attrs.match(/data-testid=["']([^"']+)["']/i) || [])[1] || ''
        const ariaLabel = (attrs.match(/aria-label=["']([^"']+)["']/i) || [])[1] || ''
        if (type !== 'hidden') {
          const el = { type, name, id, placeholder, testId, ariaLabel }
          inputs.push({ ...el, bestLocator: this.getBestLocator(el) })
        }
      }

      const buttonRegex = /<button([^>]*)>([^<]*)<\/button>/gi
      const buttons = []
      let btnMatch
      while ((btnMatch = buttonRegex.exec(html)) !== null) {
        const attrs = btnMatch[1]
        const text = btnMatch[2].trim()
        const type = (attrs.match(/type=["']([^"']+)["']/i) || [])[1] || 'button'
        const id = (attrs.match(/id=["']([^"']+)["']/i) || [])[1] || ''
        const testId = (attrs.match(/data-testid=["']([^"']+)["']/i) || [])[1] || ''
        if (text) {
          const el = { text, type, id, name: '', testId, ariaLabel: '' }
          buttons.push({ ...el, selector: id ? `#${id}` : `button:has-text("${text}")`, bestLocator: this.getBestLocator(el) })
        }
      }

      const formRegex = /<form([^>]*)>/gi
      const forms = []
      let formMatch
      while ((formMatch = formRegex.exec(html)) !== null) {
        const attrs = formMatch[1]
        const action = (attrs.match(/action=["']([^"']+)["']/i) || [])[1] || '/'
        const method = (attrs.match(/method=["']([^"']+)["']/i) || [])[1] || 'GET'
        forms.push({ action, method, fields: inputs.map(i => i.name).filter(Boolean) })
      }

      const linkRegex = /href=["']([^"'#][^"']*?)["'][^>]*>([^<]+)<\/a>/gi
      const navigation = []
      let linkMatch
      while ((linkMatch = linkRegex.exec(html)) !== null) {
        const href = linkMatch[1]
        const text = linkMatch[2].trim()
        if (href && text && !href.startsWith('javascript:') && navigation.length < 15) {
          const fullHref = href.startsWith('http') ? href : `${new URL(targetUrl).origin}${href.startsWith('/') ? '' : '/'}${href}`
          navigation.push({ href: fullHref, text })
        }
      }

      // Feature 4: detect page type from extracted elements
      const pageType = this.detectPageType(inputs, buttons, forms, targetUrl)
      await log(`🔍 Page type detected: ${pageType.toUpperCase()}`)
      await log(`Extracted: ${forms.length} forms, ${inputs.length} inputs, ${buttons.length} buttons, ${navigation.length} links`)

      const uiMap = {
        url: targetUrl,
        pageType,
        forms: forms.slice(0, 5),
        buttons: buttons.slice(0, 20).map(b => ({ text: b.text, type: b.type, bestLocator: b.bestLocator })),
        inputs: inputs.slice(0, 20).map(i => ({ type: i.type, name: i.name, placeholder: i.placeholder, bestLocator: i.bestLocator })),
        links: navigation,
      }

      return {
        baseUrl: targetUrl,
        pagesCount: 1,
        elementsCount: inputs.length + buttons.length,
        pageType,
        pages: [{ url: targetUrl, title: pageTitle, type: pageType }],
        forms,
        buttons,
        inputs,
        navigation,
        links: navigation,
        htmlSnippet: html.slice(0, 2000),
        uiMap,  // Feature 2
      }
    } catch (err) {
      await log(`Could not reach URL (${err.message}), using minimal exploration`, 'warn')
      return {
        baseUrl: targetUrl,
        pagesCount: 1,
        elementsCount: 0,
        pageType: 'general',
        pages: [{ url: targetUrl, title: 'Unknown', type: 'general' }],
        forms: [], buttons: [], inputs: [], navigation: [],
        uiMap: { url: targetUrl, pageType: 'general', forms: [], buttons: [], inputs: [] },
      }
    }
  }
}

module.exports = new ExplorerService()
