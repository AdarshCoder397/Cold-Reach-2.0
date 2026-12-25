import { useEffect, useState } from "react";
import { ws } from "./api";
import { Heading, money } from "./Workspace";
import { Avatar, Fit, openLaunch, Tag } from "./ui";

const ANSWERED = ["REPLIED", "INTERESTED", "MEETING_BOOKED", "NOT_INTERESTED", "UNSUBSCRIBED", "OPTED_OUT", "WRONG_PERSON", "DO_NOT_CONTACT"];
const plural = (n, one, many = one + "s") => n + " " + (n === 1 ? one : many);
const VERB = { reply: "Reply", reminder: "Open", review: "Check", inbox: "Fix", launch: "Review" };

/** People at each point of a campaign, counted once each. */
export function progress(d, id) {
  const people = d.contacts.flatMap((p) => p.memberships.filter((m) => !id || m.campaign === id));
  const n = (f) => people.filter(f).length;
  return {
    all: people.length, reached: n((m) => m.status !== "NEW"), replied: n((m) => ANSWERED.includes(m.status)),
    positive: n((m) => ["INTERESTED", "MEETING_BOOKED"].includes(m.status)), meetings: n((m) => m.status === "MEETING_BOOKED"),
  };
}

export function Graph({ d }) {
  const peak = Math.max(1, ...d.series.flatMap((x) => [x.SENT || 0, x.REPLIED || 0]));
  const any = d.series.some((x) => x.SENT || x.REPLIED);
  return (
    <section className="cr-card">
      <div className="cr-between"><h2>Last 14 days</h2><div className="cr-legend"><i /> Sent <i /> Replies</div></div>
      {any ? (
        <div className="cr-plot" role="img" aria-label={`${d.series.reduce((v, x) => v + (x.SENT || 0), 0)} emails sent and ${d.series.reduce((v, x) => v + (x.REPLIED || 0), 0)} replies in 14 days`}>
          <span className="cr-peak">{peak}</span>
          {d.series.map((x, i) => (
            <div key={x.day} title={`${x.day}: ${x.SENT || 0} sent, ${x.REPLIED || 0} replies`}>
              <b style={{ height: ((x.SENT || 0) / peak) * 100 + "%" }} /><b style={{ height: ((x.REPLIED || 0) / peak) * 100 + "%" }} />
              <small>{i % 3 ? "" : new Date(x.day + "T12:00").toLocaleDateString([], { month: "short", day: "numeric" })}</small>
            </div>
          ))}
        </div>
      ) : <p>Sends and replies will chart here once a campaign is running.</p>}
    </section>
  );
}

export default function Today({ d, go, edit }) {
  const [more, show] = useState(false);
  const open = (a) => a.page === "Contact" ? edit(a.ref) : a.page === "Launch" ? openLaunch(a.ref) : go(a.page, a.ref);
  const [first, ...rest] = d.actions;
  const p = progress(d);
  const next = d.contacts.filter((x) => !x.suppressed && !x.hold && x.memberships.some((m) => m.status === "NEW")).sort((a, b) => b.fit - a.fit).slice(0, 5);
  const hour = +new Date().toLocaleTimeString("en-GB", { hour: "2-digit" }).slice(0, 2);
  return (
    <>
      <Heading title={hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening"}
        sub={new Date(d.today + "T12:00:00").toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" }) + " in " + d.zone.split("/").pop().replaceAll("_", " ")} />
      <section className="cr-hero">
        {first ? (
          <>
            <div>
              <small>{d.actions.length === 1 ? "One thing needs you" : plural(d.actions.length, "thing") + " need you. Start here"}</small>
              <h2>{first.title}</h2><p>{first.detail}</p>
              <button onClick={() => open(first)}>{first.kind === "launch" ? "Open launch check" : first.kind === "reply" ? "Read and reply" : VERB[first.kind]}</button>
            </div>
          </>
        ) : d.contacts.length ? (
          <div><small>All clear</small><h2>Nobody is waiting for you</h2><p>New replies and reminders will appear here first.</p></div>
        ) : (
          <div><small>Welcome</small><h2>Start with one market</h2><p>Create a campaign, import a list, and ColdReach will check it before anything goes out.</p>
            <button onClick={() => go("New")}>Create a campaign</button></div>
        )}
        <dl>
          {[["Reached", p.reached], ["Replied", p.replied], ["Interested", p.positive], ["Meetings", p.meetings]].map(([k, v]) => <div key={k}><dd>{v}</dd><dt>{k}</dt></div>)}
        </dl>
      </section>
      <div className="cr-split">
        <div>
          {!!rest.length && (
            <section className="cr-card">
              <h2>Then</h2>
              {rest.slice(0, more ? 100 : 6).map((a, i) => (
                <button className="cr-item cr-next" key={i} onClick={() => open(a)}>
                  <span><b>{a.title}</b><small>{a.detail}</small></span><em>{VERB[a.kind]}</em>
                </button>
              ))}
              {rest.length > 6 && !more && <button className="cr-link" onClick={() => show(true)}>Show all {rest.length}</button>}
            </section>
          )}
          <Graph d={d} />
        </div>
        <div>
          {d.campaigns.map((c) => {
            const x = progress(d, c.id);
            return (
              <button className="cr-card cr-campaign" key={c.id} onClick={() => go("Campaigns", c.id)}>
                <span className="cr-between"><b>{c.name}</b><Tag kind={c.status === "ACTIVE" ? "good" : ""}>{c.status[0] + c.status.slice(1).toLowerCase()}</Tag></span>
                <span className="cr-bar"><i style={{ width: (x.all ? (x.reached / x.all) * 100 : 0) + "%" }} /></span>
                <small>{x.reached} of {plural(x.all, "person", "people")} reached</small>
              </button>
            );
          })}
          {!!next.length && (
            <section className="cr-card">
              <h2>Best fits not yet contacted</h2>
              {next.map((x) => (
                <button className="cr-item" key={x.id} onClick={() => edit(x.id)}>
                  <span className="cr-row"><Avatar name={x.name || x.email} /><span><b>{x.name || x.email}</b><small>{x.company}</small></span></span><Fit value={x.fit} />
                </button>
              ))}
            </section>
          )}
        </div>
      </div>
    </>
  );
}

export function Results({ d, go }) {
  const p = progress(d);
  const won = d.contacts.filter((x) => x.stage === "Won"), open = d.contacts.filter((x) => !["Won", "Lost", "Prospect"].includes(x.stage));
  const sum = (rows) => money(rows.reduce((v, x) => v + x.value, 0));
  const funnel = [["In campaigns", p.all], ["Reached", p.reached], ["Replied", p.replied], ["Interested", p.positive], ["Meeting", p.meetings], ["Won", won.length]];
  return (
    <>
      <Heading title="Results" sub="Counted by person, so one keen reply is never counted twice" />
      <div className="cr-split">
        <section className="cr-card">
          <h2>From list to client</h2>
          <div className="cr-funnel">
            {funnel.map(([k, v], i) => (
              <div key={k}><span>{k}</span><div><i style={{ width: Math.max(v ? 1 : 0, (v / Math.max(1, p.all)) * 100) + "%" }} /></div><b>{v}</b>
                <small>{i > 1 && i < 5 && p.reached ? ((v / p.reached) * 100).toFixed(1) + "% of reached" : ""}</small></div>
            ))}
          </div>
        </section>
        <section className="cr-card">
          <h2>Deals</h2>
          <div className="cr-money"><b>{sum(open)}</b><small>open across {plural(open.length, "deal")}</small></div>
          <div className="cr-money"><b>{sum(won)}</b><small>won across {plural(won.length, "deal")}</small></div>
          <button onClick={() => go("Pipeline")}>Open pipeline</button>
        </section>
      </div>
      <Graph d={d} />
      {d.campaigns.map((c) => <Verdict key={c.id} c={c} />)}
      {!d.campaigns.length && <p>Create a campaign to compare messages.</p>}
    </>
  );
}

function Verdict({ c }) {
  const [r, set] = useState(null), [error, fail] = useState("");
  useEffect(() => { ws("/verdict/" + c.id).then(set).catch((e) => fail(e.message)); }, [c.id]);
  if (error) return <div className="cr-warning">{error}</div>;
  if (!r) return null;
  const top = Math.max(5, ...r.rows.map((x) => x.range[1]));
  const started = r.rows.some((x) => x.reached);
  return (
    <section className="cr-card">
      <h2>{c.name}</h2>
      <p>{r.text}</p>
      <div className="cr-scroll"><table>
        <thead><tr><th>Variant</th><th>Reached</th><th>Replied</th><th>Interested</th><th>Reply rate</th>{started && <th>Likely range</th>}</tr></thead>
        <tbody>{r.rows.map((x) => (
          <tr key={x.id}>
            <td><b>{x.name}</b> {r.winner === x.id && <Tag kind="good">Ahead</Tag>}</td><td>{x.reached}</td><td>{x.replies}</td><td>{x.positive}</td>
            <td>{x.reached ? x.rate + "%" : "–"}</td>
            {started && <td>{x.reached ? <span className="cr-range" title={`${x.range[0]}% to ${x.range[1]}%`}>
              <i style={{ left: (x.range[0] / top) * 100 + "%", width: ((x.range[1] - x.range[0]) / top) * 100 + "%" }} />
              <b style={{ left: (x.rate / top) * 100 + "%" }} /></span> : "–"}{x.reached ? <small>{x.range[0]}% to {x.range[1]}%</small> : null}</td>}
          </tr>
        ))}</tbody>
      </table></div>
    </section>
  );
}
