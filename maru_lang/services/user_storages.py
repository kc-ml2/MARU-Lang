"""Resolve a user's live storage grants without exposing team selection in MCP."""
from maru_lang.core.relation_db.models.auth import TeamMember
from maru_lang.core.relation_db.models.documents import TeamStorageLink


async def accessible_storages(user):
    team_ids = await TeamMember.filter(user_id=user.id).values_list('team_id', flat=True)
    links = await TeamStorageLink.filter(team_id__in=team_ids).select_related('storage').order_by('storage_id', 'team_id')
    unique = {}
    for link in links:
        unique.setdefault(link.storage_id, (link.storage, link.team_id))
    return unique


async def select_storage(user, storage_id):
    grants = await accessible_storages(user)
    if storage_id not in grants:
        raise PermissionError('Storage is unavailable or not accessible')
    return grants[storage_id]
