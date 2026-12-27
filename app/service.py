"""Durable workflow. All consequential writes follow explicit validation + confirmation.
Run one process per persistent data directory; striped locks serialize each conversation.
"""
import time, uuid, json, threading
from datetime import timedelta
from . import config, language as L, copy, policy
from .tms import TMS, TMSError

TERMINAL={"RESOLVED","RTO_CONFIRMED","OPTED_OUT","CLOSED","HUMAN_TAKEOVER"}
class Service:
    def __init__(self,store,tms_factory=None,clock=time.time,today=policy.today_ist,sleep=time.sleep,model=L.model_intent,reminder=config.REMINDER,escalate=config.ESCALATE,brands=None):
        self.s=store; self.make_tms=tms_factory or (lambda tenant:TMS(store,tenant))
        self.clock=clock; self.today=today; self.sleep=sleep; self.model=model
        self.reminder=reminder; self.escalate=escalate; self.brands=brands if brands is not None else policy.load_brand_policies(config.BRAND_CONFIG); self.locks=[threading.RLock() for _ in range(128)]
    def brand_policy(self,brand):
        return self.brands.get(brand,policy.BrandPolicy(reminder_seconds=self.reminder,escalation_seconds=self.escalate))
    def lock(self,key): return self.locks[hash(key)%len(self.locks)]
    def set(self,cid,**fields):
        fields["updated"]=self.clock()
        self.s.execute("UPDATE conversations SET "+",".join(k+"=?" for k in fields)+" WHERE id=?",tuple(fields.values())+(cid,))
    def reply(self,cid,text,role="agent"):
        self.s.add_msg(cid,role,text,self.clock())
        self.s.event(cid,role+"_message","Message stored in conversation",self.clock())
        return [text]
    def start(self,tenant,event):
        # Only consume the documented pack's NDR shape; malformed upstream rows fail closed.
        if not isinstance(event,dict) or not all(isinstance(event.get(k),str) and event[k] for k in ("awb","ndr_id","reason_code")):
            raise TMSError("malformed NDR record")
        awb=event["awb"]; ndr=event["ndr_id"]
        with self.lock(tenant+ndr):
            row=self.s.one("SELECT * FROM conversations WHERE tenant=? AND ndr_id=?",(tenant,ndr))
            if row: return row["id"],[m["text"] for m in self.s.messages(row["id"]) if m["role"]=="agent"][:1]
            customer=event.get("customer") or {}; addr=event.get("address") or {}
            lang=customer.get("preferred_language") or "en"
            brand=str(event.get("brand") or "Unknown"); settings=self.brand_policy(brand)
            if lang not in settings.languages: lang="en" if "en" in settings.languages else sorted(settings.languages)[0]
            # An opt-out belongs to the shipment across NDRs, not just one conversation.
            prior=self.s.one("SELECT id FROM conversations WHERE tenant=? AND awb=? AND state='OPTED_OUT'",(tenant,awb))
            cid=uuid.uuid4().hex; now=self.clock()
            state="OPTED_OUT" if prior else "AWAITING_CUSTOMER"
            initial=copy.opening(event["reason_code"],str(event.get("courier_remark") or ""),lang)
            if settings.tone=="warm": initial={"en":"Thanks for your time. ","hi":"आपके समय के लिए धन्यवाद। ","hinglish":"Aapke samay ke liye shukriya. ","ta":"உங்கள் நேரத்திற்கு நன்றி. "}[lang]+initial
            with self.s.db() as c:
                c.execute("""INSERT INTO conversations(id,tenant,awb,ndr_id,reason,brand,lang,city,state,created,updated,due)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",(cid,tenant,awb,ndr,event["reason_code"],str(event.get("brand") or "Unknown"),lang,str(addr.get("city") or ""),state,now,now,None if prior else now+settings.reminder_seconds))
                c.execute("INSERT INTO timeline(cid,kind,detail,ts) VALUES (?,?,?,?)",(cid,"ingested","NDR received",now))
                if not prior:
                    c.execute("INSERT INTO messages(cid,role,text,ts) VALUES (?,?,?,?)",(cid,"agent",initial,now))
                    c.execute("INSERT INTO timeline(cid,kind,detail,ts) VALUES (?,?,?,?)",(cid,"contacted","Simulated chat opened",now))
            return cid,[] if prior else [initial]
    def from_awb(self,awb,key):
        tenant=self.s.tenant(key)
        with self.make_tms(tenant) as t: event=t.lookup(awb)
        if not event: raise LookupError("NDR not found")
        return self.start(tenant,event)
    def sync(self,key):
        tenant=self.s.tenant(key)
        with self.lock("sync:"+tenant):
            count=0
            try:
                with self.make_tms(tenant) as t:
                    for e in t.feed(): self.start(tenant,e); count+=1
                self.s.execute("INSERT INTO sync VALUES (?,?,NULL) ON CONFLICT(tenant) DO UPDATE SET last_success=excluded.last_success,last_error=NULL",(tenant,self.clock()))
            except TMSError as e:
                self.s.execute("INSERT INTO sync VALUES (?,NULL,?) ON CONFLICT(tenant) DO UPDATE SET last_error=excluded.last_error",(tenant,str(e)))
                raise
            return count
    def propose(self,row,kind,payload):
        cid=row["id"]; lang=row["lang"]
        if kind not in self.brand_policy(row["brand"]).actions:
            self.set(cid,state="HUMAN_TAKEOVER",proposed=None); self.s.event(cid,"escalated","Brand policy requires human review")
            return self.reply(cid,copy.say(lang,"handoff"))
        if not policy.validate(kind,payload,self.today()):
            return self.reply(cid,copy.say(lang,"invalid_date" if kind=="reattempt" else "clarify"))
        self.set(cid,state="AWAITING_CONFIRMATION",proposed=json.dumps({"kind":kind,"payload":payload}),pending_details=None)
        self.s.event(cid,"proposal",kind+" proposed; awaiting confirmation",self.clock())
        return self.reply(cid,copy.say(lang,"confirm",detail=copy.detail(lang,kind,payload)))
    def begin_action(self,row,kind,payload,*,optout=False):
        if not policy.validate(kind,payload,self.today()): return self.reply(row["id"],copy.say(row["lang"],"invalid_date"))
        cid=row["id"]; now=self.clock(); aid=uuid.uuid4().hex
        # Durably record before external side effects. A crash here is recoverable.
        with self.s.db() as c:
            c.execute("BEGIN IMMEDIATE")
            if optout:
                # Do not replace an uncertain prior action; defer opt-out write with own stable key.
                c.execute("UPDATE actions SET status='uncertain_suppressed',updated=? WHERE cid=? AND status IN ('pending','uncertain')",(now,cid))
            c.execute("INSERT INTO actions(id,cid,kind,payload,status,created,updated,next_try) VALUES (?,?,?,?,?,?,?,?)",(aid,cid,kind,json.dumps(payload),"pending",now,now,now))
            c.execute("UPDATE conversations SET state=?,due=NULL,proposed=NULL,updated=? WHERE id=?",("OPTED_OUT" if optout else "ACTION_PENDING",now,cid))
            c.execute("INSERT INTO timeline(cid,kind,detail,ts) VALUES (?,?,?,?)",(cid,"opt_out" if optout else "confirmed",kind+" authorized",now))
        if optout:
            # Immediate local stop persists even if the TMS is unreachable.
            self.reply(cid,copy.say(row["lang"],"optout"))
            self.run_action(aid,interactive=True)
            return [copy.say(row["lang"],"optout")]
        return self.run_action(aid,interactive=True)
    def run_action(self,aid,interactive=False):
        action=self.s.one("SELECT * FROM actions WHERE id=?",(aid,))
        if not action or action["status"] not in {"pending","uncertain"}: return []
        cid=action["cid"]
        row=self.s.snapshot(cid); kind=action["kind"]; payload=json.loads(action["payload"])
        if row["state"] in {"HUMAN_TAKEOVER","OPTED_OUT","CLOSED"} and kind!="opt-out":
            self.s.execute("UPDATE actions SET status='uncertain_suppressed' WHERE id=?",(aid,)); return []
        lang=row["lang"]; opt=kind=="opt-out"; previously_uncertain=action["status"]=="uncertain"
        if action["attempts"]>=8:
            self.s.event(cid,"attention","Retry budget exhausted; inspect TMS and reconcile manually")
            if not opt: self.set(cid,state="HUMAN_TAKEOVER")
            self.s.execute("UPDATE actions SET status='needs_review',next_try=NULL WHERE id=?",(aid,))
            return [] if opt else self.reply(cid,copy.say(lang,"pending"))
        # An unattempted stale/invalid schedule must not be written. A previously attempted
        # write cannot be presumed failed; preserve it for manual reconciliation.
        if not policy.validate(kind,payload,self.today()):
            self.s.execute("UPDATE actions SET status='needs_review',next_try=NULL WHERE id=?",(aid,))
            if not opt: self.set(cid,state="HUMAN_TAKEOVER")
            return [] if opt else self.reply(cid,copy.say(lang,"pending"))
        max_attempts=3 if interactive else 1
        for i in range(max_attempts):
            now=self.clock()
            self.s.execute("UPDATE actions SET attempts=attempts+1,status='uncertain',updated=? WHERE id=?",(now,aid))
            self.s.event(cid,"write_attempt",kind+"; stable action "+aid,now)
            try:
                with self.make_tms(row["tenant"]) as t:
                    if previously_uncertain:
                        try:
                            t.shipment(row["awb"])
                            self.s.event(cid,"reconciliation","Shipment fetched; replaying documented idempotency key to establish result",now)
                        except TMSError:
                            self.s.event(cid,"reconciliation","Shipment read unavailable; same-key retry",now)
                    t.write(row["awb"],kind,payload,aid)
                # A documented successful HTTP response to the same idempotent write is acknowledgement.
                with self.s.db() as c:
                    c.execute("UPDATE actions SET status='succeeded',updated=?,last_error=NULL,next_try=NULL WHERE id=?",(self.clock(),aid))
                    if opt:
                        c.execute("UPDATE conversations SET state='OPTED_OUT',updated=? WHERE id=?",(self.clock(),cid))
                    else:
                        c.execute("UPDATE conversations SET state=?,outcome=?,resolved=?,updated=? WHERE id=?",
                            ("RTO_CONFIRMED" if kind=="rto" else "RESOLVED",kind,self.clock(),self.clock(),cid))
                    c.execute("INSERT INTO timeline(cid,kind,detail,ts) VALUES (?,?,?,?)",(cid,"write_success",kind+" acknowledged by TMS",self.clock()))
                return [] if opt else self.reply(cid,copy.say(lang,"done",detail=copy.detail(lang,kind,payload)))
            except TMSError as e:
                uncertain=previously_uncertain or e.uncertain
                retryable=uncertain or e.status==429 or e.status==408 or e.status=="transport"
                if not retryable:
                    self.s.execute("UPDATE actions SET status='failed',last_error=?,updated=?,next_try=NULL WHERE id=?",(str(e),self.clock(),aid))
                    self.s.event(cid,"write_failed",str(e),self.clock())
                    if not opt: self.set(cid,state="HUMAN_TAKEOVER")
                    return [] if opt else self.reply(cid,copy.say(lang,"failed"))
                previously_uncertain=uncertain
                delay=max(1, e.retry_after or 1, 2**i)
                self.s.execute("UPDATE actions SET status=?,last_error=?,updated=?,next_try=? WHERE id=?",("uncertain" if uncertain else "pending",str(e),self.clock(),self.clock()+delay,aid))
                self.s.event(cid,"retry",str(e),self.clock())
                if i+1<max_attempts and delay<=5: self.sleep(delay); continue
                break
        if not opt: self.set(cid,state="ACTION_RECONCILIATION")
        return [] if opt else self.reply(cid,copy.say(lang,"pending"))
    def inbound(self,cid,text,msgid=None):
        if not isinstance(text,str) or not text.strip() or len(text)>2400: raise ValueError("Invalid message")
        with self.lock(cid):
            row=self.s.snapshot(cid)
            if not row: raise LookupError("Conversation not found")
            if msgid:
                previous=self.s.one("SELECT reply FROM inbound_ids WHERE cid=? AND msgid=?",(cid,msgid))
                if previous: return json.loads(previous["reply"] or "[]")
                self.s.execute("INSERT INTO inbound_ids(cid,msgid) VALUES (?,?)",(cid,msgid))
            result=self._inbound(row,text)
            if msgid: self.s.execute("UPDATE inbound_ids SET reply=? WHERE cid=? AND msgid=?",(json.dumps(result),cid,msgid))
            return result
    def _inbound(self,row,text):
        cid=row["id"]; state=row["state"]
        # Once opted out even duplicate STOP gets no response.
        if state=="OPTED_OUT": return []
        lang=L.detect(text,row["lang"])
        self.s.add_msg(cid,"customer",text,self.clock())
        self.s.event(cid,"customer_message","Customer message received",self.clock())
        self.set(cid,lang=lang,replied=1,due=None); row.update(lang=lang)
        if L.optout(text): return self.begin_action(row,"opt-out",{},optout=True)
        if state in TERMINAL or state in {"ACTION_PENDING","ACTION_RECONCILIATION"}: return []
        if lang not in self.brand_policy(row["brand"]).languages:
            self.set(cid,state="HUMAN_TAKEOVER",proposed=None); self.s.event(cid,"escalated","Brand language requires human review")
            return self.reply(cid,copy.say(lang,"handoff"))
        if L.injection(text): return self.reply(cid,copy.say(lang,"redirect"))
        intent=L.classify(text)
        if intent=="abuse":
            self.set(cid,state="HUMAN_TAKEOVER",proposed=None); self.s.event(cid,"escalated","Abuse: polite handoff")
            return self.reply(cid,copy.say(lang,"abuse"))
        if intent in {"redirect","no_promise"}: return self.reply(cid,copy.say(lang,intent))
        if state=="AWAITING_CONFIRMATION" and row["proposed"]:
            proposal=json.loads(row["proposed"])
            if L.confirmed(text):
                return self.begin_action(row,proposal["kind"],proposal["payload"])
            if L.negated(text):
                self.set(cid,state="COLLECTING_DETAILS",proposed=None,pending_details=None)
                return self.reply(cid,copy.say(lang,"clarify"))
            # A changed instruction invalidates old confirmation.
            self.set(cid,state="COLLECTING_DETAILS",proposed=None)
        existing=json.loads(row["pending_details"] or "{}")
        today=self.today(); d,slot=L.date_slot(text,today)
        # Optional model helps only when local input is ambiguous, never approves an action.
        if intent=="unknown" and not d and not slot and not existing:
            inferred=self.model(text,lang)
            if usage:=inferred.get("usage"): self.s.event(cid,"model_usage",json.dumps(usage),self.clock())
            inferred_intent=inferred.get("intent","unknown")
            if inferred_intent in {"prepaid","rto","address","reattempt","redirect"}: intent=inferred_intent
            if type(inferred.get("day_offset")) is int: d=(today+timedelta(days=inferred["day_offset"])).isoformat()
            slot=inferred.get("slot") or slot
        if intent=="rto": return self.propose(row,"rto",{"reason":"Customer confirmed refusal"})
        if intent=="prepaid": return self.propose(row,"payment-mode",{"mode":"prepaid"})
        if intent=="redirect": return self.reply(cid,copy.say(lang,"redirect"))
        if intent=="address" or (existing.get("kind")=="address") or (row["reason"]=="ADDRESS_ISSUE" and not(d or slot)):
            old={k:v for k,v in existing.items() if k!="kind"} if existing.get("kind")=="address" else {}
            p=L.address_details(text,old)
            p.setdefault("city",row["city"])
            self.set(cid,state="COLLECTING_DETAILS",pending_details=json.dumps({"kind":"address",**p}))
            if p.get("pincode") and not __import__("re").fullmatch(r"[1-9]\d{5}",p["pincode"]):
                return self.reply(cid,copy.say(lang,"pin_invalid"))
            if not policy.validate("address",p,today): return self.reply(cid,copy.say(lang,"address_more"))
            try:
                with self.make_tms(row["tenant"]) as t: serviceable=t.serviceable(p["pincode"])
            except TMSError:
                self.set(cid,state="HUMAN_TAKEOVER"); self.s.event(cid,"escalated","Pincode serviceability unavailable")
                return self.reply(cid,copy.say(lang,"pin_pending"))
            if not serviceable: return self.reply(cid,copy.say(lang,"pin_invalid"))
            return self.propose(row,"address",p)
        if d or slot or existing.get("kind")=="reattempt" or intent=="reattempt":
            d=d or existing.get("date"); slot=slot or existing.get("slot")
            self.set(cid,state="COLLECTING_DETAILS",pending_details=json.dumps({"kind":"reattempt","date":d,"slot":slot}))
            if d and not policy.valid_date(d,today): return self.reply(cid,copy.say(lang,"invalid_date"))
            if d and slot: return self.propose(row,"reattempt",{"date":d,"slot":slot,"note":"Customer confirmed via delivery chat"})
            return self.reply(cid,copy.say(lang,"slot"))
        if L.confirmed(text): return self.reply(cid,copy.say(lang,"slot"))
        return self.reply(cid,copy.say(lang,"clarify"))
    def takeover(self,cid):
        with self.lock(cid):
            row=self.s.snapshot(cid)
            if not row: raise LookupError("Conversation not found")
            if row["state"]=="OPTED_OUT": raise ValueError("Customer opted out")
            if row["state"] in {"RESOLVED","RTO_CONFIRMED","CLOSED"}: raise ValueError("Conversation closed")
            self.set(cid,state="HUMAN_TAKEOVER",due=None,proposed=None)
            self.s.execute("UPDATE actions SET status='uncertain_suppressed',next_try=NULL WHERE cid=? AND status IN ('pending','uncertain')",(cid,))
            self.s.event(cid,"takeover","Human now owns conversation; automated writes disabled")
    def manual(self,cid,text):
        with self.lock(cid):
            row=self.s.snapshot(cid)
            if not row: raise LookupError("Conversation not found")
            if row["state"]!="HUMAN_TAKEOVER": raise ValueError("Take over first")
            if not text.strip() or len(text)>2400: raise ValueError("Invalid message")
            if L.classify(text)=="no_promise" or __import__("re").search(r"\b(?:otp|cvv|card number|password)\b",text,__import__("re").I):
                raise ValueError("Message violates global safety policy")
            return self.reply(cid,text,"human")
    def tick(self):
        now=self.clock()
        for row in self.s.all("SELECT id FROM conversations WHERE due<=? AND state='AWAITING_CUSTOMER'",(now,)):
            cid=row["id"]
            with self.lock(cid):
                row=self.s.snapshot(cid)
                if row["state"]!="AWAITING_CUSTOMER" or row["due"] is None or row["due"]>now: continue
                # Update and reminder message share a transaction: no duplicate after restart.
                with self.s.db() as c:
                    if row["reminded"]:
                        c.execute("UPDATE conversations SET state='HUMAN_TAKEOVER',due=NULL,updated=? WHERE id=?",(now,cid))
                        c.execute("INSERT INTO timeline(cid,kind,detail,ts) VALUES (?,?,?,?)",(cid,"escalated","No response after one reminder",now))
                    else:
                        c.execute("UPDATE conversations SET reminded=1,due=?,updated=? WHERE id=?",(now+self.brand_policy(row["brand"]).escalation_seconds,now,cid))
                        c.execute("INSERT INTO messages(cid,role,text,ts) VALUES (?,?,?,?)",(cid,"agent",copy.say(row["lang"],"reminder"),now))
                        c.execute("INSERT INTO timeline(cid,kind,detail,ts) VALUES (?,?,?,?)",(cid,"reminder","One reminder sent",now))
        for a in self.s.all("SELECT id,cid FROM actions WHERE status IN ('pending','uncertain') AND next_try<=?",(now,)):
            with self.lock(a["cid"]):
                self.run_action(a["id"])
