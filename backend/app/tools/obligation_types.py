"""Canonical semantic obligation types, alias normalization, and numeric quote verification.

All checks are deterministic, Python-based, and independent of any sample contract,
company names, clause numbers, or hardcoded playbook rule IDs.
"""

from enum import Enum
import re
from typing import Dict, List, Optional, Tuple


class ObligationType(str, Enum):
    INITIAL_CONTRACT_TERM = "INITIAL_CONTRACT_TERM"
    RENEWAL_TERM_DURATION = "RENEWAL_TERM_DURATION"
    NON_RENEWAL_NOTICE_PERIOD = "NON_RENEWAL_NOTICE_PERIOD"
    TERMINATION_FOR_CONVENIENCE_NOTICE = "TERMINATION_FOR_CONVENIENCE_NOTICE"
    TERMINATION_FOR_CAUSE_NOTICE = "TERMINATION_FOR_CAUSE_NOTICE"
    PAYMENT_DUE_PERIOD = "PAYMENT_DUE_PERIOD"
    LATE_PAYMENT_INTEREST = "LATE_PAYMENT_INTEREST"
    LIABILITY_CAP_FEE_PERIOD = "LIABILITY_CAP_FEE_PERIOD"
    LIABILITY_EXCLUSION = "LIABILITY_EXCLUSION"
    INDEMNIFICATION_OBLIGATION = "INDEMNIFICATION_OBLIGATION"
    DATA_OWNERSHIP = "DATA_OWNERSHIP"
    DATA_USAGE_RIGHTS = "DATA_USAGE_RIGHTS"
    GOVERNING_LAW = "GOVERNING_LAW"
    JURISDICTION = "JURISDICTION"
    PENALTY_FREE_CANCELLATION = "PENALTY_FREE_CANCELLATION"
    CONFIDENTIALITY_PERIOD = "CONFIDENTIALITY_PERIOD"
    UNKNOWN = "UNKNOWN"


_CANONICAL_SET = {t.value for t in ObligationType}

# Direct normalized alias -> canonical ObligationType mapping.
_EXACT_ALIASES: Dict[str, ObligationType] = {
    # Initial term
    "initial_term": ObligationType.INITIAL_CONTRACT_TERM,
    "initial_contract_term": ObligationType.INITIAL_CONTRACT_TERM,
    "initial_duration": ObligationType.INITIAL_CONTRACT_TERM,
    "agreement_duration": ObligationType.INITIAL_CONTRACT_TERM,
    "contract_term": ObligationType.INITIAL_CONTRACT_TERM,
    "contract_duration": ObligationType.INITIAL_CONTRACT_TERM,
    "term_duration": ObligationType.INITIAL_CONTRACT_TERM,
    "base_term": ObligationType.INITIAL_CONTRACT_TERM,
    # Renewal duration
    "renewal_term": ObligationType.RENEWAL_TERM_DURATION,
    "renewal_duration": ObligationType.RENEWAL_TERM_DURATION,
    "renewal_term_duration": ObligationType.RENEWAL_TERM_DURATION,
    "auto_renewal_duration": ObligationType.RENEWAL_TERM_DURATION,
    "auto_renewal_term": ObligationType.RENEWAL_TERM_DURATION,
    "successive_term": ObligationType.RENEWAL_TERM_DURATION,
    "extension_term": ObligationType.RENEWAL_TERM_DURATION,
    # Non-renewal notice
    "non_renewal_notice": ObligationType.NON_RENEWAL_NOTICE_PERIOD,
    "non_renewal_notice_period": ObligationType.NON_RENEWAL_NOTICE_PERIOD,
    "auto_renewal_notice": ObligationType.NON_RENEWAL_NOTICE_PERIOD,
    "auto_renewal_notice_period": ObligationType.NON_RENEWAL_NOTICE_PERIOD,
    "renewal_notice": ObligationType.NON_RENEWAL_NOTICE_PERIOD,
    "renewal_notice_period": ObligationType.NON_RENEWAL_NOTICE_PERIOD,
    "notice_of_non_renewal": ObligationType.NON_RENEWAL_NOTICE_PERIOD,
    "opt_out_notice": ObligationType.NON_RENEWAL_NOTICE_PERIOD,
    # Termination for convenience
    "termination_for_convenience": ObligationType.TERMINATION_FOR_CONVENIENCE_NOTICE,
    "termination_for_convenience_notice": ObligationType.TERMINATION_FOR_CONVENIENCE_NOTICE,
    "termination_convenience_notice": ObligationType.TERMINATION_FOR_CONVENIENCE_NOTICE,
    "convenience_termination_notice": ObligationType.TERMINATION_FOR_CONVENIENCE_NOTICE,
    "tfc_notice": ObligationType.TERMINATION_FOR_CONVENIENCE_NOTICE,
    # Termination for cause
    "termination_for_cause": ObligationType.TERMINATION_FOR_CAUSE_NOTICE,
    "termination_for_cause_notice": ObligationType.TERMINATION_FOR_CAUSE_NOTICE,
    "termination_cause_notice": ObligationType.TERMINATION_FOR_CAUSE_NOTICE,
    "cure_period": ObligationType.TERMINATION_FOR_CAUSE_NOTICE,
    # Payment
    "payment_terms": ObligationType.PAYMENT_DUE_PERIOD,
    "payment_term": ObligationType.PAYMENT_DUE_PERIOD,
    "payment_due": ObligationType.PAYMENT_DUE_PERIOD,
    "payment_due_period": ObligationType.PAYMENT_DUE_PERIOD,
    "payment_net_terms": ObligationType.PAYMENT_DUE_PERIOD,
    "payment_period": ObligationType.PAYMENT_DUE_PERIOD,
    "invoice_payment_period": ObligationType.PAYMENT_DUE_PERIOD,
    "net_payment_days": ObligationType.PAYMENT_DUE_PERIOD,
    "net_terms": ObligationType.PAYMENT_DUE_PERIOD,
    # Late payment interest
    "late_payment_interest": ObligationType.LATE_PAYMENT_INTEREST,
    "late_fee": ObligationType.LATE_PAYMENT_INTEREST,
    "late_interest": ObligationType.LATE_PAYMENT_INTEREST,
    "interest_rate": ObligationType.LATE_PAYMENT_INTEREST,
    "overdue_interest": ObligationType.LATE_PAYMENT_INTEREST,
    # Liability
    "liability_cap": ObligationType.LIABILITY_CAP_FEE_PERIOD,
    "liability_cap_period": ObligationType.LIABILITY_CAP_FEE_PERIOD,
    "liability_cap_fees_period": ObligationType.LIABILITY_CAP_FEE_PERIOD,
    "liability_cap_fee_period": ObligationType.LIABILITY_CAP_FEE_PERIOD,
    "cap_on_liability": ObligationType.LIABILITY_CAP_FEE_PERIOD,
    "limitation_of_liability": ObligationType.LIABILITY_CAP_FEE_PERIOD,
    "liability_limit": ObligationType.LIABILITY_CAP_FEE_PERIOD,
    "liability_exclusion": ObligationType.LIABILITY_EXCLUSION,
    "consequential_damages_exclusion": ObligationType.LIABILITY_EXCLUSION,
    "damages_exclusion": ObligationType.LIABILITY_EXCLUSION,
    "indirect_damages_exclusion": ObligationType.LIABILITY_EXCLUSION,
    # Indemnification
    "indemnification": ObligationType.INDEMNIFICATION_OBLIGATION,
    "indemnification_obligation": ObligationType.INDEMNIFICATION_OBLIGATION,
    "indemnity": ObligationType.INDEMNIFICATION_OBLIGATION,
    "indemnification_mutuality": ObligationType.INDEMNIFICATION_OBLIGATION,
    # Data
    "data_ownership": ObligationType.DATA_OWNERSHIP,
    "ip_ownership": ObligationType.DATA_OWNERSHIP,
    "ownership_of_data": ObligationType.DATA_OWNERSHIP,
    "data_usage": ObligationType.DATA_USAGE_RIGHTS,
    "data_usage_rights": ObligationType.DATA_USAGE_RIGHTS,
    "data_use": ObligationType.DATA_USAGE_RIGHTS,
    "secondary_data_use": ObligationType.DATA_USAGE_RIGHTS,
    "data_license": ObligationType.DATA_USAGE_RIGHTS,
    # Governing law / Jurisdiction
    "governing_law": ObligationType.GOVERNING_LAW,
    "choice_of_law": ObligationType.GOVERNING_LAW,
    "applicable_law": ObligationType.GOVERNING_LAW,
    "jurisdiction": ObligationType.JURISDICTION,
    "venue": ObligationType.JURISDICTION,
    "exclusive_jurisdiction": ObligationType.JURISDICTION,
    "forum": ObligationType.JURISDICTION,
    # Cancellation without penalty
    "penalty_free_cancellation": ObligationType.PENALTY_FREE_CANCELLATION,
    "cancellation_without_penalty": ObligationType.PENALTY_FREE_CANCELLATION,
    "cancellable_without_penalty": ObligationType.PENALTY_FREE_CANCELLATION,
    "cancellation_penalty": ObligationType.PENALTY_FREE_CANCELLATION,
    "renewal_cancellation": ObligationType.PENALTY_FREE_CANCELLATION,
    # Confidentiality
    "confidentiality_period": ObligationType.CONFIDENTIALITY_PERIOD,
    "confidentiality_duration": ObligationType.CONFIDENTIALITY_PERIOD,
    "nda_duration": ObligationType.CONFIDENTIALITY_PERIOD,
    "survival_period": ObligationType.CONFIDENTIALITY_PERIOD,
}


def _slugify(text: Optional[str]) -> str:
    if not text:
        return ""
    return re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")


def _classify_from_text(text: str) -> Optional[ObligationType]:
    """Infer canonical obligation type from descriptive context/action text."""
    t = text.lower()
    if not t.strip():
        return None

    # Notice periods FIRST (never collapse notices into durations!)
    if any(p in t for p in ("non-renewal", "non renewal", "non_renewal", "opt-out", "opt out", "prevent renewal")):
        if "notice" in t or "prior" in t:
            return ObligationType.NON_RENEWAL_NOTICE_PERIOD
    if ("auto" in t and "renew" in t) and ("notice" in t or "prior" in t):
        return ObligationType.NON_RENEWAL_NOTICE_PERIOD
    if "renewal" in t and "notice" in t:
        return ObligationType.NON_RENEWAL_NOTICE_PERIOD

    if ("termination" in t or "terminate" in t) and "convenience" in t:
        return ObligationType.TERMINATION_FOR_CONVENIENCE_NOTICE
    if ("termination" in t or "terminate" in t) and ("cause" in t or "breach" in t or "cure" in t):
        return ObligationType.TERMINATION_FOR_CAUSE_NOTICE

    if any(p in t for p in ("without penalty", "penalty-free", "penalty free", "cancellation penalty", "cancellable")):
        return ObligationType.PENALTY_FREE_CANCELLATION

    # Term durations
    if any(p in t for p in ("successive", "renewal term", "renewal duration", "auto-renew for", "renewing for")):
        if "notice" not in t:
            return ObligationType.RENEWAL_TERM_DURATION
    if any(p in t for p in ("initial term", "initial duration", "term of this agreement", "agreement duration")):
        if "notice" not in t:
            return ObligationType.INITIAL_CONTRACT_TERM

    # Payment & late interest
    if any(p in t for p in ("late payment", "interest", "overdue", "late fee")):
        return ObligationType.LATE_PAYMENT_INTEREST
    if any(p in t for p in ("net ", "invoiced", "payment term", "payment due", "pay all", "within ")) and any(
        w in t for w in ("pay", "invoice", "net", "receipt")
    ):
        return ObligationType.PAYMENT_DUE_PERIOD

    # Liability
    if any(p in t for p in ("indirect", "incidental", "consequential", "punitive", "special damages")):
        return ObligationType.LIABILITY_EXCLUSION
    if any(
        p in t
        for p in (
            "total liability",
            "liability cap",
            "cap liability",
            "limitation of liability",
            "shall not exceed",
            "fees paid",
            "preceding the claim",
        )
    ):
        return ObligationType.LIABILITY_CAP_FEE_PERIOD

    # Indemnification
    if "indemnif" in t or "hold harmless" in t:
        return ObligationType.INDEMNIFICATION_OBLIGATION

    # Data
    if any(p in t for p in ("improve its product", "secondary use", "aggregate", "use such data", "data usage", "derivative")):
        if "owned by" not in t and "property of" not in t:
            return ObligationType.DATA_USAGE_RIGHTS
    if any(p in t for p in ("owned by", "property of", "data ownership", "remains the property")):
        return ObligationType.DATA_OWNERSHIP
    if "use" in t and "data" in t and "improve" in t:
        return ObligationType.DATA_USAGE_RIGHTS

    # Law & jurisdiction
    if any(p in t for p in ("exclusive jurisdiction", "courts located", "venue", "forum")):
        if "governed by" not in t:
            return ObligationType.JURISDICTION
    if any(p in t for p in ("governed by", "governing law", "construed in accordance", "choice of law")):
        return ObligationType.GOVERNING_LAW
    if "jurisdiction" in t:
        return ObligationType.JURISDICTION

    # Confidentiality period
    if "confidential" in t and any(w in t for w in ("year", "month", "day", "period", "survive", "duration")):
        return ObligationType.CONFIDENTIALITY_PERIOD

    return None


def normalize_obligation_type(
    raw_type: Optional[str],
    *,
    comparison_context: Optional[str] = None,
    action: Optional[str] = None,
    source_quote: Optional[str] = None,
    category: Optional[str] = None,
) -> ObligationType:
    """Normalize LLM-emitted obligation_type / context into a canonical ObligationType.

    Prioritizes explicit canonical values and exact aliases, then cross-checks
    ambiguous labels (like 'general', 'notice', 'duration', 'auto_renewal') against
    comparison_context, action, and source_quote.
    """
    if raw_type:
        upper = raw_type.strip().upper().replace("-", "_").replace(" ", "_")
        if upper in _CANONICAL_SET and upper != ObligationType.UNKNOWN.value:
            return ObligationType(upper)
        slug = _slugify(raw_type)
        if slug in _EXACT_ALIASES:
            return _EXACT_ALIASES[slug]

    ctx_slug = _slugify(comparison_context)
    if ctx_slug in _EXACT_ALIASES:
        return _EXACT_ALIASES[ctx_slug]

    # Disambiguate combined context cues (e.g. comparison_context + action + raw_type + quote)
    for snippet in (
        f"{raw_type or ''} {comparison_context or ''}",
        action or "",
        source_quote or "",
        category or "",
    ):
        inferred = _classify_from_text(snippet)
        if inferred is not None:
            return inferred

    return ObligationType.UNKNOWN


# ---------------------------------------------------------------------------
# Independent Python numerical verification & word-to-number parsing
# ---------------------------------------------------------------------------

_ONES: Dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS: Dict[str, int] = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

_NUMBER_WORD_PATTERN = (
    r"(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
    r"(?:[\s-]+(?:one|two|three|four|five|six|seven|eight|nine))?"
    r"|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)"
)

_UNIT_WORD_PATTERN = (
    r"(business\s+days?|calendar\s+days?|working\s+days?|days?|weeks?|months?|years?|hours?|%|percent)"
)


def parse_word_number(phrase: str) -> Optional[int]:
    """Parse English cardinal number words from zero through ninety-nine."""
    cleaned = re.sub(r"[\s-]+", " ", phrase.strip().lower())
    if not cleaned:
        return None
    if cleaned in _ONES:
        return _ONES[cleaned]
    if cleaned in _TENS:
        return _TENS[cleaned]
    parts = cleaned.split(" ")
    if len(parts) == 2 and parts[0] in _TENS and parts[1] in _ONES and _ONES[parts[1]] < 10:
        return _TENS[parts[0]] + _ONES[parts[1]]
    return None


def _normalize_extracted_unit(unit_raw: str) -> str:
    u = re.sub(r"\s+", " ", unit_raw.strip().lower())
    if u in ("business day", "business days", "working day", "working days"):
        return "business_days"
    if u in ("calendar day", "calendar days"):
        return "calendar_days"
    if u in ("day", "days"):
        return "days"
    if u in ("week", "weeks"):
        return "weeks"
    if u in ("month", "months"):
        return "months"
    if u in ("year", "years"):
        return "years"
    if u in ("hour", "hours"):
        return "hours"
    if u in ("%", "percent"):
        return "percent"
    return u


def _singular_family(unit: Optional[str]) -> Optional[str]:
    if not unit:
        return None
    u = _normalize_extracted_unit(unit)
    return u


def extract_quantities_from_text(text: str) -> Dict[str, object]:
    """Extract explicit quantities and detect word-vs-digit contradictions in text.

    Supports:
    - "30 days", "30 days' written notice", "within 45 days of receipt"
    - "thirty days", "twenty-four months"
    - "thirty (30) days", "twelve (12) months", "three (3) months"
    - "Net 30", "net-45"
    - Flags contradictions like "thirty (15) days" without guessing.
    """
    quantities: List[Dict[str, object]] = []
    conflicts: List[str] = []
    consumed_spans: List[Tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in consumed_spans)

    # 1. Combined word + parenthetical digit: "thirty (30) days", "twelve (12) months"
    combo_rx = re.compile(
        rf"\b({_NUMBER_WORD_PATTERN})\s*\(\s*(\d+(?:\.\d+)?)\s*\)\s*{_UNIT_WORD_PATTERN}\b",
        re.IGNORECASE,
    )
    for m in combo_rx.finditer(text):
        word_val = parse_word_number(m.group(1))
        digit_raw = float(m.group(2))
        digit_val: object = int(digit_raw) if digit_raw.is_integer() else digit_raw
        unit = _normalize_extracted_unit(m.group(3))
        consumed_spans.append((m.start(), m.end()))
        if word_val is not None and float(word_val) != float(digit_raw):
            conflicts.append(
                f"Conflicting word and digit in '{m.group(0)}': "
                f"word={word_val} vs digit={digit_val} ({unit})."
            )
            quantities.append(
                {
                    "value": digit_val,
                    "word_value": word_val,
                    "unit": unit,
                    "raw": m.group(0),
                    "start": m.start(),
                    "end": m.end(),
                    "conflict": True,
                }
            )
        else:
            quantities.append(
                {
                    "value": digit_val,
                    "unit": unit,
                    "raw": m.group(0),
                    "start": m.start(),
                    "end": m.end(),
                    "conflict": False,
                }
            )

    # 2. "Net 30" / "Net-45" payment notation
    net_rx = re.compile(r"\bnet[\s-]+(\d+)\b", re.IGNORECASE)
    for m in net_rx.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        val = int(m.group(1))
        consumed_spans.append((m.start(), m.end()))
        quantities.append(
            {
                "value": val,
                "unit": "days",
                "raw": m.group(0),
                "start": m.start(),
                "end": m.end(),
                "conflict": False,
            }
        )

    # 3. Digit + unit: "30 days", "12-month", "2%", "45 days of receipt"
    digit_rx = re.compile(
        rf"\b(\d+(?:\.\d+)?)[\s-]*{_UNIT_WORD_PATTERN}",
        re.IGNORECASE,
    )
    for m in digit_rx.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        raw_num = float(m.group(1))
        val = int(raw_num) if raw_num.is_integer() else raw_num
        unit = _normalize_extracted_unit(m.group(2))
        consumed_spans.append((m.start(), m.end()))
        quantities.append(
            {
                "value": val,
                "unit": unit,
                "raw": m.group(0),
                "start": m.start(),
                "end": m.end(),
                "conflict": False,
            }
        )

    # 4. Word-only number + unit: "thirty days", "twelve months"
    word_rx = re.compile(
        rf"\b({_NUMBER_WORD_PATTERN})[\s-]+{_UNIT_WORD_PATTERN}\b",
        re.IGNORECASE,
    )
    for m in word_rx.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        val = parse_word_number(m.group(1))
        if val is None:
            continue
        unit = _normalize_extracted_unit(m.group(2))
        consumed_spans.append((m.start(), m.end()))
        quantities.append(
            {
                "value": val,
                "unit": unit,
                "raw": m.group(0),
                "start": m.start(),
                "end": m.end(),
                "conflict": False,
            }
        )

    return {
        "quantities": quantities,
        "conflicts": conflicts,
        "has_explicit_number": len(quantities) > 0,
    }


_NON_PHYSICAL_UNIT_LABELS = {
    "fee_reference_period",
    "reference_period",
    "notice_period",
    "duration",
    "term",
    "period",
    "time_period",
    "payment_period",
    "liability_period",
}


def normalize_measurement_unit(
    unit: Optional[str],
    source_quote: Optional[str],
    value: object,
) -> Optional[str]:
    """Separate obligation category metadata from physical measurement units.

    If `unit` is a semantic category label (like `fee_reference_period`) or empty,
    recover the physical unit (`months`, `days`, `years`, etc.) ONLY when the
    verified source quotation explicitly supports that exact value and unit.
    Never invent or silently convert incompatible units.
    """
    raw = (unit or "").strip().lower().replace(" ", "_")
    if raw and raw not in _NON_PHYSICAL_UNIT_LABELS:
        return unit

    if not source_quote or not isinstance(value, (int, float)) or isinstance(value, bool):
        return unit

    parsed = extract_quantities_from_text(source_quote)
    quantities: List[Dict[str, object]] = parsed["quantities"]  # type: ignore[assignment]
    if parsed["conflicts"]:
        return unit

    matching = [q for q in quantities if float(q["value"]) == float(value)]  # type: ignore[arg-type]
    distinct_units = {str(q["unit"]) for q in matching if q.get("unit")}
    if len(distinct_units) == 1:
        return next(iter(distinct_units))
    return unit


def verify_numeric_value_in_quote(
    value: object,
    unit: Optional[str],
    source_quote: Optional[str],
) -> Dict[str, object]:
    """Independently verify that an extracted numeric value & unit appear in source_quote."""
    if not source_quote or not source_quote.strip():
        return {
            "verified": False,
            "conflict": False,
            "conflict_detail": None,
            "reason": "No source quotation supplied for numerical verification.",
            "quantities": [],
        }

    parsed = extract_quantities_from_text(source_quote)
    quantities: List[Dict[str, object]] = parsed["quantities"]  # type: ignore[assignment]
    conflicts: List[str] = parsed["conflicts"]  # type: ignore[assignment]

    if conflicts:
        return {
            "verified": False,
            "conflict": True,
            "conflict_detail": " ".join(conflicts),
            "reason": "Source quotation contains conflicting word and digit quantities.",
            "quantities": quantities,
        }

    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return {
            "verified": True,
            "conflict": False,
            "conflict_detail": None,
            "reason": "Non-numeric obligation; no numeric quote check required.",
            "quantities": quantities,
        }

    if not quantities:
        return {
            "verified": False,
            "conflict": False,
            "conflict_detail": None,
            "reason": (
                f"Extracted numeric value {value:g} {unit or ''} is not supported "
                "by any explicit quantity in the source quotation."
            ).strip(),
            "quantities": quantities,
        }

    target_unit = _singular_family(unit)
    for q in quantities:
        q_val = q["value"]
        q_unit = str(q["unit"])
        if float(q_val) == float(value):  # type: ignore[arg-type]
            if target_unit is None or q_unit == target_unit:
                return {
                    "verified": True,
                    "conflict": False,
                    "conflict_detail": None,
                    "reason": f"Matched quantity '{q['raw']}' in source quotation.",
                    "quantities": quantities,
                }
            # Same number, different qualifier (e.g. business_days vs days)
            return {
                "verified": False,
                "conflict": True,
                "conflict_detail": (
                    f"Extracted unit '{target_unit}' does not match source qualifier "
                    f"'{q_unit}' in '{q['raw']}' (no silent conversion permitted)."
                ),
                "reason": "Unit qualifier mismatch against source quotation.",
                "quantities": quantities,
            }

    found_summary = ", ".join(str(q["raw"]) for q in quantities)
    return {
        "verified": False,
        "conflict": False,
        "conflict_detail": None,
        "reason": (
            f"Extracted value {value:g} {unit or ''} was not found in source quotation "
            f"(found: {found_summary})."
        ).strip(),
        "quantities": quantities,
    }
