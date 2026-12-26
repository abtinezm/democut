"""Run doctor/QA in CI, accepting only their documented review exit code."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in ('doctor', 'qa'):
        raise ValueError('expected doctor or qa')
    result = subprocess.run([sys.executable, '-m', 'democut'] + args,
                            cwd=str(ROOT), shell=False, check=False)
    return 0 if result.returncode in (0, 3) else result.returncode


if __name__ == '__main__':
    sys.exit(main())
