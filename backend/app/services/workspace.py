import os
from datetime import datetime, timedelta
import hashlib, json, re
from sqlalchemy import func
from app.models import Lead, Campaign, EmailAccount, SequenceStep, InboxCursor, LeadStatus, Dispatch
from app.models.workspace import Contact, Preferences, Audit, QueueReview
from app.services.safety import blocked
from app.services.verify import is_dead, known

STAGES = ["Prospect","Qualified","Interested","Meeting","Proposal","Won","Lost"]
FACTORS = {"decision_maker":20,"team_fit":15,"active_lead_generation":15,
           "admin_need":15,"active_business":10,"inquiry_volume":10,
           "known_tools":5,"personalization":5,"verified_email":5}


def score(contact):
    facts = contact.research or {}
    return sum(points for key,points in FACTORS.items() if facts.get(key))


def emit(db, owner, address, action):
    db.add(Audit(owner=owner, address=address, action=action))


def sync_contacts(db, owner):
    """Capture only new identities. Imported strings never overwrite reviewed evidence."""
    existing = db.query(Contact.email).filter(Contact.owner == owner)
    missing = db.query(Lead).join(Campaign).filter(Campaign.owner_id == owner, Lead.is_deleted == False,
                ~func.lower(Lead.email).in_(existing)).order_by(Lead.id.desc())
    seen = set()
    for l in missing:
        key = l.email.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        fields = l.custom_fields or {}
        db.add(Contact(owner=owner, email=key, name=" ".join(filter(None,[l.first_name,l.last_name])),
                company=l.company or "", evidence=str(fields.get("evidence",""))[:5000],
                link=l.website or "", opener=str(fields.get("personalization",""))[:2000],
                stage={"MEETING_BOOKED":"Meeting","INTERESTED":"Interested"}.get(l.status,"Prospect")))
    if seen:
        db.commit()


def inspect_job(db, se, owner, now=None):
    from app.services.email_sender import render_content
    from app.workers.tasks import _get_thread_message_id
    from app.services.campaign_engine import utc
    now = now or datetime.utcnow()
    l, step, a = se.lead, db.get(SequenceStep, se.sequence_step_id), db.get(EmailAccount, se.email_account_id)
    if not l or l.campaign.owner_id != owner or not step or not a or a.owner_id != owner:
        return dict(errors=['Invalid sender or sequence'], fingerprint='',subject='',body='',sender='',email='',step=0,contact=None,ready=False)
    p = db.query(Contact).filter_by(owner=owner,email=l.email.lower()).first()
    prefs = db.get(Preferences,owner)
    rules = prefs.rules if prefs else {}
    subject, body = render_content(l,step,step.step_number>1 and bool(_get_thread_message_id(db,l)))
    errors = []
    if "\n" in subject or "\r" in subject: errors.append("Invalid subject")
    if not body.strip() or not subject.strip(): errors.append("Empty content")
    if re.search(r'{{[^{}]+}}',body+subject): errors.append("Missing merge field")
    if blocked(db,owner,l.email): errors.append("Suppressed")
    if l.is_deleted or l.status not in (LeadStatus.NEW,LeadStatus.CONTACTED): errors.append("Inactive lead")
    if any(not os.path.exists(x.file_path) for x in step.attachments): errors.append("Attachment missing")
    if is_dead(db,owner,l.email): errors.append("Mailbox does not exist")
    if rules.get("verified") and step.step_number==1 and known(db,owner).get(l.email.lower(),("",))[0]!="valid":
        errors.append("Email address not confirmed")
    if p and p.hold: errors.append("Contact on hold")
    if rules.get('permission') and (not p or not p.permission.strip()): errors.append("Permission missing")
    if rules.get("min_score",0) > (score(p) if p else 0) and step.step_number == 1: errors.append("Below score threshold")
    if rules.get('optout') and not re.search(r'opt.out|unsubscribe|stop|no thanks|remove me',body,re.I):
        errors.append("Opt-out text missing")
    fingerprint = hashlib.sha256(json.dumps([l.id,l.email,a.id,a.name,a.email,step.id,subject,body,step.is_plain_text,
                    [(x.id,x.filename) for x in step.attachments],str(se.created_at)]).encode()).hexdigest()
    review = db.get(QueueReview,se.id)
    approved = bool(review and review.owner == owner and review.fingerprint == fingerprint)
    cursor = db.get(InboxCursor,a.id)
    ready = bool(cursor and cursor.checked and not cursor.error and now-cursor.checked < timedelta(minutes=6)
                 and a.is_active and a.health_status != "PAUSED")
    return dict(email=l.email,contact=p.id if p else None,step=step.step_number,subject=subject,body=body,
                sender=a.email,approved=approved,required=bool(rules.get("review")),errors=errors,ready=ready,
                fingerprint=fingerprint,at=utc(se.scheduled_for).isoformat()+'Z',
                attachments=[x.filename for x in step.attachments])


def allowed(db,se,owner):
    check = inspect_job(db,se,owner)
    prefs = db.get(Preferences,owner)
    return not ((prefs and prefs.paused) or check["errors"] or (check["required"] and not check["approved"]))


def on_reply(db, lead, status):
    owner=lead.campaign.owner_id
    prefs=db.get(Preferences,owner)
    if not prefs or not (prefs.rules.get("advance") or prefs.rules.get("remind")):
        return
    p=db.query(Contact).filter_by(owner=owner,email=lead.email.lower()).first()
    if not p:
        p=Contact(owner=owner,email=lead.email.lower(),name=" ".join(filter(None,[lead.first_name,lead.last_name])),company=lead.company or "",stage="Prospect")
        db.add(p)
    if prefs.rules.get('advance') and p.stage in STAGES[:3] and status in ('MEETING_BOOKED','INTERESTED'):
        p.stage='Meeting' if status=='MEETING_BOOKED' else 'Interested'
        emit(db,owner,p.email,'Reply moved deal to '+p.stage)
    if prefs.rules.get('remind') and status in ('REPLIED','INTERESTED','MEETING_BOOKED'):
        from zoneinfo import ZoneInfo
        p.due=datetime.now(ZoneInfo(prefs.rules.get("zone") or lead.campaign.timezone)).date().isoformat()
        emit(db,owner,p.email,'Reply reminder due today')


def come_back(db, lead, intent, day):
    """Put a "not now" or out-of-office lead back on the desk on the right day. Never resumes sending."""
    owner=lead.campaign.owner_id
    p=db.query(Contact).filter_by(owner=owner,email=lead.email.lower()).first()
    if not p:
        p=Contact(owner=owner,email=lead.email.lower(),name=" ".join(filter(None,[lead.first_name,lead.last_name])),company=lead.company or "",stage="Prospect")
        db.add(p)
    p.due=day.isoformat()
    emit(db,owner,p.email,("Asked to be contacted later" if intent=="NOT_NOW" else "Out of office")+": reminder set for "+p.due)
