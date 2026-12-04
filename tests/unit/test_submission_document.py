from pathlib import Path

from scripts.validate_submission import MAX_WORDS, validate_text

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REQUIRED_SECTIONS = (
    "## 1. Problem Definition",
    "## 2. Solution Approach with Use Case",
    "## 3. User Interface Design",
    "## 4. System Architecture & Technical Approach",
    "## 5. Invariants, Concurrency & Edge Conditions",
    "## 6. Empirical Benchmarks & Performance Metrics",
    "## 7. Trade-Off Analysis & Scalability Limits",
    "## 8. AI Assistance Audit Log",
)
REQUIRED_HEADER_LABELS = (
    "Problem Number & Title:",
    "Candidate Name:",
    "Institution & Roll Identifier:",
    "GitHub Repository Link:",
    "Target Commit Hash:",
)


def _header_value(submission: str, label: str) -> str:
    lines = submission.splitlines()
    label_index = lines.index(label)
    return next(
        (line.strip() for line in lines[label_index + 1 :] if line.strip()),
        "",
    )


def test_submission_preserves_template_and_fits_word_limit() -> None:
    submission = (PROJECT_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    count, valid = validate_text(submission)

    assert all(label in submission for label in REQUIRED_HEADER_LABELS)
    assert (
        _header_value(submission, "Problem Number & Title:")
        == "AI Voice Agent Safety & Invariant Verification"
    )
    assert all(_header_value(submission, label) for label in REQUIRED_HEADER_LABELS)
    assert all(section in submission for section in REQUIRED_SECTIONS)
    assert count <= MAX_WORDS
    assert valid


def test_validator_rejects_text_over_the_limit() -> None:
    count, valid = validate_text("word " * (MAX_WORDS + 1))

    assert count == MAX_WORDS + 1
    assert not valid
