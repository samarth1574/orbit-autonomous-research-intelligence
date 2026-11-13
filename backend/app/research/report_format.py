"""Report structure and reference syntax shared by synthesis and validation.

Narrators reference evidence as `[E#]` and claims as `[C#]`. Both label spaces
are minted by the backend: `E#` labels are evidence rows of the task and `C#`
labels are the task's claims in a stable order. The backend maps them, numbers
citations by first appearance and replaces each claim reference with the
authoritative verification qualifier below, so narrative text can never state a
verification status the backend did not decide.
"""

from __future__ import annotations

import re

SECTION_ORDER: list[tuple[str, str]] = [
    ("objective", "Objective"),
    ("executive_summary", "Executive Summary"),
    ("research_quality_summary", "Research Quality Summary"),
    ("key_findings", "Key Findings"),
    ("detailed_findings", "Detailed Findings"),
    ("methodology", "Methodology"),
    ("evidence", "Evidence"),
    ("claim_verification", "Claim Verification"),
    ("conflicts", "Conflicts and Disagreements"),
    ("confidence_assessment", "Confidence Assessment"),
    ("provenance", "Provenance"),
    ("limitations", "Limitations"),
    ("stopping_reason", "Stopping Reason"),
    ("reproducibility", "Reproducibility Metadata"),
    ("citations", "Citations"),
]
NARRATIVE_KEYS = ("executive_summary", "key_findings", "detailed_findings", "limitations")
FINDING_KEYS = ("executive_summary", "key_findings", "detailed_findings")

EVIDENCE_MARKER = re.compile(r"\[(E\d{1,4})\]")
CLAIM_MARKER = re.compile(r"\[(C\d{1,4})\]")
NUMBER_MARKER = re.compile(r"\[(\d{1,4})\]")
# Citation-like tokens that are not exactly `[E#]`: `[e3]`, `[E 3]`, `[E-3]`, `[E3, E4]`,
# `[[E3]]`, `【E3】`. They are rejected rather than guessed at.
MALFORMED_MARKER = re.compile(
    r"\[\[\s*[EeCc]\s*\d+\s*\]\]|\[\s*[ec]\s*\d+\s*\]|\[\s*[EC]\s*[-_ ]\s*\d+\s*\]|"
    r"\[\s*[EC]\d+\s*[,;]\s*[EC]?\d+[^\]]*\]|【\s*[EeCc]\s*\d+\s*】|\[\s+[EC]\d+\s*\]|\[[EC]\d+\s+\]"
)
URL = re.compile(r"https?://[^\s)\]>]+")

# Rendered in place of `[C#]`; verification alignment checks for exactly these.
STATUS_QUALIFIER: dict[str, str] = {
    "verified": "**Verified:**",
    "partially_supported": "**Partially supported:**",
    "contradicted": "**Contradicted — not established:**",
    "unverified": "**Unverified:**",
    "insufficient_evidence": "**Insufficient evidence:**",
    "unable_to_verify": "**Could not be verified:**",
}
# Status labels a narrator might write itself ("**Verified:**", "Partially supported:",
# "_Limitation: …"). They are stripped from model text before rendering, so the only
# status language on a line is the qualifier the backend renders for its claim.
FORGED_STATUS = re.compile(
    # a model-written limitation note, e.g. "_Limitation: none_"
    r"_?(?<![A-Za-z])limitation\s*:[^\n_]*_?|"
    # a status label, e.g. "**Verified:**" or "Partially supported:"
    r"\*{0,2}\s*(?<![A-Za-z])(verified|partially\s+supported|"
    r"contradicted(\s*[—–-]\s*not\s+established)?|unverified|insufficient\s+evidence|"
    r"could\s+not\s+be\s+verified)\s*:\s*\*{0,2}",
    re.I,
)
# Statuses whose finding must also state its limitation on the same line.
NEEDS_LIMITATION = frozenset({"partially_supported", "unable_to_verify"})
LIMITATION_PREFIX = "_Limitation:"
# Assertive phrasing that only a verified finding may use.
OVERCLAIMING = re.compile(
    r"\b(proves?|proven|definitively|undeniabl[ey]|conclusively|beyond doubt|"
    r"it is (a )?(certain|fact)|establishes that|confirms that)\b",
    re.I,
)
