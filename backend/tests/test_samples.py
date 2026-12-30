"""Sample contract endpoint tests."""

import re

from fastapi.testclient import TestClient

from app.main import create_app


def test_sample_contract_loads() -> None:
    client = TestClient(create_app())

    response = client.get("/api/samples/contract")
    assert response.status_code == 200
    data = response.json()

    assert data["title"] == "Vendor Services Agreement"
    assert isinstance(data["contract_text"], str)
    assert "Northwind Vendor Solutions Pvt. Ltd." in data["contract_text"]
    assert "Zycus Inc." in data["contract_text"]
    assert "START OF CONTRACT" not in data["contract_text"]
    assert "END OF CONTRACT" not in data["contract_text"]

    metadata = data["metadata"]
    assert metadata["source_type"] == "sample"
    assert metadata["filename"] == "sample_contract.txt"
    assert len(metadata["content_hash"]) == 64


def test_sample_contract_contains_eight_numbered_sections() -> None:
    client = TestClient(create_app())

    response = client.get("/api/samples/contract")
    assert response.status_code == 200
    data = response.json()
    text = data["contract_text"]

    expected_sections = [
        "1. Term and Termination.",
        "2. Fees and Payment.",
        "3. Limitation of Liability.",
        "4. Indemnification.",
        "5. Data Ownership.",
        "6. Governing Law.",
        "7. Confidentiality.",
        "8. General.",
    ]
    for heading in expected_sections:
        assert heading in text, f"Missing section heading: {heading}"

    found = re.findall(r"^\d+\.\s+[A-Z][^.\n]+\.", text, flags=re.MULTILINE)
    assert len(found) == 8
    assert data["metadata"]["section_count"] == 8
