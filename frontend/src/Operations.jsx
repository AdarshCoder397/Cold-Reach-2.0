import { Tag, Zones } from "./ui";
import { useState, useEffect } from "react";
import { ws } from "./api";
import { Heading, local } from "./Workspace";

export function Queue({ d, run, edit, say }) {
  const [list, set] = useState([]),
    [id, pick] = useState(null),
    [q, query] = useState(""),
    [at, time] = useState(""),
    [busy, lock] = useState(false);
  useEffect(() => {
    let active = true;
    ws("/queue")
      .then((r) => {
        if (active) set(r);
      })
      .catch((e) => say(e.message));
    return () => {
      active = false;
    };
  }, [d]);
  const rows = list.filter((r) =>
    [r.email, r.sender, r.subject]
      .join(" ")
      .toLowerCase()
      .includes(q.toLowerCase()),
  );
  const item = rows.find((x) => x.id === id) || rows[0];
  async function action(action) {
    lock(true);
    await run(
      () =>
        ws("/queue/" + item.id, "POST", {
          action,
          fingerprint: item.fingerprint,
          at: action === "schedule" ? new Date(at).toISOString() : null,
        }),
      "Queue updated",
    );
    lock(false);
    time("");
  }
  return (
    <>
      <Heading
        title="Sending queue"
        sub={
          d.queued +
          " pending · Times shown on your Mac · " +
          (d.rules.review ? "Approval required" : "Review optional")
        }
      />
      <div className="cr-split reverse">
        <section className="cr-card">
          <input
            value={q}
            onChange={(e) => query(e.target.value)}
            placeholder="Search recipient, inbox, subject"
          />
          <div className="cr-messages">
            {rows.map((x) => (
              <button
                className={item?.id === x.id ? "active" : ""}
                key={x.id}
                onClick={() => {
                  pick(x.id);
                  time("");
                }}
              >
                <b>{x.email || "Invalid job"}</b>
                <small>
                  {local(x.at)} · {x.step === 1 ? "New" : "Follow-up"} ·{" "}
                  {x.errors.length
                    ? "Blocked"
                    : x.approved
                      ? "Approved"
                      : x.required
                        ? "Needs review"
                        : "Scheduled"}
                </small>
              </button>
            ))}
          </div>
          {!rows.length && (
            <p>
              Nothing queued here. Active campaigns schedule messages on their
              sending days.
            </p>
          )}
        </section>
        <section className="cr-card">
          {item ? (
            <>
              <h2>{item.subject}</h2>
              <p>
                From {item.sender}
                <br />
                To {item.email} · Step {item.step}
              </p>
              {item.errors.map((s) => (
                <div key={s} className="cr-warning">
                  {s}
                </div>
              ))}
              {!item.ready && (
                <div className="cr-warning">
                  Waiting for a healthy sender and recent inbox check.
                </div>
              )}
              <pre>{item.body}</pre>
              {item.attachments?.length > 0 && (
                <p>Files · {item.attachments.join(", ")}</p>
              )}
              <div className="cr-row">
                <button
                  className="primary"
                  disabled={busy || (!item.approved && !!item.errors.length)}
                  onClick={() => action(item.approved ? "revoke" : "approve")}
                >
                  {item.approved ? "Revoke approval" : "Approve message"}
                </button>
                <button
                  disabled={!item.contact}
                  onClick={() => edit(item.contact)}
                >
                  Contact
                </button>
                <button
                  disabled={busy || !item.contact}
                  onClick={() => action("hold")}
                >
                  Hold contact
                </button>
              </div>
              <hr />
              <label>
                Move to a new time
                <input
                  type="datetime-local"
                  value={at}
                  onChange={(e) => time(e.target.value)}
                />
              </label>
              <button disabled={!at || busy} onClick={() => action("schedule")}>
                Reschedule
              </button>
            </>
          ) : (
            <p>Select a message for review.</p>
          )}
        </section>
      </div>
    </>
  );
}

export function Preferences({ page, d, run }) {
  const rules = page === "Automations";
  const [data, set] = useState(
    rules ? { zone: d.zone, min_score: 0, one_per_firm: true, ...d.rules } : d.knowledge,
  );
  const change = (k, v) => set({ ...data, [k]: v });
  const cards = [
    [
      "one_per_firm",
      "Contact one person per firm at a time",
      "Colleagues wait two weeks, and stay on hold if anyone at the firm replies.",
    ],
    [
      "verified",
      "Only start with confirmed addresses",
      "Hold first emails unless the mailbox is confirmed. Dead addresses are always skipped.",
    ],
    [
      "permission",
      "Require a permission record",
      "Hold messages when the contact has no permission recorded.",
    ],
    [
      "review",
      "Require approval before sending",
      "Approve each queued message after reviewing the sender and content.",
    ],
    [
      "optout",
      "Check for opt-out wording",
      "Block automated mail without recognizable opt-out text. This is a wording check only.",
    ],
    [
      "advance",
      "Move deals on positive replies",
      "Advance early-stage contacts to Interested or Meeting based on reply classification.",
    ],
    [
      "remind",
      "Create a reply reminder",
      "Set the next action to today when a reply needs attention.",
    ],
  ];
  return (
    <>
      <Heading
        title={page}
        sub={
          rules
            ? "Rules apply to every campaign in this workspace."
            : "Local drafting context for Jace Haus."
        }
      />
      <form
        className="cr-card"
        onSubmit={(e) => {
          e.preventDefault();
          run(() => ws(rules ? "/rules" : "/knowledge", "PUT", data), "Saved");
        }}
      >
        {rules ? (
          <>
            {cards.map(([k, l, n]) => (
              <label className="cr-toggle" key={k}>
                <div>
                  {l}
                  <small>{n}</small>
                </div>
                <input
                  type="checkbox"
                  checked={!!data[k]}
                  onChange={(e) => change(k, e.target.checked)}
                />
              </label>
            ))}
            <div className="cr-two">
              <label>
                Minimum research checklist score before a first email
                <input
                  type="number"
                  min="0"
                  max="100"
                  value={data.min_score}
                  onChange={(e) => change("min_score", +e.target.value)}
                />
              </label>
              <label>
                Reporting time zone
                <select
                  value={data.zone}
                  onChange={(e) => change("zone", e.target.value)}
                >
                  <Zones current={data.zone} />
                </select>
              </label>
            </div>
            <p>
              Suppression and stop-on-reply remain active. These rules do not
              turn on live delivery.
            </p>
          </>
        ) : (
          <>
            {[
              ["offer", "Offer and ideal customer"],
              ["proof", "Verified proof only"],
              ["style", "Voice, constraints and examples"],
              ["signature", "Signature, address and opt-out wording"],
            ].map(([k, title]) => (
              <label key={k}>
                {title}
                <textarea
                  rows="3"
                  value={data[k] || ""}
                  onChange={(e) => change(k, e.target.value)}
                />
              </label>
            ))}
            <label>
              Local Ollama model
              <input
                placeholder="Installed model name"
                value={data.model || ""}
                onChange={(e) => change("model", e.target.value)}
              />
            </label>
            <p>
              Model requests go to 127.0.0.1 on port 11434. Templates work
              without Ollama.
            </p>
          </>
        )}
        <button className="primary">Save changes</button>
      </form>
    </>
  );
}

export function Monitor({ d, run, go }) {
  const [file, set] = useState("");
  return (
    <>
      <Heading
        title="System health"
        sub={"Last worker check · " + local(d.worker.last)}
      >
        <button
          onClick={async () => {
            const result = await run(
              () => ws("/backup", "POST"),
              "Encrypted snapshot created",
            );
            if (result) set(result.file);
          }}
        >
          Back up database
        </button>
      </Heading>
      {Object.entries(d.worker.errors).map(([k, v]) => (
        <div key={k} className="cr-warning">
          {k} · {v}
        </div>
      ))}
      <div className="cr-card">
        <div className="cr-between">
          <h2>Mailbox capacity</h2>
          <button onClick={() => go("Accounts")}>Manage inboxes</button>
        </div>
        <div className="cr-scroll">
          <table>
            <thead>
              <tr>
                {[
                  "Inbox",
                  "New",
                  "Follow-ups",
                  "Held for review",
                  "Limit",
                  "Inbox check",
                ].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {d.accounts.map((x) => (
                <tr key={x.id}>
                  <td>
                    {x.email}
                    <small>{x.enabled ? x.health[0] + x.health.slice(1).toLowerCase() : "Disabled"}</small>
                  </td>
                  <td>{x.new}/10</td>
                  <td>{x.follow}/6</td>
                  <td>{x.review}</td>
                  <td>{x.limit}</td>
                  <td>
                    {x.ready ? "Ready" : x.error || "Unavailable"}
                    <small>{local(x.checked)}</small>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>
          Counts use {d.zone}. Campaign limits follow the campaign time zone.
        </p>
        <details>
          <summary>Campaign IDs for Sheets</summary>
          {d.campaigns.map((c) => (
            <div className="cr-item" key={c.id}>
              <span>{c.name}</span>
              <code>{c.id}</code>
            </div>
          ))}
        </details>
      </div>
      <Domains />
      <div className="cr-split">
        <section className="cr-card">
          <h2>Check Gmail Sent before retrying</h2>
          {!d.review.length && <p>No uncertain deliveries.</p>}
          {d.review.map((x, i) => (
            <div className="cr-item" key={i}>
              <span>
                {x.email}
                <small>
                  {x.sender} · step {x.step}
                </small>
              </span>
              {local(x.at)}
            </div>
          ))}
        </section>
        <section className="cr-card">
          <h2>Storage and safety</h2>
          <p>{d.suppressed} suppressed addresses</p>
          <p>
            Encrypted database snapshots are saved in .local/backups. Keep a
            separate copy of your encryption key.
          </p>
          <small>{file || d.worker.backup || "Awaiting first snapshot"}</small>
        </section>
      </div>
      <section className="cr-card">
        <h2>Recent activity</h2>
        {!d.activity.length && (
          <p>Activity will appear after the first send.</p>
        )}
        {d.activity.map((x, i) => (
          <div className="cr-item" key={i}>
            {x.email}
            <small>
              {x.kind} · {local(x.at)}
            </small>
          </div>
        ))}
      </section>
    </>
  );
}

const mark = (v, missing) => v === null ? <Tag>Lookup failed</Tag> : v ? <Tag kind="good">Set</Tag> : <Tag kind="bad">{missing}</Tag>;
function Domains() {
  const [rows, set] = useState(null);
  useEffect(() => { ws("/domains").then(set).catch(() => set([])); }, []);
  if (!rows?.length) return null;
  return (
    <section className="cr-card">
      <h2>Sending domains</h2>
      <p>SPF and DMARC tell mail providers that your messages are genuine. Check DKIM with your mail provider.</p>
      <div className="cr-scroll"><table>
        <thead><tr><th>Domain</th><th>SPF</th><th>DMARC</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.domain}><td>{r.domain}</td>{r.free
            ? <td colSpan={2}>Free address, managed by the provider. Prospects cannot see your company in it.</td>
            : <><td>{mark(r.spf, "Missing")}</td><td>{mark(r.dmarc, "Missing")}</td></>}</tr>
        ))}</tbody>
      </table></div>
    </section>
  );
}
