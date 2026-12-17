"use client";

import { useState } from "react";

import { api, plural, useApi } from "@/lib/api";
import type { Status } from "@/lib/types";

/** Shown on every page while made-up accounts or activity exist, so nobody mistakes them for real. */
export function DemoBanner() {
  const { data } = useApi<Status>("status");
  const [removing, setRemoving] = useState(false);
  if (!data?.demo) return null;

  async function remove() {
    setRemoving(true);
    try {
      await api("demo", { method: "DELETE" });
      window.location.reload();
    } finally {
      setRemoving(false);
    }
  }

  return (
    <aside className="demo-banner" role="note">
      <p>
        <strong>Demo data is loaded.</strong> {plural(data.demo_developers, "account")} marked Demo and their activity are
        invented. None of it happened.
      </p>
      <button className="button button-small" onClick={remove} disabled={removing}>
        {removing ? "Removing…" : "Remove demo data"}
      </button>
    </aside>
  );
}
