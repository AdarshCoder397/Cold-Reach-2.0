import { useState, useEffect, useRef } from "react";
import { api, ws } from "./api";
import { People, Editor, Pipeline, Studio } from "./People";
import { Queue, Preferences, Monitor } from "./Operations";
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
const pages = Object.keys(paths).slice(0, 12);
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

function Graph({ d }) {
  const peak = Math.max(
    1,
    ...d.series.map((x) => x.SENT || 0),
    ...d.series.map((x) => x.REPLIED || 0),
  );
  return (
    <div className="cr-card">
      <div className="cr-between">
        <h2>Outreach activity</h2>
        <small>Last 14 days</small>
      </div>
      <div className="cr-row cr-legend">
        <i />
        Sent <i />
        Replies
      </div>
      <div className="cr-plot">
        {d.series.map((x, i) => (
          <div
            key={x.day}
            title={
              x.day +
              " · " +
              (x.SENT || 0) +
              " sends · " +
              (x.REPLIED || 0) +
              " replies"
            }
          >
            <b style={{ height: ((x.SENT || 0) / peak) * 100 + "%" }} />
            <b style={{ height: ((x.REPLIED || 0) / peak) * 100 + "%" }} />
            <small>{i % 2 ? "" : x.day.slice(5).replace("-", "/")}</small>
          </div>
        ))}
        {!d.series.some((x) => x.SENT || x.REPLIED) && (
          <span>Sent messages and replies will appear here.</span>
        )}
      </div>
    </div>
  );
}

function Today({ d, go, edit, analytics }) {
  const total = (k) => d.series.reduce((v, x) => v + (x[k] || 0), 0);
  const ready = d.accounts.filter((a) => a.ready);
  const val = (key) => d.accounts.reduce((v, a) => v + a[key], 0);
  const due = d.contacts
    .filter((p) => p.due && p.due <= d.today && !p.suppressed && !p.hold)
    .sort((a, b) => a.due.localeCompare(b.due));
  const deals = d.contacts.filter(
    (p) => !["Lost", "Won", "Prospect"].includes(p.stage),
  );
  const amount = (arr) => money(arr.reduce((v, p) => v + p.value, 0));
  const metrics = analytics
    ? [
        ["Messages sent", total("SENT"), "14 days"],
        ["Replies", total("REPLIED"), "Inbound messages"],
        ["Open pipeline", amount(deals), deals.length + " deals"],
        [
          "Won value",
          amount(d.contacts.filter((p) => p.stage === "Won")),
          "All time",
        ],
      ]
    : [
        ["New emails", val("new"), "/ 100", "Queue"],
        ["Follow-ups", val("follow"), "/ 60", "Queue"],
        ["Replies", d.series.at(-1).REPLIED || 0, "Today", "Inbox"],
        ["Ready inboxes", ready.length, "/ " + d.accounts.length, "Accounts"],
      ];
  const steps = [
    [
      "Connect an inbox",
      "Verify incoming and outgoing mail",
      "Accounts",
      d.accounts.length,
    ],
    [
      "Add a contact",
      "Record the source and permission",
      "Contacts",
      d.contacts.length,
    ],
    [
      "Create a campaign",
      "Start with your own test address",
      "New",
      d.campaigns.length,
    ],
  ];
  return (
    <>
      <Heading
        title={analytics ? "Performance" : "Today"}
        sub={
          analytics
            ? "Message activity over 14 days and current deal values"
            : new Date(d.today + "T12:00:00").toLocaleDateString("en-US", {
                weekday: "long",
                month: "long",
                day: "numeric",
              }) +
              "  ·  " +
              d.zone
        }
      >
        <button className="primary" onClick={() => go("New")}>
          ＋ New campaign
        </button>
      </Heading>
      {!analytics && !steps.every((x) => x[3]) && (
        <section className="cr-card cr-welcome">
          <div className="cr-between">
            <h2>Set up your workspace</h2>
            <small>{steps.filter((x) => x[3]).length} of 3 complete</small>
          </div>
          <div className="cr-steps">
            {steps.map(([label, hint, page, done], i) => (
              <button key={page} onClick={() => go(page)}>
                <strong>{done ? "✓" : i + 1}</strong>
                <span>
                  {label}
                  <small>{hint}</small>
                </span>
              </button>
            ))}
          </div>
        </section>
      )}
      <div className="cr-metrics">
        {metrics.map(([title, v, hint, page]) => (
          <button key={title} disabled={!page} onClick={() => go(page)}>
            <small>{title}</small>
            <div>
              {v} <small>{hint}</small>
            </div>
          </button>
        ))}
      </div>
      <div className="cr-split">
        <Graph d={d} />
        <section className="cr-card">
          <h2>{analytics ? "Sales pipeline" : "Needs attention"}</h2>
          {analytics
            ? d.stages.map((s) => (
                <div className="cr-item" key={s}>
                  <span>{s}</span>
                  <b>{d.contacts.filter((x) => x.stage === s).length}</b>
                </div>
              ))
            : [
                ["Awaiting review after send", d.review.length, "System"],
                ["Unread conversations", d.unread, "Inbox"],
                ["In sending queue", d.queued, "Queue"],
                ["Reminders due", due.length, "Pipeline"],
                [
                  "Inboxes unavailable",
                  d.accounts.length - ready.length,
                  "System",
                ],
              ].map(([k, v, p]) => (
                <button className="cr-item" key={k} onClick={() => go(p)}>
                  {k}
                  <b>{v} ›</b>
                </button>
              ))}
        </section>
      </div>
      {analytics ? (
        <section className="cr-card">
          <h2>Campaign results</h2>
          <table>
            <thead>
              <tr>
                {["Campaign", "Sent", "Replies", "Bounced", "Failed"].map(
                  (x) => (
                    <th key={x}>{x}</th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {d.campaigns.map((c) => (
                <tr key={c.id}>
                  <td>{c.name}</td>
                  {["SENT", "REPLIED", "BOUNCED", "FAILED"].map((k) => (
                    <td key={k}>{c.counts[k] || 0}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {!d.campaigns.length && (
            <p>Create your first campaign to start tracking results.</p>
          )}
        </section>
      ) : (
        <div className="cr-split">
          <section className="cr-card">
            <h2>Follow-up demand</h2>
            <p>Active sequences · first column includes overdue steps</p>
            <div className="cr-days">
              {d.demand.map((v, i) => (
                <div key={i}>
                  <small>{i ? "+" + i + "d" : "Today"}</small>
                  <b>{v}</b>
                </div>
              ))}
            </div>
            <button onClick={() => go("Queue")}>Review queue →</button>
          </section>
          <section className="cr-card">
            <h2>Reminders</h2>
            {due.slice(0, 6).map((x) => (
              <button className="cr-item" key={x.id} onClick={() => edit(x.id)}>
                {x.name || x.email}
                <small>{x.due}</small>
              </button>
            ))}
            {!due.length && (
              <p>No reminders due. Set a next action on a contact.</p>
            )}
          </section>
        </div>
      )}
    </>
  );
}

export default function Workspace({ legacy, user, logout }) {
  const {
    CampaignList,
    CampaignDetail,
    NewCampaignForm,
    Inbox,
    EmailAccounts,
  } = legacy;
  const [page, setPage] = useState("Today"),
    [d, set] = useState(null),
    [error, fail] = useState(""),
    [toast, tell] = useState(""),
    [cid, edit] = useState(null),
    [campaign, select] = useState(null),
    [palette, search] = useState(null),
    [compact, collapse] = useState(false),
    [theme, mode] = useState(localStorage.crTheme || "Light");
  const request = useRef(0),
    timer = useRef();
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
  function say(s) {
    clearTimeout(timer.current);
    tell(s);
    timer.current = setTimeout(() => tell(""), 4200);
  }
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
  function go(p) {
    select(null);
    edit(null);
    setPage(p);
    search(null);
    refresh();
    window.scrollTo(0, 0);
  }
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
        else edit(null);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [palette]);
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
      .map((p) => [p === "New" ? "New campaign" : p, () => go(p)]),
    ...(d?.contacts || []).map((p) => [
      [p.name, p.company, p.email].join(" "),
      () => {
        search(null);
        edit(p.id);
      },
    ]),
    ...(d?.campaigns || []).map((c) => [
      "Campaign · " + c.name,
      () =>
        run(async () => {
          const full = await api("GET", "/campaigns/" + c.id);
          go("Campaigns");
          select(full);
        }),
    ]),
  ]
    .filter(([s]) => match(s))
    .slice(0, 20);
  return (
    <div className={"cr-app " + (compact ? "cr-compact" : "")}>
      <aside className="cr-nav">
        <div className="cr-brand">
          <b>↗</b>
          <span>ColdReach</span>
        </div>
        <button title="Quick search" onClick={() => search("")}>
          <Icon name="Search" />
          <span>Search</span>
          <kbd>⌘ K</kbd>
        </button>
        {pages.map((p, i) => (
          <div key={p}>
            {[0, 7, 10].includes(i) && (
              <small>
                {i === 0 ? "Workspace" : i === 7 ? "Tools" : "Manage"}
              </small>
            )}
            <button
              title={p}
              className={
                page === p || (p === "Campaigns" && page === "New")
                  ? "selected"
                  : ""
              }
              onClick={() => go(p)}
            >
              <Icon name={p} />
              <span>
                {p === "Queue"
                  ? "Sending queue"
                  : p === "Studio"
                    ? "Draft studio"
                    : p === "Accounts"
                      ? "Email accounts"
                      : p}
              </span>
              {!!badge[p] && <em>{badge[p]}</em>}
            </button>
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
        {page}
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
              {d.mode === "preview"
                ? "Preview · delivery off"
                : d.mode === "pilot"
                  ? "Pilot · one recipient"
                  : "Live delivery"}
            </span>
            <button
              onClick={() => {
                if (
                  !d.paused ||
                  confirm(
                    "Resume scheduled campaigns in the current delivery mode?",
                  )
                )
                  run(
                    () => ws("/pause/" + !d.paused, "POST"),
                    d.paused ? "Resumed" : "Scheduled sends paused",
                  );
              }}
            >
              {d.paused ? "▶ Resume" : "Ⅱ Pause all"}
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
          <div className="cr-ui" key={page}>
            {["Today", "Analytics"].includes(page) && (
              <Today {...props} analytics={page === "Analytics"} />
            )}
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
            (campaign ? (
              <CampaignDetail
                campaign={campaign}
                onBack={() => go("Campaigns")}
              />
            ) : (
              <CampaignList onSelect={select} onNew={() => go("New")} />
            ))}
          {page === "New" && (
            <NewCampaignForm
              onCreated={(c) => {
                go("Campaigns");
                select(c);
              }}
              onCancel={() => go("Campaigns")}
            />
          )}
          {page === "Inbox" && <Inbox />}
          {page === "Accounts" && <EmailAccounts />}
        </div>
      </main>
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
      {toast && (
        <div className="cr-toast" role="status" onClick={() => tell("")}>
          {toast}
        </div>
      )}
    </div>
  );
}
