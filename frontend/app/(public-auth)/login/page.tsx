import { Suspense } from "react";
import { AuthForm } from "../../../components/auth-form";

export default function Login() {
  return (
    <Suspense fallback={<p role="status">Loading sign in…</p>}>
      <AuthForm mode="login" />
    </Suspense>
  );
}
