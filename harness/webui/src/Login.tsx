import { useState, type SyntheticEvent } from "react";
import { post } from "./api";

export function Login({ hosted, message, onIn }: { hosted: boolean; message: string | null; onIn: () => void }) {
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [invite, setInvite] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!hosted)
    return (
      <main className="gate">
        <h1>Open the link from your terminal</h1>
        <p>
          This page works with the link the harness prints when it starts. That link carries a key
          that changes at every start.
        </p>
        {message && (
          <p className="error" role="alert">
            {message}
          </p>
        )}
      </main>
    );

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    post(creating ? "/api/signup" : "/api/login", creating ? { invite, name, password } : { name, password })
      .then(onIn)
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : "Sign-in failed. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };

  return (
    <main className="gate">
      <h1>{creating ? "Create your account" : "Sign in to TheWorker"}</h1>
      <form onSubmit={submit}>
        {creating && (
          <label>
            Invite code
            <input value={invite} onChange={(e) => { setInvite(e.target.value); }} required autoComplete="off" />
          </label>
        )}
        <label>
          Name
          <input value={name} onChange={(e) => { setName(e.target.value); }} required autoComplete="username" />
        </label>
        <label>
          Password{creating ? " (10 characters or more)" : ""}
          <input
            type="password"
            value={password}
            onChange={(e) => { setPassword(e.target.value); }}
            required
            minLength={creating ? 10 : 1}
            autoComplete={creating ? "new-password" : "current-password"}
          />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {creating ? "Create account" : "Sign in"}
        </button>
      </form>
      <button type="button" className="quiet" onClick={() => { setCreating(!creating); setError(null); }}>
        {creating ? "I already have an account" : "I have an invite code"}
      </button>
    </main>
  );
}
