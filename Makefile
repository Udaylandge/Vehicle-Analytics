PYTHON ?= python

.PHONY: up up-cpu down logs test migrate seed-demo

up:
	docker compose up -d --build

up-cpu:
	docker compose --profile cpu up -d --build --scale deepstream=0

down:
	docker compose --profile cpu down

logs:
	docker compose logs -f --tail=100

test:
	$(PYTHON) -m pytest backend/tests deepstream/tests cv_fallback/tests -v
	npm --prefix frontend run lint
	npm --prefix frontend run build

migrate:
	$(PYTHON) database/migrate.py

seed-demo:
	$(PYTHON) scripts/seed_demo.py
