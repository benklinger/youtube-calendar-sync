// Keeps the latest report of each playback and POSTs it to the ytcal webhook.
// Reports are cumulative, so a lost or repeated one does no harm. Unsent
// reports stay in storage until the server confirms them (retry each minute).

const MAX_PENDING = 200;
let flushing = null;

async function getConfig() {
  const { url = "", token = "", device = "" } = await chrome.storage.local.get(["url", "token", "device"]);
  let parsed;
  try {
    parsed = new URL(url.trim());
  } catch {
    return null;
  }
  if (!["https:", "http:"].includes(parsed.protocol) || !token.trim()) return null;
  return { url: parsed.href, token: token.trim(), device: device.trim() || "Chrome" };
}

async function setStatus(fields) {
  await chrome.storage.local.set(fields);
}

async function post(body, config) {
  try {
    const res = await fetch(config.url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${config.token}` },
      body: JSON.stringify(body),
    });
    if (res.ok) return { kind: "ok" };
    if ([400, 413, 422].includes(res.status)) return { kind: "refused", message: `The server refused a report (${res.status})` };
    if ([401, 403].includes(res.status)) return { kind: "failed", message: `The server refused the token (${res.status})` };
    return { kind: "failed", message: `The server answered ${res.status}` };
  } catch (e) {
    return { kind: "failed", message: String(e.message || e) };
  }
}

async function record(outcome) {
  if (outcome.kind === "ok") await setStatus({ lastOK: Date.now(), lastError: "" });
  else await setStatus({ lastError: outcome.message });
}

async function addReport(report) {
  const config = await getConfig();
  if (!config) return; // not set up: send nothing
  const { pending = {} } = await chrome.storage.local.get("pending");
  pending[report.session] = { ...report, device: config.device };
  const keys = Object.keys(pending);
  if (keys.length > MAX_PENDING) {
    keys.sort((a, b) => pending[a].updated_at - pending[b].updated_at);
    for (const k of keys.slice(0, keys.length - MAX_PENDING)) delete pending[k];
  }
  await chrome.storage.local.set({ pending });
  flush();
}

function flush() {
  if (!flushing) flushing = doFlush().finally(() => (flushing = null));
  return flushing;
}

async function doFlush() {
  const config = await getConfig();
  if (!config) return;
  for (;;) {
    const { pending = {} } = await chrome.storage.local.get("pending");
    const next = Object.values(pending).sort((a, b) => a.updated_at - b.updated_at)[0];
    if (!next) return;
    const outcome = await post(next, config);
    await record(outcome);
    if (outcome.kind === "failed") return;
    // Sent, or refused for good. Keep a newer report that arrived meanwhile.
    const { pending: now = {} } = await chrome.storage.local.get("pending");
    if (JSON.stringify(now[next.session]) === JSON.stringify(next)) {
      delete now[next.session];
      await chrome.storage.local.set({ pending: now });
    }
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, respond) => {
  if (msg?.type === "report" && msg.report) {
    addReport(msg.report);
    return false;
  }
  if (msg?.type === "test") {
    (async () => {
      const config = await getConfig();
      if (!config) {
        await setStatus({ lastError: "Set the URL and the token first" });
        return respond({ ok: false });
      }
      const outcome = await post({ test: true }, config);
      await record(outcome);
      flush();
      respond({ ok: outcome.kind === "ok" });
    })();
    return true; // respond later
  }
  return false;
});

chrome.alarms.create("flush", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((a) => a.name === "flush" && flush());
chrome.runtime.onStartup.addListener(flush);
