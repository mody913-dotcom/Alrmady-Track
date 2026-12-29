"""Mini App لـ Alrmady Track: العروض ومنتجاتي وحسابي جوه تيليجرام."""
import hashlib, hmac, json, os, threading, time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl

PAGE = """<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
body{margin:0;background:#121212;color:#f5f2ea;font-family:system-ui;padding:16px 12px 90px}
h1{margin:4px 0 16px;font-size:34px}h1 b{color:#ff5a3c}
#g{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.c{background:#1d1d1d;border-radius:18px;overflow:hidden;position:relative}
.c img{width:100%;aspect-ratio:1;object-fit:contain;background:#fff}
.c div{padding:8px 10px}.t{font-size:14px;height:40px;overflow:hidden}
.p{font-size:24px;font-weight:800}.o{color:#888;font-size:13px}
.d{position:absolute;top:8px;left:8px;background:#ff5a3c;color:#000;border-radius:20px;padding:3px 9px;font-weight:700}
button{border:0;font:inherit;cursor:pointer}
.a{width:100%;background:#2a2cff;color:#fff;border-radius:12px;padding:8px}
nav{position:fixed;bottom:10px;left:10px;right:10px;display:flex;background:#1b1b1b;border-radius:30px;padding:6px}
nav button{flex:1;background:none;color:#999;border-radius:24px;padding:12px}
nav .on{background:#ff5a3c;color:#000;font-weight:700}
</style><h1 id="h"></h1><div id="g"></div>
<nav><button data-v="mine">🏠 منتجاتي</button><button data-v="deals">⚡ العروض</button><button data-v="me">👤 حسابي</button></nav>
<script>
const tg=Telegram.WebApp;tg.ready();tg.expand();
const $=s=>document.querySelector(s),names={mine:"منتجاتي",deals:"العروض",me:"حسابي"};
const el=(n,c,t)=>{const e=document.createElement(n);if(c)e.className=c;if(t!=null)e.textContent=t;return e};
const api=(path,body)=>fetch(path,{method:"POST",headers:{"X-Init":tg.initData},body:JSON.stringify(body||{})}).then(r=>r.json());
function card(x,v){const c=el("div","c"),i=el("img"),b=el("div");i.src=x.image||"";c.append(i);
 if(x.pct)c.append(el("span","d","-"+x.pct+"%"));
 b.append(el("div","t",x.title),el("div","p",Math.round(x.price)+" ر.س"),el("div","o",x.old_price?"العادي "+Math.round(x.old_price)+" ر.س":""));
 const a=el("button","a",v=="deals"?"+ تتبع":"🛑 إيقاف");
 a.onclick=async()=>{a.disabled=true;const r=await api(v=="deals"?"/add":"/stop",{url:x.url});tg.showAlert(r.msg);if(v=="mine")show(v);else a.disabled=false};
 const o=el("button","a","🛍️ افتح في المتجر");o.onclick=()=>tg.openLink(x.link);
 b.append(a,o);c.append(b);return c}
async function show(v){$("#h").innerHTML=names[v]+"<b>!</b>";$("#g").textContent="بحمّل…";
 document.querySelectorAll("nav button").forEach(n=>n.className=n.dataset.v==v?"on":"");
 try{const r=await api("/data",{view:v});if(r.msg)throw r.msg;$("#g").textContent="";
  if(v=="me")$("#g").textContent="بتتابع "+r.used+" من "+r.limit+" منتجات";
  else if(!r.items.length)$("#g").textContent="لسه مفيش حاجة هنا. افتح /deals في البوت أو ابعتله رابط منتج.";
  else r.items.forEach(x=>$("#g").append(card(x,v)))}
 catch(e){$("#g").textContent=typeof e=="string"?e:"حصلت مشكلة، جرب تاني."}}
document.querySelectorAll("nav button").forEach(n=>n.onclick=()=>show(n.dataset.v));show("deals");
</script></html>"""


def user_of(init, token):
    """التحقق من توقيع تيليجرام، فمحدش يقدر ينتحل مستخدم تاني."""
    d = dict(parse_qsl(init))
    given = d.pop("hash", "")
    msg = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(key, msg.encode(), hashlib.sha256).hexdigest(), given):
        return None
    if time.time() - int(d.get("auth_date", 0)) > 86400:
        return None
    return json.loads(d["user"])["id"]


def handle(bot, uid, path, body):
    c = bot.db()
    try:
        c.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
        u = c.execute("SELECT pro FROM users WHERE id=?", (uid,)).fetchone()
        limit = bot.PRO_LIMIT if u["pro"] else bot.FREE_LIMIT
        mine = [dict(r) for r in c.execute("SELECT * FROM tracks WHERE user_id=? AND active=1", (uid,))]
        deals = [dict(r) for t in ("feed_deals", "deals_cache")
                 for r in c.execute(f"SELECT * FROM {t} ORDER BY at DESC LIMIT 200")]
        url = body.get("url")
        if path == "/add":
            d = next((x for x in deals if x["url"] == url), None)
            if not d:
                return {"msg": "العرض ده مبقاش موجود."}
            if len(mine) >= limit and url not in [m["url"] for m in mine]:
                return {"msg": f"وصلت حدك {limit} منتجات."}
            c.execute("""INSERT INTO tracks(user_id,store,url,title,price,old_price,available,seller,image,checked_at)
                VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,url) DO UPDATE SET active=1""",
                      (uid, d["store"], url, d["title"], d["price"], d["old_price"], 1,
                       d["seller"], d["image"], datetime.now(timezone.utc).isoformat()))
            return {"msg": "بدأ التتبع ✅"}
        if path == "/stop":
            c.execute("UPDATE tracks SET active=0 WHERE user_id=? AND url=?", (uid, url))
            return {"msg": "اتوقف التتبع 🛑"}
        if body.get("view") == "me":
            return {"used": len(mine), "limit": limit}
        items = mine
        if body.get("view") == "deals":
            items = list({x["url"]: x for x in deals if x["price"]}.values())
        for x in items:
            x["pct"] = round(bot.discount_pct(x["price"], x.get("old_price")))
            x["link"] = bot.buy_link(x["store"], x["url"])[0]
        if body.get("view") == "deals":
            items.sort(key=lambda x: x["pct"], reverse=True)
        return {"items": [x for x in items if x["price"]][:60]}
    finally:
        c.commit(); c.close()


def start(bot):
    class H(BaseHTTPRequestHandler):
        def send(self, data, kind, code=200):
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.end_headers()
            self.wfile.write(data.encode())

        def do_GET(self):
            self.send(PAGE, "text/html")

        def do_POST(self):
            try:
                uid = user_of(self.headers.get("X-Init", ""), bot.TOKEN)
                if not uid:
                    return self.send('{"msg":"افتح الصفحة من جوه البوت."}', "application/json", 403)
                size = min(int(self.headers.get("Content-Length", 0)), 10000)
                body = json.loads(self.rfile.read(size) or b"{}")
                self.send(json.dumps(handle(bot, uid, self.path, body)), "application/json")
            except Exception:
                self.send('{"msg":"حصلت مشكلة، جرب تاني."}', "application/json", 500)

    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
