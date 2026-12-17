# Agent governance

See what AI coding agents do across the team, and set the rules they work
under. Self-hosted: a small client on each developer machine, one API, one
dashboard. Nothing leaves your own infrastructure.

```
client/     Python, standard library only. Runs as a Claude Code hook.
server/     Django + Django REST Framework. Rules, users, events.
dashboard/  Next.js. Overview, Activity, Rules, Skills, Connectors, Users, Organisation.
```

## How it works

1. Claude Code runs `client/agov` before every prompt and every tool call.
2. The client checks the action against rules cached on the machine and
   answers allow, ask or deny. No network call sits in that path.
3. It appends a redacted event to a local queue and, at most once a minute,
   syncs in the background: rules down, events up.
4. The dashboard reads from the API.

In **monitor** mode the verdict is recorded and nothing is blocked. In
**enforce** mode deny and ask are applied.

## Run it locally

Needs Python 3.9+ and Node 20+. One command installs what is missing, creates
the database with the starter rules, and starts both servers:

```bash
bash start.sh            # add DEMO=1 in front to fill the dashboard with made-up activity
```

It prints a one-time invite for the first admin, opens the dashboard at
http://127.0.0.1:3000, and stops both servers on Ctrl+C. From another terminal:

```bash
bash start.sh status          # is it running?
bash start.sh restart         # pick up code changes, run migrations, load content/
bash start.sh restart-demo    # the same, and recreate the demo activity
bash start.sh stop
```

The same steps by hand:

```bash
python3 -m venv .venv
.venv/bin/pip install -r server/requirements-base.txt
.venv/bin/python server/manage.py migrate
.venv/bin/python server/manage.py bootstrap --org "Acme" --admin-email you@example.com
(cd dashboard && npm install)
.venv/bin/python server/manage.py runserver 127.0.0.1:8000      # terminal 1
cd dashboard && npm run dev                                     # terminal 2
```

Connect your own machine with the two lines the first start printed (or make
a fresh invite on the Users page):

```bash
uv tool install agov --default-index http://127.0.0.1:8000/simple/
agov setup --invite agov1.…
agov status
agov log
```

While working on the client itself, run it from the folder instead:
`python3 client/agov setup --invite agov1.… --no-service`.

Try the rules without an agent:

```bash
agov check Shell "git push --force origin main"
agov check FileRead .env
```

The demo activity covers two weeks: a pilot that starts with three people in
monitor mode, grows, and switches enforcement on for part of the team five
days ago. Verdicts come from running the real rules, so editing a rule and
running `bash start.sh restart-demo` shows its effect. The accounts come from
`content/demo_team.json` (name, work email, role) when that file exists,
otherwise ten invented people; the activity is invented either way, every row
is flagged as demo, and the dashboard shows a banner with a "Remove demo data"
button while any exists. `agov uninstall` removes the hooks and the background
service; `uv tool uninstall agov` removes the program.

## Onboarding

The dashboard's **Get started** page walks an admin through the rollout and
shows where each step stands. **For developers** is the page to share with the
team: what is recorded, what never is, and the two lines to run.

### Installing on a developer's machine

Inviting someone on the Users page gives two lines to send them privately:

```bash
uv tool install agov --default-index https://agents.example.internal/simple/
agov setup --invite agov1.eyJzIjoi…
```

- **The server is its own package index.** `/simple/agov/` is a standard
  Python index page and `/download/agov-<version>-py3-none-any.whl` is a wheel
  built on the fly from `client/agov`. Nothing is published to PyPI.
  `--default-index` makes uv ask this server and no other, so a public package
  that happens to be called `agov` can never be installed by mistake.
- **The invite code** carries the server address, the email and a one-time
  token. It works once and expires after seven days, so a code left in shell
  history is useless afterwards. "New invite" on the Users page makes another.
- **`agov setup`** installs the Claude Code hooks, connects the machine, pulls
  the rules, prints what is recorded and starts the background service.

### Skills and connectors

Every sync puts the organisation's switched-on skills and connectors into
Claude Code, and takes out the ones that were switched off:

- **Skills** are written to `~/.claude/skills/<name>/`.
- **Connectors** (remote MCP servers) are registered for all of the developer's
  projects through Claude Code's own command, `claude mcp add-json … --scope
  user`. The client never writes Claude Code's state file itself.
- **Only what the client added is ever changed or removed.** A skill folder or
  a server the developer already has, under the same name or (for servers) the
  same address, is left exactly as it is. `agov status` shows which is which.
- **Only remote https servers are accepted** (http for 127.0.0.1). The list can
  never make Claude Code start a local program.
- A running Claude Code session picks new servers up when it is restarted.

Like automatic updates, this is a way for the server to change what every
developer's agent can reach. An MCP server supplies tools and text to the
agent, so only add servers you would trust on every laptop.

### The background service

The hooks only run while an agent is in use. The service covers the rest:

| | |
| --- | --- |
| macOS | a per-user LaunchAgent, `~/Library/LaunchAgents/com.agov.client.plist` |
| Linux | a systemd user timer, `~/.config/systemd/user/agov.timer` |
| What it runs | `agov tick`, every 5 minutes and at login. It exits after a second or two |
| What a tick does | sends queued events, pulls rule, skill and connector changes, reports the machine as alive, and once a day runs `uv tool upgrade agov` against this server |
| Log | `~/.agov/service.log` |

Nothing runs as root, nothing listens on a port and nothing stays in memory.
`agov service status` shows whether it is running; `agov service uninstall`
removes it; `agov update --auto off` keeps the service but stops the updates.

**Automatic updates make this server a way to run code on every connected
machine.** That is what keeps the fleet current, and it is also the thing to
protect: whoever can change `client/agov` on the server, or the server itself,
can change what runs on developers' laptops. The client therefore only updates
over https (or from 127.0.0.1 during a local trial), and the starter rules stop
the agent itself from uninstalling the client or touching the service.

**Releasing a client change:** raise `__version__` in
`client/agov/__init__.py`. uv decides by version number and caches what it has
seen, so a change without a new number reaches nobody. The Users page shows
each machine's client version next to the current one.

### Without uv

```bash
curl -fsSL -o agov.pyz https://agents.example.internal/download/agov.pyz
python3 agov.pyz setup --invite agov1.eyJzIjoi…
```

One file, run with the Python already on the machine. `setup` copies it to
`~/.agov/bin/agov.pyz` and installs the same hooks and service. It does not
update itself: download it again to update. Use
`python3 ~/.agov/bin/agov.pyz` wherever this page says `agov`.

Set the address developers use under Organisation.

## Starter rules

`server/core/rule_templates.py` holds 12 starter groups for a team that ships
web services: secrets, cluster and cloud access, releases, shared and local
Git work, commit checks, databases, Python and Node dependencies, data leaving
the machine, destructive deletes, and the agent's own settings.
`client/tests/test_rules.py` lists everyday commands that must stay allowed and
ones that must ask or be denied; run it after changing a rule.

Begin with **Use the pilot set** on the Rules page. It leaves on only the few
deny rules for things that are hard to undo, so the first weeks produce signal
instead of noise. Switch the rest on as the recorded activity shows they would
not get in anyone's way.

Each template has a version. When it goes up, `start.sh` (through
`manage.py sync_templates`) replaces that group's starter rules on existing
installs and keeps rules added by hand.

## Skills and connectors from files

`content/skills/<name>/` and `content/connectors.json` are loaded into the
database each time `start.sh` runs. See `content/README.md`.

## What is collected

| Data | Leaves the machine |
| --- | --- |
| Developer, agent, session, repository, branch, time | Always |
| Tool and target (command or path), after redaction | Always |
| Verdict and the rule that matched | Always |
| Prompt text, after redaction | Only when "Collect prompt text" is on in Organisation |
| File contents, command output, diffs | Never |

Redaction (`client/agov/redact.py`) runs before anything is queued: private
keys, cloud and Git tokens, bearer tokens, `password=` style assignments,
passwords in URLs, and card numbers that pass the Luhn check.

## Rule patterns

| Tool | Pattern is matched against | Example |
| --- | --- | --- |
| Shell | The command, and each part of a chained command | `git push *--force*` |
| FileRead, FileWrite | The absolute path. `**` crosses folders, `~` is home | `**/.env`, `~/.ssh/**` |
| WebFetch | The URL | `*pastebin.com*` |
| MCP | `server/tool` | `orders/create*` |

The strictest matching verdict wins: deny, then ask, then allow. A shell
command that names a protected file (`cat .env`) is treated as a read of it.

## Limits to know about

- **Rules are pattern matches, not a sandbox.** They stop mistakes and careless
  actions. Keep secret scanning, branch protection and least-privilege
  credentials as the real controls.
- **The hook fails open.** If the client crashes, the agent carries on and the
  error goes to `~/.agov/errors.log`.
- **Claude Code only.** Codex and Cursor need an adapter in
  `client/agov/adapters.py` and an installer in `client/agov/install.py`.
- **Connectors need a sign-in per developer.** The client registers each
  server; the developer still runs `/mcp` once per server to authorise it.
- **The dashboard has no sign-in yet.** It binds to 127.0.0.1 and talks to the
  API with one admin token held on its server side. Put Google Workspace
  sign-in in front of it before anyone else can reach it.
- **A developer can remove the hooks and the service.** The Users page shows
  it; managed settings (and MDM for the LaunchAgent) are the way to prevent it.
- **The background service has not been run on a real Mac yet.** The LaunchAgent
  file and the `launchctl` calls are covered by tests with `launchctl` stood in
  for; installing with uv, setup, ticks and self-update were run for real on
  Linux.

## Configuration

| Variable | Where | Meaning |
| --- | --- | --- |
| `DJANGO_DEBUG` | server | `1` for local work. With `0`, the two secrets below are required |
| `DJANGO_SECRET_KEY` | server | Django secret |
| `ADMIN_API_TOKEN` | server, dashboard | Shared secret between the dashboard's server side and the API |
| `DATABASE_URL` | server | `postgres://user:pass@host:5432/name`. SQLite when unset |
| `DJANGO_ALLOWED_HOSTS` | server | Comma-separated host names |
| `API_URL` | dashboard | Where the API runs |
| `AGOV_HOME` | client | Where the client keeps its files. Default `~/.agov` |

## Deploying it for a team

See [docs/DEPLOY.md](docs/DEPLOY.md): Docker Compose or plain processes,
Postgres, https, and what must and must not be reachable from outside.

## Tests

```bash
.venv/bin/python server/manage.py test core
(cd client && python3 -m unittest discover -s tests -t .)
(cd dashboard && npm run typecheck)
```
