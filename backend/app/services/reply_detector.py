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
from datetime import datetime, timedelta
from email.header import decode_header
from typing import Optional, Tuple
from sqlalchemy.orm import Session

from app.models import (
    Lead, LeadStatus, EmailAccount, Conversation,
    Message, MessageDirection, EmailEvent, EmailEventType
)
from app.services.campaign_engine import cancel_pending_emails_for_lead

logger = logging.getLogger(__name__)


# ── Intent detection keywords ─────────────────────────────────────────────────

OOO_PATTERNS = [
    r"out of (the )?office",
    r"on (vacation|leave|holiday|pto|parental leave)",
    r"away (from|until|till)",
    r"will (be )?back",
    r"auto.?reply",
    r"automatic (reply|response)",
    r"i('m| am) (currently )?away",
    r"currently unavailable",
    r"returning on",
    r"return(ing)? (on|from)",
]

NOT_INTERESTED_PATTERNS = [
    r"not interested",
    r"no thank(s| you)",
    r"(please )?remove me",
    r"unsubscribe",
    r"don'?t (contact|email|reach out)",
    r"stop (emailing|contacting|sending)",
    r"not (the right|a good) (fit|time|match)",
    r"not for (us|me)",
    r"we('re| are) (all set|good|happy|not looking)",
    r"(not|no longer) (in (the )?market|interested|looking)",
]

INTERESTED_PATTERNS = [
    r"(sounds|looks|seems) (good|great|interesting|promising)",
    r"(i'?m|we'?re) interested",
    r"tell me more",
    r"(can|could) (you|we) (schedule|set up|arrange|book)",
    r"(let'?s|let us) (talk|chat|connect|discuss|meet)",
    r"(i'?d|we'?d) (like|love|want) to (learn|know|hear|see)",
    r"(please )?send (me|us) (more|the|your)",
    r"(what'?s|what is) (the )?price",
    r"(how much|pricing|cost)",
    r"(i'?m|i am) (open|happy|glad) to",
    r"when (are you|is a good time)",
    r"(free|available) (for a )?call",
]

MEETING_PATTERNS = [
    r"(book|schedule|set up|arrange|confirm) (a |the )?(meeting|call|demo|session|time)",
    r"(meeting|call|demo) (is |has been )?(confirmed|booked|scheduled|set)",
    r"(i|we) (have |'ve )?(confirmed|booked|accepted)",
    r"calendly",
    r"(see|talk|speak) (you|to you) (then|soon|on)",
    r"looking forward to (our|the) (call|meeting|demo|chat)",
]

WRONG_PERSON_PATTERNS = [
    r"wrong (person|address|email|contact)",
    r"not (the right|my) (person|department|team)",
    r"you (have|'ve) (the )?wrong",
    r"(i|this) (don'?t|doesn'?t) (handle|manage|deal with|work on)",
    r"(please )?contact (.+) instead",
    r"(i'?m|i am) no longer (at|with|in)",
    r"(i|this email) (has been|is) (transferred|moved|forwarded)",
]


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


def strip_reply_thread(body: str) -> str:
    if not body:
        return ""
    
    lines = body.splitlines()
    clean_lines = []
    
    for i, line in enumerate(lines):
        stripped = line.strip()
        
        # Stop at quoted lines
        if stripped.startswith(">") or stripped.startswith("|"):
            break
            
        # Stop at common email thread headers
        if re.search(r"^\s*on\s+.*wrote\s*:", stripped, re.IGNORECASE):
            break
        if re.search(r"wrote\s*:", stripped, re.IGNORECASE):
            break
        if re.search(r"^\s*from\s*:", stripped, re.IGNORECASE):
            break
        if re.search(r"^\s*to\s*:", stripped, re.IGNORECASE):
            break
        if re.search(r"^\s*date\s*:", stripped, re.IGNORECASE):
            break
        if re.search(r"^\s*subject\s*:", stripped, re.IGNORECASE):
            break
        if re.search(r"^-+original message-+$", stripped, re.IGNORECASE):
            break
        if re.search(r"^____+$", stripped):
            break
        if re.search(r"^----+$", stripped):
            break
            
        # Check for wrapped "On ... wrote:" header
        if stripped.lower().startswith("on ") and i + 1 < len(lines) and "wrote:" in lines[i+1].lower():
            break
        if stripped.lower().startswith("on ") and i + 2 < len(lines) and not lines[i+1].strip() and "wrote:" in lines[i+2].lower():
            break
            
        # Check for signature separators or starts
        if clean_lines:
            sig_markers = ["--", "thanks", "regards", "best regards", "sincerely", "warmly", "thanks & regards", "thanks and regards"]
            if stripped.lower() in sig_markers or any(stripped.lower().startswith(m + ",") for m in sig_markers) or any(stripped.lower().startswith(m + " ") for m in sig_markers):
                break
                
        clean_lines.append(line)
        
    return "\n".join(clean_lines).strip()


def detect_reply_intent(subject: str, body: str) -> Tuple[str, float]:
    """
    Analyse reply text and return (intent, confidence).
    Intent: OOO | NOT_INTERESTED | INTERESTED | MEETING_BOOKED | WRONG_PERSON | REPLIED
    Confidence: 0.0–1.0
    """
    cleaned_body = strip_reply_thread(body)
    text = f"{subject} {cleaned_body}".lower()

    # Check patterns in priority order
    checks = [
        ("OUT_OF_OFFICE",  OOO_PATTERNS,           0.9),
        ("MEETING_BOOKED", MEETING_PATTERNS,        0.85),
        ("NOT_INTERESTED", NOT_INTERESTED_PATTERNS, 0.85),
        ("INTERESTED",     INTERESTED_PATTERNS,     0.75),
        ("WRONG_PERSON",   WRONG_PERSON_PATTERNS,   0.8),
    ]

    for intent, patterns, confidence in checks:
        for pattern in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                logger.info(f"Detected intent '{intent}' via pattern: {pattern!r}")
                return intent, confidence

    return "REPLIED", 0.5


def _map_intent_to_status(intent: str) -> LeadStatus:
    mapping = {
        "OUT_OF_OFFICE":  LeadStatus.OUT_OF_OFFICE,
        "MEETING_BOOKED": LeadStatus.MEETING_BOOKED,
        "INTERESTED":     LeadStatus.INTERESTED,
        "WRONG_PERSON":   LeadStatus.WRONG_PERSON,
        "NOT_INTERESTED": LeadStatus.NOT_INTERESTED,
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
        intent, _ = detect_reply_intent(subject, strip_reply_thread(body))
        status = _map_intent_to_status(intent)
        if re.search(r"(?im)^\s*(?:stop[.! ]*$|unsubscribe|remove me|opt out|do not contact)", strip_reply_thread(body)):
            status = LeadStatus.UNSUBSCRIBED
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
        _log_event(db, lead, account, EmailEventType.BOUNCED if bounce else EmailEventType.REPLIED)
        _store_message_if_new(db, lead, subject, body, mid)
        db.flush()


def _log_event(db, lead, account, event_type):
    event = EmailEvent(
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


def _extract_body(email_message) -> str:
    body = ""
    if email_message.is_multipart():
        for part in email_message.walk():
            if part.get_content_type() == "text/plain":
                try:
                    body = part.get_payload(decode=True).decode("utf-8", errors="replace")
                    break
                except Exception:
                    pass
        if not body:
            for part in email_message.walk():
                if part.get_content_type() == "text/html":
                    try:
                        html_body = part.get_payload(decode=True).decode("utf-8", errors="replace")
                        body = clean_html(html_body)
                        break
                    except Exception:
                        pass
    else:
        content_type = email_message.get_content_type()
        try:
            raw_payload = email_message.get_payload(decode=True)
            if raw_payload:
                decoded = raw_payload.decode("utf-8", errors="replace")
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