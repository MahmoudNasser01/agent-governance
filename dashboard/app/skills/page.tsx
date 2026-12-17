"use client";

import { useState, type FormEvent } from "react";

import { Dialog, Empty, Field, Loading, Monogram, Notice, PageHeader, Switch } from "@/components/ui";
import { api, plural, timeAgo, useApi } from "@/lib/api";
import type { Skill } from "@/lib/types";

function SkillForm({ skill, onDone, onCancel }: { skill: Skill | null; onDone: () => void; onCancel: () => void }) {
  const [name, setName] = useState(skill?.name ?? "");
  const [description, setDescription] = useState(skill?.description ?? "");
  const [content, setContent] = useState(skill?.content ?? "");
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      const body = { name, description, content };
      if (skill) await api(`skills/${skill.id}`, { method: "PATCH", body });
      else await api("skills", { method: "POST", body });
      onDone();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Something went wrong.");
    }
  }

  return (
    <form onSubmit={submit}>
      {error ? <Notice>{error}</Notice> : null}
      <Field label="Name" hint="Lowercase letters, numbers and dashes. This becomes the skill's folder name.">
        <input type="text" className="input-code" value={name} onChange={(event) => setName(event.target.value)} pattern="[a-z0-9_-]+" required autoFocus />
      </Field>
      <Field label="When the agent should use it" hint="One sentence. The agent reads this to decide whether the skill applies.">
        <input type="text" value={description} onChange={(event) => setDescription(event.target.value)} required />
      </Field>
      <Field label="Instructions" hint="Markdown. Saved as the skill's SKILL.md on every machine.">
        <textarea value={content} onChange={(event) => setContent(event.target.value)} required />
      </Field>
      <div className="dialog-actions">
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="button button-primary">
          {skill ? "Save skill" : "Create skill"}
        </button>
      </div>
    </form>
  );
}

export default function SkillsPage() {
  const { data, error, loading, reload } = useApi<Skill[]>("skills");
  const [dialog, setDialog] = useState<null | "new" | Skill>(null);

  function close(changed = false) {
    setDialog(null);
    if (changed) void reload();
  }

  async function toggle(skill: Skill) {
    await api(`skills/${skill.id}`, { method: "PATCH", body: { enabled: !skill.enabled } });
    void reload();
  }

  async function remove(skill: Skill) {
    await api(`skills/${skill.id}`, { method: "DELETE" });
    void reload();
  }

  const editing = dialog && dialog !== "new" ? dialog : null;

  return (
    <>
      <PageHeader
        title="Skills"
        summary={
          data
            ? `${plural(data.length, "skill")}, ${data.filter((skill) => skill.enabled).length} switched on. A skill that is on is written into Claude Code's personal skills folder on every connected machine.`
            : undefined
        }
        actions={
          <button className="button button-primary" onClick={() => setDialog("new")}>
            New skill
          </button>
        }
      />
      {error ? <Notice>{error}</Notice> : null}
      {loading && !data ? <Loading /> : null}

      {data && data.length === 0 ? (
        <Empty title="No skills yet">
          <p>Write a skill once, such as how to cut a release or how to add a payment provider, and every developer's agent gets it at the next sync.</p>
          <button className="button button-primary" onClick={() => setDialog("new")}>
            New skill
          </button>
        </Empty>
      ) : null}

      {data && data.length > 0 ? (
        <ul className="panel rows">
          {data.map((skill) => (
            <li key={skill.id} className={`row${skill.enabled ? "" : " row-off"}`}>
              <Monogram name={skill.name} />
              <div className="row-main">
                <div className="row-title">
                  <code>{skill.name}</code>
                  {skill.file_names?.length ? (
                    <span className="tag" title={skill.file_names.join(", ")}>
                      SKILL.md and {plural(skill.file_names.length, "supporting file")}
                    </span>
                  ) : null}
                </div>
                <p className="row-desc row-clamp" title={skill.description}>
                  {skill.description}
                </p>
                <p className="row-url">Updated {timeAgo(skill.updated_at)}</p>
              </div>
              <div className="row-actions">
                <span className="row-state">{skill.enabled ? "Sent to machines" : "Off"}</span>
                <Switch checked={skill.enabled} label={`Send the ${skill.name} skill to every machine`} onChange={() => toggle(skill)} />
                <button className="button button-quiet" aria-label={`Edit ${skill.name}`} onClick={() => setDialog(skill)}>
                  Edit
                </button>
                <button className="button button-quiet button-danger" aria-label={`Delete ${skill.name}`} onClick={() => remove(skill)}>
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : null}

      <Dialog open={dialog === "new"} title="New skill" onClose={() => close()}>
        <SkillForm skill={null} onDone={() => close(true)} onCancel={() => close()} />
      </Dialog>
      <Dialog open={editing !== null} title="Edit skill" onClose={() => close()}>
        {editing ? <SkillForm key={editing.id} skill={editing} onDone={() => close(true)} onCancel={() => close()} /> : null}
      </Dialog>
    </>
  );
}
