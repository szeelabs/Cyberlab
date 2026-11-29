import { useEffect, useState } from "react";

import {
  AuthError,
  enabledProviders,
  PROVIDERS,
  providerSignInUrl,
  requestPasswordReset,
  signIn,
  signUp,
  type AuthConfig,
  type ProviderId,
  type Session,
} from "../auth";

type Props = { cfg: AuthConfig; onSignedIn: (s: Session) => void; initialError?: string | null };

/** Email + password sign-in and account creation (Supabase Auth). */
export function SignIn({ cfg, onSignedIn, initialError = null }: Props) {
  const [mode, setMode] = useState<"signin" | "signup" | "forgot">("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(initialError);
  const [notice, setNotice] = useState<string | null>(null);
  const [providers, setProviders] = useState<ProviderId[]>([]);

  useEffect(() => {
    void enabledProviders(cfg).then(setProviders);
  }, [cfg]);
  const here = `${window.location.origin}${window.location.pathname}`;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      if (mode === "forgot") {
        await requestPasswordReset(cfg, email.trim(), `${window.location.origin}${window.location.pathname}`);
        setNotice(`If an account exists for ${email.trim()}, we sent it a link to choose a new password. Check your inbox (and spam).`);
        setMode("signin");
      } else if (mode === "signin") {
        onSignedIn(await signIn(cfg, email.trim(), password));
      } else {
        const s = await signUp(cfg, email.trim(), password);
        if (s) onSignedIn(s);
        else {
          setNotice(`Account created. We sent a confirmation link to ${email.trim()}: open it, then sign in here.`);
          setMode("signin");
        }
      }
    } catch (err) {
      setError(err instanceof AuthError ? err.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="signin">
      <section className="panel" aria-label={mode === "signin" ? "Sign in" : mode === "signup" ? "Create account" : "Reset password"}>
        <div className="brand" style={{ fontSize: 22 }}>Cyber<span>Lab</span></div>
        <h1>{mode === "signin" ? "Sign in" : mode === "signup" ? "Create your account" : "Forgot your password?"}</h1>
        <p className="muted small">
          Your own Linux machines for ethical hacking practice, in the browser. Nothing is installed on your computer.
        </p>
        <form onSubmit={submit} style={{ display: "grid", gap: 10 }}>
          <label className="field">
            Email
            <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          {mode !== "forgot" && <label className="field">
            Password
            <input
              type="password"
              autoComplete={mode === "signin" ? "current-password" : "new-password"}
              required
              minLength={mode === "signup" ? 8 : undefined}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>}
          {mode === "forgot" && <span className="muted small">We'll email you a link to choose a new password.</span>}
          {mode === "signup" && <span className="muted small">At least 8 characters.</span>}
          <button className="primary" type="submit" disabled={busy}>
            {busy ? "Please wait…" : mode === "signin" ? "Sign in" : mode === "signup" ? "Create account" : "Send reset link"}
          </button>
        </form>
        {mode !== "forgot" && providers.length > 0 && (
          <div style={{ display: "grid", gap: 8 }} aria-label="Other ways to sign in">
            <div className="muted small" style={{ textAlign: "center" }}>or</div>
            {PROVIDERS.filter((p) => providers.includes(p.id)).map((p) => (
              <a key={p.id} className="button" href={providerSignInUrl(cfg, p.id, here)}>
                Continue with {p.label}
              </a>
            ))}
          </div>
        )}
        {error && <div className="notice error" role="alert">{error}</div>}
        {notice && <div className="notice ok" role="status">{notice}</div>}
        <div className="row small">
          {mode === "signin" ? (
            <>
              New here? <button className="link" onClick={() => { setMode("signup"); setError(null); }}>Create an account</button>
              <span className="spacer" />
              <button className="link" onClick={() => { setMode("forgot"); setError(null); setNotice(null); }}>Forgot password?</button>
            </>
          ) : (
            <>Already have an account? <button className="link" onClick={() => { setMode("signin"); setError(null); }}>Sign in</button></>
          )}
        </div>
        <p className="muted small">Practise only on your own lab machines, CTFs, or systems you have written permission to test.</p>
      </section>
    </div>
  );
}
