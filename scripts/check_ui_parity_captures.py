#!/usr/bin/env python3
"""Report which Step 4 UI parity captures exist. Read-only; writes nothing.

Expected filenames mirror docs/ui-parity-capture-checklist.md. Keep the two
in sync. Exit code 0 when every expected capture is present, 1 otherwise.
"""

from pathlib import Path
import sys

EXPECTED = [
    "UI-01.png",
    "UI-02.png",
    "UI-03.png",
    "UI-04.png",
    "UI-04-dark.png",
    "UI-04-narrow.png",
    "UI-04-focus.png",
    "UI-05.png",
    "UI-06.png",
    "UI-07.png",
    "UI-08.png",
    "UI-09.png",
    "UI-10.png",
    "UI-11.png",
    "UI-12.png",
    "UI-12-progress.png",
    "UI-13.png",
    "UI-14.png",
    "UI-15.png",
    "UI-16.png",
    "UI-17.png",
    "UI-18.png",
    "UI-19.png",
    "UI-20.png",
    "UI-21.png",
    "UI-22.png",
    "UI-22-video.png",
    "UI-23.png",
    "UI-23-settings.png",
    "UI-24.png",
    "UI-24-dialog.png",
]


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    captures_dir = repo_root / "docs" / "ui-parity" / "captures"
    present = [name for name in EXPECTED if (captures_dir / name).is_file()]
    missing = [name for name in EXPECTED if name not in present]
    print(f"Captures directory: {captures_dir}")
    print(f"Present: {len(present)}/{len(EXPECTED)}")
    for name in present:
        print(f"  present  {name}")
    for name in missing:
        print(f"  missing  {name}")
    if missing:
        print("See docs/ui-parity-capture-checklist.md for procedure and criteria.")
        return 1
    print("All expected parity captures are present.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
