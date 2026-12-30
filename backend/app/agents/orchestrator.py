"""Gemini native function-calling orchestrator with bounded rounds & strict allowlist."""

import asyncio
from dataclasses import dataclass, field
import json
from typing import Any, Dict, List, Optional, Set

from google.genai import types

from app.models.contract import ContractExtraction, ExtractedClause, ExtractedObligation
from app.models.execution import ExecutionSource, ExecutionStatus
from app.models.playbook import Playbook
from app.prompts.review import ORCHESTRATOR_PROMPT_VERSION, ORCHESTRATOR_SYSTEM_PROMPT
from app.services.llm_service import (
    GeminiService,
    LLMCallMetadata,
    LLMServiceError,
    ToolCallRecord,
)
from app.services.trace_service import TraceService
from app.tools.evidence_validator import get_clause_evidence
from app.tools.playbook_lookup import lookup_playbook_rules
from app.tools.policy_coverage import check_policy_coverage, coverage_to_tool_dict
from app.tools.rule_evaluator import evaluate_numeric_constraints

ALLOWED_TOOL_NAMES: Set[str] = {
    "lookup_playbook_rules",
    "evaluate_numeric_constraints",
    "get_clause_evidence",
    "check_policy_coverage",
}


def build_tool_declarations() -> List[types.FunctionDeclaration]:
    """Declare strictly allowlisted callable internal tools for Gemini."""
    return [
        types.FunctionDeclaration(
            name="lookup_playbook_rules",
            description=(
                "Retrieve active company playbook rules bound to this review session. "
                "Supports batch lookup by rule_ids, categories, or obligation_type."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "rule_ids": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.STRING),
                        description="Specific rule IDs such as ['R001', 'R002'].",
                    ),
                    "categories": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.STRING),
                        description="Policy categories to match.",
                    ),
                    "obligation_type": types.Schema(
                        type=types.Type.STRING,
                        description="Optional obligation type filter.",
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="evaluate_numeric_constraints",
            description=(
                "Deterministically compare previously extracted obligations against "
                "authoritative server-side playbook thresholds (gte, lte, eq, required)."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "evaluations": types.Schema(
                        type=types.Type.ARRAY,
                        description="Batch list of obligation/rule/constraint comparisons.",
                        items=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "obligation_id": types.Schema(
                                    type=types.Type.STRING,
                                    description="Extracted obligation ID such as 'C001_O01'.",
                                ),
                                "rule_id": types.Schema(
                                    type=types.Type.STRING,
                                    description="Playbook rule ID such as 'R001', 'R002', 'R006'.",
                                ),
                                "constraint_id": types.Schema(
                                    type=types.Type.STRING,
                                    description=(
                                        "Optional playbook constraint ID (e.g. 'R001_C1'), NOT a clause ID. "
                                        "Omit to evaluate all constraints for rule_id."
                                    ),
                                ),
                            },
                            required=["rule_id"],
                        ),
                    ),
                },
                required=["evaluations"],
            ),
        ),
        types.FunctionDeclaration(
            name="get_clause_evidence",
            description=(
                "Retrieve exact clause text and Python-verified source quotation offsets "
                "strictly from the active contract document."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "clause_ids": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.STRING),
                    ),
                    "obligation_ids": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.STRING),
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="check_policy_coverage",
            description=(
                "Check which active playbook rules and individual constraints have been "
                "evaluated so far and which remain unresolved."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "not_applicable_rule_ids": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.STRING),
                        description="Conditional rule IDs deemed not applicable to this contract.",
                    ),
                },
            ),
        ),
    ]


@dataclass
class OrchestrationArtifacts:
    """Verified tool outputs collected during Gemini orchestration."""

    synthesis_text: str = ""
    gemini_requested_tools: List[str] = field(default_factory=list)
    fallback_tools_used: List[str] = field(default_factory=list)
    tool_records: List[ToolCallRecord] = field(default_factory=list)
    numeric_evaluations: List[Dict[str, Any]] = field(default_factory=list)
    rejected_mappings: List[Dict[str, Any]] = field(default_factory=list)
    looked_up_rules: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    evaluated_constraints_map: Dict[str, List[str]] = field(default_factory=dict)
    evidence_snapshots: Dict[str, Any] = field(default_factory=dict)
    not_applicable_rule_ids: Set[str] = field(default_factory=set)
    rounds_executed: int = 0
    budget_exhausted: bool = False
    synthesis_failed: bool = False
    synthesis_error: Optional[str] = None
    usage: LLMCallMetadata = field(default_factory=LLMCallMetadata)


def _summarize_tool_output(tool_name: str, result: Dict[str, Any]) -> Dict[str, Any]:
    if "error" in result:
        return {"error": result.get("error"), "message": str(result.get("message", ""))[:160]}
    if tool_name == "lookup_playbook_rules":
        ids = result.get("matched_rule_ids", [])
        return {
            "status": result.get("status"),
            "matched_count": result.get("matched_count", 0),
            "matched_rule_ids": ids,
            "summary": f"Retrieved {len(ids)} applicable playbook rule(s).",
        }
    if tool_name == "evaluate_numeric_constraints":
        corrected = result.get("corrected_count", 0)
        rejected = len(result.get("rejected_mappings", []))
        return {
            "evaluated_count": result.get("evaluated_count", 0),
            "corrected_count": corrected,
            "rejected_mapping_count": rejected,
            "summary_counts": result.get("summary_counts", {}),
            "summary": (
                f"Evaluated {result.get('evaluated_count', 0)} constraint comparison(s)"
                f"{f' ({corrected} mapping(s) deterministically recovered)' if corrected else ''}."
            ),
        }
    if tool_name == "get_clause_evidence":
        clauses_n = len(result.get("clauses", []))
        obs_n = len(result.get("obligations", []))
        ver_n = result.get("verified_obligation_count", 0)
        return {
            "clauses_fetched": clauses_n,
            "obligations_fetched": obs_n,
            "verified_obligations": ver_n,
            "summary": f"Verified {ver_n}/{obs_n} obligation quote(s) across {clauses_n} clause(s).",
        }
    if tool_name == "check_policy_coverage":
        return {
            "total_active_rules": result.get("total_active_rules", 0),
            "evaluated_count": len(result.get("evaluated_rules", [])),
            "partial_count": len(result.get("partially_evaluated_rules", [])),
            "unevaluated_count": len(result.get("unevaluated_rules", [])),
            "summary": (
                f"Coverage check: {len(result.get('evaluated_rules', []))} evaluated, "
                f"{len(result.get('unevaluated_rules', []))} unevaluated."
            ),
        }
    return {"keys": list(result.keys())}


async def run_orchestration_session(
    *,
    original_text: str,
    extraction: ContractExtraction,
    playbook: Playbook,
    llm_service: GeminiService,
    trace: TraceService,
    max_rounds: int = 4,
    artifacts_out: Optional[OrchestrationArtifacts] = None,
) -> OrchestrationArtifacts:
    """Execute bounded native Gemini tool calling bound strictly to the active session.

    If `artifacts_out` is supplied, verified intermediate tool results are written into
    it progressively so callers can degrade gracefully if a later round fails.
    """
    clauses_by_id: Dict[str, ExtractedClause] = {c.clause_id: c for c in extraction.clauses}
    obligations_by_id: Dict[str, ExtractedObligation] = {
        ob.obligation_id: ob for c in extraction.clauses for ob in c.obligations
    }

    artifacts = artifacts_out if artifacts_out is not None else OrchestrationArtifacts()

    async def execute_tool(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        evt = trace.start_event(
            f"tool:{tool_name}",
            tool_name=tool_name,
            execution_source=ExecutionSource.GEMINI_REQUESTED,
            safe_input_summary={k: v for k, v in args.items() if k != "raw_text"},
        )
        artifacts.gemini_requested_tools.append(tool_name)
        trace.add_usage(tool_executions=1)

        try:
            if tool_name == "lookup_playbook_rules":
                result = lookup_playbook_rules(
                    playbook,
                    rule_ids=args.get("rule_ids"),
                    categories=args.get("categories"),
                    obligation_type=args.get("obligation_type"),
                )
                for r in result.get("rules", []):
                    artifacts.looked_up_rules[r["rule_id"]] = r
            elif tool_name == "evaluate_numeric_constraints":
                pairs = args.get("evaluations") or []
                result = evaluate_numeric_constraints(playbook, obligations_by_id, pairs)
                for rej in result.get("rejected_mappings", []):
                    artifacts.rejected_mappings.append(rej)
                    trace.record_event(
                        (
                            "obligation_mapping_recovery"
                            if rej.get("recovered")
                            else "obligation_mapping_rejected"
                        ),
                        tool_name="check_obligation_compatibility",
                        execution_source=ExecutionSource.DETERMINISTIC_VALIDATOR,
                        status=(
                            ExecutionStatus.SUCCESS
                            if rej.get("recovered")
                            else ExecutionStatus.SKIPPED
                        ),
                        safe_input_summary={
                            "rule_id": rej.get("rule_id"),
                            "constraint_id": rej.get("constraint_id"),
                            "rejected_obligation_id": rej.get("rejected_obligation_id"),
                            "rejected_obligation_type": rej.get("rejected_obligation_type"),
                        },
                        safe_output_summary={
                            "recovered": bool(rej.get("recovered")),
                            "recovered_obligation_id": rej.get("recovered_obligation_id"),
                            "candidate_obligation_ids": rej.get("candidate_obligation_ids", []),
                            "mismatch_reason": rej.get("mismatch_reason"),
                        },
                    )
                for item in result.get("results", []):
                    artifacts.numeric_evaluations.append(item)
                    rid = item.get("rule_id")
                    cid = item.get("constraint_id")
                    if (
                        rid
                        and cid
                        and item.get("comparison_result")
                        not in ("NO_RULE", "NO_CONSTRAINT", "OBLIGATION_MISMATCH")
                    ):
                        bucket = artifacts.evaluated_constraints_map.setdefault(rid.upper(), [])
                        if cid not in bucket:
                            bucket.append(cid)
            elif tool_name == "get_clause_evidence":
                result = get_clause_evidence(
                    original_text,
                    clauses_by_id,
                    obligations_by_id,
                    clause_ids=args.get("clause_ids"),
                    obligation_ids=args.get("obligation_ids"),
                )
                for c_item in result.get("clauses", []):
                    if c_item.get("found"):
                        artifacts.evidence_snapshots[c_item["clause_id"]] = c_item
            elif tool_name == "check_policy_coverage":
                na_ids = {str(x).upper() for x in (args.get("not_applicable_rule_ids") or [])}
                artifacts.not_applicable_rule_ids.update(na_ids)
                report = check_policy_coverage(
                    playbook,
                    evaluated_constraints_map=artifacts.evaluated_constraints_map,
                    not_applicable_rule_ids=artifacts.not_applicable_rule_ids,
                )
                result = coverage_to_tool_dict(report)
            else:
                raise ValueError(f"Unauthorized tool '{tool_name}'.")

            trace.complete_event(
                evt,
                status=ExecutionStatus.SUCCESS,
                safe_output_summary=_summarize_tool_output(tool_name, result),
            )
            return result
        except Exception as exc:
            trace.complete_event(
                evt,
                status=ExecutionStatus.FAILED,
                error_message=str(exc)[:250],
            )
            raise

    # Build concise rule catalogue (IDs, categories, evaluation types) — model uses tool to fetch full rules!
    rule_catalogue = [
        {
            "rule_id": r.id,
            "category": r.category,
            "evaluation_type": r.evaluation_type.value,
            "enabled": r.enabled,
            "constraint_count": len(r.constraints),
        }
        for r in playbook.rules
    ]
    compact_obligations = [
        {
            "obligation_id": ob.obligation_id,
            "clause_id": ob.clause_id,
            "category": ob.category,
            "obligation_type": ob.obligation_type,
            "subject_party": ob.subject_party,
            "beneficiary_party": ob.beneficiary_party,
            "action": ob.action,
            "value": ob.value,
            "unit": ob.unit,
            "comparison_context": ob.comparison_context,
            "numeric_conflict": ob.numeric_conflict,
            "evidence_verified": ob.evidence_verified,
        }
        for ob in obligations_by_id.values()
    ]
    compact_clauses = [
        {
            "clause_id": c.clause_id,
            "section_number": c.section_number,
            "heading": c.heading,
            "category": c.category,
            "obligation_ids": [o.obligation_id for o in c.obligations],
            "ambiguity_notes": c.ambiguity_notes,
        }
        for c in extraction.clauses
    ]

    user_prompt = (
        f"Orchestration Prompt Version: {ORCHESTRATOR_PROMPT_VERSION}\n"
        f"Contract Title: {extraction.title}\n"
        f"Parties: {json.dumps([p.model_dump() for p in extraction.parties])}\n\n"
        f"Clauses:\n{json.dumps(compact_clauses, indent=2)}\n\n"
        f"Extracted Obligations:\n{json.dumps(compact_obligations, indent=2)}\n\n"
        f"Active Playbook Rule Catalogue (call lookup_playbook_rules to fetch full rules & thresholds):\n"
        f"{json.dumps(rule_catalogue, indent=2)}\n\n"
        "Use the provided tools in batched calls to look up active rules, evaluate all matching "
        "numeric/required constraints, verify clause evidence, and check policy coverage."
    )

    session_evt = trace.start_event(
        "gemini_tool_orchestration",
        tool_name="execute_tool_calling_session",
        execution_source=ExecutionSource.ORCHESTRATOR,
        safe_input_summary={
            "max_rounds": max_rounds,
            "obligation_count": len(compact_obligations),
            "rule_count": len(rule_catalogue),
        },
    )

    session_completed = False
    try:
        session = await llm_service.execute_tool_calling_session(
            system_instruction=ORCHESTRATOR_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            function_declarations=build_tool_declarations(),
            allowed_tools=ALLOWED_TOOL_NAMES,
            tool_executor=execute_tool,
            max_rounds=max_rounds,
            temperature=0.0,
        )

        artifacts.synthesis_text = session.final_text
        artifacts.tool_records = session.tool_calls
        artifacts.rounds_executed = session.rounds_executed
        artifacts.budget_exhausted = session.budget_exhausted
        artifacts.usage = session.usage

        trace.add_usage(
            model_name=session.usage.model_name,
            input_tokens=session.usage.input_tokens,
            output_tokens=session.usage.output_tokens,
            total_tokens=session.usage.total_tokens,
            api_requests=session.usage.api_request_count,
        )

        trace.complete_event(
            session_evt,
            status=ExecutionStatus.SUCCESS,
            safe_output_summary={
                "rounds_executed": session.rounds_executed,
                "budget_exhausted": session.budget_exhausted,
                "gemini_tool_calls": len(artifacts.gemini_requested_tools),
                "tools_invoked": sorted(set(artifacts.gemini_requested_tools)),
            },
            retry_count=session.usage.retry_count,
        )
        session_completed = True
    except LLMServiceError as err:
        safe_err = f"[{err.code.value}] {err.message}"
        has_verified_tool_results = bool(
            artifacts.looked_up_rules or artifacts.numeric_evaluations
        )
        trace.complete_event(
            session_evt,
            status=ExecutionStatus.FAILED,
            safe_output_summary={
                "partial_tool_calls_completed": len(artifacts.gemini_requested_tools),
                "tools_invoked": sorted(set(artifacts.gemini_requested_tools)),
                "numeric_evaluations_preserved": len(artifacts.numeric_evaluations),
                "optional_synthesis_failed": has_verified_tool_results,
            },
            error_message=safe_err,
            retry_count=err.retry_count,
        )
        session_completed = True
        # If native Gemini tool calls already completed successfully and only the optional
        # natural-language synthesis turn failed, preserve verified artifacts and continue
        # to independent semantic review (which may route to Groq fallback if needed).
        if has_verified_tool_results:
            artifacts.synthesis_failed = True
            artifacts.synthesis_error = safe_err
            trace.record_event(
                "tool_orchestration_synthesis_failed",
                tool_name="execute_tool_calling_session",
                execution_source=ExecutionSource.ORCHESTRATOR,
                status=ExecutionStatus.FAILED,
                safe_output_summary={
                    "numeric_evaluations_preserved": len(artifacts.numeric_evaluations),
                    "looked_up_rules_preserved": len(artifacts.looked_up_rules),
                    "tools_invoked": sorted(set(artifacts.gemini_requested_tools)),
                },
                error_message=(
                    f"Optional post-tool synthesis failed ({safe_err}); "
                    "continuing semantic review with verified tool artifacts."
                ),
            )
            return artifacts
        raise
    except asyncio.CancelledError:
        trace.complete_event(
            session_evt,
            status=ExecutionStatus.FAILED,
            safe_output_summary={
                "partial_tool_calls_completed": len(artifacts.gemini_requested_tools),
                "tools_invoked": sorted(set(artifacts.gemini_requested_tools)),
                "numeric_evaluations_preserved": len(artifacts.numeric_evaluations),
            },
            error_message="Orchestration session was cancelled.",
        )
        session_completed = True
        raise
    except Exception as exc:
        trace.complete_event(
            session_evt,
            status=ExecutionStatus.FAILED,
            safe_output_summary={
                "partial_tool_calls_completed": len(artifacts.gemini_requested_tools),
                "tools_invoked": sorted(set(artifacts.gemini_requested_tools)),
                "numeric_evaluations_preserved": len(artifacts.numeric_evaluations),
            },
            error_message=f"Orchestration failed ({type(exc).__name__}).",
        )
        session_completed = True
        raise
    finally:
        if not session_completed:
            trace.complete_event(
                session_evt,
                status=ExecutionStatus.FAILED,
                error_message="Orchestration session exited without completion.",
            )

    # Reliability check: if Gemini failed to look up active playbook rules, record explicitly as FALLBACK.
    if not artifacts.looked_up_rules:
        fb_evt = trace.start_event(
            "fallback_playbook_lookup",
            tool_name="lookup_playbook_rules",
            execution_source=ExecutionSource.FALLBACK,
            safe_input_summary={"reason": "Gemini did not invoke lookup_playbook_rules during tool session."},
        )
        fb_result = lookup_playbook_rules(playbook)
        for r in fb_result.get("rules", []):
            artifacts.looked_up_rules[r["rule_id"]] = r
        artifacts.fallback_tools_used.append("lookup_playbook_rules")
        trace.complete_event(
            fb_evt,
            status=ExecutionStatus.SUCCESS,
            safe_output_summary=_summarize_tool_output("lookup_playbook_rules", fb_result),
        )

    return artifacts
