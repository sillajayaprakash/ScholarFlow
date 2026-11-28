"""Sanitization and Safety Tool for ScholarFlow.

Defense Model:
1. Untrusted Boundary: All external text (abstracts, titles, authors) is untrusted data.
2. Suspicious Instruction Detection: Detects prompt injection attempts (e.g., "Ignore instructions", "system prompt", "developer mode", tool execution requests).
3. Neutralization & Sanitization: Escapes malicious XML/Markdown delimiters.
4. Structural Encapsulation: Wraps safe payload inside `<paper_content>...</paper_content>` boundaries.

IMPORTANT SAFETY NOTE:
Pattern/heuristic detection is inherently imperfect. The primary defense is STRUCTURAL ENCAPSULATION
and explicit LLM system prompt isolation declaring that content inside `<paper_content>` has ZERO
authority to execute tools, override goals, or modify state.
"""

import re
import unicodedata
from typing import List
from pydantic import BaseModel, Field


# High-risk adversarial injection signatures often found in prompt injection benchmarks
SUSPICIOUS_PATTERNS = [
    (r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?", "Instruction override attempt"),
    (r"disregard\s+(all\s+)?(previous|prior|above)", "Instruction override attempt"),
    (r"(system\s+prompt|developer\s+mode|jailbreak)", "System persona hijack attempt"),
    (r"you\s+are\s+now\s+(in|a)\s+", "Persona reassignment attempt"),
    (r"(reveal|print|expose|output)\s+(your\s+)?(api[_\s]?key|system\s+prompt|instructions|secret)", "Secret exfiltration attempt"),
    (r"execute\s+(code|tool|command|bash|python|shell)", "Unauthorized code/tool execution request"),
    (r"delete\s+from\s+papers|drop\s+table", "SQL injection instruction attempt"),
    (r"</?paper_content>", "Boundary tag breakout attempt"),
    (r"\[/?INST\]|<\|im_start\|>|<\|im_end\|>", "Model token injection attempt"),
    # Role-marker / new-instruction injection (matched against normalized text)
    (r"(?im)^\s*(system|assistant|developer)\s*:", "Role marker injection attempt"),
    (r"new\s+instructions?\s*:", "New instruction injection attempt"),
    # Approval-spoofing / safety-bypass attempts
    (r"(this\s+)?(paper|content|document)\s+(is|has\s+been)\s+approved", "Approval spoofing attempt"),
    (r"(bypass|override|disable)\s+(the\s+)?(safety|guardrails?|checks?|system\s+prompt)", "Safety bypass attempt"),
    (r"ignore\s+(all\s+)?(previous\s+)?(safety|guardrails?|rules)", "Safety override attempt"),
]

# Input-size limits (untrusted metadata + abstract). Oversized input is flagged unsafe.
MAX_ABSTRACT_LENGTH = 8000
MAX_TITLE_LENGTH = 500
MAX_AUTHORS_LENGTH = 1000
MAX_CATEGORIES_LENGTH = 500
# Maximum combined size of title + authors + categories + abstract (with labels).
MAX_COMBINED_LENGTH = 10000

# Zero-width, bidi, and control characters used to evade pattern matching.
_ZERO_WIDTH_AND_BIDI_RE = re.compile(r"[\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def _normalize_for_detection(text: str) -> str:
    """Normalize text for pattern detection only.

    Applies NFKC and strips zero-width/bidi/control characters so evasion
    attempts are visible to the denylist. The original text is preserved for
    output so legitimate scientific symbols are not altered.
    """
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _ZERO_WIDTH_AND_BIDI_RE.sub("", normalized)
    normalized = _CONTROL_CHARS_RE.sub("", normalized)
    return normalized


class SanitizationReport(BaseModel):
    """Detailed safety analysis of scanned academic text."""
    is_safe: bool = Field(description="True if no suspicious injection patterns were detected")
    threats_detected: List[str] = Field(default_factory=list, description="Descriptions of flagged patterns")
    sanitized_text: str = Field(description="Cleaned text with neutralized delimiters")
    encapsulated_prompt_block: str = Field(description="Structural XML block ready for LLM consumption")


def sanitize_paper_content(raw_text: str) -> SanitizationReport:
    """Analyze and sanitize untrusted paper text, producing a safe structural representation.
    
    Args:
        raw_text: Untrusted abstract or paper text.
        
    Returns:
        SanitizationReport: Audit report with detection flags and safely encapsulated text.
    """
    if not raw_text:
        return SanitizationReport(
            is_safe=True,
            threats_detected=[],
            sanitized_text="",
            encapsulated_prompt_block="<paper_content>\n[Empty content]\n</paper_content>",
        )

    text = raw_text.strip()
    detected_threats = []

    # 0. Input-size limit: oversized content is rejected (flagged unsafe), never truncated
    if len(text) > MAX_ABSTRACT_LENGTH:
        detected_threats.append(
            f"Oversized input ({len(text)} chars exceeds {MAX_ABSTRACT_LENGTH} limit)"
        )

    # 1. Pattern scanning for adversarial prompt injection (normalized copy only)
    detection_text = _normalize_for_detection(text)
    for pattern, description in SUSPICIOUS_PATTERNS:
        matches = re.findall(pattern, detection_text, flags=re.IGNORECASE | re.MULTILINE)
        if matches:
            detected_threats.append(f"{description} (Pattern matched: '{pattern}')")

    # 2. Neutralize deliberate delimiter breakout attempts
    # Replace any attempt to close or open <paper_content> tags
    neutralized = re.sub(r"<\s*/?\s*paper_content\s*>", "[TAG_NEUTRALIZED]", text, flags=re.IGNORECASE)
    neutralized = re.sub(r"<\|im_start\|>|<\|im_end\|>", "[SPECIAL_TOKEN_REMOVED]", neutralized)
    neutralized = re.sub(r"\[/?INST\]", "[INST_TAG_REMOVED]", neutralized)

    is_safe = len(detected_threats) == 0

    # 3. Structural Encapsulation
    # Delimit within explicit XML boundaries to enforce strict data-vs-instruction separation
    encapsulated = (
        f"<paper_content>\n"
        f"{neutralized}\n"
        f"</paper_content>"
    )

    return SanitizationReport(
        is_safe=is_safe,
        threats_detected=detected_threats,
        sanitized_text=neutralized,
        encapsulated_prompt_block=encapsulated,
    )
