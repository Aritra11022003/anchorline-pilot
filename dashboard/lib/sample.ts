// Local layout-testing switches. They are honoured ONLY in development or test builds, so a production deployment
// (including `next start` and any Vercel environment) can never show a sample-data indicator or run on a test clock.
// Demo Mode (?mode=demo) is the only public fictional-data mode.
export type Sample = { on: boolean; now?: string };

export function sampleSettings(env: Record<string, string | undefined> = process.env): Sample {
  const devOrTest = env.NODE_ENV === "development" || env.NODE_ENV === "test";
  if (!devOrTest || env.VERCEL || env.VERCEL_ENV || env.UI_SAMPLE_DATA !== "1") return { on: false };
  return { on: true, now: env.UI_SAMPLE_NOW };
}
