"""Tabu's Collection: a single-file Streamlit e-commerce store."""
import base64
import csv
import hashlib
import hmac
import io
import os
import re
import secrets
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote

import streamlit as st
from PIL import Image, ImageOps
from streamlit import config as st_config

# ---------------------------------------------------------------------------
# CENTRAL CONFIGURATION (most values can also be changed in the Admin Panel)
# ---------------------------------------------------------------------------
BRAND = "Tabu's Collection"
WHATSAPP_NUMBER = "03194600082"
DB_PATH = Path(__file__).parent / "tabu_store.db"
PKT = timezone(timedelta(hours=5))

MEN_CATEGORIES = [
    "Shirts", "T-Shirts", "Jeans", "Trousers", "Hoodies", "Jackets", "Sweatshirts",
    "Formal Wear", "Casual Wear", "Traditional Wear", "Men's Chadars / Shawls",
    "Men's Unstitched Cloth", "Accessories",
]
WOMEN_CATEGORIES = [
    "Dresses", "Tops", "Shirts", "Jeans", "Trousers", "Kurtis", "Abayas",
    "Two-Piece Suits", "Three-Piece Suits", "Co-Ord Sets", "Eastern Wear",
    "Western Wear", "Women's Chadars / Shawls", "Women's Unstitched Cloth",
    "Accessories",
]
CATEGORIES = {"Men": MEN_CATEGORIES, "Women": WOMEN_CATEGORIES}
CHADAR_CATEGORIES = ["Men's Chadars / Shawls", "Women's Chadars / Shawls"]
UNSTITCHED_CATEGORIES = ["Men's Unstitched Cloth", "Women's Unstitched Cloth"]
COLLECTIONS = ["Summer", "Winter", "Eid", "Casual", "Formal"]
ORDER_STATUSES = ["Pending", "Confirmed", "Shipped", "Delivered", "Cancelled"]
PAYMENT_STATUSES = ["Pending Verification", "COD Confirmed", "Paid", "Failed", "Refunded"]
PAYMENT_METHODS = [
    "Cash on Delivery (COD)", "Bank Transfer", "JazzCash", "Easypaisa", "Debit/Credit Card",
]

DEFAULT_SETTINGS = {
    "whatsapp": WHATSAPP_NUMBER,
    "store_name": BRAND,
    "hero_kicker": "Winter Edit",
    "hero_title": "Discover Your Style. Define Your Identity.",
    "hero_text": "Clothing, chadars, shawls and fine cloth for men and women.",
    "promo_title": "Special Offers",
    "promo_text": "Season discounts on selected styles.",
    "color_primary": "#111111",
    "color_accent": "#C8B69A",
    "color_background": "#F8F6F2",
    "announcement": "Free delivery on orders over Rs {threshold}  •  Winter edit is here  •  Use code TABU10 for 10% off",
    "delivery_fee": "250",
    "free_threshold": "5000",
    "bank_details": "",
    "jazzcash_details": "",
    "easypaisa_details": "",
    "card_link": "",
    "facebook": "",
    "instagram": "",
    "tiktok": "",
    "about": (
        "Tabu's Collection is an online clothing house for men and women: ready-to-wear, "
        "chadars and shawls, and stitched and unstitched cloth, delivered across Pakistan."
    ),
    "support": (
        "Message us on WhatsApp or use the Contact page for help with sizing, orders, "
        "payments, exchanges and delivery."
    ),
    "shipping": (
        "We deliver across Pakistan. Orders are usually dispatched in 1-3 working days and "
        "arrive in 3-7 working days, depending on the city. The delivery fee is shown at "
        "checkout, and delivery is free above the advertised threshold."
    ),
    "returns": (
        "Request an exchange or return within 7 days of delivery. Items must be unused, "
        "unwashed and have their original tags. Cut or stitched fabric cannot be returned "
        "unless it is faulty. Approved refunds are sent to your chosen account."
    ),
    "privacy": (
        "We collect your name, contact details and delivery address only to process orders "
        "and give support. Passwords are stored as salted hashes. We never ask for or store "
        "card numbers on this website. Contact us to have your data removed."
    ),
    "terms": (
        "Prices are in Pakistani Rupees and may change without notice. An order is accepted "
        "once we confirm it. Online and transfer payments count as paid only after we verify "
        "them. Colours may look slightly different on different screens."
    ),
}

st_config.set_option("theme.base", "light")
st_config.set_option("theme.primaryColor", "#111111")
st.set_page_config(page_title=BRAND, page_icon="🧵", layout="wide", initial_sidebar_state="collapsed")


# ---------------------------------------------------------------------------
# DATABASE
# ---------------------------------------------------------------------------
@contextmanager
def db():
    con = sqlite3.connect(DB_PATH, timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def query(sql, args=()):
    with db() as con:
        return con.execute(sql, args).fetchall()


def one(sql, args=()):
    with db() as con:
        return con.execute(sql, args).fetchone()


def run(sql, args=()):
    with db() as con:
        return con.execute(sql, args).lastrowid


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
    pw_hash TEXT NOT NULL, phone TEXT DEFAULT '', created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS addresses(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label TEXT, full_name TEXT, phone TEXT, city TEXT, address TEXT, postal TEXT);
CREATE TABLE IF NOT EXISTS reset_codes(
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL, expires REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS products(
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, gender TEXT NOT NULL,
    category TEXT NOT NULL, collection TEXT NOT NULL, description TEXT DEFAULT '',
    fabric TEXT DEFAULT '', specs TEXT DEFAULT '', price INTEGER NOT NULL,
    discount INTEGER NOT NULL DEFAULT 0, sizes TEXT NOT NULL, colors TEXT NOT NULL,
    stock INTEGER NOT NULL DEFAULT 0, featured INTEGER NOT NULL DEFAULT 0,
    bestseller INTEGER NOT NULL DEFAULT 0, is_new INTEGER NOT NULL DEFAULT 1,
    views INTEGER NOT NULL DEFAULT 0, sold INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS product_images(
    id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    data BLOB NOT NULL, thumb BLOB NOT NULL, sort INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS site_images(key TEXT PRIMARY KEY, data BLOB NOT NULL, mime TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT NOT NULL UNIQUE, user_id INTEGER,
    created TEXT NOT NULL, name TEXT, phone TEXT, email TEXT, city TEXT, address TEXT,
    postal TEXT, notes TEXT, method TEXT, txn_ref TEXT, payment_status TEXT, status TEXT,
    subtotal INTEGER, discount INTEGER, delivery INTEGER, total INTEGER, coupon TEXT);
CREATE TABLE IF NOT EXISTS order_items(
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id INTEGER, title TEXT, size TEXT, color TEXT, price INTEGER, qty INTEGER);
CREATE TABLE IF NOT EXISTS reviews(
    id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL, name TEXT, rating INTEGER NOT NULL, comment TEXT, created TEXT,
    UNIQUE(product_id, user_id));
CREATE TABLE IF NOT EXISTS wishlist(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    PRIMARY KEY(user_id, product_id));
CREATE TABLE IF NOT EXISTS coupons(
    code TEXT PRIMARY KEY, percent INTEGER NOT NULL, min_subtotal INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS subscribers(email TEXT PRIMARY KEY, created TEXT);
CREATE TABLE IF NOT EXISTS messages(
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, contact TEXT, message TEXT, created TEXT);
"""

# title, gender, category, collection, price, discount, sizes, colours, fabric, stock, featured, bestseller, new
SML = "S,M,L,XL"
SAMPLES = [
    ("Oxford Cotton Shirt", "Men", "Shirts", "Formal", 3490, 0, SML, "White,Sky Blue,Black", "100% cotton oxford", 30, 1, 1, 1),
    ("Essential Crew T-Shirt", "Men", "T-Shirts", "Summer", 1490, 10, SML, "Black,White,Beige", "Combed cotton jersey", 60, 0, 1, 0),
    ("Straight Fit Denim", "Men", "Jeans", "Casual", 3990, 15, "30,32,34,36", "Indigo,Black", "Stretch denim", 35, 0, 0, 1),
    ("Heavyweight Hoodie", "Men", "Hoodies", "Winter", 4290, 20, SML, "Charcoal,Beige", "Brushed fleece", 25, 1, 0, 1),
    ("Classic Kameez Shalwar", "Men", "Traditional Wear", "Eid", 5490, 0, SML, "White,Black,Olive", "Wash and wear blend", 20, 1, 1, 1),
    ("Heritage Wool Chadar", "Men", "Men's Chadars / Shawls", "Winter", 4500, 10, "Standard", "Camel,Charcoal,Brown", "Wool blend", 40, 1, 1, 1),
    ("Premium Unstitched Suiting", "Men", "Men's Unstitched Cloth", "Eid", 3800, 0, "4 Metres,4.5 Metres", "White,Navy,Grey", "Poly-viscose suiting", 50, 0, 1, 1),
    ("Summer Lawn Kurti", "Women", "Kurtis", "Summer", 2690, 25, SML, "Ivory,Sage,Rose", "Printed lawn", 40, 0, 1, 0),
    ("Flowing Nida Abaya", "Women", "Abayas", "Formal", 5990, 0, "52,54,56,58", "Black,Mocha", "Premium nida", 22, 1, 0, 1),
    ("Linen Co-Ord Set", "Women", "Co-Ord Sets", "Casual", 4990, 10, SML, "Beige,Black", "Linen blend", 18, 1, 0, 1),
    ("Festive Three-Piece Suit", "Women", "Three-Piece Suits", "Eid", 8990, 15, SML, "Maroon,Emerald,Gold", "Embroidered chiffon and raw silk", 15, 1, 1, 1),
    ("Pleated Midi Dress", "Women", "Dresses", "Formal", 4790, 0, SML, "Black,Cream", "Crepe", 16, 0, 0, 1),
    ("Soft Pashmina-Style Shawl", "Women", "Women's Chadars / Shawls", "Winter", 3900, 20, "Standard", "Beige,Maroon,Black", "Viscose pashmina-style weave", 45, 1, 1, 1),
    ("Embroidered Winter Chadar", "Women", "Women's Chadars / Shawls", "Winter", 5200, 0, "Standard", "Black,Teal", "Wool blend with embroidery", 20, 0, 0, 1),
    ("Printed Lawn 3-Piece Fabric", "Women", "Women's Unstitched Cloth", "Summer", 4200, 30, "3-Piece (7 Metres)", "Floral Ivory,Floral Blue", "Lawn shirt and trouser, chiffon dupatta", 55, 0, 1, 1),
    ("Khaddar Unstitched 2-Piece", "Women", "Women's Unstitched Cloth", "Winter", 3300, 10, "2-Piece (5 Metres)", "Rust,Olive", "Yarn-dyed khaddar", 35, 0, 0, 1),
]


def now():
    return datetime.now(PKT).strftime("%Y-%m-%d %H:%M")


def init_db():
    with db() as con:
        con.executescript(SCHEMA)
        # upgrade databases and backups made by the first version of the app
        if "sort" not in {c["name"] for c in con.execute("PRAGMA table_info(product_images)")}:
            con.execute("ALTER TABLE product_images ADD COLUMN sort INTEGER NOT NULL DEFAULT 0")
        fresh = con.execute("SELECT 1 FROM settings WHERE key='seeded'").fetchone() is None
        for key, value in DEFAULT_SETTINGS.items():
            con.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", (key, value))
        if fresh:
            for p in SAMPLES:
                title, gender, cat, coll, price, disc, sizes, colors, fabric, stock, feat, best, new = p
                con.execute(
                    "INSERT INTO products(title,gender,category,collection,description,fabric,specs,price,discount,"
                    "sizes,colors,stock,featured,bestseller,is_new,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (title, gender, cat, coll,
                     f"{title} from our {coll} collection, designed for comfort and a refined everyday look.",
                     fabric, "Care: gentle wash, dry in shade\nOrigin: Pakistan", price, disc, sizes, colors,
                     stock, feat, best, new, now()),
                )
            con.execute("INSERT OR IGNORE INTO coupons VALUES('TABU10',10,0,1)")
            con.execute("INSERT INTO settings VALUES('seeded','1')")


def setting(key):
    row = one("SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else DEFAULT_SETTINGS.get(key, "")


def set_setting(key, value):
    run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def get_secret(name, default=""):
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets file configured
        pass
    return os.environ.get(name, default)


# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------
def rs(amount):
    return f"Rs {int(amount):,}"


def final_price(p):
    return round(p["price"] * (100 - p["discount"]) / 100)


def options(text):
    return [x.strip() for x in str(text).split(",") if x.strip()]


def wa_digits(number):
    digits = re.sub(r"\D", "", number or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0"):
        digits = "92" + digits[1:]
    elif len(digits) == 10 and digits.startswith("3"):
        digits = "92" + digits
    return digits


def wa_link(message=""):
    link = f"https://wa.me/{wa_digits(setting('whatsapp'))}"
    return link + (f"?text={quote(message)}" if message else "")


def valid_email(email):
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", email or ""))


def valid_mobile(number):
    return bool(re.fullmatch(r"923\d{9}", wa_digits(number)))


def safe_url(url):
    return url if re.match(r"https?://", url or "", re.I) else ""


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 310_000)
    return f"{salt}${digest.hex()}"


def check_password(password, stored):
    salt = stored.split("$", 1)[0]
    return hmac.compare_digest(hash_password(password, salt), stored)


@st.cache_resource
def throttle_store():
    return {}


def throttled(key, limit=5, window=300):
    """True when there have been too many recent failures for this key."""
    hits = [t for t in throttle_store().get(key, []) if time.time() - t < window]
    throttle_store()[key] = hits
    return len(hits) >= limit


def record_failure(key):
    throttle_store().setdefault(key, []).append(time.time())


def flash(message, icon="✅"):
    st.session_state.flash = (message, icon)


def go(page, **params):
    st.session_state.page = page
    st.session_state.params = params
    st.session_state.nav_count += 1
    st.session_state.pop("review_order", None)
    if page == "product":
        run("UPDATE products SET views=views+1 WHERE id=?", (params["pid"],))
        st.query_params["product"] = str(params["pid"])
    else:
        st.query_params.clear()


def init_state():
    defaults = {"page": "home", "params": {}, "cart": [], "wishlist": set(), "user_id": None,
                "is_admin": False, "coupon": "", "nav_count": 0, "line_seq": 0}
    first_visit = "page" not in st.session_state
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)
    if first_visit:
        shared = st.query_params.get("product", "")
        if shared.isdecimal() and len(shared) < 10 and one("SELECT 1 FROM products WHERE id=?", (int(shared),)):
            go("product", pid=int(shared))


def current_user():
    if st.session_state.user_id is None:
        return None
    user = one("SELECT * FROM users WHERE id=?", (st.session_state.user_id,))
    if user is None:
        st.session_state.user_id = None
    return user


# ---------------------------------------------------------------------------
# IMAGES
# ---------------------------------------------------------------------------
TONES = [("#EDE6DA", "#C8B69A"), ("#E6E3DE", "#B9B2A7"), ("#EFE3DC", "#C9A897"), ("#E3E7E0", "#A9B29E")]
SHAPES = {
    "top": "M160 130 L215 105 Q240 135 265 105 L320 130 L370 210 L325 235 L305 205 L305 390 L175 390 L175 205 L155 235 L110 210 Z",
    "dress": "M195 110 Q240 140 285 110 L300 200 L280 235 L355 440 L125 440 L200 235 L180 200 Z",
    "pants": "M175 120 L305 120 L330 440 L265 440 L240 220 L215 440 L150 440 Z",
    "shawl": "M130 120 Q240 180 350 120 L385 410 L330 385 L300 440 L240 200 L180 440 L150 385 L95 410 Z",
    "fabric": "M120 160 L360 160 L360 220 L120 220 Z M130 232 L350 232 L350 292 L130 292 Z M140 304 L340 304 L340 364 L140 364 Z",
}


@st.cache_data
def placeholder_image(category, pid, variant=0):
    """Original SVG artwork, so sample products never show broken links."""
    light, dark = TONES[(pid + variant) % len(TONES)]
    if "Chadar" in category:
        shape = "shawl"
    elif "Unstitched" in category:
        shape = "fabric"
    elif category in ("Jeans", "Trousers"):
        shape = "pants"
    elif category in ("Dresses", "Abayas", "Kurtis", "Three-Piece Suits", "Two-Piece Suits", "Eastern Wear"):
        shape = "dress"
    else:
        shape = "top"
    stripes = "".join(
        f'<path d="M{x} 0 L{x - 160} 600" stroke="#fff" stroke-width="{2 + variant * 3}" opacity=".35"/>'
        for x in range(60, 700, 46 - variant * 9))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 600">'
           f'<rect width="480" height="600" fill="{light}"/>{stripes}'
           f'<path d="{SHAPES[shape]}" fill="{dark}" stroke="#111" stroke-width="2" stroke-linejoin="round"/>'
           f'<text x="240" y="535" text-anchor="middle" font-family="Georgia,serif" font-size="20" '
           f'letter-spacing="6" fill="#333">TABU\'S</text></svg>')
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def to_uri(blob):
    return "data:image/jpeg;base64," + base64.b64encode(blob).decode()


def card_image(p):
    row = one("SELECT thumb FROM product_images WHERE product_id=? ORDER BY sort, id LIMIT 1", (p["id"],))
    return to_uri(row["thumb"]) if row else placeholder_image(p["category"], p["id"])


def gallery(p):
    rows = query("SELECT data FROM product_images WHERE product_id=? ORDER BY sort, id", (p["id"],))
    return [to_uri(r["data"]) for r in rows] or [placeholder_image(p["category"], p["id"], v) for v in range(3)]


def process_upload(file):
    """Validate, rotate, shrink and re-encode an uploaded photo."""
    img = ImageOps.exif_transpose(Image.open(file))
    img = img.convert("RGBA")
    flat = Image.new("RGB", img.size, "white")
    flat.paste(img, mask=img.getchannel("A"))
    results = []
    for max_side, quality in ((1400, 85), (600, 80)):
        copy = flat.copy()
        copy.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        copy.save(buf, "JPEG", quality=quality, optimize=True)
        results.append(buf.getvalue())
    return results


def store_name():
    return setting("store_name") or BRAND


def site_image(key):
    row = one("SELECT data, mime FROM site_images WHERE key=?", (key,))
    return f"data:{row['mime']};base64,{base64.b64encode(row['data']).decode()}" if row else ""


def save_site_image(key, file):
    """Logos keep transparency (PNG); banners are stored as compact JPEG."""
    img = ImageOps.exif_transpose(Image.open(file))
    buf = io.BytesIO()
    if key == "logo":
        img = img.convert("RGBA")
        img.thumbnail((600, 200))
        img.save(buf, "PNG", optimize=True)
        mime = "image/png"
    else:
        img = img.convert("RGB")
        img.thumbnail((1800, 1200))
        img.save(buf, "JPEG", quality=82, optimize=True)
        mime = "image/jpeg"
    run("INSERT OR REPLACE INTO site_images VALUES(?,?,?)", (key, buf.getvalue(), mime))


def theme_css():
    colors = {}
    for name in ("primary", "accent", "background"):
        value = setting(f"color_{name}")
        ok = re.fullmatch(r"#[0-9a-fA-F]{6}", value)
        colors[name] = value if ok else DEFAULT_SETTINGS[f"color_{name}"]
    css = CSS
    for default, name in (("#111111", "primary"), ("#C8B69A", "accent"), ("#F8F6F2", "background")):
        css = css.replace(default, colors[name])
    css = re.sub(r"#111(?![0-9a-fA-F])", colors["primary"], css)
    return css


# ---------------------------------------------------------------------------
# CART, WISHLIST AND ORDERS
# ---------------------------------------------------------------------------
def product(pid):
    return one("SELECT * FROM products WHERE id=?", (pid,))


def cart_count():
    return sum(line["qty"] for line in st.session_state.cart)


def in_cart(pid, skip_uid=None):
    return sum(l["qty"] for l in st.session_state.cart if l["pid"] == pid and l["uid"] != skip_uid)


def add_to_cart(pid, size, color, qty):
    p = product(pid)
    if not size or not color:
        flash("Please select a size and a colour first.", "⚠️")
        return False
    if not p or in_cart(pid) + qty > p["stock"]:
        flash("Sorry, that quantity is not available in stock.", "⚠️")
        return False
    for line in st.session_state.cart:
        if (line["pid"], line["size"], line["color"]) == (pid, size, color):
            line["qty"] += qty
            break
    else:
        st.session_state.line_seq += 1
        st.session_state.cart.append(
            {"uid": st.session_state.line_seq, "pid": pid, "size": size, "color": color, "qty": qty})
    flash(f"Added to cart: {p['title']}", "🛍️")
    return True


def clean_cart():
    """Drop deleted or sold-out items and trim quantities to the stock left."""
    used, kept = {}, []
    for line in st.session_state.cart:
        p = product(line["pid"])
        if not p:
            continue
        available = p["stock"] - used.get(line["pid"], 0)
        if available <= 0:
            st.warning(f"{p['title']} is now out of stock and was removed from your cart.")
            continue
        if line["qty"] > available:
            line["qty"] = available
            st.warning(f"Only {available} of {p['title']} left, so the quantity was reduced.")
        used[line["pid"]] = used.get(line["pid"], 0) + line["qty"]
        kept.append(line)
    st.session_state.cart = kept


def valid_coupon(code, subtotal):
    row = one("SELECT * FROM coupons WHERE code=? AND active=1", ((code or "").strip().upper(),))
    return row if row and subtotal >= row["min_subtotal"] else None


def totals():
    subtotal = sum(final_price(product(l["pid"])) * l["qty"] for l in st.session_state.cart)
    coupon = valid_coupon(st.session_state.coupon, subtotal)
    discount = round(subtotal * coupon["percent"] / 100) if coupon else 0
    after = subtotal - discount
    free = after >= int(setting("free_threshold"))
    delivery = 0 if free or not subtotal else int(setting("delivery_fee"))
    return {"subtotal": subtotal, "discount": discount, "delivery": delivery,
            "total": after + delivery, "coupon": coupon["code"] if coupon else ""}


def place_order(info):
    """Create an order atomically. Prices and stock are re-read from the database."""
    t = totals()
    number = f"TC-{datetime.now(PKT):%y%m%d}-{secrets.token_hex(3).upper()}"
    cod = info["method"] == PAYMENT_METHODS[0]
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        lines = []
        for line in st.session_state.cart:
            p = con.execute("SELECT * FROM products WHERE id=?", (line["pid"],)).fetchone()
            changed = p and con.execute(
                "UPDATE products SET stock=stock-?, sold=sold+? WHERE id=? AND stock>=?",
                (line["qty"], line["qty"], line["pid"], line["qty"])).rowcount
            if not changed:
                raise ValueError("An item in your cart just sold out. Please review your cart.")
            lines.append((p, line))
        order_id = con.execute(
            "INSERT INTO orders(number,user_id,created,name,phone,email,city,address,postal,notes,method,txn_ref,"
            "payment_status,status,subtotal,discount,delivery,total,coupon) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (number, st.session_state.user_id, now(), info["name"], info["phone"], info["email"], info["city"],
             info["address"], info["postal"], info["notes"], info["method"], info["txn_ref"],
             "COD Confirmed" if cod else "Pending Verification", "Pending",
             t["subtotal"], t["discount"], t["delivery"], t["total"], t["coupon"])).lastrowid
        for p, line in lines:
            con.execute(
                "INSERT INTO order_items(order_id,product_id,title,size,color,price,qty) VALUES(?,?,?,?,?,?,?)",
                (order_id, p["id"], p["title"], line["size"], line["color"], final_price(p), line["qty"]))
    return number


def change_order_status(order_id, status, payment_status):
    """Update an order, returning stock on cancellation and taking it again on reopening."""
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        old = con.execute("SELECT status FROM orders WHERE id=?", (order_id,)).fetchone()["status"]
        direction = 1 if status == "Cancelled" != old else -1 if old == "Cancelled" != status else 0
        if direction:
            for item in con.execute("SELECT * FROM order_items WHERE order_id=?", (order_id,)).fetchall():
                exists = con.execute("SELECT stock FROM products WHERE id=?", (item["product_id"],)).fetchone()
                if not exists:
                    continue
                if direction < 0 and exists["stock"] < item["qty"]:
                    raise ValueError(f"Not enough stock to reopen: {item['title']}")
                con.execute("UPDATE products SET stock=stock+?, sold=MAX(0,sold-?) WHERE id=?",
                            (direction * item["qty"], direction * item["qty"], item["product_id"]))
        con.execute("UPDATE orders SET status=?, payment_status=? WHERE id=?", (status, payment_status, order_id))


def wished():
    if st.session_state.user_id:
        rows = query("SELECT product_id FROM wishlist WHERE user_id=?", (st.session_state.user_id,))
        return {r["product_id"] for r in rows}
    return st.session_state.wishlist


def toggle_wish(pid):
    uid, adding = st.session_state.user_id, pid not in wished()
    if uid and adding:
        run("INSERT OR IGNORE INTO wishlist VALUES(?,?)", (uid, pid))
    elif uid:
        run("DELETE FROM wishlist WHERE user_id=? AND product_id=?", (uid, pid))
    elif adding:
        st.session_state.wishlist.add(pid)
    else:
        st.session_state.wishlist.discard(pid)
    flash("Saved to wishlist" if adding else "Removed from wishlist", "♥" if adding else "✅")


# ---------------------------------------------------------------------------
# STYLES
# ---------------------------------------------------------------------------
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@500;600;700&family=Jost:wght@300;400;500&display=swap');
.stApp{background:#F8F6F2;color:#333;font-family:'Jost',sans-serif}
.stApp p,.stApp label,.stApp input,.stApp textarea,.stApp li{font-family:'Jost',sans-serif}
h1,h2,h3,h4{font-family:'Cormorant Garamond',serif!important;color:#111!important}
header[data-testid="stHeader"]{background:transparent}
.block-container{padding-top:3.75rem!important;max-width:1280px;padding-bottom:2rem}
.announce{background:#111;color:#fff;text-align:center;padding:9px 12px;font-size:.82rem;letter-spacing:.06em}
.brand{font-family:'Cormorant Garamond',serif;font-size:2rem;font-weight:700;color:#111;letter-spacing:.04em;line-height:1.2}
.st-key-menu{border-top:1px solid #e4ddd0;border-bottom:1px solid #e4ddd0;padding:4px 0;justify-content:center}
.st-key-menu{gap:.15rem!important}
.st-key-menu .stButton>button{border:0!important;background:transparent!important;padding:2px 6px!important;min-height:2rem}
.st-key-menu button p{text-transform:uppercase;font-size:.74rem;letter-spacing:.06em;color:#111}
.st-key-menu button:hover p{color:#8b7550;text-decoration:underline;text-underline-offset:5px}
.stButton>button,.stFormSubmitButton>button,.stDownloadButton>button,.stLinkButton>a{border-radius:0!important;border:1px solid #111!important;transition:.2s}
button[kind="tertiary"]{border:0!important}
button[kind="secondary"],button[kind="secondaryFormSubmit"],.stApp input,.stApp textarea,[data-testid="stTextInput"] div[data-baseweb]{background-color:#fff!important;color:#111!important}
button[kind="secondary"] p{color:#111!important}
.stApp input::placeholder{color:#777!important}
button[kind="primary"],button[kind="primaryFormSubmit"],a[kind="primary"]{background:#111!important;color:#fff!important}
button[kind="primary"] p,button[kind="primaryFormSubmit"] p,a[kind="primary"] p{color:#fff!important}
button[kind="primary"]:hover,button[kind="primaryFormSubmit"]:hover{background:#3a332a!important}
.hero{padding:clamp(48px,9vw,120px) clamp(20px,6vw,80px);margin:14px 0 6px;
 background:radial-gradient(circle at 82% 30%,#e8dcc6 0 14%,transparent 14.3%),
 repeating-linear-gradient(115deg,transparent 0 38px,rgba(255,255,255,.13) 38px 40px),
 linear-gradient(115deg,#111 0 42%,#4a4035 68%,#C8B69A 100%)}
.hero small{color:#C8B69A;letter-spacing:.35em;text-transform:uppercase}
.hero h1{color:#fff!important;font-size:clamp(2.3rem,5.5vw,4.6rem);line-height:1.05;max-width:720px;margin:.3em 0}
.hero p{color:#eee;max-width:480px}
.section{text-align:center;margin:44px 0 18px}
.section h2{font-size:2.1rem;margin:0;padding:0}
.section span{display:inline-block;width:54px;height:2px;background:#C8B69A}
.card{background:#fff;overflow:hidden;transition:transform .25s,box-shadow .25s;position:relative}
.card:hover{transform:translateY(-5px);box-shadow:0 14px 30px rgba(0,0,0,.11)}
.card .pic{aspect-ratio:4/5;overflow:hidden;background:#eee}
.card img{width:100%;height:100%;object-fit:cover;transition:transform .5s}
.card:hover img{transform:scale(1.05)}
.card .info{padding:10px 12px 12px;min-height:118px}
.card .cat{font-size:.68rem;text-transform:uppercase;letter-spacing:.1em;color:#8b7550}
.card .name{font-family:'Cormorant Garamond',serif;font-size:1.18rem;font-weight:600;color:#111;line-height:1.2}
.price{font-weight:500;color:#111;margin-right:8px}
.old{text-decoration:line-through;color:#999;font-size:.88rem}
.badge{position:absolute;top:10px;left:10px;z-index:2;background:#111;color:#fff;font-size:.72rem;padding:3px 9px}
.stars{color:#b08d45;letter-spacing:2px}
.promo{background:#C8B69A;color:#111;text-align:center;padding:34px 16px;margin-top:36px}
.promo b{font-family:'Cormorant Garamond',serif;font-size:2rem;display:block}
.box{background:#fff;border:1px solid #e9e3d8;padding:18px 20px;margin-bottom:12px;overflow-wrap:anywhere}
.box.text{white-space:pre-line}
.mainimg{width:100%;aspect-ratio:4/5;object-fit:cover;background:#fff}
.foot{background:#111;color:#cfcfcf;padding:30px 28px;margin-top:8px;font-size:.88rem;line-height:1.9}
.foot b{color:#C8B69A;letter-spacing:.08em;text-transform:uppercase;font-size:.78rem}
.foot a{color:#fff!important;text-decoration:none;margin-right:16px}
.wa{position:fixed;right:18px;bottom:72px;z-index:999;background:#1f8f4e;color:#fff!important;padding:11px 18px;
 border-radius:30px;text-decoration:none!important;font-size:.88rem;box-shadow:0 5px 16px rgba(0,0,0,.25)}
@media(max-width:640px){
 .brand{font-size:1.6rem;text-align:center}
 [class*="st-key-grid"] [data-testid="stHorizontalBlock"]{flex-wrap:wrap;gap:.6rem}
 [class*="st-key-grid"] [data-testid="stColumn"]{min-width:calc(50% - .35rem)!important;flex:1 1 calc(50% - .35rem)!important;width:calc(50% - .35rem)!important}
 .card .info{min-height:132px;padding:8px}
}
</style>
"""


# ---------------------------------------------------------------------------
# SHARED COMPONENTS
# ---------------------------------------------------------------------------
def heading(title):
    st.html(f'<div class="section"><h2>{escape(title)}</h2><span></span></div>')


def price_html(p):
    html = f'<span class="price">{rs(final_price(p))}</span>'
    if p["discount"]:
        html += f'<span class="old">{rs(p["price"])}</span>'
    return html


def stars(rating):
    full = int(round(rating or 0))
    return f'<span class="stars">{"★" * full}{"☆" * (5 - full)}</span>'


def product_grid(items, key, columns=4):
    if not items:
        st.info("No products found here yet.")
        return
    with st.container(key=f"grid_{key}"):
        for start in range(0, len(items), columns):
            for col, p in zip(st.columns(columns), items[start:start + columns]):
                badge = "SOLD OUT" if p["stock"] <= 0 else f"-{p['discount']}%" if p["discount"] else ""
                with col:
                    st.html(
                        '<div class="card">'
                        + (f'<div class="badge">{badge}</div>' if badge else "")
                        + f'<div class="pic"><img src="{card_image(p)}" alt="{escape(p["title"])}"></div>'
                        f'<div class="info"><div class="cat">{escape(p["gender"])} · {escape(p["category"])}</div>'
                        f'<div class="name">{escape(p["title"])}</div>{price_html(p)}</div></div>')
                    a, b = st.columns([3, 1])
                    a.button("View", key=f"v_{key}_{p['id']}", on_click=go, args=("product",),
                             kwargs={"pid": p["id"]}, width="stretch")
                    b.button("♥" if p["id"] in wished() else "♡", key=f"w_{key}_{p['id']}",
                             on_click=toggle_wish, args=(p["id"],), width="stretch", help="Wishlist")


def do_search():
    term = st.session_state.get("top_search", "").strip()
    if term:
        go("search", q=term)
        st.session_state.top_search = ""


def header():
    st.html(theme_css())
    text = setting("announcement").replace("{threshold}", f"{int(setting('free_threshold')):,}")
    if text.strip():
        st.html(f'<div class="announce">{escape(text)}</div>')
    brand, search, actions = st.columns([3, 3, 3.6], vertical_alignment="center")
    logo = site_image("logo")
    brand.html(f'<div class="brand"><img src="{logo}" alt="{escape(store_name())}" style="max-height:64px;max-width:100%"></div>'
               if logo else f'<div class="brand">{escape(store_name())}</div>')
    search.text_input("Search", key="top_search", placeholder="Search products…",
                      label_visibility="collapsed", on_change=do_search)
    with actions.container(horizontal=True, horizontal_alignment="right", key="actions"):
        st.button("Account" if current_user() else "Sign in", on_click=go, args=("account",), width="stretch")
        st.button(f"♡ {len(wished())}", on_click=go, args=("wishlist",), width="stretch", help="Wishlist")
        st.button(f"Cart ({cart_count()})", on_click=go, args=("cart",), width="stretch", type="primary")
    links = [("Home", "home"), ("Men", "men"), ("Women", "women"), ("Chadars & Shawls", "chadars"),
             ("Unstitched Cloth", "unstitched"), ("New Arrivals", "new"), ("Best Sellers", "best"),
             ("Sale", "sale"), ("About Us", "about"), ("Contact Us", "contact"), ("Admin", "admin")]
    with st.container(key="menu", horizontal=True, horizontal_alignment="center"):
        for label, page in links:
            st.button(label, key=f"nav_{page}", on_click=go, args=(page,), width="content")


def footer():
    heading("Join Our List")
    _, middle, _ = st.columns([1, 2, 1])
    with middle.form("newsletter", clear_on_submit=True, border=False):
        email = st.text_input("Email address", placeholder="you@example.com", max_chars=120)
        if st.form_submit_button("Subscribe", type="primary", width="stretch"):
            if valid_email(email.strip()):
                run("INSERT OR IGNORE INTO subscribers VALUES(?,?)", (email.strip().lower(), now()))
                st.success("Thank you for subscribing.")
            else:
                st.error("Please enter a valid email address.")
    social = [(name, safe_url(setting(name.lower()))) for name in ("Facebook", "Instagram", "TikTok")]
    social_html = "".join(f'<a href="{escape(url)}" target="_blank" rel="noopener">{name}</a>'
                          for name, url in social if url)
    st.html(f'<div class="foot"><b>{escape(store_name())}</b><br>{escape(setting("about"))}<br><br>'
            f'<b>Contact</b><br>Phone / WhatsApp: {escape(setting("whatsapp"))}<br>'
            f'{social_html}<a href="{wa_link()}" target="_blank" rel="noopener">WhatsApp</a><br>'
            f'© {datetime.now(PKT).year} {escape(store_name())}</div>')
    pages = [("About Us", "about"), ("Contact Information", "contact"), ("Customer Support", "support"),
             ("Shipping Policy", "shipping"), ("Return & Refund Policy", "returns"),
             ("Privacy Policy", "privacy"), ("Terms & Conditions", "terms"), ("Track Order", "track")]
    with st.container(key="footlinks", horizontal=True, horizontal_alignment="center"):
        for label, page in pages:
            st.button(label, key=f"foot_{page}", on_click=go, args=(page,), type="tertiary", width="content")
    st.html(f'<a class="wa" href="{wa_link("Assalam o Alaikum, I have a question about " + store_name())}" '
            f'target="_blank" rel="noopener">💬 WhatsApp</a>')


# ---------------------------------------------------------------------------
# STOREFRONT PAGES
# ---------------------------------------------------------------------------
def page_home():
    banner = site_image("hero")
    style = (f' style="background:linear-gradient(90deg,rgba(0,0,0,.65),rgba(0,0,0,.15)),'
             f'url({banner}) center/cover"') if banner else ""
    st.html(f'<div class="hero"{style}><small>{escape(setting("hero_kicker"))}</small>'
            f'<h1>{escape(setting("hero_title"))}</h1><p>{escape(setting("hero_text"))}</p></div>')
    with st.container(horizontal=True, key="herobuttons"):
        st.button("Shop Men", on_click=go, args=("men",), type="primary", width="content")
        st.button("Shop Women", on_click=go, args=("women",), type="primary", width="content")
        st.button("Shop Now", on_click=go, args=("shop",), width="content")

    heading("Shop by Category")
    for col, (gender, cats) in zip(st.columns(2), CATEGORIES.items()):
        with col:
            st.markdown(f"#### {gender}")
            with st.container(horizontal=True):
                for cat in cats:
                    st.button(cat, key=f"hc_{gender}_{cat}", on_click=go, args=(gender.lower(),),
                              kwargs={"category": cat}, width="content")

    heading("New Arrivals")
    product_grid(query("SELECT * FROM products WHERE is_new=1 ORDER BY id DESC LIMIT 8"), "home_new")
    heading("Best Sellers")
    product_grid(query("SELECT * FROM products WHERE bestseller=1 ORDER BY sold DESC, id LIMIT 4"), "home_best")

    st.html(f'<div class="promo"><b>{escape(setting("promo_title"))}</b>{escape(setting("promo_text"))}</div>')
    st.button("Shop the Sale", on_click=go, args=("sale",), type="primary", width="stretch")
    product_grid(query("SELECT * FROM products WHERE discount>0 ORDER BY discount DESC LIMIT 4"), "home_sale")

    heading("Featured Collections")
    for col, name in zip(st.columns(len(COLLECTIONS)), COLLECTIONS):
        col.button(f"{name} Collection", key=f"coll_{name}", on_click=go, args=("shop",),
                   kwargs={"collection": name}, width="stretch")
    product_grid(query("SELECT * FROM products WHERE featured=1 ORDER BY id DESC LIMIT 4"), "home_feat")

    heading("Customer Reviews")
    reviews = query("SELECT r.*, p.title FROM reviews r JOIN products p ON p.id=r.product_id "
                    "ORDER BY r.id DESC LIMIT 3")
    if not reviews:
        st.info("No reviews yet. Sign in, open a product and be the first to share your experience.")
    else:
        for col, r in zip(st.columns(3), reviews):
            col.html(f'<div class="box">{stars(r["rating"])}<br>{escape(r["comment"])}<br><br>'
                     f'<b>{escape(r["name"])}</b> · {escape(r["title"])}</div>')


PAGE_TITLES = {"shop": "All Products", "men": "Men", "women": "Women", "chadars": "Chadars & Shawls",
               "unstitched": "Unstitched Cloth", "new": "New Arrivals", "best": "Best Sellers",
               "sale": "Sale", "search": "Search Results"}


def base_products(page):
    where = {"men": "gender='Men'", "women": "gender='Women'", "new": "is_new=1",
             "best": "bestseller=1", "sale": "discount>0"}.get(page, "1=1")
    items = query(f"SELECT * FROM products WHERE {where} ORDER BY id DESC")
    if page == "chadars":
        items = [p for p in items if p["category"] in CHADAR_CATEGORIES]
    if page == "unstitched":
        items = [p for p in items if p["category"] in UNSTITCHED_CATEGORIES]
    return items


def page_catalog(page):
    params = st.session_state.params
    heading(PAGE_TITLES[page])
    items = base_products(page)
    k = f"{page}_{st.session_state.nav_count}"
    with st.expander("Search, filter & sort", expanded=page == "search"):
        c1, c2 = st.columns([2, 1])
        term = c1.text_input("Keyword", value=params.get("q", ""), key=f"q_{k}")
        sort = c2.selectbox("Sort by", ["Newest", "Price: Low to High", "Price: High to Low", "Popularity"],
                            key=f"s_{k}")
        c3, c4 = st.columns(2)
        cats = CATEGORIES.get(PAGE_TITLES[page]) or sorted({p["category"] for p in items})
        preset = [params["category"]] if params.get("category") in cats else []
        chosen_cats = c3.multiselect("Category", cats, default=preset, key=f"c_{k}")
        preset = [params["collection"]] if params.get("collection") else []
        chosen_colls = c4.multiselect("Collection", COLLECTIONS, default=preset, key=f"l_{k}")
        c5, c6 = st.columns(2)
        sizes = c5.multiselect("Size", sorted({s for p in items for s in options(p["sizes"])}), key=f"z_{k}")
        colors = c6.multiselect("Colour", sorted({s for p in items for s in options(p["colors"])}), key=f"o_{k}")
        top = max([final_price(p) for p in items] + [1000])
        top = -(-top // 500) * 500
        low, high = st.slider("Price range (PKR)", 0, top, (0, top), step=100, key=f"p_{k}")

    words = term.lower().split()

    def matches(p):
        text = " ".join(str(p[f]) for f in
                        ("title", "gender", "category", "collection", "fabric", "colors", "description")).lower()
        # whole-word prefix match, so "men" does not also match "women"
        return (all(re.search(r"\b" + re.escape(w), text) for w in words)
                and (not chosen_cats or p["category"] in chosen_cats)
                and (not chosen_colls or p["collection"] in chosen_colls)
                and (not sizes or set(sizes) & set(options(p["sizes"])))
                and (not colors or set(colors) & set(options(p["colors"])))
                and low <= final_price(p) <= high)

    result = [p for p in items if matches(p)]
    if sort == "Price: Low to High":
        result.sort(key=final_price)
    elif sort == "Price: High to Low":
        result.sort(key=final_price, reverse=True)
    elif sort == "Popularity":
        result.sort(key=lambda p: (p["sold"], p["views"]), reverse=True)
    st.caption(f"{len(result)} product(s)")
    product_grid(result, "cat")


def size_guide(p):
    if "Unstitched" in p["category"]:
        st.markdown("Fabric is sold by length. A men's suit usually needs 4 to 4.5 metres; "
                    "a women's 3-piece set is usually about 7 metres. Ask your tailor if unsure.")
    elif "Chadar" in p["category"]:
        st.markdown("Standard size is approximately 2.5 m × 1.25 m.")
    elif p["category"] in ("Jeans", "Trousers"):
        st.markdown("Numeric sizes are the waist in inches.\n\n| Size | 30 | 32 | 34 | 36 |\n|---|---|---|---|---|\n"
                    "| Waist (in) | 30 | 32 | 34 | 36 |\n| Hip (in) | 38 | 40 | 42 | 44 |")
    elif p["category"] == "Abayas":
        st.markdown("Abaya sizes (52 to 58) are the length in inches from shoulder to hem.")
    elif p["gender"] == "Men":
        st.markdown("| Size | S | M | L | XL |\n|---|---|---|---|---|\n| Chest (in) | 38 | 40 | 43 | 46 |\n"
                    "| Length (in) | 27 | 28 | 29 | 30 |")
    else:
        st.markdown("| Size | S | M | L | XL |\n|---|---|---|---|---|\n| Bust (in) | 36 | 39 | 42 | 45 |\n"
                    "| Hip (in) | 39 | 42 | 45 | 48 |")


def buy(pid, key, checkout_after):
    size, color = st.session_state.get(f"size_{key}"), st.session_state.get(f"color_{key}")
    if add_to_cart(pid, size, color, int(st.session_state.get(f"qty_{key}", 1))) and checkout_after:
        go("checkout")


def page_product():
    p = product(st.session_state.params.get("pid"))
    if not p:
        st.warning("This product is no longer available.")
        st.button("Continue shopping", on_click=go, args=("shop",))
        return
    st.button("← Back to " + p["gender"], on_click=go, args=(p["gender"].lower(),), type="tertiary")
    key = f"{p['id']}_{st.session_state.nav_count}"
    rating = one("SELECT AVG(rating) a, COUNT(*) n FROM reviews WHERE product_id=?", (p["id"],))
    left, right = st.columns([1, 1], gap="large")
    with left:
        images = gallery(p)
        index = 0
        if len(images) > 1:
            index = st.pills("Photo", range(len(images)), default=0, format_func=lambda i: f"View {i + 1}",
                             key=f"img_{key}", label_visibility="collapsed") or 0
        st.html(f'<img class="mainimg" src="{images[index]}" alt="{escape(p["title"])}">')
    with right:
        st.html(f'<div style="color:#8b7550;letter-spacing:.12em">{escape(p["gender"].upper())} · '
                f'{escape(p["category"].upper())}</div><h1 style="margin:6px 0">{escape(p["title"])}</h1>'
                f'<div style="font-size:1.35rem">{price_html(p)}'
                + (f' <b style="color:#9b2c2c;font-size:1rem">{p["discount"]}% OFF</b>' if p["discount"] else "")
                + "</div>"
                + (f'{stars(rating["a"])} ({rating["n"]})' if rating["n"] else "No reviews yet"))
        st.write(p["description"])
        if p["stock"] > 0:
            st.caption(f"In stock: {p['stock']}" + ("  •  Only a few left!" if p["stock"] <= 5 else ""))
            st.pills("Size *", options(p["sizes"]), key=f"size_{key}")
            st.pills("Colour *", options(p["colors"]), key=f"color_{key}")
            st.number_input("Quantity", 1, p["stock"], 1, key=f"qty_{key}")
            a, b = st.columns(2)
            a.button("Add to Cart", on_click=buy, args=(p["id"], key, False), width="stretch", type="primary")
            b.button("Buy Now", on_click=buy, args=(p["id"], key, True), width="stretch")
        else:
            st.error("Sold out")
        a, b = st.columns(2)
        a.button("♥ In Wishlist" if p["id"] in wished() else "♡ Add to Wishlist", on_click=toggle_wish,
                 args=(p["id"],), width="stretch")
        with b.popover("Share product", width="stretch"):
            base = (st.context.url or "").split("?")[0].rstrip("/")
            link = f"{base}/?product={p['id']}"
            summary = f"{p['title']} at {store_name()}: {rs(final_price(p))}\n{link}"
            st.code(summary, language=None, wrap_lines=True)
            st.link_button("Share on WhatsApp", f"https://wa.me/?text={quote(summary)}", width="stretch")
        st.link_button("Ask about this item on WhatsApp",
                       wa_link(f"I am interested in {p['title']} (item #{p['id']})."), width="stretch")

    tabs = st.tabs(["Fabric & Specifications", "Size Guide", "Delivery & Returns", f"Reviews ({rating['n']})"])
    with tabs[0]:
        st.html(f'<div class="box text"><b>Fabric / material:</b> {escape(p["fabric"] or "—")}\n'
                f'<b>Collection:</b> {escape(p["collection"])}\n{escape(p["specs"])}</div>')
    with tabs[1]:
        size_guide(p)
    with tabs[2]:
        st.html(f'<div class="box text"><b>Delivery</b>\n{escape(setting("shipping"))}\n\n'
                f'<b>Returns</b>\n{escape(setting("returns"))}</div>')
    with tabs[3]:
        for r in query("SELECT * FROM reviews WHERE product_id=? ORDER BY id DESC", (p["id"],)):
            st.html(f'<div class="box">{stars(r["rating"])} <b>{escape(r["name"])}</b> '
                    f'<small>{escape(r["created"][:10])}</small><br>{escape(r["comment"])}</div>')
        user = current_user()
        if not user:
            st.info("Sign in to write a review.")
        else:
            with st.form(f"review_{key}", clear_on_submit=True):
                score = st.slider("Your rating", 1, 5, 5)
                comment = st.text_area("Your review", max_chars=600)
                if st.form_submit_button("Submit review"):
                    if comment.strip():
                        run("INSERT OR REPLACE INTO reviews(product_id,user_id,name,rating,comment,created) "
                            "VALUES(?,?,?,?,?,?)", (p["id"], user["id"], user["name"], score, comment.strip(), now()))
                        flash("Thank you for your review.")
                        st.rerun()
                    else:
                        st.error("Please write a few words.")

    heading("You May Also Like")
    related = query("SELECT * FROM products WHERE id!=? AND (category=? OR gender=?) "
                    "ORDER BY (category=?) DESC, (collection=?) DESC, id DESC LIMIT 4",
                    (p["id"], p["category"], p["gender"], p["category"], p["collection"]))
    product_grid(related, "related")


def page_wishlist():
    heading("Your Wishlist")
    ids = wished()
    product_grid([p for p in query("SELECT * FROM products ORDER BY id DESC") if p["id"] in ids], "wish")
    if ids and not st.session_state.user_id:
        st.caption("Sign in to keep your wishlist for your next visit.")


def line_changed(uid, field):
    for line in st.session_state.cart:
        if line["uid"] == uid:
            line[field] = st.session_state[f"cart_{field}_{uid}"]


def change_qty(uid, delta):
    for line in st.session_state.cart:
        if line["uid"] == uid:
            stock = product(line["pid"])["stock"]
            if delta > 0 and in_cart(line["pid"]) >= stock:
                flash("No more stock available.", "⚠️")
            else:
                line["qty"] += delta
    st.session_state.cart = [l for l in st.session_state.cart if l["qty"] > 0]


def remove_line(uid):
    st.session_state.cart = [l for l in st.session_state.cart if l["uid"] != uid]


def apply_coupon():
    code = st.session_state.get("coupon_input", "").strip().upper()
    subtotal = sum(final_price(product(l["pid"])) * l["qty"] for l in st.session_state.cart)
    if valid_coupon(code, subtotal):
        st.session_state.coupon = code
        flash(f"Coupon {code} applied.")
    else:
        st.session_state.coupon = ""
        flash("That coupon is not valid for this order.", "⚠️")


def summary_box(t):
    rows = [("Subtotal", rs(t["subtotal"]))]
    if t["discount"]:
        rows.append((f"Discount ({t['coupon']})", "- " + rs(t["discount"])))
    rows.append(("Delivery", "FREE" if not t["delivery"] else rs(t["delivery"])))
    body = "".join(f'<tr><td>{escape(a)}</td><td style="text-align:right">{b}</td></tr>' for a, b in rows)
    st.html(f'<div class="box"><table style="width:100%;border:0">{body}'
            f'<tr><td><b>Total payable</b></td><td style="text-align:right"><b>{rs(t["total"])}</b></td></tr></table></div>')


def page_cart():
    heading("Shopping Cart")
    clean_cart()
    if not st.session_state.cart:
        st.info("Your cart is empty.")
        st.button("Start shopping", on_click=go, args=("shop",), type="primary")
        return
    left, right = st.columns([2, 1], gap="large")
    with left:
        for line in st.session_state.cart:
            p, uid = product(line["pid"]), line["uid"]
            with st.container(border=True):
                img, detail = st.columns([1, 4])
                img.html(f'<img src="{card_image(p)}" style="width:100%;max-width:130px">')
                with detail:
                    st.markdown(f"**{p['title']}**")
                    st.caption(f"{rs(final_price(p))} each  •  Line total {rs(final_price(p) * line['qty'])}")
                    a, b = st.columns(2)
                    for col, field, label, source in ((a, "size", "Size", "sizes"), (b, "color", "Colour", "colors")):
                        opts = options(p[source])
                        if line[field] not in opts:
                            line[field] = opts[0]
                        col.selectbox(label, opts, index=opts.index(line[field]), key=f"cart_{field}_{uid}",
                                      on_change=line_changed, args=(uid, field))
                    with st.container(horizontal=True, vertical_alignment="center"):
                        st.button("−", key=f"minus_{uid}", on_click=change_qty, args=(uid, -1), width="content")
                        st.markdown(f"Qty **{line['qty']}**", width="content")
                        st.button("+", key=f"plus_{uid}", on_click=change_qty, args=(uid, 1), width="content")
                        st.button("Remove", key=f"remove_{uid}", on_click=remove_line, args=(uid,),
                                  type="tertiary", width="content")
    with right:
        st.text_input("Coupon code", value=st.session_state.coupon, key="coupon_input", placeholder="TABU10")
        st.button("Apply coupon", on_click=apply_coupon, width="stretch")
        t = totals()
        summary_box(t)
        need = int(setting("free_threshold")) - (t["subtotal"] - t["discount"])
        if need > 0:
            st.caption(f"Add {rs(need)} more for free delivery.")
        st.button("Proceed to Checkout", on_click=go, args=("checkout",), type="primary", width="stretch")


def payment_instructions(method):
    keys = {"Bank Transfer": "bank_details", "JazzCash": "jazzcash_details", "Easypaisa": "easypaisa_details"}
    if method == PAYMENT_METHODS[0]:
        st.info("Pay in cash when your parcel arrives.")
    elif method in keys:
        details = setting(keys[method]).strip()
        if details:
            st.info(f"Send the total to the account below, then enter your transaction reference.")
            st.code(details, language=None)
        else:
            st.info("We will send you the account details on WhatsApp after you place the order.")
    else:
        st.info("For your security, never type card details here. After ordering, pay through our secure "
                "payment link. Your order stays 'Pending Verification' until the payment is confirmed.")
        if safe_url(setting("card_link")):
            st.link_button("Open secure card payment page", setting("card_link"))


def page_checkout():
    heading("Checkout")
    done = st.session_state.params.get("done")
    if done:
        order = one("SELECT * FROM orders WHERE number=?", (done,))
        st.success(f"Thank you, {order['name']}! Your order {done} has been received.")
        st.markdown(f"**Total:** {rs(order['total'])}  \n**Payment:** {order['method']} ({order['payment_status']})")
        st.caption("Please save your order number. You can use it on the Track Order page.")
        st.link_button("Send order confirmation on WhatsApp",
                       wa_link(f"Order {done}, total {rs(order['total'])}, payment: {order['method']}."),
                       type="primary")
        st.button("Continue shopping", on_click=go, args=("shop",))
        return
    clean_cart()
    if not st.session_state.cart:
        st.info("Your cart is empty.")
        st.button("Start shopping", on_click=go, args=("shop",), type="primary")
        return

    review = st.session_state.get("review_order")
    if not review:
        user = current_user()
        saved = st.session_state.get("delivery", {})
        if user:
            addresses = query("SELECT * FROM addresses WHERE user_id=?", (user["id"],))
            if addresses:
                labels = {a["id"]: f"{a['label']}: {a['address']}, {a['city']}" for a in addresses}
                pick = st.selectbox("Use a saved address", [None] + list(labels),
                                    format_func=lambda i: labels.get(i, "Enter a new address"))
                if pick:
                    a = next(a for a in addresses if a["id"] == pick)
                    saved = {"name": a["full_name"], "phone": a["phone"], "email": user["email"],
                             "city": a["city"], "address": a["address"], "postal": a["postal"]}
            saved = {"name": user["name"], "email": user["email"], "phone": user["phone"], **saved}
        left, right = st.columns([2, 1], gap="large")
        with right:
            summary_box(totals())
        with left:
            method = st.radio("Payment method", PAYMENT_METHODS, key="pay_method")
            payment_instructions(method)
            version = hashlib.md5(repr(sorted(saved.items())).encode()).hexdigest()[:8]
            with st.form(f"checkout_{version}"):
                a, b = st.columns(2)
                info = {
                    "name": a.text_input("Full name *", saved.get("name", ""), max_chars=80),
                    "phone": b.text_input("Mobile number *", saved.get("phone", ""), max_chars=20,
                                          placeholder="03XXXXXXXXX"),
                    "email": a.text_input("Email *", saved.get("email", ""), max_chars=120),
                    "city": b.text_input("City *", saved.get("city", ""), max_chars=60),
                    "address": st.text_area("Complete delivery address *", saved.get("address", ""), max_chars=400),
                    "postal": st.text_input("Postal code *", saved.get("postal", ""), max_chars=10),
                    "notes": st.text_area("Delivery instructions", saved.get("notes", ""), max_chars=300),
                    "txn_ref": st.text_input("Transaction reference (if already paid)",
                                             saved.get("txn_ref", ""), max_chars=60),
                }
                if st.form_submit_button("Review order", type="primary", width="stretch"):
                    info = {k: v.strip() for k, v in info.items()}
                    errors = []
                    if not all(info[f] for f in ("name", "city", "address", "postal")):
                        errors.append("Please fill in all required fields.")
                    if not valid_mobile(info["phone"]):
                        errors.append("Enter a valid Pakistani mobile number, for example 03001234567.")
                    if not valid_email(info["email"]):
                        errors.append("Enter a valid email address.")
                    if not re.fullmatch(r"\d{5}", info["postal"]):
                        errors.append("Postal code must be 5 digits.")
                    if errors:
                        for e in errors:
                            st.error(e)
                    else:
                        if method == PAYMENT_METHODS[0]:
                            info["txn_ref"] = ""
                        info["method"] = method
                        st.session_state.delivery = info
                        st.session_state.review_order = info
                        st.rerun()
        return

    st.subheader("Confirm your order")
    left, right = st.columns([2, 1], gap="large")
    with left:
        lines = "".join(
            f"<div>{l['qty']} × {escape(product(l['pid'])['title'])} ({escape(l['size'])}, {escape(l['color'])}): "
            f"<b>{rs(final_price(product(l['pid'])) * l['qty'])}</b></div>" for l in st.session_state.cart)
        st.html(f'<div class="box">{lines}</div>')
        st.html(f'<div class="box text"><b>Deliver to</b>\n{escape(review["name"])} · {escape(review["phone"])}\n'
                f'{escape(review["email"])}\n{escape(review["address"])}\n{escape(review["city"])} '
                f'{escape(review["postal"])}\n\n<b>Payment:</b> {escape(review["method"])}\n'
                f'<b>Reference:</b> {escape(review["txn_ref"] or "—")}\n'
                f'<b>Instructions:</b> {escape(review["notes"] or "—")}</div>')
    with right:
        summary_box(totals())
        agreed = st.checkbox("My details are correct. Confirm my order.")
        if st.button("Place Order", type="primary", disabled=not agreed, width="stretch"):
            try:
                number = place_order(review)
            except ValueError as err:
                st.error(str(err))
            else:
                st.session_state.cart = []
                st.session_state.coupon = ""
                go("checkout", done=number)
                st.rerun()
        if st.button("Edit details", width="stretch"):
            del st.session_state["review_order"]
            st.rerun()


def order_card(order):
    items = "".join(f"<div>{i['qty']} × {escape(i['title'])} ({escape(i['size'])}, {escape(i['color'])}) "
                    f"at {rs(i['price'])}</div>"
                    for i in query("SELECT * FROM order_items WHERE order_id=?", (order["id"],)))
    st.html(f'<div class="box">{items}<br>Delivery {rs(order["delivery"])} · Discount {rs(order["discount"])} · '
            f'<b>Total {rs(order["total"])}</b><br>{escape(order["method"])} · Payment: '
            f'<b>{escape(order["payment_status"])}</b> · Order: <b>{escape(order["status"])}</b></div>')


def page_track():
    heading("Track Your Order")
    with st.form("track"):
        number = st.text_input("Order number", placeholder="TC-000000-XXXXXX").strip().upper()
        phone = st.text_input("Mobile number used on the order")
        if st.form_submit_button("Find order", type="primary"):
            key = f"track:{number}"
            if throttled(key):
                st.error("Too many attempts. Try again in a few minutes.")
                return
            order = one("SELECT * FROM orders WHERE number=?", (number,))
            if order and wa_digits(order["phone"]) == wa_digits(phone):
                order_card(order)
            else:
                record_failure(key)
                st.error("No order matches those details.")


# ---------------------------------------------------------------------------
# ACCOUNTS
# ---------------------------------------------------------------------------
def sign_in(user_id):
    st.session_state.user_id = user_id
    for pid in st.session_state.wishlist:
        run("INSERT OR IGNORE INTO wishlist SELECT ?, id FROM products WHERE id=?", (user_id, pid))
    st.session_state.wishlist = set()


def sign_out():
    st.session_state.user_id = None
    st.session_state.cart = []
    st.session_state.coupon = ""
    st.session_state.pop("delivery", None)
    flash("You have been logged out.")


def page_auth():
    heading("My Account")
    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        login, register, reset = st.tabs(["Log in", "Register", "Reset password"])
        with login, st.form("login"):
            email = st.text_input("Email").strip().lower()
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Log in", type="primary", width="stretch"):
                key = f"login:{email}"
                user = one("SELECT * FROM users WHERE email=?", (email,))
                if throttled(key):
                    st.error("Too many attempts. Try again in a few minutes.")
                elif user and check_password(password, user["pw_hash"]):
                    sign_in(user["id"])
                    flash(f"Welcome back, {user['name']}.")
                    st.rerun()
                else:
                    record_failure(key)
                    st.error("Incorrect email or password.")
        with register, st.form("register"):
            name = st.text_input("Full name", max_chars=80).strip()
            email = st.text_input("Email address", max_chars=120).strip().lower()
            password = st.text_input("Create password (8+ characters)", type="password", max_chars=100)
            confirm = st.text_input("Confirm password", type="password", max_chars=100)
            if st.form_submit_button("Create account", type="primary", width="stretch"):
                if not name or not valid_email(email):
                    st.error("Enter your name and a valid email.")
                elif len(password) < 8 or password != confirm:
                    st.error("Passwords must match and be at least 8 characters.")
                else:
                    try:
                        uid = run("INSERT INTO users(name,email,pw_hash,created) VALUES(?,?,?,?)",
                                  (name, email, hash_password(password), now()))
                    except sqlite3.IntegrityError:
                        st.error("An account with this email already exists.")
                    else:
                        sign_in(uid)
                        flash("Your account is ready.")
                        st.rerun()
        with reset:
            st.caption("Message us on WhatsApp from your registered number. After checking your identity, "
                       "we will give you a one-time reset code that works for 24 hours.")
            st.link_button("Request a reset code", wa_link("I need a password reset code for my account."))
            with st.form("reset"):
                email = st.text_input("Account email").strip().lower()
                code = st.text_input("Reset code").strip().upper()
                password = st.text_input("New password (8+ characters)", type="password", max_chars=100)
                if st.form_submit_button("Reset password", type="primary", width="stretch"):
                    row = one("SELECT r.* FROM reset_codes r JOIN users u ON u.id=r.user_id WHERE u.email=?", (email,))
                    good = (row and row["attempts"] < 5 and row["expires"] > time.time()
                            and check_password(code, row["code_hash"]))
                    if len(password) < 8:
                        st.error("Password must be at least 8 characters.")
                    elif good:
                        run("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(password), row["user_id"]))
                        run("DELETE FROM reset_codes WHERE user_id=?", (row["user_id"],))
                        st.success("Password changed. You can now log in.")
                    else:
                        if row:
                            run("UPDATE reset_codes SET attempts=attempts+1 WHERE user_id=?", (row["user_id"],))
                        st.error("That email and code do not match, or the code has expired.")


def page_account():
    user = current_user()
    if not user:
        page_auth()
        return
    heading(f"Hello, {user['name']}")
    st.button("Log out", on_click=sign_out)
    orders, profile, addresses, password_tab = st.tabs(["My Orders", "Profile", "Addresses", "Change Password"])
    with orders:
        rows = query("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (user["id"],))
        if not rows:
            st.info("You have no orders yet.")
        for o in rows:
            with st.expander(f"{o['number']}  •  {o['created']}  •  {rs(o['total'])}  •  {o['status']}"):
                order_card(o)
    with profile, st.form("profile"):
        name = st.text_input("Full name", user["name"], max_chars=80).strip()
        phone = st.text_input("Mobile number", user["phone"], max_chars=20).strip()
        st.text_input("Email", user["email"], disabled=True)
        if st.form_submit_button("Save profile", type="primary"):
            if not name or (phone and not valid_mobile(phone)):
                st.error("Enter your name and a valid mobile number.")
            else:
                run("UPDATE users SET name=?, phone=? WHERE id=?", (name, phone, user["id"]))
                flash("Profile updated.")
                st.rerun()
    with addresses:
        for a in query("SELECT * FROM addresses WHERE user_id=?", (user["id"],)):
            with st.container(border=True):
                st.text(f"{a['label']}: {a['full_name']}, {a['phone']}\n{a['address']}, {a['city']} {a['postal']}")
                if st.button("Delete", key=f"deladdr_{a['id']}"):
                    run("DELETE FROM addresses WHERE id=? AND user_id=?", (a["id"], user["id"]))
                    st.rerun()
        with st.form("address", clear_on_submit=True):
            values = [st.text_input("Label (Home, Office)", max_chars=30),
                      st.text_input("Recipient name", max_chars=80),
                      st.text_input("Recipient mobile", max_chars=20),
                      st.text_input("City", max_chars=60),
                      st.text_area("Address", max_chars=400),
                      st.text_input("Postal code", max_chars=10)]
            if st.form_submit_button("Save address", type="primary"):
                values = [v.strip() for v in values]
                if all(values) and valid_mobile(values[2]):
                    run("INSERT INTO addresses(user_id,label,full_name,phone,city,address,postal) "
                        "VALUES(?,?,?,?,?,?,?)", (user["id"], *values))
                    flash("Address saved.")
                    st.rerun()
                else:
                    st.error("Fill in every field with a valid mobile number.")
    with password_tab, st.form("change_password", clear_on_submit=True):
        old = st.text_input("Current password", type="password")
        new = st.text_input("New password (8+ characters)", type="password", max_chars=100)
        confirm = st.text_input("Confirm new password", type="password", max_chars=100)
        if st.form_submit_button("Change password", type="primary"):
            if not check_password(old, user["pw_hash"]):
                st.error("Current password is incorrect.")
            elif len(new) < 8 or new != confirm:
                st.error("New passwords must match and be at least 8 characters.")
            else:
                run("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(new), user["id"]))
                st.success("Password changed.")


# ---------------------------------------------------------------------------
# INFORMATION PAGES
# ---------------------------------------------------------------------------
INFO_PAGES = {"about": "About Us", "support": "Customer Support", "shipping": "Shipping Policy",
              "returns": "Return & Refund Policy", "privacy": "Privacy Policy", "terms": "Terms & Conditions"}


def page_info(page):
    heading(INFO_PAGES[page])
    st.html(f'<div class="box text">{escape(setting(page))}</div>')


def page_contact():
    heading("Contact Us")
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown(f"**Phone / WhatsApp:** {setting('whatsapp')}")
        st.link_button("Chat on WhatsApp", wa_link(), type="primary")
    with right, st.form("contact", clear_on_submit=True):
        name = st.text_input("Your name", max_chars=80).strip()
        contact = st.text_input("Email or mobile", max_chars=120).strip()
        message = st.text_area("Message", max_chars=1500).strip()
        if st.form_submit_button("Send message", type="primary"):
            if name and contact and message:
                run("INSERT INTO messages(name,contact,message,created) VALUES(?,?,?,?)",
                    (name, contact, message, now()))
                st.success("Message received. We will get back to you soon.")
            else:
                st.error("Please fill in all fields.")


# ---------------------------------------------------------------------------
# ADMIN PANEL
# ---------------------------------------------------------------------------
def admin_products():
    rows = query("SELECT id,title FROM products ORDER BY id DESC")
    names = {r["id"]: f"#{r['id']} {r['title']}" for r in rows}
    seq = st.session_state.setdefault("product_form_seq", 0)
    pid = st.selectbox("Product", [0] + list(names), format_func=lambda i: names.get(i, "➕ Add a new product"),
                       key=f"admin_pick_{seq}")
    p = product(pid) if pid else None

    def val(field, default):
        return p[field] if p else default

    k = f"{pid}_{seq}"
    title = st.text_input("Title *", val("title", ""), key=f"t_{k}", max_chars=100)
    a, b, c = st.columns(3)
    gender = a.selectbox("Gender", ["Men", "Women"], index=1 if val("gender", "Men") == "Women" else 0, key=f"g_{k}")
    cats = CATEGORIES[gender]
    category = b.selectbox("Category", cats, index=cats.index(p["category"]) if p and p["category"] in cats else 0,
                           key=f"cat_{k}_{gender}")
    collection = c.selectbox("Collection", COLLECTIONS, index=COLLECTIONS.index(val("collection", "Casual")),
                             key=f"col_{k}")
    a, b, c = st.columns(3)
    price = a.number_input("Original price (PKR) *", 1, 10_000_000, val("price", 1000), step=100, key=f"pr_{k}")
    discount = b.number_input("Discount %", 0, 90, val("discount", 0), key=f"d_{k}")
    stock = c.number_input("Stock quantity", 0, 100000, val("stock", 10), key=f"st_{k}")
    st.caption(f"Customer pays: {rs(round(price * (100 - discount) / 100))}")
    a, b = st.columns(2)
    sizes = a.text_input("Sizes (comma separated) *", val("sizes", "S,M,L,XL"), key=f"sz_{k}")
    colors = b.text_input("Colours (comma separated) *", val("colors", "Black,White"), key=f"cl_{k}")
    description = st.text_area("Description", val("description", ""), key=f"ds_{k}")
    fabric = st.text_input("Fabric / material", val("fabric", ""), key=f"fb_{k}")
    specs = st.text_area("Specifications (one per line)", val("specs", ""), key=f"sp_{k}")
    a, b, c = st.columns(3)
    featured = a.checkbox("Featured", bool(val("featured", 0)), key=f"fe_{k}")
    bestseller = b.checkbox("Best seller", bool(val("bestseller", 0)), key=f"bs_{k}")
    is_new = c.checkbox("New arrival", bool(val("is_new", 1)), key=f"nw_{k}")

    existing = query("SELECT id,thumb FROM product_images WHERE product_id=? ORDER BY sort, id", (pid,)) if pid else []
    if existing:
        for start in range(0, len(existing), 5):
            for col, img in zip(st.columns(5), existing[start:start + 5]):
                col.image(img["thumb"])
                if img["id"] != existing[0]["id"] and col.button("Make cover", key=f"cover_{img['id']}"):
                    run("UPDATE product_images SET sort=(SELECT MIN(sort)-1 FROM product_images WHERE product_id=?) "
                        "WHERE id=?", (pid, img["id"]))
                    st.rerun()
                if col.button("Remove photo", key=f"rmimg_{img['id']}"):
                    run("DELETE FROM product_images WHERE id=?", (img["id"],))
                    st.rerun()
    uploads = st.file_uploader("Upload product photos (JPG, PNG, WEBP)", type=["jpg", "jpeg", "png", "webp"],
                               accept_multiple_files=True, key=f"up_{k}")

    if st.button("Save product", type="primary", key=f"save_{k}"):
        if not title.strip() or not options(sizes) or not options(colors):
            st.error("Title, sizes and colours are required.")
            return
        processed = []
        for f in uploads or []:
            try:
                processed.append(process_upload(f))
            except Exception:
                st.error(f"{f.name} is not a readable image. Nothing was saved.")
                return
        values = (title.strip(), gender, category, collection, description.strip(), fabric.strip(), specs.strip(),
                  int(price), int(discount), ",".join(options(sizes)), ",".join(options(colors)), int(stock),
                  int(featured), int(bestseller), int(is_new))
        fields = ("title,gender,category,collection,description,fabric,specs,price,discount,sizes,colors,"
                  "stock,featured,bestseller,is_new")
        with db() as con:
            if pid:
                sets = ",".join(f"{f}=?" for f in fields.split(","))
                con.execute(f"UPDATE products SET {sets} WHERE id=?", (*values, pid))
                saved_id = pid
            else:
                saved_id = con.execute(f"INSERT INTO products({fields},created) VALUES({','.join('?' * 16)})",
                                       (*values, now())).lastrowid
            for data, thumb in processed:
                con.execute("INSERT INTO product_images(product_id,data,thumb) VALUES(?,?,?)",
                            (saved_id, data, thumb))
        st.session_state.product_form_seq += 1
        flash(f"Saved: {title.strip()}")
        st.rerun()

    if pid:
        with st.expander("Delete this product"):
            if st.checkbox("Yes, permanently delete it", key=f"confirm_{k}"):
                if st.button("Delete product", key=f"del_{k}"):
                    run("DELETE FROM products WHERE id=?", (pid,))
                    st.session_state.product_form_seq += 1
                    flash("Product deleted.")
                    st.rerun()


DEFAULT_SIZES = {"Jeans": "30,32,34,36", "Trousers": "30,32,34,36", "Abayas": "52,54,56,58",
                 "Accessories": "One Size", "Men's Chadars / Shawls": "Standard",
                 "Women's Chadars / Shawls": "Standard", "Men's Unstitched Cloth": "4 Metres,4.5 Metres",
                 "Women's Unstitched Cloth": "2-Piece,3-Piece"}


def admin_quick_add():
    st.markdown("**Add many items at once.** Choose the details they share, then upload your stock photos. "
                "Each photo becomes one product. You can edit any of them later under Products.")
    seq = st.session_state.setdefault("quick_seq", 0)
    a, b, c = st.columns(3)
    gender = a.selectbox("Gender", ["Men", "Women"], key=f"qg_{seq}")
    category = b.selectbox("Category", CATEGORIES[gender], key=f"qc_{seq}_{gender}")
    collection = c.selectbox("Collection", COLLECTIONS, key=f"ql_{seq}")
    a, b = st.columns(2)
    sizes = a.text_input("Sizes (comma separated)", DEFAULT_SIZES.get(category, "S,M,L,XL"),
                         key=f"qs_{seq}_{gender}_{category}")
    colors = b.text_input("Colours (comma separated)", "As shown", key=f"qo_{seq}")
    a, b, c = st.columns(3)
    price = a.number_input("Usual price (PKR)", 1, 10_000_000, 2000, step=100, key=f"qp_{seq}")
    discount = b.number_input("Discount %", 0, 90, 0, key=f"qd_{seq}")
    stock = c.number_input("Stock of each item", 0, 100000, 5, key=f"qk_{seq}")
    fabric = st.text_input("Fabric / material", key=f"qf_{seq}")
    files = st.file_uploader("Your stock photos (one photo per item)", type=["jpg", "jpeg", "png", "webp"],
                             accept_multiple_files=True, key=f"qu_{seq}")
    if not files:
        return
    items = []
    for number, f in enumerate(files, 1):
        img, name, cost = st.columns([1, 3, 2], vertical_alignment="center")
        img.image(f, width=90)
        items.append((f,
                      name.text_input("Product name", f"{category} {number}", max_chars=100, key=f"qn_{f.file_id}"),
                      cost.number_input("Price (PKR)", 1, 10_000_000, price, step=100,
                                        key=f"qpr_{f.file_id}_{price}")))
    if st.button(f"Publish {len(items)} product(s)", type="primary"):
        if not options(sizes) or not options(colors) or not all(title.strip() for _, title, _ in items):
            st.error("Every item needs a name, and sizes and colours are required.")
            return
        ready = []
        for f, title, cost in items:
            try:
                ready.append((title.strip(), int(cost), *process_upload(f)))
            except Exception:
                st.error(f"{f.name} is not a readable image. Nothing was published.")
                return
        with db() as con:
            for title, cost, data, thumb in ready:
                pid = con.execute(
                    "INSERT INTO products(title,gender,category,collection,fabric,price,discount,sizes,colors,"
                    "stock,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (title, gender, category, collection, fabric.strip(), cost, int(discount),
                     ",".join(options(sizes)), ",".join(options(colors)), int(stock), now())).lastrowid
                con.execute("INSERT INTO product_images(product_id,data,thumb) VALUES(?,?,?)", (pid, data, thumb))
        st.session_state.quick_seq += 1
        flash(f"Published {len(ready)} product(s).")
        st.rerun()


def admin_design():
    st.markdown("**Logo and home page banner**")
    seq = st.session_state.setdefault("design_seq", 0)
    for col, (key, label) in zip(st.columns(2), (("logo", "Logo"), ("hero", "Home banner (wide photo)"))):
        with col:
            current = site_image(key)
            if current:
                st.html(f'<img src="{current}" style="max-width:100%;max-height:160px">')
                if st.button(f"Remove {key}", key=f"rm_{key}"):
                    run("DELETE FROM site_images WHERE key=?", (key,))
                    st.rerun()
            file = st.file_uploader(label, type=["jpg", "jpeg", "png", "webp"], key=f"site_{key}_{seq}")
            if file and st.button(f"Use this {key}", key=f"use_{key}", type="primary"):
                try:
                    save_site_image(key, file)
                except Exception:
                    st.error("That file is not a readable image.")
                else:
                    st.session_state.design_seq += 1
                    flash("Picture saved.")
                    st.rerun()

    with st.form("design"):
        labels = {"store_name": "Store name", "hero_kicker": "Small line above the headline",
                  "hero_title": "Home page headline", "hero_text": "Text under the headline",
                  "promo_title": "Offer box title", "promo_text": "Offer box text"}
        values = {k: st.text_input(v, setting(k), max_chars=160) for k, v in labels.items()}
        a, b, c = st.columns(3)
        values["color_primary"] = a.color_picker("Main colour (keep it dark)", setting("color_primary"))
        values["color_accent"] = b.color_picker("Accent colour", setting("color_accent"))
        values["color_background"] = c.color_picker("Background (keep it light)", setting("color_background"))
        if st.form_submit_button("Save design", type="primary"):
            if not values["store_name"].strip():
                st.error("The store name cannot be empty.")
            else:
                for key, value in values.items():
                    set_setting(key, value.strip())
                flash("Design saved.")
                st.rerun()
    if st.button("Restore original colours"):
        for name in ("primary", "accent", "background"):
            set_setting(f"color_{name}", DEFAULT_SETTINGS[f"color_{name}"])
        st.rerun()


def sample_ids():
    """Demo products that are still in the store and have no photo of your own."""
    titles = [p[0] for p in SAMPLES]
    marks = ",".join("?" * len(titles))
    return [r["id"] for r in query(
        f"SELECT id FROM products WHERE title IN ({marks}) AND id NOT IN (SELECT product_id FROM product_images)",
        titles)]


def remove_samples():
    with db() as con:
        con.executemany("DELETE FROM products WHERE id=?", [(i,) for i in sample_ids()])
    st.session_state.product_form_seq = st.session_state.get("product_form_seq", 0) + 1
    flash("Sample products removed.")


def csv_bytes(rows):
    out = io.StringIO()
    if rows:
        writer = csv.writer(out)
        writer.writerow(rows[0].keys())
        for row in rows:
            # neutralise spreadsheet formulas typed by visitors
            writer.writerow(["'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v for v in row])
    return out.getvalue().encode("utf-8-sig")


def admin_orders():
    status_filter = st.selectbox("Show", ["All"] + ORDER_STATUSES)
    rows = query("SELECT * FROM orders ORDER BY id DESC")
    st.caption(f"{len(rows)} order(s) in total")
    if rows:
        st.download_button("Download all orders (CSV)", csv_bytes(rows), "orders.csv", "text/csv")
    for o in rows:
        if status_filter not in ("All", o["status"]):
            continue
        with st.expander(f"{o['number']} • {o['name']} • {rs(o['total'])} • {o['status']} • {o['payment_status']}"):
            st.text(f"{o['created']}\n{o['name']} | {o['phone']} | {o['email']}\n{o['address']}, {o['city']} "
                    f"{o['postal']}\nInstructions: {o['notes'] or '-'}\nTransaction ref: {o['txn_ref'] or '-'}")
            order_card(o)
            a, b = st.columns(2)
            status = a.selectbox("Order status", ORDER_STATUSES, index=ORDER_STATUSES.index(o["status"]),
                                 key=f"os_{o['id']}")
            payment = b.selectbox("Payment status", PAYMENT_STATUSES,
                                  index=PAYMENT_STATUSES.index(o["payment_status"]), key=f"ps_{o['id']}")
            a, b = st.columns(2)
            if a.button("Update order", key=f"uo_{o['id']}", type="primary"):
                try:
                    change_order_status(o["id"], status, payment)
                except ValueError as err:
                    st.error(str(err))
                else:
                    flash("Order updated.")
                    st.rerun()
            b.link_button("WhatsApp customer", f"https://wa.me/{wa_digits(o['phone'])}?text="
                          + quote(f"Assalam o Alaikum {o['name']}, about your order {o['number']}:"))


def admin_settings():
    with st.form("settings"):
        phone = st.text_input("Store phone / WhatsApp number", setting("whatsapp"))
        announcement = st.text_input("Announcement bar ({threshold} shows the free-delivery amount)",
                                     setting("announcement"))
        a, b = st.columns(2)
        fee = a.number_input("Delivery fee (PKR)", 0, 100000, int(setting("delivery_fee")), step=50)
        threshold = b.number_input("Free delivery threshold (PKR)", 0, 10_000_000,
                                   int(setting("free_threshold")), step=500)
        st.markdown("**Payment details shown at checkout**")
        texts = {
            "bank_details": st.text_area("Bank account (bank, title, IBAN)", setting("bank_details")),
            "jazzcash_details": st.text_area("JazzCash (account title and number)", setting("jazzcash_details")),
            "easypaisa_details": st.text_area("Easypaisa (account title and number)", setting("easypaisa_details")),
            "card_link": st.text_input("Card payment link from your gateway or bank (https://…)", setting("card_link")),
        }
        st.markdown("**Social links**")
        for name in ("facebook", "instagram", "tiktok"):
            texts[name] = st.text_input(f"{name.title()} URL", setting(name))
        st.markdown("**Page text**")
        for key, label in INFO_PAGES.items():
            texts[key] = st.text_area(label, setting(key), height=120)
        if st.form_submit_button("Save settings", type="primary"):
            bad = [n for n in ("card_link", "facebook", "instagram", "tiktok")
                   if texts[n].strip() and not safe_url(texts[n].strip())]
            if not 10 <= len(wa_digits(phone)) <= 15:
                st.error("Enter a valid phone number, for example 03194600082.")
            elif bad:
                st.error("Links must start with https://")
            else:
                set_setting("whatsapp", phone.strip())
                set_setting("announcement", announcement.strip())
                set_setting("delivery_fee", fee)
                set_setting("free_threshold", threshold)
                for key, value in texts.items():
                    set_setting(key, value.strip())
                flash("Settings saved.")
                st.rerun()


def admin_coupons():
    for c in query("SELECT * FROM coupons ORDER BY code"):
        a, b, d = st.columns([4, 1, 1])
        a.write(f"**{c['code']}**: {c['percent']}% off, minimum {rs(c['min_subtotal'])} "
                f"({'active' if c['active'] else 'paused'})")
        if b.button("Pause" if c["active"] else "Activate", key=f"ct_{c['code']}"):
            run("UPDATE coupons SET active=1-active WHERE code=?", (c["code"],))
            st.rerun()
        if d.button("Delete", key=f"cd_{c['code']}"):
            run("DELETE FROM coupons WHERE code=?", (c["code"],))
            st.rerun()
    with st.form("coupon", clear_on_submit=True):
        code = st.text_input("New code", max_chars=20).strip().upper()
        percent = st.number_input("Percent off", 1, 90, 10)
        minimum = st.number_input("Minimum subtotal (PKR)", 0, 10_000_000, 0, step=500)
        if st.form_submit_button("Save coupon", type="primary"):
            if re.fullmatch(r"[A-Z0-9]{3,20}", code):
                run("INSERT OR REPLACE INTO coupons VALUES(?,?,?,1)", (code, percent, minimum))
                st.rerun()
            else:
                st.error("Use 3-20 letters and numbers.")


def admin_customers():
    st.markdown("**Password reset codes**: confirm the customer's identity first (for example, they message "
                "you from the mobile number on their account or a past order).")
    users = query("SELECT id,name,email,phone,created FROM users ORDER BY id DESC")
    if users:
        names = {u["id"]: f"{u['name']} <{u['email']}> {u['phone']}" for u in users}
        uid = st.selectbox("Customer", list(names), format_func=names.get)
        if st.button("Create one-time reset code"):
            code = secrets.token_hex(4).upper()
            run("INSERT OR REPLACE INTO reset_codes VALUES(?,?,?,0)",
                (uid, hash_password(code), time.time() + 86400))
            st.success("Send this code to the customer. It is shown only once and expires in 24 hours.")
            st.code(code)
    else:
        st.info("No registered customers yet.")
    st.markdown("**Reviews**")
    for r in query("SELECT r.*, p.title FROM reviews r JOIN products p ON p.id=r.product_id ORDER BY r.id DESC"):
        a, b = st.columns([5, 1])
        a.text(f"{r['rating']}/5 {r['name']} on {r['title']}: {r['comment']}")
        if b.button("Delete", key=f"rv_{r['id']}"):
            run("DELETE FROM reviews WHERE id=?", (r["id"],))
            st.rerun()


def admin_inbox():
    subs = query("SELECT * FROM subscribers ORDER BY created DESC")
    st.markdown(f"**Newsletter subscribers: {len(subs)}**")
    if subs:
        st.download_button("Download subscribers (CSV)", csv_bytes(subs), "subscribers.csv", "text/csv")
    st.markdown("**Contact messages**")
    messages = query("SELECT * FROM messages ORDER BY id DESC")
    if not messages:
        st.info("No messages yet.")
    for m in messages:
        with st.container(border=True):
            st.text(f"{m['created']} | {m['name']} | {m['contact']}\n{m['message']}")


def backup_bytes():
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "backup.db"
        copy = sqlite3.connect(target)
        with db() as con:
            con.backup(copy)
        copy.close()
        return target.read_bytes()


def restore_backup(data):
    with tempfile.TemporaryDirectory() as folder:
        source_path = Path(folder) / "restore.db"
        source_path.write_bytes(data)
        source = sqlite3.connect(source_path)
        try:
            names = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"settings", "products", "orders", "users"} <= names:
                raise ValueError("This is not a store backup file.")
            target = sqlite3.connect(DB_PATH, timeout=20)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
    init_db()


def admin_backup():
    st.warning("Streamlit Community Cloud storage is temporary. A reboot or new deployment can erase products, "
               "photos, orders and accounts. Download a backup after every change and after new orders.")
    st.download_button("Download full backup", backup_bytes(), f"tabu-backup-{datetime.now(PKT):%Y%m%d-%H%M}.db",
                       type="primary")
    st.caption("The backup contains customer details. Keep it private and never upload it to GitHub.")
    file = st.file_uploader("Restore from a backup file", type=["db"])
    if file and st.checkbox("Replace all current store data with this backup"):
        if st.button("Restore now"):
            try:
                restore_backup(file.getvalue())
            except (sqlite3.DatabaseError, ValueError) as err:
                st.error(f"Could not restore: {err}")
            else:
                flash("Backup restored.")
                st.rerun()


def admin_logout():
    st.session_state.is_admin = False


def page_admin():
    heading("Admin Panel")
    password = get_secret("ADMIN_PASSWORD")
    if not st.session_state.is_admin:
        _, middle, _ = st.columns([1, 2, 1])
        with middle:
            if len(password) < 8:
                st.info("The Admin Panel is locked. In Streamlit Cloud open your app's Settings → Secrets and add "
                        "a line like the one below, using your own password of 8 or more characters.")
                st.code('ADMIN_PASSWORD = "choose-a-strong-password"', language="toml")
                return
            with st.form("admin_login"):
                entered = st.text_input("Admin password", type="password")
                if st.form_submit_button("Unlock", type="primary", width="stretch"):
                    if throttled("admin", limit=8):
                        st.error("Too many attempts. Try again in a few minutes.")
                    elif hmac.compare_digest(entered.encode(), password.encode()):
                        st.session_state.is_admin = True
                        st.rerun()
                    else:
                        record_failure("admin")
                        st.error("Wrong password.")
        return
    st.button("Lock admin panel", on_click=admin_logout)
    samples = sample_ids()
    if samples:
        with st.expander(f"Remove the {len(samples)} sample product(s)"):
            st.caption("Do this when your own items are ready. Products with your photos are kept.")
            if st.checkbox("Yes, remove the samples"):
                st.button("Remove samples", on_click=remove_samples)
    sections = {"Quick Add Photos": admin_quick_add, "Design": admin_design, "Products": admin_products, "Orders": admin_orders, "Store Settings": admin_settings,
                "Coupons": admin_coupons, "Customers & Reviews": admin_customers,
                "Inbox": admin_inbox, "Backup": admin_backup}
    choice = st.segmented_control("Section", list(sections), default="Quick Add Photos", key="admin_section",
                                  label_visibility="collapsed")
    sections[choice or "Quick Add Photos"]()


# ---------------------------------------------------------------------------
# ROUTER
# ---------------------------------------------------------------------------
def main():
    init_db()
    st.set_page_config(page_title=store_name())
    init_state()
    header()
    if "flash" in st.session_state:
        message, icon = st.session_state.pop("flash")
        st.toast(message, icon="❤️" if icon == "♥" else icon)
    page = st.session_state.page
    simple = {"home": page_home, "product": page_product, "wishlist": page_wishlist, "cart": page_cart,
              "checkout": page_checkout, "account": page_account, "contact": page_contact,
              "track": page_track, "admin": page_admin}
    if page in PAGE_TITLES:
        page_catalog(page)
    elif page in INFO_PAGES:
        page_info(page)
    else:
        simple.get(page, page_home)()
    footer()
    # jump back to the top after moving to another page
    st.html(f"<script>/*{st.session_state.nav_count}*/document.querySelector('[data-testid=\"stMain\"]')"
            "?.scrollTo(0,0);</script>", unsafe_allow_javascript=True)


main()
