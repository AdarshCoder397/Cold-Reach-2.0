import { useState, useEffect, useRef } from "react";
import { api, ws } from "./api";
import { People, Editor, Pipeline, Studio } from "./People";
import { Queue, Preferences, Monitor } from "./Operations";
import Today, { Results } from "./Today";
import Inbox from "./Inbox";
import Launch from "./Launch";
import { ask, Dialogs, notify } from "./ui";
import "./workspace.css";

const paths = {
  Today: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  Contacts:
    "M15 21v-2a6 5 0 0 0-12 0v2M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M17 4q6 3 0 6M18 15q4 1 3 6",
  Campaigns: "M3 10v5h4l12 5V4L7 10zM7 10v5l2 6h3l-1-4",
  Queue: "M3 5h16M3 11h10M3 17h7M21 16a4 4 0 1 1-8 0 4 4 0 1 1 8 0M17 14v2l1 1",
  Inbox: "M2 13l3-9h14l3 9v7H2zM2 13h6l2 3h4l2-3h6",
  Pipeline: "M3 4h5v16H3zM10 4h5v11h-5zM17 4h4v7h-4z",
  Analytics: "M4 19v-6M10 19V4M16 19V8M22 19V2",
  Studio: "M12 3l2 7 7 2-7 2-2 7-2-7-7-2 7-2zM20 2v5M17.5 4.5h5",
  Knowledge: "M3 4q5-2 9 1 4-3 9-1v16q-5-2-9 1-4-3-9-1zM12 5v16",
  Automations: "M3 3h6v6H3zM15 15h6v6h-6zM6 9v9h9M14 6h6m-3-3 3 3-3 3",
  Accounts: "M3 5h18v14H3zM3 6l9 7 9-7",
  System: "M2 12h5l4-9 3 18 3-9h5",
  Search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6",
  Menu: "M3 4h18v16H3zM9 4v16",
};
function Icon({ name }) {
  return (
    <svg
      width="17"
      height="17"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinejoin="round"
      strokeLinecap="round"
    >
      <path d={paths[name]} />
    </svg>
  );
}
const GROUPS = {
  Work: ["Today", "Inbox", "Contacts", "Pipeline"],
  Outreach: ["Campaigns", "Queue", "Analytics"],
  Tools: ["Studio", "Knowledge", "Automations"],
  Manage: ["Accounts", "System"],
};
const pages = Object.values(GROUPS).flat();
const NAMES = { Queue: "Sending queue", Analytics: "Results", Studio: "Draft studio", Accounts: "Email accounts", New: "New campaign" };
const label = (p) => NAMES[p] || p;
/** The address is the source of truth: #/Inbox/12 opens conversation 12. */
function route() {
  const [, page, ref] = decodeURIComponent(window.location.hash).split("/");
  return { page: pages.includes(page) || page === "New" ? page : "Today", ref: +ref || null };
}
export const money = (n) =>
  n.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  });
export const local = (t) =>
  t
    ? new Date(t).toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })
    : "—";
export function Heading({ title, sub, children }) {
  return (
    <div className="cr-heading">
      <div>
        <h1>{title}</h1>
        <p>{sub}</p>
      </div>
      <div className="cr-row">{children}</div>
    </div>
  );
}

export default function Workspace({ legacy, user, logout }) {
  const {
    CampaignList,
    CampaignDetail,
    NewCampaignForm,
    EmailAccounts,
  } = legacy;
  const [{ page, ref }, move] = useState(route),
    [d, set] = useState(null),
    [error, fail] = useState(""),
    [cid, edit] = useState(null),
    [campaign, select] = useState(null),
    [opened, reopen] = useState(0),
    [launch, check] = useState(null),
    [palette, search] = useState(null),
    [compact, collapse] = useState(false),
    [theme, mode] = useState(localStorage.crTheme || "Light");
  const request = useRef(0);
  async function refresh() {
    const id = ++request.current;
    try {
      const next = await ws();
      if (id === request.current) {
        set(next);
        fail("");
        document.title = next.unread
          ? "(" + next.unread + ") ColdReach"
          : "ColdReach";
      }
    } catch (e) {
      fail(e.message);
    }
  }
  const say = notify;
  async function run(fn, msg) {
    try {
      const value = await fn();
      if (msg) say(msg);
      await refresh();
      return value;
    } catch (e) {
      say(e.message);
      return null;
    }
  }
  function go(p, id) {
    const next = "#/" + p + (id ? "/" + id : "");
    // Lead filters live in the query; drop them when leaving a campaign.
    if (window.location.search) window.history.replaceState(null, "", window.location.pathname + window.location.hash);
    if (window.location.hash === next) arrive();
    else window.location.hash = next;
  }
  function arrive() {
    move(route());
    edit(null);
    check(null);
    search(null);
    refresh();
    window.scrollTo(0, 0);
  }
  useEffect(() => {
    window.addEventListener("hashchange", arrive);
    const onLaunch = (e) => check(e.detail);
    window.addEventListener("cr-launch", onLaunch);
    return () => {
      window.removeEventListener("hashchange", arrive);
      window.removeEventListener("cr-launch", onLaunch);
    };
  }, []);
  // Campaign pages load from the address, so reload and Back both work.
  useEffect(() => {
    let live = true;
    select(null);
    if (page === "Campaigns" && ref)
      api("GET", "/campaigns/" + ref)
        .then((c) => live && select(c))
        .catch((e) => { if (live) { notify(e.message); go("Campaigns"); } });
    return () => { live = false; };
  }, [page, ref, opened]);
  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 30000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    localStorage.crTheme = theme;
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const apply = () =>
      document.documentElement.classList.toggle(
        "cr-dark",
        theme === "Dark" || (theme === "System" && mq.matches),
      );
    apply();
    mq.addEventListener("change", apply);
    return () => {
      mq.removeEventListener("change", apply);
      document.documentElement.classList.remove("cr-dark");
    };
  }, [theme]);
  useEffect(() => {
    const key = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        search("");
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "n") {
        e.preventDefault();
        go("New");
      }
      if (e.key === "Escape") {
        if (palette != null) search(null);
        else if (launch) check(null);
        else edit(null);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [palette, launch]);
  useEffect(() => {
    function handlePause() {
      run(() => ws("/pause/true", "POST"), "Scheduled sends paused");
    }
    window.addEventListener("cr-pause", handlePause);
    return () => window.removeEventListener("cr-pause", handlePause);
  }, []);
  const props = { d, go, edit, run, say, refresh, user };
  const badge = {
    Queue: d?.queued,
    Inbox: d?.unread,
    System: d?.review.length,
  };
  const match = (s) => s.toLowerCase().includes((palette || "").toLowerCase());
  const results = [
    ...pages
      .concat("New")
      .map((p) => [label(p), () => go(p)]),
    ...(d?.contacts || []).map((p) => [
      [p.name, p.company, p.email].join(" "),
      () => {
        search(null);
        edit(p.id);
      },
    ]),
    ...(d?.campaigns || []).map((c) => [
      "Campaign · " + c.name,
      () => go("Campaigns", c.id),
    ]),
  ]
    .filter(([s]) => match(s))
    .slice(0, 20);
  return (
    <div className={"cr-app " + (compact ? "cr-compact" : "")}>
      <aside className="cr-nav">
        <div className="cr-brand">
          <b aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M12 2l9 5v10l-9 5-9-5V7zM8 9v6M16 9v6M8 12h8" /></svg></b>
          <span>ColdReach</span>
        </div>
        <button title="Quick search" onClick={() => search("")}>
          <Icon name="Search" />
          <span>Search</span>
          <kbd>⌘ K</kbd>
        </button>
        {Object.entries(GROUPS).map(([group, items]) => (
          <div key={group}>
            <small>{group}</small>
            {items.map((p) => (
              <button key={p} title={p} aria-current={page === p ? "page" : undefined}
                className={page === p || (p === "Campaigns" && page === "New") ? "selected" : ""} onClick={() => go(p)}>
                <Icon name={p} />
                <span>{label(p)}</span>
                {!!badge[p] && <em>{badge[p]}</em>}
              </button>
            ))}
          </div>
        ))}
        <div className="cr-foot">
          <span>{user.email}</span>
          <button title="Sign out" onClick={logout}>
            Sign out
          </button>
        </div>
      </aside>
      <header className="cr-top">
        <button aria-label="Toggle sidebar" onClick={() => collapse(!compact)}>
          <Icon name="Menu" />
        </button>
        <strong>Jace Haus</strong>
        <small>/</small>
        {label(page)}
        <div style={{ flex: 1 }} />
        <select
          aria-label="Theme"
          value={theme}
          onChange={(e) => mode(e.target.value)}
        >
          {["Light", "Dark", "System"].map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        {d && (
          <>
            <span className={"cr-tag " + (d.mode === "preview" ? "" : "warn")}>
              {d.demo
                ? "Demo · invented data"
                : d.mode === "preview"
                ? "Preview · delivery off"
                : d.mode === "pilot"
                  ? "Pilot · one recipient"
                  : "Live delivery"}
            </span>
            <button
              onClick={async () => {
                if (
                  !d.paused ||
                  await ask(
                    "Resume scheduled campaigns in the current delivery mode?",
                  )
                )
                  run(
                    () => ws("/pause/" + !d.paused, "POST"),
                    d.paused ? "Resumed" : "Scheduled sends paused",
                  );
              }}
            >
              {d.paused ? "Resume" : "Pause all"}
            </button>
          </>
        )}
      </header>
      <main className="cr-main">
        {error && (
          <div className="cr-warning">
            {error} <button onClick={refresh}>Retry</button>
          </div>
        )}
        {d?.paused && (
          <div className="cr-warning">
            Scheduled sends are paused across this workspace. Inbox checks
            continue.
          </div>
        )}
        {!d && !error && <p>Opening workspace…</p>}
        {d && (
          <div className={"cr-ui cr-page-" + page} key={page}>
            {page === "Today" && <Today {...props} />}
            {page === "Analytics" && <Results {...props} />}
            {page === "Inbox" && <Inbox {...props} ref_={ref} />}
            {page === "Contacts" && <People {...props} />}
            {page === "Pipeline" && <Pipeline {...props} />}
            {page === "Queue" && <Queue {...props} />}
            {page === "Studio" && <Studio {...props} />}
            {page === "System" && <Monitor {...props} />}
            {["Automations", "Knowledge"].includes(page) && (
              <Preferences {...props} page={page} />
            )}
          </div>
        )}
        <div className="cr-legacy">
          {page === "Campaigns" &&
            (ref ? (campaign ? (
              <CampaignDetail
                key={campaign.id + "-" + opened}
                campaign={campaign}
                onBack={() => go("Campaigns")}
              />
            ) : <p>Opening campaign…</p>) : (
              <CampaignList key={opened} onSelect={(c) => go("Campaigns", c.id)} onNew={() => go("New")} />
            ))}
          {page === "New" && (
            <NewCampaignForm
              onCreated={(c) => go("Campaigns", c.id)}
              onCancel={() => go("Campaigns")}
            />
          )}
          {page === "Accounts" && <EmailAccounts />}
        </div>
      </main>
      {launch != null && d && (
        <Launch id={launch} d={d} close={() => check(null)} onLaunched={(id) => { reopen(opened + 1); check(null); refresh(); go("Campaigns", id); }} />
      )}
      {cid != null && d && <Editor {...props} key={cid} cid={cid} />}
      {palette != null && (
        <div className="cr-overlay cr-ui" onMouseDown={() => search(null)}>
          <div className="cr-modal" onMouseDown={(e) => e.stopPropagation()}>
            <input
              placeholder="Search contacts, campaigns and pages"
              autoFocus
              value={palette}
              onChange={(e) => search(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") results[0]?.[1]();
              }}
            />
            {results.map(([s, f], i) => (
              <button key={i} className="cr-item" onClick={f}>
                {s}
              </button>
            ))}
            {!results.length && <p>No matches</p>}
          </div>
        </div>
      )}
      <Dialogs />
    </div>
  );
}
