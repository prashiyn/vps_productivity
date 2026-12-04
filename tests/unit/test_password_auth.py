"""Email/password login helpers."""

from app.services.passwords import hash_password, verify_password


def test_password_round_trip():
    stored = hash_password("correct-horse")
    assert stored.startswith("pbkdf2_sha256$")
    assert verify_password("correct-horse", stored)
    assert not verify_password("wrong-password", stored)
    assert not verify_password("correct-horse", None)
    assert not verify_password("correct-horse", "garbage")


def test_password_min_length():
    try:
        hash_password("short")
        assert False, "expected ValueError"
    except ValueError:
        pass
