import Recorder from "./Recorder";
import { useState, useEffect } from "react";
import { ws } from "./api";
import { Heading, money, local } from "./Workspace";
import { ask, Avatar, Fit, Tag } from "./ui";
import Verify, { Check } from "./Verify";

export function People({ d, edit, user, refresh }) {
  const [check, checked] = useState("");
  const key = "crFilter" + user.id;
  const initial = JSON.parse(localStorage.getItem(key) || "{}");
  const [q, query] = useState(initial.q || ""),
    [stage, filter] = useState(initial.stage || ""),
    [threshold, min] = useState(initial.threshold || 0),
    [sort, order] = useState("fit"),
    [limit, more] = useState(100);
  const list = d.contacts
    .filter(
      (x) =>
        (!stage || x.stage === stage) &&
        (!check || x.check === check) &&
        x.fit >= threshold &&
        [x.name, x.company, x.email, x.tags]
          .join(" ")
          .toLowerCase()
          .includes(q.toLowerCase()),
    )
    .sort((a, b) =>
      typeof a[sort] === "number"
        ? b[sort] - a[sort]
        : a[sort].localeCompare(b[sort]),
    );
  const [saved, save] = useState(!!localStorage.getItem(key));
  return (
    <>
      <Heading
        title="Contacts"
        sub={
          list.length +
          " of " +
          d.contacts.length +
          " people across your workspace"
        }
      >
        <button className="primary" onClick={() => edit(0)}>
          ＋ Add contact
        </button>
      </Heading>
      <Verify refresh={refresh} show={checked} active={check} />
      <div className="cr-card">
        <div className="cr-tools">
          <input
            placeholder="Search name, company, email or tag"
            value={q}
            onChange={(e) => query(e.target.value)}
          />
          <select value={stage} onChange={(e) => filter(e.target.value)}>
            <option value="">All stages</option>
            {d.stages.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <select value={threshold} onChange={(e) => min(+e.target.value)}>
            {[0, 55, 65, 75, 85].map((n) => (
              <option key={n} value={n}>
                {n ? "Fit " + n + " or more" : "Any fit"}
              </option>
            ))}
          </select>
          <button
            onClick={() => {
              localStorage.setItem(
                key,
                JSON.stringify({ q, stage, threshold }),
              );
              save(true);
            }}
          >
            Save view
          </button>
          {saved && (
            <button
              onClick={() => {
                localStorage.removeItem(key);
                save(false);
                query("");
                filter("");
                min(0);
              }}
            >
              Reset
            </button>
          )}
        </div>
        <div className="cr-scroll">
          <table>
            <thead>
              <tr>
                {[
                  "name",
                  "company",
                  "check",
                  "fit",
                  "stage",
                  "value",
                  "due",
                  "status",
                ].map((k) => (
                  <th key={k} aria-sort={sort === k ? (typeof d.contacts[0]?.[k] === "number" ? "descending" : "ascending") : undefined} onClick={() => k !== "status" && order(k)}>
                    {k === "due" ? "Next action" : k === "check" ? "Email" : k[0].toUpperCase() + k.slice(1)}
                    {sort === k ? " ↓" : ""}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {list.slice(0, limit).map((x) => (
                <tr key={x.id} onClick={() => edit(x.id)}>
                  <td>
                    <span className="cr-row cr-person"><Avatar name={x.name || x.email} /><span>
                      <button className="cr-link">{x.name || x.email}</button>
                      <small>{x.role || x.email}</small></span></span>
                  </td>
                  <td>{x.company || "—"}</td>
                  <td><Check x={x} /></td>
                  <td>
                    <Fit value={x.fit} />
                  </td>
                  <td>{x.stage}</td>
                  <td>{x.value ? money(x.value) : "—"}</td>
                  <td>{x.due || "—"}</td>
                  <td>
                    <Tag kind={x.suppressed ? "bad" : x.hold ? "wait" : x.permitted ? "good" : ""}>
                      {x.suppressed
                        ? "Blocked"
                        : x.hold
                          ? "On hold"
                          : x.permitted
                            ? "Permission logged"
                            : "No permission"}
                    </Tag>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!list.length && (
          <p className="cr-empty">
            No matching contacts. Add one here or import a list inside
            Campaigns.
          </p>
        )}
        {list.length > limit && (
          <button onClick={() => more(limit + 100)}>Load 100 more</button>
        )}
      </div>
    </>
  );
}

export function Pipeline({ d, edit, run }) {
  const [open, widen] = useState({});
  return (
    <>
      <Heading
        title="Sales pipeline"
        sub="Drag a deal to change its stage. Open a card to edit the next action."
      >
        <button onClick={() => edit(0)}>＋ Add contact</button>
      </Heading>
      <div className="cr-board">
        {d.stages.map((stage, i) => {
          const rows = d.contacts.filter((p) => p.stage === stage).sort((a, b) => b.value - a.value || b.fit - a.fit);
          const shown = open[stage] || 12;
          return (
            <section
              key={stage}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const id = +e.dataTransfer.getData("contact");
                if (id)
                  run(
                    () => ws("/contacts/" + id, "PATCH", { stage }),
                    "Moved to " + stage,
                  );
              }}
            >
              <div className="cr-between">
                <h2>
                  <i
                    style={{
                      background: ["#9aaaa3","#6f9d8d","#3f8671","#c48a2c","#8a6f3f","#144a3e","#b0645c"][i],
                    }}
                  />
                  {stage}
                </h2>
                <small>{rows.length}</small>
              </div>
              <p>{rows.some((x) => x.value) ? money(rows.reduce((a, b) => a + b.value, 0)) : "No value set"}</p>
              {!rows.length && <p className="cr-drop">Drop a deal here</p>}
              {rows.slice(0, shown).map((x) => (
                <button
                  draggable
                  onDragStart={(e) => e.dataTransfer.setData("contact", x.id)}
                  key={x.id}
                  onClick={() => edit(x.id)}
                >
                  <b>{x.name || x.email}</b>
                  <small>{x.company || x.email}</small>
                  <div className="cr-between">
                    {x.value ? money(x.value) : <Fit value={x.fit} />}
                    {(x.suppressed || x.due) && <small>{x.suppressed ? "Blocked" : x.due}</small>}
                  </div>
                </button>
              ))}
              {rows.length > shown && <button className="cr-more" onClick={() => widen({ ...open, [stage]: shown + 25 })}>Show more of {rows.length}</button>}
            </section>
          );
        })}
      </div>
    </>
  );
}

export function Editor({ cid, edit, run, say, d }) {
  const [x, set] = useState(cid ? null : { name: "", email: "", company: "" }),
    [target, choose] = useState(""),
    [busy, lock] = useState(false);
  useEffect(() => {
    if (cid)
      ws("/contacts/" + cid)
        .then(set)
        .catch((e) => {
          say(e.message);
          edit(null);
        });
  }, [cid]);
  if (!x)
    return (
      <div className="cr-overlay" onClick={() => edit(null)}>
        Loading…
      </div>
    );
  const update = (k, v) => set({ ...x, [k]: v });
  const row = d.contacts.find((c) => c.id === cid);
  const colleagues = row?.firm ? d.contacts.filter((c) => c.firm === row.firm && c.id !== cid) : [];
  function field(k, label, type = "text") {
    const attr = {
      value: x[k] ?? "",
      onChange: (e) =>
        update(k, type === "number" ? +e.target.value : e.target.value),
    };
    return (
      <label>
        {label}
        {type === "area" ? (
          <textarea rows="3" {...attr} />
        ) : (
          <input
            type={type}
            min={type === "number" ? 0 : undefined}
            required={k === "email"}
            {...attr}
          />
        )}
      </label>
    );
  }
  async function save(e) {
    e.preventDefault();
    lock(true);
    const res = await run(
      () =>
        cid ? ws("/contacts/" + cid, "PATCH", x) : ws("/contacts", "POST", x),
      "Contact saved",
    );
    if (res) edit(cid ? null : res.id);
    lock(false);
  }
  const points = Object.entries(d.factors).reduce(
    (v, [k, w]) => v + (x.research?.[k] ? w : 0),
    0,
  );
  return (
    <div className="cr-overlay cr-ui">
      <form className="cr-drawer" onSubmit={save}>
        <div className="cr-between">
          <h1>{cid ? x.name || "Contact" : "New contact"}</h1>
          <button type="button" onClick={() => edit(null)}>
            Close ×
          </button>
        </div>
        {cid !== 0 ? (
          <p>
            {x.email} ·{" "}
            {x.suppressed
              ? "Suppressed"
              : x.hold
                ? "On hold"
                : "Contact record"}
          </p>
        ) : (
          field("email", "Business email", "email")
        )}
        <div className="cr-two">
          {field("name", "Full name")}
          {field("company", "Company")}
        </div>
        {row && (
          <section className="cr-why">
            <div className="cr-between"><h2>Why this person</h2><Fit value={row.fit} /></div>
            {row.role && <p>{row.role}{row.workflow ? ". Best workflow to offer: " + row.workflow : ""}</p>}
            <ul>{row.why.map(([n, t]) => <li key={t}><span>{t}</span><small>+{n}</small></li>)}</ul>
            {!!colleagues.length && (
              <details><summary>{colleagues.length} more at this firm, contacted one at a time</summary>
                {colleagues.map((c) => <button type="button" className="cr-item" key={c.id} onClick={() => edit(c.id)}>{c.name || c.email}<Fit value={c.fit} /></button>)}</details>
            )}
          </section>
        )}
        {row && <p className="cr-row"><Check x={row} /><small>{row.check_note}</small></p>}
        {!!cid && <Emails cid={cid} />}
        {cid !== 0 && (
          <>
            <div className="cr-two">
              <label>
                Deal stage
                <select
                  value={x.stage}
                  onChange={(e) => update("stage", e.target.value)}
                >
                  {d.stages.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
              {field("value", "Deal value · USD", "number")}
              {field("due", "Next action date", "date")}
              {field("tags", "Tags")}
            </div>
            <div className="cr-row cr-offers">
              {Object.entries(d.offers).map(([name, price]) => (
                <button type="button" key={name} aria-pressed={x.value === price} onClick={() => update("value", price)}>{name} · {money(price)}</button>
              ))}
            </div>
            {field("permission", "Permission record · source and date")}
            {field("notes", "Notes and next action", "area")}
            <label className="cr-check">
              <input
                type="checkbox"
                checked={x.hold}
                onChange={(e) => update("hold", e.target.checked)}
              />
              Hold automated sends for this person
            </label>
            <hr />
            <h2>Qualification · {points}/100</h2>
            <p>Check only facts supported by your research.</p>
            <div className="cr-two">
              {Object.entries(d.factors).map(([k, w]) => (
                <label className="cr-check" key={k}>
                  <input
                    type="checkbox"
                    checked={!!x.research[k]}
                    onChange={(e) =>
                      update("research", {
                        ...x.research,
                        [k]: e.target.checked,
                      })
                    }
                  />
                  {k.replaceAll("_", " ")} +{w}
                </label>
              ))}
            </div>
            {field("link", "Research URL", "url")}
            {field("evidence", "Evidence for drafting", "area")}
            {field("opener", "Approved opener for future enrollments", "area")}
            <hr />
            <h2>Campaigns</h2>
            {d.contacts
              .find((c) => c.id === cid)
              ?.memberships.map((m) => (
                <div className="cr-item" key={m.id}>
                  {d.campaigns.find((c) => c.id === m.campaign)?.name}
                  <small>
                    {m.status} · step {m.step}
                  </small>
                </div>
              ))}
            <p>
              Enrollment copies the last saved details. Use a draft or paused
              campaign.
            </p>
            <div className="cr-tools">
              <select value={target} onChange={(e) => choose(e.target.value)}>
                <option value="">Choose campaign</option>
                {d.campaigns
                  .filter((c) => ["DRAFT", "PAUSED"].includes(c.status))
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
              </select>
              <button
                type="button"
                disabled={!target || x.suppressed}
                onClick={() =>
                  run(
                    () => ws("/contacts/" + cid + "/enroll/" + target, "POST"),
                    "Enrolled",
                  )
                }
              >
                Enroll
              </button>
            </div>
            <h2>History</h2>
            {x.events.map((a, i) => (
              <div className="cr-item" key={i}>
                {a.label}
                <small>{local(a.at)}</small>
              </div>
            ))}
            {!x.suppressed && (
              <button
                type="button"
                className="danger"
                onClick={async () => {
                  if (
                    await ask(
                      "Permanently suppress this recipient in every campaign?",
                    ) &&
                    (await run(
                      () => ws("/contacts/" + cid + "/suppress", "POST"),
                      "Recipient suppressed",
                    ))
                  )
                    edit(null);
                }}
              >
                Do not contact
              </button>
            )}
          </>
        )}
        <div className="cr-actions">
          <button className="primary" disabled={busy}>
            {cid ? "Save changes" : "Create contact"}
          </button>
        </div>
      </form>
    </div>
  );
}

function Emails({ cid }) {
  const [list, set] = useState(null);
  useEffect(() => { ws("/contacts/" + cid + "/emails").then(set).catch(() => set([])); }, [cid]);
  if (!list?.length) return null;
  return list.map((c) => (
    <details className="cr-emails" key={c.campaign}>
      <summary>Read the {c.steps.length} emails they get</summary>
      <p>{c.campaign}{c.variant ? " · " + c.variant : ""}</p>
      {c.steps.map((s) => (
        <article key={s.step}>
          <small>{s.sent ? "Sent" : s.step === 1 ? "First email" : "After " + s.wait + " days without a reply"}</small>
          <b>{s.subject}</b><div>{s.body}</div>
        </article>
      ))}
    </details>
  ));
}

export function Studio({ d, run, say, edit, user }) {
  const [id, pick] = useState(""),
    [kind, type] = useState("opener"),
    [body, write] = useState(""),
    [busy, lock] = useState(false),
    [prompter, show] = useState(false);
  const storageKey = (who, what) => ["crDraft", user.id, who, what].join(".");
  function draft(value) {
    write(value);
    if (id) sessionStorage.setItem(storageKey(id, kind), value);
  }
  const p = d.contacts.find((p) => p.id === +id);
  async function generate(ai) {
    lock(true);
    try {
      if (ai) {
        draft((await ws("/draft/" + id + "/" + kind, "POST")).draft);
        return;
      }
      const c = await ws("/contacts/" + id),
        k = d.knowledge;
      const hi = "Hey " + (c.name.split(" ")[0] || "there") + ",";
      const opener = c.opener || "[Add a verified observation]";
      const offer =
        k.offer ||
        "I help real estate teams automate repetitive admin work and buyer follow-up.";
      const question =
        "How does your team handle a new buyer inquiry when everyone is out on showings?";
      const parts = {
        opener: [opener],
        email: [hi, opener, k.proof, offer, question, k.signature],
        video: [
          hi,
          opener,
          question,
          offer,
          "[Show the workflow on screen]",
          "Would you like to see this with your own tools?",
        ],
        reply: [
          hi,
          "Thanks for getting back to me.",
          "[Address their specific question]",
          k.signature,
        ],
      };
      draft(parts[kind].filter(Boolean).join("\n\n"));
    } catch (e) {
      say(e.message);
    } finally {
      lock(false);
    }
  }
  return (
    <>
      <Heading
        title="Draft studio"
        sub="Review every claim. Drafts stay in this window until you close it."
      />
      <div className="cr-split">
        <section className="cr-card">
          <div className="cr-tools">
            <select
              disabled={busy}
              value={id}
              onChange={(e) => {
                pick(e.target.value);
                write(
                  sessionStorage.getItem(storageKey(e.target.value, kind)) ||
                    "",
                );
              }}
            >
              <option value="">Choose a contact</option>
              {d.contacts.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} · {p.email}
                </option>
              ))}
            </select>
            <select
              disabled={busy}
              value={kind}
              onChange={(e) => {
                type(e.target.value);
                write(
                  sessionStorage.getItem(storageKey(id, e.target.value)) || "",
                );
              }}
            >
              {["opener", "email", "reply", "video"].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </div>
          <textarea
            rows="13"
            value={body}
            onChange={(e) => draft(e.target.value)}
            placeholder="Write here, start from a template or use a local model."
          />
          <p>
            {body.trim() ? body.trim().split(/\s+/).length : 0} words{" "}
            {/[\[{]/.test(body) && " · Check placeholders"}
          </p>
          <div className="cr-row">
            <button disabled={!p || busy} onClick={() => generate(false)}>
              Use template
            </button>
            <button
              className="primary"
              disabled={!p || busy}
              onClick={() => generate(true)}
            >
              {busy ? "Drafting…" : "Draft locally"}
            </button>
            <button
              disabled={!body}
              onClick={() =>
                navigator.clipboard
                  .writeText(body)
                  .then(() => say("Copied"))
                  .catch(() => say("Select the draft and press ⌘ C"))
              }
            >
              Copy
            </button>
            {kind === "video" && (
              <button disabled={!body} onClick={() => show(true)}>
                Teleprompter
              </button>
            )}
            {kind === "opener" && (
              <button
                disabled={!p || !body.trim() || /[\[{]/.test(body)}
                onClick={() =>
                  run(
                    () => ws("/contacts/" + id, "PATCH", { opener: body }),
                    "Opener saved for future enrollments",
                  )
                }
              >
                Approve opener
              </button>
            )}
          </div>
        </section>
        <section className="cr-card">
          <h2>{p?.name || "Draft settings"}</h2>
          <p>{p?.company}</p>
          <p>Model · {d.knowledge.model || "Configure Ollama in Knowledge"}</p>
          <p>
            Use evidence from the contact profile. Templates work offline
            without a model.
          </p>
          {p && <button onClick={() => edit(p.id)}>Review contact</button>}
        </section>
      </div>
      {prompter && <Recorder body={body} close={() => show(false)} say={say} />}
    </>
  );
}
