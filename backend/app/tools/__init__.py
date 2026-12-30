"""Callable tools for the ClauseLens AI review pipeline."""

from .document_parser import (
    DocumentParseError,
    parse_text_document,
    parse_uploaded_file,
    segment_contract_text,
)
from .evidence_validator import get_clause_evidence, verify_source_quote
from .playbook_lookup import lookup_playbook_rules
from .policy_coverage import check_policy_coverage, coverage_to_tool_dict
from .redline_validator import resolve_target_span, validate_redline
from .rule_evaluator import evaluate_numeric_constraints, evaluate_single_constraint
from .uncertainty_engine import apply_uncertainty_gates

__all__ = [
    "DocumentParseError",
    "apply_uncertainty_gates",
    "check_policy_coverage",
    "coverage_to_tool_dict",
    "evaluate_numeric_constraints",
    "evaluate_single_constraint",
    "get_clause_evidence",
    "lookup_playbook_rules",
    "parse_text_document",
    "parse_uploaded_file",
    "resolve_target_span",
    "segment_contract_text",
    "validate_redline",
    "verify_source_quote",
]
