"""Administrator-trusted backend provisioning; each call issues a new token."""
from tortoise.transactions import in_transaction

from maru_lang.core.relation_db.models.auth import Team, TeamMember, User
from maru_lang.services.api_tokens import issue_token
from maru_lang.services.operator_users import normalized_email
from maru_lang.services.personal_team import ensure_personal_team
from maru_lang.services.storage import ensure_default_source_storage
from maru_lang.settings import Settings


class ProvisioningConflict(ValueError):
    pass


async def provision_user(settings: Settings, email: str, team_names: list[str]) -> dict:
    email = normalized_email(email, settings)
    if not isinstance(team_names, list) or not team_names:
        raise ValueError("team_names must be a non-empty list")
    if any(not isinstance(name, str) or not name.strip() or len(name.strip()) > 255
           for name in team_names):
        raise ValueError("Each team name must be 1–255 characters")
    names = sorted({name.strip() for name in team_names})
    async with in_transaction():
        teams = await Team.filter(name__in=names, is_personal=False).order_by("id")
        if len(teams) != len(names):
            raise ProvisioningConflict("All teams must already exist and must not be personal")
        user, created = await User.get_or_create(email=email)
        # Serialize workspace reconciliation for this user across requests.
        user = await User.filter(id=user.id).select_for_update().get()
        for team in teams:
            await TeamMember.get_or_create(user=user, team=team)
        await ensure_personal_team(settings.filesystem_root, user)
        for team in teams:
            await ensure_default_source_storage(settings.filesystem_root, team)
        token_record, token = await issue_token(user)
        return {"user_id": user.id, "created": created, "api_key": token,
                "token_id": token_record.id, "mcp_url": f"{settings.public_url}/mcp"}
