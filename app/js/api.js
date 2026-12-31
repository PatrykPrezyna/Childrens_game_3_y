/** Thin wrapper around the local kiosk daemon API. */

async function request(path, options = {}) {
  const res = await fetch(path, {
    cache: "no-store",
    credentials: "same-origin",
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  let data = {};
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  return { ok: res.ok, status: res.status, data };
}

export function getMode() {
  return request("/api/mode");
}

export function getTime() {
  return request("/api/time");
}

export function resetDemo() {
  return request("/api/demo/reset", { method: "POST", body: "{}" });
}

export function startSession() {
  return request("/api/session/start", { method: "POST", body: "{}" });
}

export function parentLogin(pin) {
  return request("/api/parent/login", {
    method: "POST",
    body: JSON.stringify({ pin }),
  });
}

export function parentLogout(token) {
  return request("/api/parent/logout", {
    method: "POST",
    body: "{}",
    headers: { Authorization: `Bearer ${token}` },
  });
}

export function parentStatus(token) {
  return request("/api/parent/status", {
    headers: { Authorization: `Bearer ${token}` },
  });
}

export function changePin(token, newPin) {
  return request("/api/parent/change-pin", {
    method: "POST",
    body: JSON.stringify({ new_pin: newPin }),
    headers: { Authorization: `Bearer ${token}` },
  });
}

export function saveLimits(token, dailySeconds, weeklySeconds) {
  return request("/api/parent/limits", {
    method: "POST",
    body: JSON.stringify({
      daily_seconds: dailySeconds,
      weekly_seconds: weeklySeconds,
    }),
    headers: { Authorization: `Bearer ${token}` },
  });
}

export function extendTime(token, seconds) {
  return request("/api/parent/extend", {
    method: "POST",
    body: JSON.stringify({ seconds }),
    headers: { Authorization: `Bearer ${token}` },
  });
}

export function exitKiosk(token) {
  return request("/api/parent/exit-kiosk", {
    method: "POST",
    body: "{}",
    headers: { Authorization: `Bearer ${token}` },
  });
}
