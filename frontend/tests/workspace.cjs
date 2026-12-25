const { JSDOM } = require("jsdom"),
  fs = require("fs"),
  assert = require("node:assert");
const [d, q] = require("./mock.json");
const index = fs.readFileSync("dist/index.html", "utf8");
const { window: w } = new JSDOM('<div id="root"></div>', {
  url: "http://localhost/",
  runScripts: "outside-only",
  pretendToBeVisual: true,
});
const doc = w.document,
  errors = [];
w.addEventListener("error", (e) => errors.push(e.error));
w.localStorage.setItem("token", "fake");
w.matchMedia = () => ({
  matches: false,
  addEventListener() {},
  removeEventListener() {},
});
w.scrollTo = () => {};
w.alert = console.log;
w.confirm = () => false;
w.fetch = async (path) => ({
  ok: true,
  status: 200,
  json: async () =>
    path === "/api/auth/me"
      ? { id: 1, email: "sample@example.com" }
      : path === "/api/workspace"
        ? d
        : path === "/api/workspace/queue"
          ? q
          : path.startsWith("/api/workspace/contacts/")
            ? path.endsWith("/emails") ? [] : { ...d.contacts[0], research: {}, events: [] }
            : path.startsWith("/api/workspace/launch/")
              ? { checks: [{ level: "confirm", title: "Results stated as fact", detail: "", items: ["Saved 48 hours."] }], ready: true, forecast: { people: 1, firms: 1, per_day: 1, sending_days: 1, weeks: 1, largest_firm: 1 } }
              : path.startsWith("/api/workspace/verdict/")
                ? { rows: [], text: "Not enough data yet.", winner: null }
            : [],
});
const wait = () => new Promise((r) => setTimeout(r, 100));
const by = (s) => doc.querySelector(s);
async function run() {
  w.eval(fs.readFileSync("dist" + index.match(/src="([^"]+\.js)"/)[1], "utf8"));
  await wait();
  for (const p of [
    "Today",
    "Contacts",
    "Pipeline",
    "Queue",
    "Analytics",
    "Studio",
    "Knowledge",
    "Automations",
    "System",
    "Inbox",
    "Accounts",
    "Campaigns",
  ]) {
    assert(by('button[title="' + p + '"]'), p);
    by('button[title="' + p + '"]').click();
    await wait();
    console.log(p, by("main")?.textContent.slice(0, 55));
    assert(by("main")?.textContent.length > 12);
    if (p === "Contacts") {
      by("td button").click();
      await wait();
      assert(by(".cr-drawer"));
      by(".cr-drawer button").click();
      await wait();
    }
  }
  by('button[title="Today"]').click();
  await wait();
  by(".cr-hero button").click();
  await wait();
  const go = by(".cr-launch .primary");
  assert(go.disabled, "launch waits for the claim to be confirmed");
  by(".cr-launch input[type=checkbox]").click();
  await wait();
  assert(!go.disabled, "launch opens once confirmed");
  by(".cr-launch button").click();
  await wait();
  w.dispatchEvent(new w.KeyboardEvent("keydown", { key: "k", metaKey: true }));
  await wait();
  assert(by(".cr-modal"));
  assert.equal(errors.length, 0);
}
run()
  .then(() => {
    console.log("PASS");
    w.close();
  })
  .catch((e) => {
    console.log(e.stack.slice(0, 500));
    process.exit(1);
  });
