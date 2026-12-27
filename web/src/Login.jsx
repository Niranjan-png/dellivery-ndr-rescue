import React, { useState } from "react";
import { call } from "./api.js";

export default function Login({ onSignIn }) {
  const [form, setForm] = useState({ username: "", password: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const field = (name) => ({ value: form[name], onChange: (e) => setForm({ ...form, [name]: e.target.value }), required: true });

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      onSignIn((await call("/ops/login", form)).token);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <form onSubmit={submit}>
        <h1>NDR rescue desk</h1>
        <p>See every customer we messaged after a failed delivery, and step in when they need a person.</p>
        <label>User name<input autoFocus autoComplete="username" autoCapitalize="none" spellCheck={false} {...field("username")} /></label>
        <label>Password<input type="password" autoComplete="current-password" {...field("password")} /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        <p className="hint">Demo login: <b>ops</b> with password <b>rescue-demo-2026</b>. All shipments are sandbox data.</p>
      </form>
    </main>
  );
}
