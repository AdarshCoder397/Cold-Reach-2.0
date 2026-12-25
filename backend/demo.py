"""A demo workspace with invented brokerages. Separate database, keys and port. It cannot send or read mail."""
import os
import random
import secrets
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / ".local" / "demo.sqlite"
PORT = 8100

PEOPLE = """Layla Haddad|Founder|Palm Quarter Homes|High
Omar Rahimi|Sales Director|Palm Quarter Homes|High
Sofia Marchetti|Managing Partner|Harbour & Dune|High
James Okafor|Head of Leasing|Harbour & Dune|Medium
Priya Raman|CEO|Saffron Key Realty|High
Daniel Weiss|Operations Manager|Saffron Key Realty|Medium
Mariam Al Suwaidi|Founder|Blue Lantern Estates|High
Tom Ashdown|Lettings Director|Fernhill & Rowe|High
Grace Lin|Partner|Northlight Property|High
Yusuf Demir|Broker Owner|Cedar Gate Brokers|High
Elena Petrova|Team Manager|Cedar Gate Brokers|Medium
Hassan Idris|Managing Director|Oryx Lane Residences|High
Chloe Bennett|Marketing Manager|Oryx Lane Residences|Explore
Rafael Monteiro|Diretor Comercial|Casa Alameda Imóveis|Medium
Amira Nasser|Founder|Pearl Court Living|High
Lucas Meyer|Sales Manager|Pearl Court Living|Medium
Noor Khalil|Head of Sales|Skyline Loft Co|High
Ben Carter|Broker|Skyline Loft Co|Explore
Isabel Duarte|Partner|Atlas Row Properties|High
Karim Saleh|Team Lead|Atlas Row Properties|Medium
Hannah Novak|Director|Willow & Stone Homes|Medium
Ali Farouk|Founder|Desert Willow Realty|High
Zara Hussain|Operations Lead|Desert Willow Realty|Medium
Marcus Bell|Managing Broker|Beacon Yard Group|High
Leila Aziz|Agent|Beacon Yard Group|Explore
Peter Lindqvist|Owner|Lindqvist Letting|High
Dina Mansour|CEO|Amber Coast Homes|High
Oliver Grant|Sales Director|Copperfield Residential|Medium
Fatima Zahra|Partner|Jasmine Street Homes|High
Viktor Hale|Broker|Jasmine Street Homes|Explore
Nadia Rahman|Founder|Kite Bay Property|High
Samuel Ortiz|Head of Growth|Kite Bay Property|Medium
Aisha Karim|Managing Partner|Granite Arch Realty|High
Jon Everett|Lettings Manager|Granite Arch Realty|Medium
Maya Levin|Director|Orchard Mile Estates|High
Khalid Omari|Owner|Silver Fern Brokers|High
Ruth Adeyemi|Team Manager|Silver Fern Brokers|Medium
Theo Laurent|Partner|Riviera Nine|High
Salma Tariq|Founder|Lighthouse Row|High
Adam Kowalski|Agent|Lighthouse Row|Explore""".splitlines()
WORKFLOWS = ["Lead follow-up", "Viewing bookings", "Agent alerts", "Listing updates"]
# (person index, days ago, their words)
REPLIES = [
    (0, 0, "Hi Adarsh,\n\nThanks for reaching out. We lose a lot of weekend enquiries, so I'm interested. How much does it cost?\n\nLayla"),
    (2, 0, "Tuesday at 11 works. Send the invite and I'll bring our leasing lead."),
    (4, 1, "We already have a CRM. How does this fit with it?"),
    (6, 1, "Yes please, send me a sample reply."),
    (9, 2, "Please contact our operations manager Elena, she handles this."),
    (11, 2, "Not a good time, we're moving offices. Try me in February."),
    (14, 3, "Who is this? How did you get my email?"),
    (7, 3, "No thanks, we're all set."),
    (16, 4, "I am out of the office and will be back on Monday."),
    (21, 5, "Sounds good. Can you show me how the agent alert works?"),
    (18, 6, "stop"),
]


def environment():
    os.environ.update(COLDREACH_LOCAL="1", DEMO="true", LIVE_SEND="false", PILOT_RECIPIENT="", SHEET_ID="",
                      DATABASE_URL=f"sqlite:///{PATH}", SECRET_KEY=secrets.token_hex(32))
    from cryptography.fernet import Fernet
    os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()


def seed(db):
    from app.models import (User, Campaign, CampaignStatus, Sequence, SequenceStep, EmailAccount, CampaignEmailAccount,
                            InboxCursor, Lead, LeadStatus, EmailEvent, EmailEventType)
    from app.models.workspace import Contact
    from app.services.reply_detector import process_message
    from app.services.workspace import sync_contacts
    rnd, now = random.Random(7), datetime.utcnow()
    user = User(email="demo@jacehaus.example", hashed_password="!", full_name="Adarsh")
    c = Campaign(name="Sample: Gulf brokerages, first enquiry", owner=user, timezone="Asia/Dubai", daily_new_leads=15,
                 daily_email_limit=50, followup_percentage=.6, status=CampaignStatus.ACTIVE)
    bodies = ["{{personalization}}\n\nI build assistants that answer a new enquiry and alert the right agent.\n\nWant me to send a sample exchange for {{company}}?",
              "{{personalization}}\n\nI could show you the reply a buyer gets while your agents are out on viewings.\n\nWhat would be useful?\n1. A sample reply\n2. A short demo\n3. Neither"]
    for name, body in zip(("A · Sample exchange", "B · Reply menu"), bodies):
        c.sequences.append(Sequence(name=name, is_main_variant=name[0] == "A", variant_weight=50, steps=[
            SequenceStep(step_number=1, subject="Weekend enquiries", body="Hey {{first_name}},\n\n" + body + "\n\nAdarsh\nJace Haus\n\nReply “stop” to opt out.", is_plain_text=True),
            SequenceStep(step_number=2, delay_days_min=3, delay_days_max=3, body="Hey {{first_name}},\n\nHere is the handoff I had in mind. A buyer asks on Sunday, gets a reply about that home, and your agent on duty sees both.\n\nShould I send a sample alert?\n\nAdarsh\n\nReply “stop” to opt out.", is_plain_text=True)]))
    db.add(c)
    boxes = [EmailAccount(owner=user, email=f"adarsh@{d}.example", name="Adarsh, Jace Haus", smtp_host="demo.invalid", smtp_username="demo",
                          smtp_password_encrypted="", imap_host="demo.invalid", daily_limit=16) for d in ("jacehaus-one", "jacehaus-two", "jacehaus-three")]
    db.add_all([CampaignEmailAccount(campaign=c, email_account=b) for b in boxes])
    db.flush()
    db.add_all([InboxCursor(account_id=b.id, checked=now) for b in boxes])
    leads = []
    for i, row in enumerate(PEOPLE):
        name, role, firm, priority = row.split("|")
        first, _, last = name.partition(" ")
        domain = "".join(ch for ch in firm.lower() if ch.isascii() and ch.isalnum()) + ".example"
        lead = Lead(campaign=c, email=f"{first.lower()}@{domain}", first_name=first, last_name=last, company=firm, sequence=c.sequences[i % 2],
                    custom_fields=dict(role=role, priority=priority, fit="Brokerage website" if i % 3 else "Property services page",
                        workflow=WORKFLOWS[i % 4], evidence="Sample research note.", bouncer_status=("catch-all", "deliverable", "deliverable", "deliverable", "", "undeliverable")[0 if i % 7 == 0 else 5 if i in (31, 38) else 4 if i in (29, 36) else 1],
                        personalization=rnd.choice(["Your listing pages give buyers one clear number to call.", "Your weekend viewing guide makes the next step easy.",
                                                    "I liked how your team page shows who covers each area."])))
        leads.append(lead)
    db.add_all(leads)
    db.flush()
    replied = {i: days for i, days, _ in REPLIES}
    for i, lead in enumerate(leads[:28]):
        when = now - timedelta(days=max(replied.get(i, 0) + 1, 12 - i // 3), hours=rnd.randint(0, 5))
        box = boxes[i % 3]
        from app.services.email_sender import render_content, _update_conversation
        for n, step in enumerate(lead.sequence.steps[:2 if i % 3 == 0 and i not in replied else 1]):
            at = min(when + timedelta(days=3 * n), now - timedelta(hours=2))
            subject, body = render_content(lead, step, n > 0)
            mid = f"<demo-{i}-{n}@demo.invalid>"
            db.add(EmailEvent(lead_id=lead.id, campaign_id=c.id, email_account_id=box.id, sequence_step_id=step.id,
                              event_type=EmailEventType.SENT, timestamp=at, message_id=mid))
            if i in replied:
                _update_conversation(db, lead, subject, body, mid)
                db.flush()
                lead.conversation.messages[-1].timestamp = at
            lead.status, lead.contacted_at, lead.current_step = LeadStatus.CONTACTED, at, step.step_number
    db.flush()
    for i, days, words in REPLIES:
        lead = leads[i]
        raw = f"From: {lead.first_name} <{lead.email}>\r\nMessage-ID: <reply-{i}@demo.invalid>\r\nSubject: Re: Weekend enquiries\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{words}"
        process_message(db, boxes[i % 3], raw.encode())
        db.flush()
        at = now - timedelta(days=days, minutes=rnd.randint(20, 300))
        db.refresh(lead)
        conv = lead.conversation
        conv.messages[-1].timestamp = conv.last_message_at = at
        conv.has_unread = days < 2
        db.query(EmailEvent).filter_by(lead_id=lead.id, event_type=EmailEventType.REPLIED).update(dict(timestamp=at))
    db.commit()
    sync_contacts(db, user.id)
    deals = {2: ("Meeting", 4200), 0: ("Interested", 799), 21: ("Interested", 799), 24: ("Proposal", 4200), 25: ("Won", 799), 13: ("Won", 4200)}
    for i, (stage, value) in deals.items():
        p = db.query(Contact).filter_by(email=leads[i].email).one()
        p.stage, p.value = stage, value
    db.query(Contact).filter_by(email=leads[24].email).one().due = datetime.now().date().isoformat()
    db.commit()


def prepare():
    """Fresh sample data every start, so a demo always looks the same."""
    environment()
    PATH.parent.mkdir(exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        Path(str(PATH) + suffix).unlink(missing_ok=True)
    from main import app
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        seed(db)
    return app


if __name__ == "__main__":
    import threading
    import uvicorn
    from fastapi.staticfiles import StaticFiles
    app = prepare()
    from app.core.database import SessionLocal
    from app.models import InboxCursor

    def keep_fresh():
        while True:
            with SessionLocal() as db:
                db.query(InboxCursor).update(dict(checked=datetime.utcnow()))
                db.commit()
            threading.Event().wait(120)
    threading.Thread(target=keep_fresh, daemon=True).start()
    app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True))
    print(f"Demo at http://localhost:{PORT} with invented data. It cannot send email.")
    uvicorn.run(app, host="127.0.0.1", port=PORT, access_log=False)
