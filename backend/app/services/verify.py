"""Mailbox checks from this computer. Asks the recipient's own mail server and hangs up before any message is sent.

Verdicts: valid (that mailbox was accepted, a made-up one was not), catch_all (the server accepts anything, so
nobody can tell), invalid (the server says it does not exist, or the domain takes no mail), unknown (no clear
answer, such as a refusal aimed at us). Unknown is never reported as invalid."""
import ipaddress
import re
import secrets
import smtplib
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import dns.exception
import dns.resolver

VALID, CATCH_ALL, INVALID, UNKNOWN = "valid", "catch_all", "invalid", "unknown"
SYNTAX = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]", re.I)
GONE = re.compile(r"\b5\.1\.(0|1|10|6)\b|\b5\.4\.1\b.*recipient address rejected|no such (user|mailbox|recipient|address|person)|(user|recipient|mailbox|address|account)[^.]{0,40}"
                  r"(unknown|not found|does ?n[o']t exist|not exist|unavailable|invalid|disabled|inactive)|unknown (user|recipient|mailbox|address)|"
                  r"invalid (user|recipient|mailbox|address)|no mailbox", re.I | re.S)
REFUSED = re.compile(r"\b5\.7\.|spamhaus|barracuda|blacklist|blocklist|block list|\bblocked\b|dnsbl|\brbl\b|reputation|policy|\bptr\b|reverse dns|"
                     r"authenticat|relay|rate limit|too many|banned|helo|sender|your ip|client host", re.I)
PAUSE = 1.0        # seconds between questions to one mail provider
AT_ONCE = 8        # providers asked in parallel
GIVE_UP = 2        # refusals in a row before leaving a provider alone
RETRY = 420        # some servers answer only on a second visit, a few minutes later
PORT = 25
REFUSAL = "This mail provider refuses checks from home internet connections"
LATER = "The mail server asked to try again later"
greeting = {}      # our public address, as mail servers report it


def lookup(name, kind):
    """Records, [] when there are none, None when the lookup itself failed."""
    resolver = dns.resolver.Resolver()
    resolver.lifetime = 6
    try:
        return list(resolver.resolve(name, kind))
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except dns.exception.DNSException:
        return None


def mail_servers(domain):
    """(hosts, problem). Falls back to the domain itself, as mail servers do."""
    found = lookup(domain, "MX")
    if found is None:
        return [], (UNKNOWN, "The domain lookup failed")
    hosts = [str(r.exchange).rstrip(".").lower() for r in sorted(found, key=lambda r: r.preference)]
    if found and not any(hosts):
        return [], (INVALID, "The domain says it accepts no email")
    if hosts:
        return [h for h in hosts if h], None
    own = lookup(domain, "A")
    if own is None:
        return [], (UNKNOWN, "The domain lookup failed")
    return ([domain], None) if own else ([], (INVALID, "The domain has no mail server"))


def provider(host):
    return ".".join(host.split(".")[-2:])


def connect(hosts):
    """First server that answers. Only public addresses are contacted."""
    for host in hosts[:3]:
        for r in (lookup(host, "A") or [])[:2]:
            if not ipaddress.ip_address(r.address).is_global:
                continue
            smtp = smtplib.SMTP(timeout=12)
            try:
                code, text = smtp.connect(r.address, PORT)
                if code == 220:
                    smtp.local_hostname = f"[{greeting.get('ip') or smtp.sock.getsockname()[0]}]"
                    smtp.ehlo_or_helo_if_needed()
                    seen = re.search(rb"\[(\d+(?:\.\d+){3})\]", smtp.ehlo_resp or smtp.helo_resp or b"")
                    if seen and not greeting:
                        greeting["ip"] = seen[1].decode()
                        smtp.local_hostname = f"[{greeting['ip']}]"
                        smtp.ehlo()
                    return smtp
                smtp.close()
                return code, text
            except (OSError, smtplib.SMTPException):
                smtp.close()
    return None


def judge(code, text):
    """What one answer to RCPT TO means."""
    text = text.decode(errors="replace") if isinstance(text, bytes) else str(text)
    if code in (250, 251):
        return VALID, "The mail server accepted this mailbox"
    if 500 <= code < 600 and GONE.search(text) and not (REFUSED.search(text) and not re.search(r"5\.1\.1|5\.4\.1", text)):
        return INVALID, "The mail server says this mailbox does not exist"
    if 400 <= code < 500:
        return UNKNOWN, LATER
    return UNKNOWN, REFUSAL if REFUSED.search(text) else "The mail server would not answer"


def check_domain(domain, addresses, hosts=None, wait=time.sleep):
    """{address: (verdict, reason)} for one domain, over a single polite conversation."""
    if hosts is None:
        hosts, problem = mail_servers(domain)
        if problem:
            return dict.fromkeys(addresses, problem)
    out, smtp = {}, None
    try:
        smtp = connect(hosts)
        if smtp is None:
            return dict.fromkeys(addresses, (UNKNOWN, "The mail server did not answer"))
        if isinstance(smtp, tuple) or smtp.docmd("MAIL", "FROM:<>")[0] != 250:
            return dict.fromkeys(addresses, (UNKNOWN, "The mail server would not answer"))
        made_up, why = judge(*smtp.docmd("RCPT", f"TO:<{secrets.token_hex(9)}@{domain}>"))
        for address in addresses:
            if why == REFUSAL:
                out[address] = UNKNOWN, REFUSAL
                continue
            wait(PAUSE)
            verdict, reason = judge(*smtp.docmd("RCPT", f"TO:<{address}>"))
            if verdict == VALID and made_up == VALID:
                verdict, reason = CATCH_ALL, "This server accepts any address, so the mailbox cannot be confirmed"
            elif verdict == VALID and made_up == UNKNOWN:
                verdict, reason = UNKNOWN, "The mail server gave mixed answers"
            out[address] = verdict, reason
    except (OSError, smtplib.SMTPException):
        pass
    finally:
        if isinstance(smtp, smtplib.SMTP):
            try:
                smtp.quit()
            except (OSError, smtplib.SMTPException):
                smtp.close()
    return {a: out.get(a, (UNKNOWN, "The mail server ended the check early")) for a in addresses}


def run(addresses, save, stop=None, wait=time.sleep):
    """Check any number of addresses. `save` gets each domain's results as they arrive, from this thread's workers."""
    stop = stop or threading.Event()
    domains, groups = defaultdict(list), defaultdict(list)
    for a in dict.fromkeys(a.strip().lower() for a in addresses):
        if SYNTAX.fullmatch(a) and ".." not in a:
            domains[a.rpartition("@")[2]].append(a)
        else:
            save({a: (INVALID, "This is not a valid email address")})

    def locate(domain):
        return domain, *(([], None) if stop.is_set() else mail_servers(domain))

    with ThreadPoolExecutor(AT_ONCE) as pool:
        for domain, hosts, problem in pool.map(locate, domains):
            if problem:
                save(dict.fromkeys(domains[domain], problem))
            elif hosts:
                groups[provider(hosts[0])].append((domain, hosts))

        def ask(group):
            refusals = 0
            for domain, hosts in group:
                if stop.is_set():
                    return
                if refusals >= GIVE_UP:
                    save(dict.fromkeys(domains[domain], (UNKNOWN, REFUSAL)))
                    continue
                found = check_domain(domain, domains[domain], hosts, wait)
                refusals = refusals + 1 if all(r == REFUSAL for _, r in found.values()) else 0
                save(found)
                wait(PAUSE)
        list(pool.map(ask, sorted(groups.values(), key=len, reverse=True)))


# ── Results, shared by every campaign ────────────────────────────────────────

WORDS = {VALID: {"valid", "deliverable", "ok", "safe", "good", "verified", "email_ok", "safe to send"},
         INVALID: {"invalid", "undeliverable", "bad", "bounce", "bounced", "not valid", "email_disabled", "dead", "rejected"},
         CATCH_ALL: {"catch-all", "catch all", "catchall", "catch_all", "accept_all", "accept-all", "accept all", "risky", "ok_for_all"}}


def word(value):
    value = str(value or "").strip().lower()
    return next((k for k, names in WORDS.items() if value in names), UNKNOWN)


def record(db, owner, results, source):
    """Saves verdicts. An unclear answer never replaces a clear one."""
    from datetime import datetime
    from app.models.workspace import EmailCheck
    keys = list(results)
    old = {}
    for i in range(0, len(keys), 500):
        old.update((r.email, r) for r in db.query(EmailCheck).filter(EmailCheck.owner == owner, EmailCheck.email.in_(keys[i:i + 500])))
    for email, (status, reason) in results.items():
        row = old.get(email)
        if row and status == UNKNOWN and row.status != UNKNOWN:
            continue
        if not row:
            row = EmailCheck(owner=owner, email=email)
            db.add(row)
        row.status, row.reason, row.source, row.checked = status, reason, source, datetime.utcnow()
    db.commit()


def known(db, owner):
    """{address: (verdict, reason)}, using our checks first and then results that came with the import."""
    from app.models import Campaign, Lead
    from app.models.workspace import EmailCheck
    ours = {r.email: (r.status, r.reason) for r in db.query(EmailCheck).filter_by(owner=owner)}
    for email, fields in db.query(Lead.email, Lead.custom_fields).join(Campaign).filter(Campaign.owner_id == owner, Lead.is_deleted == False):
        email, fields = email.strip().lower(), fields or {}
        if ours.get(email, (UNKNOWN,))[0] != UNKNOWN:
            continue
        verdict = word(fields.get("bouncer_status"))
        # An old accept-all flag is only a fallback, once our own check has had its turn.
        if verdict == UNKNOWN and email in ours and word(fields.get("bouncer_acceptall") == "yes" and "catch-all") == CATCH_ALL:
            verdict = CATCH_ALL
        if verdict != UNKNOWN:
            ours[email] = verdict, "From the check that came with your import"
    return ours


def is_dead(db, owner, email):
    from app.models.workspace import EmailCheck
    row = db.query(EmailCheck).filter_by(owner=owner, email=email.strip().lower()).first()
    return bool(row and row.status == INVALID)


def read_csv(text):
    """Verdicts from another verifier's file. Finds the address and result columns by name."""
    import csv
    import io
    rows = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    names = {(n or "").strip().lower(): n for n in rows.fieldnames or []}
    address = next((names[n] for n in names if n in ("email", "email address", "e-mail", "address", "emails")), None)
    result = next((names[n] for n in ("status", "result", "verdict", "state", "verification", "verification status", "email status",
                                      "validation", "deliverability", "quality") if n in names), None)
    if not address or not result:
        raise ValueError("The file needs an email column and a status or result column")
    return {r[address].strip().lower(): (word(r[result]), "Imported result: " + str(r[result]).strip()[:60])
            for r in rows if SYNTAX.fullmatch((r[address] or "").strip())}


# ── Background job, one per person ───────────────────────────────────────────

jobs, guard = {}, threading.Lock()


def start(owner, addresses, session):
    with guard:
        job = jobs.get(owner)
        if job and job["thread"].is_alive():
            return job
        job = jobs[owner] = dict(total=len(addresses), done=0, stop=threading.Event(), waiting=False, error="")
        job["thread"] = threading.Thread(target=work, args=(job, owner, addresses, session), daemon=True)
        job["thread"].start()
        return job


def work(job, owner, addresses, session):
    lock, later = threading.Lock(), []

    def save(results, again=False):
        with lock, session() as db:
            record(db, owner, results, "ColdReach")
            if not again:
                job["done"] += len(results)
                later.extend(a for a, (_, reason) in results.items() if reason == LATER)

    try:
        run(addresses, save, job["stop"])
        if later and not job["stop"].is_set():
            job["waiting"] = True
            if not job["stop"].wait(RETRY):
                run(later, lambda r: save(r, True), job["stop"])
    except Exception as error:
        job["error"] = type(error).__name__
        import logging
        logging.exception("Verification failed")
    finally:
        job["waiting"] = False
