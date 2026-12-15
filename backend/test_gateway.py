"""Run against an isolated HTTP server with temporary credentials."""
import base64
import hashlib
import hmac
import json
import os
import tempfile
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError

def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(PVOM_DB=tmp+"/gateway.db",PVOM_ADMIN="test-admin",
                          PVOM_VIEWER="test-viewer",PVOM_OPERATOR="test-operator",
                          PVOM_GATEWAY_CHANNELS="eam",PVOM_WEBHOOK_SECRET="gateway-test")
        import server as s
        s.reset_state()
        srv=s.ThreadingHTTPServer(("127.0.0.1",0),s.Handler)
        threading.Thread(target=srv.serve_forever,daemon=True).start()

        def call(path, data=None, role="admin", signed=False, expected=200):
            body=json.dumps(data).encode() if data is not None else None
            headers={"Content-Type":"application/json"}
            if role:
                headers["Authorization"]="Basic "+base64.b64encode(f"{role}:test-{role}".encode()).decode()
            if signed:
                headers["X-Signature"]=hmac.new(b"gateway-test",body,hashlib.sha256).hexdigest()
            try:
                with urlopen(Request(f"http://127.0.0.1:{srv.server_port}/api/"+path,data=body,headers=headers),timeout=5) as res:
                    assert res.status==expected
                    return json.load(res)["data"]
            except HTTPError as e:
                if e.code!=expected: raise
        try:
            call("state",role=None,expected=401)
            state=call("state",role="viewer")
            call("assets",{},role="viewer",expected=403)
            call("assets",{},role="operator",expected=403)
            call("assets",{"revision":state["assetBook"]["revision"],"csv":"id,inverter,mppt,module\nA03-S11,INV-07,MPPT02,M-018"})
            call("webhooks/scada-alarm",{"scenario":"fuse","deviceCode":"PVB-A03-INV07-MPPT03-S11"},signed=True,expected=400)
            call("sim/reset",{},role="operator",expected=403)
            call("work-orders",{},role="viewer",expected=403)
            wo=call("work-orders",{},role="operator")
            msg=call("gateway/events")[0]
            assert msg["externalId"]==wo["externalIds"]["eam"]
            call("gateway/ack",msg,expected=401)
            for _ in range(2):call("gateway/ack",msg,signed=True)
            assert call("gateway/events")==[]
            call("webhooks/telemetry",{"asset":"test","samples":[{"ts":"2026-01-01T00:00:00Z","current":8,"peers":[8,8]}]},signed=True)
            assert call("feed")["asset"]=="test"
            for _ in range(2):
                result=call("work-orders/"+wo["id"]+"/transition",{"action":"dispatch","requestId":"offline-1","expectedStatus":"待派发"})
                assert result["status"]=="待接单" and len(result["events"])==2
            print("GATEWAY_OK")
        finally:
            srv.shutdown()
            srv.server_close()
            s.DB.conn.close()

if __name__=="__main__":
    main()
