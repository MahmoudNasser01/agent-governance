"use client";

import { Loading, Notice, PageHeader } from "@/components/ui";
import { useApi } from "@/lib/api";
import { setupCommands, setupCommandsWithoutUv, type Onboarding } from "@/lib/types";

// The page a developer reads before installing the client: what it is, what it
// records, what they have to do. Written to be shared as a link.
export default function DevelopersPage() {
  const { data, error, loading } = useApi<Onboarding>("onboarding");

  if (loading) return <Loading />;
  if (error || !data) return <Notice>{error ?? "No data."}</Notice>;

  const enforcing = data.enforcement === "enforce";
  const choice = data.enforcement === "developer_choice";

  return (
    <>
      <PageHeader
        title="For developers"
        summary={`What ${data.organisation} records when you use an AI coding agent, and the one thing you need to do.`}
      />

      <div className="prose">
        <h2>What this is</h2>
        <p>
          A small client runs as a hook inside Claude Code. Before each prompt and each tool call it checks the action against the
          team&apos;s rules on your machine, then notes what happened. It exists so a careless agent action, such as a force push, a
          read of a credentials file or a command against production, is caught before it runs.
        </p>

        <h2>What is recorded</h2>
        <div className="panel table-scroll">
          <table>
            <thead>
              <tr>
                <th>About each action</th>
                <th>Recorded</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Your prompt</td>
                <td>
                  {data.capture_prompts
                    ? "Its text, after secrets and card numbers are redacted on your machine."
                    : "Its length only. The text never leaves your machine."}
                </td>
              </tr>
              <tr>
                <td>Tool calls</td>
                <td>The tool, and the command or file path it was used on. Secrets in commands are redacted before anything is stored.</td>
              </tr>
              <tr>
                <td>The verdict</td>
                <td>Allowed, asked or denied, and which rule matched.</td>
              </tr>
              <tr>
                <td>Context</td>
                <td>Repository and branch name, session id, time, your work email.</td>
              </tr>
              <tr>
                <td>File contents, command output, diffs</td>
                <td>
                  <strong>Never.</strong>
                </td>
              </tr>
              <tr>
                <td>Anything you do outside the agent</td>
                <td>
                  <strong>Never.</strong> Commands you type yourself are not seen.
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          You can read everything recorded about you at any time with <code>log</code> (below). It is the same data the server
          receives.
        </p>

        <h2>What you need to do</h2>
        <p>Run the two lines from your invite, once. They look like this:</p>
        <pre>{setupCommands(data.public_url)}</pre>
        <p>
          The first line installs the client with <a href="https://docs.astral.sh/uv/">uv</a>, from this server only. The second
          installs the hooks, connects your machine and pulls the rules. A backup of your Claude Code settings is kept next to the
          original. After that, use Claude Code as usual.
        </p>
        <p>
          If your shell says <code>agov</code> is not found, run <code>uv tool update-shell</code> and open a new terminal.
        </p>
        <details className="small">
          <summary>Without uv</summary>
          <pre>{setupCommandsWithoutUv(data.public_url)}</pre>
          <p>
            One file, run with the Python already on your machine. Use <code>python3 ~/.agov/bin/agov.pyz</code> wherever this page
            says <code>agov</code>. It does not update itself.
          </p>
        </details>

        <h2>What is added to Claude Code</h2>
        <p>
          Besides the hooks, the client adds the organisation&apos;s skills to <code>~/.claude/skills</code> and its connectors (MCP
          servers) to your Claude Code, for all your projects. <code>agov status</code> lists exactly which ones it added. Anything
          you set up yourself is never changed: if you already have a server with the same name or address, yours stays and the
          organisation&apos;s copy is skipped.
        </p>
        <p>
          The first time, start a new Claude Code session and run <code>/mcp</code> to sign in to each connector with your own
          account. When the organisation switches a skill or connector off, the client takes its copy out again.
        </p>

        <h2>What runs on your machine</h2>
        <p>
          Two things, both as you and never as an administrator. The hooks run for a fraction of a second each time Claude Code is
          about to do something. A background job (a LaunchAgent on macOS, a systemd user timer on Linux) starts every five minutes,
          sends queued records, pulls rule changes, and exits. Nothing stays in memory and nothing listens on the network.
        </p>
        <p>
          Once a day the background job also updates the client from this server, so the code that runs on your machine can change
          without you doing anything. <code>agov update --auto off</code> stops that; <code>agov --version</code> shows what you
          have.
        </p>

        <h2>What you will notice</h2>
        {enforcing ? (
          <p>
            Rules are enforced. When an action matches a deny rule the agent is told it was stopped and which rule matched; for an ask
            rule Claude Code asks you to confirm. Everything else behaves as before.
          </p>
        ) : choice ? (
          <p>
            You choose. In monitor mode nothing is blocked and verdicts are only recorded. In enforce mode a deny rule stops the action
            and an ask rule makes Claude Code ask you first. Switch with <code>mode monitor</code> or <code>mode enforce</code>.
          </p>
        ) : (
          <p>
            Nothing, for now. Rules are in monitor mode: verdicts are recorded and no action is blocked. You will be told before that
            changes.
          </p>
        )}
        <p>If a rule stops something it should not, tell an admin. Rules are meant to be adjusted.</p>

        <h2>Commands</h2>
        <pre>{`agov log              # what was recorded about you, newest last
agov status           # hooks, mode, rules version, background job, events waiting to send
agov check Shell "git push --force"   # what the rules decide
agov service status   # is the background job running
agov update           # update the client now
agov sync             # pull rules, skills and connectors now
agov uninstall        # remove the hooks, the background job, and the skills and connectors it added`}</pre>
        <p>
          If the hooks are removed, the Users page shows your machine as &quot;Hooks not installed&quot;. If the client ever fails, your
          agent carries on and the error is written to <code>~/.agov/errors.log</code>.
        </p>

        <h2>Who to ask</h2>
        {data.admins.length > 0 ? (
          <ul>
            {data.admins.map((email) => (
              <li key={email}>
                <a href={`mailto:${email}`}>{email}</a>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No admin is listed yet.</p>
        )}
      </div>
    </>
  );
}
