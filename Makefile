PYTHON ?= python

.PHONY: up up-cpu down logs feed test migrate seed-demo screenshots

up:
	docker compose up -d --build

up-cpu:
	docker compose --profile cpu up -d --build --scale deepstream=0

down:
	docker compose --profile cpu down

logs:
	docker compose logs -f --tail=100

feed:
	sh scripts/start_feed.sh

test:
	$(PYTHON) -m pytest backend/tests deepstream/tests cv_fallback/tests -v
	npm --prefix frontend run lint
	npm --prefix frontend run build

migrate:
	$(PYTHON) database/migrate.py

seed-demo:
	$(PYTHON) scripts/seed_demo.py

screenshots:
	$(PYTHON) scripts/capture_screenshots.py
