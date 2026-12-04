const $ = (id) => document.getElementById(id);

async function load() {
  const v = await chrome.storage.local.get(["url", "token", "device"]);
  $("url").value = v.url || "";
  $("token").value = v.token || "";
  $("device").value = v.device || "";
  await showStatus();
}

async function showStatus() {
  const { lastOK, lastError, pending = {} } = await chrome.storage.local.get(["lastOK", "lastError", "pending"]);
  const lines = [];
  if (lastOK) lines.push(`Last OK: ${new Date(lastOK).toLocaleString()}`);
  const waiting = Object.keys(pending).length;
  if (waiting) lines.push(`Waiting to send: ${waiting}`);
  if (lastError) lines.push(lastError);
  $("status").textContent = lines.join("\n") || "Not connected yet.";
  $("status").classList.toggle("err", !!lastError);
}

async function save() {
  let origin;
  try {
    const u = new URL($("url").value.trim());
    if (!["https:", "http:"].includes(u.protocol)) throw new Error();
    origin = `${u.protocol}//${u.host}/*`;
  } catch {
    $("status").textContent = "The URL is not valid.";
    $("status").classList.add("err");
    return false;
  }
  // The worker can post to the server only with this permission.
  const granted = await chrome.permissions.request({ origins: [origin] });
  if (!granted) {
    $("status").textContent = "Chrome did not give access to the server.";
    $("status").classList.add("err");
    return false;
  }
  await chrome.storage.local.set({
    url: $("url").value.trim(),
    token: $("token").value.trim(),
    device: $("device").value.trim(),
    lastError: "",
  });
  await showStatus();
  return true;
}

$("save").addEventListener("click", save);
$("test").addEventListener("click", async () => {
  if (!(await save())) return;
  $("status").textContent = "Testing…";
  $("status").classList.remove("err");
  await chrome.runtime.sendMessage({ type: "test" });
  await showStatus();
});

load();
