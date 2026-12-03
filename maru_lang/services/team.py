"""Team lifecycle, membership and permission reporting."""
import asyncio
import logging
from typing import Optional

from tortoise.exceptions import IntegrityError

from pathlib import Path
from maru_lang.core.relation_db.models.auth import Team, TeamMember, User
from maru_lang.core.relation_db.models.documents import (
    SourceStorage,
    TeamStorageLink,
)
from maru_lang.ports.email import EmailService
from maru_lang.settings import Settings
from maru_lang.enums import StorageOwnerType, TeamRole
from maru_lang.services.authorization import require_team_admin, require_team_member
from maru_lang.services.storage import ensure_default_source_storage


audit_logger = logging.getLogger("maru.audit")


async def reconcile_team_storage(root: Path) -> int:
    """Idempotently bootstrap default storages for pre-existing teams."""
    teams = await Team.all()
    for team in teams:
        await ensure_default_source_storage(root, team)
    return len(teams)


class TeamDeletionPendingError(Exception):
    """The team still owns a storage connected to another team."""


async def list_teams_by_user(user: User) -> list[dict]:
    """List the teams a user belongs to, with the user's role."""
    memberships = await TeamMember.filter(user=user).select_related("team").order_by("team_id")
    return [
        {
            "id": m.team.id,
            "name": m.team.name,
            "description": m.team.description,
            "role": m.role,
            "is_personal": m.team.is_personal,
            "manager_id": m.team.manager_id,
        }
        for m in memberships
        if not m.team.is_personal or m.team.manager_id == user.id
    ]


async def get_team_detail(team_id: int, user: User) -> dict:
    """Return team members and the number of connected storages (members only)."""
    await require_team_member(team_id, user)

    team = await Team.get(id=team_id)

    members_qs = await TeamMember.filter(team_id=team_id).select_related("user")
    members = [
        {
            "id": m.user.id,
            "email": m.user.email,
            "name": m.user.name,
            "role": m.role,
        }
        for m in members_qs
    ]

    storage_count = await TeamStorageLink.filter(team_id=team_id).count()

    return {
        "id": team.id,
        "name": team.name,
        "description": team.description,
        "members": members,
        "storage_count": storage_count,
        "is_personal": team.is_personal,
        "manager_id": team.manager_id,
    }


async def get_team_permissions(team_id: int, user: User) -> dict:
    """Describe current team permissions, not a grant or cached authorization.

    Mutation services must still authorize each subsequent request. No global
    administrator privilege is inferred from a role in another team.
    """
    membership = await require_team_member(team_id, user)
    team = await Team.get(id=team_id)
    is_admin = membership.role == TeamRole.ADMIN
    return {
        "team_id": team.id,
        "role": membership.role,
        "is_personal": team.is_personal,
        "is_owner": team.manager_id == user.id,
        "permissions": {
            "read_team": True,
            "read_linked_storages": True,
            "create_storage": is_admin,
            "add_members": is_admin and not team.is_personal,
            "remove_other_non_owner_members": is_admin and not team.is_personal,
            "request_team_deletion": is_admin and not team.is_personal,
        },
        "constraints": [
            "Storage access requires a current team-storage link.",
            "Storage sharing changes require admin membership in both teams.",
            "Team deletion requires no owned storage shared with another team.",
            "Team owners cannot be removed; at least one admin must remain.",
            "Permissions are rechecked when an operation executes.",
            "MCP currently supports member addition only; other management mutations use HTTP.",
        ],
    }


async def create_team(
    root: Path, name: str, creator: User, description: Optional[str] = None
) -> Team:
    """Create a collaboration team; the creator becomes its admin."""
    if await Team.exists(name=name):
        raise ValueError(f"Team '{name}' already exists")

    team = await Team.create(
        name=name, description=description, manager=creator, is_personal=False
    )
    try:
        await ensure_default_source_storage(root, team)
        await TeamMember.create(user=creator, team=team, role=TeamRole.ADMIN)
    except Exception:
        # Filesystem provisioning is part of team creation. Remove owned
        # storages first: the owner FK is RESTRICT, so deleting the team alone
        # would fail and leave a half-created team behind.
        from maru_lang.utils.file_storage import remove_source_storage
        for storage in await SourceStorage.filter(
            owner_type=StorageOwnerType.TEAM, owner_team_id=team.id
        ):
            await asyncio.to_thread(remove_source_storage, root, storage.id)
            await storage.delete()
        await team.delete()
        raise
    return team


async def delete_team(
    root: Path, team_id: int, requester: User, *, delete_files: bool = False
) -> None:
    """Delete an unshared collaboration team and optionally its source files."""
    team = await Team.get_or_none(id=team_id)
    if team is None:
        raise LookupError("Team not found")
    await require_team_admin(team_id, requester)
    if team.is_personal:
        raise PermissionError("Personal workspaces cannot be deleted")

    # An owned storage must outlive every team connected to it. Check this
    # before deleting files so a rejected team deletion is non-destructive.
    owned_storages = await SourceStorage.filter(
        owner_type=StorageOwnerType.TEAM, owner_team_id=team_id
    ).all()
    for storage in owned_storages:
        shared = await TeamStorageLink.filter(storage_id=storage.id).exclude(
            team_id=team_id
        ).exists()
        if shared:
            raise TeamDeletionPendingError(
                "Disconnect storages shared with other teams first"
            )

    if delete_files:
        from maru_lang.utils.file_storage import remove_source_storage
        for storage in owned_storages:
            await asyncio.to_thread(remove_source_storage, root, storage.id)
    for storage in owned_storages:
        await storage.delete()
    await team.delete()


async def invite_member(
    team_id: int,
    email: str,
    inviter: User,
    *,
    settings: Settings,
    email_service: Optional[EmailService] = None,
) -> dict:
    """Add an existing user to a team by email (admins only).

    Invitations never touch the global display name: it belongs to the user and
    changing it here would rename them in every other team.
    """
    await require_team_admin(team_id, inviter)

    if not settings.is_domain_allowed(email):
        raise ValueError("Email domain is not allowed")

    team = await Team.get(id=team_id)
    if team.is_personal:
        raise PermissionError("Personal workspaces cannot have additional members")
    target_user = await User.get_or_none(email=email)

    if target_user is None:
        raise ValueError("Only registered users can be added to a team")

    member_role = TeamRole.MEMBER
    try:
        membership = await TeamMember.create(
            user=target_user, team_id=team_id, role=member_role
        )
    except IntegrityError:
        raise ValueError("User is already a member of this team")

    audit_logger.info(
        "team.member.added",
        extra={"operation": "team.member.added", "actor_user_id": inviter.id,
               "team_id": team_id, "target_user_id": target_user.id, "outcome": "success"},
    )
    if email_service:
        inviter_name = inviter.name or inviter.email
        try:
            await email_service.send_notification(email, team.name, inviter_name)
        except Exception:
            # Membership is already committed. Do not report the addition as
            # failed and encourage retries when only the notification failed.
            audit_logger.warning(
                "team.member.notification_failed",
                extra={"team_id": team_id, "target_user_id": target_user.id},
            )

    return {
        "id": target_user.id,
        "email": target_user.email,
        "name": target_user.name,
        "role": membership.role,
    }


async def remove_member(team_id: int, user_id: int, requester: User) -> None:
    """Remove a member (admins only), keeping the owner and one admin."""
    await require_team_admin(team_id, requester)

    team = await Team.get(id=team_id)
    if team.manager_id == user_id:
        raise PermissionError("The team owner cannot be removed")
    if requester.id == user_id:
        raise PermissionError("You cannot remove yourself")

    membership = await TeamMember.get_or_none(team_id=team_id, user_id=user_id)
    if not membership:
        raise ValueError("Member not found")

    # Removing the last admin would leave the team unmanageable.
    if membership.role == TeamRole.ADMIN:
        admin_count = await TeamMember.filter(
            team_id=team_id, role=TeamRole.ADMIN
        ).count()
        if admin_count <= 1:
            raise PermissionError("A team must keep at least one admin")

    await membership.delete()
