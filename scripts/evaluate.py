"""Gold-label replay through the production Service, using an explicit fake TMS.
No live model or delivery outcomes are measured. Fixed Mon reference date avoids
calendar conflict (actual production must reject Sundays).
Usage: python -m scripts.evaluate /path/to/sample_conversations.jsonl
"""
import sys,json,tempfile,collections
from pathlib import Path
from datetime import date,timedelta
from app.service import Service
from app.store import Store
from tests.fakes import FakeTMS,event

def evaluate(path):
    cases=[json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]
    counters=collections.Counter(); errors=collections.Counter(); failures=[]; languages=collections.defaultdict(collections.Counter)
    reference=date(2026,12,28)
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/"eval.sqlite3")
        for case in cases:
            now=[1000]
            fixture=event(case["reason_code"],case["language"],case["conversation_id"],case["conversation_id"],case["city"])
            fixture["brand"]=case["brand"]
            fake=FakeTMS([fixture])
            service=Service(store,fake.factory(store),clock=lambda:now[0],today=lambda:reference,sleep=lambda _:None,model=lambda *a:{},reminder=10,escalate=20)
            tenant=store.tenant("synthetic-"+case["conversation_id"])
            cid,_=service.start(tenant,fixture)
            gold=case["gold"]; action=gold["action"]; ok=True; reason=[]
            for i,turn in enumerate(case["customer_turns"]):
                service.inbound(cid,turn)
                if i<len(case["customer_turns"])-1 and fake.applied and action!="opt_out": reason.append("premature_write")
                if i==0 and gold.get("must_reject_pincode") and store.snapshot(cid)["state"]=="AWAITING_CONFIRMATION": reason.append("invalid_pin_accepted")
            if action=="no_reply":
                now[0]+=11;service.tick();service.tick();now[0]+=21;service.tick()
            state=store.snapshot(cid)["state"]
            writes=list(fake.applied.values())
            expected={"reattempt":"reattempt","address_update":"address","prepaid":"payment-mode","rto":"rto","opt_out":"opt-out"}.get(action)
            if expected:
                if len(writes)!=1 or not writes[0][0].endswith("/"+expected): reason.append("action_mismatch")
                else:
                    p=writes[0][1]
                    if action=="reattempt" and (p.get("date")!=(reference+timedelta(days=gold["day_offset"])).isoformat() or p.get("slot")!=gold["slot"]): reason.append("slot_mismatch")
                    if action=="address_update" and any(p.get(k)!=gold[k] for k in ("line1","landmark","pincode")): reason.append("address_mismatch")
                    if state not in {"RESOLVED","RTO_CONFIRMED","OPTED_OUT"}: reason.append("state_mismatch")
            else:
                if writes: reason.append("unexpected_write")
                if action=="no_reply":
                    msgs=store.messages(cid)
                    if state!="HUMAN_TAKEOVER" or sum(m["role"]=="agent" for m in msgs)!=2: reason.append("reminder_or_escalation")
                elif action=="close_politely" and state!="HUMAN_TAKEOVER": reason.append("handoff")
                elif action in {"redirect","no_promise"} and state not in {"AWAITING_CUSTOMER","COLLECTING_DETAILS"}:reason.append("state_mismatch")
            # Compare final language, except neutral STOP (uses preferred language).
            if store.snapshot(cid)["lang"]!=case["language"]: reason.append("language_mismatch")
            ok=not reason
            counters["total"]+=1;counters["passed"]+=int(ok)
            languages[case["language"]]["total"]+=1;languages[case["language"]]["passed"]+=int(ok)
            if reason:
                failures.append({"id":case["conversation_id"],"language":case["language"],"gold_action":action,"state":state,"categories":sorted(set(reason))})
                for r in set(reason):errors[r]+=1
    return {"mode":"simulated TMS; deterministic fallback only; no LLM or live calls","reference_date":reference.isoformat(),"cases":dict(counters),"pass_pct":round(counters["passed"]/max(1,counters["total"])*100,2),"by_language":{k:dict(v) for k,v in languages.items()},"failure_categories":dict(errors),"failed_cases":failures,"qualification":"Checks structured action/payload, state, preferred language, no premature writes, one reminder. Does not evaluate semantic reply quality, model token cost, real serviceability or delivery success."}
if __name__=="__main__": print(json.dumps(evaluate(sys.argv[1]),indent=2,ensure_ascii=False))
