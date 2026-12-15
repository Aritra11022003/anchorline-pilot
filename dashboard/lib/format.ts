// Display helpers. Timestamps are shown in IST; trading dates stay in ET as written by the worker.
const istFmt = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const etFmt = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "numeric", hourCycle: "h23",
});

export const validTs = (ts?: string) => !!ts && !Number.isNaN(Date.parse(ts));
export const ist = (ts?: string) => (validTs(ts) ? `${istFmt.format(new Date(ts!))} IST` : "-");

export function ago(ts: string | undefined, now: Date): string {
  if (!validTs(ts)) return "unknown";
  const m = Math.max(0, Math.round((now.getTime() - Date.parse(ts!)) / 60000));
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  if (m < 48 * 60) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} d ago`;
}

/** Regular US hours, Mon-Fri 09:30-16:00 ET. Exchange holidays are not modelled. */
export function marketOpenApprox(now: Date): boolean {
  const p = Object.fromEntries(etFmt.formatToParts(now).map((x) => [x.type, x.value]));
  if (p.weekday === "Sat" || p.weekday === "Sun") return false;
  const mins = Number(p.hour) * 60 + Number(p.minute);
  return mins >= 9 * 60 + 30 && mins < 16 * 60;
}

const utcDate = (s: string) => new Date(`${s}T00:00:00Z`);
const isWeekday = (d: Date) => d.getUTCDay() !== 0 && d.getUTCDay() !== 6;

/** Weekday sessions elapsed after `entry` up to and including `today` (YYYY-MM-DD, ET). */
export function sessionsSince(entry: string, today: string): number {
  let n = 0;
  for (let d = utcDate(entry); ; ) {
    d = new Date(d.getTime() + 86400000);
    if (d > utcDate(today)) break;
    if (isWeekday(d)) n++;
  }
  return n;
}

export function addSessions(entry: string, count: number): string {
  let d = utcDate(entry);
  let n = 0;
  while (n < count) {
    d = new Date(d.getTime() + 86400000);
    if (isWeekday(d)) n++;
  }
  return d.toISOString().slice(0, 10);
}

export const hostOf = (url?: string) => {
  try {
    return new URL(url ?? "").hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
};

export const isHttp = (url?: string) => /^https?:\/\//i.test(url ?? "");
