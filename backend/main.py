from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes import router
from app.api.workspace import router as workspace_router
from app.core.database import engine
from app.models import Base

app = FastAPI(
    title="ColdReach API",
    description="Cold email campaign management platform",
    version="1.0.0",
)

# CORS Configuration
from app.core.config import settings
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Create tables AFTER app is defined
Base.metadata.create_all(bind=engine)

app.include_router(router, prefix="/api")
app.include_router(workspace_router, prefix="/api")

@app.get("/health")
def health():
    import os
    return {"status": "ok", "instance": os.environ.get("CR_INSTANCE")}

def upgrade_safety_data():
    from app.core.database import SessionLocal
    from app.core.encryption import seal_token
    from app.models import EmailAccount, Lead, Campaign, Dispatch, EmailEvent, EmailEventType, SequenceStep
    from app.services.safety import suppress, BLOCKED
    with SessionLocal() as db:
        for a in db.query(EmailAccount):
            if a.oauth_token and "encrypted" not in a.oauth_token:
                a.oauth_token = seal_token(a.oauth_token)
        for lead in db.query(Lead).filter(Lead.status.in_(BLOCKED)):
            suppress(db, lead.campaign.owner_id, lead.email, lead.status)
        for event, step, lead, c in db.query(EmailEvent, SequenceStep, Lead, Campaign).join(
                SequenceStep, SequenceStep.id == EmailEvent.sequence_step_id).join(
                Lead, Lead.id == EmailEvent.lead_id).join(Campaign, Campaign.id == Lead.campaign_id).filter(
                EmailEvent.event_type == EmailEventType.SENT, EmailEvent.email_account_id != None):
            if not db.get(Dispatch, (lead.id, step.step_number)):
                db.add(Dispatch(lead_id=lead.id, step_number=step.step_number, account_id=event.email_account_id,
                                campaign_id=c.id, owner_id=c.owner_id, address=lead.email.lower(), state="SENT",
                                started=event.timestamp))
                db.flush()
        db.commit()


upgrade_safety_data()
