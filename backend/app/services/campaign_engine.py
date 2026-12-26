"""
Campaign Engine — smart sending scheduler.

Key behaviours:
  - Spaces emails evenly across the sending window per account
  - Enforces account health checks (bounce rate, failure rate)
  - Stops scheduling for unhealthy accounts automatically
  - Supports warm-up ramp for new accounts
  - Enforces one-campaign-per-account constraint
"""
import logging
import math
import random
import re
from datetime import datetime, timedelta
from typing import List, Optional
from sqlalchemy.orm import Session

from app.models import (
    Campaign, CampaignStatus, Lead, LeadStatus,
    Sequence, SequenceStep, ScheduledEmail, EmailAccount,
    CampaignEmailAccount,
)

logger = logging.getLogger(__name__)

# ── Health thresholds ──────────────────────────────────────────────────────────
BOUNCE_RATE_THROTTLE = 0.05   # 5%  bounce rate → THROTTLED (50% of limit)
BOUNCE_RATE_PAUSE    = 0.10   # 10% bounce rate → PAUSED (stop completely)
FAILURE_RATE_THROTTLE = 0.10  # 10% failure rate → THROTTLED
FAILURE_RATE_PAUSE    = 0.20  # 20% failure rate → PAUSED

# Warm-up schedule: day number → max emails that day
WARMUP_SCHEDULE = {
    1: 5,  2: 8,  3: 12,  4: 18,  5: 25,
    6: 35, 7: 45, 8: 55,  9: 65, 10: 75,
}
WARMUP_DAYS = 10  # After this many days, exit warm-up


def run_daily_scheduler(db: Session):
    """
    Main daily job. For each active campaign:
    1. Reset daily counters for email accounts
    2. Evaluate account health
    3. Calculate smart send intervals
    4. Queue follow-up emails (higher priority)
    5. Queue new lead first-touch emails
    """
    active_campaigns = db.query(Campaign).filter(
        Campaign.status == CampaignStatus.ACTIVE
    ).all()

    logger.info(f"Running daily scheduler for {len(active_campaigns)} campaigns")

    for campaign in active_campaigns:
        try:
            _reset_daily_counters(db, campaign)
            _evaluate_account_health(db, campaign)
            _schedule_campaign_emails(db, campaign)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error(f"Error scheduling campaign {campaign.id}: {e}", exc_info=True)

    db.commit()


# ── Daily counter reset ────────────────────────────────────────────────────────

def _reset_daily_counters(db: Session, campaign: Campaign):
    today = datetime.now(ZoneInfo(campaign.timezone)).date().isoformat()
    for cea in campaign.email_accounts:
        if not cea.is_active:
            continue
        account = cea.email_account
        if account.last_reset_date != today:
            account.emails_sent_today = 0
            account.last_reset_date = today

        # Reset weekly counters on Monday
        week_start = (datetime.utcnow() - timedelta(days=datetime.utcnow().weekday())).strftime("%Y-%m-%d")
        if account.last_week_reset != week_start:
            account.bounces_this_week = 0
            account.failures_this_week = 0
            account.sends_this_week = 0
            account.last_week_reset = week_start

        # Advance warm-up day counter
        if account.is_warming_up and account.warmup_start_date:
            start = datetime.strptime(account.warmup_start_date, "%Y-%m-%d")
            days_elapsed = (datetime.utcnow() - start).days + 1
            account.warmup_day_number = days_elapsed
            if days_elapsed > WARMUP_DAYS:
                account.is_warming_up = False
                account.health_status = "HEALTHY"
                logger.info(f"Account {account.email} completed warm-up")


# ── Health evaluation ──────────────────────────────────────────────────────────

def _evaluate_account_health(db: Session, campaign: Campaign):
    for cea in campaign.email_accounts:
        if not cea.is_active:
            continue
        account = cea.email_account
        bounces, failures = account.bounces_this_week, account.failures_this_week
        bounce_rate = bounces / max(account.sends_this_week, 1)
        failure_rate = failures / max(account.sends_this_week + failures, 1)

        prev_status = account.health_status

        if account.is_warming_up:
            account.health_status = "WARMING"
        # One bad address is not a pattern: require a few before acting on the rate.
        elif (bounces >= 3 and bounce_rate >= BOUNCE_RATE_PAUSE) or (failures >= 3 and failure_rate >= FAILURE_RATE_PAUSE):
            account.health_status = "PAUSED"
        elif (bounces >= 2 and bounce_rate >= BOUNCE_RATE_THROTTLE) or (failures >= 2 and failure_rate >= FAILURE_RATE_THROTTLE):
            account.health_status = "THROTTLED"
        else:
            account.health_status = "HEALTHY"

        if prev_status != account.health_status:
            logger.warning(
                f"Account {account.email} health changed: {prev_status} → {account.health_status} "
                f"(bounce={bounce_rate:.1%}, failure={failure_rate:.1%})"
            )


# ── Effective daily limit per account ─────────────────────────────────────────

def _effective_limit(account: EmailAccount) -> int:
    """Return how many emails this account can send today based on health."""
    if account.health_status == "PAUSED":
        return 0
    base = account.daily_limit
    if account.is_warming_up:
        day = min(account.warmup_day_number, WARMUP_DAYS)
        base = min(base, WARMUP_SCHEDULE.get(day, base))
    if account.health_status == "THROTTLED":
        base = math.floor(base * 0.5)
    return max(0, base - account.emails_sent_today)


# ── Main scheduler ─────────────────────────────────────────────────────────────

def _assign_sequence_variant(db: Session, lead: Lead, sequences: List[Sequence]) -> Optional[Sequence]:
    valid_sequences = [s for s in sequences if s.steps]
    if not valid_sequences:
        return None
    if len(valid_sequences) == 1:
        lead.sequence_id = valid_sequences[0].id
        db.flush()
        return valid_sequences[0]
    
    weights = [s.variant_weight if s.variant_weight is not None else 100 for s in valid_sequences]
    total_weight = sum(weights)
    if total_weight == 0:
        weights = [1] * len(valid_sequences)
        total_weight = len(valid_sequences)
        
    r = random.uniform(0, total_weight)
    current = 0
    for seq, w in zip(valid_sequences, weights):
        current += w
        if r <= current:
            lead.sequence_id = seq.id
            db.flush()
            return seq
            
    lead.sequence_id = valid_sequences[0].id
    db.flush()
    return valid_sequences[0]

from collections import Counter
from datetime import time, timezone
from zoneinfo import ZoneInfo
from app.models import Dispatch, EmailEvent, EmailEventType
from app.services.verify import is_dead
from app.services.safety import blocked


def utc(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def window(c, now):
    tz = ZoneInfo(c.timezone)
    local = now.replace(tzinfo=timezone.utc).astimezone(tz)
    start = datetime.combine(local.date(), time.fromisoformat(c.sending_window_start), tz)
    end = datetime.combine(local.date(), time.fromisoformat(c.sending_window_end), tz)
    if end <= start:
        if local < end:
            start -= timedelta(days=1)
        else:
            end += timedelta(days=1)
    if not (c.active_days or {}).get(start.strftime("%A").lower(), True):
        return None
    return utc(start), utc(end)


def eligible_at(lead, step):
    if step.step_number == 1:
        return datetime.min
    if not lead.contacted_at:
        return datetime.max
    low = max(0, step.delay_days_min)
    days = random.Random(f"{lead.id}:{step.id}").randint(low, max(low, step.delay_days_max))
    return utc(lead.contacted_at) + timedelta(days=days)


def sender(db, lead):
    event = db.query(EmailEvent).filter_by(lead_id=lead.id, event_type=EmailEventType.SENT).order_by(
        EmailEvent.timestamp, EmailEvent.id).first()
    return event.email_account_id if event else None


# ── One conversation per firm ─────────────────────────────────────────────────

ONE_PER_FIRM = True
FIRM_WAIT = timedelta(days=14)   # Quiet time after a colleague's last email
SHARED_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
                  "ymail.com", "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "zoho.com",
                  "gmx.com", "mail.com", "uol.com.br", "bol.com.br", "eim.ae", "emirates.net.ae"}
ANSWERED = {LeadStatus.REPLIED, LeadStatus.INTERESTED, LeadStatus.MEETING_BOOKED, LeadStatus.NOT_INTERESTED,
            LeadStatus.UNSUBSCRIBED, LeadStatus.OPTED_OUT, LeadStatus.DO_NOT_CONTACT}


PUBLIC_MAIL = re.compile(r"(yahoo|ymail|rocketmail|hotmail|outlook|live|windowslive|msn|aol|gmx|yandex|zoho)"
                         r"\.(com?\.)?[a-z]{2,3}|(mail|inbox|list|bk)\.ru")
LEGAL = re.compile(r"\b(l\s?l\s?c|s\s?o\s?c|ltd|limited|inc|fzco|fze|fz|dmcc)\b")


def is_public(domain):
    """Anyone can have an address here, so the domain says nothing about where they work."""
    return domain in SHARED_DOMAINS or bool(PUBLIC_MAIL.fullmatch(domain))


def firm_name(company):
    """The name without legal and trade endings, so "Bay Homes Real Estate Brokers LLC" matches "Bay Homes"."""
    name = re.sub(r"[^\w\s]", " ", re.sub(r"[.'’]", "", (company or "").lower().replace("&", " and ")))
    full = " ".join(LEGAL.sub(" ", name).split())
    short = re.sub(r"\s(brokers?|brokerage)$", "", full)
    short = re.sub(r"\sbuying and selling$", "", short)
    return re.sub(r"\s(real estate|realestate)$", "", short)


class FirmLinks:
    """Groups people into firms by work domain or firm name, joining the two wherever one person has both."""
    def __init__(self, people):
        self.parent = {}
        for address, company in people:
            marks = self.marks(address, company)
            for mark in marks:
                self.parent.setdefault(mark, mark)
            if len(marks) == 2:
                first, second = sorted(map(self.root, marks))
                self.parent[second] = first

    @staticmethod
    def marks(address, company):
        domain, name = address.strip().lower().rpartition("@")[2], firm_name(company)
        return ([] if is_public(domain) else ["domain:" + domain]) + (["name:" + name] if name else [])

    def root(self, mark):
        while self.parent.get(mark, mark) != mark:
            mark = self.parent[mark]
        return mark

    def key(self, address, company):
        """The same value for everyone at a firm, or None when nothing says where they work."""
        marks = self.marks(address, company)
        return self.root(marks[0]) if marks else None


def firm_links(db, owner):
    return FirmLinks(db.query(Lead.email, Lead.company).join(Campaign).filter(Campaign.owner_id == owner).order_by(Lead.id))


class Firms:
    """Who at each firm has been contacted, so colleagues never hear from us at once."""
    def __init__(self, db, owner, now, enabled=True):
        self.now, self.people = now, {}
        self.enabled = ONE_PER_FIRM and enabled
        if not self.enabled:
            return
        self.links = firm_links(db, owner)
        rows = db.query(Lead.email, Lead.company, Lead.status, Lead.contacted_at).join(Campaign).filter(
            Campaign.owner_id == owner, Lead.status != LeadStatus.NEW)
        for address, company, status, contacted in rows:
            self.add(address, company, status, contacted)

    def add(self, address, company, status, contacted):
        if self.enabled and (key := self.links.key(address, company)):
            self.people.setdefault(key, []).append((address.lower(), status, contacted))

    def busy(self, lead, follow):
        if not self.enabled:
            return False
        for address, status, contacted in self.people.get(self.links.key(lead.email, lead.company), ()):
            if address == lead.email.lower():
                continue
            if status in ANSWERED:
                return True
            recent = contacted and self.now - utc(contacted) < FIRM_WAIT
            if not follow and recent and status in (LeadStatus.CONTACTED, LeadStatus.OUT_OF_OFFICE):
                return True
        return False


def limits(c):
    total = min(160, max(0, c.daily_email_limit))
    follow = min(60, max(0, int(total * c.followup_percentage)))
    return min(100, max(0, c.daily_new_leads), total - follow), follow


def usage(db, c, now):
    tz = ZoneInfo(c.timezone)
    local = now.replace(tzinfo=timezone.utc).astimezone(tz)
    midnight = utc(local.replace(hour=0, minute=0, second=0, microsecond=0))
    counts = Counter()
    for row in db.query(Dispatch).filter(Dispatch.owner_id == c.owner_id, Dispatch.started >= midnight):
        reserve(counts, row.account_id, row.step_number > 1, row.campaign_id)
    # Manual inbox replies also consume daily mailbox capacity.
    for (aid,) in db.query(EmailEvent.email_account_id).join(Campaign).filter(
            Campaign.owner_id == c.owner_id, EmailEvent.timestamp >= midnight,
            EmailEvent.event_type == EmailEventType.SENT, EmailEvent.sequence_step_id == None):
        counts['account', aid] += 1
    return counts


def reserve(counts, aid, follow, cid):
    counts['account', aid, follow] += 1
    counts['account', aid] += 1
    counts['campaign', cid, follow] += 1


def room(counts, c, a, follow):
    cap = a.daily_limit
    if a.health_status == 'THROTTLED':
        cap = min(cap, a.daily_limit // 2)
    if a.is_warming_up:
        cap = min(cap, WARMUP_SCHEDULE.get(a.warmup_day_number, a.daily_limit))
    return (a.is_active and a.health_status != 'PAUSED' and a.owner_id == c.owner_id
            and counts['account', a.id] < min(16, a.daily_limit, cap)
            and counts['account', a.id, follow] < (6 if follow else 10)
            and counts['campaign', c.id, follow] < limits(c)[follow])


def _schedule_campaign_emails(db, campaign):
    from app.models.workspace import Contact, Preferences
    c = campaign
    db.flush()
    prefs = db.get(Preferences,c.owner_id)
    if prefs and prefs.paused:
        return
    holds = {row.email for row in db.query(Contact.email).filter_by(owner=c.owner_id,hold=True)}
    now = datetime.utcnow()
    span = window(c, now)
    accounts = {x.email_account_id: x.email_account for x in c.email_accounts
                if x.is_active and x.email_account and x.email_account.is_active}
    if not span or now >= span[1] or not accounts:
        return
    start, end = max(now, span[0]), span[1]
    sequences = list(c.sequences)
    counts = usage(db, c, now)
    pending = set()
    first_addresses = {addr for (addr,) in db.query(Dispatch.address).filter_by(owner_id=c.owner_id, step_number=1)}
    
    for se, step in db.query(ScheduledEmail, SequenceStep).join(
            SequenceStep, ScheduledEmail.sequence_step_id == SequenceStep.id).filter(
            ScheduledEmail.campaign_id == c.id, ScheduledEmail.is_sent == False,
            ScheduledEmail.is_cancelled == False).order_by(ScheduledEmail.id):
        if se.lead and se.lead.email.lower() in holds:
            pending.add(se.lead_id)
            continue
        if se.email_account_id not in accounts or se.lead_id in pending:
            se.is_cancelled, se.cancel_reason = True, "duplicate_or_unassigned"
            continue
        pending.add(se.lead_id)
        if step.step_number == 1 and se.lead:
            first_addresses.add(se.lead.email.lower())
        if utc(se.scheduled_for) < end:
            reserve(counts, se.email_account_id, step.step_number > 1, c.id)

    firms = Firms(db, c.owner_id, now, (prefs.rules or {}).get("one_per_firm", True) if prefs else True)
    for queued in db.query(Lead).join(ScheduledEmail).join(Campaign, Campaign.id == Lead.campaign_id).filter(
            Campaign.owner_id == c.owner_id, Lead.status == LeadStatus.NEW,
            ScheduledEmail.is_sent == False, ScheduledEmail.is_cancelled == False):
        firms.add(queued.email, queued.company, LeadStatus.CONTACTED, now)
    planned = []
    for follow in (True, False):
        status = LeadStatus.CONTACTED if follow else LeadStatus.NEW
        leads = db.query(Lead).filter_by(campaign_id=c.id, is_deleted=False, status=status).order_by(
            Lead.contacted_at, Lead.id)
        for lead in leads:
            available = [a for a in accounts.values() if room(counts, c, a, follow)]
            if not available:
                break
            if lead.email.lower() in holds:
                continue
            if (not follow and lead.email.lower() in first_addresses) or lead.id in pending or blocked(db, c.owner_id, lead.email) or is_dead(db, c.owner_id, lead.email):
                continue
            if firms.busy(lead, follow):
                continue
            seq = lead.sequence or _assign_sequence_variant(db, lead, sequences)
            if not seq or seq.campaign_id != c.id:
                continue
            step = next((s for s in seq.steps if s.step_number == lead.current_step + 1), None)
            if not step or (step.step_number > 1) != follow or db.get(Dispatch, (lead.id, step.step_number)):
                continue
            earliest = max(start, eligible_at(lead, step))
            if earliest >= end:
                continue
            if follow:
                a = accounts.get(sender(db, lead))
                if a not in available:
                    continue
            else:
                a = min(available, key=lambda x: (counts['account', x.id, False], counts['account', x.id], x.id))
            reserve(counts, a.id, follow, c.id)
            if not follow:
                first_addresses.add(lead.email.lower())
                firms.add(lead.email, lead.company, LeadStatus.CONTACTED, now)
            planned.append((lead.id, step.id, a.id, earliest))
    for index, (lid, sid, aid, earliest) in enumerate(planned):
        when = earliest + (end - earliest) * ((index + 0.25) / len(planned))
        db.add(ScheduledEmail(lead_id=lid, sequence_step_id=sid, campaign_id=c.id,
                              email_account_id=aid, scheduled_for=when))
    db.flush()


def reschedule_pending_emails(db, campaign_id):
    c = db.get(Campaign, campaign_id)
    db.query(ScheduledEmail).filter_by(campaign_id=campaign_id, is_sent=False,
        is_cancelled=False).update(dict(is_cancelled=True, cancel_reason="replanned"))
    if c and c.status == CampaignStatus.ACTIVE:
        _schedule_campaign_emails(db, c)


def cancel_pending_emails_for_lead(db: Session, lead_id: int, reason: str = "replied"):
    """Cancel ALL pending scheduled emails for a lead (called on reply/unsubscribe)."""
    pending = db.query(ScheduledEmail).filter(
        ScheduledEmail.lead_id == lead_id,
        ScheduledEmail.is_sent == False,
        ScheduledEmail.is_cancelled == False,
    ).all()

    count = len(pending)
    for se in pending:
        se.is_cancelled = True
        se.cancel_reason = reason

    if count:
        logger.info(f"Cancelled {count} pending emails for lead {lead_id} (reason: {reason})")

    db.flush()
    return count


def recalculate_campaign_schedule(db: Session, campaign_id: int):
    """
    Re-calculate scheduled emails when campaign settings change.
    delegates scheduling/limits to reschedule_pending_emails.
    """
    reschedule_pending_emails(db, campaign_id)


def apply_campaign_change_event(db: Session, event_id: int):
    from app.models import CampaignChangeEvent, ScheduledEmail, Campaign, SequenceStep, EmailAccount
    event = db.query(CampaignChangeEvent).get(event_id)
    if not event or event.applied_at is not None:
        return
        
    campaign = db.query(Campaign).get(event.campaign_id)
    if not campaign:
        return
        
    if event.change_type == "daily_email_limit":
        old_val = int(event.old_value) if event.old_value else 50
        new_val = int(event.new_value) if event.new_value else 50
        if new_val < old_val:
            today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
            today_end = today_start + timedelta(days=1)
            scheduled_today = db.query(ScheduledEmail).filter(
                ScheduledEmail.campaign_id == campaign.id,
                ScheduledEmail.is_sent == False,
                ScheduledEmail.is_cancelled == False,
                ScheduledEmail.scheduled_for >= today_start,
                ScheduledEmail.scheduled_for < today_end
            ).all()
            
            if len(scheduled_today) > new_val:
                excess_count = len(scheduled_today) - new_val
                cancelled_count = 0
                for se in scheduled_today[-excess_count:]:
                    se.is_cancelled = True
                    se.cancel_reason = "campaign_limit_reduced"
                    cancelled_count += 1
                event.cascade_result = f"Cancelled {cancelled_count} excess emails for today"
            else:
                event.cascade_result = "No excess emails found to cancel today"
        else:
            event.cascade_result = "Daily limit increased"

    elif event.change_type in ("sending_window", "active_days", "timezone"):
        recalculate_campaign_schedule(db, campaign.id)
        rescheduled_count = db.query(ScheduledEmail).filter(
            ScheduledEmail.campaign_id == campaign.id,
            ScheduledEmail.is_sent == False,
            ScheduledEmail.is_cancelled == False,
        ).count()
        event.cascade_result = f"Rescheduled {rescheduled_count} future emails"
        
    elif event.change_type == "sequence_step_deleted":
        step_id = int(event.new_value)
        to_cancel = db.query(ScheduledEmail).filter(
            ScheduledEmail.campaign_id == campaign.id,
            ScheduledEmail.sequence_step_id == step_id,
            ScheduledEmail.is_sent == False,
            ScheduledEmail.is_cancelled == False,
        ).all()
        for se in to_cancel:
            se.is_cancelled = True
            se.cancel_reason = "sequence_step_deleted"
        event.cascade_result = f"Cancelled {len(to_cancel)} scheduled emails for deleted step"
        
    elif event.change_type == "sequence_step_edited":
        recalculate_campaign_schedule(db, campaign.id)
        event.cascade_result = "Recalculated schedule due to step edits"
        
    else:
        event.cascade_result = "No cascade action required"
        
    event.applied_at = datetime.utcnow()
    db.commit()

