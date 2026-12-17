"use client";

import { useState, type FormEvent } from "react";

import { Dialog, Empty, Field, Loading, Notice, PageHeader, SiteIcon, Switch } from "@/components/ui";
import { api, plural, useApi } from "@/lib/api";
import type { Connector } from "@/lib/types";

function ConnectorForm({ connector, onDone, onCancel }: { connector: Connector | null; onDone: () => void; onCancel: () => void }) {
  const [name, setName] = useState(connector?.name ?? "");
  const [url, setUrl] = useState(connector?.url ?? "");
  const [transport, setTransport] = useState<string>(connector?.transport ?? "http");
  const [description, setDescription] = useState(connector?.description ?? "");
  const [iconUrl, setIconUrl] = useState(connector?.icon_url ?? "");
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      const body = { name, url, transport, description, icon_url: iconUrl.trim() };
      if (connector) await api(`connectors/${connector.id}`, { method: "PATCH", body });
      else await api("connectors", { method: "POST", body });
      onDone();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Something went wrong.");
    }
  }

  return (
    <form onSubmit={submit}>
      {error ? <Notice>{error}</Notice> : null}
      <Field label="Name" hint="Lowercase letters, numbers and dashes. Agents show tools under this name.">
        <input type="text" className="input-code" value={name} onChange={(event) => setName(event.target.value)} pattern="[a-z0-9_-]+" required autoFocus />
      </Field>
      <Field label="Server URL" hint="Remote servers only, over https.">
        <input type="url" className="input-code" placeholder="https://mcp.example.com/mcp" value={url} onChange={(event) => setUrl(event.target.value)} required />
      </Field>
      <Field label="Transport">
        <select value={transport} onChange={(event) => setTransport(event.target.value)}>
          <option value="http">Streamable HTTP</option>
          <option value="sse">SSE</option>
        </select>
      </Field>
      <Field label="What it is for">
        <input type="text" value={description} onChange={(event) => setDescription(event.target.value)} />
      </Field>
      <Field label="Icon address (optional)" hint="An https link to a logo image. Leave empty to use the icon of the server's own website.">
        <div className="icon-field">
          <SiteIcon url={url} name={name || "?"} icon={iconUrl.trim()} />
          <input type="url" className="input-code" placeholder="https://example.com/logo.png" value={iconUrl} onChange={(event) => setIconUrl(event.target.value)} />
        </div>
      </Field>
      <div className="dialog-actions">
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="button button-primary">
          {connector ? "Save changes" : "Add MCP server"}
        </button>
      </div>
    </form>
  );
}

export default function ConnectorsPage() {
  const { data, error, loading, reload } = useApi<Connector[]>("connectors");
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Connector | null>(null);

  async function toggle(connector: Connector) {
    await api(`connectors/${connector.id}`, { method: "PATCH", body: { enabled: !connector.enabled } });
    void reload();
  }

  async function remove(connector: Connector) {
    await api(`connectors/${connector.id}`, { method: "DELETE" });
    void reload();
  }

  return (
    <>
      <PageHeader
        title="Connectors"
        summary={data ? `${plural(data.length, "MCP server")}. Remote servers that every developer's agent should have.` : undefined}
        actions={
          <button className="button button-primary" onClick={() => setAdding(true)}>
            Add MCP server
          </button>
        }
      />
      <Notice tone="info">
        Servers that are switched on are added to Claude Code on every connected machine at its next sync (within five minutes),
        and taken out again when switched off or removed here. A server a developer already has, under the same name or address,
        is left as it is. Each developer signs in to each server once, with <code>/mcp</code> in Claude Code.
      </Notice>
      {error ? <Notice>{error}</Notice> : null}
      {loading && !data ? <Loading /> : null}

      {data && data.length === 0 ? (
        <Empty title="No MCP servers yet">
          <p>Add a remote MCP server by URL, for example your issue tracker or your own internal server, so the whole team works with the same tools.</p>
          <button className="button button-primary" onClick={() => setAdding(true)}>
            Add MCP server
          </button>
        </Empty>
      ) : null}

      {data && data.length > 0 ? (
        <ul className="panel rows">
          {data.map((connector) => (
            <li key={connector.id} className={`row${connector.enabled ? "" : " row-off"}`}>
              <SiteIcon url={connector.url} name={connector.name} icon={connector.icon_url} />
              <div className="row-main">
                <div className="row-title">
                  <code>{connector.name}</code>
                  <span className="tag">{connector.transport === "http" ? "Streamable HTTP" : "SSE"}</span>
                </div>
                {connector.description ? <p className="row-desc">{connector.description}</p> : null}
                <p className="row-url" title={connector.url}>
                  {connector.url}
                </p>
              </div>
              <div className="row-actions">
                <span className="row-state">{connector.enabled ? "On for everyone" : "Off"}</span>
                <Switch checked={connector.enabled} label={`Add ${connector.name} to every developer's agent`} onChange={() => toggle(connector)} />
                <button className="button button-quiet" aria-label={`Edit ${connector.name}`} onClick={() => setEditing(connector)}>
                  Edit
                </button>
                <button className="button button-quiet button-danger" aria-label={`Delete ${connector.name}`} onClick={() => remove(connector)}>
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : null}

      <Dialog open={adding} title="Add MCP server" onClose={() => setAdding(false)}>
        <ConnectorForm
          connector={null}
          onDone={() => {
            setAdding(false);
            void reload();
          }}
          onCancel={() => setAdding(false)}
        />
      </Dialog>
      <Dialog open={editing !== null} title={editing ? `Edit ${editing.name}` : ""} onClose={() => setEditing(null)}>
        {editing ? (
          <ConnectorForm
            key={editing.id}
            connector={editing}
            onDone={() => {
              setEditing(null);
              void reload();
            }}
            onCancel={() => setEditing(null)}
          />
        ) : null}
      </Dialog>
    </>
  );
}
