# Same-host backend provisioning

MARU delegates email verification to a trusted, administrator-level backend. This
is not public signup or SSO. The integration credential can issue API keys for
**any existing user** allowed by the email-domain policy, including administrators,
and add users to any existing non-personal team selected by name.

## Deployment

Add only the integration key to MARU's private configuration:

```yaml
provisioning:
  key: REPLACE_WITH_AN_INDEPENDENT_RANDOM_SECRET
```

Generate it with `openssl rand -hex 32`. It must be at least 32 characters and must
differ from `auth.secret_key`. The environment override is `MARU_PROVISIONING_KEY`.
Without a key the API is disabled (404). Save the same credential in the backend's
secret configuration, never a frontend bundle. Restart MARU after configuring it.
No provisioning-specific database table or additional dependency is needed.
Remove `provisioning.team` if using the earlier draft configuration: teams are
now supplied in each request. This endpoint does not send email.

Bind MARU to `127.0.0.1` and call it over loopback. The integration key is checked
even on localhost. Block `/provision/` in the public reverse proxy. For nginx:

```nginx
location ^~ /provision/ {
    return 404;
}
```

Verify public requests cannot reach this API before enabling integration. Hiding
it from OpenAPI is not access control. Direct requests with the valid integration
key are accepted regardless of source address. Use HTTPS if moving off-host.

## Protocol

```http
POST /provision/user
Authorization: Bearer <backend integration key>
Content-Type: application/json

{"email":"user@example.com","team_names":["backend-users","shared-documents"]}
```

There is no `Idempotency-Key` requirement or duplicate-response cache. The backend
must retrieve the verified email from its own database. MARU trusts this backend
to select any existing non-personal team; there is no team allowlist. Names are
trimmed, deduplicated, and matched against existing team names. `team_names` must
be a non-empty array of non-blank names (at most 255 characters each). The old
singular `team_name` field is no longer accepted. All teams are validated before
creating users or memberships: any missing or personal team rejects the entire
request without issuing a key. Missing teams are not created implicitly; provision
them with the operator CLI first.

MARU applies its existing email normalization and allowed-domain rules. Email
matching uses the existing unique email field, not case-insensitive account merges.

Successful requests return HTTP 200 with `Cache-Control: no-store`:

```json
{
  "user_id": 42,
  "created": false,
  "api_key": "maru_...",
  "token_id": 123,
  "mcp_url": "https://maru.example.com/mcp"
}
```

- Missing users and personal workspaces are created.
- Membership in every team in `team_names` is ensured with role `member`; existing names and
  roles are preserved. The backend has administrator-level provisioning authority;
  this does not automatically make the target user a team administrator.
- **Every successful call issues exactly one fresh API key**, regardless of the
  number of teams, including identical repeated requests. Previously issued keys remain valid.
- Tokens have no expiry by default and grant access to all teams accessible to the
  user, not just the teams in this request.
- Only token hashes are stored. There is no plaintext/encrypted response cache or
  key recovery endpoint. Deliver the key only to the corresponding authenticated
  user. Do not log Authorization headers or response bodies. Encrypt keys if the
  backend retains them.

## Retries and errors

A lost response may mean an API key was already issued. Retrying creates another
key and does not revoke the lost one. This is an intentional tradeoff for a simple
API. Avoid uncontrolled retries or issuing on every page load; rate-limit
user-triggered issuance. Operators can list and revoke keys:

```sh
maru token list user@example.com
maru token revoke <token-id>
```

401 means invalid backend authentication; 400 means email/domain policy rejection
or a blank team name; 409 means the named team does not exist or is personal; 422
means invalid request structure. Never retry authentication or policy errors
blindly. DB changes commit together; filesystem setup is idempotent but cannot be
rolled back by the DB transaction.

SQLite tests cover functional behavior. PostgreSQL concurrent requests and the
actual reverse-proxy boundary still need deployment-environment validation.
