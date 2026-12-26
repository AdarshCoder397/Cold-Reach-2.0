"""The outreach desk: who fits, what is ready, what works and what to do next. Reads only."""
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy.orm import selectinload
from app.models import (Campaign, CampaignStatus, Conversation, Dispatch, EmailEvent, EmailEventType,
                        InboxCursor, Lead, LeadStatus, MessageDirection, Suppression)
from app.models.workspace import Contact
from app.services.campaign_engine import FirmLinks, firm_links, is_public, limits, utc
from app.services.reply_detector import detect_reply_intent, strip_reply_thread

POSITIVE = (LeadStatus.INTERESTED, LeadStatus.MEETING_BOOKED)
OFFERS = {"First workflow pilot": 799, "Full Operations Suite": 4200, "Monthly retainer": 999}


# ── Fit ──────────────────────────────────────────────────────────────────────

from app.services.verify import CATCH_ALL, INVALID, UNKNOWN, VALID, known

SENIORITY = (
    (30, "Owner or founder", r"\b(founder|owner|ceo|chief executive|president|principal|chairman)\b"),
    (25, "Senior leader", r"\b(director|partner|managing|executive|coo|cto|vp|vice president|head)\b"),
    (18, "Runs a team", r"\b(manager|lead|leader|supervisor)\b"),
    (8, "Works with buyers directly", r"\b(broker|agent|consultant|advisor|adviser)\b"),
)
PRIORITY = {"high": 25, "medium": 15, "explore": 5}


def fit(fields):
    """0-100 from facts already on the lead, with the reasons a person can check."""
    f = {k: str(v or "").strip() for k, v in (fields or {}).items()}
    total, why = 0, []

    def add(points, reason):
        nonlocal total
        total += points
        why.append([points, reason])

    for points, label, pattern in SENIORITY:
        if re.search(pattern, (f.get("decision_level", "") + " " + f.get("role", "")).lower()):
            add(points, label)
            break
    if points := PRIORITY.get(f.get("priority", "").lower()):
        add(points, f"{f['priority']} research priority")
    if f.get("fit"):
        add(5 if "search result" in f["fit"].lower() else 15, f["fit"])
    if f.get("evidence") or f.get("observation"):
        add(10, "Research on file")
    if f.get("personalization"):
        add(5, "Personal opener written")
    if f.get("bouncer_status", "").lower() == "deliverable":
        add(15, "Email address verified")
    return min(100, total), why


# ── Copy ─────────────────────────────────────────────────────────────────────

RESULT = r"\b(saved?|gained|brought|increased|doubled|tripled|cut|reduced|earned|closed|generated|won|grew)\b"
HEDGE = r"\b(example|model(s|ed)?|estimates?d?|illustrat\w+|would|could|scenario|sample|assum\w+)\b"
HYPE = r"\b(guarantee[ds]?|game.?chang\w+|revolutionary|skyrocket|10x|risk.free|act now|limited time|100%)\b"


def claims(text):
    """Sentences that state a measured result as fact, so someone can confirm they are true."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text)
            if re.search(r"\d", s) and re.search(RESULT, s, re.I) and not re.search(HEDGE, s, re.I)]


def rendered(lead):
    from app.services.email_sender import render_content
    steps = sorted(lead.sequence.steps, key=lambda s: s.step_number) if lead.sequence else []
    return [(s, *render_content(lead, s, s.step_number > 1)) for s in steps]


# ── Launch check ─────────────────────────────────────────────────────────────

def forecast(leads, c, now, links=None):
    """Sending days needed for first emails, allowing for limits and one person per firm."""
    per_day = limits(c)[False]
    links = links or FirmLinks((l.email, l.company) for l in leads)
    firms = Counter(links.key(l.email, l.company) or l.email for l in leads if l.status == LeadStatus.NEW)
    waiting, deepest = sum(firms.values()), max(firms.values(), default=0)
    days = math.ceil(waiting / per_day) if per_day else 0
    active = [d for d, on in (c.active_days or {}).items() if on] or ["x"] * 7
    return dict(people=waiting, firms=len(firms), per_day=per_day, sending_days=days,
                weeks=math.ceil(days / len(active)) if days else 0, largest_firm=deepest)


def domain_records(domain):
    """SPF and DMARC as published. DKIM needs a selector, so it is left to the mail provider."""
    import dns.resolver
    resolver = dns.resolver.Resolver()
    resolver.lifetime = 4

    def txt(name, start):
        try:
            for r in resolver.resolve(name, "TXT"):
                value = b"".join(r.strings).decode(errors="replace")
                if value.lower().startswith(start):
                    return value
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            return ""
        except Exception:
            return None
        return ""
    return dict(domain=domain, spf=txt(domain, "v=spf1"), dmarc=txt("_dmarc." + domain, "v=dmarc1"))


def launch_check(db, c):
    leads = db.query(Lead).options(selectinload(Lead.sequence)).filter_by(campaign_id=c.id, is_deleted=False).all()
    blocked = {e for (e,) in db.query(Suppression.email).filter_by(owner_id=c.owner_id)}
    contacts = {p.email: p for p in db.query(Contact).filter_by(owner=c.owner_id)}
    checks = []

    def check(level, title, detail="", items=()):
        checks.append(dict(level=level, title=title, detail=detail, items=list(items)[:6]))

    accounts = [x.email_account for x in c.email_accounts if x.is_active and x.email_account and x.email_account.is_active]
    if accounts:
        paused = [a.email for a in accounts if a.health_status == "PAUSED"]
        check("warn" if paused else "ok", f"{len(accounts)} inboxes assigned",
              f"{len(paused)} paused for poor results" if paused else "", paused)
        failing = [a.email for a in accounts if (cur := db.get(InboxCursor, a.id)) and cur.error]
        if failing:
            check("block", f"{len(failing)} inboxes cannot be checked for replies", "Fix the sign-in before sending.", failing)
        free = [a.email for a in accounts if is_public(a.email.rpartition("@")[2].lower())]
        if free:
            check("warn", f"{len(free)} of {len(accounts)} inboxes use a free address",
                  "Prospects see a personal address, not your company. Free accounts can also be limited for cold outreach. "
                  "Inboxes on a domain you own are safer.", free)
    else:
        check("block", "No inbox assigned", "Assign at least one inbox in campaign settings.")

    sequences = [s for s in c.sequences if s.steps]
    if not leads:
        check("block", "No leads yet", "Import people before launching.")
    if not sequences:
        check("block", "No emails written", "Add at least one sequence step.")

    blanks, long, asks, hype, texts = [], 0, 0, [], defaultdict(int)
    for lead in leads:
        if not lead.sequence and sequences:
            continue
        for step, subject, body in rendered(lead):
            if re.search(r"{{[^{}]+}}", subject + body) or not body.strip() or re.search(r"(?m)^(hi|hey|hello)\s*,", body, re.I):
                blanks.append(lead.email)
            for claim in claims(body):
                texts[claim] += 1
            if step.step_number == 1:
                words = len(re.sub(r"<[^>]+>", " ", body).split())
                long += words > 130
                asks += body.count("?") > 1
            hype += re.findall(HYPE, body, re.I)
    if leads and sequences:
        check("block" if blanks else "ok", f"{len(set(blanks))} people would get blank or unfilled text" if blanks
              else "Every email fills in correctly", items=sorted(set(blanks)))
        if texts:
            check("confirm", "Results stated as fact", "Confirm these happened for a real client who agreed to be named. "
                  "Otherwise rewrite them as an example.", sorted(texts, key=texts.get, reverse=True))
        if long or asks or hype:
            notes = [f"{long} first emails run past 130 words" if long else "", f"{asks} ask more than one question" if asks else "",
                     "Hype words: " + ", ".join(sorted({(h if isinstance(h, str) else h[0]).lower() for h in hype} - {""})) if hype else ""]
            check("warn", "Copy could be tighter", ". ".join(n for n in notes if n))

    fresh = [l for l in leads if l.status == LeadStatus.NEW and l.email.lower() not in blocked]
    links = firm_links(db, c.owner_id)
    if fresh:
        verdicts = known(db, c.owner_id)
        tally = Counter(verdicts.get(l.email.lower(), ("unchecked",))[0] for l in fresh)
        if tally["unchecked"]:
            check("warn", f"{tally['unchecked']} of {len(fresh)} addresses have not been checked",
                  "Verify them from Contacts first. Bounces can get your inboxes limited.")
        if tally[INVALID]:
            check("ok", f"{tally[INVALID]} dead addresses will be skipped", "Their mail servers say these mailboxes do not exist.")
        unsure = tally[CATCH_ALL] + tally[UNKNOWN]
        if unsure:
            check("warn", f"{unsure} addresses could not be confirmed",
                  f"{tally[CATCH_ALL]} are at firms whose server accepts any address, and {tally[UNKNOWN]} gave no clear answer. Some may bounce.")
        if tally[VALID] == len(fresh):
            check("ok", "All addresses verified")
        missing = sum(not (p := contacts.get(l.email.lower())) or not p.permission.strip() for l in fresh)
        check("confirm" if missing else "ok", f"{missing} people have no permission record" if missing
              else "Permission recorded for everyone",
              "Several countries, the UAE included, may require consent before marketing email. Take qualified advice." if missing else "")
        shared = Counter(links.key(l.email, l.company) or l.email for l in fresh)
        crowded = sum(n for n in shared.values() if n > 1)
        if crowded:
            check("ok", f"{crowded} people share a firm with someone else", "They will be contacted one at a time, 14 days apart.")
    return dict(checks=checks, ready=not any(x["level"] == "block" for x in checks),
                forecast=forecast(fresh, c, datetime.utcnow(), links))


# ── Variant results ──────────────────────────────────────────────────────────

def fisher(a, n, b, m):
    """Two-sided Fisher exact test: the chance of a gap this large if both really perform the same."""
    total, hits = n + m, a + b
    if not n or not m or hits in (0, total):
        return 1.0
    ways = lambda k: math.comb(n, k) * math.comb(m, hits - k)
    seen = ways(a)
    likely = sum(w for k in range(max(0, hits - m), min(n, hits) + 1) if (w := ways(k)) <= seen)
    return min(1.0, likely / math.comb(total, hits))


def interval(hits, n):
    """95% Wilson range for a rate, in percent."""
    if not n:
        return [0, 0]
    z, p = 1.96, hits / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(100 * max(0, mid - half) / (1 + z * z / n), 1), round(100 * min(1, mid + half) / (1 + z * z / n), 1)]


ENOUGH = 50


def verdict(db, c):
    """Compare variants by people, not emails: one person who replies twice counts once."""
    reached, answered = defaultdict(set), defaultdict(set)
    positive = Counter()
    for kind, lead_id, seq, status in db.query(EmailEvent.event_type, Lead.id, Lead.sequence_id, Lead.status).join(
            Lead, Lead.id == EmailEvent.lead_id).filter(EmailEvent.campaign_id == c.id):
        if kind == EmailEventType.SENT:
            reached[seq].add(lead_id)
        elif kind == EmailEventType.REPLIED and status != LeadStatus.OUT_OF_OFFICE and lead_id not in answered[seq]:
            answered[seq].add(lead_id)
            positive[seq] += status in POSITIVE
    rows = [dict(id=s.id, name=s.name, reached=len(reached[s.id]), replies=len(answered[s.id]), positive=positive[s.id],
                 rate=round(100 * len(answered[s.id]) / len(reached[s.id]), 1) if reached[s.id] else 0,
                 range=interval(len(answered[s.id]), len(reached[s.id]))) for s in c.sequences if s.steps]
    ranked = sorted(rows, key=lambda r: -r["rate"])
    lead_id = None
    if len(rows) < 2:
        text = "Add a second variant to compare messages."
    elif min(r["reached"] for r in rows) < ENOUGH:
        text = f"Not enough data yet. Wait until every variant has reached {ENOUGH} people; the lowest is at {min(r['reached'] for r in rows)}."
    else:
        best, rest = ranked[0], ranked[1:]
        chance = max(fisher(best["replies"], best["reached"], r["replies"], r["reached"]) for r in rest) * len(rest)
        if chance < .05:
            lead_id, text = best["id"], f"{best['name']} gets more replies than every other variant, and the gap is unlikely to be luck."
        else:
            text = "No clear winner. The differences so far could easily be chance."
    return dict(rows=rows, text=text, winner=lead_id)


# ── Inbox help ───────────────────────────────────────────────────────────────

LABELS = {"INTERESTED": "Interested", "MEETING_BOOKED": "Meeting", "NOT_NOW": "Not now", "REFERRAL": "Referral",
          "OUT_OF_OFFICE": "Away", "NOT_INTERESTED": "Not interested", "OPTED_OUT": "Opted out",
          "WRONG_PERSON": "Wrong person", "REPLIED": "Needs reading"}
# Lower comes first on the desk.
URGENCY = {"MEETING_BOOKED": 0, "INTERESTED": 1, "REFERRAL": 2, "REPLIED": 3, "NOT_NOW": 5, "OUT_OF_OFFICE": 7,
           "WRONG_PERSON": 8, "NOT_INTERESTED": 9, "OPTED_OUT": 9}


def last_words(conv):
    """The newest message, the newest one from them, and our email before it."""
    msgs = sorted(conv.messages, key=lambda m: (m.timestamp, m.id))
    inbound = next((m for m in reversed(msgs) if m.direction == MessageDirection.INBOUND), None)
    ours = next((m for m in reversed(msgs) if m.direction == MessageDirection.OUTBOUND
                 and inbound and m.timestamp <= inbound.timestamp), None)
    return (msgs[-1] if msgs else None), inbound, ours


def triage(conv):
    last, inbound, ours = last_words(conv)
    if not inbound:
        return None
    lead = conv.lead
    yours = lead and lead.status_changed_by == "user" and lead.status_changed_at and lead.status_changed_at > inbound.timestamp
    decided = {"DO_NOT_CONTACT": "OPTED_OUT", "UNSUBSCRIBED": "OPTED_OUT", "BOUNCED": "WRONG_PERSON"}.get(
        lead.status.value, lead.status.value) if lead else None
    if lead and lead.status == LeadStatus.BOUNCED:
        intent = "WRONG_PERSON"
    elif yours and decided in LABELS:
        # Your own decision stands until they write again.
        intent = decided
    else:
        intent = detect_reply_intent(inbound.subject or "", inbound.body or "", ours.body if ours else "")[0]
    return dict(intent=intent, label=LABELS[intent], waiting=last.direction == MessageDirection.INBOUND
                and URGENCY[intent] < 7, text=strip_reply_thread(inbound.body or "") or (inbound.body or ""))


def conversations(db, owner):
    due = {p.email: (p.id, p.due) for p in db.query(Contact).filter_by(owner=owner)}
    out = []
    for conv in db.query(Conversation).options(selectinload(Conversation.messages), selectinload(Conversation.lead)).join(
            Campaign, Campaign.id == Conversation.campaign_id).filter(Campaign.owner_id == owner):
        t, l = triage(conv), conv.lead
        if not t or not l:
            continue
        contact, day = due.get(l.email.lower(), (None, ""))
        out.append(dict(id=conv.id, lead=l.id, contact=contact, campaign=conv.campaign_id, email=l.email, company=l.company or "",
                        name=" ".join(filter(None, [l.first_name, l.last_name])) or l.email, status=l.status.value,
                        unread=conv.has_unread, at=utc(conv.last_message_at).isoformat() + "Z" if conv.last_message_at else None,
                        due=day, **t))
    return sorted(out, key=lambda x: x["at"] or "", reverse=True)


def next_days(zone):
    """The next two weekdays by name, where the prospect is."""
    day, found = datetime.now(ZoneInfo(zone)).date(), []
    while len(found) < 2:
        day += timedelta(days=1)
        if day.weekday() < 5:
            found.append(day.strftime("%A"))
    return found


def suggestions(conv):
    """Starting points signed with the user's own name. A person always edits and sends."""
    t, l = triage(conv), conv.lead
    if not t or t["intent"] in ("OPTED_OUT", "NOT_INTERESTED", "WRONG_PERSON", "OUT_OF_OFFICE"):
        return []
    text, (a, b) = t["text"].lower(), next_days(l.campaign.timezone)
    me = (l.campaign.owner.full_name or "").strip()
    sign = f"\n\n{me}" if me else ""
    pool = {
        "Answer the price": (r"\b(price|pricing|cost|costs|how much|rates|fees|expensive|budget)\b",
            "It depends on what you need. Which part would help you most right now? I’ll send you an exact price for that."),
        "They have a CRM": (r"\b(crm|system|software|in.?house|hubspot|salesforce|follow up boss|gohighlevel|ghl|already (have|use))\b",
            "Good to know. Which part does it handle today when a buyer asks about a home after hours?"),
        "Explain how it works": (r"\bhow (does|would|do|will)\b|\bwhat (is|do|does)\b|\bdetails\b|\bmore info",
            "A buyer sends an enquiry, gets a reply about that property within moments, and your agent gets an alert with the "
            "details. You approve the wording first and can pause it at any time.\n\nWant me to send a sample reply and agent alert?"),
        "Offer a time": (r"\b(call|talk|chat|meet|demo|show|interested|yes|sure|keen)\b",
            f"Thanks for getting back to me. Would {a} or {b} work for 15 minutes? I’ll show you a sample enquiry, the reply it "
            "triggers and the note your agent sees."),
        "Say where you found them": (r"\b(how|where) did you|who is this|who are you",
            ("Fair question. " + (f"I’m {me}. " if me else "") + "I found your work details while researching companies like yours. "
            "If you’d rather not hear from me, tell me and I’ll remove you.")),
    }
    if t["intent"] == "NOT_NOW":
        return [dict(title="Leave the door open", body=f"Hi {l.first_name or 'there'},\n\nNo problem, thanks for telling me. I’ll check back when "
                     "the timing suits you better." + sign)]
    if t["intent"] == "REFERRAL":
        pool = {"Thank them": ("", "Thanks for pointing me in the right direction. Is it alright if I mention your name when I write to them?")}
    if t["intent"] == "MEETING_BOOKED":
        pool = {"Confirm the meeting": ("", "Great, I’ll send the invite. Is there one type of enquiry you’d like me to show you?")}
    hits = [(k, v[1]) for k, v in pool.items() if re.search(v[0], text)]
    for k in ("Offer a time", "Explain how it works"):
        if len(hits) < 2 and k in pool and k not in dict(hits):
            hits.append((k, pool[k][1]))
    return [dict(title=k, body=f"Hi {l.first_name or 'there'},\n\n{v}{sign}") for k, v in hits[:3]]


# ── What to do next ──────────────────────────────────────────────────────────

def next_actions(db, owner, today, talks=None):
    talks = conversations(db, owner) if talks is None else talks
    out = []

    def add(rank, kind, title, detail, page, ref=None):
        out.append(dict(rank=rank, kind=kind, title=title, detail=detail, page=page, ref=ref))

    for t in talks:
        if t["waiting"] and not (t["due"] and t["due"] > today):
            add(URGENCY[t["intent"]], "reply", f"Reply to {t['name']}" + (f" at {t['company']}" if t["company"] else ""),
                f"{t['label']}: “{' '.join(t['text'].split())[:140]}”", "Inbox", t["id"])
    hidden = {e for (e,) in db.query(Suppression.email).filter_by(owner_id=owner)}
    for p in db.query(Contact).filter(Contact.owner == owner, Contact.due != "", Contact.due <= today):
        if p.email not in hidden and p.stage not in ("Won", "Lost"):
            add(4, "reminder", f"Follow up with {p.name or p.email}", (p.company + " · " if p.company else "") + "due " + p.due, "Contact", p.id)
    unsure = db.query(Dispatch).filter_by(owner_id=owner, state="REVIEW").count()
    if unsure:
        add(2, "review", f"Check {unsure} sends that may not have gone out", "Look in the Sent folder before trying again.", "System")
    for c in db.query(Campaign).filter_by(owner_id=owner):
        for x in c.email_accounts:
            cur = db.get(InboxCursor, x.email_account_id)
            if x.is_active and cur and cur.error:
                add(1, "inbox", f"Reconnect {x.email_account.email}", "Replies here are not being read.", "Accounts")
        if c.status == CampaignStatus.DRAFT and c.leads:
            add(6, "launch", f"Review the launch check for {c.name}", f"{len(c.leads)} people are waiting in this draft.", "Launch", c.id)
    return sorted(out, key=lambda x: x["rank"])
