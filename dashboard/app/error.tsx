"use client";

export default function Error({ reset }: { error: Error; reset: () => void }) {
  return (
    <main>
      <div className="error" role="alert">Something went wrong while showing the dashboard. The data is safe; please try again.</div>
      <button onClick={reset}>Retry</button>
    </main>
  );
}
