"""Entry point sets up isolated mail and database from the original suite."""
import test_coldreach as base
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta
from fastapi.testclient import TestClient
from app.core.security import get_current_user
from app.models.workspace import Contact, Preferences
from app.models import User, Dispatch, ScheduledEmail, SequenceStep, Lead, Campaign, LeadStatus
from app.services import reply_detector
from app.workers.tasks import send_due_emails


class WorkspaceTests(unittest.TestCase):
    setUp=base.Tests.setUp
    seed=base.Tests.seed

    def client(self):
        def current():
            return User(id=self.uid,email="fake@example.com")
        self.uid=1
        base.app.dependency_overrides[get_current_user]=current
        self.addCleanup(base.app.dependency_overrides.clear)
        return TestClient(base.app, base_url="http://testserver/api/workspace/")

    def test_contact_and_pipeline(self):
        self.seed()
        c=self.client()
        people=c.get("").json()["contacts"]
        self.assertEqual(len(people),1)
        person=c.post("contacts",json={"name":"A B","email":"a@example.com"}).json()
        path="contacts/"+str(person["id"])
        self.assertTrue(c.patch(path,json={"value":2500,"due":"2027-03-04","stage":"Qualified","research":{"decision_maker":True,"team_fit":True}}).is_success)
        self.assertEqual(c.get(path).json()["score"],35)
        self.assertEqual(c.patch(path,json={"stage":"Invalid"}).status_code,422)
        self.assertEqual(c.post(path+"/enroll/1").status_code,409)
        self.db.get(Campaign,1).status="PAUSED"
        self.db.commit()
        self.assertEqual(c.post(path+"/enroll/1").status_code,409)
        c.patch(path,json={"permission":"Requested via form","opener":"Hello!"})
        self.assertTrue(c.post(path+"/enroll/1").is_success)
        self.assertEqual(self.db.query(Lead).filter_by(email="a@example.com").one().custom_fields["personalization"],"Hello!")
        self.assertEqual(c.post(path+"/enroll/1").status_code,409)
        self.uid=2
        self.assertEqual(c.get(path).status_code,404)
        self.assertEqual(c.get("").json()["contacts"],[])
        self.assertEqual(c.get("queue").json(),[])
        self.assertEqual(c.post(path+"/suppress").status_code,404)

    def test_review_gate(self):
        self.seed()
        c=self.client()
        c.get("")
        c.put("rules",json={"review":True,"permission":True})
        item=c.get("queue").json()[0]
        self.assertIn("Permission missing",item["errors"])
        path="queue/"+str(item["id"])
        data={"action":"approve","fingerprint":item["fingerprint"]}
        self.assertEqual(c.post(path,json=data).status_code,409)
        c.patch("contacts/1",json={"permission":"requested"})
        base.settings.LIVE_SEND=True
        self.assertEqual(send_due_emails.run()["sent"],0)
        self.assertEqual(c.post(path,json=data).status_code,200)
        self.db.get(SequenceStep,1).body="Changed"
        self.db.commit()
        self.assertEqual(send_due_emails.run()["sent"],0)
        self.assertEqual(c.post(path,json=data).status_code,409)
        data["fingerprint"]=c.get("queue").json()[0]["fingerprint"]
        self.assertEqual(c.post(path,json=data).status_code,200)
        self.assertEqual(send_due_emails.run()["sent"],1)
        self.assertEqual(c.get("").json()["series"][-1]["SENT"],1)

    def test_hold_pause_and_suppress(self):
        self.seed()
        c=self.client()
        c.get("")
        base.settings.LIVE_SEND=True
        c.post("pause/true")
        self.assertEqual(send_due_emails.run()['sent'],0)
        c.post("pause/false")
        item=c.get("queue").json()[0]
        self.assertTrue(c.post("queue/1",json=dict(action="hold",fingerprint=item["fingerprint"])).is_success)
        self.assertEqual(send_due_emails.run()['sent'],0)
        self.assertTrue(c.post("contacts/1/suppress").is_success)
        self.assertEqual(c.get("queue").json(),[])
        self.smtp.assert_not_called()

    def test_reminder(self):
        self.seed(1,0,1)
        c=self.client()
        c.get("")
        c.put("rules",json={"advance":True,"remind":True})
        reply_detector.process_message(self.db,self.db.get(base.EmailAccount,1),b'From: f0-0@example.com\r\n\r\nTell me more')
        self.db.commit()
        x=c.get("contacts/1").json()
        self.assertEqual(x["stage"],"Interested")
        self.assertTrue(x['due'])

    def test_backup(self):
        import sqlite3, pathlib
        from cryptography.fernet import Fernet
        self.seed()
        c=self.client()
        name=c.post("backup").json()["file"]
        buf=Fernet(base.settings.ENCRYPTION_KEY).decrypt((pathlib.Path(base.tmp.name)/'backups'/name).read_bytes())
        path=pathlib.Path(base.tmp.name)/'restore.sqlite'
        path.write_bytes(buf)
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute("pragma quick_check").fetchone()[0],"ok")
            self.assertEqual(conn.execute("select count(*) from leads").fetchone()[0],1)

    def test_knowledge(self):
        self.seed()
        c=self.client()
        c.get("")
        self.assertTrue(c.put("knowledge",json={"offer":"approved","model":"example"}).is_success)
        with patch('httpx.post') as post:
            post.return_value.json.return_value={"response":"draft"}
            self.assertEqual(c.post("draft/1/email").json()["draft"],"draft")
            self.assertIn('approved',post.call_args.kwargs['json']['prompt'])
        self.smtp.assert_not_called()


    def test_stable_preview(self):
        from email import message_from_string
        self.seed()
        c=self.client()
        c.get("")
        step=self.db.get(SequenceStep,1)
        step.body="{Hello|Hey|Hi} {{first_name}}"
        self.db.commit()
        msg=c.get("queue").json()[0]
        self.assertEqual(msg["body"],c.get("queue").json()[0]["body"])
        base.settings.LIVE_SEND=True
        self.assertEqual(send_due_emails.run()["sent"],1)
        sent=message_from_string(self.smtp.return_value.sendmail.call_args.args[2])
        self.assertEqual(sent.get_payload(decode=True).decode(),msg["body"])

    def test_reschedule(self):
        self.seed()
        c=self.client()
        c.get("")
        item=c.get("queue").json()[0]
        # API validates the actual UTC campaign schedule, independently of the mocked scheduler.
        now=datetime.utcnow()
        monday=(now+timedelta(days=7-now.weekday())).replace(hour=10,minute=30,second=0,microsecond=0)
        body=dict(action="schedule",fingerprint=item["fingerprint"],at=monday.isoformat()+"Z")
        self.assertTrue(c.post("queue/1",json=body).is_success)
        self.assertEqual(c.get("queue").json()[0]["at"],body["at"])
        body["at"]=(datetime.utcnow()-timedelta(hours=2)).isoformat()+"Z"
        self.assertEqual(c.post("queue/1",json=body).status_code,422)

if __name__=="__main__":
    unittest.main(verbosity=2)
