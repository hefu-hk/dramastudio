from backend.app.token_crypto import dump_token, load_token


def test_token_round_trip_does_not_store_plaintext():
    bundle = {
        "access_token": "access-secret",
        "refresh_token": "refresh-secret",
        "expires_at": 123,
        "hefu_user_id": "user-1",
    }
    stored = dump_token(bundle)
    assert set(stored) == {"_encrypted"}
    assert "access-secret" not in stored["_encrypted"]
    assert "refresh-secret" not in stored["_encrypted"]
    assert load_token(stored) == bundle


def test_legacy_plaintext_and_empty_tokens_remain_compatible():
    legacy = {"access_token": "legacy", "expires_at": 123}
    assert load_token(legacy) == legacy
    assert load_token({}) == {}
    assert dump_token({}) == {}
    assert load_token({"_encrypted": "invalid"}) == {}
