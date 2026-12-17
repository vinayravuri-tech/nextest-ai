'use strict'
/** The one shape every test-management provider must return. */

const stripOnce = (s) => String(s ?? '')
  .replace(/<br\s*\/?>/gi, '\n').replace(/<\/(p|div|li|tr)>/gi, '\n').replace(/<[^>]+>/g, '')
  .replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&')

// Azure DevOps stores step text as ESCAPED html (&lt;DIV&gt;...), so decode, then strip again.
const stripHtml = (s) => {
  let out = stripOnce(s)
  if (/<[^>]+>/.test(out)) out = stripOnce(out)
  return out.replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim()
}

/** @returns {{id:string,title:string,priority:number|null,module:string,description:string,url:string,steps:{n:number,action:string,expected:string}[]}} */
function normalizeCase(raw = {}) {
  const steps = (Array.isArray(raw.steps) ? raw.steps : []).map((s, i) => ({
    n: Number(s.n) || i + 1,
    action: stripHtml(s.action ?? s.step ?? s.content ?? ''),
    expected: stripHtml(s.expected ?? s.expected_result ?? s.expectedResult ?? ''),
  })).filter(s => s.action || s.expected)
  const pr = Number(raw.priority)
  return {
    id: String(raw.id ?? '').trim(),
    title: stripHtml(raw.title ?? '').slice(0, 300) || `Case ${raw.id}`,
    priority: Number.isFinite(pr) && pr > 0 ? pr : null,
    module: stripHtml(raw.module ?? ''),
    description: stripHtml(raw.description ?? '').slice(0, 4000),
    url: String(raw.url ?? ''),
    steps,
  }
}

module.exports = { normalizeCase, stripHtml }
