#!/usr/bin/env python3
"""Alrmady Track — بوت أسعار السعودية، نون وجرير، بنفس تصميم كروت المعدات.
الربح من البداية: روابط عمولة من البيئة، بوابة قنوات راعية ونجوم لرفع الحد، قناة عروض اختيارية.
الإعدادات من البيئة فقط، بلا أسرار في الملف.
"""
import asyncio, html, json, os, re, sqlite3, time
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

import httpx
from bs4 import BeautifulSoup
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, PreCheckoutQueryHandler, filters)

TOKEN = os.environ.get("BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0") or 0)
DB_PATH = os.environ.get("DB_PATH", "/data/price_bot_sa.db" if os.path.isdir("/data") else "price_bot_sa.db")
CHECK_MINUTES = max(30, int(os.environ.get("CHECK_INTERVAL_MINUTES", "60")))  # مجاني
PRO_CHECK_MINUTES = max(5, int(os.environ.get("PRO_CHECK_MINUTES", "15")))  # Pro أسرع
PRO_OFFER_TEXT = os.environ.get("PRO_OFFER_TEXT", "")  # مثال عرض نصف السعر إن ضبطه محمود
FREE_LIMIT = 5
PRO_LIMIT = int(os.environ.get("PRO_LIMIT", "20"))
# الربح: عمولة تلحق برابط الشراء إن ضبطها محمود من حسابه
AFFILIATE = {"noon": os.environ.get("NOON_AFFILIATE_PARAM", ""),   # مثال utm_source=... أو كود شريك
             "jarir": os.environ.get("JARIR_AFFILIATE_PARAM", "")}
SPONSOR_CHANNELS = [c.strip() for c in os.environ.get("SPONSOR_CHANNELS", "").split(",") if c.strip()]  # @channel,...
STARS_PRICE = int(os.environ.get("STARS_PRICE", "100"))  # نجوم لرفع الحد
OFFERS_CHANNEL = os.environ.get("OFFERS_CHANNEL", "")  # @channel أو رقم، اختياري
OFFERS_LINK = os.environ.get("OFFERS_LINK", "")  # رابط قناة العروض لزر متابعة عروض أكثر
OFFERS_MIN_DROP_PCT = float(os.environ.get("OFFERS_MIN_DROP_PCT", "10"))  # أقل نزول معتبر للقناة
OFFERS_WELCOME = """✨ أهلًا بيكم في Alrmady Track Deals!

القناة دي مش زحمة عروض وخلاص. كل عرض بينزل هنا منتج حد من مستخدمي البوت بيتتبعه فعلًا، ونزل عليه خصم معتبر يستاهل. مفيش خصومات وهمية ولا دوشة على الفاضي؛ لو وصلك إشعار مننا افتحه، غالبًا فيه فرصة حقيقية.

📲 بدور على منتج معين بسعر حلو؟ ابعت رابطه من نون أو جرير لبوت Alrmady Track، وأول ما ينزل سعره أو يتوفر هنبهك في ساعتها.

🛍️ القناة للخلاصة، والبوت لطلباتك انت."""
STORES = {"noon.com": ("noon", "نون السعودية"), "jarir.com": ("jarir", "جرير")}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
      "Accept-Language": "ar-SA,ar;q=0.9,en;q=0.8"}
_backoff = {}  # store -> until timestamp, تراجع عند الحجب بلا تجاوز حماية


def db():
    c = sqlite3.connect(DB_PATH); c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, pro INTEGER DEFAULT 0, created TEXT, notify_drop INTEGER DEFAULT 1, notify_stock INTEGER DEFAULT 1, min_drop_pct REAL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS tracks(id INTEGER PRIMARY KEY, user_id INTEGER, store TEXT, url TEXT,
      title TEXT, price REAL, available INTEGER, seller TEXT, image TEXT, target REAL,
      last_alert_price REAL, active INTEGER DEFAULT 1, checked_at TEXT, UNIQUE(user_id,url));
    CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS price_history(track_id INTEGER, price REAL, at TEXT);
    CREATE TABLE IF NOT EXISTS offers_posts(url TEXT, price REAL, at TEXT, PRIMARY KEY(url,price));""")
    return c


def store_of(url):
    host = urlparse(url).netloc.lower()
    for d, v in STORES.items():
        if host == d or host.endswith("." + d):
            return v
    return None


def clean_url(url):
    """تنظيف رابط المشاركة لرابط منتج نظيف: بلا معاملات تتبع أو مشاركة."""
    p = urlparse(url)
    return urlunparse(p._replace(query="", fragment=""))


def buy_link(store, url):
    """رابط الشراء مع عمولة محمود إن ضبطها، ووسم واضح في الكارت عند وجودها."""
    param = AFFILIATE.get(store, "")
    if not param:
        return url, False
    if "=" in param:
        q = dict(parse_qsl(urlparse(url).query)); q.update(dict(parse_qsl(param)))
        return urlunparse(urlparse(url)._replace(query=urlencode(q))), True
    return url.rstrip("/") + ("&" if "?" in url else "?") + param, True


def _num(x):
    if x is None: return None
    m = re.search(r"[\d,]+(?:\.\d+)?", str(x).replace("٬", ","))
    return float(m.group().replace(",", "")) if m else None


def parse_product(html_text, url):
    """قراءة البيانات المنظمة JSON-LD ثم وسوم og احتياطًا."""
    soup = BeautifulSoup(html_text, "html.parser")
    data = {}
    for s in soup.find_all("script", type="application/ld+json"):
        try: obj = json.loads(s.string or "")
        except Exception: continue
        for o in (obj if isinstance(obj, list) else [obj]):
            if isinstance(o, dict) and o.get("@type") in ("Product", "product"):
                data = o; break
        if data: break
    offer = data.get("offers") or {}
    if isinstance(offer, list): offer = offer[0] if offer else {}
    title = data.get("name")
    if not title:
        t = soup.find("meta", property="og:title"); title = t["content"] if t else None
    image = data.get("image")
    if isinstance(image, list): image = image[0] if image else None
    if not image:
        t = soup.find("meta", property="og:image"); image = t["content"] if t else None
    price = _num(offer.get("price") or offer.get("lowPrice"))
    if price is None:
        t = soup.find("meta", property="product:price:amount"); price = _num(t["content"]) if t else None
    avail = str(offer.get("availability", ""))
    available = 1 if "InStock" in avail else 0 if "OutOfStock" in avail else 1
    seller = (offer.get("seller") or {}).get("name") if isinstance(offer.get("seller"), dict) else None
    if price is None or not title:
        # بيانات نون المدمجة في الصفحة نفسها، قراءة مشروعة لما يعرضه المتصفح
        nd = soup.find("script", id="__NEXT_DATA__")
        if nd and nd.string:
            try: blob = nd.string
            except Exception: blob = ""
            if price is None:
                m = re.search(r'"(?:sale_price|price)"\s*:\s*([\d.]+)', blob)
                price = _num(m.group(1)) if m else None
            if not title:
                m = re.search(r'"(?:name|title)"\s*:\s*"([^"]{5,200})"', blob)
                title = m.group(1) if m else title
            if not image:
                m = re.search(r'"(?:image|image_url)"\s*:\s*"(https?://[^"]+)"', blob)
                image = m.group(1) if m else image
    qty = offer.get("inventoryLevel")
    qty = qty.get("value") if isinstance(qty, dict) else qty
    low_stock = 1 if (isinstance(qty,(int,float)) and qty<=2) or "LimitedAvailability" in avail else 0
    return {"title": (title or "منتج").strip(), "price": price, "available": available,
            "seller": seller, "image": image, "low_stock": low_stock}


async def fetch(url):
    store, _ = store_of(url)
    if time.time() < _backoff.get(store, 0):
        raise RuntimeError(f"{store} مهدأ بعد حجب سابق")
    url = clean_url(url)
    async with httpx.AsyncClient(headers=UA, timeout=25, follow_redirects=True) as cl:
        r = await cl.get(url)
    if r.status_code in (403, 429):
        wait = 3600
        ra = r.headers.get("Retry-After", "")
        if ra.isdigit(): wait = max(60, min(int(ra), 86400))
        _backoff[store] = time.time() + wait  # تهدئة تحترم المتجر، بلا تجاوز حماية
        raise RuntimeError(f"المتجر رد {r.status_code}، تهدئة {wait//60} دقيقة")
    r.raise_for_status()
    return parse_product(r.text, url)


def card(store_name, state, t, old_price=None, target=None, channel=False):
    link, aff = buy_link(t["store"], t["url"])
    lines = [f"🛒 {store_name}", f"{state}", "", "🔥 عرض اليوم" if "نزول" in state else "📦 منتج متتبع",
             f"📦 {html.escape(t['title'])}"]
    if t.get("low_stock"):
        lines.append("⚠️ باقي قطعة واحدة — قرب النفاد!")
    if t["price"] is not None:
        lines.append(f"💰 السعر الجديد: {t['price']:,.0f} ريالًا")
    if old_price:
        lines.append(f"💰 السعر السابق: {old_price:,.0f} ريالًا")
        if t["price"] and old_price > t["price"]:
            lines.append(f"🔻 النزول: {old_price - t['price']:,.0f} ريالًا ({(old_price-t['price'])/old_price*100:.1f}%)")
    if target:
        lines.append(f"🎯 الهدف: {target:,.0f} ريالًا" + (" — تحقق ✅" if t["price"] and t["price"] <= target else ""))
    if t.get("avg_price"):
        lines.append(f"📊 متوسط السعر: {t['avg_price']:,.0f} ريالًا")
    if t.get("seller"): lines.append(f"🏪 البائع: {html.escape(str(t['seller']))}")
    lines.append("✅ التوفر: متوفر" if t["available"] else "❌ التوفر: غير متوفر")
    lines.append(f"🕒 وقت الفحص: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    if aff: lines.append("📢 إعلان — رابط تسويقي")
    rows = [[InlineKeyboardButton("🔗 فتح المنتج", url=link)]]
    if not channel:  # أزرار شخصية لا تظهر في القناة، ولا هوية للمتتبع
        rows.append([InlineKeyboardButton("📘 تجهيز للنشر", callback_data=f"fb:{t['id']}"),
                     InlineKeyboardButton("🛑 إيقاف التتبع", callback_data=f"stop:{t['id']}")])
    if OFFERS_LINK:
        rows.append([InlineKeyboardButton("👀 متابعة عروض أكثر", url=OFFERS_LINK)])
    kb = InlineKeyboardMarkup(rows)
    return "\n".join(lines), kb


async def send_card(bot, chat_id, t, state, old_price=None, channel=False):
    name = dict((v[0], v[1]) for v in STORES.values())[t["store"]]
    text, kb = card(name, state, t, old_price, t.get("target"), channel=channel)
    if t.get("image"):
        try:
            await bot.send_photo(chat_id, t["image"], caption=text, reply_markup=kb); return
        except Exception: pass
    await bot.send_message(chat_id, text + "\n📷 الصورة لم تُجلب", reply_markup=kb)


def limit_for(c, uid):
    row = c.execute("SELECT pro FROM users WHERE id=?", (uid,)).fetchone()
    return PRO_LIMIT if row and row["pro"] else FREE_LIMIT


async def is_pro(app, uid):
    c = db(); row = c.execute("SELECT pro FROM users WHERE id=?", (uid,)).fetchone(); c.close()
    if row and row["pro"]: return True
    for ch in SPONSOR_CHANNELS:  # بوابة رعاة: عضوية كل القنوات
        try:
            m = await app.bot.get_chat_member(ch, uid)
            if m.status in ("left", "kicked"): return False
        except Exception: return False
    return bool(SPONSOR_CHANNELS)


async def start(u: Update, ctx):
    uid = u.effective_user.id; c = db()
    c.execute("INSERT OR IGNORE INTO users(id,created) VALUES(?,?)", (uid, datetime.now(timezone.utc).isoformat()))
    owner = c.execute("SELECT v FROM settings WHERE k='owner_id'").fetchone()
    if not owner and not ADMIN_ID:
        c.execute("INSERT INTO settings VALUES('owner_id',?)", (str(uid),))
    c.commit(); c.close()
    await u.message.reply_text(
        f"Alrmady Track 🛒\nابعت رابط منتج نون أو جرير وأنا أراقب سعره وتوفره وأنبهك عند النزول.\n"
        f"المجاني {FREE_LIMIT} منتجات، والمدفوع {PRO_LIMIT}. /pro لرفع الحد · /list منتجاتك")


async def pro(u: Update, ctx):
    uid = u.effective_user.id
    if await is_pro(ctx.application, uid):
        await u.message.reply_text(f"انت مدفوع ✅ حدك {PRO_LIMIT} منتجًا."); return
    lines = [f"اشتراك Pro في Alrmady Track:" + (f" {PRO_OFFER_TEXT}" if PRO_OFFER_TEXT else ""),
             f"• متابعة حتى {PRO_LIMIT} منتجًا بدل {FREE_LIMIT}",
             "• تاريخ سعر آخر 30 يومًا لكل منتج (/history)",
             "• تعديل إعدادات الإشعارات (/settings)",
             f"• فحص أسرع كل {PRO_CHECK_MINUTES} دقيقة بدل {CHECK_MINUTES}"]
    if SPONSOR_CHANNELS:
        lines.append("اشترك في قنوات الرعاة: " + " ".join(SPONSOR_CHANNELS) + " ثم ابعت /pro")
    lines.append(f"أو ادفع {STARS_PRICE} نجمة تيليجرام.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(f"⭐ ادفع {STARS_PRICE} نجمة", callback_data="pay_stars")]])
    await u.message.reply_text("\n".join(lines), reply_markup=kb)


async def pay_cb(u: Update, ctx):
    q = u.callback_query; await q.answer()
    await ctx.bot.send_invoice(q.from_user.id, "رفع حد المنتجات", f"تتبع حتى {PRO_LIMIT} منتجًا",
        "pro_limit", "", "XTR", [LabeledPrice("رفع الحد", STARS_PRICE)])


async def pre_checkout(u: Update, ctx):
    await u.pre_checkout_query.answer(ok=True)


async def paid(u: Update, ctx):
    uid = u.effective_user.id; c = db()
    c.execute("INSERT INTO users(id,pro) VALUES(?,1) ON CONFLICT(id) DO UPDATE SET pro=1", (uid,))
    c.commit(); c.close()
    await u.message.reply_text(f"تم الدفع ⭐ حدك دلوقتي {PRO_LIMIT} منتجًا.")


async def on_link(u: Update, ctx):
    m = re.search(r"https?://\S+", u.message.text or "")
    if not m:
        await u.message.reply_text("ابعت رابط منتج نون أو جرير."); return
    url = clean_url(m.group().rstrip(").,"))
    st = store_of(url)
    if not st:
        await u.message.reply_text("المتجر ده مش مدعوم دلوقتي. المدعوم: نون وجرير."); return
    uid = u.effective_user.id; c = db()
    c.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,)); c.commit()
    n = c.execute("SELECT COUNT(*) n FROM tracks WHERE user_id=? AND active=1", (uid,)).fetchone()["n"]
    lim = PRO_LIMIT if await is_pro(ctx.application, uid) else FREE_LIMIT
    if n >= lim:
        c.close(); await u.message.reply_text(f"وصلت حدك {lim} منتجات. /pro لرفع الحد."); return
    try: p = await fetch(url)
    except Exception as e:
        c.close(); await u.message.reply_text(f"ما قدرتش أقرأ المنتج: {e}"); return
    c.execute("""INSERT INTO tracks(user_id,store,url,title,price,available,seller,image,checked_at)
      VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,url) DO UPDATE SET active=1,price=excluded.price,
      available=excluded.available,title=excluded.title,image=excluded.image""",
      (uid, st[0], url, p["title"], p["price"], p["available"], p["seller"], p["image"],
       datetime.now(timezone.utc).isoformat()))
    c.commit()
    t = dict(c.execute("SELECT * FROM tracks WHERE user_id=? AND url=?", (uid, url)).fetchone()); c.close()
    await send_card(ctx.bot, uid, t, "👀 بدأ التتبع")


async def history_cmd(u: Update, ctx):
    uid = u.effective_user.id
    if not await is_pro(ctx.application, uid):
        await u.message.reply_text("تاريخ السعر 30 يومًا من مزايا Pro. /pro"); return
    c = db(); rows = c.execute("""SELECT t.title,h.price,h.at FROM price_history h JOIN tracks t ON t.id=h.track_id
      WHERE t.user_id=? AND h.at>=datetime('now','-30 days') ORDER BY h.at DESC LIMIT 30""", (uid,)).fetchall(); c.close()
    if not rows: await u.message.reply_text("مفيش تاريخ سعر لسه."); return
    await u.message.reply_text("\n".join(f"{r['at'][:10]} {r['title'][:40]} — {r['price']:,.0f} ريالًا" for r in rows))


async def settings_cmd(u: Update, ctx):
    uid = u.effective_user.id
    if not await is_pro(ctx.application, uid):
        await u.message.reply_text("تعديل إعدادات الإشعارات من مزايا Pro. /pro"); return
    parts = (u.message.text or "").split()
    c = db(); c.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
    if len(parts) >= 3 and parts[1] in ("drop", "stock") and parts[2] in ("on", "off"):
        col = "notify_drop" if parts[1] == "drop" else "notify_stock"
        c.execute(f"UPDATE users SET {col}=? WHERE id=?", (1 if parts[2] == "on" else 0, uid)); c.commit()
    if len(parts) >= 3 and parts[1] == "minpct":
        try:
            c.execute("UPDATE users SET min_drop_pct=? WHERE id=?", (float(parts[2]), uid)); c.commit()
        except ValueError: pass
    r = c.execute("SELECT notify_drop,notify_stock,min_drop_pct FROM users WHERE id=?", (uid,)).fetchone(); c.close()
    await u.message.reply_text(
        f"إعدادات الإشعارات: نزول {'✅' if r['notify_drop'] else '❌'} · توفر {'✅' if r['notify_stock'] else '❌'} · "
        f"أقل نزول {r['min_drop_pct']:.0f}%\n/settings drop on|off · /settings stock on|off · /settings minpct 10")


async def list_cmd(u: Update, ctx):
    c = db(); rows = c.execute("SELECT * FROM tracks WHERE user_id=? AND active=1", (u.effective_user.id,)).fetchall(); c.close()
    if not rows: await u.message.reply_text("مفيش منتجات متتبعة."); return
    await u.message.reply_text("\n".join(f"#{r['id']} {r['title'][:60]} — {r['price'] or 'بلا سعر'}" for r in rows))


async def cb(u: Update, ctx):
    q = u.callback_query; await q.answer()
    if q.data == "pay_stars": await pay_cb(u, ctx); return
    kind, tid = q.data.split(":", 1); c = db()
    t = c.execute("SELECT * FROM tracks WHERE id=? AND user_id=?", (tid, q.from_user.id)).fetchone()
    if not t: c.close(); return
    if kind == "stop":
        c.execute("UPDATE tracks SET active=0 WHERE id=?", (tid,)); c.commit()
        await q.message.reply_text("اتوقف التتبع 🛑")
    elif kind == "fb":
        link, _ = buy_link(t["store"], t["url"])
        await q.message.reply_text(f"📦 {t['title']}\n💰 {t['price']:,.0f} ريالًا\n🔗 {link}" if t["price"] else t["title"])
    c.close()


async def publish_offer(bot, t, old, new):
    """قناة الخلاصة: منتج متتبع فعلًا ونزول معتبر أو بلوغ هدف، مرة واحدة لكل سعر، بلا هوية متتبع."""
    if not OFFERS_CHANNEL or not old or not new or new >= old:
        return False
    pct = (old - new) / old * 100
    if pct < OFFERS_MIN_DROP_PCT and not (t.get("target") and new <= t["target"]):
        return False
    c = db()
    cur = c.execute("INSERT OR IGNORE INTO offers_posts VALUES(?,?,?)",
                    (t["url"], new, datetime.now(timezone.utc).isoformat()))
    c.commit(); c.close()
    if cur.rowcount == 0:
        return False  # نُشر قبل كده بنفس السعر
    try:
        await send_card(bot, OFFERS_CHANNEL, t, "⚡ عرض ⚡", old, channel=True)
        return True
    except Exception:
        c = db(); c.execute("DELETE FROM offers_posts WHERE url=? AND price=?", (t["url"], new)); c.commit(); c.close()
        return False


async def check_all(app, pro_only=False):
    c = db()
    q = "SELECT t.* FROM tracks t JOIN users u ON u.id=t.user_id WHERE t.active=1 AND u.pro=1" if pro_only else "SELECT * FROM tracks WHERE active=1"
    rows = [dict(r) for r in c.execute(q)]; c.close()
    for t in rows:
        try: p = await fetch(t["url"])
        except Exception: continue
        old, new = t["price"], p["price"]
        state = None
        if new is not None and old is not None and new < old and t["last_alert_price"] != new:
            state = "📉 الحالة: نزول سعر"
        if p["available"] and not t["available"]:
            state = "✅ الحالة: عودة توفر"
        if t.get("target") and new is not None and new <= t["target"] and t["last_alert_price"] != new:
            state = "🎯 الحالة: تحقق الهدف"
        c = db()
        if new is not None:
            c.execute("INSERT INTO price_history VALUES(?,?,?)", (t["id"], new, datetime.now(timezone.utc).isoformat()))
            avg = c.execute("SELECT AVG(price) a FROM price_history WHERE track_id=?", (t["id"],)).fetchone()["a"]
            t["avg_price"] = avg
        t["low_stock"] = p.get("low_stock", 0)
        c.execute("UPDATE tracks SET price=?,available=?,title=?,image=?,seller=?,checked_at=? WHERE id=?",
                  (new, p["available"], p["title"], p["image"], p["seller"],
                   datetime.now(timezone.utc).isoformat(), t["id"]))
        if state:
            c.execute("UPDATE tracks SET last_alert_price=? WHERE id=?", (new, t["id"]))
        c.commit(); c.close()
        if state:
            c = db(); urow = c.execute("SELECT notify_drop,notify_stock,min_drop_pct FROM users WHERE id=?", (t["user_id"],)).fetchone(); c.close()
            if urow:
                if "نزول" in state and (not urow["notify_drop"] or (old and new and (old-new)/old*100 < urow["min_drop_pct"])):
                    state = None
                if state and "توفر" in state and not urow["notify_stock"]:
                    state = None
        if state:
            t.update(p)
            await send_card(app.bot, t["user_id"], t, state, old)
            await publish_offer(app.bot, t, old, new)
        await asyncio.sleep(2)  # إيقاع مهذب


async def offers_cmd(u: Update, ctx):
    if not OFFERS_CHANNEL:
        await u.message.reply_text("قناة العروض غير مضبوطة في البيئة."); return
    c = db(); owner = c.execute("SELECT v FROM settings WHERE k='owner_id'").fetchone(); c.close()
    if u.effective_user.id not in (ADMIN_ID, int(owner["v"]) if owner else 0):
        await u.message.reply_text(OFFERS_WELCOME); return
    await ctx.bot.send_message(OFFERS_CHANNEL, OFFERS_WELCOME)
    await u.message.reply_text("اتنشر النص الترحيبي في قناة العروض ✅")


def main():
    if not TOKEN: raise SystemExit("BOT_TOKEN غير مضبوط في البيئة")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("pro", pro))
    app.add_handler(CommandHandler("list", list_cmd))
    app.add_handler(CommandHandler("history", history_cmd))
    app.add_handler(CommandHandler("settings", settings_cmd))
    app.add_handler(CommandHandler("offers", offers_cmd))
    app.add_handler(CallbackQueryHandler(cb))
    app.add_handler(PreCheckoutQueryHandler(pre_checkout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, paid))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_link))
    if app.job_queue:
        app.job_queue.run_repeating(lambda ctx: check_all(ctx.application),
                                    interval=CHECK_MINUTES * 60, first=60)
        app.job_queue.run_repeating(lambda ctx: check_all(ctx.application, pro_only=True),
                                    interval=PRO_CHECK_MINUTES * 60, first=120)
    app.run_polling()


if __name__ == "__main__":
    main()
