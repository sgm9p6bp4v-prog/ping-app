/**
 * Tiny i18n: load JSON dictionary, apply to elements with [data-i18n].
 * Persists choice in localStorage('netping.lang').
 */
const SUPPORTED = ["en", "it"];
const DEFAULT = "en";

let dict = {};
let currentLang = DEFAULT;

export async function loadLang(lang) {
  if (!SUPPORTED.includes(lang)) lang = DEFAULT;
  // A missing/broken dictionary must not abort the app bootstrap:
  // fall back to an empty dict — t() already falls back to the key.
  try {
    const res = await fetch(`/i18n/${lang}.json`, { cache: "no-cache" });
    const parsed = res.ok ? await res.json() : {};
    dict = parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch (e) {
    console.warn(`i18n: failed to load ${lang}`, e);
    dict = {};
  }
  currentLang = lang;
  document.documentElement.lang = lang;
  applyDict();
  try {
    localStorage.setItem("netping.lang", lang);
  } catch (_) {
    // Storage may be unavailable (e.g. private browsing or quota exceeded).
  }
  return lang;
}

export function t(key, fallback) {
  return (Object.hasOwn(dict, key) ? dict[key] : undefined) ?? fallback ?? key;
}

export function getLang() {
  return currentLang;
}

function applyDict() {
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    const value = Object.hasOwn(dict, key) ? dict[key] : undefined;
    if (value !== undefined) el.textContent = value;
  });
}

export function initLangButtons(onChange) {
  for (const lang of SUPPORTED) {
    const btn = document.getElementById(`lang-${lang}`);
    if (!btn) continue;
    btn.addEventListener("click", async () => {
      await loadLang(lang);
      document.querySelectorAll("[id^=lang-]").forEach((b) =>
        b.setAttribute("aria-pressed", b.id === `lang-${lang}` ? "true" : "false")
      );
      if (onChange) onChange(lang);
    });
  }
}
