import json
import mock

if __name__=="__main__":
    dest=mock.ROOT/"examples"
    dest.mkdir(exist_ok=True)
    ctx=mock.context()
    for name,data in (("context",ctx),("plan",mock.plan(ctx,mock.load("request")))):
        (dest/(name+".json")).write_text(json.dumps(dict(code=0,data=data),indent=2,ensure_ascii=False)+"\n",encoding="utf8")
