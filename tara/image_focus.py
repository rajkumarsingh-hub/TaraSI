"""Compute non-destructive, subject-aware thumbnail framing on macOS."""
from functools import lru_cache
from pathlib import Path
import json
import subprocess
import sys
import threading

_slots = threading.BoundedSemaphore(2)
_RATIOS = {'9:16': 9 / 16, '1:1': 1, '16:9': 16 / 9}


@lru_cache(maxsize=256)
def _analyze(path, modified, size):
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
    binary = root / 'tara_tools' / 'tara-image-focus'
    if not binary.is_file():
        binary = root / 'src-tauri' / 'binaries' / 'tara-image-focus'
    try:
        with _slots:
            result = subprocess.run([str(binary), path], capture_output=True, text=True, timeout=45, check=True)
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def _bounds(boxes):
    if not boxes:
        return None
    return (min(b['x'] for b in boxes), min(b['y'] for b in boxes),
            max(b['x'] + b['w'] for b in boxes), max(b['y'] + b['h'] for b in boxes))


def frame(path, aspect):
    if aspect not in _RATIOS:
        raise ValueError('Unsupported tile ratio.')
    path = Path(path)
    stat = path.stat()
    result = _analyze(str(path), stat.st_mtime_ns, stat.st_size)
    if not result:
        return {'position': '50% 50%'}
    width, height = result['width'], result['height']
    source_ratio, target = width / height, _RATIOS[aspect]
    cw, ch = min(1, target / source_ratio), min(1, source_ratio / target)
    candidates = result.get('faces', [])
    primary = max(candidates, key=lambda b: b['w'] * b['h'] / (1 + abs(b['x'] + b['w']/2 - 0.5)), default=None)
    faces = _bounds([primary]) if primary else None
    people = result.get('people', [])
    if primary:
        cx, cy = primary['x'] + primary['w']/2, primary['y'] + primary['h']/2
        people = [b for b in people if b['x'] <= cx <= b['x'] + b['w'] and b['y'] <= cy <= b['y'] + b['h']]
    subject = _bounds(people) or faces or _bounds(result.get('saliency', []))
    if not subject:
        return {'position': '50% 50%'}
    def offset(low, high, extent, face_low=None, face_high=None, vertical=False):
        if extent >= 0.99999:
            return 50
        if high - low <= extent:
            start = (low + high - extent) / 2
        elif face_low is not None:
            center = (face_low + face_high) / 2
            start = center - extent * (0.25 if vertical else 0.5)
            if vertical:
                # Keep the top of the detected person, including hair, in view.
                start = min(start, low - extent * 0.035)
        else:
            start = (low + high - extent) / 2
        return round(100 * max(0, min(1 - extent, start)) / (1 - extent), 2)
    x = offset(subject[0], subject[2], cw, faces[0] if faces else None, faces[2] if faces else None)
    y = offset(subject[1], subject[3], ch, faces[1] if faces else None, faces[3] if faces else None, True)
    return {'position': f'{x}% {y}%'}
