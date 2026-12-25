"""
Reply detection via IMAP.
Runs every 5 minutes. Checks all connected inboxes for replies from campaign leads.

When a reply is found:
  1. Auto-detect the reply intent (OOO, not interested, interested, meeting booked etc.)
  2. Set lead status accordingly
  3. Hold all further automated contact on reply, including out-of-office messages.
  4. Store reply in master inbox
"""
import imaplib
import email
import logging
import re
import html
from html.parser import HTMLParser
from datetime import date, datetime, timedelta
from email.header import decode_header
from typing import Optional, Tuple
from sqlalchemy.orm import Session

from app.models import (
    Lead, LeadStatus, EmailAccount, Conversation,
    Message, MessageDirection, EmailEvent, EmailEventType, SequenceStep
)
from app.services.campaign_engine import cancel_pending_emails_for_lead

logger = logging.getLogger(__name__)


# ── Intent detection keywords ─────────────────────────────────────────────────

_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_DAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"

OPT_OUT_PATTERNS = [
    r"^\W*stop\W*$",
    r"\bunsubscribe\b",
    r"\bopt(ing)?[ -]?out\b",
    r"\bremove (me|us|my|this|our)\b",
    r"\btake (me|us) off\b",
    # "Don't contact me", but not "we don't contact leads fast enough".
    r"\b(do not|don'?t|never) (contact|e-?mail|message|write to) (me|us|this|again)\b",
    r"(^|[.!?,;]\s*|\bplease )(do not|don'?t|never) (contact|e-?mail|message)\b",
    r"\bremove\W*$",
    r"\b(this is|marked? (this |you )?as|report(ed|ing)? (this |you )?(as|for)) spam\b|\bi('ll| will) report\b",
    r"\bstop (e-?mailing|contacting|messaging|sending|writing)\b",
]

# Automatic replies announce themselves in the subject; people rarely do.
OOO_SUBJECT = r"out of (the )?office|auto(matic)?[- ]?(reply|response)|\bvacation\b|\bannual leave\b"
OOO_PATTERNS = [
    r"out of (the )?office",
    r"\bon (vacation|(annual |maternity |paternity |parental |sick )?leave|holiday|pto)\b",
    r"\baway (from|until|till)\b",
    r"\b(i'?m|i am) (currently )?away\b",
    r"\bback (in the office|at work)\b",
    rf"\b(be back|return(ing)?) (on |from )?({_DAYS}|{_MONTHS}|\d)",
    r"\bauto(matic)?[- ]?(reply|response)\b",
    r"\bcurrently unavailable\b",
]

NOT_NOW_PATTERNS = [
    r"\bnot (a |the )?(good|right|best|great) time\b",
    r"\bnot (right now|now|at the moment|at this time|just yet|yet)\b",
    r"\b(good|fine|set) for now\b",
    r"\b(maybe|perhaps|try|ping|contact|email|message|reach out|check|circle back|come back)\b[^.?!\n]{0,30}\b(later|again|next (week|month|quarter|year)|in (a few|a couple|\d+|" + _MONTHS + r"))\b",
    r"\bcircle back\b",
]

NOT_INTERESTED_PATTERNS = [
    r"\b(not|no longer|isn'?t|aren'?t) (really |currently )?(interested|looking|in the market)\b",
    r"\bno,? (thanks|thank you|thx)\b",
    r"^\W*(no|nope|pass)\W*$",
    r"\bnot (for (us|me)|a (good )?fit|a match|needed|required)\b",
    r"\b(we'?re|we are|i'?m|i am) (all set|good|fine|sorted)\s*([.,!]|$|thanks|thank you|as we are)",
    r"\b(no need|don'?t need|do not need)\b",
]

# Leaving a company or reaching the wrong inbox makes this address useless.
WRONG_PERSON_PATTERNS = [
    r"\bwrong (person|address|e-?mail|contact)\b",
    r"\b(i'?m|i am|is) no longer (at|with|in|working)\b",
    r"\b(have|has|'ve) left the (company|business|firm)\b",
    r"\bnot my (department|team)\b",
]

# A pointer to a colleague is a warm lead, not a dead one.
REFERRAL_PATTERNS = [
    r"\b(speak|talk|write|reach out) (to|with) (my|our) (\w+ )?(colleague|partner|manager|director|team|assistant|boss|broker)",
    r"\b(contact|e-?mail|try) (my|our) (\w+ )?(colleague|partner|manager|director|assistant|boss|broker)",
    r"\bcontact .{2,60} instead\b",
    r"\bnot the right (person|contact)\b",
    r"\b(he|she|they) (handles?|manages?|looks? after|is in charge)\b",
    r"\b(forwarded|passed) (this|your|it)\b",
]

# Booked means agreed. Asking for a call is interest, and still needs a time.
MEETING_PATTERNS = [
    r"\bsend (me |us |over |through )*(the |an? )?(calendar )?invit",
    r"\b(meeting|call|demo|invite) (is |has been )?(confirmed|booked|scheduled|accepted)\b",
    r"\bi(('| ha)ve)? (just )?(booked|scheduled|accepted)\b",
    rf"\b(see|speak to|talk to) you (then|on ({_DAYS})|tomorrow|{_DAYS})\b",
    rf"\blet'?s (do|say|meet|speak|talk)( on)? (tomorrow|{_DAYS})\b",
    r"\blooking forward to (our|the) (call|meeting|demo|chat)\b",
]

INTERESTED_PATTERNS = [
    r"^\W*(yes|yeah|yep|sure|ok|okay|absolutely|definitely|go ahead|please do)\b[^?]{0,40}$",
    r"\b(sounds|looks|seems) (good|great|interesting|promising|useful)\b",
    r"\b(i'?m|i am|we'?re|we are) (very |quite |definitely )?(interested|keen|open|happy|glad)\b",
    r"\b(very|quite) (keen|interested)\b",
    r"\btell me more\b|\bmore (info|information|details)\b",
    r"\b(can|could|shall) (you|we|i) (please )?(schedule|set up|arrange|book|call|show|send|share|speak|talk|meet)\b",
    r"\b(let'?s|let us) (talk|chat|connect|discuss|meet|do it|speak)\b",
    r"\b(i'?d|we'?d|i would|we would) (like|love|want) to\b",
    r"^\W*interested\b",
    r"\b(send|e-?mail|whatsapp) (me|us|it|over|through|the|a|your)\b",
    r"\b(send|share|forward)\b.{0,30}\b(details|info|information|portfolio|profile|sample|samples|demo|deck|brochure|examples?)\b",
    r"\bhow (does|would|do|will) (it|this|that|you)\b",
    r"\b(stop by|drop by|come (by|to|over)|visit) (at )?(our|my|the) office\b",
    r"\b(price|prices|pricing|how much|cost|costs|rates|fees)\b",
    r"\b(call|ring|whatsapp) me\b",
    r"\bwhen (are you|can we|can you|is a good time)\b",
    r"\b(free|available) (for a |to )?(call|chat|talk|meet)\b",
]

# Asking where the address came from deserves a personal answer, never a sales label.
SOURCE_PATTERNS = [r"\b(how|where) did you (get|find) (my|our|this)\b"]


class HTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.reset()
        self.convert_charrefs = True
        self.result = []

    def handle_starttag(self, tag, attrs):
        if tag in ('p', 'br', 'div', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li'):
            self.result.append('\n')

    def handle_endtag(self, tag):
        if tag in ('p', 'div', 'tr', 'li'):
            self.result.append('\n')

    def handle_data(self, data):
        self.result.append(data)

    def get_text(self) -> str:
        text = ''.join(self.result)
        text = html.unescape(text)
        lines = [line.strip() for line in text.splitlines()]
        cleaned_lines = []
        for line in lines:
            if line:
                cleaned_lines.append(line)
            elif cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
        return '\n'.join(cleaned_lines).strip()


def clean_html(html_content: str) -> str:
    try:
        extractor = HTMLTextExtractor()
        extractor.feed(html_content)
        return extractor.get_text()
    except Exception:
        import re
        text = re.sub(r'<[^>]+>', ' ', html_content)
        return html.unescape(text).strip()


_SIGN_OFF = r"(many |kind |best |warm |with )*(thanks|thank you|thx|regards|best|cheers|sincerely|warmly)( (&|and) regards)?"
_QUOTE_INTRO = r"^(on|em|el|le|am|في)\b.{4,200}(wrote|escreveu|escribió|a écrit|schrieb|كتب)\s*:?\s*$"
_HEADER = r"^\*?(from|de|von|من)\s*:\*?\s"
_HEADER_NEXT = r"^\*?(sent|date|to|subject|cc|enviad[ao]|para|assunto|data)\s*:"


def _is_signature(tail) -> bool:
    """True when the lines after a sign-off look like a name block rather than more message."""
    tail = [x.strip() for x in tail if x.strip()]
    if not tail:
        return True
    return (len(tail) <= 10 and len(tail[0].split()) <= 4 and tail[0][-1] not in "?.!:"
            and not any("?" in x and "http" not in x for x in tail))


def strip_reply_thread(body: str) -> str:
    """The person's own words: quoted history and signature removed, everything else kept."""
    lines = (body or "").splitlines()
    kept = []
    for i, line in enumerate(lines):
        text = line.strip()
        joined = " ".join(x.strip() for x in lines[i:i + 3] if x.strip())
        if text.startswith(">") or re.match(r"^(-{2,}|_{4,}|-+\s*original message\s*-+)$", text, re.I):
            break
        if re.match(_QUOTE_INTRO, text, re.I) or (
                re.match(r"^on\b.*\d", text, re.I) and re.match(_QUOTE_INTRO, joined.split(":>")[0].split(": >")[0] + (
                    ":" if ": >" in joined else ""), re.I)):
            break
        if re.match(_HEADER, text, re.I) and any(re.match(_HEADER_NEXT, x.strip(), re.I) for x in lines[i + 1:i + 5]):
            break
        if any(x.strip() for x in kept):
            if re.match(rf"^{_SIGN_OFF}[\s,.!]*$", text, re.I) and _is_signature(lines[i + 1:]):
                break
            if re.match(rf"^{_SIGN_OFF},\s*\w+( \w+)?\.?$", text, re.I) and _is_signature(lines[i + 1:]):
                break
        kept.append(line)
    return "\n".join(kept).strip()


def _menu_answer(text: str, sent: str) -> Optional[str]:
    """Read "2" or "Option 2" against the numbered choices in the email they are answering."""
    choices = dict(re.findall(r"(?m)^\s*(\d)[.)]\s+(.+)$", sent or ""))
    picked = re.match(r"^\W*(?:option |number |no\.? ?|#)?(\d)\b(?![:/%]|\s*(am|pm)\b)", text.strip(), re.I)
    if not picked or picked.group(1) not in choices:
        return None
    declined = re.search(r"\b(neither|none|no thanks|not now|not interested)\b", choices[picked.group(1)], re.I)
    return "NOT_INTERESTED" if declined else "INTERESTED"


def detect_reply_intent(subject: str, body: str, sent: str = "") -> Tuple[str, float]:
    """
    Return (intent, confidence). Only the person's own words count: the subject is ours,
    so it is used solely to spot automatic replies. `sent` is the email being answered.
    """
    text = strip_reply_thread(body).lower().replace("’", "'")

    def has(patterns):
        return any(re.search(p, text, re.M) for p in patterns)

    # Mail apps send the unsubscribe button as a message with only this subject.
    if has(OPT_OUT_PATTERNS) or re.match(r"^\W*(unsubscribe|stop|remove me)\W*$", subject or "", re.I):
        return "OPTED_OUT", 0.95
    if re.search(OOO_SUBJECT, subject or "", re.I) or has(OOO_PATTERNS):
        return "OUT_OF_OFFICE", 0.9
    if picked := _menu_answer(text, sent):
        return picked, 0.95
    if has(SOURCE_PATTERNS):
        return "REPLIED", 0.5
    for intent, patterns, confidence in (
        ("WRONG_PERSON", WRONG_PERSON_PATTERNS, 0.85),
        ("NOT_NOW", NOT_NOW_PATTERNS, 0.8),
        ("NOT_INTERESTED", NOT_INTERESTED_PATTERNS, 0.85),
        ("REFERRAL", REFERRAL_PATTERNS, 0.8),
        ("MEETING_BOOKED", MEETING_PATTERNS, 0.85),
        ("INTERESTED", INTERESTED_PATTERNS, 0.75),
    ):
        if has(patterns):
            return intent, confidence
    return "REPLIED", 0.5


def return_date(text: str, today: date) -> date:
    """When to come back to someone who said "not now" or is away. A bare month means its first Monday;
    weekends move to Monday."""
    text = text.lower()
    names = _MONTHS.split("|")
    found = None
    hit = (re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({_MONTHS})\b", text)
           or re.search(rf"\b({_MONTHS}) (\d{{1,2}})(?:st|nd|rd|th)?\b", text))
    if hit:
        day, month = hit.groups() if hit.group(1).isdigit() else hit.groups()[::-1]
        month = names.index(month) + 1
        try:
            found = date(today.year, month, int(day))
            if found < today:
                found = date(today.year + 1, month, int(day))
        except ValueError:
            pass
    elif hit := re.search(rf"\b(?:in|until|till|after|from|during) ({_MONTHS})\b", text):
        month = names.index(hit.group(1)) + 1
        found = date(today.year + (month <= today.month), month, 1)
        found += timedelta(days=-found.weekday() % 7)
    elif "next year" in text:
        found = date(today.year + 1, 1, 1)
        found += timedelta(days=-found.weekday() % 7)
    elif "next quarter" in text:
        month = (today.month - 1) // 3 * 3 + 4
        found = date(today.year + (month > 12), (month - 1) % 12 + 1, 1)
        found += timedelta(days=-found.weekday() % 7)
    elif "next month" in text:
        found = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
        found += timedelta(days=-found.weekday() % 7)
    elif "next week" in text:
        found = today + timedelta(days=7)
    found = found or today + timedelta(days=31)
    return found + timedelta(days=max(0, 7 - found.weekday()) if found.weekday() > 4 else 0)


def _map_intent_to_status(intent: str) -> LeadStatus:
    mapping = {
        "OUT_OF_OFFICE":  LeadStatus.OUT_OF_OFFICE,
        "MEETING_BOOKED": LeadStatus.MEETING_BOOKED,
        "INTERESTED":     LeadStatus.INTERESTED,
        "WRONG_PERSON":   LeadStatus.WRONG_PERSON,
        "NOT_INTERESTED": LeadStatus.NOT_INTERESTED,
        "OPTED_OUT":      LeadStatus.UNSUBSCRIBED,
        # Still open conversations: a person decides what happens next.
        "NOT_NOW":        LeadStatus.REPLIED,
        "REFERRAL":       LeadStatus.REPLIED,
        "REPLIED":        LeadStatus.REPLIED,
    }
    return mapping.get(intent, LeadStatus.REPLIED)


# ── Main IMAP checker ─────────────────────────────────────────────────────────

from app.models import InboxCursor, Campaign
from app.services.safety import suppress, BLOCKED
from email.utils import parseaddr, parsedate_to_datetime
from sqlalchemy import func
from app.services.campaign_engine import utc
import hashlib
import ssl


def check_all_inboxes_for_replies(db):
    for account in db.query(EmailAccount).filter_by(is_active=True).all():
        try:
            _check_inbox(db, account)
        except Exception as exc:
            db.rollback()
            cursor = db.get(InboxCursor, account.id) or InboxCursor(account_id=account.id)
            cursor.error = type(exc).__name__ + ": inbox check failed"
            db.add(cursor)
            db.commit()
            logger.warning("Inbox %s unavailable: %s", account.id, type(exc).__name__)


def login_imap(db, account):
    from app.core.encryption import decrypt_password
    from app.services.email_sender import get_fresh_oauth_token
    if not account.imap_use_ssl or not account.imap_host:
        raise ValueError("Secure IMAP required")
    mail = imaplib.IMAP4_SSL(account.imap_host, account.imap_port, timeout=20,
                             ssl_context=ssl.create_default_context())
    try:
        if account.provider in ('google', 'microsoft') and account.oauth_token:
            token = get_fresh_oauth_token(db, account)
            mail.authenticate('XOAUTH2', lambda _: f"user={account.smtp_username}\x01auth=Bearer {token}\x01\x01".encode())
        else:
            mail.login(account.smtp_username, decrypt_password(account.smtp_password_encrypted))
        if mail.select("INBOX", readonly=True)[0] != "OK":
            raise ValueError("IMAP inbox unavailable")
        return mail
    except Exception:
        mail.shutdown()
        raise


def _check_inbox(db, account):
    mail = login_imap(db, account)
    try:
        cursor = db.get(InboxCursor, account.id) or InboxCursor(account_id=account.id, uid=0)
        db.add(cursor)
        validity = str(mail.response("UIDVALIDITY")[1][0])
        if validity != cursor.validity:
            cursor.uid, cursor.validity = 0, validity
        if cursor.uid:
            query = f"UID {cursor.uid + 1}:*"
        else:
            first = db.query(func.min(EmailEvent.timestamp)).filter_by(
                email_account_id=account.id, event_type=EmailEventType.SENT).scalar()
            since = (first or datetime.utcnow()) - timedelta(days=1)
            query = 'SINCE "' + since.strftime("%d-%b-%Y") + '"'
        status, data = mail.uid("search", None, query)
        if status != "OK":
            raise ValueError("Search failed")
        for uid in sorted(map(int, data[0].split())):
            if uid <= cursor.uid:
                continue
            status, parts = mail.uid("fetch", str(uid), "(BODY.PEEK[])")
            if status != 'OK' or not parts or not isinstance(parts[0], tuple):
                raise ValueError("Incomplete fetch")
            process_message(db, account, parts[0][1])
            cursor.uid = uid
            db.commit()
        cursor.checked, cursor.error = datetime.utcnow(), None
        db.commit()
    finally:
        mail.logout()


def process_message(db, account, raw):
    msg = email.message_from_bytes(raw)
    addr = parseaddr(msg.get("From", ""))[1].lower()
    subject = _decode_header_value(msg.get("Subject", ""))
    body = _extract_body(msg)
    mid = msg.get("Message-ID") or hashlib.sha256(raw).hexdigest()
    bounce = (addr.split("@")[0] in {"mailer-daemon", "postmaster"} or
              any(p.get_content_type() == "message/delivery-status" for p in msg.walk()))
    refs = re.findall(r'<[^>]+>', ' '.join([msg.get('References',''), msg.get('In-Reply-To','')]))
    if bounce:
        failed = msg.get("X-Failed-Recipients", "")
        for part in msg.walk():
            if part.get_content_type() == "message/delivery-status":
                for item in part.get_payload():
                    if item.get("Action", "failed").lower() == "failed":
                        failed += " " + item.get("Final-Recipient", "").split(";")[-1]
        targets = re.findall(r'[\w.+-]+@[\w.-]+[\w]', failed.lower())
        if not targets:
            targets = re.findall(r'(?im)^<?([\w.+-]+@[\w.-]+[\w])>?:?\s*(?:\n|:|was rejected)', body.lower())
    else:
        targets = [addr]
    for target in set(targets):
        q = db.query(Lead).join(Campaign).join(EmailEvent, EmailEvent.lead_id == Lead.id).filter(
            Campaign.owner_id == account.owner_id, EmailEvent.email_account_id == account.id,
            EmailEvent.event_type == EmailEventType.SENT, func.lower(Lead.email) == target)
        lead = q.filter(EmailEvent.message_id.in_(refs)).first() if refs else None
        if not lead:
            lead = q.order_by(EmailEvent.timestamp.desc()).first()
        if not lead:
            continue
        if db.query(Message).join(Conversation).filter(Conversation.lead_id == lead.id, Message.message_id == mid).first():
            continue
        try:
            first_sent = db.query(func.min(EmailEvent.timestamp)).filter_by(
                lead_id=lead.id, event_type=EmailEventType.SENT, email_account_id=account.id).scalar()
            if first_sent and not refs and utc(parsedate_to_datetime(msg['Date'])) < utc(first_sent) - timedelta(minutes=5):
                continue
        except (TypeError, ValueError, AttributeError):
            pass
        answered = _answered_event(db, lead, account, refs)
        step = db.get(SequenceStep, answered.sequence_step_id) if answered and answered.sequence_step_id else None
        intent, _ = detect_reply_intent(subject, body, step.body if step else "")
        status = _map_intent_to_status(intent)
        if bounce:
            status = LeadStatus.BOUNCED
            account.bounces_this_week += 1
        if status in BLOCKED:
            suppress(db, account.owner_id, target, status)
        if lead.status not in BLOCKED:
            lead.status = status
        lead.status_changed_at = datetime.utcnow()
        lead.status_changed_by = "auto"
        if not bounce:
            lead.replied_at = datetime.utcnow()
        cancel_pending_emails_for_lead(db, lead.id, "bounce" if bounce else "reply")
        from app.services.workspace import on_reply
        on_reply(db, lead, status)
        if not bounce and intent in ("NOT_NOW", "OUT_OF_OFFICE"):
            from app.services.workspace import come_back
            come_back(db, lead, intent, return_date(strip_reply_thread(body), date.today()))
        _log_event(db, lead, account, EmailEventType.BOUNCED if bounce else EmailEventType.REPLIED,
                   answered.sequence_step_id if answered else None)
        _store_message_if_new(db, lead, subject, body, mid)
        db.flush()


def _answered_event(db, lead, account, refs):
    """The sent email this message responds to: the one it references, else the latest."""
    sent = db.query(EmailEvent).filter_by(lead_id=lead.id, email_account_id=account.id,
                                          event_type=EmailEventType.SENT)
    exact = sent.filter(EmailEvent.message_id.in_(refs)).first() if refs else None
    return exact or sent.order_by(EmailEvent.timestamp.desc()).first()


def _log_event(db, lead, account, event_type, step_id=None):
    event = EmailEvent(
        sequence_step_id=step_id,
        lead_id=lead.id,
        campaign_id=lead.campaign_id,
        email_account_id=account.id,
        event_type=event_type,
        timestamp=datetime.utcnow(),
    )
    db.add(event)


def _store_message_if_new(db, lead, subject, body, message_id):
    conv = db.query(Conversation).filter(Conversation.lead_id == lead.id).first()
    if not conv:
        conv = Conversation(lead_id=lead.id, campaign_id=lead.campaign_id)
        db.add(conv)
        db.flush()

    msg = Message(
        conversation_id=conv.id,
        direction=MessageDirection.INBOUND,
        subject=subject,
        body=body,
        message_id=message_id,
        timestamp=datetime.utcnow(),
    )
    db.add(msg)
    conv.last_message_at = datetime.utcnow()
    conv.has_unread = True


def _parse_email_address(from_header: str) -> Optional[str]:
    match = re.search(r'<(.+?)>', from_header)
    if match:
        return match.group(1).lower().strip()
    match = re.match(r'^[\w.+-]+@[\w-]+\.[a-zA-Z]+$', from_header.strip())
    if match:
        return from_header.strip().lower()
    return None


def _decode_header_value(value: str) -> str:
    decoded_parts = decode_header(value)
    result = []
    for part, charset in decoded_parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(part)
    return " ".join(result)


def _decode(part) -> str:
    raw = part.get_payload(decode=True) or b""
    try:
        return raw.decode(part.get_content_charset() or "utf-8")
    except (LookupError, UnicodeDecodeError):
        return raw.decode("utf-8", errors="replace")


def _extract_body(email_message) -> str:
    body = ""
    if email_message.is_multipart():
        for part in email_message.walk():
            if part.get_content_type() == "text/plain":
                try:
                    body = _decode(part)
                    break
                except Exception:
                    pass
        if not body:
            for part in email_message.walk():
                if part.get_content_type() == "text/html":
                    try:
                        html_body = _decode(part)
                        body = clean_html(html_body)
                        break
                    except Exception:
                        pass
    else:
        content_type = email_message.get_content_type()
        try:
            raw_payload = email_message.get_payload(decode=True)
            if raw_payload:
                decoded = _decode(email_message)
                if content_type == "text/html":
                    body = clean_html(decoded)
                else:
                    body = decoded
            else:
                body = ""
        except Exception:
            body = str(email_message.get_payload())
            
        if body and ("<html" in body.lower() or "<div" in body.lower() or "<p" in body.lower()):
            body = clean_html(body)
            
    return body[:5000]
