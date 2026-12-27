import { useCallback, useEffect, useRef, useState } from "react";

export const session = {
  get: () => sessionStorage.getItem("ops_token"),
  set: (t) => (t ? sessionStorage.setItem("ops_token", t) : sessionStorage.removeItem("ops_token")),
};

export async function call(path, body, method = body === undefined ? "GET" : "POST") {
  let res;
  try {
    res = await fetch("/api" + path, {
      method,
      headers: { "Content-Type": "application/json", ...(session.get() && { Authorization: "Bearer " + session.get() }) },
      body: body == null ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("No connection. Check your internet and try again.");
  }
  const data = await res.json().catch(() => ({}));
  if (res.ok) return data;
  const error = new Error(typeof data.detail === "string" ? data.detail : "The server had a problem. Try again in a minute.");
  error.status = res.status;
  throw error;
}

// Loads a path now and again every few seconds, but not while the browser tab is hidden, unless hidden is true.
export function useLive(path, seconds, hidden = false) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const current = useRef(path);
  current.current = path;
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await call(path);
      if (current.current === path) { setData(d); setError(null); } // ignore answers for an older selection
    } catch (e) {
      if (current.current === path) setError(e);
    }
  }, [path]);
  useEffect(() => {
    setData(null);
    setError(null);
    load();
    const timer = setInterval(() => (hidden || document.visibilityState === "visible") && load(), seconds * 1000);
    return () => clearInterval(timer);
  }, [load, seconds, hidden]);
  return { data, setData, error, load };
}

export const time = (iso) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
export const dayTime = (iso) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
