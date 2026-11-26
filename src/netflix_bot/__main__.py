"""Allow running the package via `python -m netflix_bot`."""

import sys

from netflix_bot.main import main

if __name__ == "__main__":
    sys.exit(main())
