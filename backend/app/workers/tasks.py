"""
Celery workers for:
  - send_due_emails (every 1 minute): sends scheduled emails whose time has come
  - check_replies (every 5 minutes): IMAP polling for replies
  - daily_scheduler (every day at midnight): allocates new leads + follow-ups
"""
from celery import Celery
from celery.schedules import crontab
from datetime import datetime
import logging

from app.core.config import settings
from app.core.database import SessionLocal

logger = logging.getLogger(__name__)

celery_app = Celery(
    "coldreach",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        # Send due emails every minute
        "send-due-emails": {
            "task": "app.workers.tasks.send_due_emails",
            "schedule": 60.0,
        },
        # Check for replies every 5 minutes
        "check-replies": {
            "task": "app.workers.tasks.check_replies",
            "schedule": 300.0,
        },
        # Process campaign changes every 5 minutes
        "process-campaign-changes": {
            "task": "app.workers.tasks.process_campaign_changes",
            "schedule": 300.0,
        },
        # Daily scheduler at midnight UTC
        "daily-scheduler": {
            "task": "app.workers.tasks.run_daily_scheduler",
            "schedule": 300.0,
        },
        # Keep Render server active by pinging itself every 10 minutes
        "keep-alive": {
            "task": "app.workers.tasks.keep_alive",
            "schedule": 600.0,
        },
    },
)


@celery_app.task(name="app.workers.tasks.send_due_emails")
def send_due_emails():
    from app.models import ScheduledEmail
    if not settings.LIVE_SEND:
        return {"sent": 0, "mode": "preview"}
    sent = 0
    with SessionLocal() as db:
        ids = db.query(ScheduledEmail.id).filter(
            ScheduledEmail.scheduled_for <= datetime.utcnow(),
            ScheduledEmail.is_sent == False, ScheduledEmail.is_cancelled == False
        ).order_by(ScheduledEmail.scheduled_for).all()
        db.rollback()
        for (sid,) in ids:
            try:
                sent += int(dispatch(db, sid))
                db.commit()
            except Exception:
                db.rollback()
                logger.exception("Dispatch %s stopped. Check review queue before retrying.", sid)
    return {"sent": sent}


def dispatch(db, sid):
    from datetime import timedelta
    from app.models import (ScheduledEmail, Lead, LeadStatus, EmailAccount, SequenceStep,
        Campaign, CampaignStatus, InboxCursor, Dispatch, User, CampaignEmailAccount)
    from app.services.campaign_engine import window, eligible_at, room, usage, sender, utc, Firms
    from app.services.safety import blocked
    from app.services.email_sender import send_email_via_smtp
    from sqlalchemy import update

    if not settings.LIVE_SEND:
        return False
    # Serialize quota checks per owner, including on SQLite.
    owner = db.query(Campaign.owner_id).join(ScheduledEmail).filter(ScheduledEmail.id == sid).scalar()
    db.execute(update(User).where(User.id == owner).values(is_active=User.is_active))
    db.expire_all()
    se = db.get(ScheduledEmail, sid)
    now = datetime.utcnow()
    if not se or se.is_sent or se.is_cancelled or utc(se.scheduled_for) > now:
        return False
    c, lead = db.get(Campaign, se.campaign_id), db.get(Lead, se.lead_id)
    a, step = db.get(EmailAccount, se.email_account_id), db.get(SequenceStep, se.sequence_step_id)
    def cancel(reason):
        se.is_cancelled, se.cancel_reason = True, reason
        return False
    if not c or c.status != CampaignStatus.ACTIVE or not step or not a or not lead:
        return cancel("inactive")
    follow = step.step_number > 1
    if (lead.is_deleted or lead.campaign_id != c.id or step.sequence_id != lead.sequence_id
            or step.sequence.campaign_id != c.id or step.step_number != lead.current_step + 1
            or lead.status != (LeadStatus.CONTACTED if follow else LeadStatus.NEW)
            or blocked(db, owner, lead.email)):
        return cancel("ineligible")
    if not db.query(CampaignEmailAccount).filter_by(campaign_id=c.id, email_account_id=a.id, is_active=True).first():
        return cancel("unassigned")
    if follow and sender(db, lead) != a.id:
        return cancel("wrong_sender")
    span = window(c, now)
    if not span or not span[0] <= now < span[1] or now < eligible_at(lead, step):
        return cancel("outside_window")
    if not room(usage(db, c, now), c, a, follow):
        return cancel("quota")
    if db.get(Dispatch, (lead.id, step.step_number)):
        return cancel("already_reserved")
    addr = lead.email.strip().lower()
    if settings.PILOT_RECIPIENT and addr != settings.PILOT_RECIPIENT.lower():
        return False
    if not follow and (sender(db, lead) or db.query(Dispatch).filter_by(
            owner_id=owner, address=addr, step_number=1).first()):
        return cancel("duplicate_first_touch")
    from app.models.workspace import Preferences
    prefs = db.get(Preferences, owner)
    if Firms(db, owner, now, (prefs.rules or {}).get("one_per_firm", True) if prefs else True).busy(lead, follow):
        return cancel("colleague_active")
    # Wait, without giving up the slot, so one inbox never sends in a burst.
    import random
    gap = settings.SEND_GAP_MINUTES * random.Random(se.id).uniform(1, 2)
    if a.last_sent_at and now - utc(a.last_sent_at) < timedelta(minutes=gap):
        return False
    cursor = db.get(InboxCursor, a.id)
    if not cursor or cursor.error or not cursor.checked or now - cursor.checked > timedelta(minutes=6):
        return False
    from app.services.workspace import allowed
    if not allowed(db,se,owner):
        return False
    from app.services.workspace import inspect_job
    snapshot = inspect_job(db,se,owner)["fingerprint"]
    claim = Dispatch(lead_id=lead.id, step_number=step.step_number, owner_id=owner,
                     address=addr, account_id=a.id, campaign_id=c.id, started=now)
    db.add(claim)
    se.is_cancelled, se.cancel_reason = True, "review_before_retry"
    db.commit()
    # A crash after this point leaves a durable review item, never an automatic replay.
    if c.status != CampaignStatus.ACTIVE or lead.is_deleted or blocked(db, owner, addr) or lead.status not in (
            LeadStatus.NEW, LeadStatus.CONTACTED):
        return False
    if not allowed(db,se,owner) or inspect_job(db,se,owner)["fingerprint"] != snapshot:
        return False
    if send_email_via_smtp(db, lead, step, a, _get_thread_message_id(db, lead)):
        sent = datetime.utcnow()
        claim.state, claim.started = "SENT", sent
        se.is_sent, se.sent_at, se.is_cancelled, se.cancel_reason = True, sent, False, None
        lead.status, lead.contacted_at, lead.current_step = LeadStatus.CONTACTED, sent, step.step_number
        a.last_sent_at = sent
        a.sends_this_week += 1
        return True
    a.failures_this_week += 1
    return False


@celery_app.task(name="app.workers.tasks.check_replies")
def check_replies():
    """Poll all IMAP inboxes for replies"""
    from app.services.reply_detector import check_all_inboxes_for_replies

    db = SessionLocal()
    try:
        check_all_inboxes_for_replies(db)
        return {"status": "completed"}
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.run_daily_scheduler")
def run_daily_scheduler():
    """Allocate today's send quota across all active campaigns"""
    from app.services.campaign_engine import run_daily_scheduler as _run

    db = SessionLocal()
    try:
        _run(db)
        return {"status": "completed"}
    finally:
        db.close()


def _get_thread_message_id(db, lead):
    """Get the Message-ID of the first email sent to a lead (for threading)"""
    from app.models import EmailEvent, EmailEventType
    first_event = db.query(EmailEvent).filter(
        EmailEvent.lead_id == lead.id,
        EmailEvent.event_type == EmailEventType.SENT,
    ).order_by(EmailEvent.timestamp.asc()).first()
    return first_event.message_id if first_event else None


@celery_app.task(name="app.workers.tasks.process_campaign_changes")
def process_campaign_changes():
    """Find and apply pending campaign settings change events"""
    from app.models import CampaignChangeEvent
    from app.services.campaign_engine import apply_campaign_change_event
    
    db = SessionLocal()
    try:
        pending = db.query(CampaignChangeEvent).filter(
            CampaignChangeEvent.applied_at == None
        ).order_by(CampaignChangeEvent.created_at.asc()).all()
        
        logger.info(f"Found {len(pending)} pending campaign settings change events to apply")
        for event in pending:
            try:
                apply_campaign_change_event(db, event.id)
            except Exception as e:
                logger.error(f"Error applying change event {event.id}: {e}", exc_info=True)
        return {"processed": len(pending)}
    finally:
        db.close()


@celery_app.task(name="app.workers.tasks.keep_alive")
def keep_alive():
    """
    Send a GET request to the app's health endpoint to keep it awake on Render/hosting platforms.
    """
    import httpx
    
    url = settings.KEEP_ALIVE_URL or settings.RENDER_EXTERNAL_URL
    if not url:
        logger.info("No KEEP_ALIVE_URL or RENDER_EXTERNAL_URL set. Skipping keep-alive ping.")
        return {"status": "skipped", "reason": "no_url"}
        
    # Standardize the protocol
    if not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url
        
    # Ensure URL ends with a health check path
    if not any(url.endswith(x) for x in ("/health", "/health/", "/api/health")):
        url = url.rstrip("/") + "/health"
        
    try:
        logger.info(f"Sending keep-alive ping to {url}")
        response = httpx.get(url, timeout=10.0)
        logger.info(f"Keep-alive response status code: {response.status_code}")
        return {"status": "success", "status_code": response.status_code}
    except Exception as e:
        logger.error(f"Keep-alive ping failed: {e}")
        return {"status": "failed", "error": str(e)}


