"""Optional local-only sync. Only the dedicated status tab is written."""
import json
import time
from urllib.parse import quote
import httpx
from jose import jwt
from app.core.config import ROOT, settings
from app.core.database import SessionLocal
from app.models import Campaign, Lead, Dispatch, EmailAccount, Suppression, LeadStatus
from app.schemas import LeadCreate
from app.services.safety import suppress, blocked

TOKEN = "https://oauth2.googleapis.com/token"
HEADER = ["campaign_id", "email", "sender", "status", "step", "sent_utc", "reply_utc", "review"]


def session():
    info = json.loads((ROOT / ".local" / "sheets.json").read_text())
    now = int(time.time())
    assertion = jwt.encode({"iss":info["client_email"], "iat":now, "exp":now+1800,
        "aud":TOKEN, "scope":"https://www.googleapis.com/auth/spreadsheets"},
        info["private_key"], algorithm="RS256")
    response = httpx.post(TOKEN, data={"grant_type":"urn:ietf:params:oauth:grant-type:jwt-bearer",
                                      "assertion":assertion}, timeout=15)
    response.raise_for_status()
    return httpx.Client(headers={"Authorization":"Bearer "+response.json()["access_token"]}, timeout=20)


def ingest(db, c, values):
    if not values:
        raise ValueError("Missing queue header")
    keys = [str(k).strip().lower().replace(" ","_") for k in values[0]]
    if not {"approved","email"} <= set(keys) or len(set(keys)) != len(keys):
        raise ValueError("Queue needs unique email and approved headers")
    for row in values[1:]:
        fields = dict(zip(keys, [str(x).strip() for x in row]))
        approved = fields.pop("approved","").lower()
        addr = fields.pop("email","").lower()
        if not addr:
            continue
        if approved in ("stop","unsubscribe"):
            suppress(db, c.owner_id, addr, LeadStatus.DO_NOT_CONTACT)
            continue
        if approved not in ("yes","true") or blocked(db, c.owner_id, addr):
            continue
        if db.query(Lead).filter_by(campaign_id=c.id, email=addr).first():
            continue
        standard = {key:fields.pop(key,"") for key in ("first_name","last_name","company","website")}
        try:
            payload = LeadCreate(email=addr, custom_fields=fields, **standard)
        except ValueError:
            continue
        db.add(Lead(campaign_id=c.id, **payload.model_dump()))
        db.flush()


def report(db, c):
    rows = [HEADER]
    for lead in db.query(Lead).filter_by(campaign_id=c.id, is_deleted=False).order_by(Lead.id):
        claims = db.query(Dispatch).filter_by(lead_id=lead.id).order_by(Dispatch.step_number).all()
        sender = db.get(EmailAccount, claims[0].account_id) if claims else None
        status = db.get(Suppression, (c.owner_id, lead.email.lower()))
        rows.append([c.id, lead.email, sender.email if sender else "",
            status.reason if status else lead.status.value, lead.current_step,
            str(lead.contacted_at or ""), str(lead.replied_at or ""),
            "CHECK SENT" if any(r.state == "REVIEW" for r in claims) else ""])
    return rows


def sync():
    if not settings.SHEET_ID:
        return
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + quote(settings.SHEET_ID, safe="") + "/values/"
    with SessionLocal() as db, session() as client:
        c = db.get(Campaign, settings.SHEET_CAMPAIGN_ID)
        if not c or c.owner.email.lower() != settings.SHEET_OWNER.lower():
            raise ValueError("Check sheet campaign and owner")
        queue = client.get(base + quote("'ColdReach Queue'!A:AZ"))
        queue.raise_for_status()
        ingest(db, c, queue.json().get("values", []))
        db.commit()
        target = base + quote("'ColdReach Status'!A:H")
        previous = client.get(target)
        previous.raise_for_status()
        old = previous.json().get("values", [])
        if old and old[0] != HEADER:
            raise ValueError("Status tab is not reserved for ColdReach")
        rows = report(db, c)
        rows += [[""]*8 for _ in range(len(old)-len(rows))]
        client.put(target, params={"valueInputOption":"RAW"}, json={"values":rows}).raise_for_status()
