# AI Studio — удобный запуск. `make help` — список целей.
SHELL := /bin/bash
VENV := .venv/bin
RUN := .run

.PHONY: help setup start stop status demo test docker-build docker-up docker-down

help:
	@echo "make setup        — venv + python-зависимости + npm install дашборда"
	@echo "make start        — studiod :8500 + дашборд :3000 (фон, pid в .run/)"
	@echo "make stop         — остановить studiod и дашборд"
	@echo "make status       — что запущено"
	@echo "make demo         — минимальный проект под ключ (stub, бесплатно): create -> run -> отчёт"
	@echo "make test         — смоук всего стека (stub)"
	@echo "make docker-build — собрать образы (control plane + дашборд)"
	@echo "make docker-up    — весь стек в docker (LLM: API-токен из ANTHROPIC_API_KEY или stub)"
	@echo "make docker-down"

setup:
	test -d .venv || python3.12 -m venv .venv
	$(VENV)/pip -q install -r requirements.txt fastapi "uvicorn[standard]" redis
	cd viewer-next && npm install --no-audit --no-fund

start:
	@mkdir -p $(RUN)
	@if ! curl -s -o /dev/null http://127.0.0.1:8500/projects; then \
	  nohup $(VENV)/uvicorn studiod:app --port 8500 > $(RUN)/studiod.log 2>&1 & echo $$! > $(RUN)/studiod.pid; \
	  echo "▶ studiod  :8500 (лог $(RUN)/studiod.log)"; else echo "· studiod уже запущен"; fi
	@if ! curl -s -o /dev/null http://127.0.0.1:3000; then \
	  cd viewer-next && nohup npm run dev > ../$(RUN)/dashboard.log 2>&1 & echo $$! > $(RUN)/dashboard.pid; \
	  echo "▶ дашборд  :3000 (лог $(RUN)/dashboard.log)"; else echo "· дашборд уже запущен"; fi
	@sleep 4
	@echo ""
	@echo "🏭 открывай: http://127.0.0.1:3000  (создание проектов, гейты, отчёты)"
	@echo "   REST:     http://127.0.0.1:8500/projects"

stop:
	-pkill -f "uvicorn studiod:app" 2>/dev/null || true
	-pkill -f "next dev" 2>/dev/null || true
	@rm -f $(RUN)/*.pid
	@echo "⏹ остановлено (воркеры проектов не трогаем — studio stop <name>)"

status:
	@curl -s -o /dev/null -w "studiod: %{http_code}\n" http://127.0.0.1:8500/projects || true
	@curl -s -o /dev/null -w "дашборд: %{http_code}\n" http://127.0.0.1:3000 || true
	@$(VENV)/python studio.py list 2>/dev/null || true

demo: start
	@bash scripts/demo.sh

test: demo

docker-build:
	docker compose build

docker-up:
	docker compose up -d
	@echo "🏭 http://127.0.0.1:3000 | REST http://127.0.0.1:8500"

docker-down:
	docker compose down
