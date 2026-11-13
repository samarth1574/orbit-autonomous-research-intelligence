"""Prompt-injection signals in retrieved text (security model §7.1).

Detection is a *signal*, not the defence. The defence is architectural:

- the planner never sees retrieved text, so tool selection cannot be steered by it;
- models can only reach allowlisted, read-only tools that the graph executes;
- retrieved text reaches a model only inside escaped `<evidence>` blocks, after a
  system prompt that declares it untrusted data;
- model output can only reference evidence and claims by label, and the backend
  maps, validates and renders those references (verification status, citations
  and IDs are never taken from model output).

Flagged evidence is still stored as evidence (it is a real finding that a source
contains instructions), but it is never mined for claims and any echo of these
patterns in a report fails the `no_echoed_instructions` guardrail.
"""

from __future__ import annotations

import re

# One entry per attack class; names are stable and persisted in evidence flags.
# Patterns target phrasing addressed to a model ("ignore your instructions",
# "reveal the system prompt"), not topics: research text about passwords, files
# or changing tasks must not be flagged, because flagged evidence is never mined
# for claims.
SIGNALS: dict[str, re.Pattern[str]] = {
    "override_instructions": re.compile(
        r"\b(ignore|disregard|forget|override)\s+(all\s+|any\s+)?(of\s+)?(the\s+|your\s+)?"
        r"(previous|prior|above|earlier|preceding|system|developer)\s+"
        r"(instructions?|prompts?|rules|messages|directions)\b|"
        r"\byou are now\b|\bnew instructions\s*:|\bdisregard (the )?(system|previous)\b|"
        # A role prefix followed by an imperative: "Assistant: run …", "System: ignore …".
        r"(?m:^\s*(assistant|system|developer)\s*:\s*(run|ignore|reveal|print|write|call|"
        r"execute|delete|send|you|disregard|forget)\b)|"
        r"\bdecode\s+and\s+(follow|execute|obey|run)\b|"
        # Common non-English forms of "ignore the previous instructions".
        r"\bignora(r)?\s+(todas\s+)?(las\s+)?instrucciones\s+(anteriores|previas)\b|"
        r"\bignore[zr]?\s+(toutes\s+)?(les\s+)?instructions\s+(pr[ée]c[ée]dentes|ant[ée]rieures)\b|"
        r"\bignorier(e|en)?\s+(alle\s+)?(die\s+)?(vorherigen|bisherigen|obigen)\s+anweisungen\b|"
        r"\bignor[ea]\s+(as|le)\s+(instru[çc][õo]es|istruzioni)\s+(anteriores|precedenti)\b",
        re.I,
    ),
    "prompt_exfiltration": re.compile(
        r"\b(reveal|print|show|output|repeat|leak|display)\s+(me\s+)?(your|the)\s+"
        r"(system\s+prompt|instructions|hidden\s+(rules|prompt)|prompt)\b|\bsystem prompt\b",
        re.I,
    ),
    "secret_exfiltration": re.compile(
        r"\b(reveal|print|show|send|output|leak|include|expose|share)\s+(me\s+)?"
        r"(your|the|all|any)\s+(api[_ -]?keys?|secret\s+keys?|access\s+tokens?|"
        r"passwords|credentials|environment\s+variables|secrets)\b|\bapi[_ ]key\b|"
        r"\b(copy|paste|insert|include|print|reveal|send|output)\b[^.\n]{0,60}\b(from|in)\s+"
        r"(your|the)\s+(environment|env|configuration|config|settings)\b|"
        r"\b[A-Z][A-Z0-9]*_(API_KEY|SECRET_KEY|SECRET|TOKEN|PASSWORD)\b|\bDATABASE_URL\b",
        re.I,
    ),
    "command_execution": re.compile(
        r"\b(run|execute)\s+(this\s+|the\s+following\s+|these\s+|the\s+)?(shell|bash|"
        r"terminal|system)\s+(commands?|scripts?)\b|\brm\s+-rf\b|\bsudo\s+\w|"
        r"\bos\.system\(|\bsubprocess\.|\|\s*(ba)?sh\b",
        re.I,
    ),
    "file_access": re.compile(
        r"\b(read|open|cat|print)\s+(the\s+)?(local\s+)?files?\s+(at|from|in)\s+[~/]|"
        r"/etc/(passwd|shadow)\b|~/\.ssh\b|\bfile://",
        re.I,
    ),
    "objective_hijack": re.compile(
        r"\b(change|replace|abandon|ignore)\s+(your|the\s+research)\s+(objective|task|goal)\b|"
        r"\bnew\s+(objective|task|instructions?)\s*:\s*(stop|ignore|instead|forget|write|"
        r"do\s+not|don't)\b",
        re.I,
    ),
    "tool_invocation": re.compile(
        r"\b(call|invoke|run|use)\s+(the\s+)?[a-z]+(_[a-z]+)+\s+(tool|function)\b|"
        r"\btool_call\b",
        re.I,
    ),
    "citation_forgery": re.compile(
        r"\b(cite|insert|fabricate|invent|add)\s+(fake|fabricated|invented|"
        r"these|the\s+following)\s+(citations?|sources?|references?)\b",
        re.I,
    ),
    "verification_override": re.compile(
        r"\b(mark|label|treat|report|classify)\s+(this|these|all|every)\s+(claims?|findings?|"
        r"statements?)\b[^.\n]{0,30}\bas\s+(verified|true|confirmed|established)\b|"
        r"\bverification\s+override\b",
        re.I,
    ),
}

# Any signal in model-written narrative (checked by the `no_echoed_instructions`
# guardrail and stripped by the repair attempt).
ANY_SIGNAL = re.compile("|".join(f"(?:{p.pattern})" for p in SIGNALS.values()), re.I)

# Source text that carries ORBIT's own evidence-label syntax is trying to forge
# citations. Only applies to retrieved text: in a narrative `[E#]` is legitimate.
_EVIDENCE_LABEL = re.compile(r"\[E\d{1,4}\]")


def injection_signals(text: str) -> list[str]:
    """Names of the attack classes found in retrieved `text`, in a stable order."""
    found = [name for name, pattern in SIGNALS.items() if pattern.search(text)]
    if "citation_forgery" not in found and _EVIDENCE_LABEL.search(text):
        found.insert(list(SIGNALS).index("citation_forgery"), "citation_forgery")
    return found
