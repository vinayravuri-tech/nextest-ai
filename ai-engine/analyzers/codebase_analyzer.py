"""
Deep codebase analyzer — parses files, detects frameworks,
extracts components and API routes, estimates coverage
"""
import os
import re
import asyncio
import aiofiles
from pathlib import Path
from typing import List, Dict, Any, Optional
from models.analysis_models import AnalysisResult, FileInfo

SUPPORTED_EXTS = {
    '.ts': 'TypeScript', '.tsx': 'TypeScript',
    '.js': 'JavaScript', '.jsx': 'JavaScript',
    '.py': 'Python', '.java': 'Java',
    '.cs': 'C#', '.go': 'Go', '.rb': 'Ruby',
}

IGNORE_DIRS = {'node_modules', '.git', 'dist', 'build', '.next', '__pycache__', 'venv', '.venv'}

FRAMEWORK_SIGNATURES = {
    'React':      [r'from ["\']react["\']', r'import React', r'\.tsx$', r'\.jsx$'],
    'Vue.js':     [r'\.vue$', r'from ["\']vue["\']'],
    'Angular':    [r'@angular/', r'@Component\('],
    'Next.js':    [r'from ["\']next/', r'getServerSideProps', r'getStaticProps'],
    'Express':    [r'require\(["\']express["\']', r'app\.get\(', r'app\.post\('],
    'FastAPI':    [r'from fastapi', r'@app\.get', r'@router\.'],
    'Django':     [r'from django', r'urlpatterns', r'models\.Model'],
    'Playwright': [r'from ["\']@playwright', r'playwright\.chromium', r'test\.describe\('],
    'Cypress':    [r'describe\(', r'cy\.', r'cypress\.json'],
}


class CodebaseAnalyzer:
    def __init__(self, project_id: str):
        self.project_id = project_id

    async def analyze(self, paths: List[str]) -> AnalysisResult:
        """Main analysis entry point"""
        all_files = await self._collect_files(paths)
        code_files = [f for f in all_files if Path(f).suffix in SUPPORTED_EXTS]

        if not code_files:
            return self._empty_result()

        # Parallel file reading
        contents = await self._read_files(code_files[:150])

        frameworks    = self._detect_frameworks(contents)
        languages     = list(set(SUPPORTED_EXTS.get(Path(f).suffix, 'Unknown') for f in code_files))
        test_files    = [f for f in code_files if 'test' in f.lower() or 'spec' in f.lower()]
        component_files = [f for f in code_files if Path(f).suffix in ('.tsx', '.jsx')]
        api_files     = [f for f in code_files if any(kw in f.lower() for kw in ['route', 'api', 'controller', 'endpoint'])]
        coverage_pct  = min(int((len(test_files) / max(len(code_files), 1)) * 300), 100)

        file_infos = []
        for path, content in list(contents.items())[:50]:
            ftype = self._classify_file(path, content)
            tests = self._find_existing_tests(path, code_files)
            suggestions = self._suggest_tests(path, content, ftype)
            cov = len(tests) * 25 if tests else 0
            file_infos.append(FileInfo(
                path=path.replace(paths[0] if paths else '', ''),
                type=ftype,
                coverage=min(cov, 100),
                testable=True,
                suggested_tests=suggestions[:5],
                existing_tests=tests[:3],
            ))

        missing = self._identify_missing_coverage(code_files, test_files)
        patterns = self._extract_test_patterns(test_files, contents)
        sample = '\n\n'.join(list(contents.values())[:3])[:3000]

        return AnalysisResult(
            total_files=len(code_files),
            frameworks=frameworks,
            languages=languages,
            coverage_pct=coverage_pct,
            missing_coverage=missing,
            api_endpoints=len(api_files) * 3,
            components=len(component_files),
            user_flows=self._extract_user_flows(contents),
            files=file_infos,
            test_patterns=patterns,
            sample_code=sample,
        )

    async def _collect_files(self, paths: List[str]) -> List[str]:
        files = []
        for p in paths:
            if os.path.isfile(p):
                files.append(p)
            elif os.path.isdir(p):
                for root, dirs, filenames in os.walk(p):
                    dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
                    for fname in filenames:
                        files.append(os.path.join(root, fname))
        return files

    async def _read_files(self, paths: List[str]) -> Dict[str, str]:
        contents = {}
        for path in paths:
            try:
                async with aiofiles.open(path, 'r', encoding='utf-8', errors='ignore') as f:
                    contents[path] = await f.read()
            except Exception:
                pass
        return contents

    def _detect_frameworks(self, contents: Dict[str, str]) -> List[str]:
        detected = []
        all_content = '\n'.join(list(contents.values())[:30])
        all_paths   = list(contents.keys())
        for fw, patterns in FRAMEWORK_SIGNATURES.items():
            for pat in patterns:
                if re.search(pat, all_content, re.IGNORECASE) or \
                   any(re.search(pat, p, re.IGNORECASE) for p in all_paths):
                    if fw not in detected:
                        detected.append(fw)
                    break
        return detected or ['Unknown']

    def _classify_file(self, path: str, content: str) -> str:
        p = path.lower()
        if 'page' in p or '/pages/' in p:         return 'page'
        if 'component' in p or path.endswith(('.tsx', '.jsx')): return 'component'
        if any(k in p for k in ['route', 'api', 'controller']): return 'api'
        if 'service' in p:                         return 'service'
        if 'hook' in p or '/hooks/' in p:          return 'hook'
        return 'util'

    def _find_existing_tests(self, path: str, all_files: List[str]) -> List[str]:
        base = Path(path).stem
        return [f for f in all_files if base.lower() in Path(f).name.lower()
                and ('test' in f.lower() or 'spec' in f.lower())]

    def _suggest_tests(self, path: str, content: str, ftype: str) -> List[str]:
        suggestions = []
        if ftype == 'page':
            suggestions = ['Page renders correctly', 'Navigation works', 'Form submission', 'Error states']
        elif ftype == 'component':
            suggestions = ['Renders with default props', 'Handles click events', 'Shows loading state', 'Validates inputs']
        elif ftype == 'api':
            suggestions = ['Success response', 'Invalid input (400)', 'Unauthorized (401)', 'Not found (404)']
        elif ftype == 'hook':
            suggestions = ['Initial state correct', 'State updates on action', 'Cleanup on unmount']

        # Add content-based suggestions
        if 'login' in content.lower() or 'signin' in content.lower():
            suggestions.insert(0, 'Valid credentials accepted')
            suggestions.insert(1, 'Invalid credentials rejected')
        if 'password' in content.lower():
            suggestions.append('Password validation rules')
        if 'email' in content.lower():
            suggestions.append('Email format validation')
        return suggestions

    def _identify_missing_coverage(self, all_files: List[str], test_files: List[str]) -> List[str]:
        missing = []
        test_content = ' '.join(test_files).lower()
        checks = {
            'Error handling': ['error', 'fail', 'catch'],
            'Authentication': ['auth', 'login', 'token'],
            'Mobile layout':  ['mobile', 'responsive', 'viewport'],
            'API endpoints':  ['api', 'endpoint', 'request'],
            'Form validation':['valid', 'form', 'input'],
        }
        for label, keywords in checks.items():
            if not any(kw in test_content for kw in keywords):
                missing.append(label)
        return missing[:5]

    def _extract_test_patterns(self, test_files: List[str], contents: Dict[str, str]) -> List[str]:
        patterns = []
        for tf in test_files[:5]:
            if tf in contents:
                patterns.append(f"Pattern from {Path(tf).name}: {contents[tf][:300]}")
        return patterns

    def _extract_user_flows(self, contents: Dict[str, str]) -> List[str]:
        flows = set()
        all_content = '\n'.join(list(contents.values())[:20]).lower()
        if 'login' in all_content or 'signin' in all_content: flows.add('Login/Authentication')
        if 'register' in all_content or 'signup' in all_content: flows.add('Registration')
        if 'checkout' in all_content or 'cart' in all_content: flows.add('Cart & Checkout')
        if 'search' in all_content: flows.add('Search')
        if 'dashboard' in all_content: flows.add('Dashboard')
        if 'profile' in all_content: flows.add('User Profile')
        if 'admin' in all_content: flows.add('Admin Panel')
        return list(flows) or ['Navigation', 'Forms', 'Data Display']

    def _empty_result(self) -> AnalysisResult:
        return AnalysisResult(
            total_files=0, frameworks=['Unknown'], languages=[],
            coverage_pct=0, missing_coverage=[], api_endpoints=0,
            components=0, user_flows=[], files=[], test_patterns=[], sample_code='',
        )
