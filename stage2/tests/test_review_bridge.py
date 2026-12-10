from fastapi.testclient import TestClient
from app.api import app
H={"Authorization":"Bearer test-admin-token-not-a-real-secret"}
c=TestClient(app)
def mk():
    r=c.post("/reviews",json={"task_id":"t1","version_id":"v1","source_sha":"a"*64},headers=H); assert r.status_code==201; return r.json()["id"]
def test_flow_pass():
    i=mk(); assert c.post(f"/reviews/{i}/start",headers=H).status_code==200
    r=c.post(f"/reviews/{i}/verdict",json={"version_id":"v1","source_sha":"a"*64,"reviewer":"gpt","verdict":"PASS"},headers=H); assert r.json()["state"]=="PASS"
    assert c.post(f"/reviews/{i}/verdict",json={"version_id":"v1","source_sha":"a"*64,"reviewer":"x","verdict":"FAIL"},headers=H).status_code==409
def test_sha_mismatch():
    i=mk(); assert c.post(f"/reviews/{i}/verdict",json={"version_id":"v1","source_sha":"b"*64,"reviewer":"g","verdict":"PASS"},headers=H).status_code==409
def test_fail_rework():
    orig=c.post("/tasks",json={"objective":"orig obj","title":"orig"},headers=H).json()
    r=c.post("/reviews",json={"task_id":orig["id"],"version_id":"v1","source_sha":"a"*64},headers=H); i=r.json()["id"]; r=c.post(f"/reviews/{i}/verdict",json={"version_id":"v1","source_sha":"a"*64,"reviewer":"g","verdict":"FAIL","findings":["x"]},headers=H)
    rw=c.get(f"/tasks/{r.json()['rework_task_id']}",headers=H).json()
    assert rw["parent_task_id"]==orig["parent_task_id"]
def test_needs_info_and_auth():
    i=mk(); assert c.post(f"/reviews/{i}/verdict",json={"version_id":"v1","source_sha":"a"*64,"reviewer":"g","verdict":"NEEDS_INFO"},headers=H).json()["state"]=="NEEDS_INFO"
    assert c.get("/reviews").status_code in (401,403)
def test_idempotent_create():
    mk(); r=c.post("/reviews",json={"task_id":"t1","version_id":"v1","source_sha":"a"*64},headers=H); assert r.status_code==201
def test_fail_missing_orig():
    r=c.post("/reviews",json={"task_id":"nope","version_id":"v9","source_sha":"c"*64},headers=H); i=r.json()["id"]
    assert c.post(f"/reviews/{i}/verdict",json={"version_id":"v9","source_sha":"c"*64,"verdict":"FAIL"},headers=H).status_code==409
def test_bad_sha():
    assert c.post("/reviews",json={"task_id":"t","version_id":"v","source_sha":"xyz"},headers=H).status_code==422
def test_input_bounds():
    i=mk()
    assert c.post(f"/reviews/{i}/verdict",json={"version_id":"v1","source_sha":"a"*64,"verdict":"PASS","findings":[" "]},headers=H).status_code==422
    assert c.post(f"/reviews/{i}/verdict",json={"version_id":"v1","source_sha":"a"*64,"verdict":"PASS","findings":["x"*2001]},headers=H).status_code==422
    assert c.post("/reviews",json={"task_id":"t","version_id":"v","source_sha":"A"*64},headers=H).status_code==422
def test_cancel_states():
    i=mk(); assert c.post(f"/reviews/{i}/cancel",headers=H).status_code==200
    assert c.post(f"/reviews/{i}/cancel",headers=H).status_code==409
def test_cancel_in_progress():
    r=c.post("/reviews",json={"task_id":"tc","version_id":"v1","source_sha":"d"*64},headers=H); i=r.json()["id"]
    c.post(f"/reviews/{i}/start",headers=H)
    assert c.post(f"/reviews/{i}/cancel",headers=H).status_code==200
def test_cancel_terminal_rejected():
    r=c.post("/reviews",json={"task_id":"tt","version_id":"v1","source_sha":"e"*64},headers=H); i=r.json()["id"]
    c.post(f"/reviews/{i}/verdict",json={"version_id":"v1","source_sha":"e"*64,"verdict":"PASS"},headers=H)
    assert c.post(f"/reviews/{i}/cancel",headers=H).status_code==409
