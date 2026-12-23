"""Static invariants for the Docker serving packaging.

Docker is not available in every dev/CI environment, so these tests pin
the packaging contract (non-root, healthcheck, curated snapshot,
exclusions) without building the image. The image build + smoke check
belongs in CI where Docker exists; see docs/DEPLOYMENT.md.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(name: str) -> str:
    path = ROOT / name
    assert path.is_file(), f"{name} missing"
    return path.read_text(encoding="utf-8")


def test_dockerfile_multistage_nonroot_healthcheck_port():
    dockerfile = _read("Dockerfile")
    assert dockerfile.count("FROM python:3.12-slim") == 2  # builder + runtime
    assert "USER app" in dockerfile
    assert "HEALTHCHECK" in dockerfile and "/health" in dockerfile
    assert "${PORT:-8000}" in dockerfile
    # No ingestion secret may be baked into the serving image (a comment
    # documenting its absence is fine; ENV/ARG carrying it is not).
    assert "ENV AVIATIONSTACK_KEY" not in dockerfile
    assert "ARG AVIATIONSTACK_KEY" not in dockerfile


def test_dockerfile_copies_only_curated_snapshot():
    dockerfile = _read("Dockerfile")
    for expected in (
        "COPY src/",
        "COPY static/",
        "COPY reference/",
        "COPY data/damascus_airport.db",
        "COPY data/processed/",
        "COPY reports/*.csv reports/*.json",
    ):
        assert expected in dockerfile, expected
    for forbidden in ("COPY data/ ", "COPY data/raw", "COPY . ", "COPY reports/ "):
        assert forbidden not in dockerfile, forbidden


def test_dockerignore_excludes_heavy_and_secret_paths():
    ignore = _read(".dockerignore")
    for pattern in (
        ".git",
        ".env",
        "tests/",
        "data/raw/",
        "data/*.db",
        "!data/damascus_airport.db",
        "reports/*.pdf",
    ):
        assert pattern in ignore, pattern


def test_compose_is_readonly_and_healthchecked():
    compose = _read("docker-compose.yml")
    assert "read_only: true" in compose
    assert "cap_drop" in compose
    assert "no-new-privileges:true" in compose
    assert "/health" in compose
    assert "AVIATIONSTACK_KEY" not in compose
