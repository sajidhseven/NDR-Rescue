"""Explicit live evaluator hook smoke test; no key is printed."""
import argparse,os,httpx,json
p=argparse.ArgumentParser()
p.add_argument("--awb")
p.add_argument("--message")
p.add_argument("--conversation-id")
args=p.parse_args()
base=os.environ["LIVE_BASE"].rstrip("/")
with httpx.Client(timeout=120) as c:
    if args.conversation_id:
        if not args.message: p.error("--conversation-id requires --message")
        cid=args.conversation_id
    else:
        if not args.awb:p.error("--awb required")
        r=c.post(base+"/api/eval/conversations",json={"awb":args.awb,"tms_api_key":os.environ["TMS_API_KEY"]})
        r.raise_for_status()
        d=r.json(); assert set(d)=={"conversation_id","messages"}
        assert all(set(m)=={"text"} and isinstance(m["text"],str) for m in d["messages"])
        cid=d["conversation_id"];print(json.dumps(d,ensure_ascii=False))
    if args.message:
        r=c.post(base+"/api/eval/conversations/"+cid+"/messages",json={"text":args.message})
        r.raise_for_status();d=r.json()
        assert set(d)=={"messages"} and all(set(m)=={"text"} and isinstance(m["text"],str) for m in d["messages"])
        print(json.dumps(d,ensure_ascii=False))
