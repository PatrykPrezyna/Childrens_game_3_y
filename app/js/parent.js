import {
  changePin,
  exitKiosk,
  extendTime,
  parentLogin,
  parentLogout,
  parentStatus,
  resetDemo,
  saveLimits,
} from "./api.js";

export function createParentControls({ onOpenChange, demo = false } = {}) {
  const gate = document.getElementById("parent-gate");
  const panel = document.getElementById("parent-panel");
  const pinInput = document.getElementById("pin-input");
  const pinDots = document.getElementById("pin-dots");
  const pinPad = document.getElementById("pin-pad");
  const pinError = document.getElementById("pin-error");
  const pinCancel = document.getElementById("pin-cancel");
  const statusEl = document.getElementById("parent-status");
  const remainingEl = document.getElementById("parent-remaining");
  const dailyInput = document.getElementById("daily-minutes");
  const weeklyInput = document.getElementById("weekly-hours");

  let token = null;
  let pinBuffer = "";
  let combo = { ctrl: false, shift: false, alt: false };

  function renderDots() {
    pinDots.innerHTML = "";
    const count = Math.max(4, pinBuffer.length || 4);
    for (let i = 0; i < count; i += 1) {
      const d = document.createElement("span");
      if (i < pinBuffer.length) d.classList.add("filled");
      pinDots.appendChild(d);
    }
  }

  function setGate(open) {
    gate.classList.toggle("hidden", !open);
    gate.setAttribute("aria-hidden", open ? "false" : "true");
    if (open) {
      pinBuffer = "";
      pinError.classList.add("hidden");
      renderDots();
      pinInput.focus();
    }
    onOpenChange?.(open || !panel.classList.contains("hidden"));
  }

  function setPanel(open) {
    panel.classList.toggle("hidden", !open);
    panel.setAttribute("aria-hidden", open ? "false" : "true");
    onOpenChange?.(open || !gate.classList.contains("hidden"));
  }

  async function refreshPanel() {
    if (!token) return;
    const { ok, data } = await parentStatus(token);
    if (!ok) return;
    const rem = data.usage?.remaining_seconds ?? 0;
    remainingEl.textContent = `${Math.ceil(rem / 60)} min`;
    dailyInput.value = String(Math.round((data.limits.daily_seconds || 0) / 60));
    weeklyInput.value = String(((data.limits.weekly_seconds || 0) / 3600).toFixed(2));
  }

  async function submitPin() {
    if (pinBuffer.length < 4) return;
    const { ok, data } = await parentLogin(pinBuffer);
    if (!ok) {
      pinError.classList.remove("hidden");
      pinBuffer = "";
      renderDots();
      return;
    }
    token = data.token;
    setGate(false);
    setPanel(true);
    statusEl.textContent = "";
    await refreshPanel();
  }

  function buildPad() {
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "OK"];
    pinPad.innerHTML = "";
    keys.forEach((key) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = key;
      btn.addEventListener("click", () => {
        if (key === "⌫") {
          pinBuffer = pinBuffer.slice(0, -1);
        } else if (key === "OK") {
          submitPin();
          return;
        } else if (pinBuffer.length < 8) {
          pinBuffer += key;
        }
        pinError.classList.add("hidden");
        renderDots();
        if (pinBuffer.length >= 4 && pinBuffer.length <= 8 && key !== "⌫") {
          /* wait for OK or auto-submit at 4 if parent presses OK */
        }
      });
      pinPad.appendChild(btn);
    });
  }

  buildPad();
  renderDots();

  pinCancel.addEventListener("click", () => setGate(false));

  document.getElementById("parent-close").addEventListener("click", async () => {
    if (token) await parentLogout(token);
    token = null;
    setPanel(false);
  });

  document.getElementById("save-limits").addEventListener("click", async () => {
    const daily = Math.round(Number(dailyInput.value) * 60);
    const weekly = Math.round(Number(weeklyInput.value) * 3600);
    const { ok } = await saveLimits(token, daily, weekly);
    statusEl.textContent = ok ? "Limits saved" : "Could not save limits";
    await refreshPanel();
  });

  document.getElementById("extend-5").addEventListener("click", async () => {
    const { ok } = await extendTime(token, 5 * 60);
    statusEl.textContent = ok ? "Added 5 minutes" : "Extend failed";
    await refreshPanel();
  });

  document.getElementById("extend-15").addEventListener("click", async () => {
    const { ok } = await extendTime(token, 15 * 60);
    statusEl.textContent = ok ? "Added 15 minutes" : "Extend failed";
    await refreshPanel();
  });

  document.getElementById("change-pin").addEventListener("click", async () => {
    const next = document.getElementById("new-pin").value.trim();
    const { ok, data } = await changePin(token, next);
    statusEl.textContent = ok ? "PIN changed" : data.error || "PIN change failed";
    if (ok) document.getElementById("new-pin").value = "";
  });

  const demoResetBtn = document.getElementById("demo-reset");
  if (demo) {
    demoResetBtn.classList.remove("hidden");
    demoResetBtn.addEventListener("click", async () => {
      const { ok } = await resetDemo();
      statusEl.textContent = ok ? "Demo time reset" : "Reset failed";
      if (ok) window.location.reload();
    });
  }

  document.getElementById("exit-kiosk").addEventListener("click", async () => {
    const { ok, data } = await exitKiosk(token);
    if (demo) {
      statusEl.textContent = ok ? "Demo mode — exit does nothing" : "Exit failed";
      return;
    }
    statusEl.textContent = ok
      ? data.message === "demo_noop"
        ? "Demo mode — exit does nothing"
        : "Exit requested — returning to login…"
      : "Exit failed (is the session wrapper installed?)";
  });

  if (demo) {
    const hotspot = document.getElementById("demo-hotspot");
    hotspot.classList.remove("hidden");
    let holdTimer = 0;
    const clearHold = () => {
      if (holdTimer) {
        window.clearTimeout(holdTimer);
        holdTimer = 0;
      }
    };
    const startHold = (ev) => {
      ev.preventDefault();
      clearHold();
      holdTimer = window.setTimeout(() => {
        holdTimer = 0;
        if (panel.classList.contains("hidden") && gate.classList.contains("hidden")) {
          setGate(true);
        }
      }, 3000);
    };
    hotspot.addEventListener("pointerdown", startHold);
    hotspot.addEventListener("pointerup", clearHold);
    hotspot.addEventListener("pointerleave", clearHold);
    hotspot.addEventListener("pointercancel", clearHold);
  }

  window.addEventListener("keydown", (e) => {
    if (e.key === "Control") combo.ctrl = true;
    if (e.key === "Shift") combo.shift = true;
    if (e.key === "Alt") combo.alt = true;
    // Secret combo: Ctrl+Shift+Alt+P
    if (combo.ctrl && combo.shift && combo.alt && (e.key === "p" || e.key === "P")) {
      e.preventDefault();
      if (panel.classList.contains("hidden") && gate.classList.contains("hidden")) {
        setGate(true);
      }
    }
  });

  window.addEventListener("keyup", (e) => {
    if (e.key === "Control") combo.ctrl = false;
    if (e.key === "Shift") combo.shift = false;
    if (e.key === "Alt") combo.alt = false;
  });

  return {
    isOpen: () => !gate.classList.contains("hidden") || !panel.classList.contains("hidden"),
  };
}
