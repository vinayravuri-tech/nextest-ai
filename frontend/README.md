# Frontend

React 18 + TypeScript + Vite + Tailwind dashboard for NEXTEST AI. State lives in Zustand
stores; live run updates arrive over Socket.IO; charts use Recharts.

**Model:** none. The frontend never calls an LLM; every AI request goes through the
[backend](../backend). Which model answers is decided there. See
[docs/MODELS.md](../docs/MODELS.md).

## Pages

`Dashboard`, `NewProject`, `ProjectDetail`, `CodebaseAnalysis`, `TestSuite`, `Explore`,
`Heal`, `RequirementsAnalysis`, `VisualRegression`, `Reports`, `Settings`, `Login`.

## Run

```bash
npm install
npm run dev        # http://localhost:5173, proxies the API to :3001
npm run build      # production build in dist/
```
