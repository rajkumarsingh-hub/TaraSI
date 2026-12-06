"""Desktop entry point; load optional local voice packages from Tara's user data."""

import sys

from tara.config import DATA_DIR

_voice_runtime = DATA_DIR / "runtime"
if _voice_runtime.is_dir():
    sys.path.insert(0, str(_voice_runtime))

from tara.desktop_shell import main

if __name__ == "__main__":
    raise SystemExit(main())
