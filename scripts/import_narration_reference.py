"""Import a channel-voice reference clip for a narration preset.

Example (Raj's Mac, personal/local use only -- the clip is stored in
Tara's data dir, never in the repo or a distributed build):
  python3 scripts/import_narration_reference.py --preset deep_narrator \
      --source ~/Downloads/kahaniyon-ka-bank-narrator-test-v1.mp3 \
      --start 2.0 --duration 10 \
      --transcript-file deep-reference-transcript.txt
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tara.narration_reference import import_reference


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--preset", required=True,
                        choices=("deep_narrator", "energetic_hindi"))
    parser.add_argument("--source", required=True)
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--duration", type=float, default=12.0)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--transcript")
    group.add_argument("--transcript-file")
    args = parser.parse_args()
    transcript = (Path(args.transcript_file).read_text(encoding="utf-8")
                  if args.transcript_file else args.transcript)
    voice = import_reference(args.preset, args.source, transcript,
                             start=args.start, duration=args.duration)
    print(f"Imported {args.preset} reference: {voice}")


if __name__ == "__main__":
    main()
