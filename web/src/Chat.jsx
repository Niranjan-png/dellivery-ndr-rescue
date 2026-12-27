import React, { useEffect, useRef, useState } from "react";
import { call, time, useLive } from "./api.js";
import Call from "./Call.jsx";

export function Bubbles({ messages, mine }) {
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [messages.length]);
  return (
    <div className="bubbles" role="log">
      {messages.map((m) => (
        <div key={m.id} className={`bubble ${mine(m) ? "mine" : ""} from-${m.sender}`}>
          {m.sender === "ops" && <b>Dellivery team</b>}
          <Linked text={m.text} />
          <time>{time(m.at)}</time>
        </div>
      ))}
      <div ref={end} />
    </div>
  );
}

const Linked = ({ text }) => (
  <span>{text.split(/(https:\/\/\S+)/).map((part, i) => (i % 2 ? <a key={i} href={part} target="_blank" rel="noreferrer">{part}</a> : part))}</span>
);

export default function Chat({ id }) {
  const { data, setData, error, load } = useLive(`/chat/${id}`, 4, true); // also in a background tab, so that a call can ring there
  const [text, setText] = useState("");
  const [sending, setSending] = useState(null);
  const [problem, setProblem] = useState("");
  const [onCall, setOnCall] = useState(false);

  async function send(e) {
    e.preventDefault();
    const t = text.trim();
    if (!t || sending) return;
    setSending(t);
    setText("");
    setProblem("");
    try {
      setData(await call(`/chat/${id}/messages`, { text: t }));
    } catch (err) {
      setText(t);
      setProblem(err.message);
    }
    setSending(null);
  }
  if (!data) return <main className="phone"><p className="empty">{error ? (error.status === 404 ? "This chat link is not valid. Open the link from your message again." : error.message) : "Opening chat…"}</p></main>;
  const messages = sending ? [...data.messages, { id: "new", sender: "customer", text: sending, at: new Date().toISOString() }] : data.messages;
  return (
    <main className="phone">
      <header><h1>Dellivery</h1><p>{data.brand} order {data.awb}</p></header>
      {(onCall || data.call === "ringing") && <Call id={id} brand={data.brand} onStart={() => setOnCall(true)} onEnd={(why) => { setOnCall(false); setProblem(why || ""); setData((d) => ({ ...d, call: null })); load(); }} />}
      <Bubbles messages={messages} mine={(m) => m.sender === "customer"} />
      {sending && <p className="typing">Dellivery is typing…</p>}
      {problem && <p className="error" role="alert">{problem}</p>}
      <form className="compose" onSubmit={send}>
        <input aria-label="Message" placeholder="Type a message" value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} />
        <button className="primary" disabled={!text.trim() || !!sending}>Send</button>
      </form>
    </main>
  );
}
