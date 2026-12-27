// Every call sound is made in the browser, so there are no audio files to load or license.

function note(ctx, out, freq, at, length, volume, type = "sine") {
  const o = ctx.createOscillator(), g = ctx.createGain();
  o.type = type;
  o.frequency.value = freq;
  g.gain.setValueAtTime(0, at);
  g.gain.linearRampToValueAtTime(volume, at + 0.01);
  g.gain.exponentialRampToValueAtTime(0.0001, at + length);
  o.connect(g).connect(out);
  o.start(at);
  o.stop(at + length);
}

const TUNE = [[659, 0], [784, 0.16], [988, 0.32], [784, 0.56], [988, 0.72], [1319, 0.88]]; // [pitch, seconds]
const EVERY = 2800; // milliseconds from one ring to the next

// Rings until the returned function is called. Browsers block sound until the person has touched the page,
// so onBlocked(true) asks for a tap, and the first tap or key starts the sound.
export function ring(onBlocked) {
  const ctx = new AudioContext(), out = ctx.createGain();
  out.connect(ctx.destination);
  const play = () => {
    navigator.vibrate?.([400, 200, 400]);
    if (ctx.state !== "running") return;
    for (const [freq, at] of TUNE) {
      note(ctx, out, freq, ctx.currentTime + at, 0.7, 0.22);
      note(ctx, out, freq * 4, ctx.currentTime + at, 0.15, 0.05); // the short high tap of a marimba
    }
  };
  const unlock = () => ctx.resume().catch(() => {});
  ctx.onstatechange = () => { if (ctx.state === "running") { onBlocked(false); play(); } };
  const check = setTimeout(() => onBlocked(ctx.state === "suspended"), 300);
  const timer = setInterval(play, EVERY);
  addEventListener("pointerdown", unlock);
  addEventListener("keydown", unlock);
  unlock();
  return () => {
    clearTimeout(check);
    clearInterval(timer);
    removeEventListener("pointerdown", unlock);
    removeEventListener("keydown", unlock);
    ctx.onstatechange = null;
    navigator.vibrate?.(0);
    ctx.close();
  };
}

// The three short beeps a phone makes when a call ends.
export function endTone(ctx) {
  for (const i of [0, 1, 2]) note(ctx, ctx.destination, 480, ctx.currentTime + i * 0.3, 0.2, 0.12);
}
