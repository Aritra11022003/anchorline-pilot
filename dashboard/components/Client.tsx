"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** Re-fetches the server data every two minutes without a full reload. */
export function AutoRefresh() {
  const router = useRouter();
  useEffect(() => {
    const id = setInterval(() => router.refresh(), 120000);
    return () => clearInterval(id);
  }, [router]);
  return null;
}

/** Escape closes the open detail panel (the panel is a normal link target, so it also works without JavaScript). */
export function EscapeCloses({ href }: { href: string }) {
  const router = useRouter();
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if (e.key === "Escape") router.push(href); };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [router, href]);
  return null;
}

/** Family dropdown: submits on change, still works with the Show button when JavaScript is off. */
export function FamilyPicker({ family, count, demo = false }: { family: number; count: number; demo?: boolean }) {
  return (
    <form method="get" className="picker">
      <input type="hidden" name="view" value="family" />
      {demo && <input type="hidden" name="mode" value="demo" />}
      <label>
        Family{" "}
        <select name="family" defaultValue={String(family)} onChange={(e) => e.currentTarget.form?.requestSubmit()}>
          {Array.from({ length: count }, (_, i) => i + 1).map((n) => <option key={n} value={n}>Family {n}</option>)}
        </select>
      </label>
      <button type="submit">Show</button>
    </form>
  );
}
