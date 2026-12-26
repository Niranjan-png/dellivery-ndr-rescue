// Plain words for the codes used by the TMS and the agent.
export const REASON = {
  CUSTOMER_NOT_REACHABLE: "Not reachable", ADDRESS_ISSUE: "Address problem", FUTURE_DELIVERY_REQUESTED: "Asked for later",
  CUSTOMER_REFUSED: "Refused", COD_NOT_READY: "No cash",
};
export const LANG = { en: "English", hinglish: "Hinglish", hi: "Hindi", ta: "Tamil" };
export const STATUS = { waiting: "Waiting for reply", active: "Chatting", resolved: "Resolved", closed: "Closed politely", opted_out: "Opted out", ops: "Needs the team" };
export const OUTCOME = { reattempt: "Delivery booked", address_update: "Address fixed", prepaid: "Paying online", rto: "Returning to seller", opt_out: "Opted out", close_politely: "Closed politely" };
const ACTION = { reattempt: "delivery slot", address: "address", "payment-mode": "online payment", rto: "return", "opt-out": "opt-out" };
const INTENT = { opt_out: "Wants no more messages", abuse: "Angry, no request", human: "Wants a person", affirm: "Said yes", deny: "Said no", off_topic: "Off topic", unclear: "Not clear", wants_it: "Wants the parcel" };

// Turns one stored event into [title, explanation, tone].
export function explain({ kind, detail: d }) {
  switch (kind) {
    case "ndr_received": return ["Delivery failed", `${REASON[d.reason] || d.reason}${d.attempt ? `, attempt ${d.attempt}` : ""}`, "bad"];
    case "not_contacted": return ["Customer not contacted", d.why];
    case "understood": {
      const facts = [d.day && `day ${d.day}`, d.slot, d.prepaid && "pay online", d.refuse && "does not want it", d.discount && "asked for a discount", d.address_fields?.length && `address: ${d.address_fields.join(", ")}`].filter(Boolean);
      return [INTENT[d.intent] || "Made a request", `${facts.join(", ") || "No details"} (${d.by === "llm" ? "understood by Sarvam AI" : "matched by rules"})`];
    }
    case "customer_confirmed": return ["Customer confirmed", d.actions.map((a) => ACTION[a] || (a === "prepaid" ? "online payment" : a)).join(", ")];
    case "tms_updated": return ["TMS updated", `${ACTION[d.action]}${d.date ? ` ${d.date}, ${d.slot}` : ""} (${d.how})`, "good"];
    case "tms_rejected": return ["TMS refused", `${ACTION[d.action]}: ${d.code}`, "bad"];
    case "tms_unknown": return ["TMS did not answer", `${ACTION[d.action]}, will retry with the same key`, "warn"];
    case "handed_to_ops": return ["Passed to the team", d.why, "warn"];
    case "reminder_sent": return ["Reminder sent", "The only one we send"];
    case "opted_out": return ["Opted out", "No more messages to this customer", "bad"];
    case "llm_used": return ["Asked Sarvam AI", `₹${d.rupees.toFixed(3)}, personal details hidden`];
    case "llm_failed": return ["Sarvam AI unavailable", "Continued with rules", "warn"];
    case "call_started": return ["Calling the customer", `by ${d.by}`];
    case "call_answered": return ["Customer answered the call", ""];
    case "call_ended": return ["Call ended", d.why];
    case "voice_used": return [d.step === "speak" ? "Spoke to the customer" : "Listened to the customer", `₹${d.rupees.toFixed(3)}, Sarvam speech`];
    case "voice_failed": return ["Sarvam speech unavailable", d.error, "warn"];
    case "ops_takeover": return ["Team took over", `by ${d.by}`, "warn"];
    case "ops_release": return ["Given back to the agent", `by ${d.by}`];
    case "ops_resolve": return ["Marked resolved", `by ${d.by}`, "good"];
    case "ops_action": return ["Team decision", `${ACTION[d.action]} by ${d.by}`];
    default: return [kind, ""];
  }
}
