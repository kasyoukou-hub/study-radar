"""study-radar entry point. Usage: py -3 sr.py <command>  (run `py -3 sr.py -h` for the list)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from study_radar.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
