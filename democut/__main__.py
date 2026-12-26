"""Allow ``python3 -m democut``."""

import sys

from democut.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
