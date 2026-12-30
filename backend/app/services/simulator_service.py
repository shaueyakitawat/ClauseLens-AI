"""Deterministic what-if playbook threshold simulator (zero Gemini calls)."""

from copy import deepcopy
from typing import Dict, List

from app.models.playbook import ConstraintOperator, EvaluationType, Playbook, UNIT_DIMENSIONS
from app.models.review import (
    ReviewResult,
    SimulationRequest,
    SimulationResponse,
    SimulationResultItem,
)
from app.tools.rule_evaluator import canonicalize_unit, evaluate_single_constraint


class SimulationError(ValueError):
    """Raised when a requested policy simulation change is invalid or unsupported."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def simulate_playbook_changes(
    review: ReviewResult,
    request: SimulationRequest,
) -> SimulationResponse:
    """Evaluate hypothetical numeric threshold overrides on existing extracted obligations.

    Never mutates the original review, playbook snapshot, or default playbook.
    """
    if review.playbook_snapshot is None:
        raise SimulationError(
            "MISSING_PLAYBOOK_SNAPSHOT",
            "Review does not contain a playbook snapshot for simulation.",
        )

    cloned_playbook: Playbook = deepcopy(review.playbook_snapshot)
    rules_by_id = {r.id.upper(): r for r in cloned_playbook.rules}
    obs_by_id = (
        {o.obligation_id: o for c in review.extraction.clauses for o in c.obligations}
        if review.extraction
        else {}
    )

    results: List[SimulationResultItem] = []

    for change in request.changes:
        rid = change.rule_id.strip().upper()
        cid = change.constraint_id.strip().upper()
        rule = rules_by_id.get(rid)
        if rule is None:
            raise SimulationError(
                "RULE_NOT_FOUND",
                f"Rule '{change.rule_id}' not found in this review's playbook snapshot.",
            )

        target_idx = None
        for idx in range(len(rule.constraints)):
            if f"{rule.id}_C{idx + 1}".upper() == cid:
                target_idx = idx
                break
        if target_idx is None:
            raise SimulationError(
                "CONSTRAINT_NOT_FOUND",
                f"Constraint '{change.constraint_id}' not found on rule '{rule.id}'.",
            )

        orig_constraint = rule.constraints[target_idx]
        if orig_constraint.operator not in {
            ConstraintOperator.GTE,
            ConstraintOperator.LTE,
            ConstraintOperator.EQ,
        }:
            results.append(
                SimulationResultItem(
                    rule_id=rule.id,
                    constraint_id=f"{rule.id}_C{target_idx + 1}",
                    original_constraint=orig_constraint.model_dump(mode="json"),
                    simulated_constraint={**orig_constraint.model_dump(mode="json"), "value": change.value},
                    previous_numerical_result="SEMANTIC_REVIEW_REQUIRED",
                    simulated_numerical_result="REQUIRES_FULL_REANALYSIS",
                    affected_findings=[f.id for f in review.findings if (f.rule_id or "").upper() == rid],
                    explanation=(
                        f"Constraint {change.constraint_id} uses operator "
                        f"'{orig_constraint.operator.value}', which requires fresh semantic reanalysis."
                    ),
                    requires_full_reanalysis=True,
                )
            )
            continue

        # Validate simulated threshold (non-negative numeric, compatible unit).
        if not isinstance(change.value, (int, float)) or isinstance(change.value, bool):
            raise SimulationError(
                "INVALID_SIMULATION_VALUE",
                f"Simulated value for {change.constraint_id} must be numeric.",
            )
        if change.value < 0:
            raise SimulationError(
                "NEGATIVE_THRESHOLD",
                f"Simulated value for {change.constraint_id} must be non-negative (>= 0).",
            )

        sim_unit = change.unit if change.unit is not None else orig_constraint.unit
        if sim_unit is not None:
            norm_u = sim_unit.strip().lower()
            if norm_u not in UNIT_DIMENSIONS:
                raise SimulationError(
                    "UNSUPPORTED_UNIT",
                    f"Unsupported unit '{sim_unit}' in simulation request.",
                )
            if orig_constraint.unit:
                orig_dim = UNIT_DIMENSIONS.get(orig_constraint.unit.strip().lower())
                sim_dim = UNIT_DIMENSIONS.get(norm_u)
                if orig_dim and sim_dim and orig_dim != sim_dim:
                    raise SimulationError(
                        "INCOMPATIBLE_UNIT",
                        f"Simulated unit '{sim_unit}' ({sim_dim}) is incompatible with original unit '{orig_constraint.unit}' ({orig_dim}).",
                    )

        sim_constraint = orig_constraint.model_copy(
            update={"value": change.value, "unit": sim_unit}
        )

        # Find linked findings & obligation from verified review state.
        matched_findings = [
            f
            for f in review.findings
            if (f.rule_id or "").upper() == rid
            and (
                (f.constraint_id or "").upper() == cid
                or len(rule.constraints) == 1
            )
        ]
        affected_ids = [f.id for f in matched_findings]
        obligation = None
        prev_result = None
        for f in matched_findings:
            if f.numeric_evaluation:
                prev_result = f.numeric_evaluation.get("comparison_result")
            if f.obligation_id and f.obligation_id in obs_by_id:
                obligation = obs_by_id[f.obligation_id]
                break

        if obligation is None and matched_findings:
            # Synthesize from numeric_evaluation if extracted obligation wasn't linked.
            num_ev = next((f.numeric_evaluation for f in matched_findings if f.numeric_evaluation), None)
            if num_ev and num_ev.get("actual_value") is not None:
                from app.models.contract import ExtractedObligation

                obligation = ExtractedObligation(
                    obligation_id="sim-ob",
                    clause_id=matched_findings[0].clause_id or "C000",
                    category=rule.category,
                    action="Simulated comparison",
                    value=num_ev.get("actual_value"),
                    unit=num_ev.get("actual_unit"),
                    evidence_verified=bool(matched_findings[0].evidence_verified),
                )

        ev_sim = evaluate_single_constraint(
            obligation=obligation,
            rule=rule,
            constraint=sim_constraint,
            constraint_id=f"{rule.id}_C{target_idx + 1}",
        )
        requires_reanalysis = (
            rule.evaluation_type == EvaluationType.SEMANTIC
            or ev_sim["comparison_result"] in ("MISSING_VALUE", "INCOMPATIBLE_UNIT", "INCOMPATIBLE_SCOPE", "CONFLICT")
        )

        explanation = ev_sim["explanation"]
        if rule.escalation_policy.escalate_on_deviation or rule.escalation_policy.escalate_on_uncertainty:
            explanation += " (What-if result only; escalation & semantic review policies remain in effect.)"

        results.append(
            SimulationResultItem(
                rule_id=rule.id,
                constraint_id=f"{rule.id}_C{target_idx + 1}",
                original_constraint=orig_constraint.model_dump(mode="json"),
                simulated_constraint=sim_constraint.model_dump(mode="json"),
                actual_contract_value=ev_sim.get("actual_value"),
                actual_contract_unit=canonicalize_unit(ev_sim.get("actual_unit")),
                previous_numerical_result=prev_result,
                simulated_numerical_result=ev_sim["comparison_result"],
                affected_findings=affected_ids,
                explanation=explanation,
                requires_full_reanalysis=requires_reanalysis,
            )
        )

    return SimulationResponse(
        review_id=review.review_id,
        is_what_if_only=True,
        playbook_version=review.playbook_version,
        results=results,
    )
