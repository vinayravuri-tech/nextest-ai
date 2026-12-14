# Contributing to NEXTEST AI

We welcome contributions! Here's how to get started.

## Development Setup

```bash
git clone https://github.com/YOUR_ORG/nextest-ai.git
cd nextest-ai
./scripts/setup.sh
cp .env.example .env
# Fill in your API keys
npm run dev
```

## Project Structure

```
frontend/src/
  components/    # Reusable UI components
  pages/         # Route-level page components
  store/         # Zustand state management
  hooks/         # Custom React hooks
  utils/         # API client and helpers

backend/src/
  routes/        # Express route definitions
  controllers/   # Route handler logic
  services/      # Business logic layer
  db/            # Database connection & models
  middleware/    # Auth, validation, etc.
  utils/         # Shared utilities

ai-engine/
  analyzers/     # Codebase and AST analysis
  generators/    # Test and script generation
  models/        # Pydantic data models
```

## Making Changes

1. **Fork** the repo and create a feature branch: `git checkout -b feat/my-feature`
2. **Write tests** for new functionality
3. **Follow** existing code style (ESLint + Prettier for JS/TS, Black for Python)
4. **Submit** a Pull Request with a clear description

## Commit Convention

```
feat: add self-healing selector strategy
fix: resolve WebSocket reconnection issue
docs: update API reference
test: add executor service unit tests
refactor: simplify pipeline orchestration
```

## Reporting Bugs

Open an issue with:
- Steps to reproduce
- Expected vs actual behavior
- Browser/OS/Node version
- Relevant logs

## License

MIT — contributions are welcome and will be released under the same license.
