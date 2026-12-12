# Makefile — một cửa cho test / chạy đường ống / chạy web / Docker.   `make help` để xem danh sách.
# Windows không có make sẵn: dùng thẳng lệnh trong từng mục (đều là lệnh python/npm/docker thường), hoặc cài `choco install make`.
PY       ?= python
PROJECT  ?= $(GEE_PROJECT)
MODE     ?= update
ARGS     ?=
BACKEND_PORT ?= 3000

.DEFAULT_GOAL := help
.PHONY: help setup test test-fast test-py test-api test-web lint build update full offline exports plan seed api web docs bench docker-build up down tiles clean

help: ## Liệt kê các lệnh
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*## "}{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

setup: ## Cài thư viện Python + Node (backend, frontend)
	$(PY) -m pip install -r requirements-dev.txt
	cd backend && npm ci
	cd frontend && npm ci

# ------------------------------------------------------------------------------------------------ kiểm thử
test: test-py test-api test-web ## Chạy toàn bộ test (Python + backend + frontend)

test-py: ## pytest: ghép cặp, split, SUHII, conformal, kiểm chứng, SHAP, run_all, chuỗi dữ liệu giả (~30 giây)
	$(PY) -m pytest

test-fast: ## pytest bỏ test chậm (vài giây)
	$(PY) -m pytest -m "not slow"

test-api: ## Test backend: hợp đồng OpenAPI + hành vi (cần LST_DB_URL tới một CSDL TRỐNG để test; không có thì chỉ chạy phần không cần CSDL)
	cd backend && $(if $(LST_DB_URL),npm test,npm run test:unit)

test-web: ## Test logic frontend + eslint các trang /du-bao và /phan-tich
	cd frontend && npm test && npx eslint src/forecast src/urban

lint: ## eslint toàn bộ frontend
	cd frontend && npm run lint

build: ## Build frontend (frontend/dist)
	cd frontend && npm run build

# ------------------------------------------------------------------------------------------------ đường ống dữ liệu
plan: ## Xem sẽ chạy gì (không chạy): make plan MODE=update
	$(PY) scripts/run_all.py --mode $(MODE) --project "$(PROJECT)" --dry_run $(ARGS)

update: ## Cập nhật hàng tuần: chỉ ngày Landsat mới (cần GEE_PROJECT, LST_DB_URL)
	$(PY) scripts/run_all.py --mode update --project "$(PROJECT)" $(ARGS)

offline: ## Như update nhưng KHÔNG dùng GEE/CSDL (22 + 10b + 23 trên dữ liệu đang có)
	$(PY) scripts/run_all.py --mode update --offline --no_db $(ARGS)

full: ## Tái lập từ đầu (rất lâu): make full ARGS="--skip 12,14,15"
	$(PY) scripts/run_all.py --mode full --project "$(PROJECT)" $(ARGS)

exports: ## Chỉ đẩy lại CSV hiện có vào PostGIS (09, 16, 21, 24)
	$(PY) scripts/run_all.py --mode exports $(ARGS)

seed: ## Đóng gói data/ (trừ figures/) thành data-seed.tar.gz — tải lên Release `data-seed` để GitHub Actions có dữ liệu nền
	tar -czf data-seed.tar.gz -C data --exclude=./figures .
	@ls -lh data-seed.tar.gz
	@echo "Tiếp: gh release create data-seed data-seed.tar.gz --title data-seed --notes 'Dữ liệu nền cho workflow cập nhật'   (đã có release: gh release upload data-seed data-seed.tar.gz --clobber)"

# ------------------------------------------------------------------------------------------------ chạy web
api: ## Chạy backend (cần LST_DB_URL) — Swagger tại http://localhost:$(BACKEND_PORT)/api/docs
	cd backend && PORT=$(BACKEND_PORT) npm start

web: ## Chạy frontend dev (Vite)
	cd frontend && npm run dev

docs: ## In đường dẫn tài liệu API
	@echo "OpenAPI: backend/openapi.yaml  ·  Swagger UI: http://localhost:$(BACKEND_PORT)/api/docs  ·  JSON: /api/openapi.json"

bench: ## Benchmark vẽ lưới chấm tròn vs ô vuông (cần `npm run dev` đang chạy + `npm i -D playwright`)
	cd frontend && node bench/run-bench.mjs http://127.0.0.1:5173

# ------------------------------------------------------------------------------------------------ Docker
docker-build: ## Build 3 image: pipeline, backend, frontend
	docker compose --profile pipeline build

up: ## Chạy CSDL (PostGIS) + backend + frontend: http://localhost:8080
	docker compose up -d db backend frontend

down: ## Dừng và gỡ container (giữ dữ liệu CSDL)
	docker compose down

tiles: ## (thử nghiệm) chạy thêm Martin vector tiles: http://localhost:3001
	docker compose --profile tiles up -d martin

clean: ## Xoá file sinh ra (dist, __pycache__, .pytest_cache) — KHÔNG đụng data/
	rm -rf frontend/dist .pytest_cache tests/__pycache__ scripts/__pycache__
