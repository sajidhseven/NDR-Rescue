"""Verified documentation contract; actual authenticated response shape awaits sandbox access."""
import time, random, httpx
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from .config import BASE

class TMSError(Exception):
    def __init__(self,status,uncertain=False,retry_after=None):
        self.status=status
        self.uncertain=uncertain
        self.retry_after=retry_after
        super().__init__(f"TMS error: {status}")

class TMS:
    def __init__(self,store,tenant,base=BASE,transport=None,sleep=time.sleep,clock=time.time):
        self.store=store; self.tenant=tenant; self.sleep=sleep; self.clock=clock
        self.client=httpx.Client(base_url=base,headers={"Authorization":"Bearer "+store.key(tenant)},timeout=10,transport=transport)
    def close(self): self.client.close()
    def __enter__(self): return self
    def __exit__(self,*_): self.close()
    def request(self,method,path,params=None,payload=None,action_id=None,attempts=3):
        writing=method!="GET"
        if writing and not action_id: raise ValueError("write requires stable idempotency key")
        headers={"Idempotency-Key":action_id} if action_id else {}
        last=None
        for n in range(attempts):
            while wait:=self.store.rate_wait(self.tenant,self.clock()): self.sleep(wait)
            delay=min(8, .5 * 2**n)+random.random()*.2
            try:
                res=self.client.request(method,path,params=params,json=payload,headers=headers)
                if 200<=res.status_code<300:
                    if writing and res.status_code==202: raise TMSError("accepted but not verified",True)
                    if not res.content: return {}
                    try: return res.json()
                    except ValueError: raise TMSError("invalid JSON",writing)
                if res.status_code not in (408,429) and res.status_code<500: raise TMSError(res.status_code,False)
                last=TMSError(res.status_code,writing and res.status_code!=429)
                if res.status_code==429:
                    value=res.headers.get("Retry-After","")
                    try: delay=max(delay,float(value))
                    except ValueError:
                        try: delay=max(delay,(parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds())
                        except (ValueError,TypeError): pass
            except httpx.TransportError:
                last=TMSError("transport",writing)
            if last: last.retry_after=delay
            if n+1<attempts:
                if delay>60: break # persist and defer rather than hold a request indefinitely
                self.sleep(delay)
        raise last or TMSError("retry budget exhausted",writing)
    @staticmethod
    def events(data):
        if isinstance(data,list): return data
        if isinstance(data,dict):
            for k in ("data","events","items","ndr","ndrs"):
                if isinstance(data.get(k),list): return data[k]
            if "awb" in data and "reason_code" in data: return [data]
        raise TMSError("unrecognized NDR response")
    def lookup(self,awb):
        data=self.request("GET","/v1/ndr",params={"awb":awb})
        return next((e for e in self.events(data) if e.get("awb")==awb),None)
    def feed(self):
        page=1; seen=set()
        while page is not None:
            if page in seen: raise TMSError("pagination cycle")
            seen.add(page)
            data=self.request("GET","/v1/ndr",params={"status":"open","page":page,"per_page":50})
            yield from self.events(data)
            if not isinstance(data,dict) or "next_page" not in data: raise TMSError("missing documented next_page")
            page=data["next_page"]
    def shipment(self,awb): return self.request("GET",f"/v1/shipments/{awb}")
    def serviceable(self,pincode):
        data=self.request("GET",f"/v1/pincodes/{pincode}")
        if isinstance(data,dict) and type(data.get("serviceable")) is bool: return data["serviceable"]
        raise TMSError("unrecognized serviceability response")
    def write(self,awb,kind,payload,action_id):
        return self.request("POST",f"/v1/shipments/{awb}/{kind}",payload=payload,action_id=action_id,attempts=1)
