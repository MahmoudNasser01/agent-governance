"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Decision } from "@/lib/types";

const VERDICT_WORD: Record<Decision, string> = { allow: "Allow", ask: "Ask", deny: "Deny" };

export function Verdict({ decision, recorded = false }: { decision: Decision; recorded?: boolean }) {
  return (
    <span className={`verdict verdict-${decision}`} title={recorded ? "Recorded only; the machine was in monitor mode" : undefined}>
      {VERDICT_WORD[decision]}
      {recorded && decision !== "allow" ? <span className="verdict-note"> (not applied)</span> : null}
    </span>
  );
}

/** The one recurring shape in this product: a verdict, a tool and the pattern it applies to. */
export function RuleLine({
  decision,
  tool,
  pattern,
  off = false,
  children,
}: {
  decision: Decision;
  tool: string;
  pattern: string;
  off?: boolean;
  children?: ReactNode;
}) {
  return (
    <div className={`rule-line${off ? " rule-off" : ""}`}>
      <Verdict decision={decision} />
      <span className="rule-tool">{tool}</span>
      <code className="rule-pattern">{pattern}</code>
      {children}
    </div>
  );
}

export function PageHeader({ title, summary, actions }: { title: string; summary?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {summary ? <p className="page-summary">{summary}</p> : null}
      </div>
      {actions ? <div className="page-actions">{actions}</div> : null}
    </header>
  );
}

export function Notice({ tone = "error", children }: { tone?: "error" | "info"; children: ReactNode }) {
  return (
    <p className={`notice notice-${tone}`} role={tone === "error" ? "alert" : "status"}>
      {children}
    </p>
  );
}

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="empty">
      <h2>{title}</h2>
      <div>{children}</div>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint ? <span className="field-hint">{hint}</span> : null}
    </label>
  );
}

export function Dialog({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    if (open && !node.open) node.showModal();
    if (!open && node.open) node.close();
  }, [open]);
  return (
    <dialog ref={ref} className="dialog" onClose={onClose} onClick={(event) => event.target === ref.current && onClose()}>
      {open ? (
        <div className="dialog-body">
          <h2>{title}</h2>
          {children}
        </div>
      ) : null}
    </dialog>
  );
}

export function Loading() {
  return <p className="loading">Loading…</p>;
}


/** An on/off control. The label says what is being switched, for screen readers. */
export function Switch({ checked, label, onChange }: { checked: boolean; label: string; onChange: () => void }) {
  return <button type="button" role="switch" aria-checked={checked} aria-label={label} className="switch" onClick={onChange} />;
}

const TILE_TONES = 5;

function tone(name: string) {
  let sum = 0;
  for (const character of name) sum += character.charCodeAt(0);
  return sum % TILE_TONES;
}

/** A square with the first letter of a name, coloured by the name so the same thing always looks the same. */
export function Monogram({ name }: { name: string }) {
  return (
    <span className={`tile tile-tone-${tone(name)}`} aria-hidden="true">
      {(name.match(/[a-z0-9]/i)?.[0] ?? "?").toUpperCase()}
    </span>
  );
}

function iconCandidates(url: string): string[] {
  try {
    const host = new URL(url).hostname;
    const labels = host.split(".");
    const parent = labels.length > 2 ? labels.slice(-2).join(".") : host;
    // The server's own host first, then the usual places on the site it belongs to.
    const places = [`https://${host}/favicon.ico`];
    for (const site of [parent, `www.${parent}`]) {
      for (const file of ["favicon.ico", "favicon.svg", "favicon.png", "apple-touch-icon.png"]) {
        places.push(`https://${site}/${file}`);
      }
    }
    return [...new Set(places)];
  } catch {
    return [];
  }
}

/**
 * The picture for a server: the address an admin gave, or else the icon of the
 * website the server lives on, loaded by the browser from that site itself.
 * Nothing is stored or redrawn here. A monogram shows until a picture loads,
 * and stays when none does.
 */
export function SiteIcon({ url, name, icon = "" }: { url: string; name: string; icon?: string }) {
  const candidates = [...(icon.startsWith("https://") ? [icon] : []), ...iconCandidates(url)];
  const key = candidates.join(" ");
  const [state, setState] = useState({ key, failed: 0, loaded: false });
  // Start again when the addresses change (typing in the form, or a saved edit).
  const current = state.key === key ? state : { key, failed: 0, loaded: false };
  const src = candidates[current.failed];
  return (
    <span className="tile-stack">
      {current.loaded ? null : <Monogram name={name} />}
      {src ? (
        <span className={`tile tile-image${current.loaded ? "" : " tile-pending"}`} aria-hidden="true">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            key={src}
            src={src}
            alt=""
            width={20}
            height={20}
            referrerPolicy="no-referrer"
            onLoad={() => setState({ ...current, loaded: true })}
            onError={() => setState({ ...current, failed: current.failed + 1 })}
          />
        </span>
      ) : null}
    </span>
  );
}
