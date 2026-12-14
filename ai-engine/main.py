"""
NEXTEST AI Engine — FastAPI service for deep code analysis and AI-powered test generation
"""
import os
import asyncio
from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, HttpUrl
from typing import Optional, List, Dict, Any
from dotenv import load_dotenv

from analyzers.codebase_analyzer import CodebaseAnalyzer
from analyzers.ast_analyzer import ASTAnalyzer
from generators.test_generator import TestGenerator
from generators.continuation_generator import ContinuationGenerator
from models.analysis_models import AnalysisRequest, AnalysisResult, GenerationRequest

# Load .env from ai-engine dir and project root (for HF_* vars)
load_dotenv()
_load_env_from_parent = os.path.join(os.path.dirname(__file__), "..", ".env")
if os.path.isfile(_load_env_from_parent):
    load_dotenv(_load_env_from_parent)

app = FastAPI(
    title="NEXTEST AI Engine",
    description="Deep codebase analysis and AI-powered test generation",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

AI_ENGINE_SECRET = os.getenv("AI_ENGINE_SECRET", "change_this_secret_key")


def verify_secret(x_engine_secret: str = Header(default="")):
    """Verify internal API secret"""
    if x_engine_secret != AI_ENGINE_SECRET and os.getenv("NODE_ENV") != "development":
        raise HTTPException(status_code=403, detail="Invalid engine secret")
    return True


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "engine": "nextest-ai", "version": "1.0.0"}


# ── Model Status & Verification ───────────────────────────────────────────────

@app.get("/model/status")
async def model_status():
    """Return model configuration (no inference). Safe to call often."""
    from models.hf_client import (
        HF_MODE, DEFAULT_LOCAL_MODEL, DEFAULT_API_MODEL,
        HF_TEMPERATURE, HF_MAX_TOKENS,
    )
    return {
        "mode": HF_MODE,
        "model": DEFAULT_LOCAL_MODEL if HF_MODE == "local" else DEFAULT_API_MODEL,
        "temperature": HF_TEMPERATURE,
        "max_tokens": HF_MAX_TOKENS,
        "has_hf_token": bool(os.getenv("HF_TOKEN", "").strip()),
    }


@app.get("/model/verify")
async def model_verify():
    """
    Run a minimal model inference to verify the AI model is working.
    For HF_MODE=api: quick API call. For HF_MODE=local: may trigger model download on first run.
    """
    from models.hf_client import hf_client, HF_MODE, DEFAULT_LOCAL_MODEL, DEFAULT_API_MODEL

    model_name = DEFAULT_LOCAL_MODEL if HF_MODE == "local" else DEFAULT_API_MODEL
    try:
        result = await hf_client.chat(
            system_prompt="You are a helpful assistant. Reply briefly.",
            user_prompt="Say 'OK' in exactly 2 words to confirm you are working.",
            max_tokens=20,
            expect_json=False,
        )
        ok = result and len(result.strip()) > 0
        return {
            "success": ok,
            "model": model_name,
            "mode": HF_MODE,
            "response_preview": (result[:100] + "…") if result and len(result) > 100 else (result or ""),
            "message": "Model is working" if ok else "Model returned empty response",
        }
    except Exception as e:
        return {
            "success": False,
            "model": model_name,
            "mode": HF_MODE,
            "error": str(e),
            "message": "Model verification failed",
        }


# ── Codebase Analysis ─────────────────────────────────────────────────────────

@app.post("/analyze/codebase")
async def analyze_codebase(
    request: AnalysisRequest,
    background_tasks: BackgroundTasks,
    _: bool = Depends(verify_secret),
):
    """
    Deep analysis of a codebase:
    - AST parsing for all supported languages
    - Framework detection
    - Component mapping
    - API endpoint discovery
    - Test coverage estimation
    - Missing coverage identification
    """
    analyzer = CodebaseAnalyzer(request.project_id)
    result   = await analyzer.analyze(request.repo_path or request.uploaded_files or [])
    return {"success": True, "analysis": result.dict()}


@app.post("/analyze/ast")
async def analyze_ast(
    request: dict,
    _: bool = Depends(verify_secret),
):
    """Parse AST of a single file to extract testable units"""
    analyzer = ASTAnalyzer()
    result   = await analyzer.analyze_file(request.get("path"), request.get("content", ""))
    return {"success": True, "ast": result}


# ── Test Generation ───────────────────────────────────────────────────────────

@app.post("/generate/scenarios")
async def generate_scenarios(
    request: GenerationRequest,
    _: bool = Depends(verify_secret),
):
    """
    Generate comprehensive test scenarios using Claude:
    - Happy paths from user flows
    - Negative tests from validation rules
    - Boundary tests from input constraints
    - API contract tests from endpoint discovery
    """
    generator = TestGenerator()
    scenarios = await generator.generate_scenarios(
        exploration_data = request.exploration_data,
        user_flows       = request.user_flows,
        codebase_context = request.codebase_context,
        requirement      = request.requirement,
        framework        = request.framework,
    )
    return {"success": True, "scenarios": scenarios}


@app.post("/generate/scripts")
async def generate_scripts(
    request: GenerationRequest,
    _: bool = Depends(verify_secret),
):
    """
    Generate executable test scripts:
    - Framework-specific code (Playwright/Selenium/Cypress)
    - Page Object Models
    - Configuration files
    - Self-healing selector strategies
    """
    generator = TestGenerator()
    scripts   = await generator.generate_scripts(
        scenarios        = request.scenarios or [],
        framework        = request.framework,
        base_url         = request.base_url or "https://example.com",
        codebase_context = request.codebase_context,
    )
    return {"success": True, "scripts": scripts}


@app.post("/generate/continuation")
async def generate_continuation(
    request: dict,
    _: bool = Depends(verify_secret),
):
    """
    Generate continuation test code:
    - Analyzes existing test patterns
    - Matches naming conventions
    - Uses same page objects and selectors
    - Covers untested branches
    """
    generator = ContinuationGenerator()
    code = await generator.generate(
        project_id     = request.get("project_id"),
        file_path      = request.get("file_path"),
        existing_tests = request.get("existing_tests", ""),
        source_code    = request.get("source_code", ""),
        test_patterns  = request.get("test_patterns", []),
    )
    return {"success": True, "code": code, "file_path": request.get("file_path")}


# ── Self-Healing ──────────────────────────────────────────────────────────────

@app.post("/heal/selectors")
async def heal_selectors(
    request: dict,
    _: bool = Depends(verify_secret),
):
    """
    Re-discover broken selectors using AI:
    - Analyzes current DOM snapshot
    - Matches element by text/role/purpose
    - Suggests updated selectors
    """
    broken_selector = request.get("broken_selector")
    dom_snapshot    = request.get("dom_snapshot", "")
    element_purpose = request.get("element_purpose", "")

    generator = TestGenerator()
    healed = await generator.heal_selector(broken_selector, dom_snapshot, element_purpose)
    return {"success": True, "original": broken_selector, "healed": healed}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)
