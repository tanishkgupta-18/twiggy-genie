import { Suspense } from "react";
import { AuthForm } from "../../../components/auth-form";

export default function Signup() {
  return (
    <Suspense fallback={<p role="status">Loading signup…</p>}>
      <AuthForm mode="signup" />
    </Suspense>
  );
}
