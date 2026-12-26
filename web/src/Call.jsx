import React, { useEffect, useRef, useState } from "react";
import { call } from "./api.js";

const SILENCE = 1300, NO_SPEECH = 8000, LONGEST = 15000; // milliseconds
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// The customer's side of a call: ring, then take turns speaking and listening.
export default function Call({ id, brand, onStart, onEnd }) {
  const [state, setState] = useState("ringing");
  const [lines, setLines] = useState({ you: "", them: "" });
  const [level, setLevel] = useState(0);
  const phone = useRef({ over: false });

  function close(why) {
    const p = phone.current;
    if (p.over) return;
    p.over = true;
    p.mic?.getTracks().forEach((t) => t.stop());
    p.sound?.close();
    window.speechSynthesis?.cancel();
    onEnd(why);
  }
  function hangUp(declined) {
    call(`/call/${id}/end${declined ? "?declined=true" : ""}`, null, "POST").catch(() => {});
    close();
  }
  useEffect(() => {
    const p = phone.current;
    p.over = false;
    const leave = () => p.mic && !p.over && navigator.sendBeacon(`/api/call/${id}/end`);
    addEventListener("pagehide", leave);
    return () => { removeEventListener("pagehide", leave); p.over = true; p.mic?.getTracks().forEach((t) => t.stop()); };
  }, [id]);

  async function speak({ audio, texts, lang }) {
    const p = phone.current;
    setState("speaking");
    if (audio) {
      const bytes = Uint8Array.from(atob(audio), (c) => c.charCodeAt(0));
      const source = p.sound.createBufferSource();
      source.buffer = await p.sound.decodeAudioData(bytes.buffer);
      source.connect(p.sound.destination);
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

  const text = { ringing: "Incoming call", connecting: "Connecting…", speaking: "Speaking…", listening: "Listening. Please speak now", thinking: "One moment…" }[state];
  return (
    <section className="call" role="dialog" aria-label="Voice call">
      <div><h2>Dellivery</h2><p>About your {brand} order</p><p className="state" role="status">{text}</p></div>
      <div className="said">{lines.you && <p className="you">You: {lines.you}</p>}{lines.them && <p>{lines.them}</p>}{state === "listening" && <div className="level"><i style={{ width: `${level * 100}%` }} /></div>}</div>
      <div className="keys">
        {state === "ringing"
          ? <><button className="no" onClick={() => hangUp(true)}>Decline</button><button className="yes" onClick={answer}>Answer</button></>
          : <>{state === "listening" && <button onClick={() => { phone.current.done = true; }}>I have finished</button>}<button className="no" onClick={() => hangUp()}>Hang up</button></>}
      </div>
    </section>
  );
}
