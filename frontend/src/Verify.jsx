import { useEffect, useRef, useState } from "react";
import { ws } from "./api";
import { notify, Tag } from "./ui";

export const CHECKS = {
  valid: ["Valid", "good"], catch_all: ["Accepts all", "wait"], unknown: ["Unclear", "wait"],
  invalid: ["Dead", "bad"], unchecked: ["Not checked", ""],
};
export const Check = ({ x }) => <span title={x.check_note}><Tag kind={CHECKS[x.check][1]}>{CHECKS[x.check][0]}</Tag></span>;
const people = (n) => n.toLocaleString() + (n === 1 ? " person" : " people");

export default function Verify({ refresh, show, active }) {
  const [s, set] = useState(null), [busy, lock] = useState(false), file = useRef(), was = useRef(false);
  const load = () => ws("/verification").then((x) => {
    if (was.current && !x.running) { refresh(); notify("Email check finished"); }
    was.current = x.running;
    set(x);
  }).catch(() => {});
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!s?.running) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [s?.running]);
  if (!s?.total) return null;
  const n = (k) => s.counts[k] || 0;
  async function act(fn) {
    lock(true);
    try { await fn(); await load(); } catch (e) { notify(e.message); } finally { lock(false); }
  }
  const start = (scope) => act(() => ws("/verification", "POST", { scope }));
  const download = () => act(async () => {
    const list = await ws("/verification/unconfirmed");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["email\n" + list.join("\n") + "\n"], { type: "text/csv" }));
    a.download = "coldreach-unconfirmed.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  const upload = (f) => f && act(async () => {
    const r = await ws("/verification/import", "POST", { text: await f.text() });
    notify(r.matched ? "Results added for " + people(r.matched) : "No one in this file is in your contacts");
    refresh();
  });
  const open = n("unknown") + n("unchecked");
  return (
    <section className="cr-card cr-verify">
      <div className="cr-between">
        <div>
          <h2>Email addresses</h2>
          <p>{s.running
            ? s.waiting ? "Waiting a few minutes, then asking some servers a second time." : `Checking ${s.done.toLocaleString()} of ${s.of.toLocaleString()}. You can keep working.`
            : n("unchecked") ? `${people(n("unchecked"))} not checked yet. ColdReach asks each mail server directly, so it is free, has no limit and sends no email.`
            : `Everyone has been checked. Dead addresses are never emailed.`}</p>
          {s.error && <p className="danger">The check stopped early ({s.error}). Start it again to continue.</p>}
        </div>
        {s.running ? <button disabled={busy} onClick={() => act(() => ws("/verification", "DELETE"))}>Stop</button>
          : !!n("unchecked") && <button className="primary" disabled={busy || !s.available} title={s.available ? "" : "Not available in the demo"} onClick={() => start("unchecked")}>Verify {n("unchecked").toLocaleString()}</button>}
      </div>
      <div className="cr-stack" role="img" aria-label={Object.keys(CHECKS).map((k) => CHECKS[k][0] + " " + n(k)).join(", ")}>
        {Object.keys(CHECKS).filter(n).map((k) => <i key={k} className={k} style={{ flexGrow: n(k) }} />)}
      </div>
      <div className="cr-verdicts">
        {Object.keys(CHECKS).filter(n).map((k) => (
          <button key={k} aria-pressed={active === k} onClick={() => show(active === k ? "" : k)}><i className={k} />{CHECKS[k][0]} <b>{n(k).toLocaleString()}</b></button>
        ))}
      </div>
      {!!open && !s.running && (
        <details>
          <summary>Settle the {open.toLocaleString()} unconfirmed</summary>
          <p>Some providers, Outlook among them, refuse checks from home internet connections. Download those addresses, run them through any verifier, then add its results file here. It needs an email column and a status column.</p>
          <div className="cr-row">
            <button disabled={busy} onClick={download}>Download list</button>
            <button disabled={busy} onClick={() => file.current.click()}>Add results file</button>
            {!!n("unknown") && s.available && <button disabled={busy} onClick={() => start("unconfirmed")}>Try again here</button>}
            <input hidden ref={file} type="file" accept=".csv,text/csv" onChange={(e) => { upload(e.target.files[0]); e.target.value = ""; }} />
          </div>
        </details>
      )}
    </section>
  );
}
