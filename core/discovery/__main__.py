"""Allow running Discovery CLI via `python -m core.discovery --dry-run --topic ...`."""

from core.discovery.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
