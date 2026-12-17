"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { Loading, Notice, PageHeader } from "@/components/ui";
import { clock, plural, useApi } from "@/lib/api";
import { setupCommands, setupCommandsWithoutUv, type Enforcement, type Onboarding } from "@/lib/types";

const MODE: Record<Enforcement, string> = {
  monitor: "recorded only, nothing is blocked",
  developer_choice: "each developer chooses between enforcing and recording",
  enforce: "enforced on every machine",
};

function Step({ title, done, state, action, children }: { title: string; done: boolean; state: string; action?: ReactNode; children?: ReactNode }) {
  return (
    <li className={done ? "done" : undefined}>
      <div>
        <h2>{title}</h2>
        <p className="state-line">{state}</p>
      </div>
      <div>{action}</div>
      {children ? <div className="rollout-body">{children}</div> : null}
    </li>
  );
}

export default function GetStartedPage() {
  const { data, error, loading } = useApi<Onboarding>("onboarding");

  if (loading) return <Loading />;
  if (error || !data) return <Notice>{error ?? "No data."}</Notice>;

  const local = /127\.0\.0\.1|localhost/.test(data.public_url);
  const announcement = `We are starting to record what AI coding agents do on our machines, so we can set sensible guardrails before something goes wrong.

What is recorded: each prompt's length${data.capture_prompts ? " and text (secrets redacted)" : " (not its text)"}, each tool call (the command or file path, secrets redacted) and what the rules decided. File contents, command output and diffs are never recorded.

Rules are ${MODE[data.enforcement]}. You can see everything recorded about you with one command.

Setup takes two minutes. You will get a private message with two lines to paste into a terminal. They look like this:

${setupCommands(data.public_url)}

After that there is nothing to keep running or remember: a small background job sends the records and keeps the client current.`;

  return (
    <>
      <PageHeader
        title="Get started"
        summary="The rollout in order. Each step shows where things stand now, counted from real accounts only: demo data does not tick anything off."
      />

      <ol className="rollout">
        <Step
          title="Put rules in place"
          done={data.rules > 0}
          state={data.rules > 0 ? `${plural(data.rule_groups, "group")}, ${plural(data.rules, "rule")} switched on.` : "No rules yet."}
          action={
            <Link className="button" href="/rules">
              Review rules
            </Link>
          }
        >
          <p>
            Start from the starter groups, switch off what does not fit, and add your own. Rules are pattern matches on what an agent
            says it will do. They catch mistakes; they are not a sandbox.
          </p>
        </Step>

        <Step
          title="Decide what is recorded and whether rules block"
          done
          state={`Prompt text is ${data.capture_prompts ? "collected, redacted on the machine" : "not collected"}. Rules are ${MODE[data.enforcement]}.`}
          action={
            <Link className="button" href="/organisation">
              Change
            </Link>
          }
        >
          <p>
            Begin in monitor mode. You see what the rules would have stopped without interrupting anyone, and can fix a rule that fires
            on ordinary work before it blocks someone.
          </p>
        </Step>

        <Step
          title="Give the server an address the team can reach"
          done={!local}
          state={local ? `${data.public_url} only works on this computer.` : data.public_url}
          action={
            <Link className="button" href="/organisation">
              Set address
            </Link>
          }
        >
          <p>
            Developer machines send events to this address and download the client from it. For a pilot on one computer the local
            address is fine; for the team, run the server where everyone can reach it and set that address here.
          </p>
        </Step>

        <Step
          title="Tell the team before anything is installed"
          done={false}
          state="People should know what is recorded and why before the client goes on their machine."
          action={
            <Link className="button" href="/developers">
              Open the developer page
            </Link>
          }
        >
          <p>A message you can adapt:</p>
          <pre>{announcement}</pre>
        </Step>

        <Step
          title="Invite developers"
          done={data.invited > 0}
          state={data.invited > 0 ? `${plural(data.invited, "person", "people")} invited, ${data.accepted} connected.` : "Nobody invited yet."}
          action={
            <Link className="button" href="/users">
              Invite
            </Link>
          }
        >
          <p>
            Each invite gives two lines to send to that person privately. The invite code in them works once, for seven days. If it
            is lost or used up, make a new one on the Users page.
          </p>
        </Step>

        <Step
          title="Developers connect their machines"
          done={data.machines_with_hooks > 0}
          state={
            data.machines > 0
              ? `${plural(data.machines, "machine")} connected, ${data.machines_with_hooks} with hooks installed.`
              : "No machine connected yet."
          }
        >
          <p>Each developer runs the two lines from their invite, once:</p>
          <pre>{setupCommands(data.public_url)}</pre>
          {data.client_available ? null : <Notice>The client download is not available from this server.</Notice>}
          <p>
            The first line installs the client (version {data.client_version}) with uv, from this server and nowhere else. The second
            installs the hooks into Claude Code, connects the machine, pulls the rules, prints exactly what is recorded and starts a
            background job. Every five minutes that job sends queued records, pulls rule changes and reports the machine as alive;
            once a day it updates the client from this server.
          </p>
          {local ? null : data.public_url.startsWith("https://") ? null : (
            <Notice>
              This server address is not https. Clients only update themselves over https, so machines will stay on the version they
              installed until the address changes.
            </Notice>
          )}
          <details className="small">
            <summary>For a machine without uv</summary>
            <pre>{setupCommandsWithoutUv(data.public_url)}</pre>
            <p>One file, run with the Python already on the machine. It works the same but does not update itself.</p>
          </details>
        </Step>

        <Step
          title="Check that activity arrives"
          done={data.events > 0}
          state={
            data.first_event_at
              ? `${data.events.toLocaleString()} events from real machines, the first on ${clock(data.first_event_at)}.`
              : "No events from a real machine yet."
          }
          action={
            <Link className="button" href="/activity">
              Open activity
            </Link>
          }
        >
          <p>Events appear within a minute of someone using their agent. A machine that goes quiet shows up on the Users page.</p>
        </Step>

        <Step
          title="Switch enforcement on"
          done={data.enforcement === "enforce"}
          state={data.enforcement === "enforce" ? "Rules are enforced on every machine." : "Not yet: rules are " + MODE[data.enforcement] + "."}
          action={
            <Link className="button" href="/organisation">
              Change mode
            </Link>
          }
        >
          <p>
            After a week or two, filter Activity by Denied and Asked. When every stop there is one you would want, switch to enforcing.
            Until then a wrong rule costs nothing.
          </p>
        </Step>
      </ol>
    </>
  );
}
