import { Suspense } from "react";
import { Workspace } from "../../../components/workspace";

export default function Page() {
  return (
    <Suspense
      fallback={
        <main className="session-loading">
          <p role="status">Opening Genie…</p>
        </main>
      }
    >
      <Workspace />
    </Suspense>
  );
}
