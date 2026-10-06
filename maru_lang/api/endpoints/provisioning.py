"""Backend-only provisioning. Never expose /provision/ through a public proxy."""
import secrets
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from maru_lang.context import AppContext
from maru_lang.dependencies.context import get_app_context
from maru_lang.services.provisioning import ProvisioningConflict, provision_user

router = APIRouter(prefix="/provision", include_in_schema=False)
bearer = HTTPBearer(auto_error=False)


class ProvisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    team_names: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(min_length=1)


class ProvisionResponse(BaseModel):
    user_id: int
    created: bool
    api_key: str
    token_id: int
    mcp_url: str


async def require_backend(
    context: AppContext = Depends(get_app_context),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> AppContext:
    expected = context.settings.provisioning_key
    if not expected:
        raise HTTPException(404, "Not found")
    if credentials is None or not secrets.compare_digest(
        credentials.credentials.encode(), expected.encode()
    ):
        raise HTTPException(401, "Invalid backend credential", headers={"WWW-Authenticate": "Bearer"})
    return context


@router.post("/user", response_model=ProvisionResponse)
async def provision(
    request: ProvisionRequest,
    response: Response,
    context: AppContext = Depends(require_backend),
):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    try:
        return await provision_user(context.settings, str(request.email), request.team_names)
    except ProvisioningConflict as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
