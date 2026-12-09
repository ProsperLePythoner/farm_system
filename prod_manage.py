"""
Run Django management commands against the production database.

Loads:
  1. .env.vercel.production
  2. .env.production.local  (overrides values from the first file)

The wrapper deliberately refuses to run unless DATABASE_URL points to a
Neon database. It also requires DJANGO_DEBUG to be explicitly disabled.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values


BASE_DIR = Path(__file__).resolve().parent
ENV_FILES = (
    BASE_DIR / ".env.vercel.production",
    BASE_DIR / ".env.production.local",
)
PRODUCTION_CONFIRMATION = "PRODUCTION"


def load_production_environment() -> tuple[dict[str, str], list[Path]]:
    """Load production env files, with the later file taking precedence."""
    env = os.environ.copy()
    loaded_files: list[Path] = []

    for env_file in ENV_FILES:
        if not env_file.is_file():
            continue

        loaded_files.append(env_file)

        for key, value in dotenv_values(env_file).items():
            if value is None:
                continue

            cleaned_value = value.strip()
            if not cleaned_value or cleaned_value == "[SENSITIVE]":
                continue

            # Production files intentionally override inherited shell values.
            env[key] = cleaned_value

    return env, loaded_files


def validate_production_environment(env: dict[str, str]) -> str:
    """Fail closed unless the configured database is clearly the Neon DB."""
    database_url = env.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL was not found in the production environment files. "
            "Refusing to run; this prevents Django from silently falling back "
            "to the local database configuration."
        )

    parsed = urlparse(database_url)
    hostname = (parsed.hostname or "").lower()

    if parsed.scheme not in {"postgres", "postgresql"}:
        raise RuntimeError(
            "DATABASE_URL is not a PostgreSQL URL. Refusing to continue."
        )

    if not hostname.endswith(".neon.tech"):
        raise RuntimeError(
            f"DATABASE_URL points to '{hostname or 'an unknown host'}', not a "
            "Neon host. Refusing to run against an unexpected database."
        )

    debug_value = env.get("DJANGO_DEBUG", "").strip().lower()
    if debug_value not in {"false", "0", "no", "off"}:
        raise RuntimeError(
            "DJANGO_DEBUG must be explicitly set to False in the production "
            "environment files. Refusing to continue."
        )

    return hostname


def main() -> int:
    if len(sys.argv) < 2:
        print(
            "Usage: python prod_manage.py <django-command> [arguments]\n"
            "Example: python prod_manage.py showmigrations\n"
            "Example: python prod_manage.py migrate --plan"
        )
        return 2

    manage_py = BASE_DIR / "manage.py"
    if not manage_py.is_file():
        print(f"ERROR: manage.py was not found at: {manage_py}", file=sys.stderr)
        return 2

    try:
        env, loaded_files = load_production_environment()
        database_host = validate_production_environment(env)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if not loaded_files:
        print(
            "ERROR: Neither production environment file was found:\n"
            + "\n".join(f"  - {path.name}" for path in ENV_FILES),
            file=sys.stderr,
        )
        return 2

    print("Production environment files loaded:")
    for env_file in loaded_files:
        print(f"  - {env_file.name}")

    print(f"Target database host: {database_host}")
    print(f"Django command: {' '.join(sys.argv[1:])}")
    print()
    print(
        "This command will run against the PRODUCTION database. "
        "No database changes are made by this wrapper itself."
    )

    try:
        confirmation = input(
            f"Type {PRODUCTION_CONFIRMATION} to continue: "
        ).strip()
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.")
        return 130

    if confirmation != PRODUCTION_CONFIRMATION:
        print("Confirmation did not match. Cancelled.")
        return 1

    command = [
        sys.executable,
        str(manage_py),
        *sys.argv[1:],
    ]

    try:
        completed = subprocess.run(
            command,
            cwd=BASE_DIR,
            env=env,
            check=False,
        )
    except OSError as exc:
        print(f"ERROR: Could not start Django: {exc}", file=sys.stderr)
        return 1

    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
