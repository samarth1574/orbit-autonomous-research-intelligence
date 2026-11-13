"""Deterministic generators for the generated files of the retrieval-v2 corpus.

Two corpus files are produced by code instead of by hand, and committed:

- `operations-log-2024.md` — a very long document (52 weekly sections, ~5,000
  words) of near-identical treatment-works log entries with three planted
  "needle" facts early, in the middle and near the end;
- `field-survey-report.pdf` — a 4-page PDF (~330 words per page) written with
  the standard library only (`app.evaluation.docgen.build_pdf`), so page-aware
  citations can be asserted against known pages. It is parsed by the
  project's pypdf-based parser like any upload.

Both are byte-for-byte reproducible: no timestamps, and the filler numbers
come from a fixed linear congruential generator. Regenerate or check:

    uv run python -m evals generate-corpus          # rewrite the files
    uv run python -m evals generate-corpus --check  # exit 1 if they differ
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from app.evaluation.docgen import build_pdf
from app.evaluation.framework import DATASETS_DIR

V2_CORPUS = DATASETS_DIR / "retrieval" / "v2" / "corpus"
LONG_DOC = "operations-log-2024.md"
SURVEY_PDF = "field-survey-report.pdf"

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
_NEEDLES = {
    2: (
        "Wednesday: the backup generator test on 9 January ran for 47 minutes under full "
        "load before the automatic transfer switch returned the works to mains power."
    ),
    27: (
        "Thursday: chlorine dosing pump CDP-4 failed on 14 August after its diaphragm split; "
        "dosing was moved to the standby pump within 25 minutes."
    ),
    49: (
        "Tuesday: turbidity exceeded 4 NTU after the storm on 2 November, so filters 3 and 5 "
        "were backwashed twice and the intake was closed for six hours."
    ),
}


def _lcg(seed: int) -> Iterator[int]:
    state = seed
    while True:
        state = (1103515245 * state + 12345) % (2**31)
        yield state


def long_document() -> str:
    """The very long log document (Markdown)."""
    numbers = _lcg(20240101)
    lines = [
        "# Kestle Water Treatment Works — Operations Log 2024",
        "",
        "Weekly operating notes recorded by the shift supervisors. Routine entries list raw "
        "water turbidity, chlorine residual at the clear well and the volume pumped to the "
        "Port Calder network.",
    ]
    for week in range(1, 53):
        lines += ["", f"## Week {week:02d}", ""]
        entries = []
        for index, day in enumerate(_DAYS):
            if week in _NEEDLES and index == 2:
                entries.append(_NEEDLES[week])
                continue
            turbidity = 1 + next(numbers) % 25 / 10
            residual = 4 + next(numbers) % 5
            volume = 18 + next(numbers) % 70 / 10
            entries.append(
                f"{day}: raw water turbidity {turbidity:.1f} NTU; chlorine residual "
                f"0.{residual} mg/l at the clear well; {volume:.1f} megalitres pumped; "
                "no alarms."
            )
        lines.append(" ".join(entries))
    return "\n".join(lines) + "\n"


SURVEY_PAGES: tuple[tuple[str, ...], ...] = (
    (
        "Ashby Ward Household Water Survey 2025",
        "Field survey report prepared for the Port Calder Water Utility.",
        "This report is synthetic evaluation data; all figures are fictional.",
        "Scope. Enumerators visited 1,200 households in Ashby ward between March and",
        "May 2025. Each household answered questions on water sources, storage, treatment",
        "and spending. The sample was drawn from the utility customer register and from",
        "informal settlements that are not yet connected to the network.",
        "Method. Interviews took about twenty minutes. Water samples were collected from",
        "a random subset of storage containers and tested at the Kestle laboratory within",
        "six hours of collection. Results were weighted to the ward population.",
    ),
    (
        "Section 2. Storage practices",
        "Most connected households receive piped water for only part of the day, so",
        "storage is common. Sixty-two percent of households in Ashby ward store water in",
        "rooftop tanks, and a further 21 percent rely on drums or buckets kept indoors.",
        "Rooftop tanks were most common in two-storey houses near the harbour road.",
        "Households without a tank spent more time collecting water. Women and girls did",
        "most of the carrying, typically before school or work in the early morning.",
        "Respondents in the informal settlements bought water from tankers at about four",
        "times the utility tariff per cubic metre.",
    ),
    (
        "Section 3. Water quality in storage",
        "Tank cleaning was irregular. The median interval between cleanings was 14 months,",
        "and one household in five had never cleaned its tank. E. coli was detected in 9 of",
        "120 stored-water samples, almost all from tanks without a fitted lid. Free chlorine",
        "was absent in most samples taken more than a day after filling.",
        "Samples taken directly from household taps met the national standard in every",
        "case, which suggests that contamination happens after the water leaves the",
        "network rather than inside the pipes.",
    ),
    (
        "Section 4. Recommendations",
        "The survey team recommends a lid replacement programme for rooftop tanks and",
        "simple guidance on cleaning intervals. Chlorination tablets were distributed to",
        "3,000 households during the survey as an interim measure, with a follow-up visit",
        "planned after six months.",
        "The team also recommends extending the network to the informal settlements so",
        "that tanker purchases can fall, and repeating the survey in 2027 with the same",
        "questionnaire so that changes can be measured.",
    ),
)


def _enumerator_notes(page: int, count: int, numbers: Iterator[int]) -> list[str]:
    notes = []
    for index in range(1, count + 1):
        household = 100 + next(numbers) % 900
        residents = 2 + next(numbers) % 7
        hours = 3 + next(numbers) % 10
        litres = (5 + next(numbers) % 16) * 100
        notes.append(
            f"Enumerator note {page}-{index:02d}: household {household} interviewed;"
            f" {residents} residents; supply {hours} hours per day; storage {litres} litres."
        )
    return notes


def survey_pages() -> list[list[str]]:
    """Each page: heading, notes, the page's main text, more notes (~330 words/page)."""
    numbers = _lcg(20250301)
    pages = []
    for number, (heading, *body) in enumerate(SURVEY_PAGES, start=1):
        pages.append(
            [
                heading,
                *_enumerator_notes(number, 7, numbers),
                *body,
                *_enumerator_notes(number, 7, numbers)[::-1],
                f"Page {number} of {len(SURVEY_PAGES)}",
            ]
        )
    return pages


def survey_pdf() -> bytes:
    return build_pdf(survey_pages())


def generated_files() -> dict[str, bytes]:
    return {LONG_DOC: long_document().encode("utf-8"), SURVEY_PDF: survey_pdf()}


def write_or_check(directory: Path = V2_CORPUS, *, check: bool) -> list[str]:
    """Write the generated files, or (with `check`) only list the stale ones."""
    stale = []
    for name, data in generated_files().items():
        path = directory / name
        if path.exists() and path.read_bytes() == data:
            continue
        stale.append(name)
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return stale
