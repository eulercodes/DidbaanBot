.PHONY: install test test-pg lint fix run console doctor migrate shots assets docker
PY ?= python3

install:
	$(PY) -m pip install -r requirements.txt -r requirements-dev.txt

test:
	$(PY) -m pytest -q

# runs every database test on PostgreSQL as well:  make test-pg PG=postgresql://user:pass@localhost/didbaan_test
test-pg:
	TEST_DATABASE_URL=$(PG) $(PY) -m pytest -q

lint:
	ruff check .

fix:
	ruff check --fix .

run:
	$(PY) -m didbaan

console:                       # talk to the whole bot in your terminal, no chat app needed
	$(PY) -m didbaan console

doctor:
	$(PY) -m didbaan doctor

migrate:
	$(PY) -m didbaan db upgrade

shots:
	$(PY) scripts/make_screenshots.py
	$(PY) scripts/make_chat_shots.py

assets:
	$(PY) scripts/make_assets.py

docker:
	docker compose up -d --build
