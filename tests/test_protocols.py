"""Public error codes are independent of docs/protocol/README.md."""

from operonsi import error_codes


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
