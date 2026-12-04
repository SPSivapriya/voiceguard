"""Enforce the challenge's SUBMISSION.md word limit."""

from pathlib import Path

MAX_WORDS = 800
SUBMISSION_PATH = Path(__file__).resolve().parents[1] / "SUBMISSION.md"


def word_count(text: str) -> int:
    """Count whitespace-separated words, including Markdown labels and table cells."""
    return len(text.split())


def validate_text(text: str, maximum: int = MAX_WORDS) -> tuple[int, bool]:
    count = word_count(text)
    return count, count <= maximum


def main() -> int:
    text = SUBMISSION_PATH.read_text(encoding="utf-8")
    count, valid = validate_text(text)
    print(f"SUBMISSION.md: {count}/{MAX_WORDS} words")
    if not valid:
        print(f"ERROR: exceeds the {MAX_WORDS}-word maximum")
        return 1
    print("Word limit satisfied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
