# Running behind a corporate proxy

Symptoms and fixes when the stack runs on a company network.

## `self-signed certificate in certificate chain`
The proxy re-signs HTTPS traffic with a company CA. Export your company **root CA** (public certificate) as PEM into `certs/corp-ca.pem` (and a bundle for Python in `certs/ca-bundle.pem`), then start with the override:

```bash
docker compose -f docker-compose.yml -f docker-compose.corp-ca.yml up -d
```

Verification stays **on**; do not disable TLS checks. `certs/` is git-ignored.

## An HTML "login" page or 503 instead of JSON
The proxy is blocking that host by policy (Hugging Face and OpenRouter are common). Certificates will not fix this. Ask IT to allow the host, or use another provider:

- `LLM_PROVIDER=ollama` with a local model, or
- `LLM_FALLBACKS=anthropic` with `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` pointing at your approved gateway.

## Integrations
Connections to an internal TFS or Git server need the backend container to reach it. The Import cases page reports proxy pages, bad tokens (Azure DevOps answers `203` + HTML) and TLS problems as plain messages.
