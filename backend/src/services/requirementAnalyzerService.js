'use strict'
/**
 * Requirement Analyzer Service — Advanced NLP for Test Requirements
 * ==================================================================
 * Features:
 *  - Extract actors, actions, validations from natural language
 *  - Identify test types (functional, security, performance)
 *  - Generate acceptance criteria
 *  - Map requirements to test scenarios
 *  - Risk assessment for requirements
 */
const { query } = require('../db/connection')
const logger = require('../utils/logger')

class RequirementAnalyzerService {
  /**
   * Analyze user requirement and extract structured test data
   */
  async analyzeRequirement(requirement, projectId = null) {
    if (!requirement || requirement.trim().length === 0) {
      return this._getDefaultAnalysis()
    }

    const aiService = require('./aiService')

    const system = `You are a QA requirements analyst. Extract structured test information from user requirements.

Return ONLY JSON:
{
  "actors": ["user", "admin", "system"],
  "actions": ["login", "submit form", "validate"],
  "validations": ["error message shown", "success page displayed"],
  "testTypes": ["functional", "security", "ui", "negative"],
  "priority": "high|medium|low",
  "riskLevel": "critical|high|medium|low",
  "acceptanceCriteria": ["criterion 1", "criterion 2"],
  "suggestedScenarios": [
    {
      "name": "scenario name",
      "type": "positive|negative|boundary|security",
      "steps": ["step 1", "step 2"],
      "expectedResult": "what should happen"
    }
  ],
  "securityConcerns": ["SQL injection risk", "XSS vulnerability"],
  "boundaryConditions": ["empty input", "max length", "special characters"]
}`

    const prompt = `Analyze this test requirement:

"${requirement}"

Extract all actors, actions, validations, test types, and generate comprehensive test scenarios.`

    try {
      const text = await aiService.callLLM(system, [{ role: 'user', content: prompt }], 2000)
      const parsed = aiService.extractJSON(text)

      if (parsed && parsed.actors) {
        // Store analysis in database
        if (projectId) {
          await query(
            `INSERT INTO requirement_analyses (project_id, requirement_text, analysis_data)
             VALUES ($1, $2, $3)`,
            [projectId, requirement, JSON.stringify(parsed)]
          )
        }

        return parsed
      }
    } catch (err) {
      logger.warn('Requirement analysis failed:', err.message)
    }

    return this._getDefaultAnalysis()
  }

  /**
   * Extract test scenarios from requirement
   */
  async extractScenarios(requirement, context = {}) {
    const analysis = await this.analyzeRequirement(requirement, context.projectId)
    return analysis.suggestedScenarios || []
  }

  /**
   * Assess risk level of requirement
   */
  async assessRisk(requirement) {
    const riskKeywords = {
      critical: ['payment', 'transaction', 'security', 'authentication', 'authorization', 'password', 'credit card', 'personal data'],
      high: ['login', 'signup', 'registration', 'upload', 'delete', 'admin', 'database'],
      medium: ['form', 'validation', 'search', 'filter', 'sort'],
      low: ['display', 'view', 'read', 'list', 'show']
    }

    const lowerReq = requirement.toLowerCase()

    for (const [level, keywords] of Object.entries(riskKeywords)) {
      if (keywords.some(kw => lowerReq.includes(kw))) {
        return {
          level,
          keywords: keywords.filter(kw => lowerReq.includes(kw)),
          recommendation: this._getRiskRecommendation(level)
        }
      }
    }

    return { level: 'low', keywords: [], recommendation: 'Standard test coverage' }
  }

  /**
   * Generate acceptance criteria from requirement
   */
  async generateAcceptanceCriteria(requirement) {
    const aiService = require('./aiService')

    const system = `You are a QA analyst. Generate clear acceptance criteria in Given-When-Then format.

Return ONLY JSON array:
[
  {
    "given": "precondition",
    "when": "action",
    "then": "expected result"
  }
]`

    const prompt = `Generate acceptance criteria for: "${requirement}"`

    try {
      const text = await aiService.callLLM(system, [{ role: 'user', content: prompt }], 1000)
      const parsed = aiService.extractJSON(text)
      if (Array.isArray(parsed)) return parsed
    } catch (err) {
      logger.warn('Acceptance criteria generation failed:', err.message)
    }

    return [
      {
        given: 'User is on the application',
        when: 'User performs the action',
        then: 'Expected result is displayed'
      }
    ]
  }

  /**
   * Map requirement to test types
   */
  mapToTestTypes(requirement) {
    const testTypeMap = {
      functional: ['should', 'must', 'can', 'able to', 'feature', 'function'],
      security: ['secure', 'protect', 'authenticate', 'authorize', 'encrypt', 'password', 'token'],
      performance: ['fast', 'quick', 'load time', 'response time', 'performance', 'speed'],
      usability: ['easy', 'user-friendly', 'intuitive', 'accessible', 'simple'],
      negative: ['invalid', 'error', 'fail', 'reject', 'prevent', 'block'],
      boundary: ['maximum', 'minimum', 'limit', 'edge case', 'boundary']
    }

    const lowerReq = requirement.toLowerCase()
    const types = []

    for (const [type, keywords] of Object.entries(testTypeMap)) {
      if (keywords.some(kw => lowerReq.includes(kw))) {
        types.push(type)
      }
    }

    return types.length > 0 ? types : ['functional']
  }

  /**
   * Extract data requirements (for data-driven testing)
   */
  extractDataRequirements(requirement) {
    const dataPatterns = {
      email: /email|e-mail/i,
      phone: /phone|telephone|mobile/i,
      name: /name|username|user name/i,
      password: /password|pass|pwd/i,
      date: /date|birthday|dob/i,
      number: /number|amount|quantity|count/i,
      address: /address|location|street/i,
      url: /url|link|website/i
    }

    const dataFields = []
    for (const [field, pattern] of Object.entries(dataPatterns)) {
      if (pattern.test(requirement)) {
        dataFields.push({
          field,
          validExamples: this._getValidExamples(field),
          invalidExamples: this._getInvalidExamples(field)
        })
      }
    }

    return dataFields
  }

  _getValidExamples(field) {
    const examples = {
      email: ['user@example.com', 'test.user@domain.co.uk'],
      phone: ['+1234567890', '(123) 456-7890'],
      name: ['John Doe', 'Jane Smith'],
      password: ['SecurePass123!', 'MyP@ssw0rd'],
      date: ['2024-01-15', '01/15/2024'],
      number: ['100', '42', '999'],
      address: ['123 Main St, City, State 12345'],
      url: ['https://example.com', 'http://test.org']
    }
    return examples[field] || []
  }

  _getInvalidExamples(field) {
    const examples = {
      email: ['invalid', 'user@', '@domain.com', 'user @domain.com'],
      phone: ['123', 'abc', '+++'],
      name: ['', '123', '@#$%'],
      password: ['123', 'short', ''],
      date: ['invalid', '99/99/9999', 'abc'],
      number: ['abc', '-1', '999999999999999'],
      address: [''],
      url: ['invalid', 'htp://wrong', 'not a url']
    }
    return examples[field] || []
  }

  _getRiskRecommendation(level) {
    const recommendations = {
      critical: 'Requires extensive testing: positive, negative, boundary, security, and penetration tests. Manual review mandatory.',
      high: 'Requires thorough testing: positive, negative, boundary, and security tests. Code review recommended.',
      medium: 'Standard testing: positive and negative tests. Automated tests sufficient.',
      low: 'Basic testing: positive tests and smoke tests.'
    }
    return recommendations[level] || recommendations.low
  }

  _getDefaultAnalysis() {
    return {
      actors: ['user'],
      actions: ['interact with application'],
      validations: ['expected behavior occurs'],
      testTypes: ['functional'],
      priority: 'medium',
      riskLevel: 'medium',
      acceptanceCriteria: ['Application functions as expected'],
      suggestedScenarios: [
        {
          name: 'Basic functionality test',
          type: 'positive',
          steps: ['Navigate to application', 'Perform action', 'Verify result'],
          expectedResult: 'Action completes successfully'
        }
      ],
      securityConcerns: [],
      boundaryConditions: []
    }
  }
}

module.exports = new RequirementAnalyzerService()
