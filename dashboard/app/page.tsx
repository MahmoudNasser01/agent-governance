"use client";

import Link from "next/link";

import { Loading, Notice, PageHeader, RuleLine, Verdict } from "@/components/ui";
import { clock, plural, useApi } from "@/lib/api";
import type { Enforcement, Overview } from "@/lib/types";

const MODE_SENTENCE: Record<Enforcement, string> = {
  enforce: "Rules are enforced on every machine.",
  developer_choice: "Each developer chooses between enforcing rules and recording only.",
  monitor: "Rules are recorded only; nothing is blocked.",
};

function parseRuleLabel(label: string) {
  const open = label.indexOf("(");
  if (open < 0 || !label.endsWith(")")) return { tool: "", pattern: label };
  return { tool: label.slice(0, open), pattern: label.slice(open + 1, -1) };
}

function Days({ days }: { days: Overview["by_day"] }) {
  const peak = Math.max(1, ...days.map((d) => d.allow + d.ask + d.deny));
  return (
    <div className="panel">
      <div className="days" role="img" aria-label="Tool calls per day for the last 14 days, split by verdict">
        {days.map((d) => {
          const total = d.allow + d.ask + d.deny;
          return (
            <div key={d.day} className={`day${total === 0 ? " day-empty" : ""}`} title={`${d.day}: ${d.allow} allowed, ${d.ask} asked, ${d.deny} denied`}>
              <span className="day-allow" style={{ height: `${(d.allow / peak) * 100}%` }} />
              <span className="day-ask" style={{ height: `${(d.ask / peak) * 100}%` }} />
              <span className="day-deny" style={{ height: `${(d.deny / peak) * 100}%` }} />
            </div>
          );
        })}
      </div>
      <div className="day-labels" aria-hidden="true">
        {days.map((d) => (
          <span key={d.day}>{Number(d.day.slice(8))}</span>
        ))}
      </div>
      <div className="legend">
        <span>
          <i className="day-allow" />
          Allowed
        </span>
        <span>
          <i className="day-ask" />
          Asked
        </span>
        <span>
          <i className="day-deny" />
          Denied
        </span>
      </div>
    </div>
  );
}

function GettingStarted() {
  return (
    <section className="section">
      <h2>No activity has arrived yet</h2>
      <p className="muted" style={{ maxWidth: "60ch" }}>
        Activity appears here within a minute of a developer connecting their machine and using their coding agent.
      </p>
      <p style={{ marginTop: "0.75rem" }}>
        <Link className="button button-primary" href="/get-started">
          Open the rollout steps
        </Link>
      </p>
    </section>
  );
}

export default function OverviewPage() {
  const { data, error, loading } = useApi<Overview>("overview");

  if (loading) return <Loading />;
  if (error || !data) return <Notice>{error ?? "No data."}</Notice>;

  const week = data.last_7_days;
  const fleet = data.fleet;
  const quiet = week.tool_calls + week.prompts === 0;

  return (
    <>
      <PageHeader
        title={data.organisation}
        summary={
          <>
            {plural(fleet.developers, "developer")}, {plural(data.rules.rules, "rule")} in {plural(data.rules.groups, "group")}.{" "}
            {MODE_SENTENCE[data.enforcement]}
          </>
        }
      />

      <dl className="facts" aria-label="Last 7 days">
        <div>
          <dt>Tool calls, 7 days</dt>
          <dd>{week.tool_calls.toLocaleString()}</dd>
        </div>
        <div className="fact-red">
          <dt>Denied</dt>
          <dd>{week.denied.toLocaleString()}</dd>
        </div>
        <div className="fact-ochre">
          <dt>Asked first</dt>
          <dd>{week.asked.toLocaleString()}</dd>
        </div>
        <div>
          <dt>Prompts</dt>
          <dd>{week.prompts.toLocaleString()}</dd>
        </div>
        <div>
          <dt>Active developers</dt>
          <dd>{week.active_developers}</dd>
        </div>
      </dl>

      <p className="muted small" style={{ marginTop: "0.75rem" }}>
        Machines on rules version {fleet.config_version}: {fleet.up_to_date} up to date, {fleet.outdated} outdated,{" "}
        {fleet.hooks_removed} with hooks removed. {plural(fleet.not_installed, "developer")} without the client.{" "}
        <Link href="/users">See users</Link>
      </p>

      {quiet ? (
        <GettingStarted />
      ) : (
        <>
          <section className="section">
            <h2>Tool calls by day</h2>
            <Days days={data.by_day} />
          </section>

          <div className="two-up">
            <section className="section">
              <h2>Rules that fired most, 14 days</h2>
              {data.top_rules.length === 0 ? (
                <p className="muted">No rule has matched yet.</p>
              ) : (
                data.top_rules.map((row) => {
                  const { tool, pattern } = parseRuleLabel(row.rule_label);
                  return (
                    <RuleLine key={`${row.rule_label}-${row.decision}`} decision={row.decision} tool={tool} pattern={pattern}>
                      <span className="rule-extra">{row.n}×</span>
                    </RuleLine>
                  );
                })
              )}
            </section>

            <section className="section">
              <h2>Latest stops</h2>
              {data.recent_stops.length === 0 ? (
                <p className="muted">Nothing has been denied or held for approval.</p>
              ) : (
                <ul>
                  {data.recent_stops.map((event) => (
                    <li key={event.id} style={{ padding: "0.5rem 0", borderTop: "1px solid var(--line)" }}>
                      <Verdict decision={event.decision} recorded={!event.enforced} />{" "}
                      <code>{event.target}</code>
                      <div className="muted small">
                        {event.developer_email}, {clock(event.occurred_at)}
                        {event.repo ? `, ${event.repo}` : ""}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <p style={{ marginTop: "0.75rem" }}>
                <Link href="/activity">Open the full activity log</Link>
              </p>
            </section>
          </div>
        </>
      )}
    </>
  );
}
