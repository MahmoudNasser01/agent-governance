"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Dialog, Empty, Field, Loading, Notice, PageHeader, RuleLine, Switch } from "@/components/ui";
import { api, plural, useApi } from "@/lib/api";
import type { Decision, Rule, RuleGroup, RuleGroupList, Template, Tool } from "@/lib/types";

const TOOLS: { value: Tool; label: string; hint: string }[] = [
  { value: "Shell", label: "Shell command", hint: "git push --force*" },
  { value: "FileRead", label: "Read a file", hint: "**/.env" },
  { value: "FileWrite", label: "Write a file", hint: "**/.git/hooks/**" },
  { value: "WebFetch", label: "Fetch a URL", hint: "*pastebin.com*" },
  { value: "MCP", label: "MCP tool", hint: "server/tool*" },
];

function message(problem: unknown) {
  return problem instanceof Error ? problem.message : "Something went wrong.";
}

function AddRule({ group, onAdded }: { group: number; onAdded: () => void }) {
  const [tool, setTool] = useState<Tool>("Shell");
  const [pattern, setPattern] = useState("");
  const [decision, setDecision] = useState<Decision>("deny");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api("rules", { method: "POST", body: { group, tool, pattern, decision, note } });
      setPattern("");
      setNote("");
      setError(null);
      onAdded();
    } catch (problem) {
      setError(message(problem));
    }
  }

  return (
    <>
      <form className="add-rule" onSubmit={submit}>
        <select aria-label="Tool" value={tool} onChange={(event) => setTool(event.target.value as Tool)}>
          {TOOLS.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
        <input
          type="text"
          className="input-code"
          aria-label="Pattern"
          placeholder={TOOLS.find((item) => item.value === tool)?.hint}
          value={pattern}
          onChange={(event) => setPattern(event.target.value)}
          required
        />
        <select aria-label="Verdict" value={decision} onChange={(event) => setDecision(event.target.value as Decision)}>
          <option value="deny">Deny</option>
          <option value="ask">Ask</option>
          <option value="allow">Allow</option>
        </select>
        <input type="text" aria-label="Note" placeholder="Why this rule exists" value={note} onChange={(event) => setNote(event.target.value)} />
        <button className="button" type="submit">
          Add rule
        </button>
      </form>
      {error ? <Notice>{error}</Notice> : null}
    </>
  );
}

function GroupCard({ group, onChanged, onEdit, onDelete }: { group: RuleGroup; onChanged: () => void; onEdit: () => void; onDelete: () => void }) {
  const [open, setOpen] = useState(false);
  const detail = useApi<RuleGroup>(open ? `rule-groups/${group.id}` : null);

  async function removeRule(rule: Rule) {
    await api(`rules/${rule.id}`, { method: "DELETE" });
    await detail.reload();
    onChanged();
  }

  async function toggle() {
    await api(`rule-groups/${group.id}`, { method: "PATCH", body: { enabled: !group.enabled } });
    onChanged();
  }

  async function toggleRule(rule: Rule) {
    await api(`rules/${rule.id}`, { method: "PATCH", body: { enabled: !rule.enabled } });
    await detail.reload();
    onChanged();
  }

  const on = group.enabled_rule_count ?? group.rule_count;

  return (
    <article className={`group${group.enabled ? "" : " group-off"}`}>
      <div className="group-head">
        <button className="group-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className="group-name">
            {group.name}
            <span className="group-count">
              {on === group.rule_count ? plural(group.rule_count, "rule") : `${on} of ${plural(group.rule_count, "rule")} on`}
              {group.enabled ? "" : ", group switched off"}
            </span>
          </span>
          <span className="group-desc">{group.description}</span>
        </button>
        <Switch checked={group.enabled} label={`Apply the group ${group.name}`} onChange={() => void toggle()} />
        <button className="button button-quiet" onClick={onEdit}>
          Edit
        </button>
        <button className="button button-quiet button-danger" onClick={onDelete}>
          Delete
        </button>
      </div>
      {open ? (
        <div className="group-body">
          {detail.loading && !detail.data ? <Loading /> : null}
          {detail.error ? <Notice>{detail.error}</Notice> : null}
          {detail.data?.rules?.map((rule) => (
            <RuleLine key={rule.id} decision={rule.decision} tool={rule.tool} pattern={rule.pattern} off={!rule.enabled}>
              <span className="rule-extra">
                {rule.note}
                <button className="button button-quiet" aria-label={`${rule.enabled ? "Switch off" : "Switch on"} rule ${rule.pattern}`} onClick={() => toggleRule(rule)}>
                  {rule.enabled ? "Switch off" : "Switch on"}
                </button>
                <button className="button button-quiet button-danger" aria-label={`Remove rule ${rule.pattern}`} onClick={() => removeRule(rule)}>
                  Remove
                </button>
              </span>
            </RuleLine>
          ))}
          {detail.data && detail.data.rules?.length === 0 ? <p className="muted">This group has no rules yet.</p> : null}
          <AddRule
            group={group.id}
            onAdded={() => {
              void detail.reload();
              onChanged();
            }}
          />
        </div>
      ) : null}
    </article>
  );
}

function GroupForm({ group, onDone, onCancel }: { group: RuleGroup | null; onDone: () => void; onCancel: () => void }) {
  const [name, setName] = useState(group?.name ?? "");
  const [description, setDescription] = useState(group?.description ?? "");
  const [tags, setTags] = useState((group?.tech_stack ?? []).join(", "));
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = { name, description, tech_stack: tags.split(",").map((tag) => tag.trim()).filter(Boolean) };
    try {
      if (group) await api(`rule-groups/${group.id}`, { method: "PATCH", body });
      else await api("rule-groups", { method: "POST", body });
      onDone();
    } catch (problem) {
      setError(message(problem));
    }
  }

  return (
    <form onSubmit={submit}>
      {error ? <Notice>{error}</Notice> : null}
      <Field label="Name">
        <input type="text" value={name} onChange={(event) => setName(event.target.value)} required autoFocus />
      </Field>
      <Field label="What this group protects" hint="Shown to admins here. Developers see the group name when a rule stops their agent.">
        <input type="text" value={description} onChange={(event) => setDescription(event.target.value)} />
      </Field>
      <Field label="Tech stack tags" hint="Comma separated, for filtering. For example: python, poetry">
        <input type="text" value={tags} onChange={(event) => setTags(event.target.value)} />
      </Field>
      <div className="dialog-actions">
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="button button-primary">
          {group ? "Save group" : "Add group"}
        </button>
      </div>
    </form>
  );
}

function TemplatePicker({ onDone, onCancel }: { onDone: () => void; onCancel: () => void }) {
  const { data, error, loading } = useApi<Template[]>("templates");
  const [chosen, setChosen] = useState<string[]>([]);
  const [failure, setFailure] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await api("templates", { method: "POST", body: { keys: chosen } });
      onDone();
    } catch (problem) {
      setFailure(message(problem));
    }
  }

  const available = data?.filter((template) => !template.installed) ?? [];

  return (
    <form onSubmit={submit}>
      {loading ? <Loading /> : null}
      {error || failure ? <Notice>{error ?? failure}</Notice> : null}
      {data && available.length === 0 ? <p className="muted">Every starter group has already been added.</p> : null}
      {available.map((template) => (
        <label key={template.key} className="pick">
          <input
            type="checkbox"
            checked={chosen.includes(template.key)}
            onChange={(event) => setChosen(event.target.checked ? [...chosen, template.key] : chosen.filter((key) => key !== template.key))}
          />
          <strong>
            {template.name} <span className="group-count">{plural(template.rule_count, "rule")}</span>
          </strong>
          <span className="pick-desc">{template.description}</span>
        </label>
      ))}
      <div className="dialog-actions">
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="button button-primary" disabled={chosen.length === 0}>
          Add {chosen.length ? plural(chosen.length, "group") : "groups"}
        </button>
      </div>
    </form>
  );
}

export default function RulesPage() {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [tech, setTech] = useState("");
  const [dialog, setDialog] = useState<null | "templates" | "new" | "pilot" | { edit: RuleGroup } | { remove: RuleGroup }>(null);

  // Wait for a pause in typing before asking the server.
  useEffect(() => {
    const timer = setTimeout(() => setSearch(query.trim()), 250);
    return () => clearTimeout(timer);
  }, [query]);

  const params = new URLSearchParams();
  if (search) params.set("q", search);
  if (tech) params.set("tech", tech);
  const { data, error, loading, reload } = useApi<RuleGroupList>(`rule-groups?${params}`);

  function close(changed = false) {
    setDialog(null);
    if (changed) void reload();
  }

  async function remove(group: RuleGroup) {
    await api(`rule-groups/${group.id}`, { method: "DELETE" });
    close(true);
  }

  async function applyPilotSet() {
    await api("rule-groups/pilot-set", { method: "POST", body: {} });
    close(true);
  }

  async function switchAllStarterRulesOn() {
    await api("rule-groups/all-starter-rules", { method: "POST", body: {} });
    void reload();
  }

  const editing = dialog && typeof dialog === "object" && "edit" in dialog ? dialog.edit : null;
  const removing = dialog && typeof dialog === "object" && "remove" in dialog ? dialog.remove : null;

  return (
    <>
      <PageHeader
        title="Rules"
        summary={
          data
            ? `${plural(data.total_groups, "group")}, ${data.rules_on} of ${plural(data.total_rules, "rule")} switched on. When several rules match an action, the strictest verdict wins.`
            : undefined
        }
        actions={
          <>
            {data && data.starter_rules_off > 0 ? (
              <button className="button" onClick={() => void switchAllStarterRulesOn()}>
                Switch all starter rules on
              </button>
            ) : (
              <button className="button" onClick={() => setDialog("pilot")}>
                Use the pilot set
              </button>
            )}
            <button className="button" onClick={() => setDialog("templates")}>
              Add from templates
            </button>
            <button className="button button-primary" onClick={() => setDialog("new")}>
              Add group
            </button>
          </>
        }
      />

      <div className="toolbar">
        <input type="search" placeholder="Search groups, patterns and notes" aria-label="Search rules" value={query} onChange={(event) => setQuery(event.target.value)} />
        {data && data.tech_stack.length > 0 ? (
          <>
            <span className="muted small">Tech stack</span>
            {data.tech_stack.map((tag) => (
              <button key={tag} className="chip" aria-pressed={tech === tag} onClick={() => setTech(tech === tag ? "" : tag)}>
                {tag}
              </button>
            ))}
          </>
        ) : null}
      </div>

      {error ? <Notice>{error}</Notice> : null}
      {loading && !data ? <Loading /> : null}

      {data && data.total_groups === 0 ? (
        <Empty title="No rules yet">
          <p>Start from the built-in groups for Git, secrets, databases and infrastructure, then adjust them to how your team works.</p>
          <button className="button button-primary" onClick={() => setDialog("templates")}>
            Add from templates
          </button>
        </Empty>
      ) : null}

      {data && data.total_groups > 0 && data.groups.length === 0 ? <p className="muted">No group matches this search.</p> : null}

      {data?.groups.map((group) => (
        <GroupCard
          key={group.id}
          group={group}
          onChanged={() => void reload()}
          onEdit={() => setDialog({ edit: group })}
          onDelete={() => setDialog({ remove: group })}
        />
      ))}

      <Dialog open={dialog === "templates"} title="Add from templates" onClose={() => close()}>
        <TemplatePicker onDone={() => close(true)} onCancel={() => close()} />
      </Dialog>
      <Dialog open={dialog === "pilot"} title="Start with the pilot set?" onClose={() => close()}>
        {data ? (
          <>
            <p>
              This switches every starter rule off except the short list below: actions that are hard to undo and that ordinary work
              does not do. Rules you added yourself stay as they are. Switch the rest back on one at a time, or all at once, when the
              pilot shows they would not get in anyone&apos;s way.
            </p>
            <ul className="pilot-list">
              {data.pilot.map((line) => (
                <li key={`${line.group}/${line.note}`}>
                  {line.note} <span className="muted small">{line.group}</span>
                </li>
              ))}
            </ul>
            <div className="dialog-actions">
              <button className="button" onClick={() => close()}>
                Keep all rules on
              </button>
              <button className="button button-primary" onClick={() => void applyPilotSet()}>
                Use the pilot set
              </button>
            </div>
          </>
        ) : null}
      </Dialog>
      <Dialog open={dialog === "new"} title="Add group" onClose={() => close()}>
        <GroupForm group={null} onDone={() => close(true)} onCancel={() => close()} />
      </Dialog>
      <Dialog open={editing !== null} title="Edit group" onClose={() => close()}>
        {editing ? <GroupForm key={editing.id} group={editing} onDone={() => close(true)} onCancel={() => close()} /> : null}
      </Dialog>
      <Dialog open={removing !== null} title={removing ? `Delete "${removing.name}"?` : ""} onClose={() => close()}>
        {removing ? (
          <>
            <p>
              This removes the group and its {plural(removing.rule_count, "rule")} from every developer machine at the next sync. Past
              activity keeps the rule names.
            </p>
            <div className="dialog-actions">
              <button className="button" onClick={() => close()}>
                Keep group
              </button>
              <button className="button button-danger" onClick={() => remove(removing)}>
                Delete group
              </button>
            </div>
          </>
        ) : null}
      </Dialog>
    </>
  );
}
