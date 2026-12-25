import { Component, useEffect, useRef, useState } from "react";

// ── Messages and questions, in place of browser pop-ups ─────────────────────
const send = (name, detail) => window.dispatchEvent(new CustomEvent(name, { detail }));
export const notify = (text) => send("cr-toast", String(text));
export const openLaunch = (id) => send("cr-launch", id);
/** Resolves true/false, or the typed text when `input` is given (null if cancelled). */
export const ask = (text, options = {}) =>
  new Promise((done) => send("cr-ask", { text, done, ...options }));

export function Dialogs() {
  const [q, show] = useState(null),
    [value, type] = useState(""),
    [toast, tell] = useState(""),
    timer = useRef(),
    back = useRef();
  useEffect(() => {
    const onAsk = (e) => {
      back.current = document.activeElement;
      type(e.detail.input ?? "");
      show(e.detail);
    };
    const onToast = (e) => {
      clearTimeout(timer.current);
      tell(e.detail);
      timer.current = setTimeout(() => tell(""), 4500);
    };
    window.addEventListener("cr-ask", onAsk);
    window.addEventListener("cr-toast", onToast);
    return () => {
      window.removeEventListener("cr-ask", onAsk);
      window.removeEventListener("cr-toast", onToast);
    };
  }, []);
  const typed = q?.input !== undefined;
  const close = (ok) => {
    q.done(typed ? (ok ? value : null) : ok);
    show(null);
    back.current?.focus?.();
  };
  const danger = q && /delete|remove|disconnect|suppress/i.test(q.text);
  return (
    <>
      {q && (
        <div className="cr-overlay cr-ui cr-center" onMouseDown={() => close(false)}
          onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); close(false); } }}>
          <form className="cr-modal cr-ask" role="alertdialog" aria-modal="true" aria-label={q.text}
            onMouseDown={(e) => e.stopPropagation()} onSubmit={(e) => { e.preventDefault(); close(true); }}>
            <p>{q.text}</p>
            {typed && <input autoFocus value={value} onChange={(e) => type(e.target.value)} />}
            <div className="cr-row cr-end">
              <button type="button" onClick={() => close(false)}>Cancel</button>
              <button autoFocus={!typed} className={danger ? "primary destroy" : "primary"}>
                {q.yes || (danger ? "Yes, go ahead" : "Continue")}
              </button>
            </div>
          </form>
        </div>
      )}
      {toast && <div className="cr-toast" role="status" onClick={() => tell("")}>{toast}</div>}
    </>
  );
}

// ── Small shared pieces ──────────────────────────────────────────────────────
export const initials = (name) =>
  (name || "?").replace(/@.*/, "").split(/[\s._-]+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
export function Avatar({ name, big }) {
  return <span className={"cr-avatar" + (big ? " big" : "")} aria-hidden="true">{initials(name)}</span>;
}
export function Fit({ value }) {
  const level = value >= 75 ? "high" : value >= 55 ? "mid" : "low";
  return (
    <span className={"cr-fit " + level} title={"Fit " + value + " of 100"}>
      <i style={{ width: value + "%" }} /><b>{value}</b>
    </span>
  );
}
const TONES = {
  INTERESTED: "good", MEETING_BOOKED: "good", REFERRAL: "good", REPLIED: "info", CONTACTED: "info",
  NOT_NOW: "wait", OUT_OF_OFFICE: "wait", NEW: "", NOT_INTERESTED: "bad", OPTED_OUT: "bad", UNSUBSCRIBED: "bad",
  WRONG_PERSON: "bad", BOUNCED: "bad", DO_NOT_CONTACT: "bad",
};
export const Tag = ({ kind, children }) => <span className={"cr-tag " + (TONES[kind] ?? kind ?? "")}>{children}</span>;
export function Empty({ title, children, action, onAction }) {
  return (
    <div className="cr-empty">
      <h2>{title}</h2>
      <p>{children}</p>
      {action && <button className="primary" onClick={onAction}>{action}</button>}
    </div>
  );
}
export function ago(t) {
  if (!t) return "";
  const m = Math.max(0, Math.round((Date.now() - new Date(t)) / 60000));
  if (m < 1) return "now";
  if (m < 60) return m + "m";
  if (m < 1440) return Math.floor(m / 60) + "h";
  if (m < 10080) return Math.floor(m / 1440) + "d";
  return new Date(t).toLocaleDateString([], { month: "short", day: "numeric" });
}

// ── Markets Jace Haus works in ───────────────────────────────────────────────
export const MARKETS = [
  ["United Arab Emirates", "Asia/Dubai"], ["Saudi Arabia", "Asia/Riyadh"], ["Qatar", "Asia/Qatar"],
  ["United Kingdom", "Europe/London"], ["Europe (Paris)", "Europe/Paris"], ["Europe (Berlin)", "Europe/Berlin"],
  ["US Eastern", "America/New_York"], ["US Central", "America/Chicago"], ["US Mountain", "America/Denver"],
  ["US Pacific", "America/Los_Angeles"], ["Canada (Toronto)", "America/Toronto"], ["Brazil (São Paulo)", "America/Sao_Paulo"],
  ["Mexico City", "America/Mexico_City"], ["India", "Asia/Kolkata"], ["Singapore", "Asia/Singapore"],
  ["Australia (Sydney)", "Australia/Sydney"], ["UTC", "UTC"],
];
export const Zones = ({ current }) => (
  <>
    {current && !MARKETS.some(([, z]) => z === current) && <option value={current}>{current}</option>}
    {MARKETS.map(([label, z]) => <option key={z} value={z}>{label} · {z}</option>)}
  </>
);

/** Keeps one broken screen from blanking the whole app. */
export class Guard extends Component {
  state = { error: null };
  static getDerivedStateFromError(error) {
    return { error };
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="cr-app cr-ui cr-broken">
        <h1>This screen stopped working</h1>
        <p>Your data is safe. Scheduled work continues in the background.</p>
        <p><code>{String(this.state.error.message || this.state.error)}</code></p>
        <button className="primary" onClick={() => { window.location.hash = "#/Today"; window.location.reload(); }}>Reload ColdReach</button>
      </div>
    );
  }
}
