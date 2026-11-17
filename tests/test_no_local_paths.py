"""Nothing meant for GitHub may contain this computer's paths or the Windows user name.

The user name is read from this machine when the test runs; it is never written here (that would publish it).
SKIP_DIRS mirrors the folders .gitignore leaves out; keep the two in step.
"""
import getpass
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {
    ".git", ".venv", ".pytest_cache", "__pycache__", ".claude", "models", "library", "logs", "runtime", "vendor",
    "node_modules", "dist", ".astro", "blobs",
}
SKIP_PATHS = {ROOT / "spike" / "results", ROOT / "recordings", ROOT / "site" / "public" / "demo",ROOT / "branding" / "logo" / "rollback-2026-11-10",
              ROOT / "packaging" / "linux" / "downloads"}
TEXT_SUFFIXES = {".py", ".js", ".mjs", ".ts", ".json", ".jsonl", ".md", ".mdx", ".toml", ".txt", ".html", ".css",
                 ".astro", ".yml", ".yaml", ".cfg", ".ini", ".gitignore", ".gitmodules",
                 # added 2026-11-17, after a lock file with the user's folder name was published unnoticed
                 ".lock", ".ps1", ".sh", ".desktop", ".iss", ".pyw", "Dockerfile", "AppRun"}
NEUTRAL = "Users\\you\\Caster.Ink"
# A drive path into a user profile or this project's own folder, with single or doubled backslashes or slashes.
LOCAL = re.compile(r"[A-Za-z]:(?:\\\\|\\|/)+(?:Users|eden)\b[^\s\"'`]*", re.IGNORECASE)


def published_files():
    for folder, dirs, files in os.walk(ROOT):
        here = Path(folder)
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and here / d not in SKIP_PATHS]
        for name in files:
            p = here / name
            if p.suffix.lower() in TEXT_SUFFIXES or name in TEXT_SUFFIXES:
                yield p


def problems_in(text: str, user: str) -> list:
    found = []
    for m in LOCAL.finditer(text):
        if NEUTRAL.lower() not in m.group(0).replace("\\\\", "\\").replace("/", "\\").lower():
            found.append(m.group(0)[:80])
    if user and re.search(rf"(?<![A-Za-z]){re.escape(user)}(?![A-Za-z])", text, re.IGNORECASE):
        found.append("the Windows user name")
    return found


def test_the_checker_itself():
    c, d, b = "C" + ":", "D" + ":", "\\"  # built from pieces, so this file doesn't trip the scan below
    assert problems_in(f"cd {c}{b}eden{b}caster", "") and problems_in(f"{c}{b * 2}Users{b * 2}bob{b * 2}x", "")
    assert problems_in(f"{d}/Users/bob", "") and problems_in("hello Bob", "bob")
    assert not problems_in(f"{c}{b}{NEUTRAL}{b}library", "")
    assert not problems_in(f"{c}{b * 2}Users{b * 2}you{b * 2}Caster.Ink", "")
    assert not problems_in("%APPDATA%\\Caster.Ink and models\\hf", "bob") and not problems_in("Bobcat", "bob")


# The user tests/linux/Dockerfile creates. Inside that container it is "the user name", but it is the test image's
# own name and is written in the repo on purpose (the owner's choice, 2026-11-17): only the name check is skipped for
# it; the local-path check still runs.
CONTAINER_TEST_USERS = {"castertest"}


def test_no_local_paths_or_user_name_in_published_files():
    user = getpass.getuser()
    if user in CONTAINER_TEST_USERS:
        user = ""
    bad = {}
    for p in published_files():
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        found = problems_in(text, user)
        if found:
            bad[str(p.relative_to(ROOT))] = found[:3]
    assert not bad, f"local details found: {bad}"
