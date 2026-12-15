import json
import threading
import unittest
from urllib.request import urlopen
from urllib.error import HTTPError
import mock


class Contract(unittest.TestCase):
    def setUp(self):
        self.ctx = mock.context()
        self.req = mock.load("request")

    def test_site(self):
        c=self.ctx
        ids={x["id"] for x in c["site"]["arrays"]}
        self.assertEqual(ids,set(c["scene"]["nodes"]))
        self.assertEqual(ids,{f["properties"]["arrayId"] for f in c["remote"]["geoJson"]["features"]})
        self.assertEqual(len(ids),6)
        for f in c["remote"]["geoJson"]["features"]:
            ring=f["geometry"]["coordinates"][0]
            self.assertEqual(ring[0],ring[-1])
            self.assertTrue(all(-180<=x<=180 and -90<=y<=90 for x,y in ring))

    def test_parallel(self):
        p=mock.plan(self.ctx,self.req)
        self.assertEqual(p,mock.plan(self.ctx,self.req))
        self.assertEqual({r["droneId"] for r in p["routes"] if r["startSec"]==0},{"U01","U02"})
        self.assertEqual(p["routes"][0]["arrayId"],"A03")
        self.assertEqual(len(p["routes"]),3)
        self.assertTrue(p["previewOnly"])

    def test_single(self):
        routes=mock.plan(self.ctx,dict(self.req,available=["U01"]))["routes"]
        for r in routes:
            times=[p["tSec"] for p in r["points"]]
            self.assertEqual(times,sorted(set(times)))
            self.assertEqual(times[-1],r["endSec"]-r["startSec"])
            self.assertEqual(r["points"][0]["enu"],r["points"][-1]["enu"])
        self.assertTrue(all(a["endSec"]<=b["startSec"] for a,b in zip(routes,routes[1:])))

    def test_degraded(self):
        for change in (dict(available=[]),dict(asOf="2026-12-16T04:00:00Z"),dict(asOf="2026-12-16T03:59:55Z")):
            result=mock.plan(self.ctx,dict(self.req,**change))
            self.assertEqual(len(result["pending"]),3)
            self.assertFalse(result["routes"])
        self.ctx["forecast"]["windows"][0]["advisory"]="review"
        self.assertFalse(mock.plan(self.ctx,self.req)["routes"])

    def test_bad_ids(self):
        for change in (dict(siteRevision="old"),dict(available=["U03"]),dict(jobs=self.req["jobs"]*2),
                       dict(jobs=[dict(self.req["jobs"][0],stringId="A01-S11")])):
            with self.assertRaises(ValueError):
                mock.plan(self.ctx,dict(self.req,**change))

    def test_http(self):
        with mock.ThreadingHTTPServer(("127.0.0.1",0),mock.Handler) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                base="http://127.0.0.1:"+str(server.server_port)+mock.PREFIX
                def get(path,data=None):
                    with urlopen(base+path,data,timeout=3) as r:
                        return json.load(r)["data"]
                self.assertEqual(get("context"),self.ctx)
                self.assertEqual(get("example"),get("plans/preview",json.dumps(self.req).encode()))
                with self.assertRaises(HTTPError) as err:
                    get("plans/preview",b"{}")
                self.assertEqual(err.exception.code,400)
            finally:
                server.shutdown()


if __name__=="__main__":
    unittest.main(verbosity=2)
