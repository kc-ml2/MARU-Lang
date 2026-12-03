"""Team creation keeps the database and filesystem consistent on failure."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from maru_lang.core.relation_db.connection import database_context
from maru_lang.core.relation_db.models.auth import Team, User
from maru_lang.core.relation_db.models.documents import SourceStorage, TeamStorageLink
from maru_lang.services.team import create_team


class TeamCreationTests(unittest.IsolatedAsyncioTestCase):
    async def test_creation_provisions_one_owned_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            async with database_context('sqlite://:memory:', generate_schemas=True):
                creator = await User.create(email='owner@example.com')
                team = await create_team(root, 'team-a', creator)
                storage = await SourceStorage.get(owner_team_id=team.id)
                self.assertTrue(await TeamStorageLink.exists(team_id=team.id, storage_id=storage.id))
                self.assertTrue((root / 'storages' / storage.id).is_dir())

    async def test_failure_removes_team_storage_and_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            async with database_context('sqlite://:memory:', generate_schemas=True):
                creator = await User.create(email='owner@example.com')
                with patch('maru_lang.services.team.TeamMember.create',
                           new=AsyncMock(side_effect=RuntimeError('membership failed'))):
                    with self.assertRaises(RuntimeError):
                        await create_team(root, 'team-a', creator)
                self.assertFalse(await Team.exists(name='team-a'))
                self.assertEqual(await SourceStorage.all().count(), 0)
                self.assertEqual(list((root / 'storages').iterdir()), [])


if __name__ == '__main__':
    unittest.main()
