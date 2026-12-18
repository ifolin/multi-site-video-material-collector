// Self-hosted build — no PaywallSDK, no vendored service-worker bridge.
// Cookie relay: the extension reads Chrome's decrypted cookies via
// chrome.cookies (browser-level decrypt, bypassing App-Bound / DPAPI) and
// pushes them to the local backend. The backend groups cookies by site, so
// syncing one site never wipes another site's login state.

const BACKEND_ORIGIN = "http://127.0.0.1:18765";
const API_TOKEN = "own-product-local-token-2026";

// Always include YouTube/Google (original workflow). Any other http(s) page
// the user visits is added using that page's URL, so chrome.cookies returns
// cookies scoped to that site.
const BASE_COOKIE_URLS = [
  "https://youtube.com/",
  "https://www.youtube.com/",
  "https://google.com/",
  "https://www.google.com/",
];

function toNetscape(cookies) {
  const lines = ["# Netscape HTTP Cookie File", "# Auto-synced by Video Material Collector extension", ""];
  for (const c of cookies) {
    const domain = c.domain || "";
    const subdomains = domain.startsWith(".") ? "TRUE" : "FALSE";
    const path = c.path || "/";
    const secure = c.secure ? "TRUE" : "FALSE";
    const expiry = c.expirationDate
      ? Math.floor(c.expirationDate)
      : Math.floor(Date.now() / 1000) + 30 * 24 * 3600;
    const name = c.name || "";
    const value = (c.value || "").replace(/[\r\n]/g, "");
    lines.push([domain, subdomains, path, secure, expiry, name, value].join("\t"));
  }
  return lines.join("\n") + "\n";
}

function cookieUrlFor(rawUrl) {
  try {
    const u = new URL(rawUrl);
    if (u.protocol !== "http:" && u.protocol !== "https:") return null;
    const host = u.hostname.toLowerCase();
    if (host === "localhost" || host === "127.0.0.1" || host === "::1") return null;
    return `${u.origin}/`;
  } catch (_) {
    return null;
  }
}

async function syncCookies(extraUrls = []) {
  try {
    const targets = [...BASE_COOKIE_URLS];
    for (const raw of extraUrls) {
      const url = cookieUrlFor(raw);
      if (url && !targets.includes(url)) targets.push(url);
    }

    const all = [];
    const seen = new Set();
    for (const url of targets) {
      let batch = [];
      try {
        batch = await chrome.cookies.getAll({ url });
      } catch (_) {
        continue;
      }
      for (const c of batch) {
        const key = `${c.domain}|${c.name}|${c.path}`;
        if (!seen.has(key)) {
          seen.add(key);
          all.push(c);
        }
      }
    }
    if (!all.length) return;

    await fetch(`${BACKEND_ORIGIN}/cookies`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-API-Token": API_TOKEN,
      },
      body: JSON.stringify({
        content: toNetscape(all),
        count: all.length,
        domains: targets,
      }),
    });
  } catch (_) {
    // Backend offline or not yet started — silently retry on next event.
  }
}

// One-time migration: a serverUrl saved in chrome.storage before the port
// change would otherwise keep pointing at 8765 (reserved on this machine).
async function migrateSavedPort() {
  try {
    const saved = await chrome.storage.sync.get({ serverUrl: BACKEND_ORIGIN });
    const url = saved.serverUrl || "";
    if (url.includes(":8765")) {
      await chrome.storage.sync.set({ serverUrl: url.replace(":8765", ":18765") });
    }
  } catch (_) {
    // storage unavailable — defaults still apply
  }
}

function syncForTab(tab) {
  const url = tab && tab.url;
  syncCookies(url ? [url] : []);
}

chrome.runtime.onInstalled.addListener((details) => {
  if (details.reason === "install") {
    chrome.tabs.create({ url: chrome.runtime.getURL("welcome.html") });
  }
  migrateSavedPort();
  syncCookies();
});

chrome.runtime.onStartup.addListener(() => {
  migrateSavedPort();
  syncCookies();
});

// MV3 service workers wake on these events; push fresh cookies each time.
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "complete") syncForTab(tab);
});

chrome.tabs.onActivated.addListener(async ({ tabId }) => {
  try {
    syncForTab(await chrome.tabs.get(tabId));
  } catch (_) {
    // Tab may have closed while the worker was waking up.
  }
});

migrateSavedPort();
syncCookies();
