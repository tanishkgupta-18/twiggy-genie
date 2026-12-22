"use client";

import { Compass, History, MessageCircle, Plug, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Brand } from "./ui";

export const destinations = [
  { href: "/genie", text: "Genie", icon: MessageCircle },
  { href: "/explore", text: "Explore", icon: Compass },
  { href: "/orders", text: "Orders", icon: History },
  { href: "/preferences", text: "Preferences", icon: SlidersHorizontal },
  { href: "/mcp", text: "MCP integration", icon: Plug },
];

export function Navigation({ close }: { close?: () => void }) {
  const path = usePathname();
  return (
    <nav className="navigation" aria-label="Account navigation">
      {destinations.map(({ href, text, icon: Icon }) => (
        <Link
          href={href}
          key={href}
          onClick={close}
          aria-current={path === href || path.startsWith(`${href}/`) ? "page" : undefined}
        >
          <Icon size={17} />
          <span>{text}</span>
        </Link>
      ))}
    </nav>
  );
}

export function PageShell({ children }: { children: ReactNode }) {
  return (
    <div className="subpage">
      <header className="subpage-header">
        <Brand />
        <Navigation />
      </header>
      <main className="page-content">{children}</main>
    </div>
  );
}
