.PHONY: help up down build logs ps clean reset shell-backend shell-ai

# ─────────────────────────────────────────────────────────────────────────────
BOLD  = \033[1m
GREEN = \033[0;32m
CYAN  = \033[0;36m
NC    = \033[0m
# ─────────────────────────────────────────────────────────────────────────────

help:
	@echo ""
	@echo "$(BOLD)$(CYAN)NEXTEST AI — Docker Commands$(NC)"
	@echo ""
	@echo "  $(GREEN)make setup$(NC)       Copy .env.docker → .env (first time setup)"
	@echo "  $(GREEN)make up$(NC)          Build + start all services (production)"
	@echo "  $(GREEN)make dev$(NC)         Build + start all with hot reload"
	@echo "  $(GREEN)make down$(NC)        Stop all services"
	@echo "  $(GREEN)make restart$(NC)     Restart all services"
	@echo "  $(GREEN)make build$(NC)       Rebuild all images"
	@echo "  $(GREEN)make logs$(NC)        Stream logs from all services"
	@echo "  $(GREEN)make ps$(NC)          Show running containers + health"
	@echo "  $(GREEN)make clean$(NC)       Stop + remove containers and images"
	@echo "  $(GREEN)make reset$(NC)       Full reset including volumes (⚠ deletes data)"
	@echo "  $(GREEN)make shell-backend$(NC)  Open shell in backend container"
	@echo "  $(GREEN)make shell-ai$(NC)    Open shell in AI engine container"
	@echo ""

setup:
	@cp -n .env.docker .env 2>/dev/null && echo "✅ .env created — add your ANTHROPIC_API_KEY" || echo "⚠  .env already exists"

up: setup
	@echo "$(BOLD)🚀 Starting NEXTEST AI...$(NC)"
	docker compose up --build -d
	@echo ""
	@echo "$(GREEN)✅ All services starting!$(NC)"
	@echo "   Frontend  → http://localhost:5173"
	@echo "   Backend   → http://localhost:3001/api/health"
	@echo "   AI Engine → http://localhost:8000/health"
	@echo ""
	@echo "Run $(CYAN)make logs$(NC) to stream output"

dev: setup
	@echo "$(BOLD)🔥 Starting NEXTEST AI in DEV mode (hot reload)...$(NC)"
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build

down:
	docker compose down
	@echo "✅ All services stopped"

restart:
	docker compose restart

build:
	docker compose build --no-cache

logs:
	docker compose logs -f --tail=100

ps:
	docker compose ps

clean:
	docker compose down --rmi local
	@echo "✅ Containers and local images removed"

reset:
	@echo "⚠  This will delete ALL data including the database!"
	@read -p "Are you sure? [y/N] " confirm && [ "$$confirm" = "y" ]
	docker compose down -v --rmi local
	@echo "✅ Full reset complete"

shell-backend:
	docker exec -it nextest_backend sh

shell-ai:
	docker exec -it nextest_ai_engine bash

shell-db:
	docker exec -it nextest_postgres psql -U nextest -d nextest_db

health:
	@echo "Checking services..."
	@curl -sf http://localhost:3001/api/health | python3 -m json.tool 2>/dev/null || echo "❌ Backend not ready"
	@curl -sf http://localhost:8000/health     | python3 -m json.tool 2>/dev/null || echo "❌ AI Engine not ready"
	@curl -sf http://localhost:5173/nginx-health 2>/dev/null && echo "✅ Frontend up" || echo "❌ Frontend not ready"
