import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from maru_lang.api.endpoints.provisioning import router
from maru_lang.core.relation_db.connection import database_context
from maru_lang.core.relation_db.models.auth import ApiToken, Team, TeamMember, User
from maru_lang.services.operator_users import add_user
from maru_lang.services.api_tokens import authenticate_token
from maru_lang.services.provisioning import ProvisioningConflict, provision_user
from maru_lang.settings import Settings


class ProvisioningTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.db = database_context('sqlite://:memory:', generate_schemas=True)
        await self.db.__aenter__()
        self.settings = Settings(database_url='postgresql://localhost/maru', secret_key='x' * 32,
                                 filesystem_root=Path(self.directory.name),
                                 provisioning_key='y' * 32)
        self.owner, self.team = await add_user(self.settings, 'owner@example.com', 'integration', 'admin')

    async def asyncTearDown(self):
        await self.db.__aexit__(None, None, None)
        self.directory.cleanup()

    async def test_new_existing_and_roles(self):
        first = await provision_user(self.settings, 'user@example.com', ['integration'])
        self.assertTrue(first['created'])
        self.assertIsNotNone(await authenticate_token(first['api_key']))
        second = await provision_user(self.settings, 'user@example.com', ['integration'])
        self.assertFalse(second['created'])
        self.assertEqual(first['user_id'], second['user_id'])
        self.assertNotEqual(first['api_key'], second['api_key'])
        self.assertIsNotNone(await authenticate_token(first['api_key']))
        self.assertEqual(await ApiToken.filter(user_id=first['user_id']).count(), 2)
        self.assertTrue(await Team.exists(manager_id=first['user_id'], is_personal=True))
        member = await TeamMember.get(user_id=first['user_id'], team_id=self.team['team_id'])
        self.assertEqual(member.role, 'member')
        await provision_user(self.settings, self.owner.email, ['integration'])
        member = await TeamMember.get(user=self.owner, team_id=self.team['team_id'])
        self.assertEqual(member.role, 'admin')

    async def test_request_selects_team(self):
        _, another = await add_user(self.settings, self.owner.email, 'another', 'admin')
        result = await provision_user(self.settings, 'user@example.com', [' another '])
        self.assertTrue(await TeamMember.exists(user_id=result['user_id'], team_id=another['team_id']))
        self.assertFalse(await TeamMember.exists(user_id=result['user_id'], team_id=self.team['team_id']))

    async def test_http_auth_validation_and_disabled(self):
        app = FastAPI()
        app.state.context = SimpleNamespace(settings=self.settings)
        app.include_router(router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost') as client:
            path = '/provision/user'
            body = {'email': 'user@example.com', 'team_names': ['integration']}
            self.assertEqual((await client.post(path, json=body)).status_code, 401)
            headers = {'Authorization': 'Bearer invalid'}
            self.assertEqual((await client.post(path, json=body, headers=headers)).status_code, 401)
            headers['Authorization'] = 'Bearer ' + self.settings.provisioning_key
            response = await client.post(path, json=body, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers['cache-control'], 'no-store')
            again = await client.post(path, json=body, headers=headers)
            self.assertEqual(again.status_code, 200)
            self.assertNotEqual(again.json()['api_key'], response.json()['api_key'])
            for invalid in ({'email': body['email']}, {**body, 'team_names': []},
                            {**body, 'team_names': ['']}, {**body, 'team_names': 'integration'},
                            {**body, 'team_names': [123]}, {**body, 'team_names': ['x' * 256]},
                            {'email': body['email'], 'team_name': 'integration'},
                            {**body, 'role': 'admin'}):
                self.assertEqual((await client.post(path, json=invalid, headers=headers)).status_code, 422)
            self.assertEqual((await client.post(path, json={**body, 'team_names': ['integration', 'missing']}, headers=headers)).status_code, 409)
            app.state.context.settings = replace(self.settings, provisioning_key=None)
            self.assertEqual((await client.post(path, json=body, headers=headers)).status_code, 404)

    async def test_multiple_teams_deduplicate_and_issue_one_key(self):
        _, another = await add_user(self.settings, self.owner.email, 'another', 'admin')
        result = await provision_user(self.settings, 'user@example.com',
                                      ['integration', ' another ', 'integration', 'another'])
        self.assertEqual(await ApiToken.filter(user_id=result['user_id']).count(), 1)
        self.assertEqual(await TeamMember.filter(user_id=result['user_id'],
                         team_id__in=[self.team['team_id'], another['team_id']]).count(), 2)
        await provision_user(self.settings, self.owner.email, ['integration', 'another'])
        self.assertEqual(await TeamMember.filter(user=self.owner, role='admin',
                         team_id__in=[self.team['team_id'], another['team_id']]).count(), 2)

    async def test_invalid_team_leaves_existing_user_unchanged(self):
        _, another = await add_user(self.settings, self.owner.email, 'another', 'admin')
        result = await provision_user(self.settings, 'user@example.com', ['integration'])
        with self.assertRaises(ProvisioningConflict):
            await provision_user(self.settings, 'user@example.com', ['another', 'missing'])
        self.assertFalse(await TeamMember.exists(user_id=result['user_id'], team_id=another['team_id']))
        self.assertEqual(await ApiToken.filter(user_id=result['user_id']).count(), 1)

    async def test_configuration_validation(self):
        for key in ('short', self.settings.secret_key):
            with self.assertRaises(ValueError):
                replace(self.settings, provisioning_key=key)
        self.assertNotIn(self.settings.provisioning_key, repr(self.settings))

    async def test_missing_personal_team_and_domain(self):
        personal = await Team.get(manager=self.owner, is_personal=True)
        for name in ('missing', personal.name):
            with self.assertRaises(ProvisioningConflict):
                await provision_user(self.settings, 'a@example.com', ['integration', name])
        self.assertFalse(await User.exists(email='a@example.com'))
        with self.assertRaises(ValueError):
            await provision_user(self.settings, 'a@example.com', ['   '])
        with self.assertRaises(ValueError):
            await provision_user(replace(self.settings, allowed_domains=('allowed.com',)), 'a@example.com', ['integration'])
