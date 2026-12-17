import os
import sys

# Hooks run this folder directly ("python /path/to/agov hook ..."), in which
# case the package is not importable until its parent is on the path.
if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agov.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
