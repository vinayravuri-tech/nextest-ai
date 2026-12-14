"""AST-based file analyzer for extracting testable units"""
import re
import ast
from typing import Dict, List, Any, Optional


class ASTAnalyzer:
    async def analyze_file(self, path: str, content: str) -> Dict[str, Any]:
        """Analyze a file and extract testable elements"""
        if not content:
            return self._empty()

        ext = path.split('.')[-1] if '.' in path else ''

        if ext == 'py':
            return self._analyze_python(content)
        elif ext in ('js', 'ts', 'jsx', 'tsx'):
            return self._analyze_javascript(content)
        return self._empty()

    def _analyze_python(self, content: str) -> Dict[str, Any]:
        try:
            tree = ast.parse(content)
            functions = [
                {"name": node.name, "args": [a.arg for a in node.args.args], "is_async": isinstance(node, ast.AsyncFunctionDef)}
                for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            classes = [
                {"name": node.name, "methods": [m.name for m in ast.walk(node) if isinstance(m, ast.FunctionDef)]}
                for node in ast.walk(tree)
                if isinstance(node, ast.ClassDef)
            ]
            return {"language": "python", "functions": functions[:20], "classes": classes[:10]}
        except Exception:
            return self._empty()

    def _analyze_javascript(self, content: str) -> Dict[str, Any]:
        functions = re.findall(r'(?:async\s+)?function\s+(\w+)|const\s+(\w+)\s*=\s*(?:async\s+)?\(', content)
        exports   = re.findall(r'export\s+(?:default\s+)?(?:function|class|const)\s+(\w+)', content)
        imports   = re.findall(r"import\s+(?:\{[^}]+\}|\w+)\s+from\s+['\"]([^'\"]+)['\"]", content)
        hooks     = re.findall(r'use\w+', content)
        routes    = re.findall(r"(?:app|router)\.\w+\(['\"]([^'\"]+)['\"]", content)
        components = re.findall(r'(?:function|const)\s+([A-Z]\w+)', content)

        fns = [f[0] or f[1] for f in functions if f[0] or f[1]]

        return {
            "language": "javascript",
            "functions": fns[:20],
            "exports": exports[:10],
            "imports": imports[:15],
            "hooks": list(set(hooks))[:10],
            "routes": routes[:10],
            "components": components[:10],
        }

    def _empty(self) -> Dict[str, Any]:
        return {"language": "unknown", "functions": [], "exports": [], "imports": []}
