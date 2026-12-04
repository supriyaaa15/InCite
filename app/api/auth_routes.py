from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.auth import (
    PasswordChangeRequest, TokenResponse, UserLoginRequest, UserProfileUpdate,
    UserRegisterRequest, UserResponse,
)
from app.services import auth_service
from app.services.auth_service import (
    CurrentPasswordError, EmailAlreadyRegisteredError, InvalidCredentialsError,
    PasswordReuseError, StalePasswordChangeError,
)


class AuthRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def safe_handle(request: Request) -> Response:
            try:
                return await handle(request)
            except RequestValidationError as error:
                # FastAPI normally includes submitted inputs in validation errors.
                detail = [
                    {"type": item["type"], "loc": item["loc"], "msg": item["msg"]}
                    for item in error.errors()
                ]
                raise HTTPException(status_code=422, detail=detail) from None

        return safe_handle


router = APIRouter(prefix="/auth", tags=["auth"], route_class=AuthRoute)


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(payload: UserRegisterRequest, db: Session = Depends(get_db)):
    try:
        user = auth_service.register(
            db, email=payload.email, password=payload.password.get_secret_value(),
            full_name=payload.full_name,
        )
    except EmailAlreadyRegisteredError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    return user


@router.post("/login", response_model=TokenResponse)
def login(payload: UserLoginRequest, db: Session = Depends(get_db)):
    try:
        token = auth_service.login(db, email=payload.email, password=payload.password.get_secret_value())
    except InvalidCredentialsError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch("/me", response_model=UserResponse)
def update_me(
    payload: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return auth_service.update_profile(db, current_user, payload.full_name)


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        auth_service.change_password(
            db, current_user,
            payload.current_password.get_secret_value(),
            payload.new_password.get_secret_value(),
        )
    except CurrentPasswordError:
        raise HTTPException(status_code=400, detail="Current password is incorrect.") from None
    except PasswordReuseError:
        raise HTTPException(status_code=400, detail="Choose a different password.") from None
    except StalePasswordChangeError:
        raise HTTPException(
            status_code=401, detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
