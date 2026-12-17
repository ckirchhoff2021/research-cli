"""Allow running the MAS package via `python -m mas`."""

from .run import main

if __name__ == "__main__":
    raise SystemExit(main())
