export type Decision = "allow" | "ask" | "deny";
export type Tool = "Shell" | "FileRead" | "FileWrite" | "MCP" | "WebFetch";

export interface Rule {
  id: number;
  group: number;
  tool: Tool;
  pattern: string;
  decision: Decision;
  note: string;
  enabled: boolean;
}

export interface RuleGroup {
  id: number;
  name: string;
  description: string;
  tech_stack: string[];
  enabled: boolean;
  position: number;
  template_key: string;
  rule_count: number;
  enabled_rule_count?: number;
  rules?: Rule[];
}

export interface RuleGroupList {
  groups: RuleGroup[];
  total_groups: number;
  total_rules: number;
  rules_on: number;
  starter_rules_off: number;
  pilot: { group: string; note: string; patterns: number }[];
  tech_stack: string[];
}

export interface Template {
  key: string;
  name: string;
  description: string;
  tech_stack: string[];
  rule_count: number;
  installed: boolean;
}

export interface Skill {
  id: number;
  name: string;
  description: string;
  content: string;
  file_names?: string[];
  source_url: string;
  enabled: boolean;
  updated_at: string;
}

export interface Connector {
  id: number;
  name: string;
  url: string;
  transport: "http" | "sse";
  description: string;
  icon_url: string;
  enabled: boolean;
}

export type DeviceState = "up_to_date" | "outdated" | "hooks_removed";

export interface Device {
  id: number;
  hostname: string;
  platform: string;
  client_version: string;
  config_version: number;
  mode: "enforce" | "monitor";
  hooks_installed: boolean;
  agents: string[];
  last_seen: string | null;
  state: DeviceState;
}

export interface Developer {
  id: number;
  email: string;
  name: string;
  role: "admin" | "developer";
  status: "invited" | "accepted";
  invited_at: string;
  is_demo: boolean;
  devices: Device[];
}

export interface Fleet {
  developers: number;
  config_version: number;
  client_version: string;
  up_to_date: number;
  outdated: number;
  not_installed: number;
  hooks_removed: number;
}

export type Enforcement = "enforce" | "developer_choice" | "monitor";

export interface Organisation {
  name: string;
  enabled_tools: string[];
  enforcement: Enforcement;
  capture_prompts: boolean;
  public_url: string;
  config_version: number;
  known_tools: string[];
}

export interface ActivityEvent {
  id: number;
  occurred_at: string;
  developer_email: string;
  hostname: string;
  agent: string;
  session_id: string;
  kind: "prompt" | "tool";
  tool: string;
  target: string;
  decision: Decision;
  enforced: boolean;
  rule: number | null;
  rule_label: string;
  repo: string;
  branch: string;
  prompt_chars: number;
  prompt_text: string;
  is_demo: boolean;
}

export interface Overview {
  organisation: string;
  enforcement: Enforcement;
  fleet: Fleet;
  rules: { groups: number; rules: number };
  skills: number;
  connectors: number;
  last_7_days: { prompts: number; tool_calls: number; denied: number; asked: number; active_developers: number };
  by_day: { day: string; allow: number; ask: number; deny: number }[];
  top_rules: { rule_label: string; decision: Decision; n: number }[];
  recent_stops: ActivityEvent[];
  devices_seen_today: number;
}

export interface Status {
  organisation: string;
  public_url: string;
  demo: boolean;
  demo_developers: number;
}

export interface Onboarding {
  organisation: string;
  public_url: string;
  enforcement: Enforcement;
  capture_prompts: boolean;
  rule_groups: number;
  rules: number;
  invited: number;
  accepted: number;
  machines: number;
  machines_with_hooks: number;
  events: number;
  first_event_at: string | null;
  admins: string[];
  client_available: boolean;
  client_version: string;
}

const INVITE_PLACEHOLDER = "PASTE-YOUR-INVITE-CODE";

/** The two lines a developer runs. uv installs the client from this server and keeps it up to date. */
export function setupCommands(publicUrl: string, inviteCode = INVITE_PLACEHOLDER) {
  return `uv tool install agov --default-index ${publicUrl}/simple/
agov setup --invite ${inviteCode}`;
}

/** The same without uv: one file, run with the Python already on the machine. It does not update itself. */
export function setupCommandsWithoutUv(publicUrl: string, inviteCode = INVITE_PLACEHOLDER) {
  return `curl -fsSL -o agov.pyz ${publicUrl}/download/agov.pyz
python3 agov.pyz setup --invite ${inviteCode}`;
}

export const TOOL_NAMES: Record<string, string> = {
  "claude-code": "Claude Code",
  codex: "Codex",
  cursor: "Cursor",
};
