.PHONY: install test lint fix run shots assets docker
PY ?= python3

install:
	$(PY) -m pip install -r requirements.txt -r requirements-dev.txt

test:
	$(PY) -m pytest -q

lint:
	ruff check .

fix:
	ruff check --fix .

run:
	cd bot && $(PY) bot.py

shots:
	$(PY) scripts/make_screenshots.py

assets:
	$(PY) scripts/make_assets.py

docker:
	docker compose up -d --build
