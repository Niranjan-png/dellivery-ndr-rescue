import { chromium } from "playwright-core";
const U = "http://127.0.0.1:8787", out = process.argv[2];
const b = await chromium.launch({ channel: "msedge" });
const ctx = await b.newContext({ viewport: { width: 1440, height: 860 } });
ctx.setDefaultTimeout(25000);
const p = await ctx.newPage(); const errs = [];
p.on("pageerror", (e) => errs.push(e.message)); p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
const step = async (n, f) => { const t = Date.now(); try { await f(); console.log("ok  ", n, Date.now() - t, "ms"); } catch (e) { console.log("FAIL", n, e.message.slice(0, 300)); await p.screenshot({ path: `${out}/fail-${n}.png` }); } };
await p.goto(U); await p.screenshot({ path: out + "/login.png" });
await step("login", async () => { await p.fill("[autocomplete=username]", "ops"); await p.fill("[type=password]", "rescue-demo-2026"); await p.click("text=Sign in"); await p.waitForSelector(".row"); });
const chats = [["COD_NOT_READY", "ta", ["பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?", "ஆம், சரி"]], ["CUSTOMER_REFUSED", "hi", ["मैंने यह ऑर्डर नहीं किया। रद्द कीजिए।", "हाँ"]], ["CUSTOMER_NOT_REACHABLE", "hinglish", ["kal subah aa jao", "haan"]]];
for (const [reason, lang, turns] of chats) await step("chat-" + lang, async () => {
  await p.click("text=Create test shipment"); await p.selectOption("dialog select >> nth=0", reason); await p.selectOption("dialog select >> nth=1", lang); await p.click("dialog .primary"); await p.waitForSelector("dialog", { state: "detached" });
  const [c] = await Promise.all([ctx.waitForEvent("page"), p.click(".talk a >> text=Open customer chat")]);
  c.on("pageerror", (e) => errs.push(e.message));
  await c.setViewportSize({ width: 390, height: 780 });
  for (const t of turns) { await c.fill(".compose input", t); await c.click(".compose button"); await c.waitForSelector(".typing"); await c.waitForSelector(".typing", { state: "detached" }); }
  await c.screenshot({ path: `${out}/chat-${lang}.png` }); await c.close();
  await p.waitForSelector("text=TMS updated"); });
await step("tms-record", async () => { await p.click("text=Check the TMS record"); await p.waitForSelector(".record ul"); });
await p.screenshot({ path: out + "/console.png" });
await step("takeover", async () => { await p.click(".row:has-text('Kavya') >> nth=0"); await p.fill(".talk .compose input", "Hi, this is Fatima from the desk."); await p.click(".talk .compose button"); await p.waitForSelector(".from-ops"); await p.waitForSelector("text=Give back to agent"); });
await step("ops-books", async () => { await p.click("text=Book delivery"); await p.waitForSelector(".why li.good"); });
await step("filter", async () => { await p.click(".strip .rescued"); await p.waitForFunction(() => document.querySelector(".pages span")?.textContent.startsWith("3 ")); });
await step("lost-demo", async () => { await p.click("text=Lost response demo"); await p.click("text=Run demo"); await p.waitForSelector("text=The TMS shows 1 booking."); await p.screenshot({ path: out + "/lost.png" }); await p.click("dialog >> text=Close"); });
await p.setViewportSize({ width: 390, height: 800 }); await p.screenshot({ path: out + "/mobile.png" });
console.log("browser errors:", errs); await b.close();
