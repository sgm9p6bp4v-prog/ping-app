import { api } from "./api.js";
import { Store } from "./store.js";
import { t } from "./i18n.js";

const INTERVAL_KEY = "pingme.interval.v4";
const PACKETS_KEY = "pingme.packets.v4";
const PACKET_INFINITY = "∞";
const PACKET_MAX = 1000;

export function getPingDefaults() {
  return {
    interval: clampNumber(getStoredValue(INTERVAL_KEY), 1, 0.2, 60),
    packets: parsePacketLimit(getStoredValue(PACKETS_KEY)),
  };
}

function getStoredValue(key) {
  try {
    return globalThis.localStorage?.getItem(key) ?? null;
  } catch (_) {
    return null;
  }
}

function setStoredValue(key, value) {
  try {
    globalThis.localStorage?.setItem(key, value);
  } catch (_) {
    // Storage may be unavailable (e.g. private browsing or quota exceeded).
  }
}

export function getPacketLimit() {
  const input = globalThis.document?.getElementById("hero-packets");
  return parsePacketLimit(input?.value ?? getStoredValue(PACKETS_KEY));
}

export function initPingSettings() {
  const intervalInput = document.getElementById("hero-interval");
  const packetsInput = document.getElementById("hero-packets");
  const applyButton = document.getElementById("hero-interval-apply");
  const resultOutput = document.getElementById("hero-interval-result");
  if (!intervalInput || !packetsInput) return;

  // Restore persisted settings; fall back to the defaults only when the
  // keys are absent so user choices survive a reload.
  const storedInterval = getStoredValue(INTERVAL_KEY);
  const storedPackets = getStoredValue(PACKETS_KEY);
  intervalInput.value = storedInterval !== null ? clampNumber(storedInterval, 1, 0.2, 60) : 1;
  packetsInput.value = storedPackets !== null ? formatPacketLimit(storedPackets) : 10;
  fitHeroInput(intervalInput);
  fitHeroInput(packetsInput);

  intervalInput.addEventListener("input", () => {
    setStoredValue(INTERVAL_KEY, intervalInput.value);
    fitHeroInput(intervalInput);
  });
  intervalInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      intervalInput.blur();
    }
  });
  packetsInput.addEventListener("input", () => {
    if (packetsInput.value.trim() === "") {
      packetsInput.value = PACKET_INFINITY;
      packetsInput.select();
    }
    setStoredValue(PACKETS_KEY, packetsInput.value);
    fitHeroInput(packetsInput);
  });
  packetsInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      packetsInput.blur();
    }
  });
  intervalInput.addEventListener("blur", () => {
    intervalInput.value = clampNumber(intervalInput.value, 1, 0.2, 60);
    setStoredValue(INTERVAL_KEY, intervalInput.value);
    fitHeroInput(intervalInput);
  });
  packetsInput.addEventListener("blur", () => {
    packetsInput.value = formatPacketLimit(packetsInput.value);
    setStoredValue(PACKETS_KEY, packetsInput.value);
    fitHeroInput(packetsInput);
  });

  applyButton?.addEventListener("click", () => applyIntervalToHosts(intervalInput, applyButton, resultOutput));
}

async function applyIntervalToHosts(input, button, output) {
  if (button.disabled) return;
  const interval = clampNumber(input.value, 1, 0.2, 60);
  input.value = interval;
  setStoredValue(INTERVAL_KEY, interval);
  fitHeroInput(input);
  const hosts = [...Store.hosts.values()].filter((host) => host.interval_s !== interval);
  if (hosts.length === 0) {
    output.textContent = t("ping.interval_unchanged");
    return;
  }
  button.disabled = true;
  input.disabled = true;
  try {
    const results = await Promise.allSettled(hosts.map(async host => {
      const saved = await api.updateHost(host.id, {interval_s: interval});
      if (Store.hosts.has(host.id)) Store.upsertHost(saved);
    }));
    const names = status => hosts.filter((_, index) => results[index].status === status)
      .map(host => host.name).join(", ");
    const saved = names("fulfilled");
    const failed = names("rejected");
    output.textContent = [
      saved && t("ping.interval_saved").replace("{hosts}", saved),
      failed && t("ping.interval_failed").replace("{hosts}", failed),
    ].filter(Boolean).join(" · ");
  } finally {
    button.disabled = false;
    input.disabled = false;
  }
}

function fitHeroInput(input) {
  const value = String(input.value || input.placeholder || "1");
  const width = value === PACKET_INFINITY ? 2.2 : Math.max(1, value.length);
  input.style.setProperty("--input-ch", String(width));
}

function parsePacketLimit(value) {
  const formatted = formatPacketLimit(value);
  return formatted === PACKET_INFINITY ? null : Number(formatted);
}

function formatPacketLimit(value) {
  const raw = String(value ?? "").trim();
  if (
    raw === ""
    || raw === PACKET_INFINITY
    || raw.toLowerCase() === "inf"
    || raw.toLowerCase() === "infinity"
  ) {
    return PACKET_INFINITY;
  }
  const n = Number(raw.replace(",", "."));
  if (!Number.isFinite(n)) return PACKET_INFINITY;
  return String(Math.round(Math.min(PACKET_MAX, Math.max(1, n))));
}

function clampNumber(value, fallback, min, max) {
  const raw = String(value ?? "").trim();
  if (raw === "") return fallback;
  const n = Number(raw.replace(",", "."));
  if (!Number.isFinite(n)) return fallback;
  return Math.min(max, Math.max(min, n));
}
