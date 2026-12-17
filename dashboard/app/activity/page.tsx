"use client";

import { useState } from "react";

import { Empty, Loading, Notice, PageHeader, Verdict } from "@/components/ui";
import { clock, useApi } from "@/lib/api";
import type { ActivityEvent } from "@/lib/types";

interface Page {
  count: number;
  next: string | null;
  previous: string | null;
  results: ActivityEvent[];
}

export default function ActivityPage() {
  const [decision, setDecision] = useState("");
  const [kind, setKind] = useState("");
  const [query, setQuery] = useState("");
  const [session, setSession] = useState("");
  const [page, setPage] = useState(1);

  const params = new URLSearchParams({ page: String(page) });
  if (decision) params.set("decision", decision);
  if (kind) params.set("kind", kind);
  if (query.trim()) params.set("q", query.trim());
  if (session) params.set("session", session);
  const { data, error, loading } = useApi<Page>(`events?${params}`);

  function reset<T>(setter: (value: T) => void) {
    return (value: T) => {
      setter(value);
      setPage(1);
    };
  }

  const filtered = Boolean(decision || kind || query.trim() || session);

  return (
    <>
      <PageHeader
        title="Activity"
        summary="Every prompt and tool call reported by developer machines, newest first. File contents and command output are never collected."
      />

      <div className="toolbar">
        <input
          type="search"
          placeholder="Search commands, paths, rules, repositories"
          aria-label="Search activity"
          value={query}
          onChange={(event) => reset(setQuery)(event.target.value)}
        />
        <select aria-label="Verdict" value={decision} onChange={(event) => reset(setDecision)(event.target.value)}>
          <option value="">Any verdict</option>
          <option value="deny">Denied</option>
          <option value="ask">Asked</option>
          <option value="allow">Allowed</option>
        </select>
        <select aria-label="Kind" value={kind} onChange={(event) => reset(setKind)(event.target.value)}>
          <option value="">Prompts and tool calls</option>
          <option value="tool">Tool calls</option>
          <option value="prompt">Prompts</option>
        </select>
        {session ? (
          <button className="chip" aria-pressed="true" onClick={() => reset(setSession)("")}>
            One session, show all
          </button>
        ) : null}
      </div>

      {error ? <Notice>{error}</Notice> : null}
      {loading && !data ? <Loading /> : null}

      {data && data.results.length === 0 ? (
        <Empty title={filtered ? "Nothing matches these filters" : "No activity yet"}>
          <p>
            {filtered
              ? "Clear a filter to widen the search."
              : "Events appear here once a developer has installed the client and used their coding agent."}
          </p>
        </Empty>
      ) : null}

      {data && data.results.length > 0 ? (
        <>
          <div className="panel table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Developer</th>
                  <th>Verdict</th>
                  <th>Action</th>
                  <th>Where</th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((event) => (
                  <tr key={event.id}>
                    <td className="cell-nowrap small">{clock(event.occurred_at)}</td>
                    <td>
                      {event.developer_email}
                      <div className="muted small">{event.agent}</div>
                    </td>
                    <td className="cell-nowrap">
                      {event.kind === "prompt" ? <span className="tag">Prompt</span> : <Verdict decision={event.decision} recorded={!event.enforced} />}
                    </td>
                    <td>
                      {event.kind === "prompt" ? (
                        event.prompt_text ? (
                          <div className="cell-target">{event.prompt_text}</div>
                        ) : (
                          <span className="muted">{event.prompt_chars.toLocaleString()} characters, text not collected</span>
                        )
                      ) : (
                        <>
                          <span className="muted small">{event.tool}</span>
                          <div className="cell-target">{event.target || "(no target)"}</div>
                          {event.rule_label ? <div className="muted small">Rule: <code>{event.rule_label}</code></div> : null}
                        </>
                      )}
                    </td>
                    <td className="small">
                      {event.repo ? (
                        <>
                          {event.repo}
                          {event.branch ? <div className="muted">{event.branch}</div> : null}
                        </>
                      ) : (
                        <span className="muted">Outside a repository</span>
                      )}
                      {event.session_id && !session ? (
                        <div>
                          <button className="button button-quiet" onClick={() => reset(setSession)(event.session_id)}>
                            This session
                          </button>
                        </div>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pager">
            <button className="button" disabled={!data.previous} onClick={() => setPage(page - 1)}>
              Newer
            </button>
            <button className="button" disabled={!data.next} onClick={() => setPage(page + 1)}>
              Older
            </button>
            <span className="muted small">
              {data.count.toLocaleString()} events, page {page}
            </span>
          </div>
        </>
      ) : null}
    </>
  );
}
