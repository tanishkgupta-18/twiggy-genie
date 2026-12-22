import type { ReactNode } from "react";
import { Protected } from "../../components/auth";

export default function AccountLayout({ children }: { children: ReactNode }) {
  return <Protected>{children}</Protected>;
}
