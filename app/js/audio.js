/** Tiny Web Audio cheers — no external files required. */

let ctx;

function getCtx() {
  if (!ctx) {
    ctx = new (window.AudioContext || window.webkitAudioContext)();
  }
  return ctx;
}

function tone(freq, start, dur, type = "sine", gain = 0.08) {
  const c = getCtx();
  const o = c.createOscillator();
  const g = c.createGain();
  o.type = type;
  o.frequency.value = freq;
  g.gain.setValueAtTime(0.0001, start);
  g.gain.exponentialRampToValueAtTime(gain, start + 0.02);
  g.gain.exponentialRampToValueAtTime(0.0001, start + dur);
  o.connect(g);
  g.connect(c.destination);
  o.start(start);
  o.stop(start + dur + 0.02);
}

export function playCelebration() {
  try {
    const c = getCtx();
    const t = c.currentTime;
    [523.25, 659.25, 783.99, 1046.5].forEach((f, i) => {
      tone(f, t + i * 0.12, 0.28, "triangle", 0.09);
    });
  } catch {
    /* audio optional */
  }
}

export function playFillPop() {
  try {
    const c = getCtx();
    tone(660, c.currentTime, 0.08, "square", 0.04);
  } catch {
    /* audio optional */
  }
}
