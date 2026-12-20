from sqlalchemy import func
from app.models import LeadStatus, Lead, ScheduledEmail, Campaign, Suppression

BLOCKED = {LeadStatus.UNSUBSCRIBED, LeadStatus.OPTED_OUT, LeadStatus.DO_NOT_CONTACT,
           LeadStatus.NOT_INTERESTED, LeadStatus.BOUNCED, LeadStatus.WRONG_PERSON}


def blocked(db, owner, email):
    return db.get(Suppression, (owner, email.strip().lower())) is not None


def suppress(db, owner, email, reason):
    email = email.strip().lower()
    if not blocked(db, owner, email):
        db.add(Suppression(owner_id=owner, email=email, reason=LeadStatus(reason).value))
        db.flush()
    ids = db.query(Lead.id).join(Campaign).filter(Campaign.owner_id == owner,
                                                 func.lower(Lead.email) == email)
    db.query(ScheduledEmail).filter(ScheduledEmail.lead_id.in_(ids),
        ScheduledEmail.is_sent.is_(False)).update(
            dict(is_cancelled=True, cancel_reason="suppressed"), synchronize_session=False)
