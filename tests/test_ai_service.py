"""AI configuration, JSON parsing and output-validation tests."""

from __future__ import annotations

import pytest

from services.ai_service import (
    AIService,
    AIServiceError,
    _normalize_analysis_payload,
    _normalize_file_payload,
    parse_json_object,
)


def test_ai_service_is_disabled_without_configuration():
    service = AIService({"LLM_PROVIDER": "none"})
    status = service.public_status()

    assert service.enabled is False
    assert status["enabled"] is False
    assert status["provider"] == "none"
    assert status["label"] == "Deterministic fallback"


def test_ai_service_enables_openai_when_key_and_model_are_present():
    service = AIService(
        {
            "LLM_PROVIDER": "openai",
            "LLM_API_KEY": "test-key",
            "LLM_MODEL": "gpt-4o-mini",
        }
    )
    status = service.public_status()

    assert service.enabled is True
    assert status["provider"] == "openai"
    assert status["model"] == "gpt-4o-mini"
    assert status["label"] == "openai / gpt-4o-mini"


def test_ai_service_requires_key_for_hosted_providers():
    service = AIService({"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-4o-mini"})
    assert service.enabled is False


def test_parse_json_object_accepts_fenced_and_surrounded_json():
    assert parse_json_object('```json\n{"answer": 42}\n```') == {"answer": 42}
    assert parse_json_object('Here is the result: {"answer": 42} Thanks.') == {"answer": 42}


@pytest.mark.parametrize("raw", ["", "no json here", "{broken", "[1, 2, 3]"])
def test_parse_json_object_rejects_malformed_or_non_object_responses(raw):
    with pytest.raises(AIServiceError):
        parse_json_object(raw)


def test_normalize_analysis_payload_filters_invented_paths_and_symbols():
    allowed = {"README.md", "src/app.py"}
    payload = {
        "architecture_summary": "  A small Flask app.  ",
        "file_explanations": [
            {
                "path": "src/app.py",
                "purpose": "Application factory.",
                "summary": "Creates and returns the Flask app.",
                "important_symbols": ["create_app", "invented_symbol"],
                "related_files": ["README.md", "not/real.py"],
                "confidence": "high",
            },
            {
                "path": "not/real.py",
                "purpose": "Invented path.",
                "summary": "This should be dropped.",
            },
        ],
        "entry_points": [
            {"path": "src/app.py", "reason": "Contains create_app."},
            {"path": "fake.py", "reason": "Does not exist."},
        ],
        "setup_observations": [
            {"step": "install", "command": "pip install -r requirements.txt", "source": "requirements.txt"},
            {"step": "install", "command": "curl evil.example", "source": "README.md"},
        ],
        "warnings": ["  Verify the summary.  "],
    }

    normalized = _normalize_analysis_payload(payload, allowed)

    assert normalized["architecture_summary"] == "A small Flask app."
    assert len(normalized["file_explanations"]) == 1
    file_item = normalized["file_explanations"][0]
    assert file_item["path"] == "src/app.py"
    assert file_item["confidence"] == "high"
    assert file_item["related_files"] == ["README.md"]
    assert "invented_symbol" in file_item["important_symbols"]
    assert normalized["entry_points"] == [{"path": "src/app.py", "reason": "Contains create_app."}]
    assert len(normalized["setup_observations"]) == 2
    assert normalized["warnings"] == ["Verify the summary."]


def test_normalize_file_payload_filters_related_files_and_defaults_confidence():
    normalized = _normalize_file_payload(
        {
            "purpose": "Utility module.",
            "summary": "Small helper functions.",
            "important_symbols": ["add", 12],
            "related_files": ["src/app.py", "missing.py"],
            "confidence": "excellent",
        },
        {"src/app.py"},
    )

    assert normalized["purpose"] == "Utility module."
    assert normalized["important_symbols"] == ["add"]
    assert normalized["related_files"] == ["src/app.py"]
    assert normalized["confidence"] == "medium"
