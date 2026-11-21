"""Run the development backend: ``python -m rls_api`` (binds 127.0.0.1 by default)."""

from __future__ import annotations

import sys


def main() -> int:
    import uvicorn

    from rls_api.app import create_app
    from rls_api.settings import Settings, SettingsError

    try:
        settings = Settings.from_env()
    except SettingsError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    print(
        f"RLS development API on http://{settings.host}:{settings.port}/api/v1 "
        f"(data: {settings.data_dir}; model: {settings.model_manifest or 'none'}). "
        "RESEARCH USE ONLY - development backend (ADR-0017)."
    )
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
