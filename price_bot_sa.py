#!/usr/bin/env python3
"""Alrmady Track — بوت أسعار السعودية: نون وأمازون السعودية وجرير.
تتبع موديل بألوانه وأحجامه، عروض بالأقسام من نون وأمازون، قناة صفقات من
المنتجات المتتبعة فعلًا بكارت مصمم، وبوابة قنوات راعية ونجوم لرفع الحد.
العمولات مؤجلة: روابطها من البيئة فقط وتُفعَّل لاحقًا، بلا أسرار في الملف.
"""
import asyncio, csv, html, io, json, os, re, sqlite3, time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse, quote_plus, urljoin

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
AFFILIATE = {"noon": os.environ.get("NOON_AFFILIATE_PARAM", ""),   # مؤجل: يُضبط لاحقًا من حساب محمود
             "jarir": os.environ.get("JARIR_AFFILIATE_PARAM", ""),
             "amazon": os.environ.get("AMAZON_AFFILIATE_PARAM", "")}  # مثال tag=xxxx-21
BOT_USERNAME = os.environ.get("BOT_USERNAME", "").lstrip("@")  # لزر «تتبع العرض» في القناة
DEALS_CACHE_HOURS = max(1, int(os.environ.get("DEALS_CACHE_HOURS", "6")))
# فحص دوري للأقسام بنفس نظام بوت المعدات: مسح آلي وكارت عند الجديد فقط
DEALS_SCAN_HOURS = max(1, int(os.environ.get("DEALS_SCAN_HOURS", "6")))
DEALS_MIN_DISCOUNT = float(os.environ.get("DEALS_MIN_DISCOUNT", "30"))
DEALS_SCAN_CAP = max(1, int(os.environ.get("DEALS_SCAN_CAP", "3")))
DEALS_TO_CHANNEL = os.environ.get("DEALS_TO_CHANNEL", "") == "1"  # افتراضيًا للمالك فقط، لا إغراق للقناة
SPONSOR_CHANNELS = [c.strip() for c in os.environ.get("SPONSOR_CHANNELS", "").split(",") if c.strip()]  # @channel,...
STARS_PRICE = int(os.environ.get("STARS_PRICE", "100"))  # نجوم لرفع الحد
NOON_FEED_URL = os.environ.get("NOON_FEED_URL", "")  # فيد رسمي من حساب عمولة محمود (Admitad مثلًا)، لا يُكتب في الملف
OFFERS_CHANNEL = os.environ.get("OFFERS_CHANNEL", "")  # @channel أو رقم، اختياري
OFFERS_LINK = os.environ.get("OFFERS_LINK", "")  # رابط قناة العروض لزر متابعة عروض أكثر
OFFERS_MIN_DROP_PCT = float(os.environ.get("OFFERS_MIN_DROP_PCT", "10"))  # أقل نزول معتبر للقناة
OFFERS_WELCOME = """✨ أهلًا بيكم في Alrmady Track Deals!

صفقات حصرية على مدار اليوم من أهم العروض اللي بتتابعوها على البوت ❤️
كل عرض بينزل هنا منتج حد من مستخدمي البوت بيتتبعه فعلًا من نون أو أمازون السعودية، ونزل عليه خصم معتبر يستاهل. مفيش خصومات وهمية ولا دوشة على الفاضي.

📲 تابع منتجاتك الخاصة: ابعت رابط المنتج أو اسم الموديل لبوت Alrmady Track، وحدد سعرك المستهدف، وأول ما ينزل سعره أو يتوفر هنبهك في ساعتها. وعروض الأقسام جوه البوت بأمر /deals.

🛍️ القناة للخلاصة، والبوت لطلباتك انت. الأسعار ممكن تتغير في أي وقت."""
STORES = {"noon.com": ("noon", "نون السعودية"), "jarir.com": ("jarir", "جرير"),
          "amazon.sa": ("amazon", "أمازون السعودية")}
STORE_NAMES = {v[0]: v[1] for v in STORES.values()}
# أقسام العروض: صفحة قسم نون إن وُجدت، وكلمة بحث احتياطية للمتجرين
CATEGORIES = {
    "electronics": ("📱 إلكترونيات وجوالات", "electronics-and-mobiles", "سماعات وشواحن وجوال"),
    "home": ("🏠 منزل ومطبخ", "home-and-kitchen", "أجهزة منزلية ومطبخ"),
    "fashion": ("👕 أزياء", "fashion", "أحذية وملابس"),
    "beauty": ("💄 جمال وعطور", "beauty-and-health", "عطور وعناية"),
    "toys": ("🧸 ألعاب وأطفال", "toys-and-games", "ألعاب أطفال"),
    "sports": ("🏋️ رياضة", "sports-and-outdoors", "معدات رياضية"),
    "grocery": ("🛒 بقالة ومنظفات", "grocery", "منظفات وبقالة"),
}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
      "Accept-Language": "ar-SA,ar;q=0.9,en;q=0.8"}
_backoff = {}  # store -> until timestamp, تراجع عند الحجب بلا تجاوز حماية


def _setting(k, default=None):
    try:
        c = db(); r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone(); c.close()
        return r["v"] if r else default
    except Exception:
        return default


def _set_setting(k, v):
    c = db()
    if v is None:
        c.execute("DELETE FROM settings WHERE k=?", (k,))
    else:
        c.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))
    c.commit(); c.close()


def _backoff_until(store):
    """التهدئة ثابتة في القاعدة، فإعادة النشر لا تصفّرها وتعيد الطرق على المتجر."""
    saved = _setting(f"backoff:{store}")
    until = max(_backoff.get(store, 0), float(saved) if saved else 0)
    if until > time.time():
        _backoff[store] = until
    return until


def _record_block(store, base=3600, cap=86400, hint=None):
    """حجب متكرر = تهدئة أطول (ساعة ثم ساعتان ثم 4... حتى يوم)، احترامًا للمتجر."""
    strikes = int(_setting(f"block_strikes:{store}", "0") or 0) + 1
    wait = hint if hint else min(base * (2 ** (strikes - 1)), cap)
    until = time.time() + wait
    _backoff[store] = until
    _set_setting(f"backoff:{store}", until)
    _set_setting(f"block_strikes:{store}", strikes)
    return wait


def _clear_block(store):
    _backoff.pop(store, None)
    _set_setting(f"backoff:{store}", None)
    _set_setting(f"block_strikes:{store}", None)


def db_is_persistent():
    """ثابتة فقط لو على Volume مربوط (/data) أو مسار مضبوط صراحة في البيئة.
    الكود لا يستطيع إنشاء Volume على Railway؛ ده خطوة في لوحة الاستضافة."""
    if os.environ.get("DB_PATH"):
        return True
    return os.path.isdir("/data") and os.path.ismount("/data")


def db():
    parent = os.path.dirname(os.path.abspath(DB_PATH))
    os.makedirs(parent, exist_ok=True)
    c = sqlite3.connect(DB_PATH); c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, pro INTEGER DEFAULT 0, created TEXT, notify_drop INTEGER DEFAULT 1, notify_stock INTEGER DEFAULT 1, min_drop_pct REAL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS tracks(id INTEGER PRIMARY KEY, user_id INTEGER, store TEXT, url TEXT,
      title TEXT, price REAL, available INTEGER, seller TEXT, image TEXT, target REAL,
      last_alert_price REAL, active INTEGER DEFAULT 1, checked_at TEXT, UNIQUE(user_id,url));
    CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS price_history(track_id INTEGER, price REAL, at TEXT);
    CREATE TABLE IF NOT EXISTS offers_posts(url TEXT, price REAL, at TEXT, PRIMARY KEY(url,price));
    CREATE TABLE IF NOT EXISTS search_results(id INTEGER PRIMARY KEY, user_id INTEGER, store TEXT, url TEXT, title TEXT, price REAL, image TEXT, variant TEXT, at TEXT);
    CREATE TABLE IF NOT EXISTS deals_cache(category TEXT, store TEXT, url TEXT, title TEXT, price REAL,
      old_price REAL, image TEXT, seller TEXT, available INTEGER, at TEXT, PRIMARY KEY(category,url));
    CREATE TABLE IF NOT EXISTS feed_deals(category TEXT, store TEXT, url TEXT, title TEXT, price REAL,
      old_price REAL, image TEXT, seller TEXT, source TEXT, at TEXT, PRIMARY KEY(category,url,source));
    CREATE TABLE IF NOT EXISTS deals_seen(url TEXT, price REAL, at TEXT, PRIMARY KEY(url,price));""")
    for table, col, typ in [("tracks", "old_price", "REAL"), ("tracks", "low_stock", "INTEGER DEFAULT 0"),
                            ("search_results", "available", "INTEGER"), ("search_results", "old_price", "REAL"),
                            ("search_results", "seller", "TEXT")]:
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
        if col not in cols:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    c.commit()
    return c


def store_of(url):
    host = urlparse(url).netloc.lower()
    for d, v in STORES.items():
        if host == d or host.endswith("." + d):
            return v
    return None


def clean_url(url):
    """تنظيف رابط المشاركة لرابط منتج نظيف: بلا معاملات تتبع أو مشاركة.
    أمازون يختصر لرابط /dp/ASIN الثابت مهما كان شكل رابط المشاركة."""
    p = urlparse(url)
    if "amazon." in p.netloc:
        m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", p.path)
        if m:
            return f"https://www.amazon.sa/dp/{m.group(1)}"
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



def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values(): yield from _walk(v)
    elif isinstance(o, list):
        for v in o: yield from _walk(v)

def _img(x):
    if isinstance(x, list): return _img(x[0]) if x else None
    if isinstance(x, dict): return x.get("url") or x.get("contentUrl")
    return x if isinstance(x, str) and x.startswith("http") else None

COLORS=["برتقالي كوزمك","أزرق داكن","فضي","أسود","أبيض","أخضر","أحمر","ذهبي","رمادي","بنفسجي","وردي","أزرق","برتقالي","تيتانيوم"]
def variant_of(title):
    t=title or ""
    size=re.search(r"(\d+\s*(?:جيجابايت|GB|جيجا)|\d+\s*(?:تيرابايت|TB))",t,re.I)
    color=next((c for c in COLORS if c in t),"")
    return " · ".join(x for x in [(size.group(1) if size else ""),color] if x) or "قياسي"

def parse_product(html_text, url):
    """قراءة البيانات المنظمة JSON-LD ثم وسوم og احتياطًا."""
    soup = BeautifulSoup(html_text, "html.parser")
    data = {}
    for s in soup.find_all("script", type="application/ld+json"):
        try: obj = json.loads(s.string or "")
        except Exception: continue
        for o in _walk(obj):
            if str(o.get("@type","")).lower()=="product" and (o.get("offers") or o.get("name")):
                data=o; break
        if data: break
    offer = data.get("offers") or {}
    if isinstance(offer, list): offer = offer[0] if offer else {}
    title = data.get("name")
    if not title:
        t = soup.find("meta", property="og:title"); title = t["content"] if t else None
    image = _img(data.get("image"))
    if not image:
        t = soup.find("meta", property="og:image"); image = t["content"] if t else None
    price = _num(offer.get("price") or offer.get("lowPrice") or (offer.get("priceSpecification") or {}).get("price") if isinstance(offer.get("priceSpecification"),dict) else offer.get("price") or offer.get("lowPrice"))
    if price is None:
        t = soup.find("meta", property="product:price:amount"); price = _num(t["content"]) if t else None
    avail = str(offer.get("availability", ""))
    # مجهول يبقى None حتى لا يمسح فحصٌ ناقص حالةَ توفر معروفة
    available = 1 if "InStock" in avail else 0 if "OutOfStock" in avail else None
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
    if price is None:
        m=re.search(r'"(?:final_price|finalPrice|special_price|price_incl_tax)"\s*:\s*"?([\d.]+)', html_text)
        price=_num(m.group(1)) if m else None
    if not image:
        m=re.search(r'(https://[^"\' ]+\.(?:jpg|jpeg|png|webp)[^"\' ]*)', html_text)
        image=m.group(1) if m else None
    # السعر قبل الخصم: نون في بياناتها المدمجة، أمازون في basisPrice/listPrice
    old_price = None
    m = re.search(r'"(?:old_price|was_price|price_before_discount|list_price|listPrice)"\s*:\s*"?([\d,.]+)', html_text)
    if m: old_price = _num(m.group(1))
    if old_price is None:
        el = soup.select_one(".basisPrice .a-offscreen, #listPrice, .a-text-price .a-offscreen")
        old_price = _num(el.get_text()) if el else None
    if old_price is not None and price is not None and old_price <= price:
        old_price = None  # خصم وهمي أو قراءة خاطئة لا تُعرض
    if price is None:  # أمازون يعرض السعر في a-offscreen داخل كتلة السعر
        el = soup.select_one("#corePrice_feature_div .a-offscreen, .priceToPay .a-offscreen, #priceblock_ourprice")
        price = _num(el.get_text()) if el else None
    if not title:
        el = soup.select_one("#productTitle")
        title = el.get_text().strip() if el else title
    if not image:
        el = soup.select_one("#landingImage, #imgTagWrapperId img")
        image = (el.get("src") or el.get("data-old-hires")) if el else image
    if not seller and "amazon." in url:
        el = soup.select_one("#merchant-info, #sellerProfileTriggerId, #tabular-buybox .tabular-buybox-text")
        txt = el.get_text(" ", strip=True) if el else ""
        m = re.search(r"(?:Sold by|يباع من|البائع)[:\s]*([^\n|]{2,60})", txt)
        seller = m.group(1).strip() if m else ("Amazon.sa" if "amazon" in txt.lower() else None)
    if available is None and "amazon." in url:
        el = soup.select_one("#availability")
        txt = el.get_text(" ", strip=True).lower() if el else ""
        if "in stock" in txt or "متوفر" in txt: available = 1
        elif "unavailable" in txt or "غير متوفر" in txt: available = 0
    if not seller and "jarir.com" in url: seller="جرير"
    if not seller and "noon.com" in url: seller="نون"
    qty = offer.get("inventoryLevel")
    qty = qty.get("value") if isinstance(qty, dict) else qty
    scarce = re.search(r"(?:only\s+(\d+)\s+left|باقي\s+(\d+)|لم يتبق سوى\s+(\d+))", html_text, re.I)
    scarce_n = next((int(g) for g in scarce.groups() if g), None) if scarce else None
    low_stock = 1 if (isinstance(qty,(int,float)) and qty<=2) or "LimitedAvailability" in avail \
        or (scarce_n is not None and scarce_n <= 2) else 0
    return {"title": (title or "منتج").strip(), "price": price, "old_price": old_price,
            "available": available, "variant": variant_of(title),
            "seller": seller, "image": image, "low_stock": low_stock}


BLOCK_MARKERS = ("enter the characters you see below", "api-services-support@amazon",
                 "verify you are human", "are you a robot", "captcha")


async def fetch_raw(url, store):
    """جلب صفحة واحدة بتهدئة ثابتة متصاعدة عند الحجب؛ لا تجاوز لأي حماية."""
    until = _backoff_until(store)
    if time.time() < until:
        raise RuntimeError(f"{STORE_NAMES.get(store, store)} مهدأ بعد حجب سابق "
                           f"({int((until - time.time()) // 60)} دقيقة باقية)")
    try:
        async with httpx.AsyncClient(headers=UA, timeout=25, follow_redirects=True) as cl:
            r = await cl.get(url)
    except httpx.TransportError:
        # نون خلف Akamai يقطع اتصال شبكات الاستضافة أصلًا؛ إعادة المحاولة فورًا
        # تطيل الحجب، فالقطع تهدئة متصاعدة مثل 403 تمامًا.
        wait = _record_block(store, base=1800, cap=43200)
        raise RuntimeError(f"{STORE_NAMES.get(store, store)} قطع الاتصال، تهدئة {wait // 60} دقيقة")
    if r.status_code in (403, 429):
        ra = r.headers.get("Retry-After", "")
        hint = max(60, min(int(ra), 86400)) if ra.isdigit() else None
        wait = _record_block(store, hint=hint)
        raise RuntimeError(f"المتجر رد {r.status_code}، تهدئة {wait // 60} دقيقة")
    r.raise_for_status()
    low = r.text[:200000].lower()
    if any(m in low for m in BLOCK_MARKERS) and "a-offscreen" not in low:
        wait = _record_block(store)
        raise RuntimeError(f"{STORE_NAMES.get(store, store)} طلب تحققًا بشريًا، تهدئة {wait // 60} دقيقة")
    _clear_block(store)  # نجاح حقيقي يصفّر عدّاد الحجب
    return r.text


async def fetch(url):
    store, _ = store_of(url)
    url = clean_url(url)
    return parse_product(await fetch_raw(url, store), url)



def parse_search_links(html_text, base, store):
    soup=BeautifulSoup(html_text,"html.parser"); out=[]; seen=set()
    for a in soup.find_all("a",href=True):
        u=clean_url(urljoin(base,a["href"]))
        if store_of(u) is None or store_of(u)[0]!=store or u in seen: continue
        if store=="jarir" and not re.search(r"-\d+\.html$",u): continue
        if store=="noon" and "/p/" not in u: continue
        if store=="amazon" and not re.search(r"/dp/[A-Z0-9]{10}$",u): continue
        seen.add(u); out.append(u)
    return out[:12]


def _card_prices(text):
    nums = [float(x.replace(",", "")) for x in
            re.findall(r"([\d,]+(?:\.\d+)?)\s*(?:ريال|ر\.س|SAR)", text or "")]
    nums = [n for n in nums if n > 0]
    if not nums:
        return None, None
    price = min(nums)
    olds = [n for n in nums if price < n < price * 5]
    return price, (max(olds) if olds else None)


def parse_listing(html_text, base, store, limit=8):
    """منتجات من صفحة القسم/البحث نفسها بطلب واحد، بدل فتح كل منتج على حدة.
    ده أهم تخفيف: 9 طلبات كانت تستفز حجب نون/أمازون، وطلب واحد يكفي للعروض."""
    soup = BeautifulSoup(html_text, "html.parser")
    out, seen = [], set()
    if store == "amazon":
        for c in soup.select('div[data-component-type="s-search-result"]'):
            asin = c.get("data-asin") or ""
            if not re.fullmatch(r"[A-Z0-9]{10}", asin) or asin in seen:
                continue
            t = c.select_one("h2 span, h2 a span")
            pr = c.select_one(".a-price .a-offscreen")
            old = c.select_one(".a-text-price .a-offscreen")
            img = c.select_one("img.s-image")
            price = _num(pr.get_text()) if pr else None
            if not t or price is None:
                continue
            seen.add(asin)
            old_price = _num(old.get_text()) if old else None
            out.append({"store": store, "url": f"https://www.amazon.sa/dp/{asin}",
                        "title": t.get_text(" ", strip=True), "price": price,
                        "old_price": old_price if old_price and old_price > price else None,
                        "available": 1, "seller": None,
                        "image": img.get("src") if img else None, "low_stock": 0,
                        "variant": variant_of(t.get_text(" ", strip=True))})
            if len(out) >= limit:
                break
        return out
    # نون/جرير: بيانات مدمجة أولًا ثم كروت الروابط في الصفحة نفسها
    nd = soup.find("script", id="__NEXT_DATA__")
    if nd and nd.string:
        try:
            blob = json.loads(nd.string)
        except Exception:
            blob = None
        for o in _walk(blob) if blob else []:
            if not isinstance(o, dict):
                continue
            title = o.get("name") or o.get("title")
            price = _num(o.get("sale_price") or o.get("price"))
            raw_url = o.get("url") or o.get("path") or o.get("product_url") or ""
            if not title or price is None or "/p/" not in str(raw_url):
                continue
            u = clean_url(urljoin(base, str(raw_url)))
            if u in seen or store_of(u) is None or store_of(u)[0] != store:
                continue
            seen.add(u)
            old_price = _num(o.get("old_price") or o.get("was_price") or o.get("price_before_discount"))
            image = _img(o.get("image") or o.get("image_url"))
            out.append({"store": store, "url": u, "title": str(title).strip(), "price": price,
                        "old_price": old_price if old_price and old_price > price else None,
                        "available": 1, "seller": "نون" if store == "noon" else None,
                        "image": image, "low_stock": 0, "variant": variant_of(str(title))})
            if len(out) >= limit:
                return out
    for a in soup.find_all("a", href=True):
        u = clean_url(urljoin(base, a["href"]))
        if u in seen or store_of(u) is None or store_of(u)[0] != store:
            continue
        if store == "noon" and "/p/" not in u:
            continue
        if store == "jarir" and not re.search(r"-\d+\.html$", u):
            continue
        node, price, old_price, title = a, None, None, ""
        for _ in range(5):  # اصعد لكارت المنتج حول الرابط
            if node is None:
                break
            text = node.get_text(" ", strip=True)
            price, old_price = _card_prices(text)
            img = node.find("img") if hasattr(node, "find") else None
            title = (img.get("alt") if img and img.get("alt") else "") or a.get_text(" ", strip=True)
            if price is not None and len(title) >= 8:
                break
            node = node.parent
        if price is None or len(title) < 8:
            continue
        seen.add(u)
        img = node.find("img") if node is not None and hasattr(node, "find") else None
        out.append({"store": store, "url": u, "title": title.strip()[:160], "price": price,
                    "old_price": old_price, "available": 1,
                    "seller": "نون" if store == "noon" else ("جرير" if store == "jarir" else None),
                    "image": (img.get("src") or img.get("data-src")) if img else None,
                    "low_stock": 0, "variant": variant_of(title)})
        if len(out) >= limit:
            break
    return out


async def _collect(store, page_url, limit=6):
    """عروض من صفحة واحدة أولًا؛ فتح المنتجات احتياط أخير وبسقف صغير.
    نون تحديدًا: لا نفتح منتجاته فرادى أبدًا، طلب القسم الواحد أو لا شيء."""
    try:
        text = await fetch_raw(page_url, store)
    except Exception:
        return []
    listed = parse_listing(text, page_url, store, limit=limit)
    if len(listed) >= 3 or store == "noon":
        return listed[:limit]
    out = list(listed)
    have = {d["url"] for d in out}
    for u in parse_search_links(text, page_url, store):
        if len(out) >= limit or time.time() < _backoff_until(store):
            break
        if u in have:
            continue
        try:
            p = await fetch(u)
            if p["price"] is not None:
                out.append({"store": store, "url": u, **p})
        except Exception:
            pass
        await asyncio.sleep(1)  # إيقاع مهذب
    return out[:limit]


async def search_model(query):
    urls=[("jarir",f"https://www.jarir.com/catalogsearch/result/?q={quote_plus(query)}"),
          ("noon",f"https://www.noon.com/saudi-ar/search/?q={quote_plus(query)}"),
          ("amazon",f"https://www.amazon.sa/s?k={quote_plus(query)}")]
    results=[]
    for store,su in urls:
        results += await _collect(store, su)
    return results


def discount_pct(price, old_price):
    if not price or not old_price or old_price <= price:
        return 0
    return (old_price - price) / old_price * 100


async def category_deals(cat, force=False):
    """عروض قسم من نون وأمازون، مرتبة بالخصم، مع كاش يخفف الضغط على المتجرين.
    لو متجر محجوب نعرض الآخر أو الكاش مع وقته، بلا ادعاء تغطية كاملة."""
    label, noon_slug, query = CATEGORIES[cat]
    c = db()
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM deals_cache WHERE category=? ORDER BY at DESC", (cat,))]
    c.close()
    fresh = rows and not force and \
        (datetime.now(timezone.utc) - datetime.fromisoformat(rows[0]["at"])).total_seconds() < DEALS_CACHE_HOURS * 3600
    if fresh and not any(r["store"] == "noon" for r in rows) and time.time() >= _backoff_until("noon"):
        fresh = False  # كاش بلا نون لا يحبس القسم 6 ساعات بعد انتهاء تهدئتها
    if fresh:
        return rows, rows[0]["at"], []
    deals, blocked = [], []
    await sync_noon_feed()  # فيد رسمي إن ضبطه محمود؛ بلا فيد لا يحدث شيء
    feed = feed_deals_for(cat)
    if len(feed) >= 3:
        deals += feed[:8]  # مصدر رسمي يكفي، فلا نطلب نون المحجوب أصلًا
        got = feed[:8]
    else:
        if feed:
            deals += feed
            noon_urls = [f"https://www.noon.com/saudi-ar/{noon_slug}/",
                     f"https://www.noon.com/saudi-ar/search/?q={quote_plus(query)}"]
        got = []
        for su in noon_urls:  # صفحة القسم أولًا، والبحث احتياطًا لو لم تُقرأ
            got = await _collect("noon", su, limit=8)
            if got: break
        if got:
            have = {d["url"] for d in deals}
            deals += [d for d in got if d["url"] not in have]
        elif not feed and time.time() < _backoff_until("noon"): blocked.append("نون")
    got = await _collect("amazon", f"https://www.amazon.sa/s?k={quote_plus(query)}", limit=8)
    if got: deals += got
    elif time.time() < _backoff_until("amazon"): blocked.append("أمازون")
    if len(deals) < 4:  # جرير احتياطًا حتى لا يموت /deals بحجب نون وأمازون معًا
        got = await _collect("jarir", f"https://www.jarir.com/catalogsearch/result/?q={quote_plus(query)}", limit=8)
        if got: deals += got
        elif time.time() < _backoff_until("jarir"): blocked.append("جرير")
    if not deals:
        return rows, (rows[0]["at"] if rows else None), blocked
    deals.sort(key=lambda d: discount_pct(d["price"], d.get("old_price")), reverse=True)
    now = datetime.now(timezone.utc).isoformat()
    c = db(); c.execute("DELETE FROM deals_cache WHERE category=?", (cat,))
    for d in deals:
        c.execute("INSERT OR REPLACE INTO deals_cache VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (cat, d["store"], d["url"], d["title"], d["price"], d.get("old_price"),
                   d.get("image"), d.get("seller"), d.get("available"), now))
    c.commit(); c.close()
    return deals, now, blocked

# --- فيد نون الرسمي وإدخال المالك اليدوي ---
# نون يحجب شبكات الاستضافة (Akamai)، والطريق المشروع للعروض هو فيد كتالوج
# من حساب عمولة محمود نفسه (Admitad وغيرها) أو عروض يدخلها هو من التطبيق.
# لا تجاوز حماية هنا: الفيد مصدر رسمي مصمم لمواقع المقارنة والبوتات.
FEED_CATEGORY_WORDS = {
    "electronics": ("إلكترونيات", "جوال", "هاتف", "سماعات", "شاحن", "لابتوب", "تابلت", "ساعة ذكية",
                    "electronics", "mobile", "phone", "headphone", "laptop", "tablet", "charger"),
    "home": ("منزل", "مطبخ", "أثاث", "أجهزة منزلية", "مكنسة", "ثلاجة", "غسالة", "قهوة",
             "home", "kitchen", "furniture", "appliance", "vacuum", "coffee"),
    "fashion": ("أزياء", "ملابس", "أحذية", "حذاء", "شنطة", "ساعة يد", "نظارة",
                "fashion", "clothing", "shoes", "sneakers", "bag", "watch", "sunglasses"),
    "beauty": ("جمال", "عطر", "عطور", "عناية", "مكياج", "شعر", "بشرة",
               "beauty", "perfume", "fragrance", "skincare", "makeup", "hair"),
    "toys": ("ألعاب", "لعبة", "أطفال", "رضع", "toys", "kids", "baby", "game"),
    "sports": ("رياضة", "لياقة", "دراجة", "تخييم", "sports", "fitness", "bike", "outdoor", "camping"),
    "grocery": ("بقالة", "منظفات", "طعام", "مشروبات", "قهوة مطحونة", "grocery", "food", "detergent", "beverage"),
}
_FEED_ALIASES = {
    "title": ("title", "name", "productname", "producttitle", "offername"),
    "price": ("price", "saleprice", "currentprice", "finalprice", "discountedprice", "priceafterdiscount"),
    "old_price": ("oldprice", "wasprice", "listprice", "originalprice", "pricebeforediscount", "rrp", "msrp"),
    "url": ("url", "link", "producturl", "deeplink", "affiliateurl", "trackinglink", "goto", "href"),
    "image": ("image", "imageurl", "picture", "img", "photo", "thumbnail", "image link", "imagelink"),
    "category": ("category", "categoryname", "categorypath", "cat", "department", "section"),
    "seller": ("seller", "brand", "vendor", "merchant", "store"),
    "available": ("available", "availability", "instock", "stock", "quantity"),
}

def _feed_key(k):
    return re.sub(r"[^a-z0-9\u0600-\u06ff]", "", str(k).strip().lower())

def classify_feed_category(text):
    t = (text or "").lower()
    for cat, words in FEED_CATEGORY_WORDS.items():
        if any(w.lower() in t for w in words):
            return cat
    return "all"

def _normalize_feed_row(row):
    norm = {}
    for k, v in (row or {}).items():
        norm.setdefault(_feed_key(k), v)
    def pick(field):
        for alias in _FEED_ALIASES[field]:
            v = norm.get(_feed_key(alias))
            if v not in (None, ""):
                return v
        return None
    title, url = pick("title"), pick("url")
    price = _num(pick("price"))
    if not title or not url or not price or price <= 0:
        return None
    url = str(url).strip()
    if not url.startswith("http"):
        return None
    old = _num(pick("old_price"))
    cat_text = f"{pick('category') or ''} {title}"
    avail_raw = str(pick("available") or "").lower()
    return {"store": "noon", "url": url, "title": str(title).strip()[:200],
            "price": price, "old_price": old if old and old > price else None,
            "image": _img(str(pick("image") or "")) or None,
            "seller": str(pick("seller") or "نون")[:60],
            "available": 0 if avail_raw in ("0", "false", "out of stock", "غير متوفر") else 1,
            "category": classify_feed_category(cat_text), "variant": variant_of(str(title))}

def parse_feed_bytes(data):
    """فيد كتالوج رسمي CSV أو XML (YML/Admitad) أو JSON، بأسماء حقول مرنة."""
    if isinstance(data, str):
        data = data.encode()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1256"):
        try:
            text = data.decode(enc); break
        except UnicodeDecodeError:
            continue
    if text is None:
        return []
    stripped = text.lstrip()
    rows = []
    if stripped.startswith(("{", "[")):
        try:
            obj = json.loads(text)
        except Exception:
            obj = None
        for o in _walk(obj) if obj is not None else []:
            if isinstance(o, dict):
                r = _normalize_feed_row(o)
                if r: rows.append(r)
    elif stripped.startswith("<"):
        try:
            root = ET.fromstring(data)
        except Exception:
            return []
        cat_names = {}
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1].lower() == "category" and el.get("id"):
                cat_names[el.get("id")] = (el.text or "").strip()
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1].lower() not in ("offer", "item", "product", "entry"):
                continue
            row = dict(el.attrib)
            for child in el:
                tag = child.tag.rsplit("}", 1)[-1]
                if child.text and child.text.strip():
                    row.setdefault(tag, child.text.strip())
                for k, v in child.attrib.items():
                    row.setdefault(f"{tag}_{k}", v)
            if row.get("categoryId") in cat_names:
                row["category"] = cat_names[row["categoryId"]]
            r = _normalize_feed_row(row)
            if r: rows.append(r)
    else:
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except Exception:
            dialect = csv.excel
        for row in csv.DictReader(io.StringIO(text), dialect=dialect):
            r = _normalize_feed_row(row)
            if r: rows.append(r)
    seen, out = set(), []
    for r in rows:
        if r["url"] in seen:
            continue
        seen.add(r["url"]); out.append(r)
    return out

def _store_feed_deals(deals, source):
    now = datetime.now(timezone.utc).isoformat()
    c = db()
    c.execute("DELETE FROM feed_deals WHERE source=?", (source,))
    for d in deals:
        c.execute("INSERT OR REPLACE INTO feed_deals VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (d.get("category", "all"), "noon", d["url"], d["title"], d["price"],
                   d.get("old_price"), d.get("image"), d.get("seller"), source, now))
    c.commit(); c.close()
    return len(deals)

def feed_deals_for(cat, max_age_hours=48):
    c = db()
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM feed_deals WHERE category IN (?, 'all') ORDER BY at DESC", (cat,))]
    c.close()
    fresh = []
    for r in rows:
        age_h = 999
        try:
            age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(r["at"])).total_seconds() / 3600
        except Exception:
            pass
        limit = 24 * 14 if r.get("source") == "manual" else max_age_hours
        if age_h <= limit and r["price"]:
            r["available"] = 1
            fresh.append(r)
    fresh.sort(key=lambda d: discount_pct(d["price"], d.get("old_price")), reverse=True)
    return fresh

async def sync_noon_feed(force=False):
    """مزامنة فيد رسمي مضبوط من حساب محمود؛ الرابط لا يُعرض ولا يُكتب في الملف."""
    url = NOON_FEED_URL or _setting("noon_feed_url") or ""
    if not url:
        return 0, "الفيد غير مضبوط"
    last = float(_setting("noon_feed_last_sync", "0") or 0)
    if not force and time.time() - last < 6 * 3600:
        return -1, "الفيد حديث"
    try:
        async with httpx.AsyncClient(headers={"User-Agent": "AlrmadyTrack/1.0"}, timeout=30,
                                     follow_redirects=True) as cl:
            r = await cl.get(url)
        r.raise_for_status()
        if len(r.content) > 30 * 1024 * 1024:
            raise ValueError("الفيد أكبر من 30MB")
        deals = parse_feed_bytes(r.content)
        if not deals:
            raise ValueError("الفيد اتقرأ بلا منتجات مفهومة")
        n = _store_feed_deals(deals, "feed")
        _set_setting("noon_feed_last_sync", time.time())
        _set_setting("noon_feed_count", n)
        _set_setting("noon_feed_error", None)
        return n, f"اتزامن {n} منتجًا من الفيد الرسمي"
    except Exception as e:
        _set_setting("noon_feed_last_sync", time.time())  # لا نطرق الفيد عند كل قسم
        _set_setting("noon_feed_error", type(e).__name__)
        return 0, f"مزامنة الفيد فشلت ({type(e).__name__})، هنحاول بعد 6 ساعات"


def noon_cashback_estimate(price):
    """تقدير كاش باك كوبون ضبطه المالك بنفسه (/nooncoupon)، لا أكواد منسوخة من مواقع.
    يرجع (الكود، مبلغ الكاش باك، السعر الفعلي) أو None."""
    code = _setting("noon_coupon_code")
    if not code or not price:
        return None
    try:
        pct = float(_setting("noon_cashback_pct", "0") or 0)
        cap = float(_setting("noon_cashback_cap", "0") or 0)
    except ValueError:
        return None
    if pct <= 0:
        return None
    back = price * pct / 100
    if cap > 0:
        back = min(back, cap)
    return code, back, price - back


def noon_benefit_lines(price):
    """استفادة عضو نون ون من غير دخول حسابه: حدود رسمية + كوبون/بنك مضبوطان يدويًا.
    رسميًا (مساعدة نون السعودية): إكسبريس توصيل مجاني فوق 50 ريالًا، ونفس اليوم
    للطلبات المؤهلة فوق 100، وسوبرمول فوق 100، ومينتس فوق 30. صفحة الدفع تحسم."""
    lines = []
    if price:
        if price >= 100:
            lines.append("👑 نون ون: فوق 100 ريالًا — توصيل إكسبريس مجاني، ونفس اليوم إن كان مؤهلًا")
        elif price >= 50:
            lines.append("👑 نون ون: فوق 50 ريالًا — توصيل إكسبريس مجاني")
        else:
            lines.append(f"👑 نون ون: ناقص {50 - price:,.0f} ريالًا لحد التوصيل المجاني (50)")
    est = noon_cashback_estimate(price)
    if est:
        code, back, eff = est
        lines.append(f"🎟️ كوبون {code}: كاش باك تقديري {back:,.0f} ريالًا — السعر الفعلي ~{eff:,.0f} ريالًا")
    bank = _setting("noon_bank_text")
    if bank:
        lines.append(f"🏦 عرض بنك مضبوط: {bank}")
    else:
        lines.append("🏦 قبل الدفع: شوف عرض بنكك في صفحة الدفع، وقارنه بالكوبون واختر الأكبر")
    return lines


def card(store_name, state, t, old_price=None, target=None, channel=False):
    """كارت العرض بنفس فكرة AzDeals: خصم، سعر، متوسط، سابق، وفّرت، ندرة، بائع."""
    link, aff = buy_link(t["store"], t["url"])
    price = t.get("price")
    prev = old_price or t.get("old_price")  # سابق التتبع أولًا، ثم سعر قبل الخصم
    pct = discount_pct(price, prev)
    lines = [f"🛒 {store_name}", f"{state}", "",
             f"🔥 خصم {pct:.0f}% — عرض اليوم" if pct else "📦 منتج متتبع",
             f"📦 {html.escape(t['title'])}"]
    if t.get("low_stock"):
        lines.append("⚠️ باقي قطعة واحدة — قرب النفاد!")
    if price is not None:
        lines.append(f"💰 السعر: {price:,.0f} ريالًا")
    if t.get("avg_price"):
        lines.append(f"📊 متوسط السعر: {t['avg_price']:,.0f} ريالًا")
    if prev:
        lines.append(f"💰 السعر السابق: {prev:,.0f} ريالًا")
        if price and prev > price:
            lines.append(f"✅ وفّرت: {prev - price:,.0f} ريالًا ({pct:.1f}%)")
    if target:
        lines.append(f"🎯 الهدف: {target:,.0f} ريالًا" + (" — تحقق ✅" if price and price <= target else ""))
    if t.get("store") == "noon":
        lines += noon_benefit_lines(price)
    if t.get("seller"): lines.append(f"🏪 البائع: {html.escape(str(t['seller']))}")
    if t.get("available") is not None:
        lines.append("✅ التوفر: متوفر" if t["available"] else "❌ التوفر: غير متوفر")
    lines.append(f"🕒 وقت الفحص: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    lines.append("⚠️ الأسعار ممكن تتغير في أي وقت، تأكد من السعر في المتجر قبل الشراء.")
    if aff: lines.append("#إعلان — رابط تسويقي قد يدر عمولة")
    rows = [[InlineKeyboardButton(f"🛍️ شوفه على {store_name}", url=link)]]
    if channel:
        if BOT_USERNAME:  # تتبع العرض من القناة يفتح البوت على المنتج نفسه
            if t.get("id"):
                rows.append([InlineKeyboardButton("👀 تتبع العرض",
                              url=f"https://t.me/{BOT_USERNAME}?start=track_{t['id']}")])
    elif t.get("id"):
        rows.append([InlineKeyboardButton("🎯 ضبط الهدف", callback_data=f"target:{t['id']}"),
                     InlineKeyboardButton("🛑 إيقاف التتبع", callback_data=f"stop:{t['id']}")])
        rows.append([InlineKeyboardButton("📘 تجهيز للنشر", callback_data=f"fb:{t['id']}")])
    if OFFERS_LINK:
        rows.append([InlineKeyboardButton("👀 تابع عروض أكتر", url=OFFERS_LINK)])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def _raqm():
    try:
        from PIL import features
        return features.check("raqm")
    except Exception:
        return False


def _shape(text):
    """تشكيل عربي مرة واحدة فقط: Pillow بـraqm يشكّل بنفسه، وبدونه reshaper+bidi."""
    if _raqm():
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text


def _font(size, arabic=False):
    from PIL import ImageFont
    paths = [os.environ.get("DEAL_FONT_PATH", "")]
    paths += (["/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
               "/usr/share/fonts/truetype/noto/NotoKufiArabic-Bold.ttf"] if arabic else
              ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"])
    paths.append("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    for path in paths:
        if path and os.path.exists(path):
            try: return ImageFont.truetype(path, size)
            except Exception: pass
    return ImageFont.load_default()


async def deal_image(t, old_price=None):
    """صورة كارت مصممة للقناة: صورة المنتج وشارة الخصم والسعر.
    لو غابت Pillow أو الصورة نرجع None والكارت يروح بصورة المنتج أو نصًا."""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    if not t.get("image"):
        return None
    try:
        async with httpx.AsyncClient(headers=UA, timeout=20, follow_redirects=True) as cl:
            r = await cl.get(t["image"]); r.raise_for_status()
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception:
        return None
    W, H = 1080, 1080
    canvas = Image.new("RGB", (W, H), (18, 18, 24))
    img.thumbnail((W, 760))
    canvas.paste(img, ((W - img.width) // 2, 0))
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, 760, W, H], fill=(18, 18, 24))
    price, prev = t.get("price"), old_price or t.get("old_price")
    pct = discount_pct(price, prev)
    if pct:
        d.ellipse([W - 300, 30, W - 30, 300], fill=(230, 57, 70))
        d.text((W - 165, 165), f"-{pct:.0f}%", font=_font(84), fill="white", anchor="mm")
    d.text((40, 800), "Alrmady Track", font=_font(44), fill=(255, 209, 102))
    arabic_font = any(os.path.exists(x) for x in
                      [os.environ.get("DEAL_FONT_PATH", ""),
                       "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
                       "/usr/share/fonts/truetype/noto/NotoKufiArabic-Bold.ttf"])
    if price is not None:
        if arabic_font:
            d.text((40, 870), _shape(f"{price:,.0f} ريالًا"), font=_font(76, arabic=True), fill="white",
                   direction="rtl" if _raqm() else None)
        else:  # خط عربي غائب على الاستضافة: أرقام لاتينية نظيفة بدل مربعات
            d.text((40, 870), f"{price:,.0f} SAR", font=_font(76), fill="white")
    if prev and price and prev > price:
        if arabic_font:
            d.text((40, 975), _shape(f"بدل {prev:,.0f} - وفّرت {prev - price:,.0f} ريالًا"),
                   font=_font(48, arabic=True), fill=(140, 230, 160),
                   direction="rtl" if _raqm() else None)
        else:
            d.text((40, 975), f"was {prev:,.0f} - save {prev - price:,.0f} SAR",
                   font=_font(48), fill=(140, 230, 160))
    buf = io.BytesIO(); canvas.save(buf, "JPEG", quality=88); buf.seek(0)
    buf.name = "deal.jpg"
    return buf


async def send_card(bot, chat_id, t, state, old_price=None, channel=False):
    text, kb = card(STORE_NAMES[t["store"]], state, t, old_price, t.get("target"), channel=channel)
    if channel:  # كارت القناة بصورة مصممة أولًا
        img = await deal_image(t, old_price)
        if img:
            try:
                await bot.send_photo(chat_id, img, caption=text, reply_markup=kb); return
            except Exception: pass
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
    arg = ctx.args[0] if ctx.args else ""
    if arg.startswith("track_"):  # جاي من زر «تتبع العرض» في قناة العروض
        tid = arg[6:]
        c = db(); src = c.execute("SELECT * FROM tracks WHERE id=?", (tid,)).fetchone(); c.close()
        if src and src["user_id"] != uid:
            await _add_track(u, ctx, src["store"], src["url"]); return
    await u.message.reply_text(
        f"Alrmady Track 🛒\nابعت رابط منتج من نون أو أمازون السعودية أو جرير، أو اسم الموديل وأنا أعرض ألوانه وأحجامه وأراقب اللي تختاره.\n"
        f"🔥 عروض الأقسام من نون وأمازون (وجرير احتياطًا لو متجر مهدأ): /deals\n"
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


async def _add_track(u, ctx, store, url, known=None):
    """بدء تتبع منتج واحد بحد المجاني/Pro، وكارت كامل أو سبب واضح."""
    uid = u.effective_user.id; c = db()
    c.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,)); c.commit()
    exists = c.execute("SELECT id FROM tracks WHERE user_id=? AND url=? AND active=1", (uid, url)).fetchone()
    n = c.execute("SELECT COUNT(*) n FROM tracks WHERE user_id=? AND active=1", (uid,)).fetchone()["n"]
    lim = PRO_LIMIT if await is_pro(ctx.application, uid) else FREE_LIMIT
    if not exists and n >= lim:
        c.close(); await u.effective_message.reply_text(f"وصلت حدك {lim} منتجات. /pro لرفع الحد."); return
    p = known
    if p is None:
        try: p = await fetch(url)
        except Exception as e:
            c.close(); await u.effective_message.reply_text(f"ما قدرتش أقرأ المنتج: {e}"); return
    if p.get("price") is None:
        c.close(); await u.effective_message.reply_text("المنتج اتقرأ بلا سعر، فمش هبدأ تتبعًا ناقصًا. جرّب الرابط تاني بعد شوية."); return
    c.execute("""INSERT INTO tracks(user_id,store,url,title,price,old_price,available,seller,image,low_stock,checked_at)
      VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,url) DO UPDATE SET active=1,
      price=excluded.price, old_price=COALESCE(excluded.old_price,tracks.old_price),
      available=COALESCE(excluded.available,tracks.available), title=excluded.title,
      image=COALESCE(excluded.image,tracks.image), seller=COALESCE(excluded.seller,tracks.seller),
      low_stock=excluded.low_stock""",
      (uid, store, url, p["title"], p["price"], p.get("old_price"), p.get("available"),
       p.get("seller"), p.get("image"), p.get("low_stock", 0), datetime.now(timezone.utc).isoformat()))
    c.commit()
    t = dict(c.execute("SELECT * FROM tracks WHERE user_id=? AND url=?", (uid, url)).fetchone()); c.close()
    await send_card(ctx.bot, uid, t, "👀 بدأ التتبع")
    await u.effective_message.reply_text("🎯 عايز تنبيه عند سعر معين؟ دوس «ضبط الهدف» في الكارت أو ابعت: /target "
                               f"{t['id']} السعر")


async def deals_cmd(u: Update, ctx):
    kb = [[InlineKeyboardButton(label, callback_data=f"cat:{key}")]
          for key, (label, _, _) in CATEGORIES.items()]
    await u.message.reply_text("🔥 العروض! اختر قسمًا من نون وأمازون السعودية (وجرير احتياطًا عند الحجب):",
                               reply_markup=InlineKeyboardMarkup(kb))


async def show_category(bot, chat_id, uid, cat):
    label = CATEGORIES[cat][0]
    deals, at, blocked = await category_deals(cat)
    if not deals:
        msg = f"{label}: ما فيش عروض مقروءة دلوقتي."
        if blocked: msg += f" ({' و'.join(blocked)} مهدأ بعد حجب/تحقق، هنحاول بعد التهدئة.)"
        await bot.send_message(chat_id, msg); return
    c = db(); c.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
    c.execute("DELETE FROM search_results WHERE user_id=?", (uid,)); rows = []
    for d in deals[:10]:
        cur = c.execute("""INSERT INTO search_results(user_id,store,url,title,price,image,variant,at,available,old_price,seller)
          VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
          (uid, d["store"], d["url"], d["title"], d["price"], d.get("image"), d.get("variant", ""),
           datetime.now(timezone.utc).isoformat(), d.get("available"), d.get("old_price"), d.get("seller")))
        rows.append((cur.lastrowid, d))
    c.commit(); c.close()
    stores_here = " و".join(dict.fromkeys(STORE_NAMES[d["store"]] for d in deals))
    lines = [f"🔥 عروض {label} — {stores_here}، مرتبة بالخصم:"]
    if blocked: lines.append(f"⚠️ {' و'.join(blocked)} مهدأ دلوقتي، دي عروض المتجر التاني/الكاش.")
    if at: lines.append(f"🕒 آخر تحديث: {at[:16].replace('T', ' ')} UTC")
    kb = []
    for rid, d in rows:
        pct = discount_pct(d["price"], d.get("old_price"))
        tag = f"-{pct:.0f}% " if pct else ""
        old = f" بدل {d['old_price']:,.0f}" if d.get("old_price") else ""
        eff = ""
        if d["store"] == "noon":
            est = noon_cashback_estimate(d["price"])
            if est: eff = f" · بعد كاش باك {est[0]} ~{est[2]:,.0f}"
        lines.append(f"• {tag}{STORE_NAMES[d['store']]} | {d['price']:,.0f} ريالًا{old}{eff} | {d['title'][:60]}")
        kb.append([InlineKeyboardButton(f"➕ تابع {tag}{d['price']:,.0f} ريالًا — {STORE_NAMES[d['store']]}",
                                        callback_data=f"pick:{rid}")])
    lines.append("⚠️ الأسعار ممكن تتغير في أي وقت.")
    await bot.send_message(chat_id, "\n".join(lines), reply_markup=InlineKeyboardMarkup(kb))


def _is_owner(uid):
    owner = _setting("owner_id")
    return uid in (ADMIN_ID, int(owner) if owner and str(owner).isdigit() else 0)



_deals_scan_lock = asyncio.Lock()

async def scan_deals(bot, manual=False):
    """فحص دوري للأقسام بنفس نظام بوت المعدات: مسح آلي كل DEALS_SCAN_HOURS،
    كارت تيليجرام للجديد فقط (رابط+سعر لم يُرسل)، أول فحص خط أساس صامت،
    سقف كروت لكل فحص، وخصم أدنى حتى لا تتحول القناة لدوشة.
    المصدر: فيد نون الرسمي أولًا، ثم صفحة قسم نون بطلب واحد إن لم تكن مهدأة،
    وأمازون وجرير احتياطًا — الحجب تهدئة لا تجاوز."""
    if _deals_scan_lock.locked():
        return {"busy": True}
    async with _deals_scan_lock:
        baseline = not _setting("deals_baseline_done")
        found, blocked_all, per_store = [], [], {}
        for cat in CATEGORIES:
            try:
                deals, at, blocked = await category_deals(cat, force=True)
            except Exception:
                deals, blocked = [], []
            blocked_all += [b for b in blocked if b not in blocked_all]
            for d in deals:
                per_store[d["store"]] = per_store.get(d["store"], 0) + 1
                if discount_pct(d["price"], d.get("old_price")) >= DEALS_MIN_DISCOUNT:
                    found.append({**d, "category": cat})
            await asyncio.sleep(1)  # إيقاع مهذب بين الأقسام
        found.sort(key=lambda d: discount_pct(d["price"], d.get("old_price")), reverse=True)
        now = datetime.now(timezone.utc).isoformat()
        new_deals, seen_urls = [], set()
        c = db()
        for d in found:
            if d["url"] in seen_urls:
                continue
            seen_urls.add(d["url"])
            cur = c.execute("INSERT OR IGNORE INTO deals_seen VALUES(?,?,?)", (d["url"], d["price"], now))
            if cur.rowcount:
                new_deals.append(d)
        c.commit(); c.close()
        dest = OFFERS_CHANNEL if (DEALS_TO_CHANNEL and OFFERS_CHANNEL) else (ADMIN_ID or int(_setting("owner_id", "0") or 0))
        sent = 0
        # خط الأساس صامت في الفحص الدوري، واليدوي يعرض عينة للمالك كإثبات
        to_send = new_deals[:DEALS_SCAN_CAP] if (manual or not baseline) else []
        if dest:
            for d in to_send:
                label = CATEGORIES[d["category"]][0]
                try:
                    await send_card(bot, dest, d, f"🔥 عرض جديد — {label}", channel=True)
                    sent += 1
                except Exception:
                    c = db(); c.execute("DELETE FROM deals_seen WHERE url=? AND price=?", (d["url"], d["price"]))
                    c.commit(); c.close()  # فشل الإرسال لا يحبس العرض، يعاد في الفحص الجاي
        if baseline:
            _set_setting("deals_baseline_done", now)
        result = {"found": len(found), "new": len(new_deals), "sent": sent,
                  "blocked": blocked_all, "per_store": per_store, "baseline": baseline, "at": now}
        _set_setting("deals_last_scan", now)
        _set_setting("deals_last_result", json.dumps(result, ensure_ascii=False))
        return result


async def dealscan_cmd(u: Update, ctx):
    if not _is_owner(u.effective_user.id):
        await u.message.reply_text("الأمر ده للمالك. عروض الأقسام من /deals"); return
    await u.message.reply_text("🔎 فحص أقسام شغال (نون فيد/قسم، أمازون، جرير احتياطًا)...")
    r = await scan_deals(ctx.bot, manual=True)
    if r.get("busy"):
        await u.message.reply_text("في فحص شغال دلوقتي، استنى يخلص."); return
    stores = " · ".join(f"{STORE_NAMES[k]}: {v}" for k, v in r["per_store"].items()) or "لا شيء مقروء"
    await u.message.reply_text(
        f"✅ خلص الفحص: عروض فوق {DEALS_MIN_DISCOUNT:.0f}% خصم: {r['found']} · جديد: {r['new']} · اتبعت كروت: {r['sent']}\n"
        f"المقروء بالأقسام: {stores}\n"
        f"المهدأ: {' و'.join(r['blocked']) if r['blocked'] else 'لا شيء'}"
        + ("\nده أول فحص: خط أساس، والجديد بعده بس اللي هيوصلك." if r["baseline"] else ""))

async def noon_cmd(u: Update, ctx):
    est_code = _setting("noon_coupon_code")
    bank = _setting("noon_bank_text")
    await u.message.reply_text(
        "👑 نون ون — أقصى استفادة من غير ما البوت يدخل حسابك:\n"
        "• إكسبريس: توصيل مجاني فوق 50 ريالًا، ونفس اليوم للمؤهل فوق 100\n"
        "• سوبرمول فوق 100 · مينتس فوق 30 · خصومات أعضاء حصرية وأولوية دعم\n"
        "• البوت بيحسب لك في كل كارت نون: حد التوصيل، وكاش باك الكوبون المضبوط، والسعر الفعلي\n"
        "• عروض البنوك موسمية وتظهر في صفحة الدفع؛ قارنها بالكوبون واختر الأكبر، فغالبًا خصم واحد بس\n"
        "• بطاقة ساب نون فيزا (رسميًا): كاش باك 10% رصيد نون حتى 1,000 ريال/شهر وسنتين نون ون مجانًا — تحقق من البنك قبل أي تقديم\n"
        f"الكوبون المضبوط: {est_code or 'لا شيء'} · عرض البنك المضبوط: {bank or 'لا شيء'}\n"
        "المالك يضبطهما: /nooncoupon الكود النسبة الحد · /noonbank نص العرض")


async def nooncoupon_cmd(u: Update, ctx):
    if not _is_owner(u.effective_user.id):
        await u.message.reply_text("الضبط للمالك بس."); return
    parts = (u.message.text or "").split()
    if len(parts) >= 2 and parts[1].lower() == "off":
        for k in ("noon_coupon_code", "noon_cashback_pct", "noon_cashback_cap"):
            _set_setting(k, None)
        await u.message.reply_text("اتشال كوبون نون المضبوط."); return
    if len(parts) < 4:
        await u.message.reply_text("الصيغة: /nooncoupon الكود نسبة_الكاش_باك الحد_الأقصى\nمثال: /nooncoupon ABC 5 25\nوللإلغاء: /nooncoupon off"); return
    try:
        pct, cap = float(parts[2]), float(parts[3])
        assert 0 < pct <= 100 and cap >= 0
    except Exception:
        await u.message.reply_text("النسبة والحد أرقام، مثال: /nooncoupon ABC 5 25"); return
    _set_setting("noon_coupon_code", parts[1])
    _set_setting("noon_cashback_pct", pct)
    _set_setting("noon_cashback_cap", cap)
    await u.message.reply_text(f"🎟️ اتضبط كوبون نون {parts[1]}: كاش باك {pct:g}% حتى {cap:g} ريالًا، وهيظهر تقديره في كروت نون.")


async def noonbank_cmd(u: Update, ctx):
    if not _is_owner(u.effective_user.id):
        await u.message.reply_text("الضبط للمالك بس."); return
    text = (u.message.text or "").split(maxsplit=1)
    if len(text) < 2 or text[1].strip().lower() == "off":
        _set_setting("noon_bank_text", None)
        await u.message.reply_text("اتشال عرض البنك المضبوط."); return
    _set_setting("noon_bank_text", text[1].strip()[:200])
    await u.message.reply_text("🏦 اتضبط عرض البنك وهيظهر في كروت نون.")


async def noonfeed_cmd(u: Update, ctx):
    if not _is_owner(u.effective_user.id):
        await u.message.reply_text("ضبط فيد نون للمالك بس."); return
    parts = (u.message.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if arg.lower() == "off":
        _set_setting("noon_feed_url", None)
        await u.message.reply_text("اتشال رابط الفيد المضبوط من البوت."); return
    if arg.lower() == "sync":
        n, msg = await sync_noon_feed(force=True)
        await u.message.reply_text(("✅ " if n > 0 else "⚠️ ") + msg); return
    if arg.startswith("http"):
        _set_setting("noon_feed_url", arg)
        n, msg = await sync_noon_feed(force=True)
        await u.message.reply_text(("✅ اتضبط الفيد. " if n > 0 else "اتحفظ الرابط. ⚠️ ") + msg +
                                   "\nالرابط محفوظ في قاعدة البوت ولا يظهر في أي كارت."); return
    count = _setting("noon_feed_count", "0")
    err = _setting("noon_feed_error")
    configured = bool(NOON_FEED_URL or _setting("noon_feed_url"))
    await u.message.reply_text(
        f"📰 فيد نون الرسمي: {'مضبوط' if configured else 'غير مضبوط'} · منتجات آخر مزامنة: {count}"
        + (f" · آخر خطأ: {err}" if err else "") +
        "\nالضبط: /noonfeed رابط_الفيد_من_حساب_العمولة\nمزامنة فورية: /noonfeed sync · إلغاء: /noonfeed off"
        "\nأو ابعت ملف CSV/XML/JSON للفيد هنا وهيتستورد. وعرض يدوي من تطبيق نون: /adddeal")


async def adddeal_cmd(u: Update, ctx):
    """عرض نون يدخله محمود من التطبيق بنفسه، فيظهر في قسمه 14 يومًا."""
    if not _is_owner(u.effective_user.id):
        await u.message.reply_text("إضافة العروض اليدوية للمالك بس."); return
    text = (u.message.text or "").split(maxsplit=1)
    body = text[1] if len(text) > 1 else ""
    parts = [x.strip() for x in body.split("|")]
    if len(parts) < 4:
        cats = "، ".join(CATEGORIES)
        await u.message.reply_text(
            "الصيغة: /adddeal القسم | اسم المنتج | السعر | السعر_قبل_الخصم | رابط_نون\n"
            f"الأقسام: {cats}\nمثال: /adddeal electronics | سماعات سوني | 199 | 399 | https://www.noon.com/saudi-ar/.../p/")
        return
    cat, title = parts[0], parts[1]
    price, old = _num(parts[2]), _num(parts[3]) if len(parts) > 3 else None
    url = parts[4] if len(parts) > 4 else ""
    if cat not in CATEGORIES or not title or not price or not url.startswith("http"):
        await u.message.reply_text("راجع القسم والسعر والرابط، الصيغة في /adddeal بلا تفاصيل."); return
    deal = {"category": cat, "url": url, "title": title[:200], "price": price,
            "old_price": old if old and old > price else None, "image": None, "seller": "نون"}
    now = datetime.now(timezone.utc).isoformat()
    c = db()
    c.execute("INSERT OR REPLACE INTO feed_deals VALUES(?,?,?,?,?,?,?,?,?,?)",
              (cat, "noon", url, deal["title"], price, deal["old_price"], None, "نون", "manual", now))
    c.commit(); c.close()
    pct = discount_pct(price, deal["old_price"])
    await u.message.reply_text(f"✅ اتضاف عرض نون يدوي في {CATEGORIES[cat][0]}: {title[:60]} — {price:,.0f} ريالًا"
                               + (f" (-{pct:.0f}%)" if pct else "") + "، وهيظهر في /deals.")


async def on_document(u: Update, ctx):
    """استيراد ملف فيد يرفعه المالك (CSV/XML/JSON من حساب عمولته)."""
    if not _is_owner(u.effective_user.id):
        return
    doc = u.message.document
    if not doc or (doc.file_size or 0) > 30 * 1024 * 1024:
        await u.message.reply_text("الملف كبير أو غير موجود؛ الحد 30MB."); return
    try:
        f = await doc.get_file()
        data = bytes(await f.download_as_bytearray())
        deals = parse_feed_bytes(data)
    except Exception as e:
        await u.message.reply_text(f"ما قدرتش أقرأ الملف ({type(e).__name__})."); return
    if not deals:
        await u.message.reply_text("الملف اتقرأ بلا منتجات مفهومة؛ لازم أعمدة اسم وسعر ورابط على الأقل."); return
    n = _store_feed_deals(deals, "file")
    _set_setting("noon_feed_count", n)
    await u.message.reply_text(f"✅ اتستورد {n} منتج نون من الملف، وهيظهروا في /deals بالأقسام مرتبين بالخصم.")


async def target_cmd(u: Update, ctx):
    uid = u.effective_user.id; parts = (u.message.text or "").split()
    c = db()
    if len(parts) < 3:
        rows = c.execute("SELECT id,title,price,target FROM tracks WHERE user_id=? AND active=1", (uid,)).fetchall()
        c.close()
        if not rows: await u.message.reply_text("مفيش منتجات متتبعة."); return
        await u.message.reply_text("\n".join(
            f"#{r['id']} {r['title'][:50]} — {r['price']:,.0f} ريالًا، الهدف: "
            f"{r['target']:,.0f}" if r["target"] else f"#{r['id']} {r['title'][:50]} — بلا هدف"
            for r in rows) + "\nلضبط هدف: /target رقم_المنتج السعر"); return
    try:
        tid, price = int(parts[1]), float(parts[2].replace(",", ""))
        assert price > 0
    except Exception:
        c.close(); await u.message.reply_text("الصيغة: /target رقم_المنتج السعر"); return
    cur = c.execute("UPDATE tracks SET target=? WHERE id=? AND user_id=? AND active=1", (price, tid, uid))
    c.commit(); c.close()
    await u.message.reply_text(f"🎯 اتضبط الهدف {price:,.0f} ريالًا، هنبهك أول ما يوصل له."
                               if cur.rowcount else "المنتج ده مش في تتبعاتك. /list")


async def status_cmd(u: Update, ctx):
    c = db()
    n = c.execute("SELECT COUNT(*) n FROM tracks WHERE active=1").fetchone()["n"]
    users = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]; c.close()
    cool = [f"{STORE_NAMES[s]} مهدأ {int((_backoff_until(s)-time.time())//60)} دقيقة"
            for s in STORE_NAMES if _backoff_until(s) > time.time()]
    await u.message.reply_text(
        f"Alrmady Track\nقاعدة البيانات: {DB_PATH}\n"
        f"{'✅ ثابتة على Volume/مسار مضبوط' if db_is_persistent() else '⚠️ قد تضيع مع إعادة النشر: اربط Volume على /data في Railway'}\n"
        f"مستخدمون: {users} · تتبعات نشطة: {n}\n"
        f"المتاجر المهدأة: {'، '.join(cool) if cool else 'لا شيء'}\n"
        f"فيد نون: {'مضبوط، ' + str(_setting('noon_feed_count', '0')) + ' منتجًا' if (NOON_FEED_URL or _setting('noon_feed_url')) else 'غير مضبوط (/noonfeed)'}\n"
        f"فحص الأقسام الدوري: كل {DEALS_SCAN_HOURS} ساعات · آخر فحص: {(_setting('deals_last_scan') or 'لسه')[:16].replace('T', ' ')} · فحص فوري للمالك: /dealscan")


async def on_link(u: Update, ctx):
    text = (u.message.text or "").strip()
    pending = ctx.user_data.pop("await_target", None)
    if pending:  # رد على زر «ضبط الهدف»: الرقم اللي بعته هو الهدف
        price = _num(text)
        if price and price > 0:
            c = db(); c.execute("UPDATE tracks SET target=? WHERE id=? AND user_id=?",
                                (price, pending, u.effective_user.id)); c.commit(); c.close()
            await u.message.reply_text(f"🎯 اتضبط الهدف {price:,.0f} ريالًا، هنبهك أول ما يوصل له."); return
        ctx.user_data["await_target"] = pending
        await u.message.reply_text("ابعت السعر المستهدف رقمًا بس، مثال: 999"); return
    m = re.search(r"https?://\S+", text)
    if not m:
        query = text
        if len(query) < 3:
            await u.message.reply_text("ابعت رابط منتج أو اسم الموديل، أو /deals لعروض الأقسام."); return
        await u.message.reply_text(f"🔎 بدور على {query} في جرير ونون وأمازون السعودية...")
        results = await search_model(query)
        if not results:
            await u.message.reply_text("ما لقيتش نتائج مقروءة دلوقتي (ممكن متجر مهدأ بعد حجب). جرّب اسمًا أدق أو ابعت رابط منتج."); return
        uid = u.effective_user.id; c = db(); c.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
        c.execute("DELETE FROM search_results WHERE user_id=?", (uid,)); rows = []
        for r in results[:10]:
            cur = c.execute("""INSERT INTO search_results(user_id,store,url,title,price,image,variant,at,available,old_price,seller)
              VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
              (uid, r["store"], r["url"], r["title"], r["price"], r.get("image"), r.get("variant"),
               datetime.now(timezone.utc).isoformat(), r.get("available"), r.get("old_price"), r.get("seller")))
            rows.append((cur.lastrowid, r))
        c.commit(); c.close()
        lines = [f"🔎 نتائج {query} — اختر اللون والحجم اللي تتابعهم:"]
        kb = []
        for rid, r in rows:
            name = STORE_NAMES[r["store"]]
            lines.append(f"• {name} | {r.get('variant','')} | {r['price']:,.0f} ريالًا | {r['title'][:70]}")
            kb.append([InlineKeyboardButton(f"👀 تابع {name} {r.get('variant','')} — {r['price']:,.0f} ريالًا", callback_data=f"pick:{rid}")])
        await u.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(kb)); return
    url = clean_url(m.group().rstrip(").,"))
    st = store_of(url)
    if not st:
        await u.message.reply_text("المتجر ده مش مدعوم دلوقتي. المدعوم: نون وأمازون السعودية وجرير."); return
    await _add_track(u, ctx, st[0], url)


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
    await u.message.reply_text("\n".join(
        f"#{r['id']} {STORE_NAMES.get(r['store'], r['store'])} {r['title'][:50]} — "
        f"{r['price']:,.0f} ريالًا" + (f" · الهدف {r['target']:,.0f}" if r["target"] else " · بلا هدف")
        if r["price"] else f"#{r['id']} {r['title'][:50]} — بلا سعر" for r in rows)
        + "\n/deals عروض الأقسام · /target ضبط هدف")


async def cb(u: Update, ctx):
    q = u.callback_query; await q.answer()
    if q.data == "pay_stars": await pay_cb(u, ctx); return
    kind, tid = q.data.split(":", 1)
    if kind == "cat" and tid in CATEGORIES:
        await q.message.reply_text(f"🔥 بجيب عروض {CATEGORIES[tid][0]} من نون وأمازون...")
        await show_category(ctx.bot, q.message.chat_id, q.from_user.id, tid); return
    if kind == "target":
        ctx.user_data["await_target"] = int(tid)
        await q.message.reply_text("🎯 ابعت السعر المستهدف رقمًا بس، مثال: 999"); return
    c = db()
    if kind == "pick":
        r = c.execute("SELECT * FROM search_results WHERE id=? AND user_id=?", (tid, q.from_user.id)).fetchone()
        c.close()
        if not r: return
        known = {"title": r["title"], "price": r["price"], "old_price": r["old_price"],
                 "available": r["available"], "seller": r["seller"], "image": r["image"], "low_stock": 0}
        await _add_track(u, ctx, r["store"], r["url"], known=known); return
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
    # العام للمجاني فقط وPro لجدوله الأسرع، فلا يتكرر الفحص وتاريخ السعر
    q = ("SELECT t.* FROM tracks t JOIN users u ON u.id=t.user_id WHERE t.active=1 AND u.pro=1" if pro_only
         else "SELECT t.* FROM tracks t JOIN users u ON u.id=t.user_id WHERE t.active=1 AND u.pro=0")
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
        # فحص بلا سعر/صورة/بائع يحتفظ بآخر قيم سليمة، فلا يضيع خط أساس النزول
        c.execute("""UPDATE tracks SET price=COALESCE(?,price), old_price=COALESCE(?,old_price),
          available=COALESCE(?,available), title=?, image=COALESCE(?,image),
          seller=COALESCE(?,seller), low_stock=?, checked_at=? WHERE id=?""",
                  (new, p.get("old_price"), p.get("available"), p["title"], p.get("image"),
                   p.get("seller"), t["low_stock"], datetime.now(timezone.utc).isoformat(), t["id"]))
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
            t.update({k: v for k, v in p.items() if v is not None})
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


async def backup_db(ctx):
    """نسخة قاعدة يومية للمالك على تيليجرام، حماية إضافية فوق الـVolume."""
    if not ADMIN_ID or not os.path.exists(DB_PATH):
        return
    try:
        with open(DB_PATH, "rb") as f:
            await ctx.bot.send_document(ADMIN_ID, f, filename="price_bot_sa_backup.db",
                                        caption="نسخة احتياطية يومية — Alrmady Track")
    except Exception:
        pass


async def post_init(app):
    if not db_is_persistent():
        print("تحذير: قاعدة البيانات ليست على Volume ثابت، قد تضيع مع إعادة النشر. "
              "اربط Volume على /data في Railway أو اضبط DB_PATH.", flush=True)
        if ADMIN_ID:
            try:
                await app.bot.send_message(ADMIN_ID, "⚠️ Alrmady Track: القاعدة ليست على Volume ثابت "
                                           "وقد تضيع مع إعادة النشر. اربط Volume على /data في Railway.")
            except Exception:
                pass


def main():
    if not TOKEN: raise SystemExit("BOT_TOKEN غير مضبوط في البيئة")
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("deals", deals_cmd))
    app.add_handler(CommandHandler("dealscan", dealscan_cmd))
    app.add_handler(CommandHandler("noon", noon_cmd))
    app.add_handler(CommandHandler("nooncoupon", nooncoupon_cmd))
    app.add_handler(CommandHandler("noonbank", noonbank_cmd))
    app.add_handler(CommandHandler("noonfeed", noonfeed_cmd))
    app.add_handler(CommandHandler("adddeal", adddeal_cmd))
    app.add_handler(CommandHandler("target", target_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("pro", pro))
    app.add_handler(CommandHandler("list", list_cmd))
    app.add_handler(CommandHandler("history", history_cmd))
    app.add_handler(CommandHandler("settings", settings_cmd))
    app.add_handler(CommandHandler("offers", offers_cmd))
    app.add_handler(CallbackQueryHandler(cb))
    app.add_handler(PreCheckoutQueryHandler(pre_checkout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, paid))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_link))
    if app.job_queue:
        app.job_queue.run_repeating(lambda ctx: check_all(ctx.application),
                                    interval=CHECK_MINUTES * 60, first=60)
        app.job_queue.run_repeating(lambda ctx: check_all(ctx.application, pro_only=True),
                                    interval=PRO_CHECK_MINUTES * 60, first=120)
        app.job_queue.run_repeating(backup_db, interval=24 * 3600, first=3600)
        app.job_queue.run_repeating(lambda ctx: scan_deals(ctx.bot),
                                    interval=DEALS_SCAN_HOURS * 3600, first=300)
    app.run_polling()


if __name__ == "__main__":
    main()
