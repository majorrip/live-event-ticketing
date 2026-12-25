import { useState, type SyntheticEvent } from "react";
import { api, messageOf } from "../lib/api";
import type { User } from "../lib/types";

export function SignInForm({ onSignIn }: { onSignIn: (user: User) => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: SyntheticEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const body = { email: form.get("email"), password: form.get("password") };
      onSignIn((await api<{ user: User }>("/api/session", { body })).user);
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  }
  return (
    <form className="sign-in-form" onSubmit={(e) => void submit(e)}>
      <label>Email<input name="email" type="email" autoComplete="username" required /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
      {error && <p className="hint hint-warn" role="alert">{error}</p>}
      <button className="button primary" disabled={busy}>Sign in</button>
    </form>
  );
}
