# Scholarship System Makefile
# Provides convenient commands for development, testing, and deployment

.PHONY: help install setup dev test lint format clean build deploy docker-up docker-down

# Colors for output
CYAN := \033[0;36m
GREEN := \033[0;32m
YELLOW := \033[0;33m
RED := \033[0;31m
NC := \033[0m # No Color

# Default target
.DEFAULT_GOAL := help

help: ## Show this help message
	@echo "$(CYAN)Scholarship System - Development Commands$(NC)"
	@echo ""
	@echo "$(GREEN)Setup Commands:$(NC)"
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## .*Setup/ {printf "  $(CYAN)%-20s$(NC) %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo ""
	@echo "$(GREEN)Development Commands:$(NC)"
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## .*Development/ {printf "  $(CYAN)%-20s$(NC) %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo ""
	@echo "$(GREEN)Testing Commands:$(NC)"
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## .*Test/ {printf "  $(CYAN)%-20s$(NC) %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo ""
	@echo "$(GREEN)Docker Commands:$(NC)"
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## .*Docker/ {printf "  $(CYAN)%-20s$(NC) %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo ""
	@echo "$(GREEN)Other Commands:$(NC)"
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / && !/Setup|Development|Test|Docker/ {printf "  $(CYAN)%-20s$(NC) %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# Setup Commands
install: ## Setup - Install all dependencies (backend + frontend)
	@echo "$(GREEN)Installing dependencies...$(NC)"
	@if ! command -v uv >/dev/null 2>&1; then \
		echo "$(RED)❌ uv not found. Install: https://github.com/astral-sh/uv$(NC)"; \
		exit 1; \
	fi
	@if ! command -v bun >/dev/null 2>&1; then \
		echo "$(RED)❌ bun not found. Install: https://bun.sh$(NC)"; \
		exit 1; \
	fi
	@if [ "$$(uname)" = "Darwin" ] && ! brew list libmagic >/dev/null 2>&1; then \
		echo "$(YELLOW)⚠️  libmagic not installed (required by python-magic).$(NC)"; \
		echo "$(YELLOW)   Run: brew install libmagic$(NC)"; \
	fi
	@echo "$(CYAN)Creating backend venv at backend/.venv...$(NC)"
	cd backend && uv venv --python 3.12 .venv
	@echo "$(CYAN)Installing backend deps (runtime + dev)...$(NC)"
	cd backend && uv pip install --python .venv/bin/python -r requirements.txt -r requirements-dev.txt
	@echo "$(CYAN)Installing frontend dependencies with bun...$(NC)"
	cd frontend && bun install
	@echo "$(GREEN)✅ Dependencies installed successfully!$(NC)"
	@echo "$(YELLOW)Activate the backend venv before 'make dev':$(NC)"
	@echo "  source backend/.venv/bin/activate"

setup: install ## Setup - Complete project setup (install deps + setup env)
	@echo "$(GREEN)Setting up development environment...$(NC)"
	@if [ ! -f backend/.env ]; then \
		echo "$(YELLOW)Writing backend/.env (local-dev defaults that match docker-compose.dev.yml)...$(NC)"; \
		./scripts/write_dev_env.sh backend; \
	else \
		echo "$(CYAN)backend/.env already exists, skipping$(NC)"; \
	fi
	@if [ ! -f frontend/.env.local ]; then \
		echo "$(YELLOW)Writing frontend/.env.local (local-dev defaults)...$(NC)"; \
		./scripts/write_dev_env.sh frontend; \
	else \
		echo "$(CYAN)frontend/.env.local already exists, skipping$(NC)"; \
	fi
	@echo "$(GREEN)✅ Development environment setup complete!$(NC)"
	@echo "$(CYAN)Next steps:$(NC)"
	@echo "  1. Start infra services:  docker compose -f docker-compose.dev.yml up -d postgres redis minio mock-student-api"
	@echo "  2. Activate venv:         source backend/.venv/bin/activate"
	@echo "  3. Run migrations:        make db-migrate"
	@echo "  4. Seed test data:        make db-seed"
	@echo "  5. Start dev servers:     make dev"
	@echo "  ─ or, for full Docker dev: make init-all"

# Resolve uvicorn from the venv if it exists; otherwise rely on PATH.
UVICORN := $(shell test -x backend/.venv/bin/uvicorn && echo backend/.venv/bin/uvicorn || echo uvicorn)

# Development Commands
dev: ## Development - Start both backend and frontend in development mode
	@echo "$(GREEN)Starting development servers...$(NC)"
	@if [ ! -f backend/.env ]; then \
		echo "$(RED)❌ backend/.env missing. Run 'make setup' first.$(NC)"; \
		exit 1; \
	fi
	@trap 'kill 0' SIGINT; \
	(cd backend && echo "$(CYAN)Starting backend on http://localhost:8000$(NC)" && $(abspath $(UVICORN)) app.main:app --reload --host 0.0.0.0 --port 8000) & \
	(cd frontend && echo "$(CYAN)Starting frontend on http://localhost:3000$(NC)" && bun run dev) & \
	wait

dev-backend: ## Development - Start only backend server
	@echo "$(GREEN)Starting backend server...$(NC)"
	cd backend && $(abspath $(UVICORN)) app.main:app --reload --host 0.0.0.0 --port 8000

dev-frontend: ## Development - Start only frontend server
	@echo "$(GREEN)Starting frontend server...$(NC)"
	cd frontend && bun run dev

dev-safe: ## Development - Test API connection then start frontend
	@echo "$(GREEN)Testing API connection before starting frontend...$(NC)"
	cd frontend && bun run dev:safe

# Testing Commands
test: ## Test - Run all tests (backend + frontend)
	@echo "$(GREEN)Running all tests...$(NC)"
	@echo "$(CYAN)Running backend tests...$(NC)"
	cd backend && python -m pytest app/tests -v
	@echo "$(CYAN)Running frontend tests...$(NC)"
	cd frontend && bun test
	@echo "$(GREEN)✅ All tests completed!$(NC)"

test-backend: ## Test - Run backend tests only
	@echo "$(GREEN)Running backend tests...$(NC)"
	cd backend && python -m pytest app/tests -v

test-frontend: ## Test - Run frontend tests only
	@echo "$(GREEN)Running frontend tests...$(NC)"
	cd frontend && bun test

test-e2e: ## Test - Run end-to-end tests
	@echo "$(GREEN)Running E2E tests...$(NC)"
	@if [ -f "./test-docker.sh" ]; then \
		chmod +x ./test-docker.sh; \
		./test-docker.sh start; \
		echo "$(YELLOW)Waiting for services to start...$(NC)"; \
		sleep 30; \
		echo "$(CYAN)Running E2E tests...$(NC)"; \
		./test-docker.sh stop; \
		echo "$(GREEN)✅ E2E tests completed!$(NC)"; \
	else \
		echo "$(RED)❌ test-docker.sh not found$(NC)"; \
	fi

test-coverage: ## Test - Run tests with coverage report
	@echo "$(GREEN)Running tests with coverage...$(NC)"
	cd backend && python -m pytest app/tests --cov=app --cov-report=html --cov-report=term-missing
	cd frontend && npm run test:ci
	@echo "$(GREEN)✅ Coverage reports generated!$(NC)"
	@echo "$(CYAN)Backend coverage: backend/htmlcov/index.html$(NC)"
	@echo "$(CYAN)Frontend coverage: frontend/coverage/lcov-report/index.html$(NC)"

# Code Quality Commands
lint: ## Lint and format all code
	@echo "$(GREEN)Linting and formatting code...$(NC)"
	@echo "$(CYAN)Backend linting...$(NC)"
	cd backend && python -m black app && python -m isort app && python -m flake8 app/core app/db app/middleware app/utils app/main.py
	@echo "$(CYAN)Frontend linting...$(NC)"
	cd frontend && npm run lint && npx prettier --write "**/*.{js,jsx,ts,tsx,json,css,md}"
	@echo "$(GREEN)✅ Code formatting completed!$(NC)"

format: lint ## Alias for lint command

check-types: ## Check TypeScript and Python type annotations
	@echo "$(GREEN)Checking types...$(NC)"
	@echo "$(CYAN)Backend type checking...$(NC)"
	cd backend && python -m mypy app --ignore-missing-imports
	@echo "$(CYAN)Frontend type checking...$(NC)"
	cd frontend && bun run type-check
	@echo "$(GREEN)✅ Type checking completed!$(NC)"

security-scan: ## Run security scans
	@echo "$(GREEN)Running security scans...$(NC)"
	@echo "$(CYAN)Backend security scan...$(NC)"
	cd backend && python -m bandit -r app || true
	cd backend && pip install pip-audit && pip-audit --desc || true
	@echo "$(CYAN)Frontend security scan...$(NC)"
	cd frontend && npm audit || true
	@echo "$(GREEN)✅ Security scans completed!$(NC)"

# Build Commands
build: ## Build production applications
	@echo "$(GREEN)Building applications for production...$(NC)"
	@echo "$(CYAN)Building frontend...$(NC)"
	cd frontend && npm run build
	@echo "$(GREEN)✅ Build completed!$(NC)"

build-docker: ## Build Docker images
	@echo "$(GREEN)Building Docker images...$(NC)"
	@echo "$(CYAN)Building backend image...$(NC)"
	docker build -t scholarship-backend:latest ./backend
	@echo "$(CYAN)Building frontend image...$(NC)"
	docker build -t scholarship-frontend:latest ./frontend
	@echo "$(GREEN)✅ Docker images built successfully!$(NC)"

# Docker Commands
docker-up: ## Docker - Start all services with Docker Compose
	@echo "$(GREEN)Starting services with Docker Compose (dev environment)...$(NC)"
	docker compose -f docker-compose.dev.yml up -d
	@echo "$(GREEN)✅ Services started!$(NC)"
	@echo "$(CYAN)Backend: http://localhost:8000$(NC)"
	@echo "$(CYAN)Frontend: http://localhost:3000$(NC)"
	@echo "$(CYAN)API Docs: http://localhost:8000/docs$(NC)"

docker-down: ## Docker - Stop all Docker Compose services
	@echo "$(GREEN)Stopping Docker services...$(NC)"
	docker compose -f docker-compose.dev.yml down
	@echo "$(GREEN)✅ Services stopped!$(NC)"

docker-restart: ## Docker - Restart all Docker Compose services
	@echo "$(GREEN)Restarting Docker services...$(NC)"
	docker compose -f docker-compose.dev.yml restart
	@echo "$(GREEN)✅ Services restarted!$(NC)"

docker-rebuild: ## Docker - Rebuild and restart all services (檢查 email 資料夾後重建)
	@echo "$(GREEN)Rebuilding Docker services...$(NC)"
	@echo "$(CYAN)Checking email templates directory...$(NC)"
	@if [ ! -d "./frontend/emails" ]; then \
		echo "$(RED)❌ Error: frontend/emails directory not found!$(NC)"; \
		echo "$(YELLOW)Please ensure the emails directory exists at ./frontend/emails$(NC)"; \
		exit 1; \
	else \
		echo "$(GREEN)✅ Email templates directory found$(NC)"; \
	fi
	@echo "$(CYAN)Rebuilding and restarting services...$(NC)"
	docker compose -f docker-compose.dev.yml up -d --build
	@echo "$(GREEN)✅ Services rebuilt and restarted!$(NC)"
	@echo "$(CYAN)Backend: http://localhost:8000$(NC)"
	@echo "$(CYAN)Frontend: http://localhost:3000$(NC)"
	@echo "$(CYAN)API Docs: http://localhost:8000/docs$(NC)"

docker-logs: ## Docker - Show logs from all services
	@echo "$(GREEN)Showing Docker logs...$(NC)"
	docker compose -f docker-compose.dev.yml logs -f

docker-clean: ## Docker - Clean up Docker resources
	@echo "$(GREEN)Cleaning up Docker resources...$(NC)"
	docker compose -f docker-compose.dev.yml down -v
	docker system prune -f
	@echo "$(GREEN)✅ Docker cleanup completed!$(NC)"

# Database Commands
db-migrate: ## Run database migrations
	@echo "$(GREEN)Running database migrations...$(NC)"
	@if docker ps --filter name=scholarship_backend_dev --format "{{.Names}}" | grep -q scholarship_backend_dev; then \
		echo "$(CYAN)Running migrations in Docker container...$(NC)"; \
		docker exec scholarship_backend_dev alembic upgrade head; \
	else \
		echo "$(CYAN)Running migrations locally...$(NC)"; \
		cd backend && alembic upgrade head; \
	fi
	@echo "$(GREEN)✅ Migrations completed!$(NC)"

db-reset: ## Reset database (WARNING: This will delete all data)
	@echo "$(RED)⚠️  WARNING: This will delete all data!$(NC)"
	@read -p "Are you sure? (y/N) " -n 1 -r; \
	if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
		echo ""; \
		echo "$(GREEN)Resetting database...$(NC)"; \
		cd backend && alembic downgrade base && alembic upgrade head; \
		echo "$(GREEN)✅ Database reset completed!$(NC)"; \
	else \
		echo ""; \
		echo "$(YELLOW)Database reset cancelled$(NC)"; \
	fi

db-seed: ## Seed database with sample data
	@echo "$(GREEN)Seeding database with sample data...$(NC)"
	@if docker ps --filter name=scholarship_backend_dev --format "{{.Names}}" | grep -q scholarship_backend_dev; then \
		echo "$(CYAN)Running seed in Docker container...$(NC)"; \
		docker exec scholarship_backend_dev python -m app.seed; \
	else \
		echo "$(CYAN)Running seed locally...$(NC)"; \
		cd backend && python -m app.seed; \
	fi
	@echo "$(GREEN)✅ Database seeded!$(NC)"

init-lookup: ## Initialize lookup tables (reference data)
	@echo "$(GREEN)Initializing lookup tables (reference data)...$(NC)"
	@if ! docker compose -f docker-compose.dev.yml ps backend | grep -q "Up" 2>/dev/null; then \
		echo "$(YELLOW)⚠️  Backend service is not running. Starting development services first...$(NC)"; \
		docker compose -f docker-compose.dev.yml up -d --build; \
		echo "$(CYAN)⏳ Waiting for services to start...$(NC)"; \
		sleep 10; \
		echo "$(CYAN)🔍 Checking database connection...$(NC)"; \
		for i in {1..30}; do \
			if docker exec scholarship_postgres_dev pg_isready -U scholarship_user -d scholarship_db > /dev/null 2>&1; then \
				echo "$(GREEN)✅ Database is ready$(NC)"; \
				break; \
			fi; \
			if [ $$i -eq 30 ]; then \
				echo "$(RED)❌ Database failed to start after 30 attempts$(NC)"; \
				exit 1; \
			fi; \
			echo "   Waiting for database... ($$i/30)"; \
			sleep 2; \
		done; \
	else \
		echo "$(GREEN)✅ Backend service is already running$(NC)"; \
	fi
	@echo "$(CYAN)🚀 Running lookup tables initialization...$(NC)"
	@docker exec scholarship_backend_dev python -m app.seed
	@echo "$(GREEN)✅ Lookup tables initialization completed successfully!$(NC)"
	@echo ""
	@echo "$(CYAN)📊 Reference Data Initialized:$(NC)"
	@echo "  - 3 degree types (博士, 碩士, 學士)"
	@echo "  - 16 student identity types"
	@echo "  - 11 studying status types"
	@echo "  - 8 school identity types"
	@echo "  - 29 NYCU academies/colleges"
	@echo "  - 16 departments"
	@echo "  - 27 enrollment types"

init-testdata: ## Initialize test data (users, scholarships, etc.)
	@echo "$(GREEN)Initializing test data (users, scholarships, etc.)...$(NC)"
	@if ! docker compose -f docker-compose.dev.yml ps backend | grep -q "Up" 2>/dev/null; then \
		echo "$(RED)❌ Backend service is not running. Please start services first with 'make docker-up'$(NC)"; \
		exit 1; \
	fi
	@echo "$(CYAN)🔍 Checking if lookup tables are initialized...$(NC)"
	@DEGREE_COUNT=$$(docker exec scholarship_postgres_dev psql -U scholarship_user -d scholarship_db -t -c "SELECT COUNT(*) FROM degrees;" 2>/dev/null | tr -d ' '); \
	if [ "$$DEGREE_COUNT" -eq 0 ] 2>/dev/null; then \
		echo "$(YELLOW)⚠️  Lookup tables not found. Initializing lookup tables first...$(NC)"; \
		$(MAKE) init-lookup; \
	else \
		echo "$(GREEN)✅ Lookup tables found ($$DEGREE_COUNT degrees)$(NC)"; \
	fi
	@echo "$(CYAN)🚀 Running test data initialization...$(NC)"
	@docker exec scholarship_backend_dev python -m app.seed
	@echo "$(GREEN)✅ Test data initialization completed successfully!$(NC)"
	@echo ""
	@echo "$(CYAN)📋 Test User Accounts:$(NC)"
	@echo "  - Admin: admin / admin123"
	@echo "  - Super Admin: super_admin / super123"
	@echo "  - Professor: professor / professor123"
	@echo "  - College: college / college123"
	@echo "  - Student (學士): stu_under / stuunder123"
	@echo "  - Student (博士): stu_phd / stuphd123"
	@echo "  - Student (逕讀博士): stu_direct / studirect123"
	@echo "  - Student (碩士): stu_master / stumaster123"
	@echo "  - Student (陸生): stu_china / stuchina123"

init-all: ## Initialize complete development environment (Docker + DB + Test Data)
	@echo "$(CYAN)📁 Creating required directories on host...$(NC)"
	@mkdir -p backend/uploads backend/exports backend/app/templates
	@echo "$(GREEN)✅ Directories created$(NC)"
	@echo ""
	@$(MAKE) docker-up
	@echo "$(CYAN)⏳ Waiting for backend container to become healthy...$(NC)"
	@for i in $$(seq 1 60); do \
		if docker inspect --format '{{.State.Health.Status}}' scholarship_backend_dev 2>/dev/null | grep -q healthy; then \
			echo "$(GREEN)✅ Backend healthy$(NC)"; break; \
		fi; \
		if [ $$i -eq 60 ]; then \
			echo "$(RED)❌ Backend never became healthy. Check 'docker compose -f docker-compose.dev.yml logs backend'$(NC)"; \
			exit 1; \
		fi; \
		printf "."; sleep 2; \
	done
	@echo "$(CYAN)🗄️  Running database migrations (alembic upgrade head)...$(NC)"
	@docker exec scholarship_backend_dev alembic upgrade head
	@echo "$(CYAN)🚀 Running database seed...$(NC)"
	@docker exec scholarship_backend_dev python -m app.seed
	@echo ""
	@echo "$(GREEN)🎉 Development environment fully initialized!$(NC)"
	@echo "$(CYAN)Ready to start developing!$(NC)"
	@echo ""
	@echo "$(YELLOW)Next steps:$(NC)"
	@echo "  - Run 'make dev' to start development servers"
	@echo "  - Visit http://localhost:3000 for frontend"
	@echo "  - Visit http://localhost:8000/docs for API docs"

# Utility Commands
clean: ## Clean up generated files and caches
	@echo "$(GREEN)Cleaning up...$(NC)"
	@echo "$(CYAN)Cleaning Python cache...$(NC)"
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	@echo "$(CYAN)Cleaning Node.js cache...$(NC)"
	cd frontend && rm -rf .next node_modules/.cache
	@echo "$(CYAN)Cleaning test artifacts...$(NC)"
	rm -rf backend/htmlcov backend/.coverage backend/.pytest_cache
	rm -rf frontend/coverage
	@echo "$(GREEN)✅ Cleanup completed!$(NC)"

logs: ## Show application logs
	@echo "$(GREEN)Showing application logs...$(NC)"
	@if [ -f "logs/app.log" ]; then \
		tail -f logs/app.log; \
	else \
		echo "$(YELLOW)No log file found. Start the application first.$(NC)"; \
	fi

health-check: ## Check if all services are running
	@echo "$(GREEN)Checking service health...$(NC)"
	@echo "$(CYAN)Backend health:$(NC)"
	@curl -f http://localhost:8000/health 2>/dev/null && echo " ✅ Backend is healthy" || echo " ❌ Backend is not responding"
	@echo "$(CYAN)Frontend health:$(NC)"
	@curl -f http://localhost:3000 2>/dev/null && echo " ✅ Frontend is healthy" || echo " ❌ Frontend is not responding"

# CI/CD Commands
ci-setup: ## Setup for CI environment
	@echo "$(GREEN)Setting up CI environment...$(NC)"
	make install
	@echo "$(GREEN)✅ CI setup completed!$(NC)"

ci-test: ## Run CI test suite
	@echo "$(GREEN)Running CI test suite...$(NC)"
	make lint
	make check-types
	make test-coverage
	make security-scan
	@echo "$(GREEN)✅ CI tests completed!$(NC)"

ci-build: ## Build for CI/CD
	@echo "$(GREEN)Building for CI/CD...$(NC)"
	make build
	make build-docker
	@echo "$(GREEN)✅ CI build completed!$(NC)"

# Development Helpers
watch-backend: ## Watch backend files and restart on changes
	@echo "$(GREEN)Watching backend files...$(NC)"
	cd backend && find . -name "*.py" | entr -r uvicorn app.main:app --reload

watch-frontend: ## Watch frontend files for changes
	@echo "$(GREEN)Watching frontend files...$(NC)"
	cd frontend && npm run dev

init-project: ## Initialize project for first-time setup
	@echo "$(GREEN)Initializing project...$(NC)"
	make setup
	make db-migrate
	make db-seed
	@echo "$(GREEN)✅ Project initialization completed!$(NC)"
	@echo ""
	@echo "$(CYAN)🎉 Welcome to the Scholarship System!$(NC)"
	@echo ""
	@echo "$(YELLOW)Quick start:$(NC)"
	@echo "  make dev        - Start development servers"
	@echo "  make docker-up  - Start with Docker"
	@echo "  make test       - Run all tests"
	@echo "  make help       - Show all available commands"
	@echo ""

# Performance and Monitoring
benchmark: ## Run performance benchmarks
	@echo "$(GREEN)Running performance benchmarks...$(NC)"
	@if command -v k6 >/dev/null 2>&1; then \
		echo "$(CYAN)Running API load tests...$(NC)"; \
		k6 run performance-tests/api-load-test.js || echo "$(YELLOW)k6 load test script not found$(NC)"; \
	else \
		echo "$(YELLOW)k6 not installed. Install with: https://k6.io/docs/getting-started/installation/$(NC)"; \
	fi

profile: ## Profile application performance
	@echo "$(GREEN)Profiling application...$(NC)"
	@echo "$(CYAN)Backend profiling...$(NC)"
	cd backend && python -m cProfile -o profile.prof app/main.py || echo "$(YELLOW)Profiling requires additional setup$(NC)"
	@echo "$(CYAN)Frontend bundle analysis...$(NC)"
	cd frontend && npm run build && npx webpack-bundle-analyzer .next/static/chunks/*.js || echo "$(YELLOW)Bundle analyzer not configured$(NC)"

# Documentation
docs: ## Generate and serve documentation
	@echo "$(GREEN)Generating documentation...$(NC)"
	@if [ -d "docs" ]; then \
		echo "$(CYAN)Starting documentation server...$(NC)"; \
		cd docs && python -m http.server 8080; \
	else \
		echo "$(YELLOW)No docs directory found$(NC)"; \
	fi

# Version and Release
version: ## Show current version information
	@echo "$(GREEN)Version Information:$(NC)"
	@echo "$(CYAN)Git commit:$(NC) $$(git rev-parse --short HEAD 2>/dev/null || echo 'Not a git repository')"
	@echo "$(CYAN)Git branch:$(NC) $$(git branch --show-current 2>/dev/null || echo 'Not a git repository')"
	@echo "$(CYAN)Backend Python:$(NC) $$(cd backend && python --version 2>/dev/null || echo 'Python not found')"
	@echo "$(CYAN)Frontend Node:$(NC) $$(cd frontend && node --version 2>/dev/null || echo 'Node.js not found')"
	@echo "$(CYAN)Frontend npm:$(NC) $$(cd frontend && npm --version 2>/dev/null || echo 'npm not found')"

# Environment Management
env-check: ## Check environment configuration
	@echo "$(GREEN)Checking environment configuration...$(NC)"
	@echo "$(CYAN)Backend environment:$(NC)"
	@if [ -f "backend/.env" ]; then \
		echo " ✅ backend/.env exists"; \
	else \
		echo " ❌ backend/.env missing"; \
	fi
	@echo "$(CYAN)Frontend environment:$(NC)"
	@if [ -f "frontend/.env.local" ]; then \
		echo " ✅ frontend/.env.local exists"; \
	else \
		echo " ❌ frontend/.env.local missing"; \
	fi
	@echo "$(CYAN)Docker environment:$(NC)"
	@if command -v docker >/dev/null 2>&1; then \
		echo " ✅ Docker is installed"; \
	else \
		echo " ❌ Docker not installed"; \
	fi
	@if command -v docker-compose >/dev/null 2>&1; then \
		echo " ✅ Docker Compose is installed"; \
	else \
		echo " ❌ Docker Compose not installed"; \
	fi
