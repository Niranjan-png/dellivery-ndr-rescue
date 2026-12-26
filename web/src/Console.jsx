import React, { useEffect, useState } from "react";
import { call, dayTime, useLive } from "./api.js";
import { Bubbles } from "./Chat.jsx";
import { explain, LANG, OUTCOME, REASON, STATUS } from "./words.js";

const NONE = { group: "", status: "", reason: "", lang: "", mode: "", q: "", page: 1 };

export default function Console({ onSignOut }) {
  const [filters, setFilters] = useState(NONE);
  const [selected, setSelected] = useState(null);
  const [dialog, setDialog] = useState(null);
  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString();
  const list = useLive(`/ops/conversations?${query}`, 15);
  const metrics = useLive(`/ops/metrics${filters.mode ? `?mode=${filters.mode}` : ""}`, 30);
  const change = (part) => setFilters({ ...filters, page: 1, ...part });
  const refresh = () => { list.load(); metrics.load(); };
  const expired = [list, metrics].some((x) => x.error?.status === 401);
  useEffect(() => { if (expired) onSignOut(); }, [expired]);

  return (
    <div className={`console ${selected ? "has-selection" : ""}`}>
      <header className="top">
        <h1>NDR rescue desk</h1>
        <div>
          <button onClick={() => setDialog("test")}>Create test shipment</button>
          <button onClick={() => setDialog("lost")}>Lost response demo</button>
          <button className="quiet" onClick={onSignOut}>Sign out</button>
        </div>
      </header>
      <Outcomes m={metrics.data} error={metrics.error} active={filters.group} onPick={(group) => change({ group: filters.group === group ? "" : group, status: "" })} />
      <div className="work">
        <section className="list" aria-label="Conversations">
          <Filters filters={filters} change={change} />
          <List {...list} filters={filters} change={change} selected={selected} onSelect={setSelected} />
        </section>
        {selected ? <Detail key={selected} id={selected} onChange={refresh} onClose={() => setSelected(null)} />
          : <section className="nothing"><p>Choose a conversation to read it, see why the agent acted, or take over.</p></section>}
      </div>
      {dialog === "test" && <TestShipment onClose={() => setDialog(null)} onMade={(id) => { setDialog(null); setSelected(id); refresh(); }} />}
      {dialog === "lost" && <LostResponse onClose={() => setDialog(null)} onOpen={(id) => { setDialog(null); setSelected(id); refresh(); }} />}
    </div>
  );
}

// One strip shows where every contacted customer ended up. Each part also filters the list.
function Outcomes({ m, error, active, onPick }) {
  if (!m) return <section className="outcomes"><p>{error ? error.message : "Loading results…"}</p></section>;
  const parts = [["rescued", "Rescued"], ["returned", "Returning"], ["team", "Needs the team"], ["open", "No outcome yet"], ["stopped", "Opted out"]];
  const minutes = m.median_minutes;
  return (
    <section className="outcomes" aria-label="Results">
      <div className="headline">
        <p><strong>{m.rescued_pct ?? 0}%</strong> of {m.contacted} contacted customers rescued</p>
        <dl>
          <div><dt>Replied</dt><dd>{m.replied}</dd></div>
          <div><dt>Resolved</dt><dd>{m.resolved}</dd></div>
          <div><dt>Median time to resolve</dt><dd>{minutes == null ? "none yet" : minutes < 90 ? `${minutes} min` : `${(minutes / 60).toFixed(1)} h`}</dd></div>
          <div><dt>AI cost per rescue</dt><dd>{m.rupees_per_rescue == null ? "none yet" : `₹${m.rupees_per_rescue.toFixed(3)}`}</dd></div>
        </dl>
      </div>
      <div className="strip">
        {parts.map(([key, label, n = m.groups[key]]) => (
          <button key={key} className={`part ${key}`} style={{ flexGrow: n }} aria-pressed={active === key} disabled={!n} onClick={() => onPick(key)}>
            <b>{n}</b> {label}
          </button>
        ))}
      </div>
    </section>
  );
}

function Filters({ filters, change }) {
  const [q, setQ] = useState(filters.q);
  useEffect(() => { const t = setTimeout(() => q !== filters.q && change({ q }), 350); return () => clearTimeout(t); }, [q]);
  const pick = (name, label, options) => (
    <select aria-label={label} value={filters[name]} onChange={(e) => change({ [name]: e.target.value })}>
      <option value="">{label}</option>
      {Object.entries(options).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
    </select>
  );
  return (
    <div className="filters">
      <input type="search" placeholder="Search name, AWB or brand" aria-label="Search" value={q} onChange={(e) => setQ(e.target.value)} />
      {pick("status", "Any status", STATUS)}{pick("reason", "Any reason", REASON)}{pick("lang", "Any language", LANG)}
      {pick("mode", "Live and test", { live: "Live only", test: "Test only", eval: "Automated tests" })}
    </div>
  );
}

function List({ data, error, filters, change, selected, onSelect }) {
  if (!data) return <p className="empty">{error ? error.message : "Loading conversations…"}</p>;
  if (!data.rows.length) {
    const filtered = Object.entries(filters).some(([k, v]) => k !== "page" && v);
    return <p className="empty">{filtered ? "No conversations match these filters." : "No conversations yet. Create a test shipment to try the agent."}</p>;
  }
  return (
    <>
      <ul>
        {data.rows.map((r) => (
          <li key={r.id}>
            <button className={`row ${r.id === selected ? "open" : ""}`} aria-current={r.id === selected} onClick={() => onSelect(r.id)}>
              <span className="who"><b>{r.name || r.awb}</b><time>{dayTime(r.active_at)}</time></span>
              <span className="said">{(r.last_message || "Not contacted").replace(/^(agent|ops|customer): /, (_, s) => ({ agent: "Agent: ", ops: "Team: ", customer: "" })[s])}</span>
              <span className="facts"><Tag c={r} /> {REASON[r.reason] || r.reason}, {LANG[r.lang]}</span>
            </button>
          </li>
        ))}
      </ul>
      <nav className="pages" aria-label="Pages">
        <button disabled={data.page <= 1} onClick={() => change({ page: data.page - 1 })}>Newer</button>
        <span>{data.total} conversations, page {data.page} of {data.pages}</span>
        <button disabled={data.page >= data.pages} onClick={() => change({ page: data.page + 1 })}>Older</button>
      </nav>
    </>
  );
}

const Tag = ({ c }) => {
  const done = c.status === "resolved" && c.outcome;
  return <span className={`tag ${done ? (c.outcome === "rto" ? "returned" : "rescued") : c.status}`}>{done ? OUTCOME[c.outcome] : STATUS[c.status]}</span>;
};

function Detail({ id, onChange, onClose }) {
  const { data: c, setData, error } = useLive(`/ops/conversations/${id}`, 6);
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  async function act(path, body) {
    setBusy(true);
    setProblem("");
    try {
      setData(await call(`/ops/conversations/${id}/${path}`, body, "POST"));
      onChange();
      return true;
    } catch (e) {
      setProblem(e.message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  if (!c) return <section className="nothing"><p>{error ? error.message : "Opening conversation…"}</p></section>;
  const stopped = c.status === "opted_out", ours = c.status === "ops";
  return (
    <>
      <section className="talk" aria-label="Conversation">
        <header>
          <button className="quiet back" onClick={onClose}>Back to list</button>
          <h2>{c.name || c.awb}</h2>
          <p>{c.brand} order {c.awb}. {REASON[c.reason]}. {LANG[c.lang]}. Phone {c.phone}.</p>
          <div className="actions">
            <Tag c={c} />
            {!stopped && !ours && <button className="primary" disabled={busy} onClick={() => act("takeover", null)}>Take over</button>}
            {ours && <button disabled={busy} onClick={() => act("release", null)}>Give back to agent</button>}
            {ours && <button disabled={busy} onClick={() => act("resolve", null)}>Mark resolved</button>}
            {c.mode !== "eval" && !stopped && !c.outcome && <button disabled={busy || !!c.call} onClick={() => act("call/start", null)}>{c.call === "ringing" ? "Ringing…" : c.call ? "On a call" : "Call customer"}</button>}
            {c.mode !== "eval" && <a href={`/chat/${c.id}`} target="_blank" rel="noreferrer">Open customer chat</a>}
          </div>
        </header>
        <Bubbles messages={c.messages} mine={(m) => m.sender !== "customer"} />
        {problem && <p className="error" role="alert">{problem}</p>}
        {stopped ? <p className="notice">This customer said STOP. We must not message them again.</p> : (
          <form className="compose" onSubmit={async (e) => { e.preventDefault(); if (await act("say/message", { text })) setText(""); }}>
            <input aria-label="Message to customer" value={text} onChange={(e) => setText(e.target.value)} maxLength={2000}
              placeholder={ours ? "Write to the customer" : "Writing here takes over from the agent"} />
            <button className="primary" disabled={busy || !text.trim()}>Send</button>
          </form>
        )}
      </section>
      <aside className="why" aria-label="Shipment timeline">
        {!stopped && c.outcome !== "rto" && <Decide act={act} busy={busy} />}
        <h3>What happened and why</h3>
        <ol>
          {c.events.map((e) => {
            const [title, note, tone] = explain(e);
            return <li key={e.id} className={tone || ""}><b>{title}</b><time>{dayTime(e.at)}</time><span>{note}</span></li>;
          })}
        </ol>
        <TmsRecord id={id} />
      </aside>
    </>
  );
}

function days() {
  const ist = (n) => new Date(Date.now() + n * 864e5).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  return [0, 1, 2, 3].map(ist).filter((d) => new Date(d + "T00:00Z").getUTCDay() !== 0)
    .map((d) => [d, new Date(d + "T00:00Z").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" })]);
}

function Decide({ act, busy }) {
  const [date, setDate] = useState(days()[1][0]);
  const [slot, setSlot] = useState("morning");
  const [sure, setSure] = useState(false);
  return (
    <form className="decide" onSubmit={(e) => { e.preventDefault(); act("act/tms", { action: "reattempt", date, slot }); }}>
      <h3>Decide for the customer</h3>
      <div>
        <select aria-label="Day" value={date} onChange={(e) => setDate(e.target.value)}>{days().map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        <select aria-label="Time" value={slot} onChange={(e) => setSlot(e.target.value)}>{["morning", "afternoon", "evening"].map((x) => <option key={x}>{x}</option>)}</select>
        <button disabled={busy}>Book delivery</button>
      </div>
      {sure
        ? <div><span>Return this order?</span><button type="button" className="danger" disabled={busy} onClick={() => { setSure(false); act("act/tms", { action: "rto" }); }}>Return to seller</button><button type="button" className="quiet" onClick={() => setSure(false)}>Keep it</button></div>
        : <button type="button" className="quiet" onClick={() => setSure(true)}>Return to seller</button>}
    </form>
  );
}

function TmsRecord({ id }) {
  const [state, setState] = useState({});
  async function load() {
    setState({ busy: true });
    try { setState({ s: await call(`/ops/conversations/${id}/shipment`) }); } catch (e) { setState({ error: e.message }); }
  }
  const { s } = state;
  return (
    <div className="record">
      <button onClick={load} disabled={state.busy}>{state.busy ? "Reading the TMS…" : "Check the TMS record"}</button>
      {state.error && <p className="error">{state.error}</p>}
      {s && (
        <>
          <p><b>{s.status}</b>{s.next_attempt && `, next attempt ${s.next_attempt.date} ${s.next_attempt.slot}`}. Payment {s.payment_mode}. {s.address.line1}{s.address.landmark && `, near ${s.address.landmark}`}, {s.address.pincode}.</p>
          <ul>{s.timeline.map((t, i) => <li key={i}>{t.at && dayTime(t.at)} {t.event} {t.detail}</li>)}</ul>
        </>
      )}
    </div>
  );
}

function Dialog({ title, onClose, children }) {
  const open = (el) => el && !el.open && el.showModal();
  return <dialog ref={open} onClose={onClose}><h2>{title}</h2>{children}</dialog>;
}

function TestShipment({ onClose, onMade }) {
  const [form, setForm] = useState({ reason_code: "CUSTOMER_NOT_REACHABLE", language: "hinglish", customer_name: "Asha Rao" });
  const [state, setState] = useState({});
  const set = (name) => (e) => setForm({ ...form, [name]: e.target.value });
  async function submit(e) {
    e.preventDefault();
    setState({ busy: true });
    try { onMade((await call("/ops/test-shipment", form)).id); } catch (err) { setState({ error: err.message }); }
  }
  return (
    <Dialog title="Create test shipment" onClose={onClose}>
      <form onSubmit={submit}>
        <p>Makes a failed delivery in the TMS sandbox and starts the chat. Then use Open customer chat to reply as the customer.</p>
        <label>Customer name<input required maxLength={60} value={form.customer_name} onChange={set("customer_name")} /></label>
        <label>Why delivery failed<select value={form.reason_code} onChange={set("reason_code")}>{Object.entries(REASON).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label>Language<select value={form.language} onChange={set("language")}>{Object.entries(LANG).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        {state.error && <p className="error" role="alert">{state.error}</p>}
        <div className="actions"><button className="primary" disabled={state.busy}>{state.busy ? "Creating…" : "Create test shipment"}</button><button type="button" className="quiet" onClick={onClose}>Cancel</button></div>
      </form>
    </Dialog>
  );
}

function LostResponse({ onClose, onOpen }) {
  const [state, setState] = useState({});
  async function run() {
    setState({ busy: true });
    try { setState({ r: await call("/ops/lost-response-demo", null, "POST") }); } catch (e) { setState({ error: e.message }); }
  }
  const { r } = state;
  return (
    <Dialog title="Lost response demo" onClose={onClose}>
      <p>Books a delivery on a new test shipment, but hides the TMS's first answer. The agent must try again without booking twice.</p>
      {r && (
        <>
          <ol className="attempts">{r.attempts.map((a, i) => <li key={i}>TMS answered {a.status}{a.hidden ? ", and we hid the answer from the agent" : ", and the agent saw it"}. Key ending {a.key.slice(-14)}.</li>)}</ol>
          <p className={r.bookings === 1 ? "good" : "error"}><b>The TMS shows {r.bookings} {r.bookings === 1 ? "booking" : "bookings"}.</b></p>
        </>
      )}
      {state.error && <p className="error" role="alert">{state.error}</p>}
      <div className="actions">
        <button className="primary" disabled={state.busy} onClick={run}>{state.busy ? "Running…" : r ? "Run again" : "Run demo"}</button>
        {r && <button onClick={() => onOpen(r.id)}>Open conversation</button>}
        <button className="quiet" onClick={onClose}>Close</button>
      </div>
    </Dialog>
  );
}
