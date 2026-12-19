import { useState } from "react";

import { Api, explain, type Me } from "../api";
import { Notice } from "../components/Status";

export function SignIn({ onSignedIn }: { onSignedIn: (api: Api, me: Me, token: string) => void }) {
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const api = new Api(token.trim());
    try {
      onSignedIn(api, await api.me(), token.trim());
    } catch (e) {
      setError(explain(e).replace("Your session has ended. Sign in again.", "This token is not valid."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="signin">
      <form onSubmit={submit}>
        <div className="wordmark">
          BankB <small>accounting assistant</small>
        </div>
        <p>
          Ask about the accounting policies, check postings against the posting rules, and send
          corrections to the Chief Accountant.
        </p>
        <label className="field">
          Access token
          <input
            type="password"
            autoComplete="off"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            required
          />
        </label>
        {error ? <Notice kind="error">{error}</Notice> : null}
        <div className="row">
          <button className="button" type="submit" disabled={busy || token.trim().length < 10}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </div>
        <p className="muted small">
          Your administrator issues tokens with <code>python -m ai_banking.users</code>. A token is
          shown once; keep it like a password. It stays in this tab until you sign out.
        </p>
      </form>
    </main>
  );
}
