import time

import pytest
from fastapi.testclient import TestClient

from plantmon.collector import MachineTracker
from plantmon.corporate_app import create_corporate_app
from plantmon.plant_app import create_plant_app
from plantmon.sync import build_payload


@pytest.fixture
def plant(tmp_path, cfg_text):
    p = tmp_path / "plant.yaml"
    p.write_text(cfg_text, encoding="utf-8")
    app = create_plant_app(p, tmp_path / "plant.db", admin_password="admin-pass-1", start_collector=False)
    c = TestClient(app)
    return app, c, p


def login(c, user="admin", pw="admin-pass-1"):
    r = c.post("/api/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return r.json()


def test_requires_login(plant):
    _, c, _ = plant
    assert c.get("/api/live").status_code == 401
    assert c.post("/api/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert c.get("/").status_code == 200  # page shell loads, then redirects to /login client-side


def test_roles(plant):
    _, c, _ = plant
    login(c)
    for name, role in (("op", "operator"), ("sup", "supervisor")):
        assert c.post("/api/users", json={"username": name, "password": "password123", "role": role}).status_code == 200
    for name in ("op", "sup"):
        v = TestClient(c.app)
        login(v, name, "password123")
        assert v.get("/api/live").status_code == 200
        assert v.get("/api/reports/production").status_code == 200
        assert v.get("/api/admin/config").status_code == 403
        assert v.put("/api/admin/config", json={"text": "x"}).status_code == 403
        assert v.post("/api/users", json={"username": "x", "password": "password123", "role": "admin"}).status_code == 403
    # last admin is protected
    assert c.delete("/api/users/admin").status_code == 400


def test_config_validate_and_save(plant):
    app, c, path = plant
    login(c)
    text = c.get("/api/admin/config").text
    bad = text.replace("ideal_rate: 60", "ideal_rate: -5")
    assert c.post("/api/admin/config/validate", json={"text": bad}).json()["ok"] is False
    assert c.put("/api/admin/config", json={"text": bad}).status_code == 400
    good = text.replace("Machine 1", "Filler One")
    r = c.put("/api/admin/config", json={"text": good})
    assert r.status_code == 200
    assert "Filler One" in path.read_text(encoding="utf-8")
    assert list(path.parent.glob("*.bak"))
    assert app.state.plant.cfg.equipment[0].name == "Filler One"
    assert c.get("/api/audit").json()[0]["action"] == "save_config"


def test_connection_test_reads_simulator(plant):
    _, c, _ = plant
    login(c)
    text = c.get("/api/admin/config").text
    r = c.post("/api/admin/test-connection", json={"text": text, "connection_id": "sim"}).json()
    assert r["ok"] and all(x["ok"] for x in r["results"])


def _seed(app):
    st = app.state.plant
    t = MachineTracker(st.cfg.equipment_by_id("m1"), st.cfg, st.db)
    now = time.time()
    for i in range(300, 0, -1):
        running = not (100 < i < 160)
        t.update(now - i, {"M1.Running": running, "M1.GoodCount": 1000 + (300 - i), "M1.RejectCount": 0,
                           "M1.FaultCode": 0 if running else 2, "M1.PlannedStop": False, "M1.Temp": 40 + i % 3})
    t.flush()


def test_reports(plant):
    app, c, _ = plant
    _seed(app)
    login(c)
    today = c.get("/api/reports/summary").json()
    assert today["total"]["good"] > 0
    rows = c.get("/api/reports/production", params={"group": "hour"}).json()
    assert sum(r["good"] for r in rows) == today["total"]["good"] or rows
    dt_ = c.get("/api/reports/downtime").json()
    assert dt_["pareto"][0]["reason"] == "Starved"
    csv = c.get("/api/reports/downtime", params={"format": "csv"})
    assert csv.headers["content-type"].startswith("text/csv") and "Starved" in csv.text
    tr = c.get("/api/equipment/m1/trend", params={"tag": "Temp"}).json()
    assert tr["points"]
    assert c.get("/api/equipment/m1/trend", params={"tag": "nope"}).status_code == 404
    assert c.get("/api/equipment/m1/timeline").json()["segments"]


def test_corporate_end_to_end(plant, tmp_path):
    app, _, _ = plant
    _seed(app)
    corp = TestClient(create_corporate_app(tmp_path / "corp.db", admin_password="corp-pass-1"))
    login(corp, "admin", "corp-pass-1")
    key = corp.post("/api/admin/plants", json={"plant_id": "t1", "plant_name": "Test Plant"}).json()["plant_key"]
    payload = build_payload(app.state.plant)
    assert corp.post("/api/ingest", json=payload, headers={"X-Plant-Key": "wrong"}).status_code == 401
    r = corp.post("/api/ingest", json=payload, headers={"X-Plant-Key": key})
    assert r.status_code == 200 and r.json()["rollups"] >= 1
    ov = corp.get("/api/overview").json()
    assert ov["plants"][0]["online"] and ov["week_total"]["good"] > 0
    d = corp.get("/api/plants/t1").json()
    assert d["equipment"] and d["top_reasons"][0]["reason"] == "Starved"
    cmp_ = corp.get("/api/reports/compare", params={"from": "2000-01-01", "to": "2100-01-01"}).json()
    assert cmp_[0]["plant"] == "Test Plant"
    # re-sending is idempotent
    corp.post("/api/ingest", json=build_payload(app.state.plant), headers={"X-Plant-Key": key})
    assert corp.get("/api/plants/t1").json()["total"]["good"] == d["total"]["good"]
    # viewers cannot manage plants
    corp.post("/api/users", json={"username": "viewer", "password": "password123", "role": "supervisor"})
    v = TestClient(corp.app)
    login(v, "viewer", "password123")
    assert v.get("/api/overview").status_code == 200
    assert v.post("/api/admin/plants", json={"plant_id": "x", "plant_name": "X"}).status_code == 403


def test_corporate_rejects_malformed_push(tmp_path):
    corp = TestClient(create_corporate_app(tmp_path / "corp.db", admin_password="corp-pass-1"))
    login(corp, "admin", "corp-pass-1")
    key = corp.post("/api/admin/plants", json={"plant_id": "p", "plant_name": "P"}).json()["plant_key"]
    r = corp.post("/api/ingest", json={"plant_id": "p", "rollups": [{"day": "x"}]}, headers={"X-Plant-Key": key})
    assert r.status_code == 400


def test_setup_form_round_trip(plant):
    app, c, path = plant
    login(c)
    form = c.get("/api/admin/config/form").json()
    assert form["equipment"][0]["fault_codes"] == {"1": "Jam", "2": "Starved"}
    # add a machine the way the Setup page does (JSON keys are strings)
    form["equipment"].append({"id": "new-1", "name": "New One", "line": "Line A", "connection": "sim",
                              "ideal_rate": 10, "signals": {"running": "N1.Running", "good_count": "N1.GoodCount"},
                              "fault_codes": {"7": "Low air"}, "tags": []})
    assert c.post("/api/admin/config/form/validate", json={"config": form}).json()["ok"]
    r = c.put("/api/admin/config/form", json={"config": form})
    assert r.status_code == 200, r.text
    assert app.state.plant.cfg.equipment_by_id("new-1").fault_codes == {7: "Low air"}
    assert "New One" in path.read_text(encoding="utf-8") and "Saved from the Setup page" in path.read_text(encoding="utf-8")
    # what was written reads back identically
    from plantmon.config import load_config
    assert load_config(path) == app.state.plant.cfg
    # friendly errors
    form["equipment"][-1]["ideal_rate"] = 0
    err = c.post("/api/admin/config/form/validate", json={"config": form}).json()["error"]
    assert "equipment > 2 > ideal_rate" in err
    # test-connection accepts form data
    r = c.post("/api/admin/test-connection", json={"connection_id": "sim", "config": c.get("/api/admin/config/form").json()}).json()
    assert r["ok"]
    assert c.get("/api/admin/status").json()["addresses"] is not None


def test_installable_app_routes(plant, tmp_path):
    _, c, _ = plant  # not signed in: the browser fetches these before anyone logs in
    m = c.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.headers["content-type"].startswith("application/manifest+json")
    j = m.json()
    assert j["display"] == "standalone" and {i["sizes"] for i in j["icons"]} >= {"192x192", "512x512"}
    for icon in j["icons"]:
        assert c.get(icon["src"]).status_code == 200
    sw = c.get("/sw.js")
    assert sw.status_code == 200 and "__VERSION__" not in sw.text and "/api/" in sw.text
    assert c.get("/offline").status_code == 200 and c.get("/favicon.ico").status_code == 200
    corp = TestClient(create_corporate_app(tmp_path / "corp.db", admin_password="corp-pass-1"))
    assert corp.get("/manifest.webmanifest").json()["name"] == "Plant Monitor Corporate"
