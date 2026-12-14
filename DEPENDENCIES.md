# New Dependencies for Enhanced AI Features

## Backend Dependencies

Add these to `backend/package.json`:

```json
{
  "dependencies": {
    "pixelmatch": "^5.3.0",
    "pngjs": "^7.0.0"
  }
}
```

## Installation Command

```bash
cd backend
npm install pixelmatch pngjs
```

## What These Libraries Do

### pixelmatch
- Fast pixel-level image comparison
- Used for visual regression testing
- Detects visual differences between screenshots
- Generates diff images highlighting changes

### pngjs
- Pure JavaScript PNG encoder/decoder
- Required by pixelmatch for image processing
- No native dependencies (works everywhere)
- Fast and reliable

## Optional: Vision-Capable LLM Models

For AI-based visual comparison (advanced feature), you can use:

1. **OpenAI GPT-4 Vision**
   - Set `LLM_PROVIDER=openai`
   - Set `LLM_MODEL=gpt-4-vision-preview`
   - Requires OpenAI API key

2. **Anthropic Claude 3**
   - Set `LLM_PROVIDER=anthropic`
   - Set `LLM_MODEL=claude-3-opus-20240229`
   - Requires Anthropic API key

3. **Local Vision Models**
   - Use LLaVA or similar via Ollama
   - Set `LLM_PROVIDER=ollama`
   - Set `LLM_MODEL=llava`

## Environment Variables

Add to `.env`:

```bash
# Visual Regression Settings
VISUAL_BASELINE_DIR=./visual-baselines
VISUAL_DIFF_DIR=./visual-diffs
VISUAL_DIFF_THRESHOLD=0.5

# Self-Healing Settings
SELECTOR_HEALING_ENABLED=true
SELECTOR_CONFIDENCE_THRESHOLD=70
SELECTOR_AUTO_UPDATE=true

# Requirement Analysis Settings
REQUIREMENT_ANALYSIS_ENABLED=true
RISK_ASSESSMENT_ENABLED=true
```

## Verification

After installation, verify:

```bash
node -e "console.log(require('pixelmatch'))"
node -e "console.log(require('pngjs'))"
```

Both should output function definitions without errors.
