"""Source quotation verification and callable clause evidence retrieval tool."""

import re
from typing import Any, Dict, List, Optional, Tuple

from app.models.contract import ExtractedClause, ExtractedObligation


def _build_normalized_with_map(text: str) -> Tuple[str, List[int]]:
    """Collapse contiguous whitespace while mapping each normalized char back to original index."""
    norm_chars: List[str] = []
    index_map: List[int] = []
    prev_space = False
    for idx, ch in enumerate(text):
        if ch.isspace():
            if not prev_space:
                norm_chars.append(" ")
                index_map.append(idx)
                prev_space = True
        else:
            norm_chars.append(ch)
            index_map.append(idx)
            prev_space = False
    return "".join(norm_chars), index_map


def verify_source_quote(
    original_text: str,
    quote: Optional[str],
    preferred_start: Optional[int] = None,
    preferred_end: Optional[int] = None,
) -> Dict[str, Any]:
    """Verify that quote actually exists in original_text and compute true offsets.

    Never trusts offsets invented by an LLM.
    """
    if not quote or not quote.strip():
        return {
            "verified": False,
            "match_type": "EMPTY_QUOTE",
            "source_start": None,
            "source_end": None,
            "matched_text": None,
        }

    # First check exact match (preferring inside provided clause window when available).
    if (
        preferred_start is not None
        and preferred_end is not None
        and 0 <= preferred_start <= preferred_end <= len(original_text)
    ):
        window = original_text[preferred_start:preferred_end]
        pos = window.find(quote)
        if pos != -1:
            start = preferred_start + pos
            end = start + len(quote)
            return {
                "verified": True,
                "match_type": "EXACT_WINDOW",
                "source_start": start,
                "source_end": end,
                "matched_text": original_text[start:end],
            }

    exact_pos = original_text.find(quote)
    if exact_pos != -1:
        end = exact_pos + len(quote)
        return {
            "verified": True,
            "match_type": "EXACT",
            "source_start": exact_pos,
            "source_end": end,
            "matched_text": original_text[exact_pos:end],
        }

    # Fallback: whitespace-normalized case-insensitive match with exact original offset mapping.
    norm_doc, idx_map = _build_normalized_with_map(original_text)
    norm_quote = re.sub(r"\s+", " ", quote.strip())
    if len(norm_quote) < 6:
        return {
            "verified": False,
            "match_type": "UNVERIFIED",
            "source_start": None,
            "source_end": None,
            "matched_text": None,
        }

    pos = norm_doc.lower().find(norm_quote.lower())
    if pos != -1:
        start_orig = idx_map[pos]
        end_norm_idx = pos + len(norm_quote) - 1
        end_orig = idx_map[end_norm_idx] + 1 if end_norm_idx < len(idx_map) else len(original_text)
        return {
            "verified": True,
            "match_type": "NORMALIZED_WHITESPACE",
            "source_start": start_orig,
            "source_end": end_orig,
            "matched_text": original_text[start_orig:end_orig],
        }

    return {
        "verified": False,
        "match_type": "UNVERIFIED",
        "source_start": None,
        "source_end": None,
        "matched_text": None,
    }


def get_clause_evidence(
    original_text: str,
    clauses_by_id: Dict[str, ExtractedClause],
    obligations_by_id: Dict[str, ExtractedObligation],
    *,
    clause_ids: Optional[List[str]] = None,
    obligation_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Callable tool retrieving exact verified evidence strictly from the active document."""
    clause_results: List[Dict[str, Any]] = []
    obligation_results: List[Dict[str, Any]] = []

    for cid in clause_ids or []:
        clause = clauses_by_id.get(cid)
        if clause is None:
            clause_results.append(
                {
                    "clause_id": cid,
                    "found": False,
                    "message": f"Clause '{cid}' not found in the active document.",
                }
            )
            continue
        clause_results.append(
            {
                "clause_id": clause.clause_id,
                "found": True,
                "section_number": clause.section_number,
                "heading": clause.heading,
                "original_text": clause.original_text,
                "start_offset": clause.start_offset,
                "end_offset": clause.end_offset,
                "obligation_ids": [o.obligation_id for o in clause.obligations],
            }
        )

    for oid in obligation_ids or []:
        ob = obligations_by_id.get(oid)
        if ob is None:
            obligation_results.append(
                {
                    "obligation_id": oid,
                    "found": False,
                    "message": f"Obligation '{oid}' not found in the active document.",
                }
            )
            continue
        check = verify_source_quote(original_text, ob.source_quote)
        obligation_results.append(
            {
                "obligation_id": ob.obligation_id,
                "clause_id": ob.clause_id,
                "found": True,
                "source_quote": ob.source_quote,
                "verified": check["verified"],
                "match_type": check["match_type"],
                "source_start": check["source_start"],
                "source_end": check["source_end"],
                "value": ob.value,
                "unit": ob.unit,
                "numeric_conflict": ob.numeric_conflict,
            }
        )

    return {
        "clauses": clause_results,
        "obligations": obligation_results,
        "verified_obligation_count": sum(
            1 for item in obligation_results if item.get("verified") is True
        ),
    }
