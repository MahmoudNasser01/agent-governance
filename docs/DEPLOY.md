# Deploying for a team

This puts the server where every developer machine can reach it. Read
"What must not be reachable" before you open anything to a network.

## What runs

| Part | What it is | Who talks to it |
| --- | --- | --- |
| API | Django, served by gunicorn on port 8000 | developer machines, and the dashboard |
| Dashboard | Next.js on port 3000 | admins, in a browser |
| Database | Postgres | the API only |

Developer machines need exactly four paths on the API, over https:

```
/api/client/*    enrol, pull rules, send events
/simple/*        the package index uv installs the client from
/download/*      the client itself
/healthz         health check
```

## What must not be reachable

- **The dashboard has no sign-in of its own yet.** Anyone who can open it can
  read all recorded activity and change the rules. Keep it on a private
  network, behind a VPN, or behind a sign-in proxy (oauth2-proxy, Cloudflare
  Access, Google IAP). Never give it a public address.
- **`/api/admin/*` and `/django-admin/`** are for the dashboard and for you.
  They need the admin token, but should still not be reachable from outside.
  The Caddy configuration in `deploy/Caddyfile` answers them with 404.
- **The server can run code on every connected laptop.** Clients update
  themselves from `/simple/` once a day, and receive skills and MCP servers
  from it. Treat write access to this server and to its repository like
  production access: few people, reviewed changes, https only.

## Option A: Docker Compose on one host

You need a host with Docker, and a DNS name pointing at it (for example
`agents.example.com`) with ports 80 and 443 open. Caddy gets the certificate.

```bash
git clone <your repository> agent-governance && cd agent-governance
cp .env.example .env
# Put the host name in .env, and three random values:
openssl rand -hex 32      # run three times: POSTGRES_PASSWORD, DJANGO_SECRET_KEY, ADMIN_API_TOKEN

docker compose up -d --build
docker compose exec api python manage.py bootstrap --org "Your company" --admin-email you@example.com
```

`bootstrap` adds the starter rules and prints the two lines that connect the
first admin's machine. It is safe to run only once; later invites come from the
dashboard.

Open the dashboard through an SSH tunnel, since it only listens on the host
itself:

```bash
ssh -L 3000:127.0.0.1:3000 you@agents.example.com
# then browse to http://localhost:3000
```

Then, in the dashboard:

1. **Organisation**: set the server address to `https://agents.example.com`.
   Invites and install commands are built from it.
2. **Rules**: choose "Use the pilot set" to begin with a short list.
3. **Users**: invite people. Each invite is two lines to send privately.

> The Compose file and Dockerfiles in this repository were written alongside
> the manual steps below, which were run and checked. The containers
> themselves have not been built and run yet; expect to adjust small things
> on first use, and please report what you had to change.

## Option B: plain processes

Use this on a VM, or as the basis for Kubernetes manifests. It needs Python
3.10 or newer, Node 20 or newer, and a Postgres database.

**API**

```bash
python3 -m venv .venv
.venv/bin/pip install -r server/requirements.txt

export DJANGO_DEBUG=0
export DJANGO_SECRET_KEY=...            # openssl rand -hex 32
export ADMIN_API_TOKEN=...              # openssl rand -hex 32
export DJANGO_ALLOWED_HOSTS=agents.example.com,127.0.0.1
export DATABASE_URL=postgres://agov:password@db-host:5432/agov

cd server
../.venv/bin/python manage.py migrate --noinput
../.venv/bin/python manage.py bootstrap --org "Your company" --admin-email you@example.com
../.venv/bin/gunicorn governance.wsgi --bind 127.0.0.1:8000 --workers 3
```

Keep the `client/` folder next to `server/`: the API builds the client that
developers install from it. If it is missing, `/simple/` and `/download/`
answer 404.

**Dashboard**

```bash
cd dashboard
npm ci
npm run build
API_URL=http://127.0.0.1:8000 ADMIN_API_TOKEN=... npx next start -H 127.0.0.1 -p 3000
```

`ADMIN_API_TOKEN` must be the same value the API has. It stays on the
dashboard's server side and is never sent to the browser.

**In front**

Put any https reverse proxy in front of the API and forward only the four
client paths listed at the top. `deploy/Caddyfile` shows the rule; the same
idea works in nginx or an ingress.

Run both processes under your usual supervisor (systemd, Kubernetes). Running
more than one API process or replica is fine: they share nothing but the
database.

## Kubernetes notes

- One Deployment for the API and one for the dashboard, built from
  `server/Dockerfile` (context: the repository root) and `dashboard/Dockerfile`.
- Run `python manage.py migrate --noinput` as a Job or an init container before
  a new API version takes traffic.
- Ingress for the public host: only the four client paths, to the API service.
- Dashboard: an internal ingress behind your sign-in proxy, or no ingress and
  `kubectl port-forward`.
- Secrets: `DJANGO_SECRET_KEY`, `ADMIN_API_TOKEN`, `DATABASE_URL`.
- Readiness and liveness: `GET /healthz` on the API.

## Settings

| Variable | Used by | Meaning |
| --- | --- | --- |
| `DJANGO_DEBUG` | API | `0` in production. The two secrets below are then required |
| `DJANGO_SECRET_KEY` | API | Django's secret |
| `ADMIN_API_TOKEN` | API, dashboard | Shared secret between the dashboard's server side and the API |
| `DJANGO_ALLOWED_HOSTS` | API | Comma-separated host names the API answers to |
| `DATABASE_URL` | API | `postgres://user:password@host:5432/name`. SQLite when unset; do not use SQLite for a team |
| `API_URL` | dashboard | Where the dashboard reaches the API |

## Day to day

- **Upgrading the server:** deploy the new code and restart. Migrations run on
  start in the container; run `manage.py migrate` yourself otherwise. Starter
  rule groups are brought up to date by `manage.py sync_templates`, which keeps
  the rules you added and your on/off choices.
- **Releasing a client change:** raise `__version__` in
  `client/agov/__init__.py` and deploy. Machines pick it up within a day. The
  Users page shows each machine's client version. uv decides by version
  number, so a change without a new number reaches nobody.
- **Backups:** everything is in Postgres. Back that up; nothing else holds state.
- **Retention:** events are kept until you delete them. Decide how long you
  need them and delete older rows on a schedule (`core_event.occurred_at`).
- **A machine goes quiet:** the Users page shows when each machine last checked
  in. On the machine, `agov status` and `~/.agov/errors.log` say why.
- **Removing someone:** remove them on the Users page; their machine's token
  stops working at once. On the machine, `agov uninstall` removes the hooks,
  the background job and what the client added to Claude Code.

## Before you invite the whole team

- [ ] The API is reachable from a laptop outside the office network, over https.
- [ ] `/api/admin/status/` answers 404 or 401 from outside.
- [ ] The dashboard cannot be opened without your VPN, tunnel or sign-in proxy.
- [ ] The server address under Organisation starts with `https://`.
- [ ] Two people other than you have installed it and can see their own
      activity with `agov log`.
- [ ] The team has read the "For developers" page.
