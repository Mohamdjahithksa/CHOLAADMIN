from flask import Flask, request, redirect, url_for, render_template_string, send_file, flash, session, g, abort
import sqlite3
import os, json, secrets, re, shutil, tempfile
from pathlib import Path
from datetime import datetime
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import date
from io import BytesIO
from collections import defaultdict

app = Flask(__name__)
BASE_DIR = Path(__file__).resolve().parent
SECRET_FILE = BASE_DIR / ".chola_secret_key"
def load_secret_key():
    env_key = os.environ.get("CHOLA_SECRET_KEY")
    if env_key:
        return env_key
    try:
        if SECRET_FILE.exists():
            return SECRET_FILE.read_text().strip()
        key = secrets.token_hex(32)
        SECRET_FILE.write_text(key)
        try:
            SECRET_FILE.chmod(0o600)
        except OSError:
            pass
        return key
    except OSError:
        return secrets.token_hex(32)

app.secret_key = load_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("CHOLA_COOKIE_SECURE", "0") == "1",
)
DB = os.environ.get("CHOLA_DB_PATH", str(BASE_DIR / "oil_v2.db"))

def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db

def setup():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS oils (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            size_ml INTEGER NOT NULL,
            UNIQUE(name, size_ml)
        );

        CREATE TABLE IF NOT EXISTS batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            load_date TEXT NOT NULL,
            oil_id INTEGER NOT NULL REFERENCES oils(id),
            vendor TEXT NOT NULL DEFAULT '',
            batch_type TEXT NOT NULL DEFAULT 'LOAD',
            qty_received REAL NOT NULL,
            qty_remaining REAL NOT NULL,
            unit_cost REAL NOT NULL,
            note TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_date TEXT NOT NULL,
            oil_id INTEGER NOT NULL REFERENCES oils(id),
            qty REAL NOT NULL,
            selling_price REAL NOT NULL,
            total_amount REAL NOT NULL,
            total_cost REAL NOT NULL,
            profit REAL NOT NULL,
            customer TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS sale_allocations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
            batch_id INTEGER NOT NULL REFERENCES batches(id),
            qty REAL NOT NULL,
            unit_cost REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cash_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            txn_date TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('COLLECTION','HANDOVER','EXPENSE','OTHER_IN')),
            amount REAL NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            sale_id INTEGER REFERENCES sales(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS owner_vendor_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_date TEXT NOT NULL,
            batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
            vendor TEXT NOT NULL DEFAULT '',
            amount REAL NOT NULL,
            note TEXT NOT NULL DEFAULT ''
        );
        """)
        # Keep the first screen useful even on a brand-new database.
        db.execute("INSERT OR IGNORE INTO oils(name,size_ml) VALUES('COCONUT OIL',1000)")
        db.execute("INSERT OR IGNORE INTO oils(name,size_ml) VALUES('COCONUT OIL',500)")
        db.execute("INSERT OR IGNORE INTO oils(name,size_ml) VALUES('SESAME OIL',1000)")
        db.execute("INSERT OR IGNORE INTO oils(name,size_ml) VALUES('GROUNDNUT OIL',1000)")

setup()

BASE = """
<!doctype html><html lang="en"><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CHOLA MANAGING</title>
<style>
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 50% -15%,#174477 0%,#071d42 48%,#03102a 100%);color:#f5f7fc;font-family:Arial,sans-serif;min-height:100vh}
header{position:relative;background:linear-gradient(120deg,#061735,#0b2c5c 52%,#04132f);color:#f5d77d;padding:18px 15px 20px;text-align:center;border-bottom:3px solid #d6a83d;box-shadow:0 5px 22px #0008}
header:before,header:after{content:"";position:absolute;bottom:-3px;width:25%;height:3px;background:linear-gradient(90deg,transparent,#ffe69a,transparent)}header:before{left:0}header:after{right:0}
header img{width:88px;height:88px;object-fit:cover;border-radius:50%;border:3px solid #e8bd50;padding:3px;background:#071b3c;margin-bottom:5px;box-shadow:0 0 18px #e5b64255}
header h1{margin:0;font-family:Georgia,serif;font-size:clamp(25px,4vw,38px);color:#f5d16a;letter-spacing:1.5px;text-shadow:0 2px 8px #000}header p{margin:6px 0 0;color:#e1e9f8;font-size:12px;letter-spacing:1.2px}
main{max-width:1240px;margin:auto;padding:14px}
.topbar{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:9px 0 14px}.topbar .muted{color:#c6d5eb}
nav{display:flex;justify-content:center;padding:12px 0 16px}nav a{min-width:min(100%,360px);text-align:center;text-decoration:none;background:linear-gradient(135deg,#ffe08a,#c18b20);color:#082047;padding:17px 28px;border:1px solid #fff0b8;border-radius:15px;font-size:20px;font-weight:900;letter-spacing:1px;box-shadow:0 5px 18px #0007,0 0 16px #e4b74355}
.owner-menu{position:relative;display:inline-block}.owner-menu summary{list-style:none;cursor:pointer;border:1px solid #e2b94e;border-radius:12px;padding:10px 15px;color:#f8d979;background:#071b3c;font-weight:bold}.owner-menu summary::-webkit-details-marker{display:none}.owner-menu .menuitems{position:absolute;right:0;top:calc(100% + 8px);z-index:20;min-width:225px;padding:8px;background:#061733;border:1px solid #e1b64a;border-radius:13px;box-shadow:0 10px 28px #000b}.owner-menu .menuitems a{display:block;padding:11px 12px;color:#f5f7fc;text-decoration:none;border-radius:8px;font-size:14px}.owner-menu .menuitems a:hover{background:#123866;color:#ffdc75}
.card{background:linear-gradient(145deg,#103568dd,#071c3c);padding:17px;margin:13px 0;border:1px solid #bd963f;border-radius:17px;box-shadow:0 7px 22px #0005}
h2{font-size:19px;margin:0 0 12px;color:#f3d276}h3{font-size:16px;margin:0 0 10px;color:#f3d276}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.metric{background:linear-gradient(145deg,#17477e,#0b2852);border:1px solid #6da3df;border-radius:13px;padding:13px;box-shadow:inset 0 1px #ffffff22}.metric small{display:block;color:#d2e2f8;font-size:12px}.metric b{display:block;font-size:21px;margin-top:5px;color:#ffdc78}
label{display:block;font-size:13px;font-weight:bold;margin:8px 0 3px}input,select,textarea,button{width:100%;padding:11px;border:1px solid #9a7a39;border-radius:9px;font-size:15px;background:#071a35;color:#f3f6fb}textarea{min-height:65px}button,.btn{background:linear-gradient(135deg,#ffe18a,#c18a20);color:#092047;border:0;font-weight:bold;cursor:pointer;text-decoration:none;display:inline-block;text-align:center;padding:11px;border-radius:9px}.btn.secondary{background:#174477;color:#f6d77b;border:1px solid #b58b35}.btn.danger,button.danger{background:#a83232;color:#fff}
table{width:100%;border-collapse:collapse;font-size:13px;min-width:580px}th,td{border-bottom:1px solid #314b70;padding:9px 7px;text-align:left;vertical-align:top}th{background:#174477;color:#ffdc78}.tablewrap{overflow-x:auto}.muted{color:#b9cbe1;font-size:12px}.profit{color:#f4d36f;font-weight:bold}.loss{color:#ff8c8c;font-weight:bold}.flash{background:#302710;border:1px solid #d0a73e;color:#ffe7a1;padding:10px;border-radius:9px;margin:10px 0}.actions{display:flex;gap:6px;flex-wrap:wrap}.actions form{flex:1;min-width:90px}.actions button{padding:8px;font-size:12px}
.report-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.report-tile{display:flex;align-items:center;justify-content:center;gap:10px;min-height:82px;padding:14px;text-align:center;text-decoration:none;color:#f7f8fc;background:linear-gradient(145deg,#174477,#061b3c);border:1px solid #d6a83d;border-radius:13px;font-weight:bold;box-shadow:inset 0 1px #fff2,0 4px 12px #0005}.report-tile .ico{font-size:25px;color:#f5c94f}.report-title{font-size:22px;font-weight:900;color:#f5d16a;text-align:center;margin:4px 0 16px}.report-sub{color:#dbe8fa;text-align:center;margin:-8px 0 18px;font-size:13px}
@media(max-width:760px){main{padding:10px}.report-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.report-tile{min-height:74px;font-size:13px;padding:10px}.owner-menu .menuitems{right:0}.topbar{align-items:flex-start}}
@media(min-width:650px){.grid{grid-template-columns:repeat(4,minmax(0,1fr))}}
</style></head><body>
<header><img src="/static/chola-logo.jpg" alt="CHOLA" onerror="this.style.display='none'"><h1>CHOLA MANAGING</h1><p>ROYAL BLUE & GOLD · OIL MANAGEMENT SYSTEM</p></header>
<main>
<div class="topbar"><span class="muted">Signed in: {{current_user["username"]}} · {{current_user["role"]|upper}}</span><div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
{% if current_user["role"] == "owner" %}<details class="owner-menu"><summary>⚙ OWNER ▾</summary><div class="menuitems"><a href="{{url_for('staff_page')}}">👥 Staff Accounts</a><a href="{{url_for('activity_page')}}">📋 Activity Log</a><a href="{{url_for('backup_database')}}">▤ Database Backup</a><a href="{{url_for('restore_database')}}">↻ Restore Database</a><a href="{{url_for('change_password')}}">🔒 Change Password</a></div></details>{% endif %}
<form method="post" action="{{url_for('logout')}}" style="margin:0"><input type="hidden" name="_csrf_token" value="{{session.get('_csrf_token', '')}}"><button style="width:auto;padding:9px 14px">Logout</button></form></div></div>
<nav>{% if can('report') %}<a href="{{url_for('oil_report_page')}}">💧 OIL REPORT</a>{% endif %}</nav>
{% with messages=get_flashed_messages() %}{% for m in messages %}<div class="flash">{{m}}</div>{% endfor %}{% endwith %}
{{content|safe}}
</main></body></html>
"""

def page(content, **context):
    rendered = render_template_string(content, **context)
    token = session.get("_csrf_token") or secrets.token_urlsafe(32)
    session["_csrf_token"] = token
    hidden = '<input type="hidden" name="_csrf_token" value="' + token + '">'
    def add_csrf(match):
        attrs = match.group(1)
        if re.search(r"""method\s*=\s*["\']post["\']""", attrs, re.I):
            return match.group(0) + hidden
        return match.group(0)
    rendered = re.sub(r"<form\b([^>]*)>", add_csrf, rendered, flags=re.I)
    return render_template_string(BASE, content=rendered)

def money(v):
    return round(float(v or 0), 2)

@app.route("/")
def home():
    day=request.args.get("day",date.today().isoformat())
    with connect() as db:
        stock=db.execute("""
            SELECT o.id,o.name,o.size_ml,
              COALESCE((SELECT SUM(b.qty_received) FROM batches b WHERE b.oil_id=o.id AND b.load_date<=?),0)
              - COALESCE((SELECT SUM(s.qty) FROM sales s WHERE s.oil_id=o.id AND s.sale_date<=?),0) qty
            FROM oils o ORDER BY o.name,o.size_ml DESC
        """,(day,day)).fetchall()
        totals=db.execute("""SELECT COALESCE(SUM(total_amount),0) sales,
                   COALESCE(SUM(total_cost),0) cost,COALESCE(SUM(profit),0) profit,
                   COUNT(*) sale_count FROM sales WHERE sale_date=?""",(day,)).fetchone()
        cash=db.execute("""SELECT COALESCE(SUM(CASE WHEN kind IN ('COLLECTION','OTHER_IN') THEN amount
                                     WHEN kind IN ('HANDOVER','EXPENSE') THEN -amount ELSE 0 END),0)
                           FROM cash_transactions WHERE txn_date<=?""",(day,)).fetchone()[0]
        collected=db.execute("SELECT COALESCE(SUM(amount),0) FROM cash_transactions WHERE kind='COLLECTION' AND txn_date=?",(day,)).fetchone()[0]
        handed=db.execute("SELECT COALESCE(SUM(amount),0) FROM cash_transactions WHERE kind='HANDOVER' AND txn_date=?",(day,)).fetchone()[0]
        owner_vendor=db.execute("SELECT COALESCE(SUM(amount),0) FROM owner_vendor_payments WHERE payment_date=?",(day,)).fetchone()[0]
        recent=db.execute("""SELECT s.*,o.name oil,o.size_ml FROM sales s JOIN oils o ON o.id=s.oil_id
                             WHERE s.sale_date=? ORDER BY s.id DESC LIMIT 8""",(day,)).fetchall()
    content = """
    <div class="card"><h2>Business Dashboard</h2>
      <form method="get"><label>Dashboard Date</label><input type="date" name="day" value="{{day}}"><button>Show Selected Date</button></form>
      <p class="muted">Sales, profit, collection and handover are for the selected date. Cash in hand and stock are calculated up to that date.</p>
      <div class="grid">
        <div class="metric"><small>Total Sales</small><b>{{'%.2f'|format(t.sales)}} SAR</b></div>
        <div class="metric"><small>Business Profit</small><b>{{'%.2f'|format(t.profit)}} SAR</b></div>
        <div class="metric"><small>Cash Collected</small><b>{{'%.2f'|format(collected)}} SAR</b></div>
        <div class="metric"><small>Cash in Hand (up to date)</small><b>{{'%.2f'|format(cash)}} SAR</b></div>
        <div class="metric"><small>Owner Handover</small><b>{{'%.2f'|format(handed)}} SAR</b></div>
        <div class="metric"><small>Owner Paid Vendor</small><b>{{'%.2f'|format(owner_vendor)}} SAR</b></div>
        <div class="metric"><small>Cost of Sold Oil</small><b>{{'%.2f'|format(t.cost)}} SAR</b></div>
        <div class="metric"><small>Sales Entries</small><b>{{t.sale_count}}</b></div>
      </div>
      <p class="muted">Profit is a report figure only. The full customer collection is handed to the Owner; profit is not held back as cash.</p>
    </div>
    <div class="card"><h2>Stock as of {{day}}</h2><div class="tablewrap"><table><tr><th>Oil</th><th>Pack</th><th>In Hand</th><th>Litres</th></tr>
    {% for s in stock %}<tr><td>{{s.name}}</td><td>{{s.size_ml}} ML</td><td>{{'%.2f'|format(s.qty)}} PCS</td><td>{{'%.2f'|format(s.qty*s.size_ml/1000)}}</td></tr>{% endfor %}
    </table></div></div>
    <div class="card"><h2>Sales on {{day}}</h2><div class="tablewrap"><table><tr><th>Date</th><th>Oil</th><th>Qty</th><th>Sales</th><th>FIFO Cost</th><th>Profit</th></tr>
    {% for s in recent %}<tr><td>{{s.sale_date}}</td><td>{{s.oil}} {{s.size_ml}}ML</td><td>{{s.qty}}</td><td>{{'%.2f'|format(s.total_amount)}}</td><td>{{'%.2f'|format(s.total_cost)}}</td><td class="profit">{{'%.2f'|format(s.profit)}}</td></tr>{% else %}<tr><td colspan="6">No sales on this date</td></tr>{% endfor %}
    </table></div></div>
    """
    return page(content,t=totals,stock=stock,collected=collected,handed=handed,
                cash=cash,owner_vendor=owner_vendor,recent=recent,day=day)

def get_oils():
    with connect() as db:
        return db.execute("SELECT * FROM oils ORDER BY name,size_ml DESC").fetchall()

@app.route("/oil/add", methods=["POST"])
def add_oil():
    name=request.form.get("name","").strip().upper()
    size=int(request.form.get("size_ml","1000"))
    if not name or size <= 0 or size > 50000:
        flash("Enter a valid oil name and pack size in ML.")
    else:
        try:
            with connect() as db:
                db.execute("INSERT INTO oils(name,size_ml) VALUES(?,?)",(name,size))
            flash("Oil variety added.")
        except sqlite3.IntegrityError:
            flash("This oil and pack size already exists.")
    return redirect(url_for("stock_page"))

@app.route("/load", methods=["GET","POST"])
def load_page():
    if request.method=="POST":
        oil_id=int(request.form["oil_id"]); qty=float(request.form["qty"])
        unit_cost=float(request.form["unit_cost"]); vendor=request.form.get("vendor","").strip()
        load_date=request.form["load_date"]; note=request.form.get("note","").strip()
        batch_type=request.form.get("batch_type","LOAD")
        if batch_type not in ("LOAD","OPENING"):
            batch_type="LOAD"
        if qty<=0 or unit_cost<0:
            flash("Quantity must be above zero and cost cannot be negative.")
            return redirect(url_for("load_page"))
        with connect() as db:
            cur=db.execute("""INSERT INTO batches(load_date,oil_id,vendor,batch_type,qty_received,qty_remaining,unit_cost,note)
                              VALUES(?,?,?,?,?,?,?,?)""",
                           (load_date,oil_id,vendor,batch_type,qty,qty,unit_cost,note))
            batch_id=cur.lastrowid
            if batch_type == "LOAD":
                db.execute("""INSERT INTO owner_vendor_payments(payment_date,batch_id,vendor,amount,note)
                              VALUES(?,?,?,?,?)""",(load_date,batch_id,vendor,money(qty*unit_cost),"Owner paid vendor directly"))
        flash("Opening stock saved." if batch_type == "OPENING" else "Vendor load saved. Stock increased and Owner's direct vendor payment recorded.")
        return redirect(url_for("home"))
    content="""<div class="card"><h2>Vendor Load / New Stock</h2>
    <p class="muted">Each load keeps its own purchase rate. Choose Opening Stock to enter stock already on hand; this will not create a new Owner vendor payment. New Vendor Load records the Owner's direct vendor payment separately.</p>
    <form method="post">
    <label>Date</label><input type="date" name="load_date" value="{{today}}" required>
    <label>Entry Type</label><select name="batch_type"><option value="LOAD">New Vendor Load</option><option value="OPENING">Opening Stock (existing stock)</option></select>
    <label>Oil / Pack Size</label><select name="oil_id">{% for o in oils %}<option value="{{o.id}}">{{o.name}} · {{o.size_ml}} ML</option>{% endfor %}</select>
    <label>Quantity (PCS)</label><input type="number" name="qty" step="0.01" min="0.01" required>
    <label>Vendor Purchase Rate (SAR / PCS)</label><input type="number" name="unit_cost" step="0.01" min="0" required>
    <label>Vendor Name</label><input name="vendor" placeholder="Vendor name">
    <label>Note</label><textarea name="note"></textarea><button>Save Vendor Load</button></form></div>"""
    return page(content,oils=get_oils(),today=date.today().isoformat())

def fifo_cost(db, oil_id, qty, sale_date):
    remaining=qty; cost=0.0; allocations=[]
    batches=db.execute("""SELECT id,qty_remaining,unit_cost FROM batches
                          WHERE oil_id=? AND qty_remaining>0 AND load_date<=?
                          ORDER BY load_date,id""",(oil_id,sale_date)).fetchall()
    for b in batches:
        if remaining<=0: break
        take=min(remaining,float(b["qty_remaining"]))
        cost += take*float(b["unit_cost"])
        allocations.append((b["id"],take,float(b["unit_cost"])))
        remaining -= take
    if remaining>0.0000001:
        raise ValueError("Not enough stock in FIFO batches. Check stock before saving the sale.")
    for batch_id,take,unit_cost in allocations:
        db.execute("UPDATE batches SET qty_remaining=qty_remaining-? WHERE id=?",(take,batch_id))
    return money(cost),allocations

def restore_sale_allocations(db, sale_id):
    allocs=db.execute("SELECT batch_id,qty FROM sale_allocations WHERE sale_id=?",(sale_id,)).fetchall()
    for a in allocs:
        db.execute("UPDATE batches SET qty_remaining=qty_remaining+? WHERE id=?",(a["qty"],a["batch_id"]))
    db.execute("DELETE FROM sale_allocations WHERE sale_id=?",(sale_id,))

@app.route("/sale", methods=["GET","POST"])
def sale_page():
    if request.method=="POST":
        sale_date=request.form["sale_date"]; oil_id=int(request.form["oil_id"])
        qty=float(request.form["qty"]); price=float(request.form["selling_price"])
        customer=request.form.get("customer","").strip(); note=request.form.get("note","").strip()
        if qty<=0 or price<0:
            flash("Quantity must be above zero and selling price cannot be negative.")
            return redirect(url_for("sale_page"))
        with connect() as db:
            try:
                total=money(qty*price)
                cost,allocations=fifo_cost(db,oil_id,qty,sale_date)
                profit=money(total-cost)
                cur=db.execute("""INSERT INTO sales(sale_date,oil_id,qty,selling_price,total_amount,total_cost,profit,customer,note)
                                  VALUES(?,?,?,?,?,?,?,?,?)""",
                               (sale_date,oil_id,qty,price,total,cost,profit,customer,note))
                sale_id=cur.lastrowid
                for batch_id,take,unit_cost in allocations:
                    db.execute("INSERT INTO sale_allocations(sale_id,batch_id,qty,unit_cost) VALUES(?,?,?,?)",
                               (sale_id,batch_id,take,unit_cost))
                db.execute("""INSERT INTO cash_transactions(txn_date,kind,amount,note,sale_id)
                              VALUES(?,'COLLECTION',?,?,?)""",(sale_date,total,"Customer sale collection",sale_id))
            except ValueError as e:
                flash(str(e))
                return redirect(url_for("sale_page"))
        flash("Sale saved. FIFO stock reduced, collection recorded, and profit calculated.")
        return redirect(url_for("home"))
    content="""<div class="card"><h2>Oil Sales</h2>
    <p class="muted">Enter the selling price per PCS. The app calculates total sales, FIFO purchase cost and business profit automatically. Full collection is recorded as cash received.</p>
    <form method="post"><label>Sale Date</label><input type="date" name="sale_date" value="{{today}}" required>
    <label>Oil / Pack Size</label><select name="oil_id">{% for o in oils %}<option value="{{o.id}}">{{o.name}} · {{o.size_ml}} ML</option>{% endfor %}</select>
    <label>Quantity Sold (PCS)</label><input type="number" name="qty" step="0.01" min="0.01" required>
    <label>Selling Price (SAR / PCS)</label><input type="number" name="selling_price" step="0.01" min="0" required>
    <label>Customer</label><input name="customer">
    <label>Note</label><textarea name="note"></textarea><button>Save Sale</button></form></div>"""
    return page(content,oils=get_oils(),today=date.today().isoformat())

@app.route("/handover", methods=["GET","POST"])
def handover_page():
    if request.method=="POST":
        amount=float(request.form["amount"]); txn_date=request.form["txn_date"]
        if amount<=0:
            flash("Handover amount must be above zero.")
            return redirect(url_for("handover_page"))
        with connect() as db:
            balance=db.execute("""SELECT COALESCE(SUM(CASE WHEN kind IN ('COLLECTION','OTHER_IN') THEN amount
                                                            WHEN kind IN ('HANDOVER','EXPENSE') THEN -amount END),0)
                                  FROM cash_transactions""").fetchone()[0]
            if amount>balance+0.0001:
                flash("Handover cannot exceed cash currently in hand.")
                return redirect(url_for("handover_page"))
            db.execute("INSERT INTO cash_transactions(txn_date,kind,amount,note) VALUES(?,'HANDOVER',?,'Cash handed to Owner')",
                       (txn_date,amount))
        flash("Owner handover saved.")
        return redirect(url_for("home"))
    content="""<div class="card"><h2>Owner Handover</h2>
    <p class="muted">Record the full or partial amount physically handed to the Owner. This reduces cash in hand, not the profit report.</p>
    <form method="post"><label>Date</label><input type="date" name="txn_date" value="{{today}}" required>
    <label>Amount handed over (SAR)</label><input type="number" name="amount" step="0.01" min="0.01" required>
    <button>Save Owner Handover</button></form></div>"""
    return page(content,today=date.today().isoformat())

@app.route("/stock")
def stock_page():
    with connect() as db:
        stock=db.execute("""SELECT o.id,o.name,o.size_ml,COALESCE(SUM(b.qty_remaining),0) qty
                            FROM oils o LEFT JOIN batches b ON b.oil_id=o.id
                            GROUP BY o.id ORDER BY o.name,o.size_ml DESC""").fetchall()
        batches=db.execute("""SELECT b.*,o.name oil,o.size_ml FROM batches b JOIN oils o ON o.id=b.oil_id
                              ORDER BY b.load_date DESC,b.id DESC LIMIT 30""").fetchall()
    content="""<div class="card"><h2>Oil Stock</h2><div class="tablewrap"><table>
    <tr><th>Oil</th><th>Pack</th><th>Closing Stock</th><th>Litres</th></tr>
    {% for s in stock %}<tr><td>{{s.name}}</td><td>{{s.size_ml}} ML</td><td>{{'%.2f'|format(s.qty)}} PCS</td><td>{{'%.2f'|format(s.qty*s.size_ml/1000)}}</td></tr>{% endfor %}
    </table></div></div>
    <div class="card"><h2>Add Oil Variety</h2><form method="post" action="{{url_for('add_oil')}}">
    <label>Oil Name</label><input name="name" required><label>Pack Size (ML)</label><input type="number" name="size_ml" min="1" max="50000" step="1" placeholder="Example: 750" required>
    <button>Add Oil</button></form></div>
    <div class="card"><h2>Recent Vendor Loads / FIFO Batches</h2><div class="tablewrap"><table>
    <tr><th>Date</th><th>Type</th><th>Oil</th><th>Qty Received</th><th>Qty Left</th><th>Rate / PCS</th><th>Vendor</th></tr>
    {% for b in batches %}<tr><td>{{b.load_date}}</td><td>{{b.batch_type}}</td><td>{{b.oil}} {{b.size_ml}}ML</td><td>{{b.qty_received}}</td><td>{{b.qty_remaining}}</td><td>{{'%.2f'|format(b.unit_cost)}}</td><td>{{b.vendor}}</td></tr>{% endfor %}
    </table></div></div>"""
    return page(content,stock=stock,batches=batches)

@app.route("/report")
def report_page():
    day=request.args.get("day",date.today().isoformat())
    with connect() as db:
        oils=db.execute("SELECT * FROM oils ORDER BY name,size_ml DESC").fetchall()
        rows=[]
        for o in oils:
            opening=db.execute("""SELECT COALESCE(SUM(qty_received),0) FROM batches
                                  WHERE oil_id=? AND load_date<?""",(o["id"],day)).fetchone()[0]
            sold_before=db.execute("""SELECT COALESCE(SUM(qty),0) FROM sales
                                      WHERE oil_id=? AND sale_date<?""",(o["id"],day)).fetchone()[0]
            loaded=db.execute("SELECT COALESCE(SUM(qty_received),0) FROM batches WHERE oil_id=? AND load_date=?",(o["id"],day)).fetchone()[0]
            sold=db.execute("SELECT COALESCE(SUM(qty),0) FROM sales WHERE oil_id=? AND sale_date=?",(o["id"],day)).fetchone()[0]
            rows.append({"name":o["name"],"size":o["size_ml"],"opening":money(opening-sold_before),
                         "loaded":money(loaded),"sold":money(sold),"closing":money(opening-sold_before+loaded-sold)})
        day_sales=db.execute("SELECT COALESCE(SUM(total_amount),0),COALESCE(SUM(total_cost),0),COALESCE(SUM(profit),0) FROM sales WHERE sale_date=?",(day,)).fetchone()
        cash_in=db.execute("SELECT COALESCE(SUM(amount),0) FROM cash_transactions WHERE txn_date=? AND kind='COLLECTION'",(day,)).fetchone()[0]
        handover=db.execute("SELECT COALESCE(SUM(amount),0) FROM cash_transactions WHERE txn_date=? AND kind='HANDOVER'",(day,)).fetchone()[0]
        cash_balance=db.execute("""SELECT COALESCE(SUM(CASE WHEN kind IN ('COLLECTION','OTHER_IN') THEN amount
                                                           WHEN kind IN ('HANDOVER','EXPENSE') THEN -amount END),0)
                                   FROM cash_transactions WHERE txn_date<=?""",(day,)).fetchone()[0]
    content="""<div class="card"><h2>Daily Closing Report</h2><form><label>Select Date</label><input type="date" name="day" value="{{day}}"><button>View Report</button></form></div>
    <div class="card"><h3>Opening / Load / Sales / Closing Stock</h3><div class="tablewrap"><table>
    <tr><th>Oil</th><th>Size</th><th>Opening</th><th>Load</th><th>Sales</th><th>Closing</th></tr>
    {% for r in rows %}<tr><td>{{r.name}}</td><td>{{r.size}}ML</td><td>{{r.opening}}</td><td>{{r.loaded}}</td><td>{{r.sold}}</td><td><b>{{r.closing}}</b></td></tr>{% endfor %}
    </table></div></div>
    <div class="card"><h3>Today's Financial Summary</h3>
    <p>Sales: <b>{{'%.2f'|format(fin[0])}} SAR</b></p><p>FIFO Cost: <b>{{'%.2f'|format(fin[1])}} SAR</b></p>
    <p>Business Profit: <b class="profit">{{'%.2f'|format(fin[2])}} SAR</b></p>
    <p>Cash Collection: {{'%.2f'|format(cash_in)}} SAR</p><p>Owner Handover: {{'%.2f'|format(handover)}} SAR</p>
    <p>Cash in Hand (up to selected date): <b>{{'%.2f'|format(cash_balance)}} SAR</b></p></div>"""
    return page(content,day=day,rows=rows,fin=day_sales,cash_in=cash_in,handover=handover,cash_balance=cash_balance)


@app.route("/oil-report")
def oil_report_page():
    day=request.args.get("day",date.today().isoformat())
    month=day[:7]
    with connect() as db:
        oils=db.execute("SELECT * FROM oils ORDER BY name,size_ml DESC").fetchall()
        stock_rows=[]
        for o in oils:
            opening=db.execute("SELECT COALESCE(SUM(qty_received),0) FROM batches WHERE oil_id=? AND load_date<?",(o["id"],day)).fetchone()[0] - db.execute("SELECT COALESCE(SUM(qty),0) FROM sales WHERE oil_id=? AND sale_date<?",(o["id"],day)).fetchone()[0]
            loaded=db.execute("SELECT COALESCE(SUM(qty_received),0) FROM batches WHERE oil_id=? AND load_date=?",(o["id"],day)).fetchone()[0]
            sold=db.execute("SELECT COALESCE(SUM(qty),0) FROM sales WHERE oil_id=? AND sale_date=?",(o["id"],day)).fetchone()[0]
            remaining=db.execute("SELECT COALESCE(SUM(qty_remaining),0) FROM batches WHERE oil_id=?",(o["id"],)).fetchone()[0]
            stock_rows.append({"name":o["name"],"size":o["size_ml"],"opening":money(opening),"loaded":money(loaded),"sold":money(sold),"closing":money(opening+loaded-sold),"remaining":money(remaining)})
        loads=db.execute("SELECT b.*,o.name oil,o.size_ml FROM batches b JOIN oils o ON o.id=b.oil_id WHERE b.load_date=? ORDER BY b.id DESC",(day,)).fetchall()
        sales=db.execute("SELECT s.*,o.name oil,o.size_ml FROM sales s JOIN oils o ON o.id=s.oil_id WHERE s.sale_date=? ORDER BY s.id DESC",(day,)).fetchall()
        month_sales=db.execute("SELECT COALESCE(SUM(total_amount),0),COALESCE(SUM(total_cost),0),COALESCE(SUM(profit),0),COUNT(*) FROM sales WHERE substr(sale_date,1,7)=?",(month,)).fetchone()
        day_fin=db.execute("SELECT COALESCE(SUM(total_amount),0),COALESCE(SUM(total_cost),0),COALESCE(SUM(profit),0) FROM sales WHERE sale_date=?",(day,)).fetchone()
        vendor_rows=db.execute("SELECT vendor,COUNT(*) loads,COALESCE(SUM(qty_received),0) qty,COALESCE(SUM(qty_received*unit_cost),0) value FROM batches WHERE load_date=? GROUP BY vendor ORDER BY vendor",(day,)).fetchall()
        cash=db.execute("SELECT COALESCE(SUM(CASE WHEN kind IN ('COLLECTION','OTHER_IN') THEN amount WHEN kind IN ('HANDOVER','EXPENSE') THEN -amount ELSE 0 END),0) FROM cash_transactions WHERE txn_date<=?",(day,)).fetchone()[0]
        collected=db.execute("SELECT COALESCE(SUM(amount),0) FROM cash_transactions WHERE txn_date=? AND kind='COLLECTION'",(day,)).fetchone()[0]
        handed=db.execute("SELECT COALESCE(SUM(amount),0) FROM cash_transactions WHERE txn_date=? AND kind='HANDOVER'",(day,)).fetchone()[0]
        owner_paid=db.execute("SELECT COALESCE(SUM(amount),0) FROM owner_vendor_payments WHERE payment_date=?",(day,)).fetchone()[0]
    report_items = [
        ("📊", "Dashboard", "home", "dashboard"),
        ("🚚", "Vendor Load / Purchase", "load_page", "load"),
        ("🛒", "Oil Sales", "sale_page", "sales"),
        ("📦", "Stock Management", "stock_page", "stock"),
        ("🤝", "Owner Handover", "handover_page", "handover"),
        ("↔️", "Opening & Closing Stock", "report_page", "report"),
        ("📚", "Remaining Stock", "stock_page", "stock"),
        ("📈", "Oil-wise Report", "report_page", "report"),
        ("👥", "Vendor-wise Report", "load_page", "load"),
        ("🗓️", "Daily Report", "report_page", "report"),
        ("📅", "Monthly Report", "report_page", "report"),
        ("◔", "Profit & Loss", "report_page", "report"),
        ("🕘", "Complete Oil History", "history_page", "history"),
        ("📗", "Excel Export", "export_xlsx", "export"),
    ]
    visible_items = [(icon, label, endpoint) for icon, label, endpoint, permission in report_items if user_can(g.current_user, permission)]
    content = """<div class='card'>
      <div class='report-title'>💧 OIL REPORT</div>
      <div class='report-sub'>ALL OIL OPERATIONS & REPORTS</div>
      <div class='report-grid'>
      {% for icon,label,endpoint in items %}<a class='report-tile' href='{{url_for(endpoint)}}'><span class='ico'>{{icon}}</span><span>{{label}}</span></a>{% endfor %}
      </div>
      </div>"""
    return page(content,items=visible_items)


@app.route("/history")
def history_page():
    with connect() as db:
        sales=db.execute("""SELECT s.*,o.name oil,o.size_ml FROM sales s JOIN oils o ON o.id=s.oil_id ORDER BY s.id DESC LIMIT 100""").fetchall()
        loads=db.execute("""SELECT b.*,o.name oil,o.size_ml FROM batches b JOIN oils o ON o.id=b.oil_id ORDER BY b.id DESC LIMIT 100""").fetchall()
        cash=db.execute("SELECT * FROM cash_transactions ORDER BY id DESC LIMIT 100").fetchall()
    content="""<div class="card"><h2>Sales History</h2><div class="tablewrap"><table>
    <tr><th>Date</th><th>Oil</th><th>Qty</th><th>Sales</th><th>Cost</th><th>Profit</th><th>Action</th></tr>
    {% for s in sales %}<tr><td>{{s.sale_date}}</td><td>{{s.oil}} {{s.size_ml}}ML</td><td>{{s.qty}}</td><td>{{s.total_amount}}</td><td>{{s.total_cost}}</td><td>{{s.profit}}</td>
    <td><div class="actions"><a class="btn secondary" href="{{url_for('edit_sale',sale_id=s.id)}}">Edit</a><form method="post" action="{{url_for('delete_sale',sale_id=s.id)}}" onsubmit="return confirm('Delete this sale? Cash and stock allocations will be reversed.')"><button class="danger">Delete</button></form></div></td></tr>{% endfor %}
    </table></div><p class="muted">Edit or delete a sale; stock FIFO allocations and linked cash collection are recalculated.</p></div>
    <div class="card"><h2>Vendor Load History</h2><div class="tablewrap"><table>
    <tr><th>Date</th><th>Type</th><th>Oil</th><th>Qty</th><th>Rate</th><th>Qty Left</th><th>Vendor</th><th>Action</th></tr>
    {% for b in loads %}<tr><td>{{b.load_date}}</td><td>{{b.batch_type}}</td><td>{{b.oil}} {{b.size_ml}}ML</td><td>{{b.qty_received}}</td><td>{{b.unit_cost}}</td><td>{{b.qty_remaining}}</td><td>{{b.vendor}}</td>
    <td><div class="actions"><a class="btn secondary" href="{{url_for('edit_load',batch_id=b.id)}}">Edit</a><form method="post" action="{{url_for('delete_load',batch_id=b.id)}}" onsubmit="return confirm('Delete this load? Only unused batches can be deleted.')"><button class="danger">Delete</button></form></div></td></tr>{% endfor %}
    </table></div><p class="muted">Loads can be edited or deleted only while none of their quantity has been sold. This protects FIFO history.</p></div>
    <div class="card"><h2>Cash History</h2><div class="tablewrap"><table><tr><th>Date</th><th>Type</th><th>Amount</th><th>Note</th><th>Action</th></tr>
    {% for c in cash %}<tr><td>{{c.txn_date}}</td><td>{{c.kind}}</td><td>{{c.amount}}</td><td>{{c.note}}</td><td>{% if c.kind=='HANDOVER' %}<div class="actions"><a class="btn secondary" href="{{url_for('edit_handover',txn_id=c.id)}}">Edit</a><form method="post" action="{{url_for('delete_handover',txn_id=c.id)}}" onsubmit="return confirm('Delete this Owner Handover? Cash balance will be recalculated.')"><button class="danger">Delete</button></form></div>{% else %}<span class="muted">—</span>{% endif %}</td></tr>{% endfor %}</table></div></div>"""
    return page(content,sales=sales,loads=loads,cash=cash)

@app.route("/handover/<int:txn_id>/edit", methods=["GET","POST"])
def edit_handover(txn_id):
    with connect() as db:
        txn=db.execute("SELECT * FROM cash_transactions WHERE id=? AND kind='HANDOVER'",(txn_id,)).fetchone()
        if not txn:
            flash("Owner handover not found.")
            return redirect(url_for("history_page"))
        if request.method=="POST":
            amount=float(request.form["amount"]); txn_date=request.form["txn_date"]
            if amount<=0:
                flash("Amount must be above zero.")
                return redirect(url_for("edit_handover",txn_id=txn_id))
            balance=db.execute("""SELECT COALESCE(SUM(CASE WHEN kind IN ('COLLECTION','OTHER_IN') THEN amount
                                           WHEN kind IN ('HANDOVER','EXPENSE') THEN -amount END),0)
                                  FROM cash_transactions WHERE id<>?""",(txn_id,)).fetchone()[0]
            if amount>balance+0.0001:
                flash("Handover cannot exceed available cash after excluding this entry.")
                return redirect(url_for("edit_handover",txn_id=txn_id))
            db.execute("UPDATE cash_transactions SET txn_date=?,amount=? WHERE id=?",(txn_date,amount,txn_id))
            flash("Owner handover updated. Cash balance recalculated.")
            return redirect(url_for("history_page"))
    content="""<div class="card"><h2>Edit Owner Handover</h2><form method="post">
    <label>Date</label><input type="date" name="txn_date" value="{{txn.txn_date}}" required>
    <label>Amount (SAR)</label><input type="number" name="amount" min="0.01" step="0.01" value="{{txn.amount}}" required>
    <button>Update Handover</button></form></div>"""
    return page(content,txn=txn)

@app.route("/handover/<int:txn_id>/delete", methods=["POST"])
def delete_handover(txn_id):
    with connect() as db:
        txn=db.execute("SELECT id FROM cash_transactions WHERE id=? AND kind='HANDOVER'",(txn_id,)).fetchone()
        if txn:
            db.execute("DELETE FROM cash_transactions WHERE id=?",(txn_id,))
            flash("Owner handover deleted. Cash balance recalculated.")
        else:
            flash("Owner handover not found.")
    return redirect(url_for("history_page"))


@app.route("/load/<int:batch_id>/edit", methods=["GET","POST"])
def edit_load(batch_id):
    with connect() as db:
        b=db.execute("SELECT * FROM batches WHERE id=?",(batch_id,)).fetchone()
        if not b:
            flash("Load not found."); return redirect(url_for("history_page"))
        used=float(b["qty_received"])-float(b["qty_remaining"])
        if used>0.0001:
            flash("This load has already been partly sold. Delete its related sales first before editing the load.")
            return redirect(url_for("history_page"))
        if request.method=="POST":
            load_date=request.form["load_date"]; oil_id=int(request.form["oil_id"])
            qty=float(request.form["qty"]); unit_cost=float(request.form["unit_cost"])
            vendor=request.form.get("vendor","").strip(); note=request.form.get("note","").strip()
            if qty<=0 or unit_cost<0:
                flash("Quantity must be above zero and cost cannot be negative.")
                return redirect(url_for("edit_load",batch_id=batch_id))
            db.execute("UPDATE batches SET load_date=?,oil_id=?,vendor=?,qty_received=?,qty_remaining=?,unit_cost=?,note=? WHERE id=?",
                       (load_date,oil_id,vendor,qty,qty,unit_cost,note,batch_id))
            if b["batch_type"]=="LOAD":
                db.execute("UPDATE owner_vendor_payments SET payment_date=?,vendor=?,amount=?,note=? WHERE batch_id=?",
                           (load_date,vendor,money(qty*unit_cost),"Owner paid vendor directly",batch_id))
            flash("Vendor load updated."); return redirect(url_for("history_page"))
    content="""<div class='card'><h2>Edit Vendor Load / Opening Stock</h2><form method='post'>
    <label>Date</label><input type='date' name='load_date' value='{{b.load_date}}' required>
    <label>Oil / Pack</label><select name='oil_id'>{% for o in oils %}<option value='{{o.id}}' {% if o.id==b.oil_id %}selected{% endif %}>{{o.name}} · {{o.size_ml}} ML</option>{% endfor %}</select>
    <label>Quantity (PCS)</label><input type='number' name='qty' step='0.01' min='0.01' value='{{b.qty_received}}' required>
    <label>Purchase Rate (SAR / PCS)</label><input type='number' name='unit_cost' step='0.01' min='0' value='{{b.unit_cost}}' required>
    <label>Vendor</label><input name='vendor' value='{{b.vendor}}'><label>Note</label><textarea name='note'>{{b.note}}</textarea><button>Update Load</button></form></div>"""
    return page(content,b=b,oils=get_oils())

@app.route("/sale/<int:sale_id>/edit", methods=["GET","POST"])
def edit_sale(sale_id):
    with connect() as db:
        sale=db.execute("SELECT * FROM sales WHERE id=?",(sale_id,)).fetchone()
        if not sale:
            flash("Sale not found."); return redirect(url_for("history_page"))
        if request.method=="POST":
            sale_date=request.form["sale_date"]; oil_id=int(request.form["oil_id"])
            qty=float(request.form["qty"]); price=float(request.form["selling_price"])
            customer=request.form.get("customer","").strip(); note=request.form.get("note","").strip()
            if qty<=0 or price<0:
                flash("Quantity must be above zero and price cannot be negative.")
                return redirect(url_for("edit_sale",sale_id=sale_id))
            try:
                total=money(qty*price)
                db.execute("UPDATE sales SET sale_date=?,oil_id=?,qty=?,selling_price=?,total_amount=?,customer=?,note=? WHERE id=?",
                           (sale_date,oil_id,qty,price,total,customer,note,sale_id))
                db.execute("UPDATE cash_transactions SET txn_date=?,amount=?,note='Customer sale collection' WHERE sale_id=?",(sale_date,total,sale_id))
                # Rebuild every FIFO allocation in date order so later sales remain correct.
                db.execute("UPDATE batches SET qty_remaining=qty_received")
                db.execute("DELETE FROM sale_allocations")
                all_sales=db.execute("SELECT * FROM sales ORDER BY sale_date,id").fetchall()
                for row in all_sales:
                    row_cost,row_allocs=fifo_cost(db,row["oil_id"],float(row["qty"]),row["sale_date"])
                    row_total=money(float(row["qty"])*float(row["selling_price"]))
                    db.execute("UPDATE sales SET total_amount=?,total_cost=?,profit=? WHERE id=?",
                               (row_total,row_cost,money(row_total-row_cost),row["id"]))
                    for batch_id,take,unit_cost in row_allocs:
                        db.execute("INSERT INTO sale_allocations(sale_id,batch_id,qty,unit_cost) VALUES(?,?,?,?)",(row["id"],batch_id,take,unit_cost))
            except ValueError as e:
                db.rollback()
                flash(str(e))
                return redirect(url_for("edit_sale",sale_id=sale_id))
            flash("Sale updated. All FIFO stock, profit and linked cash collections recalculated.")
            return redirect(url_for("history_page"))
    content="""<div class='card'><h2>Edit Oil Sale</h2><form method='post'>
    <label>Date</label><input type='date' name='sale_date' value='{{s.sale_date}}' required>
    <label>Oil / Pack</label><select name='oil_id'>{% for o in oils %}<option value='{{o.id}}' {% if o.id==s.oil_id %}selected{% endif %}>{{o.name}} · {{o.size_ml}} ML</option>{% endfor %}</select>
    <label>Quantity Sold</label><input type='number' name='qty' step='0.01' min='0.01' value='{{s.qty}}' required>
    <label>Selling Price / PCS</label><input type='number' name='selling_price' step='0.01' min='0' value='{{s.selling_price}}' required>
    <label>Customer</label><input name='customer' value='{{s.customer}}'><label>Note</label><textarea name='note'>{{s.note}}</textarea><button>Update Sale</button></form></div>"""
    return page(content,s=sale,oils=get_oils())

@app.route("/sale/<int:sale_id>/delete",methods=["POST"])
def delete_sale(sale_id):
    with connect() as db:
        sale=db.execute("SELECT id FROM sales WHERE id=?",(sale_id,)).fetchone()
        if not sale:
            flash("Sale not found.")
        else:
            restore_sale_allocations(db,sale_id)
            db.execute("DELETE FROM cash_transactions WHERE sale_id=?",(sale_id,))
            db.execute("DELETE FROM sales WHERE id=?",(sale_id,))
            flash("Sale deleted. FIFO stock restored and linked collection reversed.")
    return redirect(url_for("history_page"))

@app.route("/load/<int:batch_id>/delete",methods=["POST"])
def delete_load(batch_id):
    with connect() as db:
        b=db.execute("SELECT * FROM batches WHERE id=?",(batch_id,)).fetchone()
        if not b:
            flash("Load not found.")
        elif abs(float(b["qty_remaining"])-float(b["qty_received"]))>0.0001:
            flash("Cannot delete: some quantity from this load has already been sold. Delete related sales first.")
        else:
            db.execute("DELETE FROM owner_vendor_payments WHERE batch_id=?",(batch_id,))
            db.execute("DELETE FROM batches WHERE id=?",(batch_id,))
            flash("Unused vendor load deleted.")
    return redirect(url_for("history_page"))

@app.route("/export.xlsx")
def export_xlsx():
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        flash("Excel export needs openpyxl. In Termux run: pip install openpyxl")
        return redirect(url_for("home"))
    wb=Workbook()
    ws=wb.active; ws.title="Dashboard"
    ws.append(["CHOLA OIL MANAGER V7"])
    ws.append(["Generated",date.today().isoformat()])
    with connect() as db:
        ws.append(["Total Sales","FIFO Cost","Business Profit"])
        vals=db.execute("SELECT COALESCE(SUM(total_amount),0),COALESCE(SUM(total_cost),0),COALESCE(SUM(profit),0) FROM sales").fetchone()
        ws.append(list(vals))
        stockws=wb.create_sheet("Current Stock")
        stockws.append(["Oil","Size ML","Closing PCS","Litres"])
        for r in db.execute("""SELECT o.name,o.size_ml,COALESCE(SUM(b.qty_remaining),0)
                               FROM oils o LEFT JOIN batches b ON b.oil_id=o.id
                               GROUP BY o.id ORDER BY o.name,o.size_ml DESC"""):
            stockws.append([r[0],r[1],r[2],r[2]*r[1]/1000])
        salesws=wb.create_sheet("Sales")
        salesws.append(["Date","Oil","Size ML","Qty PCS","Selling Rate","Sales Amount","FIFO Cost","Profit","Customer","Note"])
        for r in db.execute("""SELECT s.sale_date,o.name,o.size_ml,s.qty,s.selling_price,s.total_amount,s.total_cost,s.profit,s.customer,s.note
                               FROM sales s JOIN oils o ON o.id=s.oil_id ORDER BY s.sale_date,s.id"""):
            salesws.append(list(r))
        loadws=wb.create_sheet("Vendor Loads")
        loadws.append(["Date","Type","Oil","Size ML","Vendor","Qty Received","Qty Remaining","Purchase Rate / PCS","Total Owner Paid"])
        for r in db.execute("""SELECT b.load_date,b.batch_type,o.name,o.size_ml,b.vendor,b.qty_received,b.qty_remaining,b.unit_cost,
                                      CASE WHEN b.batch_type='LOAD' THEN b.qty_received*b.unit_cost ELSE 0 END
                               FROM batches b JOIN oils o ON o.id=b.oil_id ORDER BY b.load_date,b.id"""):
            loadws.append(list(r))
        cashws=wb.create_sheet("Cash & Handover")
        cashws.append(["Date","Type","Amount","Note"])
        for r in db.execute("SELECT txn_date,kind,amount,note FROM cash_transactions ORDER BY txn_date,id"):
            cashws.append(list(r))
        ownerws=wb.create_sheet("Owner Vendor Payments")
        ownerws.append(["Date","Vendor","Amount","Note"])
        for r in db.execute("SELECT payment_date,vendor,amount,note FROM owner_vendor_payments ORDER BY payment_date,id"):
            ownerws.append(list(r))
    for sheet in wb.worksheets:
        sheet.freeze_panes="A2"
        for cell in sheet[1]:
            cell.font=Font(bold=True,color="FFFFFF")
            cell.fill=PatternFill("solid",fgColor="123D32")
        for col in sheet.columns:
            maxlen=max((len(str(c.value or "")) for c in col),default=10)
            sheet.column_dimensions[get_column_letter(col[0].column)].width=min(max(maxlen+2,12),32)
    bio=BytesIO(); wb.save(bio); bio.seek(0)
    return send_file(bio,as_attachment=True,download_name=f"chola_oil_report_{date.today().isoformat()}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------- CHOLA V6 LOGIN / STAFF PERMISSIONS ----------------
PERMISSIONS = [
    ("dashboard", "Dashboard"),
    ("load", "Vendor Load / Purchase"),
    ("sales", "Oil Sales"),
    ("handover", "Owner Handover"),
    ("stock", "Stock / Add Oil"),
    ("report", "Daily Report"),
    ("history", "History"),
    ("export", "Excel Export"),
    ("edit_delete", "Edit / Delete Entries"),
]
ENDPOINT_PERMISSION = {
    "home": "dashboard",
    "add_oil": "stock",
    "load_page": "load",
    "sale_page": "sales",
    "handover_page": "handover",
    "stock_page": "stock",
    "report_page": "report",
    "oil_report_page": "report",
    "history_page": "history",
    "edit_handover": "handover",
    "delete_handover": "handover",
    "edit_load": "load",
    "delete_load": "load",
    "edit_sale": "sales",
    "delete_sale": "sales",
    "export_xlsx": "export",
}

def setup_auth():
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('owner','staff')),
                permissions TEXT NOT NULL DEFAULT '{}',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                username TEXT NOT NULL,
                role TEXT NOT NULL,
                action TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                method TEXT NOT NULL,
                status_code INTEGER NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
setup_auth()

def get_user_by_id(user_id):
    if not user_id:
        return None
    with connect() as db:
        return db.execute(
            "SELECT id,username,role,permissions,active FROM users WHERE id=?",
            (user_id,)
        ).fetchone()

def user_can(user, permission):
    if not user:
        return False
    if user["role"] == "owner":
        return True
    try:
        perms = json.loads(user["permissions"] or "{}")
    except (TypeError, ValueError):
        perms = {}
    return bool(perms.get(permission, False))

@app.before_request
def require_login_and_permissions():
    endpoint = request.endpoint
    if endpoint in ("static",) or endpoint is None:
        return None

    # Public first-run and login pages still validate their form token.
    if endpoint in ("setup_owner", "login"):
        if request.method == "POST":
            expected = session.get("_csrf_token")
            supplied = request.form.get("_csrf_token")
            if not expected or not supplied or not secrets.compare_digest(expected, supplied):
                abort(400, description="Security token expired. Refresh the page and try again.")
        return None

    # Protect every application page; first launch must create the Owner account.
    with connect() as db:
        owner_count = db.execute("SELECT COUNT(*) FROM users WHERE role='owner'").fetchone()[0]
    if owner_count == 0:
        return redirect(url_for("setup_owner"))

    user = get_user_by_id(session.get("user_id"))
    if not user or not user["active"]:
        session.clear()
        return redirect(url_for("login"))

    g.current_user = user

    # CSRF protection for every POST form, including the existing V5 forms.
    expected = session.get("_csrf_token")
    supplied = request.form.get("_csrf_token")
    if request.method == "POST":
        if not expected or not supplied or not secrets.compare_digest(expected, supplied):
            abort(400, description="Security token expired. Refresh the page and try again.")

    if endpoint == "staff_page":
        if user["role"] != "owner":
            abort(403)
        return None

    required = ENDPOINT_PERMISSION.get(endpoint)
    if required and not user_can(user, required):
        flash("You do not have permission to open that section.")
        return redirect(url_for("home"))

    # Editing and deleting are separate permissions from ordinary entry access.
    if endpoint in ("edit_handover", "delete_handover", "edit_load", "delete_load",
                    "edit_sale", "delete_sale") and not user_can(user, "edit_delete"):
        abort(403)

    return None

@app.after_request
def record_activity(response):
    # Record signed-in user actions without storing passwords or form contents.
    user = getattr(g, "current_user", None)
    endpoint = request.endpoint or "unknown"
    if user and endpoint not in ("activity_page", "backup_database", "restore_database"):
        try:
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                with connect() as db:
                    db.execute(
                        "INSERT INTO activity_logs(user_id,username,role,action,endpoint,method,status_code,details) VALUES(?,?,?,?,?,?,?,?)",
                        (user["id"], user["username"], user["role"], "FORM_ACTION", endpoint,
                         request.method, response.status_code, "")
                    )
        except Exception:
            app.logger.exception("Could not write activity log")
    return response

@app.context_processor
def inject_auth_context():
    return {
        "current_user": getattr(g, "current_user", None),
        "can": lambda permission: user_can(getattr(g, "current_user", None), permission),
    }

AUTH_STYLE = """
<style>
*{box-sizing:border-box}body{margin:0;background:radial-gradient(circle at top,#18345b 0%,#0b1729 48%,#07101d 100%);color:#f3f6fb;font-family:Arial,sans-serif}
.wrap{max-width:560px;margin:35px auto;padding:16px}.card{background:#171717;padding:20px;border:1px solid #8b7028;border-radius:14px}
h1{color:#e2c15b;text-align:center;font-size:23px}h2{color:#e2c15b}
label{display:block;margin:12px 0 5px;font-weight:bold;font-size:13px}
input{width:100%;padding:12px;border:1px solid #665522;border-radius:8px;background:#0f0f0f;color:#fff}
button{width:100%;padding:12px;margin-top:15px;background:#b8952e;color:#111;border:0;border-radius:8px;font-weight:bold}
.muted{color:#b8ad8c;font-size:12px}.flash{background:#2a2413;border:1px solid #b8952e;padding:10px;border-radius:8px;margin:10px 0}
.checkgrid{display:grid;grid-template-columns:1fr 1fr;gap:8px}.checkgrid label{display:flex;gap:8px;align-items:center;font-weight:normal;margin:4px 0}.checkgrid input{width:auto}
a{color:#e0bd4f}
</style>
"""
AUTH_PAGE = """<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><title>{{title}}</title>""" + AUTH_STYLE + """</head><body><div class="wrap"><div class="card"><h1>CHOLA MANAGING</h1><h2>{{title}}</h2>{% with messages=get_flashed_messages() %}{% for m in messages %}<div class="flash">{{m}}</div>{% endfor %}{% endwith %}{{body|safe}}</div></div></body></html>"""

def auth_page(title, body, **context):
    token = session.get("_csrf_token") or secrets.token_urlsafe(32)
    session["_csrf_token"] = token
    rendered_body = render_template_string(body, csrf_token=token, **context)
    return render_template_string(AUTH_PAGE, title=title, body=rendered_body)

@app.route("/setup", methods=["GET", "POST"])
def setup_owner():
    with connect() as db:
        owner_count = db.execute("SELECT COUNT(*) FROM users WHERE role='owner'").fetchone()[0]
    if owner_count:
        return redirect(url_for("login"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if len(username) < 3 or len(password) < 10:
            flash("Username must be at least 3 characters and password at least 10 characters.")
        elif password != confirm:
            flash("Passwords do not match.")
        else:
            with connect() as db:
                db.execute(
                    "INSERT INTO users(username,password_hash,role,permissions) VALUES(?,?, 'owner', ?)",
                    (username, generate_password_hash(password), json.dumps({"all": True}))
                )
            session.clear()
            with connect() as db:
                owner = db.execute("SELECT id FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone()
            session["user_id"] = owner["id"]
            session["_csrf_token"] = secrets.token_urlsafe(32)
            flash("Owner account created. Welcome!")
            return redirect(url_for("home"))
    body = """
    <p class="muted">First-time setup. Create the private Owner login. Keep this password safe.</p>
    <form method="post"><input type="hidden" name="_csrf_token" value="{{csrf_token}}">
    <label>Owner Username</label><input name="username" minlength="3" required>
    <label>Owner Password (minimum 10 characters)</label><input type="password" name="password" minlength="10" required>
    <label>Confirm Password</label><input type="password" name="confirm" minlength="10" required>
    <button>Create Owner Account</button></form>
    """
    return auth_page("Create Owner Account", body)

@app.route("/login", methods=["GET", "POST"])
def login():
    with connect() as db:
        owner_count = db.execute("SELECT COUNT(*) FROM users WHERE role='owner'").fetchone()[0]
    if owner_count == 0:
        return redirect(url_for("setup_owner"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with connect() as db:
            user = db.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE AND active=1", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["_csrf_token"] = secrets.token_urlsafe(32)
            return redirect(url_for("home"))
        flash("Invalid username or password, or account disabled.")
    body = """
    <form method="post"><input type="hidden" name="_csrf_token" value="{{csrf_token}}">
    <label>Username</label><input name="username" autocomplete="username" required>
    <label>Password</label><input type="password" name="password" autocomplete="current-password" required>
    <button>Login</button></form>
    """
    return auth_page("Login", body)

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("login"))

@app.route("/staff", methods=["GET", "POST"])
def staff_page():
    if request.method == "POST":
        action = request.form.get("action", "create")
        if action == "create":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            selected = {p: True for p, _ in PERMISSIONS if p in request.form.getlist("permissions")}
            selected["dashboard"] = True
            if len(username) < 3 or len(password) < 10:
                flash("Staff username must be at least 3 characters and password at least 10 characters.")
            else:
                try:
                    with connect() as db:
                        db.execute(
                            "INSERT INTO users(username,password_hash,role,permissions) VALUES(?,?, 'staff', ?)",
                            (username, generate_password_hash(password), json.dumps(selected))
                        )
                    flash("Staff account created.")
                except sqlite3.IntegrityError:
                    flash("That username already exists.")
        elif action == "permissions":
            staff_id = int(request.form.get("staff_id", "0"))
            selected = {p: True for p, _ in PERMISSIONS if p in request.form.getlist("permissions")}
            selected["dashboard"] = True
            with connect() as db:
                db.execute("UPDATE users SET permissions=? WHERE id=? AND role='staff'",
                           (json.dumps(selected), staff_id))
            flash("Staff permissions updated.")
        elif action == "toggle":
            staff_id = int(request.form.get("staff_id", "0"))
            with connect() as db:
                db.execute("UPDATE users SET active=CASE active WHEN 1 THEN 0 ELSE 1 END WHERE id=? AND role='staff'",
                           (staff_id,))
            flash("Staff account status updated.")
        elif action == "reset":
            staff_id = int(request.form.get("staff_id", "0"))
            new_password = request.form.get("new_password", "")
            if len(new_password) < 10:
                flash("New password must be at least 10 characters.")
            else:
                with connect() as db:
                    db.execute("UPDATE users SET password_hash=? WHERE id=? AND role='staff'",
                               (generate_password_hash(new_password), staff_id))
                flash("Staff password updated.")
        return redirect(url_for("staff_page"))

    with connect() as db:
        staff = db.execute("SELECT id,username,permissions,active,created_at FROM users WHERE role='staff' ORDER BY username").fetchall()
    perms = PERMISSIONS
    body = """
    <div class="card"><h2>Create Staff Login</h2>
    <form method="post"><input type="hidden" name="_csrf_token" value="{{csrf_token}}"><input type="hidden" name="action" value="create">
    <label>Username</label><input name="username" minlength="3" required>
    <label>Temporary Password (minimum 10 characters)</label><input type="password" name="password" minlength="10" required>
    <p class="muted">Choose what this staff member can access.</p><div class="checkgrid">
    {% for key,label in perms %}<label><input type="checkbox" name="permissions" value="{{key}}"> {{label}}</label>{% endfor %}
    </div><button>Create Staff Account</button></form></div>
    <div class="card"><h2>Staff Accounts</h2>
    {% for u in staff %}
      <div style="border-top:1px solid #55451c;padding:12px 0">
      <b>{{u.username}}</b> · {% if u.active %}<span style="color:#7bd67b">Active</span>{% else %}<span style="color:#e88">Disabled</span>{% endif %}
      <form method="post"><input type="hidden" name="_csrf_token" value="{{csrf_token}}"><input type="hidden" name="action" value="permissions"><input type="hidden" name="staff_id" value="{{u.id}}">
      <div class="checkgrid">{% set selected = u.permissions|from_json %}
      {% for key,label in perms %}<label><input type="checkbox" name="permissions" value="{{key}}" {% if selected.get(key) %}checked{% endif %}> {{label}}</label>{% endfor %}
      </div><button>Save Permissions</button></form>
      <form method="post"><input type="hidden" name="_csrf_token" value="{{csrf_token}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="staff_id" value="{{u.id}}"><button type="submit">{% if u.active %}Disable Account{% else %}Enable Account{% endif %}</button></form>
      <form method="post"><input type="hidden" name="_csrf_token" value="{{csrf_token}}"><input type="hidden" name="action" value="reset"><input type="hidden" name="staff_id" value="{{u.id}}">
      <label>New Password</label><input type="password" name="new_password" minlength="10" required><button>Reset Password</button></form>
      </div>
    {% else %}<p class="muted">No staff accounts created yet.</p>{% endfor %}
    </div>
    <p><a href="{{url_for('home')}}">Back to Dashboard</a></p>
    """
    app.jinja_env.filters["from_json"] = lambda value: json.loads(value or "{}")
    return auth_page("Staff Accounts", body, staff=staff, perms=perms)


@app.route("/change-password", methods=["GET", "POST"])
def change_password():
    user = getattr(g, "current_user", None)
    if not user or user["role"] != "owner":
        abort(403)
    if request.method == "POST":
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        with connect() as db:
            row = db.execute("SELECT password_hash FROM users WHERE id=?", (user["id"],)).fetchone()
            if not row or not check_password_hash(row["password_hash"], current):
                flash("Current password is incorrect.")
            elif len(new) < 10:
                flash("New password must be at least 10 characters.")
            elif new != confirm:
                flash("New password and confirmation do not match.")
            else:
                db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new), user["id"]))
                flash("Owner password changed successfully.")
                return redirect(url_for("home"))
    body = """<div class='card'><h2>Change Owner Password</h2>
    <form method='post'><label>Current Password</label><input type='password' name='current_password' autocomplete='current-password' required>
    <label>New Password (minimum 10 characters)</label><input type='password' name='new_password' minlength='10' autocomplete='new-password' required>
    <label>Confirm New Password</label><input type='password' name='confirm_password' minlength='10' autocomplete='new-password' required>
    <button>Update Password</button></form></div>"""
    return page(body)


@app.route("/activity")
def activity_page():
    user = getattr(g, "current_user", None)
    if not user or user["role"] != "owner":
        abort(403)
    with connect() as db:
        rows = db.execute("SELECT * FROM activity_logs ORDER BY id DESC LIMIT 300").fetchall()
    body = """<div class="card"><h2>Activity Log</h2>
    <p class="muted">Latest 300 staff and owner form actions. Passwords and submitted form values are never recorded.</p>
    <div class="tablewrap"><table><tr><th>Date / Time</th><th>User</th><th>Role</th><th>Action</th><th>Page</th><th>Method</th><th>Status</th></tr>
    {% for r in rows %}<tr><td>{{r.created_at}}</td><td>{{r.username}}</td><td>{{r.role}}</td><td>{{r.action}}</td><td>{{r.endpoint}}</td><td>{{r.method}}</td><td>{{r.status_code}}</td></tr>{% else %}<tr><td colspan="7">No activity recorded yet.</td></tr>{% endfor %}
    </table></div></div>"""
    return page(body, rows=rows)

@app.route("/backup")
def backup_database():
    user = getattr(g, "current_user", None)
    if not user or user["role"] != "owner":
        abort(403)
    # Use SQLite's backup API so the downloaded file is a consistent snapshot.
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = BASE_DIR / "backups"
    backup_dir.mkdir(exist_ok=True)
    backup_path = backup_dir / f"chola_oil_backup_{stamp}.db"
    source = sqlite3.connect(DB)
    target = sqlite3.connect(str(backup_path))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return send_file(str(backup_path), as_attachment=True, download_name=backup_path.name,
                     mimetype="application/octet-stream")

@app.route("/restore", methods=["GET", "POST"])
def restore_database():
    user = getattr(g, "current_user", None)
    if not user or user["role"] != "owner":
        abort(403)
    if request.method == "POST":
        upload = request.files.get("database_file")
        if not upload or not upload.filename:
            flash("Choose a database backup file first.")
            return redirect(url_for("restore_database"))
        temp_dir = BASE_DIR / "restore_temp"
        temp_dir.mkdir(exist_ok=True)
        temp_path = temp_dir / f"restore_{secrets.token_hex(8)}.db"
        try:
            upload.save(str(temp_path))
            check = sqlite3.connect(str(temp_path))
            try:
                integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
                tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            finally:
                check.close()
            required = {"oils", "batches", "sales", "sale_allocations", "cash_transactions", "owner_vendor_payments"}
            if integrity != "ok" or not required.issubset(tables):
                flash("Restore cancelled: this is not a valid CHOLA database backup.")
                return redirect(url_for("restore_database"))
            # Keep a safety copy of the current database before replacing it.
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_dir = BASE_DIR / "backups"
            backup_dir.mkdir(exist_ok=True)
            current_backup = backup_dir / f"before_restore_{stamp}.db"
            src = sqlite3.connect(DB)
            dst = sqlite3.connect(str(current_backup))
            try:
                src.backup(dst)
            finally:
                dst.close(); src.close()
            # Preserve current login accounts when restoring an older V5 business backup.
            incoming = sqlite3.connect(str(temp_path))
            current = sqlite3.connect(DB)
            try:
                incoming.row_factory = sqlite3.Row
                current.row_factory = sqlite3.Row
                incoming_tables = {r[0] for r in incoming.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                current_tables = {r[0] for r in current.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "users" in current_tables and "users" not in incoming_tables:
                    incoming.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('owner','staff')), permissions TEXT NOT NULL DEFAULT '{}', active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
                    for row in current.execute("SELECT id,username,password_hash,role,permissions,active,created_at FROM users"):
                        incoming.execute("INSERT INTO users(id,username,password_hash,role,permissions,active,created_at) VALUES(?,?,?,?,?,?,?)", tuple(row))
                if "activity_logs" in current_tables and "activity_logs" not in incoming_tables:
                    incoming.execute("CREATE TABLE activity_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT NOT NULL, role TEXT NOT NULL, action TEXT NOT NULL, endpoint TEXT NOT NULL, method TEXT NOT NULL, status_code INTEGER NOT NULL, details TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
                    for row in current.execute("SELECT id,user_id,username,role,action,endpoint,method,status_code,details,created_at FROM activity_logs"):
                        incoming.execute("INSERT INTO activity_logs(id,user_id,username,role,action,endpoint,method,status_code,details,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)", tuple(row))
                incoming.commit()
                # Replace current database contents from the validated restore file.
                incoming.backup(current)
            finally:
                incoming.close(); current.close()
            flash("Database restored. A backup of the previous database was saved in the backups folder.")
            return redirect(url_for("home"))
        except Exception:
            app.logger.exception("Database restore failed")
            flash("Restore failed. The existing database was not intentionally changed; contact support before retrying.")
            return redirect(url_for("restore_database"))
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
    body = """<div class="card"><h2>Restore Database</h2>
    <p class="muted">Owner only. Restore replaces current business data. A safety backup of the current database is created first. Only use a trusted CHOLA .db backup.</p>
    <form method="post" enctype="multipart/form-data" onsubmit="return confirm('Restore this database? Current data will be replaced after a safety backup.');">
    <label>Select CHOLA Database Backup (.db)</label><input type="file" name="database_file" accept=".db,application/octet-stream" required>
    <button class="danger">Restore Database</button></form></div>"""
    return page(body)

if __name__=="__main__":
    app.run(host="0.0.0.0",port=5001,debug=False)
