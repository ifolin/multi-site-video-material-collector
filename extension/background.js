// Self-hosted build — no PaywallSDK, no vendored service-worker bridge.
// Cookie relay: cookies are read ONLY when the user explicitly triggers a
// resolve/download from the popup or the download page, and ONLY for the
// site of that action. Install, startup and tab switches never read cookies.
// Backend address and token come from chrome.storage.sync, which options.js
// manages; the defaults below match options.js exactly.

const DEFAULT_SERVER_URL = "http://127.0.0.1:18765"; // same default as options.js
const DEFAULT_API_TOKEN = ""; // backend token is opt-in (set COLLECTOR_API_TOKEN)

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

// The backend is a LOCAL process. Cookies are account credentials and may
// only ever be sent to the user's own machine: every configured server URL
// is normalized through this whitelist before any request is made. Anything
// that is not plain-HTTP to 127.0.0.1 / localhost / [::1] is rejected, so a
// tampered or mistyped serverUrl can never exfiltrate cookies off-machine.
function loopbackServerUrl(raw) {
  let u;
  try {
    u = new URL(String(raw || "").trim());
  } catch (_) {
    return null;
  }
  if (u.protocol !== "http:") return null; // the local backend speaks plain HTTP only
  const host = u.hostname.toLowerCase();
  if (host !== "127.0.0.1" && host !== "localhost" && host !== "[::1]") return null;
  return u.origin;
}

async function getBackendConfig() {
  try {
    const saved = await chrome.storage.sync.get({ serverUrl: DEFAULT_SERVER_URL, apiToken: DEFAULT_API_TOKEN });
    return {
      // Whitelist-enforced: a saved non-loopback URL is ignored and the
      // documented default is used instead.
      serverUrl: loopbackServerUrl(saved.serverUrl) || DEFAULT_SERVER_URL,
      apiToken: saved.apiToken || "",
    };
  } catch (_) {
    return { serverUrl: DEFAULT_SERVER_URL, apiToken: "" };
  }
}

// Site cookies live behind optional host permissions (see manifest.json):
// installing the extension grants access ONLY to the local backend. For each
// target site we check the per-origin permission and, when missing, try to
// request it (succeeds in a user-gesture context such as the popup; in the
// service worker the gesture may be lost, in which case the caller — popup
// or download page — requests it before sending the sync message). Sites the
// user has not granted are skipped and reported, never read.
async function ensureOriginPermission(url) {
  const pattern = url + "*"; // url is an origin ending in "/"
  try {
    const granted = await chrome.permissions.contains({ origins: [pattern] });
    if (granted) return true;
  } catch (_) {
    return false;
  }
  try {
    return await chrome.permissions.request({ origins: [pattern] });
  } catch (_) {
    return false; // no user gesture here; caller handles it
  }
}

// Sync cookies for explicit, user-triggered sites only. Callers pass the URL
// of the page the user is acting on; nothing else is ever read.
async function syncCookiesFor(rawUrls) {
  const targets = [];
  for (const raw of rawUrls || []) {
    const url = cookieUrlFor(raw);
    if (url && !targets.includes(url)) targets.push(url);
  }
  if (!targets.length) return { ok: false, reason: "no-syncable-site" };

  const allowed = [];
  const skipped = [];
  for (const url of targets) {
    if (await ensureOriginPermission(url)) allowed.push(url);
    else skipped.push(url);
  }
  if (!allowed.length) {
    return { ok: false, reason: "needs-permission", origins: skipped };
  }

  const all = [];
  const seen = new Set();
  for (const url of allowed) {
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
  if (!all.length) return { ok: true, domains: allowed, skipped, synced: 0 };

  const { serverUrl, apiToken } = await getBackendConfig();
  // Defence in depth: re-check the whitelist right before sending. Cookies
  // are never POSTed anywhere but a loopback address.
  const base = loopbackServerUrl(serverUrl);
  if (!base) return { ok: false, reason: "invalid-server", origins: allowed };
  const headers = { "Content-Type": "application/json" };
  if (apiToken) headers["X-API-Token"] = apiToken;
  try {
    await fetch(`${base}/cookies`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        content: toNetscape(all),
        count: all.length,
        domains: targets,
      }),
    });
  } catch (_) {
    return { ok: false, reason: "backend-offline" };
  }
  return { ok: true, domains: allowed, skipped, synced: all.length };
}

// One-time migration: a serverUrl saved in chrome.storage before the port
// change would otherwise keep pointing at 8765 (reserved on this machine).
async function migrateSavedPort() {
  try {
    const saved = await chrome.storage.sync.get({ serverUrl: DEFAULT_SERVER_URL });
    const url = saved.serverUrl || "";
    if (url.includes(":8765")) {
      await chrome.storage.sync.set({ serverUrl: url.replace(":8765", ":18765") });
    }
  } catch (_) {
    // storage unavailable — defaults still apply
  }
}

// The popup and the download page ask for a cookie sync right before they
// talk to the backend. They pass the target page URL (activeTab grants them
// read access to it); no other site and no background event is involved.
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || msg.type !== "collector-sync-cookies") return;
  syncCookiesFor(msg.urls || []).then(sendResponse);
  return true; // async response
});

chrome.runtime.onInstalled.addListener((details) => {
  if (details.reason === "install") {
    chrome.tabs.create({ url: chrome.runtime.getURL("welcome.html") });
  }
  migrateSavedPort();
});

chrome.runtime.onStartup.addListener(() => {
  migrateSavedPort();
});

migrateSavedPort();
