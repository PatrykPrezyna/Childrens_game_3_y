import { getTime, startSession } from "./api.js";
import { playCelebration, playFillPop } from "./audio.js";
import { createParentControls } from "./parent.js";
import { COLORS, PICTURES } from "./pictures.js";

const frame = document.getElementById("picture-frame");
const palette = document.getElementById("palette");
const celebration = document.getElementById("celebration");
const sleepOverlay = document.getElementById("sleep-overlay");
const tomorrowOverlay = document.getElementById("tomorrow-overlay");

let selectedColor = COLORS[0];
let pictureIndex = 0;
let fillable = [];
let shuttingDown = false;

createParentControls({
  onOpenChange() {
    /* cursor stays available while parent UI is open */
  },
});

function show(el, on) {
  el.classList.toggle("hidden", !on);
  el.setAttribute("aria-hidden", on ? "false" : "true");
}

function buildPalette() {
  palette.innerHTML = "";
  COLORS.forEach((color, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "swatch" + (idx === 0 ? " selected" : "");
    btn.style.background = color;
    btn.setAttribute("aria-label", `Color ${color}`);
    btn.addEventListener("click", () => {
      selectedColor = color;
      palette.querySelectorAll(".swatch").forEach((s) => s.classList.remove("selected"));
      btn.classList.add("selected");
    });
    palette.appendChild(btn);
  });
}

function regionElements(svg) {
  return Array.from(svg.querySelectorAll(".region"));
}

function allFilled(regions) {
  return regions.every((r) => {
    const fill = r.getAttribute("fill") || "";
    return fill && fill.toLowerCase() !== "#ffffff" && fill.toLowerCase() !== "#fff";
  });
}

async function loadPicture(index) {
  const pic = PICTURES[index % PICTURES.length];
  const res = await fetch(pic.src, { cache: "no-store" });
  const text = await res.text();
  frame.innerHTML = text;
  const svg = frame.querySelector("svg");
  fillable = regionElements(svg);
  fillable.forEach((region) => {
    region.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      if (shuttingDown) return;
      region.setAttribute("fill", selectedColor);
      playFillPop();
      if (allFilled(fillable)) {
        celebrateAndNext();
      }
    });
  });
}

function celebrateAndNext() {
  show(celebration, true);
  playCelebration();
  window.setTimeout(() => {
    show(celebration, false);
    pictureIndex = (pictureIndex + 1) % PICTURES.length;
    loadPicture(pictureIndex);
  }, 1400);
}

async function pollTime() {
  if (shuttingDown) return;
  try {
    const { ok, data } = await getTime();
    if (!ok) return;
    if (data.exhausted) {
      shuttingDown = true;
      show(tomorrowOverlay, true);
      return;
    }
    if (data.warn) {
      show(sleepOverlay, true);
    } else {
      show(sleepOverlay, false);
    }
  } catch {
    /* daemon may be restarting */
  }
}

function hardenUi() {
  // Block common escape / refresh / open-dev shortcuts in the kiosk browser.
  window.addEventListener(
    "keydown",
    (e) => {
      const blocked =
        e.key === "F11" ||
        e.key === "F5" ||
        e.key === "Escape" ||
        (e.altKey && (e.key === "Tab" || e.key === "F4")) ||
        (e.ctrlKey && ["r", "R", "w", "W", "n", "N", "t", "T", "u", "U"].includes(e.key));
      // Allow Ctrl+Shift+Alt+P for parent gate (handled elsewhere).
      const parentCombo = e.ctrlKey && e.shiftKey && e.altKey && (e.key === "p" || e.key === "P");
      if (blocked && !parentCombo) {
        e.preventDefault();
        e.stopPropagation();
      }
    },
    true,
  );

  window.addEventListener("contextmenu", (e) => e.preventDefault());
}

async function boot() {
  hardenUi();
  buildPalette();
  await startSession();
  const { data } = await getTime();
  if (data?.exhausted) {
    shuttingDown = true;
    show(tomorrowOverlay, true);
    return;
  }
  await loadPicture(0);
  window.setInterval(pollTime, 2000);
}

boot();
