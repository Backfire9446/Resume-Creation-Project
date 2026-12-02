// The server answers 409 session_replaced when a write targets an interview that
// another tab (or a restart) has since replaced.
export function isSessionReplaced(err: unknown): boolean {
  const e = err as { response?: { status?: number; data?: { code?: string } } };
  return e?.response?.status === 409 && e.response.data?.code === "session_replaced";
}
