import { useEffect, useState } from "react";
import { api, ws } from "./api";
import { notify } from "./ui";

const WORDS = { block: "Must fix", confirm: "Needs your confirmation", warn: "Worth improving", ok: "Ready" };
const plural = (n, one, many = one + "s") => n.toLocaleString() + " " + (n === 1 ? one : many);

export default function Launch({ id, d, close, onLaunched }) {
  const [r, set] = useState(null), [error, fail] = useState(""), [ticked, tick] = useState({}), [busy, lock] = useState(false);
  const c = d.campaigns.find((x) => x.id === id);
  useEffect(() => { ws("/launch/" + id).then(set).catch((e) => fail(e.message)); }, [id]);
  const confirms = r?.checks.filter((x) => x.level === "confirm") || [];
  const clear = r?.ready && confirms.every((x) => ticked[x.title]);
  const order = ["block", "confirm", "warn", "ok"];
  async function launch() {
    lock(true);
    try {
      await api("PATCH", "/campaigns/" + id, { status: "ACTIVE" });
      notify(d.mode === "preview" ? "Campaign is active. Delivery is still off in Preview." : "Campaign is live");
      onLaunched(id);
    } catch (e) { notify(e.message); lock(false); }
  }
  return (
    <div className="cr-overlay cr-ui" onMouseDown={close}>
      <div className="cr-drawer cr-launch" role="dialog" aria-modal="true" aria-label="Launch check" onMouseDown={(e) => e.stopPropagation()}>
        <div className="cr-between"><h1>Launch check</h1><button autoFocus onClick={close}>Close</button></div>
        <p>{c?.name}</p>
        {error && <div className="cr-warning">{error}</div>}
        {!r && !error && <p>Reading every email as each person would get it…</p>}
        {r && (
          <>
            <div className="cr-forecast">
              <div><b>{r.forecast.people.toLocaleString()}</b><small>{"people at " + plural(r.forecast.firms, "firm")}</small></div>
              <div><b>{r.forecast.per_day}</b><small>new people a day</small></div>
              <div><b>{r.forecast.weeks || "–"}</b><small>weeks to reach most of them</small></div>
            </div>
            {r.forecast.largest_firm > 1 && (
              <p>Colleagues are contacted two weeks apart. Your largest firm has {r.forecast.largest_firm} people, so its last first email comes about {(r.forecast.largest_firm - 1) * 2} weeks after its first.</p>
            )}
            {order.map((level) => r.checks.filter((x) => x.level === level).map((x) => (
              <section key={x.title} className={"cr-check-row " + level}>
                <small>{WORDS[level]}</small>
                <h2>{x.title}</h2>
                {x.detail && <p>{x.detail}</p>}
                {!!x.items.length && <ul>{x.items.map((i) => <li key={i}>{i}</li>)}</ul>}
                {level === "confirm" && (
                  <label className="cr-check"><input type="checkbox" checked={!!ticked[x.title]} onChange={(e) => tick({ ...ticked, [x.title]: e.target.checked })} />
                    {x.title.startsWith("Results") ? "These results are real and I may share them" : "I have checked the rules for these people"}</label>
                )}
              </section>
            )))}
            <div className="cr-actions">
              <small>{!r.ready ? "Fix the items above first." : !clear ? "Confirm the items above to continue." : d.mode === "preview" ? "Nothing sends while ColdReach is in Preview." : "Emails start in the next sending window."}</small>
              <button className="primary" disabled={!clear || busy} onClick={launch}>Activate campaign</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
