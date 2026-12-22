import { MCPSettings } from "../../components/mcp-settings";

export const dynamic = "force-dynamic";

export default function Page() {
  const endpoint =
    process.env.MCP_PUBLIC_URL ??
    (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000/mcp" : null);
  return <MCPSettings endpoint={endpoint} />;
}
