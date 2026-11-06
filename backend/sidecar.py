"""Entry point for the frozen desktop service."""

from backend.service import main


if __name__ == "__main__":
    main(watch_parent=True)
