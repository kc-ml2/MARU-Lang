# Running MARU in Docker

`compose.yml` runs PostgreSQL and MARU. MARU reads a read-only mounted
`config.yaml`; `.env` is used only for PostgreSQL's initialization password.
The image runs as UID/GID 1000 and includes Python and ripgrep. Configuration,
credentials, virtual environments and data are excluded from the build context.

## New installation

```sh
cp .env.example .env
cp config.docker.example.yaml config.yaml
chmod 600 .env config.yaml
# Edit both files before starting.
```

Set POSTGRES_PASSWORD in `.env` and the same password in config.yaml's database.url
(URL-encode special characters in the URL). The database hostname is `postgres`,
not `127.0.0.1`. Generate auth.secret_key with `openssl rand -hex 32`.
Configure SMTP in YAML if you want connection emails. Use your HTTPS endpoint for
server.public_url in production. Never commit private configuration files.

```sh
docker compose config --quiet
docker compose up -d --build
curl http://localhost:7600/health
```

Open `http://localhost:7600/onboarding.md` for client setup. To run only PostgreSQL,
use `docker compose up -d postgres`. If the host port conflicts, set MARU_HTTP_PORT
and update server.public_url to the actual client-facing address.
The app logs to stdout/stderr; use `docker compose logs -f maru`.

```sh
docker compose exec maru maru admin list-storages
```

The working directory contains the mounted config.yaml, so operator commands use
it automatically. Restart MARU after editing configuration.

## Existing installation: read before starting

Do not overwrite the host server's config.yaml. Put the Docker configuration in a
private file outside the repository and select it explicitly:

```sh
MARU_CONFIG_FILE=/absolute/private/config.yaml docker compose up -d --build
```

- Preserve the existing signing key and SMTP settings when migrating. Adjust only
  database hostname, mounted filesystem paths, and the public address as needed.
- The named database volume is `maru-postgres-data`. Back it up before migration.
  Changing POSTGRES_PASSWORD does not change an initialized database's password.
- Startup performs schema bootstrap and storage reconciliation; plan the cutover
  before connecting a second app instance to a production database.
- The default managed-file volume is new. For existing files, replace it with a
  bind mount of the current managed root at `/var/lib/maru/files`.
- External paths in the database must exist at exactly the same container path.
  Mount only intended shared directories, read-only, in a private Compose override:

```yaml
services:
  maru:
    volumes:
      - /absolute/managed-root:/var/lib/maru/files
      - /absolute/shared-documents:/absolute/shared-documents:ro
```

The container user must be able to read config.yaml and external files, and write
the managed root. Match its UID/GID to the operator if necessary. Do not change
external-file ownership recursively or make secret configuration world-readable.
Missing configuration files fail the bind mount rather than creating directories.

Do not run `down -v` unless you intend to delete volumes. Keep PostgreSQL private.
Dependencies are version-ranged rather than locked; test and pin an image before
production deployment. The Docker image build/runtime still needs validation in
your deployment environment.
