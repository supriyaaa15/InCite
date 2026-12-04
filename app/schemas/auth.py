import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, SecretStr, StringConstraints, model_validator


def validate_new_password(password: SecretStr) -> SecretStr:
    value = password.get_secret_value()
    if len(value) < 8:
        raise ValueError("Use at least 8 characters.")
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Use a password of at most 72 UTF-8 bytes.")
    if "\x00" in value:
        raise ValueError("Passwords cannot contain null characters.")
    return password


def validate_full_name(name: str) -> str:
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Enter a valid full name.") from None
    if "\x00" in name:
        raise ValueError("Enter a valid full name.")
    return name


FullName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    AfterValidator(validate_full_name),
]
NewPassword = Annotated[SecretStr, AfterValidator(validate_new_password)]


class UserRegisterRequest(BaseModel):
    full_name: FullName
    email: EmailStr
    password: NewPassword


class UserLoginRequest(BaseModel):
    email: EmailStr
    password: SecretStr


class UserProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: FullName


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: SecretStr
    new_password: NewPassword
    confirm_password: SecretStr

    @model_validator(mode="after")
    def check_confirmation(self):
        if self.new_password != self.confirm_password:
            raise ValueError("The new passwords do not match.")
        return self


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str | None
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
