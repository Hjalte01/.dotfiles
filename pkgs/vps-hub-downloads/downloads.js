const lifetimeMs = 24 * 60 * 60 * 1000;
const dateFormat = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});
const sizeFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const list = document.querySelector("#downloads");
const status = document.querySelector("#status");
const template = document.querySelector("#download-row");

async function showDownloads() {
  const response = await fetch("./files/", { cache: "no-store" });
  if (!response.ok) throw new Error("Could not read the download list");

  const now = Date.now();
  const files = (await response.json())
    .filter((entry) => entry.type === "file")
    .map((entry) => ({ ...entry, expires: Date.parse(entry.mtime) + lifetimeMs }))
    .filter((entry) => entry.expires > now)
    .sort((a, b) => b.expires - a.expires);

  const rows = document.createDocumentFragment();
  for (const file of files) {
    const row = template.content.cloneNode(true);
    const fileUrl = new URL("./files/" + encodeURIComponent(file.name), location.href);
    const vlcUrl = "vlc-x-callback://x-callback-url/download?url="
      + encodeURIComponent(fileUrl.href) + "&filename=" + encodeURIComponent(file.name);

    row.querySelector("h2").textContent = file.name.replace(/\.[^.]+$/, "");
    row.querySelector(".details").textContent =
      sizeFormat.format(file.size / 1e6) + " MB · Expires " + dateFormat.format(file.expires);
    row.querySelector(".vlc").href = vlcUrl;
    row.querySelector(".safari").href = fileUrl.href;
    rows.append(row);
  }
  list.replaceChildren(rows);
  status.hidden = files.length > 0;
  status.textContent = "No downloads available right now.";
}

function refresh() {
  showDownloads().catch(() => {
    status.hidden = false;
    status.textContent = "Couldn’t load downloads. Refresh to try again.";
  });
}

refresh();
window.addEventListener("pageshow", (event) => {
  if (event.persisted) refresh();
});
window.setInterval(refresh, 60_000);
