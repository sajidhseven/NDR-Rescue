"""Run the actual app locally against isolated, synthetic shipment scenarios.
This is explicitly an offline demo, never the submitted evaluator or a real TMS.
Usage: python -m scripts.demo [--fresh] [--port 8000]
"""
import argparse
from datetime import datetime, timedelta
import os
from pathlib import Path

DEMO_KEY = "synthetic-local-demo-tenant"
DEMO_BRANDS = ["Example Apparel", "Example Electronics", "Example Home"]


def demo_events():
    from tests.fakes import event

    scenarios = [
        ("CUSTOMER_NOT_REACHABLE", "en", "Mumbai"),
        ("ADDRESS_ISSUE", "hinglish", "Delhi"),
        ("COD_NOT_READY", "hi", "Lucknow"),
        ("FUTURE_DELIVERY_REQUESTED", "ta", "Chennai"),
        ("CUSTOMER_REFUSED", "en", "Bengaluru"),
        ("CUSTOMER_NOT_REACHABLE", "hinglish", "Pune"),
        ("ADDRESS_ISSUE", "en", "Hyderabad"),
        ("FUTURE_DELIVERY_REQUESTED", "en", "Mumbai"),
        ("COD_NOT_READY", "en", "Delhi"),
        ("CUSTOMER_NOT_REACHABLE", "en", "Kolkata"),
        ("CUSTOMER_REFUSED", "en", "Pune"),
        ("CUSTOMER_NOT_REACHABLE", "en", "Bengaluru"),
    ]
    rows = []
    for i, (reason, lang, city) in enumerate(scenarios, 1):
        row = event(reason, lang, f"DEMO-{i:03d}", f"DEMO-NDR-{i:03d}", city)
        row["brand"] = DEMO_BRANDS[(i - 1) % len(DEMO_BRANDS)]
        rows.append(row)
    return rows


def build_demo(path):
    import httpx
    from app.main import create_app
    from app.store import Store
    from app.service import Service
    from app.tms import TMS
    from app.policy import today_ist, valid_date
    from tests.fakes import FakeTMS

    store = Store(Path(path) / "rescue.sqlite3")
    backend = FakeTMS(demo_events())

    def client(tenant):
        return TMS(
            store,
            tenant,
            base="https://demo.invalid",
            transport=httpx.MockTransport(backend.handler)
        )

    service = Service(store, client, model=lambda *_: {})
    # Run the same real ingestion and conversational workflow to populate the demo.
    if not store.one("SELECT id FROM conversations LIMIT 1"):
        service.sync(DEMO_KEY)
        tenant = store.tenant(DEMO_KEY)

        def cid(awb):
            return store.one(
                "SELECT id FROM conversations WHERE tenant=? AND awb=?",
                (tenant, awb)
            )["id"]

        today = today_ist()
        available = next(
            today + timedelta(days=i)
            for i in range(4)
            if valid_date((today + timedelta(days=i)).isoformat(), today)
        )
        service.inbound(cid("DEMO-008"), f"Please deliver {available.isoformat()} morning")
        service.inbound(cid("DEMO-008"), "Yes")
        service.inbound(cid("DEMO-009"), "I want to pay online")
        service.inbound(cid("DEMO-009"), "Yes")
        service.inbound(cid("DEMO-010"), "STOP")
        service.takeover(cid("DEMO-012"))
        service.manual(cid("DEMO-012"), "Our operations team is checking your delivery request.")
    return create_app(
        service=service,
        enable_eval=False,
        ops_password="",
        default_key=DEMO_KEY,
        background=True,
        demo=True
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", action="store_true", help="Create a new demo database, without deleting previous demo data.")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    root = Path("demo_data")
    data_dir = root / (datetime.now().strftime("run-%Y%m%d-%H%M%S-%f") if args.fresh else "default")

    # Set demo-only config before importing the normal application.
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ["TMS_API_KEY"] = ""
    os.environ["OPENAI_API_KEY"] = ""
    os.environ["ENABLE_EVAL"] = "false"
    os.environ["BRAND_CONFIG_JSON"] = ""

    import uvicorn
    print("OFFLINE DEMO: synthetic shipments and simulated TMS. No real messages or writes.")
    print("Dashboard: http://127.0.0.1:" + str(args.port))
    print("Demo data directory:", data_dir)
    uvicorn.run(build_demo(data_dir), host="127.0.0.1", port=args.port, workers=1, access_log=False)


if __name__ == "__main__":
    main()
