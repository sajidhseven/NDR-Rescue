"""Explicitly simulated contract. Not a record of a real TMS response."""
import json, time
import httpx
from app.tms import TMS

def event(reason="CUSTOMER_NOT_REACHABLE",lang="en",awb="AWB_TEST_001",ndr="NDR_TEST_001",city="Mumbai"):
    return {"awb":awb,"ndr_id":ndr,"reason_code":reason,"brand":"Test brand","customer":{"preferred_language":lang},"address":{"city":city},"courier_remark":""}

class FakeTMS:
    def __init__(self,events=None):
        self.events=events or [event()]
        self.writes=[]; self.applied={}; self.reads=[]; self.lose_once=False; self.always_fail=False; self.retry_on_get=False; self.rate_once=False; self.invalid_pin=False
    def handler(self,r):
        path=r.url.path; token=r.headers.get("Authorization"); self.reads.append((r.method,path,token))
        if r.method=="GET" and path=="/v1/ndr":
            if self.rate_once:
                self.rate_once=False; return httpx.Response(429,headers={"Retry-After":"1"})
            if self.retry_on_get:
                self.retry_on_get=False; return httpx.Response(500)
            awb=r.url.params.get("awb")
            if awb: return httpx.Response(200,json={"data":[e for e in self.events if e["awb"]==awb],"next_page":None})
            page=int(r.url.params.get("page","1")); chunk=self.events[(page-1)*50:page*50]
            return httpx.Response(200,json={"data":chunk,"next_page":page+1 if page*50<len(self.events) else None})
        if path.startswith("/v1/pincodes/"):
            return httpx.Response(200,json={"serviceable":not self.invalid_pin})
        if r.method=="GET" and path.startswith("/v1/shipments/"):
            return httpx.Response(200,json={"timeline":[]})
        if r.method=="POST" and path.startswith("/v1/shipments/"):
            aid=r.headers.get("Idempotency-Key"); data=json.loads(r.content)
            assert aid
            self.writes.append((path,aid,data,token))
            if self.always_fail: return httpx.Response(500)
            is_new=aid not in self.applied
            self.applied.setdefault(aid,(path,data,token))
            if self.lose_once and is_new:
                self.lose_once=False
                raise httpx.ReadTimeout("simulated lost response",request=r)
            return httpx.Response(200,json={"status":"ok"})
        return httpx.Response(404)
    def factory(self,store):
        return lambda tenant:TMS(store,tenant,base="https://mock.test",transport=httpx.MockTransport(self.handler),sleep=lambda _:None)
