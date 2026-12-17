import "@fontsource-variable/hanken-grotesk";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";

import type { Metadata } from "next";
import type { ReactNode } from "react";

import { DemoBanner } from "@/components/DemoBanner";
import { Nav } from "@/components/Nav";

export const metadata: Metadata = {
  title: "Agent governance",
  description: "What AI coding agents are doing across the team, and the rules they work under.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <a className="skip" href="#main">
          Skip to content
        </a>
        <div className="shell">
          <Nav />
          <main id="main">
            <DemoBanner />
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}
