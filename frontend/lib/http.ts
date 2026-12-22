export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
  ) {
    super(message);
  }
}

export async function checked(response: Response) {
  if (response.ok) return response;
  const payload = await response.json().catch(() => null);
  const message =
    payload?.error?.message ?? (typeof payload?.detail === "string" ? payload.detail : null);
  throw new ApiError(
    response.status,
    message || "That request could not be completed.",
    payload?.error?.code,
  );
}

export const jsonBody = (body: unknown, method = "POST"): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export function errorText(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Your session expired. Sign in again.";
    if (error.status === 429) return "Too many requests. Wait a moment and try again.";
    return error.message;
  }
  return "Connection interrupted. Check your connection and try again.";
}
