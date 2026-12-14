#!/usr/bin/env bash
# Push NEXTEST AI to GitHub
set -euo pipefail

REMOTE=${1:-""}

if [ -z "$REMOTE" ]; then
  echo "Usage: ./scripts/push-to-github.sh https://github.com/YOUR_ORG/nextest-ai.git"
  exit 1
fi

cd "$(dirname "$0")/.."

git init
git add -A
git commit -m "feat: Initial NEXTEST AI platform

- Frontend: React 18 + Vite + Zustand + Socket.IO
- Backend: Node.js + Express + PostgreSQL + Redis + Bull queues
- AI Engine: Python FastAPI + Anthropic Claude integration
- Codebase Analysis: AST parsing, framework detection, coverage gaps
- Continuation Code: AI-generated test code matching your patterns
- Real-time: WebSocket pipeline progress streaming
- Docker: Full containerized deployment
- CI/CD: GitHub Actions with deploy pipeline"

git branch -M main
git remote add origin "$REMOTE" 2>/dev/null || git remote set-url origin "$REMOTE"
git push -u origin main

echo "✅ Pushed to $REMOTE"
