#!/usr/bin/env bash
set -euo pipefail

BOLD='\033[1m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${BOLD}${CYAN}"
echo "  ███╗   ██╗███████╗██╗  ██╗████████╗███████╗███████╗████████╗"
echo "  ████╗  ██║██╔════╝╚██╗██╔╝╚══██╔══╝██╔════╝██╔════╝╚══██╔══╝"
echo "  ██╔██╗ ██║█████╗   ╚███╔╝    ██║   █████╗  ███████╗   ██║   "
echo "  ██║╚██╗██║██╔══╝   ██╔██╗    ██║   ██╔══╝  ╚════██║   ██║   "
echo "  ██║ ╚████║███████╗██╔╝ ██╗   ██║   ███████╗███████║   ██║   "
echo "  ╚═╝  ╚═══╝╚══════╝╚═╝  ╚═╝   ╚═╝   ╚══════╝╚══════╝   ╚═╝   "
echo -e "           AI-Powered Autonomous E2E Testing Platform${NC}"
echo ""

# Check prerequisites
echo -e "${BOLD}Checking prerequisites...${NC}"
check_cmd() {
  if ! command -v $1 &>/dev/null; then
    echo -e "${RED}✗ $1 not found. Please install it first.${NC}"
    exit 1
  fi
  echo -e "${GREEN}✓ $1 $(${1} --version 2>&1 | head -1)${NC}"
}
check_cmd node
check_cmd npm
check_cmd python3

# Setup .env
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo -e "${YELLOW}⚠  .env created from .env.example — please edit it with your API keys${NC}"
fi

# Install Node dependencies
echo -e "\n${BOLD}Installing Node.js dependencies...${NC}"
cd frontend && npm install && cd ..
cd backend  && npm install && cd ..

# Install Python dependencies
echo -e "\n${BOLD}Installing Python dependencies...${NC}"
cd ai-engine && pip3 install -r requirements.txt --quiet && cd ..

# Install Playwright browsers
echo -e "\n${BOLD}Installing Playwright browsers...${NC}"
cd backend && npx playwright install chromium --with-deps 2>/dev/null || true && cd ..

# Create directories
mkdir -p backend/logs backend/uploads

# Run DB migrations (if postgres running)
if command -v psql &>/dev/null; then
  echo -e "\n${BOLD}Running database migrations...${NC}"
  cd backend && node -e "require('./src/db/connection').initDb().then(() => process.exit(0)).catch(() => process.exit(0))" 2>/dev/null || true && cd ..
fi

echo -e "\n${GREEN}${BOLD}✅ NEXTEST AI setup complete!${NC}"
echo ""
echo -e "Start the platform:"
echo -e "  ${CYAN}npm run dev${NC}          — Start frontend + backend"
echo -e "  ${CYAN}cd ai-engine && python main.py${NC}  — Start AI engine"
echo ""
echo -e "Or with Docker:"
echo -e "  ${CYAN}docker-compose up -d${NC}"
echo ""
echo -e "Then open: ${BOLD}http://localhost:5173${NC}"
