"use client";

export default function AppError({ reset }: { reset: () => void }) {
  return (
    <main className="session-loading">
      <h1>Something went wrong.</h1>
      <button type="button" className="button primary" onClick={reset}>
        Try again
      </button>
    </main>
  );
}
