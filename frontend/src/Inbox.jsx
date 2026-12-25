import { useEffect, useMemo, useRef, useState } from "react";
import { api, ws } from "./api";
import { local } from "./Workspace";
import { ago, ask, Avatar, Empty, notify, Tag } from "./ui";

const VIEWS = {
  "To answer": (t, today) => t.waiting && !(t.due > today),
  Interested: (t) => ["INTERESTED", "MEETING_BOOKED", "REFERRAL"].includes(t.intent),
  Later: (t, today) => t.due > today,
  All: () => true,
};
const RANK = ["MEETING_BOOKED", "INTERESTED", "REFERRAL", "REPLIED", "NOT_NOW"];
const STATUSES = {
  REPLIED: "Replied", INTERESTED: "Interested", MEETING_BOOKED: "Meeting booked", OUT_OF_OFFICE: "Away",
  NOT_INTERESTED: "Not interested", WRONG_PERSON: "Wrong person", DO_NOT_CONTACT: "Do not contact",
  UNSUBSCRIBED: "Unsubscribed", BOUNCED: "Bounced", CONTACTED: "Contacted", NEW: "New",
};
const FINAL = ["NOT_INTERESTED", "WRONG_PERSON", "DO_NOT_CONTACT", "UNSUBSCRIBED", "BOUNCED"];
const draftKey = (id) => "cr_draft_" + id;
const inDays = (n) => {
  const d = new Date();
  d.setDate(d.getDate() + n);
  while ([0, 6].includes(d.getDay())) d.setDate(d.getDate() + 1);
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
};

export default function Inbox({ d, ref_: openId, go, edit, refresh }) {
  const [talks, setTalks] = useState(null),
    [view, setView] = useState("To answer"),
    [q, search] = useState(""),
    [full, setFull] = useState(null),
    [ideas, setIdeas] = useState([]),
    [body, write] = useState(""),
    [busy, lock] = useState(false),
    [error, fail] = useState(""),
    end = useRef();
  const load = () => ws("/inbox").then((x) => { setTalks(x); fail(""); }).catch((e) => fail(e.message));
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);
  const list = useMemo(() => {
    const rows = (talks || []).filter((t) => VIEWS[view](t, d.today) &&
      [t.name, t.company, t.email, t.text].join(" ").toLowerCase().includes(q.toLowerCase()));
    return view === "To answer"
      ? [...rows].sort((a, b) => RANK.indexOf(a.intent) - RANK.indexOf(b.intent) || (a.at < b.at ? 1 : -1)) : rows;
  }, [talks, view, q, d.today]);
  const talk = talks?.find((t) => t.id === openId);

  useEffect(() => {
    setFull(null);
    setIdeas([]);
    if (!openId) return;
    let live = true;
    write(localStorage.getItem(draftKey(openId)) || "");
    api("GET", "/inbox/" + openId).then((x) => {
      if (!live) return;
      setFull(x);
      setTalks((ts) => ts?.map((t) => (t.id === openId ? { ...t, unread: false } : t)));
      refresh();
    }).catch((e) => { notify(e.message); go("Inbox"); });
    ws("/inbox/" + openId + "/suggestions").then((x) => live && setIdeas(x)).catch(() => {});
    return () => { live = false; };
  }, [openId]);
  useEffect(() => { end.current?.scrollIntoView?.({ block: "end" }); }, [full]);

  function draft(text) {
    write(text);
    text ? localStorage.setItem(draftKey(openId), text) : localStorage.removeItem(draftKey(openId));
  }
  const step = (by) => {
    const next = list[Math.max(0, Math.min(list.length - 1, list.findIndex((t) => t.id === openId) + by))];
    if (next) go("Inbox", next.id);
  };
  useEffect(() => {
    const key = (e) => {
      if (/INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "j") step(1);
      if (e.key === "k") step(-1);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  async function act(fn, said) {
    lock(true);
    try {
      await fn();
      if (said) notify(said);
      await load();
      refresh();
      return true;
    } catch (e) {
      notify(e.message);
    } finally {
      lock(false);
    }
  }
  const canSend = d.mode !== "preview";
  const reply = () => canSend && body.trim() && !busy && act(async () => {
    await api("POST", "/inbox/" + openId + "/reply", { body });
    draft("");
    setFull(await api("GET", "/inbox/" + openId));
  }, "Reply sent");
  const snooze = async (days, label) => {
    if (await act(() => ws("/inbox/" + openId + "/snooze", "POST", { until: inDays(days) }), "Back on your desk " + label)) go("Inbox");
  };
  async function status(value) {
    if (FINAL.includes(value) && !(await ask("Mark as " + STATUSES[value].toLowerCase() + "? This stops all campaign emails to " + talk.name + "."))) return;
    act(() => api("PATCH", `/campaigns/${talk.campaign}/leads/${talk.lead}/status`, { status: value }), "Status updated");
  }
  const person = d.contacts.find((p) => p.email === talk?.email);
  const colleagues = d.contacts.filter((p) => person?.firm && p.firm === person.firm && p.id !== person.id);

  if (error && !talks) return <div className="cr-warning">{error} <button onClick={load}>Retry</button></div>;
  if (!talks) return <p>Opening inbox…</p>;
  return (
    <div className={"cr-inbox" + (openId ? " open" : "")}>
      <section className="cr-threads" aria-label="Conversations">
        <h1>Inbox</h1>
        <div className="cr-tabs" role="tablist">
          {Object.keys(VIEWS).map((v) => (
            <button key={v} role="tab" aria-selected={v === view} onClick={() => setView(v)}>
              {v} <small>{talks.filter((t) => VIEWS[v](t, d.today)).length}</small>
            </button>
          ))}
        </div>
        <input aria-label="Search conversations" placeholder="Search people and messages" value={q} onChange={(e) => search(e.target.value)} />
        <div className="cr-list">
          {list.map((t) => (
            <button key={t.id} className={(t.id === openId ? "active " : "") + (t.unread ? "unread" : "")} onClick={() => go("Inbox", t.id)}>
              <Avatar name={t.name} />
              <span>
                <span className="cr-between"><b>{t.name}</b><small>{ago(t.at)}</small></span>
                <small>{t.company}</small>
                <span className="cr-snip">{t.text}</span>
                <Tag kind={t.intent}>{t.label}</Tag>
              </span>
            </button>
          ))}
          {!list.length && (
            <p className="cr-empty">{q ? "No conversations match." : view === "To answer" ? "Nobody is waiting for you." : "Nothing here yet."}</p>
          )}
        </div>
      </section>
      <section className="cr-thread">
        {!talk ? (
          <Empty title={talks.length ? "Choose a conversation" : "Replies land here"}>
            {talks.length ? "Press J and K to move through the list." : "Each reply is sorted by what the person wants, with a draft answer ready to edit."}
          </Empty>
        ) : (
          <>
            <header className="cr-between">
              <button className="cr-back" onClick={() => go("Inbox")}>‹ Inbox</button>
              <span className="cr-row"><Avatar name={talk.name} /><span><b>{talk.name}</b><small>{talk.company || talk.email}</small></span></span>
              <Tag kind={talk.intent}>{talk.label}</Tag>
            </header>
            <div className="cr-bubbles">
              {!full && <p>Loading messages…</p>}
              {full?.messages.map((m) => (
                <article key={m.id} className={m.direction === "OUTBOUND" ? "ours" : ""}>
                  <small>{m.direction === "OUTBOUND" ? "You" : talk.name} · {local(m.timestamp)}</small>
                  <div>{m.body}</div>
                </article>
              ))}
              <span ref={end} />
            </div>
            <footer>
              {!!ideas.length && (
                <div className="cr-ideas">
                  <small>Start from your playbook</small>
                  {ideas.map((x) => (
                    <button key={x.title} onClick={async () => {
                      if (!body.trim() || body === x.body || ideas.some((i) => i.body === body) || (await ask("Replace what you have written?"))) draft(x.body);
                    }}>{x.title}</button>
                  ))}
                </div>
              )}
              <textarea aria-label="Reply" rows={body ? 7 : 3} value={body} placeholder={"Write to " + talk.name.split(" ")[0]}
                onChange={(e) => draft(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); reply(); } }} />
              <div className="cr-between">
                <span className="cr-row cr-snooze">
                  <small>Remind me</small>
                  <button disabled={busy} onClick={() => snooze(1, "next working day")}>Tomorrow</button>
                  <button disabled={busy} onClick={() => snooze(7, "in a week")}>In a week</button>
                  <button disabled={busy} onClick={() => snooze(30, "in a month")}>In a month</button>
                </span>
                <button className="primary" disabled={!canSend || busy || !body.trim()} title={canSend ? "⌘ Enter" : "Delivery is off"} onClick={reply}>
                  {busy ? "Working…" : "Send reply"}
                </button>
              </div>
              {!canSend && <small>{d.demo ? "This is a demo, so nothing can be sent." : "Delivery is off in Preview, so replies are saved as drafts. Start ColdReach in Live mode to send."}</small>}
            </footer>
          </>
        )}
      </section>
      {talk && (
        <aside className="cr-side">
          <label>Status
            <select value={talk.status} onChange={(e) => status(e.target.value)}>
              {Object.entries(STATUSES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          {person && (
            <>
              <dl>
                {[["Role", person.role], ["Stage", person.stage], ["Fit", person.fit + " of 100"], ["Next action", person.due], ["Best workflow", person.workflow]]
                  .filter(([, v]) => v).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
              </dl>
              <button onClick={() => edit(person.id)}>Open contact</button>
            </>
          )}
          {!!colleagues.length && (
            <>
              <h2>Also at this firm</h2>
              <p>On hold while this conversation is open.</p>
              {colleagues.slice(0, 6).map((p) => <button className="cr-item" key={p.id} onClick={() => edit(p.id)}>{p.name}<small>{p.role || p.stage}</small></button>)}
            </>
          )}
        </aside>
      )}
    </div>
  );
}
