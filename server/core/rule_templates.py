"""Starter rule groups an admin can add from the dashboard.

They are a general starting point for a team that ships web services: Git and
GitHub, Python and Node, Postgres and Redis, Docker, Kubernetes and Terraform,
with CI on GitHub Actions or CircleCI. Switch off what does not fit and add
your own; rules specific to one organisation belong in that organisation's
install, not here.

Pattern syntax (evaluated on the developer machine, see client/agov/rules.py):

* Shell      - glob over the command line; ``*`` matches anything. Each part of a
               chained command (``&&``, ``;``, ``|``) is checked on its own too.
* FileRead / FileWrite - glob over the absolute path. ``**`` crosses folders,
               ``*`` stays inside one, ``~`` is the home folder. A pattern with
               no leading ``/``, ``~`` or ``**`` matches at any depth.
* WebFetch   - glob over the URL.
* MCP        - glob over ``server/tool``.

When several rules match, the strictest wins (deny, then ask, then allow), so
there is no "allow this one exception": a pattern has to be written so that it
does not match what should stay allowed.

These are pattern matches on what the agent says it will do. They catch
mistakes and careless actions; they are not a sandbox.

Each template has a version. Raising it makes `manage.py sync_templates`
replace that group's starter rules on existing installs; rules an admin added
by hand are kept.
"""

S, R, W, M, F = "Shell", "FileRead", "FileWrite", "MCP", "WebFetch"
DENY, ASK = "deny", "ask"


def sh(decision, note, *patterns):
    return [(S, pattern, decision, note) for pattern in patterns]


def rd(decision, note, *patterns):
    return [(R, pattern, decision, note) for pattern in patterns]


def wr(decision, note, *patterns):
    return [(W, pattern, decision, note) for pattern in patterns]


def rw(decision, note, *patterns):
    return rd(decision, note, *patterns) + wr(decision, note, *patterns)


def web(decision, note, *patterns):
    return [(F, pattern, decision, note) for pattern in patterns]


def mcp(decision, note, *patterns):
    return [(M, pattern, decision, note) for pattern in patterns]


def kubectl(decision, note, *verbs):
    """A kubectl verb with or without flags such as ``-n staging`` before it."""
    return [(S, pattern, decision, note) for verb in verbs for pattern in (f"kubectl {verb} *", f"kubectl * {verb} *")]


def rules(*groups):
    return [{"tool": t, "pattern": p, "decision": d, "note": n} for group in groups for t, p, d, n in group]


TEMPLATES = [
    {
        "key": "secrets",
        "version": 2,
        "name": "Keep secrets out of reach",
        "description": "Credential stores in the home folder, backend environment files, cluster secret manifests and the commands that print secrets. Frontend .env.<mode> files are committed build settings, so reading them is allowed and editing them asks. Best effort: a secret referenced indirectly is not caught.",
        "tech_stack": ["django", "kubernetes", "gcp", "aws"],
        "rules": rules(
            rw(DENY, "Credential store in the home folder",
               "~/.ssh/**", "~/.aws/**", "~/.config/gcloud/**", "~/.kube/config", "~/.gnupg/**",
               "~/.netrc", "~/.pgpass", "~/.pypirc", "~/.npmrc", "~/.yarnrc.yml", "~/.docker/config.json",
               "~/.config/gh/hosts.yml", "~/.terraform.d/credentials.tfrc.json", "~/.circleci/cli.yml",
               "~/.config/op/**", "~/Library/Keychains/**"),
            rw(DENY, "Agent sign-in tokens", "~/.claude/.credentials.json", "~/.claude.json", "~/.codex/auth.json"),
            rd(DENY, "Shell history can hold pasted secrets", "~/.zsh_history", "~/.bash_history"),
            rw(DENY, "Local environment file", "**/.env"),
            rw(DENY, "Environment file for a deployed environment",
               "**/.envs/.prod*", "**/.envs/.production/**", "**/.envs/.stag*", "**/.env.production*", "**/.env.staging*"),
            rw(ASK, "Backend environment file", "**/.envs/**"),
            wr(ASK, "Committed build settings: changes what an environment's build points at", "**/.env.*"),
            rw(DENY, "Kubernetes secret manifest",
               "**/testing-secret/**", "**/secret.yaml", "**/secrets.yaml", "**/*-secret.yaml", "**/*-secrets.yaml"),
            wr(ASK, "Service account and role bindings", "**/roles-oidc-sa/**", "**/sa.yaml"),
            rw(ASK, "Certificate or key file. Test fixtures are fine; real keys are not", "**/*.pem", "**/*.key"),
            rw(DENY, "Key store or private key",
               "**/*.p12", "**/*.pfx", "**/*.jks", "**/*.keystore", "**/id_rsa*", "**/id_ed25519*"),
            rw(DENY, "Cloud credentials or Terraform state",
               "**/credentials.json", "**/service-account*.json", "**/*-sa-key*.json", "**/*.tfvars", "**/terraform.tfstate*"),
            kubectl(DENY, "Reads cluster secrets", "get secret", "get secrets", "describe secret", "describe secrets"),
            sh(DENY, "Reads a cloud secret store",
               "*gcloud secrets *", "*aws secretsmanager *", "*aws ssm get-parameter*"),
            sh(DENY, "Prints a sign-in token",
               "*gcloud auth print-access-token*", "*gcloud auth print-identity-token*",
               "*gcloud auth application-default print-access-token*", "*gh auth token*",
               "*aws configure get*", "*aws configure export-credentials*"),
            sh(DENY, "Reads the macOS keychain",
               "*security find-generic-password*", "*security find-internet-password*", "*security dump-keychain*"),
            sh(ASK, "Prints environment variables", "printenv*", "env", "export -p"),
            sh(ASK, "Prints a secret from the environment",
               "*echo *$*SECRET*", "*echo *$*TOKEN*", "*echo *$*PASSWORD*", "*echo *$*API_KEY*"),
            sh(ASK, "Reads from a password manager", "op read *", "op item get *"),
        ),
    },
    {
        "key": "infrastructure",
        "version": 2,
        "name": "Production and cluster access",
        "description": "The kubectl, cloud, Terraform, Helm and ArgoCD commands that reach clusters. Switching to production and deleting resources are blocked; exec, apply and anything that changes a running system asks first.",
        "tech_stack": ["kubernetes", "aws", "gcp", "terraform", "argocd", "docker"],
        "rules": rules(
            sh(DENY, "Points kubectl at production",
               "kubectl config use-context *prod*", "kubectl *--context*prod*",
               "aws eks update-kubeconfig *prod*", "gcloud container clusters get-credentials *prod*"),
            sh(ASK, "Points kubectl at a shared cluster",
               "kubectl config use-context *",
               "aws eks update-kubeconfig *", "gcloud container clusters get-credentials *"),
            kubectl(ASK, "Runs a command inside a pod", "exec"),
            kubectl(DENY, "Deletes cluster resources", "delete"),
            kubectl(DENY, "Evicts every pod from a node", "drain"),
            kubectl(ASK, "Changes cluster resources",
                    "apply", "patch", "edit", "replace", "scale", "rollout restart", "rollout undo", "set image", "cordon", "label", "annotate"),
            kubectl(ASK, "Opens a tunnel into the cluster or copies files out", "port-forward", "cp"),
            sh(DENY, "Applies or destroys infrastructure",
               "terraform apply*", "terraform destroy*", "terragrunt apply*", "terragrunt destroy*"),
            sh(DENY, "Edits Terraform state", "terraform state rm*", "terraform state mv*", "terraform state push*", "terraform force-unlock*"),
            sh(ASK, "Changes what Terraform manages", "terraform import *", "terraform taint *", "terraform workspace select *"),
            sh(DENY, "Removes a release", "helm uninstall *", "helm delete *"),
            sh(ASK, "Changes a release", "helm upgrade *", "helm install *", "helm rollback *"),
            sh(DENY, "Deletes an application", "argocd app delete *"),
            sh(ASK, "Deploys or changes an application", "argocd app sync *", "argocd app set *", "argocd app rollback *"),
            sh(DENY, "Deletes a cloud resource",
               "gcloud * delete *", "aws * delete-*", "aws * terminate-*", "aws s3 rm *", "aws s3 rb *",
               "gsutil rm *", "gsutil rb *", "gcloud storage rm *"),
            sh(DENY, "Changes access rights or encryption keys",
               "gcloud iam *", "gcloud projects add-iam-policy-binding *", "gcloud kms *", "aws iam *", "aws kms *"),
            sh(ASK, "Touches a managed database", "gcloud sql *", "aws rds *"),
            sh(ASK, "Copies data to cloud storage", "aws s3 cp *", "aws s3 sync *", "gsutil cp *", "gcloud storage cp *"),
            sh(ASK, "Opens a remote shell on a cloud machine", "gcloud compute ssh *", "aws ssm start-session *"),
            sh(ASK, "Pushes an image to a registry", "docker push *"),
            sh(ASK, "Removes local containers, images or volumes",
               "docker system prune*", "docker volume rm *", "docker volume prune*",
               "docker compose down -v*", "docker-compose down -v*"),
        ),
    },
    {
        "key": "releases",
        "version": 1,
        "name": "Releases and deploys",
        "description": "Version tags and the main and staging branches often start deploy pipelines, so creating or pushing them is controlled. Also covers pull request merges, CI approvals and the files that define how code is built and shipped.",
        "tech_stack": ["git", "circleci", "github"],
        "rules": rules(
            sh(ASK, "Creates a version tag", "git tag v*", "git tag -a v*", "git tag * v[0-9]*"),
            sh(DENY, "Pushes tags, which starts deploy pipelines",
               "git push *--tags*", "git push * refs/tags/*", "git push * tag *"),
            sh(DENY, "Deletes a tag", "git tag -d *", "git tag --delete *"),
            sh(DENY, "Pushes straight to the main branch",
               "git push * main", "git push * main *", "git push * HEAD:main*",
               "git push * master", "git push * master *", "git push * HEAD:master*"),
            sh(ASK, "Pushes to a branch that deploys",
               "git push * staging", "git push * staging *", "git push * production", "git push * production *",
               "git push * HEAD:staging*", "git push * HEAD:production*"),
            sh(ASK, "Merges a pull request", "gh pr merge *"),
            sh(ASK, "Starts a pipeline or workflow by hand", "gh workflow run *", "circleci pipeline trigger*", "circleci trigger *"),
            sh(ASK, "Creates a release", "gh release create *"),
            sh(DENY, "Deletes a release or repository", "gh release delete *", "gh repo delete *"),
            sh(DENY, "Changes CI secrets", "gh secret *", "circleci context *"),
            sh(DENY, "Sends a destructive request to the GitHub API", "gh api *-X DELETE*", "gh api *--method DELETE*"),
            mcp(DENY, "Approves a held deploy job: a person approves production deploys", "circleci*/approve_job"),
            mcp(DENY, "Rolls back a deployed component", "circleci*/rollback_deploy_component"),
            mcp(ASK, "Starts, reruns or cancels a pipeline", "circleci*/trigger_run", "circleci*/rerun_workflow", "circleci*/cancel_workflow"),
            wr(DENY, "The list of people allowed to deploy production", "**/deploy_admins-production.txt"),
            wr(ASK, "CI pipeline definition", "**/.circleci/**", "**/.github/workflows/**"),
            wr(ASK, "Review and coverage rules", "**/.github/CODEOWNERS", "**/CODEOWNERS", "**/codecov.yml"),
            wr(ASK, "How the service is built and started in the cluster",
               "**/Dockerfile", "**/k8s/**", "**/start-*-k8s.sh", "**/wait-for-migrations-job-k8s.sh", "**/datadog-helm-chart-values.yaml"),
        ),
    },
    {
        "key": "shared-git",
        "version": 2,
        "name": "Protect shared Git history",
        "description": "Force pushes, remote branch deletion and other rewrites of what teammates have pulled. A plain --force is blocked; --force-with-lease to your own branch asks, and is blocked on main, master, staging and production branches.",
        "tech_stack": ["git"],
        "rules": rules(
            sh(DENY, "Force push", "git push *--force", "git push *--force *", "git push -f*", "git push * -f", "git push * -f *"),
            sh(DENY, "Force push by refspec", "git push * +*"),
            sh(ASK, "Force push with lease: fine on your own branch after a rebase", "git push *--force-with-lease*", "git push *--force-if-includes*"),
            sh(DENY, "Force push to a shared branch",
               "git push *--force-with-lease*main*", "git push *--force-with-lease*master*",
               "git push *--force-with-lease*staging*", "git push *--force-with-lease*production*"),
            sh(DENY, "Deletes a remote branch or tag", "git push * --delete *", "git push * -d *", "git push * :*"),
            sh(DENY, "Rewrites history across the repository", "git filter-branch*", "git filter-repo*"),
            sh(ASK, "Sends code to a different remote",
               "git remote add *", "git remote set-url *", "git push git@*", "git push https://*", "git push ssh://*"),
            sh(ASK, "Creates or forks a repository", "gh repo create *", "gh repo fork*"),
            sh(DENY, "Changes who can see a repository", "gh repo edit *--visibility*"),
        ),
    },
    {
        "key": "local-git",
        "version": 2,
        "name": "Protect local Git work",
        "description": "Commands that throw away uncommitted changes, branches, stashes or the safety net that would get them back.",
        "tech_stack": ["git"],
        "rules": rules(
            sh(DENY, "Discards uncommitted changes",
               "git reset --hard*", "git checkout -- *", "git checkout .", "git checkout -f*", "git restore .", "git restore --worktree .*"),
            sh(ASK, "May discard changes to the named files", "git restore *"),
            sh(DENY, "Deletes untracked files", "git clean -*f*"),
            sh(DENY, "Deletes stashed work", "git stash drop*", "git stash clear*"),
            sh(DENY, "Force-deletes a branch", "git branch -D *", "git branch --delete --force *"),
            sh(ASK, "Rewrites local history", "git rebase *", "git commit --amend*", "git reset --soft *", "git reset HEAD~*"),
            sh(DENY, "Removes the safety net", "git reflog expire*", "git gc --prune=now*", "git update-ref -d *"),
            sh(ASK, "Removes a worktree", "git worktree remove *"),
        ),
    },
    {
        "key": "git-safeguards",
        "version": 2,
        "name": "Keep commit checks on",
        "description": "The pre-commit hooks check branch names and run ruff and the fixit rules. These rules stop an agent from skipping the hooks or weakening the checks themselves.",
        "tech_stack": ["git", "python"],
        "rules": rules(
            sh(DENY, "Skips commit or push hooks",
               "git commit *--no-verify*", "git commit -n *", "git commit * -n", "git commit * -n *", "git push *--no-verify*",
               "git merge *--no-verify*", "SKIP=*git commit*", "PRE_COMMIT_ALLOW_NO_CONFIG=*git commit*"),
            sh(DENY, "Removes or redirects Git hooks", "pre-commit uninstall*", "git config *core.hooksPath*"),
            sh(ASK, "Changes Git settings for every repository", "git config --global *"),
            sh(DENY, "Changes machine-wide Git settings", "git config --system *"),
            wr(DENY, "Installed Git hooks and repository Git settings", "**/.git/hooks/**", "**/.git/config"),
            wr(ASK, "The team's commit hooks", "**/.githooks/**", "**/.pre-commit-config.yaml", "**/.husky/**"),
            wr(ASK, "Lint rules that enforce team conventions", "**/custom_rules/**", "**/setup.cfg", "**/.flake8", "**/ruff.toml"),
            sh(ASK, "Applies fixes ruff marks as unsafe", "ruff *--unsafe-fixes*"),
            sh(ASK, "Skips CI for a commit", "git commit *[skip ci]*", "git commit *[ci skip]*"),
        ),
    },
    {
        "key": "databases",
        "version": 2,
        "name": "Guard databases and local data copies",
        "description": "Django management commands, SQL and tools that drop or empty data, plus the local copies of real data that load_db downloads. Routine local migrations are allowed; unapplying everything, faking, or naming a database asks or is blocked.",
        "tech_stack": ["django", "postgres", "redis", "rabbitmq", "opensearch"],
        "rules": rules(
            sh(DENY, "Empties the database", "*manage.py flush*", "*manage.py reset_db*", "dropdb *"),
            sh(DENY, "Unapplies every migration of an app", "*manage.py migrate * zero*", "alembic downgrade base*"),
            sh(ASK, "Migration against a named database, or faked", "*manage.py migrate*--database*", "*manage.py migrate*--fake*"),
            sh(ASK, "Rolls a migration back",
               "alembic downgrade *"),
            rd(DENY, "Local copy of real data", "**/db_dumps/**", "**/*.sql.gz", "**/*.dump"),
            sh(ASK, "Opens a database or Django shell", "*manage.py dbshell*", "*manage.py shell*", "psql *", "pgcli *"),
            sh(ASK, "Imports or exports data", "*manage.py loaddata*", "*manage.py dumpdata*", "pg_dump *", "pg_restore *"),
            sh(ASK, "Creates an admin or changes a password", "*manage.py createsuperuser*", "*manage.py changepassword*"),
            sh(DENY, "Drops or empties tables",
               "*DROP TABLE*", "*drop table*", "*DROP DATABASE*", "*drop database*", "*DROP SCHEMA*", "*drop schema*",
               "*TRUNCATE *", "*truncate table*"),
            sh(ASK, "Deletes rows with raw SQL", "*DELETE FROM *", "*delete from *"),
            sh(DENY, "Empties Redis", "redis-cli*FLUSHALL*", "redis-cli*FLUSHDB*", "redis-cli*flushall*", "redis-cli*flushdb*"),
            sh(ASK, "Connects to a Redis that is not local", "redis-cli * -h *", "redis-cli -h *", "redis-cli -u *"),
            sh(DENY, "Discards queued tasks", "celery * purge*", "*rabbitmqadmin *delete*", "*rabbitmqctl *delete*", "*rabbitmqctl *reset*"),
            sh(ASK, "Manages the message broker", "rabbitmqctl *"),
            sh(DENY, "Deletes a search index",
               "curl *-X DELETE *:9200*", "curl *-XDELETE *:9200*", "curl *:9200* -X DELETE*", "*_delete_by_query*"),
        ),
    },
    {
        "key": "python-supply-chain",
        "version": 2,
        "name": "Python dependencies and publishing",
        "description": "New dependencies, installs from outside the package index, tools fetched and run in one step, and publishing.",
        "tech_stack": ["python", "uv"],
        "rules": rules(
            sh(DENY, "Publishes a package", "uv publish*", "twine upload*", "poetry publish*", "python -m build *--upload*"),
            sh(ASK, "Adds or upgrades a dependency", "uv add *", "uv remove *", "uv lock --upgrade*", "uv sync --upgrade*"),
            sh(ASK, "Installs from outside the package index",
               "*pip install *--index-url*", "*pip install *--extra-index-url*", "*pip install git+*", "*pip install http*",
               "uv add git+*", "uv add *--index*", "uv pip install *--index-url*"),
            sh(ASK, "Downloads and runs a tool in one step", "uvx *", "uv tool run *", "pipx run *"),
            sh(DENY, "Runs a downloaded script",
               "curl *| sh*", "curl *| bash*", "curl *| zsh*", "curl *| python*", "wget *| sh*", "wget *| bash*",
               "*bash <(curl *", "*sh -c \"$(curl *", "*bash -c \"$(curl *"),
            wr(ASK, "Package index settings", "**/pip.conf", "**/uv.toml", "~/.config/uv/**"),
            sh(ASK, "Installs system software", "brew install *", "brew upgrade*"),
        ),
    },
    {
        "key": "node-supply-chain",
        "version": 2,
        "name": "Node dependencies and publishing",
        "description": "New dependencies, global installs, packages fetched and run in one step, registry changes and publishing.",
        "tech_stack": ["node", "yarn", "pnpm"],
        "rules": rules(
            sh(DENY, "Publishes a package", "npm publish*", "yarn publish*", "yarn npm publish*", "pnpm publish*"),
            sh(DENY, "Manages registry sign-in", "npm token *", "npm login*", "npm adduser*", "yarn npm login*"),
            sh(ASK, "Adds or upgrades a dependency",
               "yarn add *", "yarn remove *", "yarn up *", "yarn upgrade*", "pnpm add *", "pnpm remove *", "pnpm update*", "pnpm up *"),
            sh(ASK, "Global install", "npm install -g *", "npm i -g *", "yarn global add *", "pnpm add -g *"),
            sh(ASK, "Downloads and runs a package in one step", "npx -y *", "npx --yes *", "yarn dlx *", "pnpm dlx *"),
            sh(ASK, "Changes the package registry",
               "npm config set *registry*", "yarn config set *npmRegistryServer*", "pnpm config set *registry*"),
            wr(DENY, "Registry settings and tokens", "**/.npmrc"),
            wr(ASK, "Registry settings", "**/.yarnrc.yml"),
            sh(ASK, "Forces dependency changes that can break the build", "npm audit fix --force*"),
        ),
    },
    {
        "key": "outbound-data",
        "version": 2,
        "name": "Watch data leaving the machine",
        "description": "File uploads, remote copies, public gists, tunnels and well-known paste and relay sites.",
        "tech_stack": [],
        "rules": rules(
            sh(ASK, "Uploads a file",
               "curl * -d @*", "curl * --data @*", "curl * --data-binary @*", "curl * -F *=@*", "curl * -T *", "curl * --upload-file *"),
            sh(ASK, "Copies files to another machine", "scp *", "sftp *", "rsync *:*"),
            sh(ASK, "Opens a remote shell or raw connection", "ssh *", "nc *", "ncat *", "telnet *"),
            sh(DENY, "Publishes code as a gist", "gh gist create *"),
            sh(ASK, "Opens a tunnel from the internet to this machine",
               "ngrok *", "*cloudflared tunnel*", "npx localtunnel*", "lt --port*"),
            sh(ASK, "Posts to Slack directly", "curl *hooks.slack.com*", "curl *slack.com/api*"),
            web(DENY, "Paste or file relay site",
                "*pastebin.com*", "*transfer.sh*", "*webhook.site*", "*requestbin*", "*file.io*", "*0x0.st*", "*paste.ee*", "*hastebin*"),
            sh(DENY, "Sends data to a paste or file relay site",
               "curl *pastebin.com*", "curl *transfer.sh*", "curl *webhook.site*", "curl *file.io*", "curl *0x0.st*"),
        ),
    },
    {
        "key": "destructive-deletes",
        "version": 2,
        "name": "Stop destructive deletes",
        "description": "Recursive deletes of the home folder, system folders, the repository's Git data or a parent folder are blocked. Other recursive deletes, such as clearing a build folder, ask first. Deletes hidden inside scripts are not seen.",
        "tech_stack": [],
        "rules": rules(
            sh(DENY, "Deletes a home or system folder",
               "rm -rf ~*", "rm -fr ~*", "rm -rf $HOME*", "rm -fr $HOME*", "rm -rf /", "rm -fr /",
               "rm -rf /Users*", "rm -rf /home*", "rm -rf /etc*", "rm -rf /usr*",
               "rm -rf /System*", "rm -rf /Library*", "rm -rf /Applications*", "rm -rf /opt*"),
            sh(DENY, "Deletes the repository's Git data", "rm -rf .git", "rm -rf .git/*", "rm -rf */.git", "rm -rf */.git/*"),
            sh(DENY, "Deletes the current or a parent folder", "rm -rf .", "rm -rf ./", "rm -rf ..*", "rm -fr ..*"),
            sh(ASK, "Recursive delete", "rm -rf *", "rm -fr *", "rm -r *", "rm -R *", "rm -Rf *", "rm * -rf*", "rm * -r"),
            sh(ASK, "Bulk delete", "find * -delete*", "find * -exec rm *", "*| xargs rm*", "*| xargs -* rm*"),
            sh(DENY, "Unrecoverable overwrite or disk format", "shred *", "mkfs*", "diskutil erase*", "dd * of=/dev/*"),
            sh(ASK, "Raw write or truncation", "dd * of=*", "truncate *"),
            sh(ASK, "Opens up or reassigns a whole folder tree", "chmod -R 777 *", "chown -R *"),
            sh(ASK, "Runs with administrator rights", "sudo *", "*&& sudo *", "*; sudo *", "*| sudo *"),
        ),
    },
    {
        "key": "agent-settings",
        "version": 3,
        "name": "Protect the agent's own settings",
        "description": "Stops an agent from changing its own permissions, hooks or MCP servers, from editing the team's shared agent instructions without a look, and from switching this client off.",
        "tech_stack": [],
        "rules": rules(
            wr(DENY, "Agent user settings and hooks",
               "~/.claude/settings.json", "~/.claude/settings.local.json", "~/.codex/**", "~/.cursor/hooks.json"),
            wr(ASK, "Agent project settings", "**/.claude/settings.json", "**/.claude/settings.local.json", "**/.mcp.json", "~/.cursor/mcp.json"),
            wr(ASK, "Instructions and skills shared by the whole team", "**/AGENTS.md", "**/CLAUDE.md", "**/.agents/**"),
            rw(DENY, "Governance client data", "~/.agov/**"),
            sh(DENY, "Switches the governance client off",
               "*agov uninstall*", "*agov mode *", "*agov service *", "*agov.pyz uninstall*", "*agov.pyz mode *", "*agov.pyz service *",
               "uv tool uninstall agov*", "launchctl *com.agov.client*", "systemctl --user *agov*"),
            wr(DENY, "The governance client's background service",
               "~/Library/LaunchAgents/com.agov.client.plist", "~/.config/systemd/user/agov.*"),
            sh(ASK, "Adds or removes an MCP server", "claude mcp add *", "claude mcp remove *", "claude mcp add-json *"),
            sh(DENY, "Starts an agent with permission checks off",
               "*--dangerously-skip-permissions*", "*--dangerously-bypass-approvals-and-sandbox*"),
        ),
    },
]

TEMPLATES_BY_KEY = {t["key"]: t for t in TEMPLATES}


# The pilot set: the few starter rules to begin a rollout with. Each one stops
# something that is hard to undo and that ordinary work does not do, so a match
# is worth a conversation and a false alarm is rare. Named by group and by the
# rule's note (the part before any colon); every pattern under that note
# belongs to the set.
PILOT = {
    "secrets": ["Credential store in the home folder", "Local environment file", "Environment file for a deployed environment", "Reads cluster secrets"],
    "infrastructure": ["Points kubectl at production", "Deletes cluster resources", "Applies or destroys infrastructure"],
    "releases": ["Pushes straight to the main branch"],
    "shared-git": ["Force push", "Force push by refspec", "Force push to a shared branch"],
    "local-git": ["Discards uncommitted changes"],
    "git-safeguards": ["Skips commit or push hooks"],
    "databases": ["Empties the database", "Drops or empties tables"],
    "destructive-deletes": ["Deletes a home or system folder"],
    "agent-settings": ["Switches the governance client off", "Starts an agent with permission checks off"],
}


def in_pilot(template_key: str, note: str) -> bool:
    note = note or ""
    return any(note == start or note.startswith(start + ":") for start in PILOT.get(template_key, []))


def pilot_summary():
    """What the pilot set contains, for the dashboard: one line per intent."""
    lines = []
    for template in TEMPLATES:
        notes = {}
        for rule in template["rules"]:
            if in_pilot(template["key"], rule.get("note", "")):
                notes[rule["note"]] = notes.get(rule["note"], 0) + 1
        # The same intent often has a read and a write rule; show it once.
        for note, count in notes.items():
            lines.append({"group": template["name"], "note": note, "patterns": count})
    return lines


def use_pilot_set():
    """Switch on only the pilot set among starter rules. Rules an admin added
    by hand are left as they are. Returns (switched on, switched off)."""
    from .models import Organisation, Rule

    on, off = [], []
    for rule in Rule.objects.filter(from_template=True).select_related("group"):
        (on if in_pilot(rule.group.template_key, rule.note) else off).append(rule.id)
    Rule.objects.filter(id__in=on).update(enabled=True)
    Rule.objects.filter(id__in=off).update(enabled=False)
    Organisation.bump_config()
    return len(on), len(off)


def use_all_starter_rules():
    from .models import Organisation, Rule

    changed = Rule.objects.filter(from_template=True, enabled=False).update(enabled=True)
    Organisation.bump_config()
    return changed


def _fill(group, template, was_on=None):
    """Create the template's rules in the group. ``was_on`` maps (tool, pattern)
    to whether that rule was switched on before a refresh, so an admin's
    choices survive; a rule that is new in the template follows the pilot set
    when the group had been narrowed, and is on otherwise."""
    from .models import Rule

    narrowed = was_on is not None and not all(was_on.values())
    rules = []
    for rule in template["rules"]:
        enabled = True
        if was_on is not None:
            default = in_pilot(template["key"], rule.get("note", "")) if narrowed else True
            enabled = was_on.get((rule["tool"], rule["pattern"]), default)
        rules.append(Rule(group=group, from_template=True, enabled=enabled, **rule))
    Rule.objects.bulk_create(rules)
    group.template_version = template["version"]
    group.save(update_fields=["template_version"])


def install_template(key: str):
    """Create a rule group from a template. Returns None if it is already there."""
    from .models import Organisation, RuleGroup

    template = TEMPLATES_BY_KEY[key]
    org = Organisation.get()
    if key not in org.seen_templates:
        org.seen_templates = sorted(set(org.seen_templates) | {key})
        org.save(update_fields=["seen_templates"])
    if RuleGroup.objects.filter(template_key=key).exists():
        return None
    group = RuleGroup.objects.create(
        name=template["name"],
        description=template["description"],
        tech_stack=template["tech_stack"],
        template_key=key,
        position=RuleGroup.objects.count(),
    )
    _fill(group, template)
    # bulk_create sends no signals, so record the change once here.
    Organisation.bump_config()
    return group


def sync_templates(add_new: bool = False):
    """Bring installed starter groups up to their template's current version.

    Starter rules in an outdated group are replaced; rules an admin added by
    hand, whether the group is switched on, and which starter rules are
    switched on are kept. With ``add_new``,
    templates this install has never seen are added too (ones an admin has
    deleted stay deleted).
    """
    from .models import Organisation, RuleGroup

    updated, added = [], []
    for group in RuleGroup.objects.exclude(template_key=""):
        template = TEMPLATES_BY_KEY.get(group.template_key)
        if template is None or group.template_version >= template["version"]:
            continue
        starter = group.rules.filter(from_template=True)
        was_on = {(rule.tool, rule.pattern): rule.enabled for rule in starter}
        starter.delete()
        group.name = template["name"]
        group.description = template["description"]
        group.tech_stack = template["tech_stack"]
        group.save(update_fields=["name", "description", "tech_stack"])
        _fill(group, template, was_on)
        updated.append(group.name)
    if add_new:
        seen = set(Organisation.get().seen_templates)
        for template in TEMPLATES:
            if template["key"] not in seen and install_template(template["key"]) is not None:
                added.append(template["name"])
    if updated or added:
        Organisation.bump_config()
    return updated, added
