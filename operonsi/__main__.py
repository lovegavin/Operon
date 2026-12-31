"""Use the product entry point without touching local installation files."""

from .entry import main

if __name__ == "__main__":
    raise SystemExit(main())
