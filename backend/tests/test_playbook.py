"""Playbook endpoint, constraint semantics, validation, and model invariant tests."""

from copy import deepcopy

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError

from app.main import create_app
from app.models.finding import (
    ConfidenceLevel,
    Finding,
    FindingStatus,
    Severity,
)


def _fetch_default_playbook(client: TestClient) -> dict:
    response = client.get("/api/playbook/default")
    assert response.status_code == 200
    return response.json()


def test_default_playbook_has_seven_unique_rules() -> None:
    client = TestClient(create_app())
    playbook = _fetch_default_playbook(client)

    rules = playbook["rules"]
    assert len(rules) == 7
    rule_ids = [r["id"] for r in rules]
    assert rule_ids == ["R001", "R002", "R003", "R004", "R005", "R006", "R007"]
    assert len(set(rule_ids)) == 7
    assert playbook["version"] == "1.1.0"


def test_all_default_playbook_rules_pass_validation() -> None:
    client = TestClient(create_app())
    playbook = _fetch_default_playbook(client)

    response = client.post("/api/playbook/validate", json=playbook)
    assert response.status_code == 200
    result = response.json()

    assert result["valid"] is True
    assert result["errors"] == []
    assert result["rule_count"] == 7


def test_duplicate_rule_ids_are_rejected() -> None:
    client = TestClient(create_app())
    playbook = deepcopy(_fetch_default_playbook(client))
    playbook["rules"][1]["id"] = "R001"

    response = client.post("/api/playbook/validate", json=playbook)
    assert response.status_code == 200
    result = response.json()

    assert result["valid"] is False
    codes = {err["code"] for err in result["errors"]}
    assert "DUPLICATE_RULE_ID" in codes


def test_invalid_thresholds_are_rejected() -> None:
    client = TestClient(create_app())
    playbook = deepcopy(_fetch_default_playbook(client))
    playbook["rules"][1]["constraints"][0]["value"] = -15

    response = client.post("/api/playbook/validate", json=playbook)
    assert response.status_code == 200
    result = response.json()

    assert result["valid"] is False
    codes = {err["code"] for err in result["errors"]}
    assert "NEGATIVE_THRESHOLD" in codes

    # Non-numeric threshold for gte must also fail.
    playbook2 = deepcopy(_fetch_default_playbook(client))
    playbook2["rules"][1]["constraints"][0]["value"] = "thirty"
    response2 = client.post("/api/playbook/validate", json=playbook2)
    assert response2.status_code == 200
    result2 = response2.json()
    assert result2["valid"] is False
    codes2 = {err["code"] for err in result2["errors"]}
    assert "INVALID_THRESHOLD" in codes2


def test_unsupported_operators_are_rejected() -> None:
    client = TestClient(create_app())
    playbook = deepcopy(_fetch_default_playbook(client))
    playbook["rules"][0]["constraints"][0]["operator"] = "greater_than_ish"

    response = client.post("/api/playbook/validate", json=playbook)
    assert response.status_code == 200
    result = response.json()

    assert result["valid"] is False
    codes = {err["code"] for err in result["errors"]}
    assert "UNSUPPORTED_OPERATOR" in codes


def test_incompatible_unit_is_rejected() -> None:
    client = TestClient(create_app())
    playbook = deepcopy(_fetch_default_playbook(client))
    playbook["rules"][1]["constraints"][0]["unit"] = "percent"

    response = client.post("/api/playbook/validate", json=playbook)
    assert response.status_code == 200
    result = response.json()

    assert result["valid"] is False
    codes = {err["code"] for err in result["errors"]}
    assert "INCOMPATIBLE_UNIT" in codes


def test_liability_maximum_uses_lte() -> None:
    client = TestClient(create_app())
    playbook = _fetch_default_playbook(client)
    rules_by_id = {r["id"]: r for r in playbook["rules"]}

    r001 = rules_by_id["R001"]
    assert r001["category"] == "Limitation of Liability"
    assert r001["constraints"][0]["operator"] == "lte"
    assert r001["constraints"][0]["value"] == 12
    assert r001["constraints"][0]["unit"] == "months"


def test_minimum_notice_requirements_use_gte() -> None:
    client = TestClient(create_app())
    playbook = _fetch_default_playbook(client)
    rules_by_id = {r["id"]: r for r in playbook["rules"]}

    r002 = rules_by_id["R002"]
    assert r002["constraints"][0]["operator"] == "gte"
    assert r002["constraints"][0]["value"] == 30
    assert r002["constraints"][0]["unit"] == "days"

    r006 = rules_by_id["R006"]
    assert r006["constraints"][0]["operator"] == "gte"
    assert r006["constraints"][0]["value"] == 30
    assert r006["constraints"][0]["unit"] == "days"


def test_auto_renewal_supports_multiple_constraints() -> None:
    client = TestClient(create_app())
    playbook = _fetch_default_playbook(client)
    rules_by_id = {r["id"]: r for r in playbook["rules"]}

    r003 = rules_by_id["R003"]
    assert len(r003["constraints"]) >= 2

    operators = [c["operator"] for c in r003["constraints"]]
    assert "gte" in operators
    assert "required" in operators

    notice_constraint = next(c for c in r003["constraints"] if c["operator"] == "gte")
    assert notice_constraint["value"] == 30
    assert notice_constraint["unit"] == "days"


def test_finding_model_state_invariants() -> None:
    # Missing clause without fabricated quote or offsets is valid.
    missing = Finding(
        id="f-missing",
        rule_id="R003",
        category="Auto-Renewal",
        title="No penalty-free cancellation stated",
        explanation="The contract does not explicitly state penalty-free cancellation.",
        severity=Severity.HIGH,
        finding_status=FindingStatus.MISSING_CLAUSE,
        confidence_level=ConfidenceLevel.LOW,
    )
    assert missing.suggested_replacement is None
    assert missing.source_quote is None

    # Fabricated quote on MISSING_CLAUSE must be rejected.
    with pytest.raises(ValidationError):
        Finding(
            id="f-bad",
            category="Auto-Renewal",
            title="Bad missing clause",
            source_quote="invented text",
            explanation="Invalid.",
            severity=Severity.HIGH,
            finding_status=FindingStatus.MISSING_CLAUSE,
            confidence_level=ConfidenceLevel.LOW,
        )

    # Severity and confidence remain independent.
    critical_high_conf = Finding(
        id="f-crit",
        category="Limitation of Liability",
        title="Liability cap deviation",
        explanation="Cap differs from policy.",
        severity=Severity.CRITICAL,
        finding_status=FindingStatus.DEVIATION,
        confidence_level=ConfidenceLevel.HIGH,
    )
    assert critical_high_conf.severity == Severity.CRITICAL
    assert critical_high_conf.confidence_level == ConfidenceLevel.HIGH

    # COMPLIANT finding cannot be paired with CRITICAL severity.
    with pytest.raises(ValidationError):
        Finding(
            id="f-bad-compliant",
            category="Confidentiality",
            title="Contradictory finding",
            explanation="Cannot be compliant and critical.",
            severity=Severity.CRITICAL,
            finding_status=FindingStatus.COMPLIANT,
            confidence_level=ConfidenceLevel.HIGH,
        )
