from faren.auth import hash_password, token_digest, verify_password, new_token


def test_password_hash_uses_unique_salts_and_verifies():
    first = hash_password("Unique_Test_Password_987")
    second = hash_password("Unique_Test_Password_987")
    assert first != second
    assert verify_password("Unique_Test_Password_987", first)
    assert not verify_password("incorrect-password", first)
    assert "Unique_Test_Password_987" not in first


def test_session_tokens_are_random_and_only_digest_is_persisted():
    one, two = new_token(), new_token()
    assert one != two
    assert token_digest(one) != one
    assert len(token_digest(one)) == 64


def test_password_verification_rejects_unsupported_hash_cost_parameters():
    good = hash_password("Unique_Test_Password_987")
    pieces = good.split("$")
    pieces[1] = str(1 << 20)
    assert not verify_password("Unique_Test_Password_987", "$".join(pieces))
