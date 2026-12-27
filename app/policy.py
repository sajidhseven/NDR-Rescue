"""Application policy is authoritative, not the model."""
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo
import re
from dataclasses import dataclass

ACTIONS = {"reattempt","address","payment-mode","rto","opt-out"}
LANGUAGES = {"en","hi","hinglish","ta"}
SLOTS = {"morning","afternoon","evening"}

@dataclass(frozen=True)
class BrandPolicy:
    tone: str = "professional"
    languages: frozenset = frozenset(LANGUAGES)
    actions: frozenset = frozenset(ACTIONS)
    reminder_seconds: int = 1800
    escalation_seconds: int = 3600
    def __post_init__(self):
        if self.tone not in {"professional","warm"} or not self.languages or not self.languages <= LANGUAGES or not self.actions <= ACTIONS or "opt-out" not in self.actions:
            raise ValueError("Invalid brand policy")
        if type(self.reminder_seconds) is not int or type(self.escalation_seconds) is not int or self.reminder_seconds < 1 or self.escalation_seconds < 1:
            raise ValueError("Invalid reminder timing")

def today_ist():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()

def valid_date(value, today=None):
    try: d = date.fromisoformat(value)
    except (TypeError, ValueError): return False
    today = today or today_ist()
    return today <= d <= today + timedelta(days=3) and d.weekday() != 6

def validate(action, payload, today=None):
    if action=="reattempt":
        return set(payload)=={"date","slot","note"} and valid_date(payload["date"],today) and payload["slot"] in SLOTS and isinstance(payload["note"],str)
    if action=="address":
        return set(payload)=={"line1","landmark","city","pincode"} and all(isinstance(payload[x],str) and 0<len(payload[x])<=350 for x in ("line1","landmark","city")) and bool(re.search(r"\d",payload["line1"])) and bool(re.fullmatch(r"[1-9]\d{5}",str(payload["pincode"])))
    if action=="payment-mode": return payload=={"mode":"prepaid"}
    if action=="rto": return payload=={"reason":"Customer confirmed refusal"}
    if action=="opt-out": return payload=={}
    return False

def load_brand_policies(value):
    """Optional JSON map keyed by brand; global restrictions cannot be overridden."""
    import json
    if not value: return {}
    raw=json.loads(value)
    if not isinstance(raw,dict): raise ValueError("Brand policies must be an object")
    result={}
    for brand,fields in raw.items():
        if not isinstance(brand,str) or not isinstance(fields,dict) or set(fields)-{"tone","languages","actions","reminder_seconds","escalation_seconds"}:
            raise ValueError("Invalid brand policy")
        values=dict(fields)
        for key in ("languages","actions"):
            if key in values:
                if not isinstance(values[key],list): raise ValueError("Expected list")
                values[key]=frozenset(values[key])
        result[brand]=BrandPolicy(**values)
    return result
