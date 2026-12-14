"""Pydantic models for AI engine requests/responses"""
from pydantic import BaseModel
from typing import Optional, List, Dict, Any


class AnalysisRequest(BaseModel):
    project_id: str
    repo_path: Optional[str] = None
    uploaded_files: Optional[List[str]] = None


class FileInfo(BaseModel):
    path: str
    type: str   # component | page | api | service | hook | util
    coverage: int
    testable: bool
    suggested_tests: List[str] = []
    existing_tests: List[str] = []


class AnalysisResult(BaseModel):
    total_files: int
    frameworks: List[str]
    languages: List[str]
    coverage_pct: int
    missing_coverage: List[str]
    api_endpoints: int
    components: int
    user_flows: List[str]
    files: List[FileInfo] = []
    test_patterns: List[str] = []
    sample_code: str = ""


class TestScenario(BaseModel):
    id: str
    name: str
    type: str  # functional | negative | boundary | ui | api
    priority: str  # high | medium | low
    preconditions: List[str] = []
    steps: List[str]
    expected_result: str
    locators: Dict[str, str] = {}


class GenerationRequest(BaseModel):
    project_id: Optional[str] = None
    exploration_data: Optional[Dict[str, Any]] = None
    user_flows: Optional[List[Dict]] = None
    codebase_context: Optional[Dict[str, Any]] = None
    requirement: Optional[str] = None
    framework: str = "playwright"
    base_url: Optional[str] = None
    scenarios: Optional[List[Dict]] = None
