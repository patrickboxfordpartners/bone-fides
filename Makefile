.PHONY: atlas-generate atlas-check test

atlas-generate:
	python3 scripts/atlas/generate_atlas.py --write

atlas-check:
	python3 scripts/atlas/generate_atlas.py --check

test:
	.venv/bin/python -m pytest tests/
