import React, { useEffect, useRef, useState } from "react";
import { call } from "./api.js";
import { endTone, ring } from "./sounds.js";

const SILENCE = 1300, NO_SPEECH = 8000, LONGEST = 15000; // milliseconds
const ENDED = 1400; // how long "Call ended" stays on the screen
const clock = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// The customer's side of a call: ring, then take turns speaking and listening.
export default function Call({ id, brand, onStart, onEnd }) {
  const [state, setState] = useState("ringing");
  const [lines, setLines] = useState({ you: "", them: "" });
  const [level, setLevel] = useState(0);
  const [seconds, setSeconds] = useState(null); // since the call was connected
  const [silent, setSilent] = useState(false); // the browser is blocking the ringtone
  const phone = useRef({ over: false });

  function close(why, sent) {
    const p = phone.current;
    if (p.over) return;
    p.over = true;
    p.mic?.getTracks().forEach((t) => t.stop());
    p.voice?.stop();
    window.speechSynthesis?.cancel();
    if (p.sound?.state === "running") endTone(p.sound);
    setLevel(0);
    setState("ended");
    p.leaving = setTimeout(async () => {
      p.sound?.close();
      await Promise.race([sent, wait(5000)]); // the server must know first, or the page would ring again
      onEnd(why);
    }, ENDED);
  }
  function hangUp(declined) {
    close("", call(`/call/${id}/end${declined ? "?declined=true" : ""}`, null, "POST").catch(() => {}));
  }
  useEffect(() => {
    const p = phone.current;
    p.over = false;
    const leave = () => p.mic && !p.over && navigator.sendBeacon(`/api/call/${id}/end`);
    addEventListener("pagehide", leave);
    return () => { removeEventListener("pagehide", leave); p.over = true; clearTimeout(p.leaving); p.mic?.getTracks().forEach((t) => t.stop()); };
  }, [id]);
  useEffect(() => {
    if (state !== "ringing") return;
    const title = document.title, stop = ring(setSilent);
    document.title = "📞 Incoming call";
    return () => { stop(); document.title = title; };
  }, [state === "ringing"]);
  const connected = seconds !== null && state !== "ended";
  useEffect(() => {
    if (!connected) return;
    const from = Date.now(), timer = setInterval(() => setSeconds(Math.floor((Date.now() - from) / 1000)), 500);
    return () => clearInterval(timer);
  }, [connected]);

  async function speak({ audio, texts, lang }) {
    const p = phone.current;
    setState("speaking");
    if (audio) {
      const bytes = Uint8Array.from(atob(audio), (c) => c.charCodeAt(0));
      const source = p.sound.createBufferSource();
      source.buffer = await p.sound.decodeAudioData(bytes.buffer);
      if (p.over) return; // hung up while the audio was being decoded
      source.connect(p.sound.destination);
      p.voice = source;
      source.start();
      await Promise.race([new Promise((r) => { source.onended = r; }), wait(source.buffer.duration * 1000 + 1500)]);
    } else if (texts.length && window.speechSynthesis) { // Sarvam is down: use the browser's own voice
      const u = new SpeechSynthesisUtterance(texts.join(" ").replace(/https?:\S+|\([^)]*\)/g, ""));
      u.lang = { en: "en-IN", ta: "ta-IN" }[lang] || "hi-IN";
      await Promise.race([new Promise((r) => { u.onend = u.onerror = r; speechSynthesis.speak(u); }), wait(20000)]);
    }
  }

  // Records until the customer has spoken and then paused.
  async function listen() {
    const p = phone.current, parts = [], started = performance.now();
    setState("listening");
    const recorder = new MediaRecorder(p.mic);
    recorder.ondataavailable = (e) => parts.push(e.data);
    const stopped = new Promise((r) => { recorder.onstop = r; });
    recorder.start();
    p.done = false;
    const wave = new Float32Array(p.ear.fftSize);
    let spoke = 0, last = 0, floor = 0.01;
    while (!p.over && !p.done) {
      await wait(80);
      p.ear.getFloatTimeDomainData(wave);
      const loud = Math.sqrt(wave.reduce((a, x) => a + x * x, 0) / wave.length), now = performance.now() - started;
      if (loud < floor * 2) floor = 0.95 * floor + 0.05 * Math.max(loud, 0.004); // follows the background noise
      setLevel(Math.min(1, loud * 6));
      if (loud > Math.max(0.015, floor * 2.5)) { spoke += 80; last = now; }
      if (spoke > 150 && now - last > SILENCE || spoke <= 150 && now > NO_SPEECH || now > LONGEST) break;
    }
    recorder.stop();
    await stopped;
    setLevel(0);
    const seconds = (performance.now() - started) / 1000;
    return { sound: spoke > 150 || p.done ? new Blob(parts, { type: recorder.mimeType }) : new Blob([]), seconds };
  }

  async function answer() {
    const p = phone.current;
    onStart();
    setState("connecting");
    try {
      p.sound = new AudioContext(); // made during the tap, so phones allow sound
      p.sound.resume();
      try {
        p.mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      } catch {
        call(`/call/${id}/end?declined=true`, null, "POST").catch(() => {});
        return close("The call needs your microphone. You can reply here in the chat instead.");
      }
      p.ear = p.sound.createAnalyser();
      p.ear.fftSize = 1024;
      p.sound.createMediaStreamSource(p.mic).connect(p.ear);
      let r = await call(`/call/${id}/answer`, null, "POST"), quiet = 0;
      if (p.over) return;
      setSeconds(0);
      while (!p.over) {
        setLines((l) => ({ you: r.heard || l.you, them: r.texts.join(" ") || l.them }));
        await speak(r);
        if (p.over) return;
        if (r.ended) return close();
        const { sound, seconds } = await listen();
        if (p.over) return;
        quiet = sound.size ? 0 : quiet + 1;
        if (quiet === 2) return hangUp();
        setState("thinking");
        const res = await fetch(`/api/call/${id}/turn?seconds=${seconds.toFixed(1)}`, { method: "POST", body: sound, headers: { "Content-Type": sound.type || "audio/webm" } });
        r = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof r.detail === "string" ? r.detail : "The call was cut off. You can reply here in the chat.");
      }
    } catch (e) {
      if (!p.over) call(`/call/${id}/end`, null, "POST").catch(() => {});
      close(e.message);
    }
  }

  const text = { ringing: "Incoming voice call", connecting: "Connecting…", speaking: "Speaking", listening: "Listening, please speak", thinking: "One moment…", ended: "Call ended" }[state];
  return (
    <section className={`call ${state}`} role="dialog" aria-label="Voice call">
      <div className="caller">
        <div className="face" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 2 3 6.5v11L12 22l9-4.5v-11L12 2Zm0 2.2 6.3 3.2L12 10.6 5.7 7.4 12 4.2ZM5 9.1l6 3v7.2l-6-3V9.1Zm8 10.2v-7.2l6-3v7.2l-6 3Z" /></svg></div>
        <h2>Dellivery</h2>
        <p>About your {brand} order</p>
        <p className="state"><span role="status">{text}</span>{seconds !== null && <span className="clock">{clock(seconds)}</span>}</p>
        {state === "ringing" && silent && <p className="tap">Tap anywhere to hear the ringtone</p>}
      </div>
      <div className="said">{lines.you && <p className="you">You: {lines.you}</p>}{lines.them && <p>{lines.them}</p>}</div>
      <div className="wave" aria-hidden="true">{[0.5, 0.8, 1, 0.8, 0.5].map((size, i) => <i key={i} style={state === "listening" ? { height: `${12 + level * size * 88}%` } : undefined} />)}</div>
      <div className="keys">
        {state === "ringing" && <><Key kind="no" label="Decline" onClick={() => hangUp(true)} /><Key kind="yes" label="Answer" onClick={answer} /></>}
        {state === "listening" && <Key kind="done" label="I have finished" onClick={() => { phone.current.done = true; }} />}
        {state !== "ringing" && <Key kind="no" label="Hang up" disabled={state === "ended"} onClick={() => hangUp()} />}
      </div>
    </section>
  );
}

const HANDSET = "M6.6 10.8a15 15 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.45.57 3.57a1 1 0 0 1-.25 1.02l-2.22 2.2Z";
const Key = ({ kind, label, ...rest }) => (
  <button className={kind} {...rest}><span><svg viewBox="0 0 24 24" aria-hidden="true"><path d={kind === "done" ? "m9 16.2-4.2-4.2-1.4 1.4L9 19 21 7l-1.4-1.4L9 16.2Z" : HANDSET} /></svg></span>{label}</button>
);
