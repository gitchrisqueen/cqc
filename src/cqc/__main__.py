"""Allow `python -m cqc`."""

import sys

from cqc.cli import main

if __name__ == "__main__":
    sys.exit(main())
