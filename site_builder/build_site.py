"""Build the demo shop twice from one template:

  docs/stable/  - the released, known-good build (the baseline)
  docs/rc/      - the release candidate: 3 intended changes + 10 injected faults (golden/seeded_bugs.json)

Faults are injected explicitly below (search for "FAULT B0x"), the way a HIL bench injects a
signal fault: every defect the agent is scored on is visible and reproducible.

Run: python site_builder/build_site.py   (stdlib only; output is committed and served by GitHub Pages)
"""
from __future__ import annotations

import json
import shutil
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs"
SHOP = "Example Outfitters"  # fictional store

PRODUCTS = [
    {"slug": "trail-pack", "name": "Ridgeline Trail Pack", "price": 49.00, "img": "trail-pack.svg",
     "alt": "Green 24-litre hiking backpack", "blurb": "24 L daypack with a ventilated back panel and hip-belt pockets."},
    {"slug": "bottle", "name": "Insulated Bottle", "price": 24.00, "img": "bottle.svg",
     "alt": "Steel insulated water bottle", "blurb": "750 ml, keeps drinks cold for 24 hours."},
    {"slug": "headlamp", "name": "Summit Headlamp", "price": 35.00, "img": "headlamp.svg",
     "alt": "Black LED headlamp", "blurb": "400 lumen rechargeable headlamp with red night mode."},
]
MUG = {"slug": "mug", "name": "Camp Mug", "price": 12.00, "img": "mug.svg",
       "alt": "Enamel camp mug", "blurb": "Enamel steel mug, 350 ml."}

CSS = """body{font-family:system-ui,sans-serif;margin:0;color:#1d2a24;background:#f6f7f4}
header{background:#1f4d3a;color:#fff;padding:14px 24px;display:flex;gap:24px;align-items:center}
header a{color:#fff;text-decoration:none}header .brand{font-weight:700;margin-right:auto}
.banner{background:#e3efe7;padding:8px 24px;font-size:14px}main{padding:24px;max-width:960px;margin:auto}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:16px}
.card{background:#fff;border-radius:8px;padding:16px}.card img{width:100%;height:120px}
.price{font-weight:700;color:#1f4d3a}table{border-collapse:collapse;width:100%;background:#fff}
td,th{padding:8px;border-bottom:1px solid #ddd;text-align:left}label{display:block;margin-top:12px}
input{padding:8px;width:100%;max-width:360px}button{margin-top:16px;padding:10px 20px;background:#1f4d3a;color:#fff;border:0;border-radius:6px}"""

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 120"><rect width="200" height="120" rx="12" fill="{bg}"/><text x="100" y="68" font-family="sans-serif" font-size="16" text-anchor="middle" fill="#fff">{label}</text></svg>'
COLORS = {"trail-pack": "#3c7a5a", "bottle": "#4a6f8a", "headlamp": "#555", "mug": "#8a5a3c"}


def money(x: float) -> str:
    return f"${x:,.2f}"


def page(title: str, body: str, depth: int, cfg: dict, extra_head: str = "") -> str:
    up = "../" * depth
    returns_href = f"{up}returns-policy.html" if cfg["faults"] else f"{up}returns.html"  # FAULT B01: dead link
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><style>{CSS}</style>{extra_head}</head>
<body><header><a class="brand" href="{up}index.html">{SHOP}</a><a href="{up}index.html">Shop</a>
<a href="{up}about.html">About</a><a href="{returns_href}">Returns</a><a href="{up}cart.html">Cart</a></header>
<div class="banner">Free shipping on orders over {money(cfg['free_ship'])}</div>
<main>{body}</main></body></html>
"""


def build(name: str, cfg: dict) -> None:
    out = OUT / name
    if out.exists():
        shutil.rmtree(out)
    (out / "product").mkdir(parents=True)
    (out / "img").mkdir()
    (out / "api").mkdir()
    products = PRODUCTS + ([MUG] if cfg["new_mug"] else [])

    for p in PRODUCTS + [MUG]:  # images (the rc fault references a file that is never written)
        (out / "img" / p["img"]).write_text(SVG.format(bg=COLORS[p["slug"]], label=escape(p["name"])))

    def img_tag(p: dict, depth: int) -> str:
        src = p["img"]
        if cfg["faults"] and p["slug"] == "headlamp":
            src = "headlamp-v2.svg"  # FAULT B05: broken image
        alt = "" if (cfg["faults"] and p["slug"] == "bottle") else p["alt"]  # FAULT B06: missing alt
        alt_attr = f' alt="{escape(alt)}"' if alt else ""
        return f'<img src="{"../" * depth}img/{src}"{alt_attr}>'

    # catalog
    cards = "".join(
        f'<div class="card">{img_tag(p, 0)}<h3><a href="product/{p["slug"]}.html">{escape(p["name"])}</a></h3>'
        f'<p class="price">{money(p["price"])}</p></div>' for p in products)
    (out / "index.html").write_text(page(f"{SHOP} | Shop", f"<h1>Shop</h1><div class='grid'>{cards}</div>", 0, cfg))

    # product pages
    for p in products:
        price = p["price"]
        if cfg["faults"] and p["slug"] == "trail-pack":
            price = 54.00  # FAULT B02: product page price disagrees with catalog and API
        body = (f'<h1>{escape(p["name"])}</h1>{img_tag(p, 1)}<p>{escape(p["blurb"])}</p>'
                f'<p class="price">{money(price)}</p><button>Add to cart</button>')
        (out / "product" / f'{p["slug"]}.html').write_text(page(f'{p["name"]} | {SHOP}', body, 1, cfg))

    # cart: 2 x Trail Pack + 1 x Bottle
    lines = [(PRODUCTS[0], 2), (PRODUCTS[1], 1)]
    subtotal = sum(p["price"] * q for p, q in lines)
    shipping = 0.0 if subtotal >= cfg["free_ship"] else 7.50
    total = subtotal + shipping
    if cfg["faults"]:
        total = 112.00  # FAULT B04: total does not equal subtotal + shipping
    rows = "".join(f'<tr><td>{escape(p["name"])}</td><td>{q}</td><td>{money(p["price"])}</td>'
                   f'<td>{money(p["price"] * q)}</td></tr>' for p, q in lines)
    cart = (f'<h1>Your cart</h1><table><tr><th>Item</th><th>Qty</th><th>Price</th><th>Line total</th></tr>{rows}'
            f'<tr><td colspan="3">Subtotal</td><td id="subtotal">{money(subtotal)}</td></tr>'
            f'<tr><td colspan="3">Shipping (free over {money(cfg["free_ship"])})</td><td id="shipping">{money(shipping)}</td></tr>'
            f'<tr><th colspan="3">Total</th><th id="total">{money(total)}</th></tr></table>'
            f'<p><a href="checkout.html">Proceed to checkout</a></p>')
    (out / "cart.html").write_text(page(f"Cart | {SHOP}", cart, 0, cfg))

    # checkout
    email = ('<input id="email" name="email" type="text">' if cfg["faults"]  # FAULT B07: validation removed
             else '<input id="email" name="email" type="email" required>')
    button = "" if cfg["faults"] else '<button type="submit">Place order</button>'  # FAULT B03
    leak = ("\n<!-- payments endpoint: https://staging-payments.internal.example/v1/charge?api_key=DEMO-NOT-A-REAL-KEY -->"
            if cfg["faults"] else "")  # FAULT B10: internal URL + key in page source
    form = (f'<h1>Checkout</h1>{leak}<form action="#" method="post">'
            f'<label for="name">Full name</label><input id="name" name="name" required>'
            f'<label for="email">Email</label>{email}'
            f'<label for="address">Shipping address</label><input id="address" name="address" required>'
            f'<label for="card">Card number</label><input id="card" name="card" inputmode="numeric" required>'
            f'{button}</form>')
    title = "TODO" if cfg["faults"] else f"Checkout | {SHOP}"  # FAULT B09
    (out / "checkout.html").write_text(page(title, form, 0, cfg))

    about_h = "Who we are" if cfg["about_rename"] else "Our story"
    (out / "about.html").write_text(page(f"About | {SHOP}", f"<h1>{about_h}</h1><p>{SHOP} has outfitted day hikers "
                                    "since 2014. We test every product on the trail before it goes on the shelf.</p>", 0, cfg))
    (out / "returns.html").write_text(page(f"Returns | {SHOP}", "<h1>Returns</h1><p>Unused items can be returned "
                                      "within 30 days for a full refund.</p>", 0, cfg))

    api = json.dumps({"currency": "USD", "products": [
        {"slug": p["slug"], "name": p["name"], "price": p["price"]} for p in products]}, indent=2)
    if cfg["faults"]:
        api = api.replace('"price": 35.0\n', '"price": 35.0,\n', 1)  # FAULT B08: trailing comma -> invalid JSON
    (out / "api" / "products.json").write_text(api)

    if name == "rc":
        (out / "RELEASE_NOTES.md").write_text(
            "# Release candidate 2.4.0: release notes\n\nIntended changes in this release:\n\n"
            "1. New product: **Camp Mug** ($12.00), added to the catalog, its own product page and the products API.\n"
            "2. Free-shipping threshold lowered from **$75 to $60** (site banner and cart).\n"
            "3. About page heading renamed from \"Our story\" to **\"Who we are\"**.\n\n"
            "No other user-visible changes are expected.\n")


if __name__ == "__main__":
    build("stable", {"faults": False, "new_mug": False, "free_ship": 75.0, "about_rename": False})
    build("rc", {"faults": True, "new_mug": True, "free_ship": 60.0, "about_rename": True})
    (OUT / "index.html").write_text(
        f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>AI Test Engineer demo</title><style>{CSS}</style></head>"
        "<body><main><h1>AI Test Engineer: demo shop</h1><p>A fictional store built twice for testing an AI QA agent.</p><ul>"
        "<li><a href='stable/index.html'>stable</a>: released, known-good build (baseline)</li>"
        "<li><a href='rc/index.html'>rc</a>: release candidate with 3 intended changes and 10 injected faults</li>"
        "<li><a href='rc/RELEASE_NOTES.md'>release notes</a></li></ul>"
        "<p><a href='https://github.com/simplyfai-tech/ai-test-engineer'>Source and results on GitHub</a></p></main></body></html>")
    (OUT / ".nojekyll").write_text("")
    print("built docs/stable and docs/rc")
