"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

/* Small line icons, drawn on a 16-unit grid and coloured by the link they sit in. */
const ICONS: Record<string, ReactNode> = {
  flag: <path d="M3.5 14V2.5m0 .5h8l-1.8 2.75L11.5 8.5h-8" />,
  grid: <path d="M2.5 2.5h4.5v4.5H2.5zm6.5 0h4.5v4.5H9zm-6.5 6.5h4.5v4.5H2.5zm6.5 0h4.5v4.5H9z" />,
  pulse: <path d="M1.5 8.5h3l1.75-5 3 9 1.75-4h3.5" />,
  shield: <path d="M8 1.75 13 3.5v4c0 3.2-2 5.5-5 6.75C5 13 3 10.700 3 7.500v-4zM5.750 8l1.600 1.600 3-3.200" />,
  book: <path d="M8 3.75C6.500 2.750 4.500 2.500 2.500 2.750v9.500c2-.250 4 0 5.500 1 1.500-1 3.500-1.250 5.500-1v-9.500c-2-.250-4 0-5.500 1zm0 0v9.500" />,
  link: <path d="M6.750 9.250a2.750 2.750 0 0 0 3.900 0l2.100-2.100a2.750 2.750 0 0 0-3.900-3.900l-.700.700m1.100 2.800a2.750 2.750 0 0 0-3.900 0l-2.100 2.100a2.750 2.750 0 0 0 3.900 3.900l.700-.700" />,
  people: <path d="M6 7.250a2.250 2.250 0 1 0 0-4.500 2.250 2.250 0 0 0 0 4.500zm-4 6c0-2.200 1.800-3.750 4-3.750s4 1.550 4 3.750m1-6.250a2 2 0 0 0 0-4m1 6.750c1.200.500 2 1.650 2 3.250" />,
  building: <path d="M3.500 13.500v-11h6v11m0-7h3v7m-10.500 0h13M5.750 5h1.500m-1.500 2.500h1.500m-1.500 2.500h1.500" />,
  code: <path d="m5.500 4.500-3.500 3.500 3.500 3.500m5-7 3.500 3.500-3.500 3.500M9 3l-2 10" />,
};

function Icon({ name }: { name: string }) {
  return (
    <svg className="rail-icon" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {ICONS[name]}
    </svg>
  );
}

const SECTIONS = [
  { label: null, links: [{ href: "/get-started", label: "Get started", icon: "flag" }] },
  {
    label: "Watch",
    links: [
      { href: "/", label: "Overview", icon: "grid" },
      { href: "/activity", label: "Activity", icon: "pulse" },
    ],
  },
  {
    label: "Policy",
    links: [
      { href: "/rules", label: "Rules", icon: "shield" },
      { href: "/skills", label: "Skills", icon: "book" },
      { href: "/connectors", label: "Connectors", icon: "link" },
    ],
  },
  {
    label: "Team",
    links: [
      { href: "/users", label: "Users", icon: "people" },
      { href: "/organisation", label: "Organisation", icon: "building" },
      { href: "/developers", label: "For developers", icon: "code" },
    ],
  },
];

export function Nav() {
  const pathname = usePathname();
  return (
    <nav className="rail" aria-label="Main">
      <div className="rail-name">
        <span className="rail-mark" aria-hidden="true" />
        Agent governance
      </div>
      {SECTIONS.map((section) => (
        <div className="rail-section" key={section.label ?? "start"}>
          {section.label ? <p className="rail-label">{section.label}</p> : null}
          <ul>
            {section.links.map((link) => {
              const current = link.href === "/" ? pathname === "/" : pathname.startsWith(link.href);
              return (
                <li key={link.href}>
                  <Link href={link.href} aria-current={current ? "page" : undefined}>
                    <Icon name={link.icon} />
                    {link.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      <p className="rail-foot">Internal tool. Activity shown here is recorded on developer machines.</p>
    </nav>
  );
}
