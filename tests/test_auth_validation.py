import pytest
from jose import jwt
from pydantic import ValidationError

from app.core.config import settings
from app.core.security import create_access_token, decode_access_token
from app.schemas.auth import PasswordChangeRequest, UserProfileUpdate, UserRegisterRequest


@pytest.mark.parametrize("name", ["", "   ", "名" * 101, "Jules\x00"])
def test_profile_rejects_invalid_names(name):
    with pytest.raises(ValidationError):
        UserProfileUpdate(full_name=name)


def test_profile_accepts_trimmed_international_names_and_maximum_length():
    assert UserProfileUpdate(full_name="  李 · D’Arcy-Софія  ").full_name == "李 · D’Arcy-Софія"
    assert UserProfileUpdate(full_name="名" * 100).full_name == "名" * 100


@pytest.mark.parametrize("password", ["short", "é" * 37, "valid-a\x00password"])
def test_signup_rejects_invalid_password(password):
    with pytest.raises(ValidationError):
        UserRegisterRequest(email="profile@example.com", full_name="Test Person", password=password)


def test_password_update_accepts_exactly_72_utf8_bytes():
    password = "é" * 36
    form = PasswordChangeRequest(
        current_password="prior-password", new_password=password, confirm_password=password,
    )
    assert form.new_password.get_secret_value() == password


def test_signup_requires_full_name_and_password_update_requires_matching_confirmation():
    with pytest.raises(ValidationError):
        UserRegisterRequest(email="profile@example.com", password="prior-password")
    with pytest.raises(ValidationError):
        PasswordChangeRequest(
            current_password="prior-password",
            new_password="new-password",
            confirm_password="different-password",
        )


@pytest.mark.parametrize("version", [None, "0", False, 0.0, -1])
def test_rejects_malformed_token_version(version):
    token = jwt.encode({"sub": "user", "auth_version": version}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    assert decode_access_token(token) is None


def test_new_tokens_carry_the_session_version():
    assert decode_access_token(create_access_token("user", auth_version=3)) == ("user", 3)
