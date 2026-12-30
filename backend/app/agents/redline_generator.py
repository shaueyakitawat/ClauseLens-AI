"""Initial replacement language validator and helper (expanded in Phase 3)."""

import re
from typing import Optional

from app.models.finding import Finding, FindingStatus, ValidationCheckResult
from app.tools.evidence_validator import verify_source_quote

_VAGUE_ADVICE_PATTERNS = (
    re.compile(r"^\s*consider\s+", re.IGNORECASE),
    re.compile(r"^\s*you\s+should\s+", re.IGNORECASE),
    re.compile(r"^\s*we\s+recommend\s+", re.IGNORECASE),
    re.compile(r"^\s*please\s+review\s+", re.IGNORECASE),
    re.compile(r"^\s*negotiate\s+", re.IGNORECASE),
)


def validate_initial_redline(
    finding: Finding,
    original_document_text: str,
) -> Finding:
    """Validate basic replacement language hygiene without auto-applying edits.

    Ensures:
    - Vague advice is stripped from suggested_replacement (moved to suggested_action).
    - Non-missing replacement targets actually exist in the original contract.
    """
    replacement = (finding.suggested_replacement or "").strip()
    if not replacement:
        finding.suggested_replacement = None
        return finding

    if any(pat.search(replacement) for pat in _VAGUE_ADVICE_PATTERNS):
        if not finding.suggested_action:
            finding.suggested_action = replacement
        finding.suggested_replacement = None
        finding.validation_results.append(
            ValidationCheckResult(
                check_name="redline_prose_check",
                passed=False,
                message="Rejected non-contractual advisory wording as replacement prose.",
            )
        )
        return finding

    target: Optional[str] = finding.replacement_target
    if finding.finding_status != FindingStatus.MISSING_CLAUSE and target:
        check = verify_source_quote(original_document_text, target)
        if check["verified"]:
            finding.replacement_target = check["matched_text"]
            finding.validation_results.append(
                ValidationCheckResult(
                    check_name="redline_target_verified",
                    passed=True,
                    message=(
                        f"Replacement target verified at offsets "
                        f"{check['source_start']}-{check['source_end']}."
                    ),
                )
            )
        else:
            finding.validation_results.append(
                ValidationCheckResult(
                    check_name="redline_target_verified",
                    passed=False,
                    message="Replacement target could not be matched verbatim in the original contract.",
                )
            )
    elif finding.finding_status != FindingStatus.MISSING_CLAUSE and finding.source_quote:
        finding.replacement_target = finding.source_quote

    return finding
