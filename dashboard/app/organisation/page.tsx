"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Loading, Notice, PageHeader } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { TOOL_NAMES, type Enforcement, type Organisation } from "@/lib/types";

const MODES: { value: Enforcement; title: string; text: string }[] = [
  {
    value: "enforce",
    title: "Enforce rules",
    text: "Denied actions are blocked on every machine, and developers cannot switch to monitor mode.",
  },
  {
    value: "developer_choice",
    title: "Let developers choose",
    text: "Each developer switches between enforcing and monitoring on their own machine.",
  },
  {
    value: "monitor",
    title: "Monitor only",
    text: "Nothing is blocked. Each verdict is recorded so you can see what the rules would do before enforcing them.",
  },
];

// Only Claude Code has a client adapter so far.
const SUPPORTED = ["claude-code"];

export default function OrganisationPage() {
  const { data, error, loading } = useApi<Organisation>("organisation");
  const [form, setForm] = useState<Organisation | null>(null);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    if (data) setForm(data);
  }, [data]);

  if (loading && !form) return <Loading />;
  if (error) return <Notice>{error}</Notice>;
  if (!form) return null;

  function change(patch: Partial<Organisation>) {
    setForm({ ...form!, ...patch });
    setSaved(false);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      const body = {
        name: form!.name,
        enabled_tools: form!.enabled_tools,
        enforcement: form!.enforcement,
        capture_prompts: form!.capture_prompts,
        public_url: form!.public_url,
      };
      setForm(await api<Organisation>("organisation", { method: "PATCH", body }));
      setSaved(true);
      setFailure(null);
    } catch (problem) {
      setFailure(problem instanceof Error ? problem.message : "Something went wrong.");
    }
  }

  return (
    <form onSubmit={submit}>
      <PageHeader
        title="Organisation"
        summary={`Settings that apply to every machine. Rules version ${form.config_version}.`}
        actions={
          <button type="submit" className="button button-primary">
            Save changes
          </button>
        }
      />
      {failure ? <Notice>{failure}</Notice> : null}
      {saved ? <Notice tone="info">Saved. Machines pick this up at their next sync.</Notice> : null}

      <section className="settings">
        <div>
          <h2>Name</h2>
          <p>Shown to developers when a rule stops their agent.</p>
        </div>
        <div>
          <input type="text" aria-label="Organisation name" value={form.name} onChange={(event) => change({ name: event.target.value })} required />
        </div>
      </section>

      <section className="settings">
        <div>
          <h2>Server address</h2>
          <p>Where developer machines reach this server. It appears in the setup commands you send them.</p>
        </div>
        <div>
          <input
            type="url"
            className="input-code"
            aria-label="Server address"
            value={form.public_url}
            onChange={(event) => change({ public_url: event.target.value })}
            required
          />
          {/127\.0\.0\.1|localhost/.test(form.public_url) ? (
            <span className="field-hint">This address only works on the computer running the server.</span>
          ) : null}
        </div>
      </section>

      <section className="settings">
        <div>
          <h2>Coding agents</h2>
          <p>The agents your team is expected to use.</p>
        </div>
        <div>
          {form.known_tools.map((tool) => {
            const supported = SUPPORTED.includes(tool);
            return (
              <label key={tool} className="pick">
                <input
                  type="checkbox"
                  checked={form.enabled_tools.includes(tool)}
                  disabled={!supported}
                  onChange={(event) =>
                    change({
                      enabled_tools: event.target.checked ? [...form.enabled_tools, tool] : form.enabled_tools.filter((item) => item !== tool),
                    })
                  }
                />
                <strong>{TOOL_NAMES[tool] ?? tool}</strong>
                {supported ? null : <span className="pick-desc">Not supported by the client yet.</span>}
              </label>
            );
          })}
        </div>
      </section>

      <section className="settings">
        <div>
          <h2>Rule enforcement</h2>
          <p>Whether a matching rule stops the agent or is only recorded.</p>
        </div>
        <div role="radiogroup" aria-label="Rule enforcement">
          {MODES.map((mode) => (
            <label key={mode.value} className="option">
              <input type="radio" name="enforcement" checked={form.enforcement === mode.value} onChange={() => change({ enforcement: mode.value })} />
              <strong>{mode.title}</strong>
              <span>{mode.text}</span>
            </label>
          ))}
        </div>
      </section>

      <section className="settings">
        <div>
          <h2>Prompt text</h2>
          <p>What developers type to their agent.</p>
        </div>
        <div>
          <label className="option">
            <input type="checkbox" checked={form.capture_prompts} onChange={(event) => change({ capture_prompts: event.target.checked })} />
            <strong>Collect prompt text</strong>
            <span>
              Off: only the length of each prompt is recorded. On: the text is stored after secrets and card numbers are redacted on the
              developer's machine. Tell developers before switching this on.
            </span>
          </label>
        </div>
      </section>
    </form>
  );
}
