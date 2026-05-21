SHELL := /bin/bash

to_neo4j:
	@source .venv/bin/activate
	@uv run --active build_neo4j.py

build_kg:
	@source .venv/bin/activate
	@uv run --active run.py
