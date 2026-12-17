"use client";

import { useState, type FormEvent } from "react";

import { Dialog, Empty, Field, Loading, Notice, PageHeader } from "@/components/ui";
import { api, plural, timeAgo, useApi } from "@/lib/api";
import { setupCommands, setupCommandsWithoutUv, type Developer, type DeviceState, type Fleet, type Status } from "@/lib/types";

const STATE_WORDS: Record<DeviceState, string> = {
  up_to_date: "Up to date",
  outdated: "Outdated rules",
  hooks_removed: "Hooks not installed",
};

interface Invite {
  email: string;
  invite_code: string;
  enroll_expires_at: string;
}

function InviteResult({ invite, onClose }: { invite: Invite; onClose: () => void }) {
  const status = useApi<Status>("status");
  const server = status.data?.public_url ?? "http://127.0.0.1:8000";
  return (
    <>
      <p>
        Send these two lines to {invite.email}, privately. The invite code is shown only now, works once, and expires on{" "}
        {new Date(invite.enroll_expires_at).toLocaleDateString()}.
      </p>
      <pre>{setupCommands(server, invite.invite_code)}</pre>
      <p className="muted small" style={{ marginTop: "0.5rem" }}>
        Setup installs the hooks, connects the machine, starts the background service and prints what is recorded. Point them to the{" "}
        <a href="/developers">For developers</a> page for the details.
        {/127\.0\.0\.1|localhost/.test(server) ? " The server address only works on this computer; change it under Organisation." : ""}
      </p>
      <details className="small" style={{ marginTop: "0.5rem" }}>
        <summary>They do not have uv</summary>
        <pre>{setupCommandsWithoutUv(server, invite.invite_code)}</pre>
      </details>
      <div className="dialog-actions">
        <button className="button button-primary" onClick={onClose}>
          Done
        </button>
      </div>
    </>
  );
}

function InviteForm({ onInvited, onCancel }: { onInvited: (invite: Invite) => void; onCancel: () => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("developer");
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      onInvited(await api<Invite>("developers", { method: "POST", body: { email, name, role } }));
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Something went wrong.");
    }
  }

  return (
    <form onSubmit={submit}>
      {error ? <Notice>{error}</Notice> : null}
      <Field label="Work email">
        <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} required autoFocus />
      </Field>
      <Field label="Name">
        <input type="text" value={name} onChange={(event) => setName(event.target.value)} />
      </Field>
      <Field label="Role">
        <select value={role} onChange={(event) => setRole(event.target.value)}>
          <option value="developer">Developer</option>
          <option value="admin">Admin</option>
        </select>
      </Field>
      <div className="dialog-actions">
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="button button-primary">
          Invite developer
        </button>
      </div>
    </form>
  );
}

export default function UsersPage() {
  const { data, error, loading, reload } = useApi<{ summary: Fleet; developers: Developer[] }>("developers");
  const [inviting, setInviting] = useState(false);
  const [invite, setInvite] = useState<Invite | null>(null);
  const [removing, setRemoving] = useState<Developer | null>(null);

  async function reinvite(developer: Developer) {
    setInvite(await api<Invite>(`developers/${developer.id}/reinvite`, { method: "POST", body: {} }));
  }

  async function remove(developer: Developer) {
    await api(`developers/${developer.id}`, { method: "DELETE" });
    setRemoving(null);
    void reload();
  }

  const fleet = data?.summary;

  return (
    <>
      <PageHeader
        title="Users"
        summary={
          fleet
            ? `${plural(fleet.developers, "developer")}. On rules version ${fleet.config_version}: ${fleet.up_to_date} up to date, ${fleet.outdated} outdated, ${fleet.not_installed} not installed, ${fleet.hooks_removed} with hooks removed.`
            : undefined
        }
        actions={
          <>
            <button className="button" onClick={() => void reload()}>
              Refresh
            </button>
            <button className="button button-primary" onClick={() => setInviting(true)}>
              Invite developer
            </button>
          </>
        }
      />
      {error ? <Notice>{error}</Notice> : null}
      {loading && !data ? <Loading /> : null}

      {data && data.developers.length === 0 ? (
        <Empty title="No developers yet">
          <p>Invite a developer to get a one-time token. They use it to connect the client on their machine.</p>
          <button className="button button-primary" onClick={() => setInviting(true)}>
            Invite developer
          </button>
        </Empty>
      ) : null}

      {data && data.developers.length > 0 ? (
        <div className="panel table-scroll">
          <table>
            <thead>
              <tr>
                <th>Developer</th>
                <th>Invite</th>
                <th>Machines</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.developers.map((developer) => (
                <tr key={developer.id}>
                  <td>
                    {developer.name || developer.email}
                    {developer.role === "admin" ? <span className="tag" style={{ marginLeft: "0.5rem" }}>Admin</span> : null}
                    {developer.is_demo ? <span className="tag tag-demo" style={{ marginLeft: "0.5rem" }}>Demo</span> : null}
                    {developer.name ? <div className="muted small">{developer.email}</div> : null}
                  </td>
                  <td>{developer.status === "accepted" ? "Accepted" : "Sent, not used yet"}</td>
                  <td>
                    {developer.devices.length === 0 ? (
                      <span className="state">Client not installed</span>
                    ) : (
                      developer.devices.map((device) => (
                        <div key={device.id} style={{ marginBottom: "0.35rem" }}>
                          <span className={`state state-${device.state}`}>{STATE_WORDS[device.state]}</span>
                          <div className="muted small">
                            {device.hostname || "Unnamed machine"}, {device.mode === "enforce" ? "enforcing" : "monitoring"}, rules v
                            {device.config_version}, client {device.client_version || "unknown"}
                            {fleet && device.client_version && device.client_version !== fleet.client_version
                              ? ` (current is ${fleet.client_version})`
                              : ""}
                            , seen {timeAgo(device.last_seen)}
                          </div>
                        </div>
                      ))
                    )}
                  </td>
                  <td className="cell-nowrap">
                    <button className="button button-quiet" onClick={() => reinvite(developer)}>
                      New invite
                    </button>
                    <button className="button button-quiet button-danger" onClick={() => setRemoving(developer)}>
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <Dialog open={inviting} title="Invite developer" onClose={() => setInviting(false)}>
        <InviteForm
          onInvited={(created) => {
            setInviting(false);
            setInvite(created);
            void reload();
          }}
          onCancel={() => setInviting(false)}
        />
      </Dialog>
      <Dialog open={invite !== null} title="Invite created" onClose={() => setInvite(null)}>
        {invite ? <InviteResult invite={invite} onClose={() => setInvite(null)} /> : null}
      </Dialog>
      <Dialog open={removing !== null} title={removing ? `Remove ${removing.email}?` : ""} onClose={() => setRemoving(null)}>
        {removing ? (
          <>
            <p>Their machines stop syncing and their device tokens stop working. Activity already recorded stays in the log.</p>
            <div className="dialog-actions">
              <button className="button" onClick={() => setRemoving(null)}>
                Keep developer
              </button>
              <button className="button button-danger" onClick={() => remove(removing)}>
                Remove developer
              </button>
            </div>
          </>
        ) : null}
      </Dialog>
    </>
  );
}
