"""One-off clean-up of recordings made before the recorder scrubbed paths itself (2026-11-12).

Each recordings/<name>/tape.jsonl gets its library folder (read from its own /api/info answer) replaced with
caster.record.NEUTRAL_LIBRARY, the same as new recordings. recordings/library/queue.json (the library the real
recording used) gets the same treatment. Run from the project folder:

    python spike/scrub_recordings.py --backup DIR      copies the originals into DIR first, then rewrites them
    python spike/scrub_recordings.py --check           only reports what is still local; changes nothing
"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from caster.record import NEUTRAL_LIBRARY, scrub  # noqa: E402

RECORDINGS = ROOT / "recordings"
REAL_LIBRARY = RECORDINGS / "library"
# A drive path that isn't the neutral one, in JSON text (backslashes doubled).
LOCAL = re.compile(r"[A-Za-z]:\\\\(?!Users\\\\you\\\\Caster\.Ink\\\\library)[^\"]{0,60}")


def tape_files():
    return sorted(RECORDINGS.glob("*/tape.jsonl"))


def leftovers(text: str) -> list:
    return sorted(set(LOCAL.findall(text)))


def scrub_tape(path: Path) -> int:
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    info = next((e for e in entries if e.get("path") == "/api/info" and e.get("resp")), None)
    if info is None:
        raise SystemExit(f"{path}: no /api/info answer, so its library folder is unknown")
    library = info["resp"]["library"]
    if library == NEUTRAL_LIBRARY:
        return 0
    out = [scrub(e, library) for e in entries]
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in out), encoding="utf-8")
    return sum(json.dumps(a) != json.dumps(b) for a, b in zip(entries, out))


def scrub_queue(path: Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = scrub(data, str(REAL_LIBRARY))
    if out == data:
        return 0
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")  # same format as caster/library.py writes
    return 1


def main():
    ap = argparse.ArgumentParser()
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--backup", type=Path, metavar="DIR")
    group.add_argument("--check", action="store_true")
    args = ap.parse_args()
    queue = REAL_LIBRARY / "queue.json"
    files = tape_files() + ([queue] if queue.is_file() else [])

    if args.backup:
        for f in files:
            target = args.backup / f.relative_to(RECORDINGS)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
        print(f"backed up {len(files)} files to {args.backup}")
        for f in tape_files():
            print(f"{f.relative_to(ROOT)}: {scrub_tape(f)} lines changed")
        if queue.is_file():
            print(f"{queue.relative_to(ROOT)}: {'changed' if scrub_queue(queue) else 'unchanged'}")

    bad = 0
    for f in files:
        found = leftovers(f.read_text(encoding="utf-8"))
        if found:
            bad += 1
            print(f"STILL LOCAL in {f.relative_to(ROOT)}: {' | '.join(found[:5])}")
    print("clean" if not bad else f"{bad} file(s) still have local paths")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
