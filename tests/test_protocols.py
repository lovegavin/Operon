"""Unit tests for the 0.0.0 protocol registry and error codes (C1.1)."""

from __future__ import annotations

import pytest

from operon import error_codes, protocols


def test_registry_has_eighteen_namespaces() -> None:
    assert len(protocols.PROTOCOLS) == 18
    assert len(protocols.PROTOCOL_IDS) == 18


def test_every_identifier_is_namespaced_and_starts_at_one() -> None:
    for name in protocols.PROTOCOL_IDS:
        identifier = protocols.protocol_id(name)
        assert identifier == f"{name}/1"
        assert protocols.is_current(identifier)
        assert protocols.protocol_major(identifier) == (name, 1)


def test_registry_is_frozen_against_global_numbers() -> None:
    # 2.5 / 3 / 4.x are the historical global protocol numbers and must not
    # come back in any form.
    assert "2.5" not in protocols.PROTOCOLS
    for identifier in (protocols.protocol_id(n) for n in protocols.PROTOCOL_IDS):
        assert "/" in identifier
        assert identifier.split("/")[1] == "1"


def test_unknown_protocol_is_rejected() -> None:
    with pytest.raises(KeyError):
        protocols.protocol_id("slot")
    assert not protocols.is_current("slot/1")
    assert not protocols.is_current("capsule/2")
    with pytest.raises(ValueError):
        protocols.protocol_major("capsule/1/1")


def test_error_codes_are_unique_and_documented() -> None:
    assert len(error_codes.ERROR_CODES) == len(set(error_codes.ERROR_CODES))
    for code, (status, meaning) in error_codes.ERROR_CODES.items():
        assert code.islower() and "_" in code
        assert 400 <= status <= 599
        assert meaning and len(meaning) <= error_codes.MESSAGE_MAX


def test_unified_names_have_no_duplicates() -> None:
    for retired in (
        "capability_denied",
        "data_schema_newer",
        "remote_auth_required",
        "asset_reference_outside_workspace",
    ):
        assert retired not in error_codes.ERROR_CODES
    for code in ("permission_denied", "data_schema_unsupported", "remote_unauthorized", "asset_path_denied"):
        assert code in error_codes.ERROR_CODES


def test_exit_codes_reference_known_codes() -> None:
    assert error_codes.EXIT_CODES
    for code, status in error_codes.EXIT_CODES.items():
        assert code in error_codes.ERROR_CODES
        assert isinstance(status, int) and status > 0
