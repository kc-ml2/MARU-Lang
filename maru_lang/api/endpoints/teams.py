from fastapi import APIRouter, HTTPException, Depends

from maru_lang.dependencies.auth import get_user
from maru_lang.context import AppContext
from maru_lang.dependencies.context import get_app_context
from maru_lang.enums import TeamRole
from maru_lang.schemas.team import (
    CreateTeamRequest,
    InviteMemberRequest,
    TeamSummaryResponse,
    TeamDetailResponse,
    TeamMemberResponse,
)
from maru_lang.services.team import (
    TeamDeletionPendingError,
    list_teams_by_user,
    get_team_detail,
    create_team,
    invite_member,
    remove_member,
    delete_team,
)

router = APIRouter(prefix="/teams", tags=["Teams"])


@router.get("", response_model=list[TeamSummaryResponse])
async def get_my_teams(user=Depends(get_user)):
    """List the teams the authenticated user belongs to."""
    return await list_teams_by_user(user)


@router.get("/{team_id}", response_model=TeamDetailResponse)
async def get_team(team_id: int, user=Depends(get_user)):
    """Return team members and connected storages."""
    try:
        return await get_team_detail(team_id, user)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post("", response_model=TeamSummaryResponse, status_code=201)
async def create_new_team(
    request: CreateTeamRequest,
    user=Depends(get_user),
    context: AppContext = Depends(get_app_context),
):
    """Create a team; the creator becomes admin."""
    try:
        team = await create_team(
            context.settings.filesystem_root, request.name, user, request.description
        )
        return TeamSummaryResponse(
            id=team.id, name=team.name, description=team.description, role=TeamRole.ADMIN,
            is_personal=team.is_personal, manager_id=team.manager_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.delete("/{team_id}", status_code=204)
async def delete_team_endpoint(
    team_id: int,
    user=Depends(get_user),
    context: AppContext = Depends(get_app_context),
):
    """Delete a team (admins only; hard delete)."""
    try:
        await delete_team(
            context.settings.filesystem_root,
            team_id,
            user,
            delete_files=context.settings.delete_files_on_team_delete,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TeamDeletionPendingError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{team_id}/members", response_model=TeamMemberResponse, status_code=201)
async def invite_team_member(
    team_id: int,
    request: InviteMemberRequest,
    user=Depends(get_user),
    context: AppContext = Depends(get_app_context),
):
    """Invite a registered user to the team (admins only)."""
    try:
        return await invite_member(
            team_id,
            request.email,
            user,
            settings=context.settings,
            email_service=context.email,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{team_id}/members/{user_id}", status_code=204)
async def remove_team_member(team_id: int, user_id: int, user=Depends(get_user)):
    """Remove a team member (admins only)."""
    try:
        await remove_member(team_id, user_id, user)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
