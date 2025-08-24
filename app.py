import os
import json
import random
from datetime import datetime

from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, login_user, logout_user, login_required,
    UserMixin, current_user
)
from werkzeug.security import generate_password_hash, check_password_hash
import re

# ================== APP CONFIG ==================
basedir = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-key-change-me")  # בפרודקשן לשים ערך חזק

# תמיכה גם ב-Postgres (ענן) וגם ב-SQLite (לוקאל)
db_url = os.getenv("DATABASE_URL")
if db_url:
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
else:
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{os.path.join(basedir, 'school_store.db')}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "עליך להתחבר כדי להמשיך."

# ---- Jinja filter: מציג ריק במקום nan/None/NULL ----
def blank_if_nan(value):
    if value is None:
        return ""
    s = str(value).strip()
    if s == "" or s.lower() in {"nan", "none", "null", "n/a", "na"}:
        return ""
    return s
app.jinja_env.filters["blank"] = blank_if_nan

# ================== MODELS ==================
class School(db.Model):
    __tablename__ = "schools"
    school_id = db.Column(db.Integer, primary_key=True)
    school_name = db.Column(db.String(120), nullable=False, unique=True)
    authority_name = db.Column(db.String(120), nullable=True)
    budget = db.Column(db.Numeric(12, 2), nullable=False, default=0)

    # איש קשר מלווה מטעם בית הספר (חובה בהרשמה)
    contact_name  = db.Column(db.String(120), nullable=False)
    contact_email = db.Column(db.String(120), nullable=False)
    contact_phone = db.Column(db.String(30),  nullable=False)

    def spent(self):
        total = (
            db.session.query(db.func.coalesce(db.func.sum(OrderDetail.quantity * OrderDetail.unit_price), 0))
            .join(Order, Order.order_id == OrderDetail.order_id)
            .filter(Order.school_id == self.school_id, Order.is_confirmed.is_(True))
            .scalar()
        )
        return float(total or 0)

    def remaining_budget(self):
        return float(self.budget or 0) - self.spent()


class Activity(db.Model):
    __tablename__ = "activities"
    activity_id = db.Column(db.Integer, primary_key=True)
    activity_name = db.Column(db.String(150), nullable=False, unique=True)

    category = db.Column(db.String(150))
    audience = db.Column(db.String(150))
    participants = db.Column(db.String(100))
    gender = db.Column(db.String(50))
    duration = db.Column(db.String(100))
    estimated_cost = db.Column(db.Numeric(10, 2))
    facilitator_note = db.Column(db.String(255))


class Supplier(db.Model):
    __tablename__ = "suppliers"
    supplier_id = db.Column(db.Integer, primary_key=True)
    supplier_name = db.Column(db.String(120), nullable=False, unique=True)


class ActivityPrice(db.Model):
    __tablename__ = "activity_prices"
    id = db.Column(db.Integer, primary_key=True)
    activity_id = db.Column(db.Integer, db.ForeignKey("activities.activity_id"), nullable=False)
    supplier_id = db.Column(db.Integer, db.ForeignKey("suppliers.supplier_id"), nullable=False)
    price = db.Column(db.Numeric(10, 2), nullable=False)

    activity = db.relationship("Activity", backref=db.backref("supplier_prices", lazy=True, cascade="all, delete-orphan"))
    supplier = db.relationship("Supplier", backref=db.backref("activity_prices", lazy=True))


class Order(db.Model):
    __tablename__ = "orders"
    order_id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey("schools.school_id"), nullable=False)
    order_date = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    is_confirmed = db.Column(db.Boolean, nullable=False, default=False)
    school = db.relationship("School", backref=db.backref("orders", lazy=True))


class OrderDetail(db.Model):
    __tablename__ = "order_details"
    detail_id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.order_id"), nullable=False)
    activity_id = db.Column(db.Integer, db.ForeignKey("activities.activity_id"), nullable=False)
    supplier_id = db.Column(db.Integer, db.ForeignKey("suppliers.supplier_id"), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Numeric(10, 2), nullable=False)

    order = db.relationship("Order", backref=db.backref("details", lazy=True))
    activity = db.relationship("Activity")
    supplier = db.relationship("Supplier")


class User(db.Model, UserMixin):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)

    # מנהל המערכת (חובה)
    manager_name  = db.Column(db.String(120), nullable=False)
    manager_email = db.Column(db.String(120), unique=True, nullable=False)

    # טלפון מנהל (לא חובה)
    phone = db.Column(db.String(30), nullable=True)

    password_hash = db.Column(db.String(255), nullable=False)

    school_id = db.Column(db.Integer, db.ForeignKey("schools.school_id"), nullable=False)
    school = db.relationship("School")

    def set_password(self, raw: str):
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw: str) -> bool:
        return check_password_hash(self.password_hash, raw)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ================== HELPERS ==================
def get_current_school():
    return current_user.school if current_user.is_authenticated else None

def ensure_suppliers():
    names = ["ספק א", "ספק ב", "ספק ג"]
    existing = {s.supplier_name for s in Supplier.query.all()}
    for name in names:
        if name not in existing:
            db.session.add(Supplier(supplier_name=name))
    db.session.commit()

def price_from_base(base: float, supplier_name: str) -> float:
    if not base or base <= 0:
        base = random.uniform(500, 3000)
    mults = {
        "ספק א": random.uniform(0.92, 0.98),
        "ספק ב": random.uniform(0.98, 1.02),
        "ספק ג": random.uniform(1.02, 1.10),
    }
    m = mults.get(supplier_name, 1.0)
    return round(max(100.0, base * m), 2)

# ================== DB INIT & SEED ==================
def init_db_with_seed():
    db.create_all()
    ensure_suppliers()

    if Activity.query.count() > 0:
        return

    seed_path = os.path.join(basedir, "activities_seed.json")
    items = []
    if os.path.exists(seed_path):
        try:
            with open(seed_path, "r", encoding="utf-8") as f:
                items = json.load(f)
        except Exception as e:
            print("Failed to read activities_seed.json:", e)

    if not items:
        items = [
            {"activity_name": "טיול שנתי", "category": "חווייתי", "audience": "שכבת י\"ב",
             "participants": "עד 40", "gender": None, "duration": "יום", "estimated_cost": 2000, "facilitator_note": None},
            {"activity_name": "סדנת רובוטיקה", "category": "טכנולוגיה", "audience": "חט\"ב",
             "participants": "עד 25", "gender": None, "duration": "3 שעות", "estimated_cost": 1500, "facilitator_note": None},
        ]

    supplier_map = {s.supplier_name: s for s in Supplier.query.all()}

    for it in items:
        name = (it.get("activity_name") or "").strip()
        if not name:
            continue
        if Activity.query.filter_by(activity_name=name).first():
            continue

        act = Activity(
            activity_name=name,
            category=it.get("category"),
            audience=it.get("audience"),
            participants=it.get("participants"),
            gender=it.get("gender"),
            duration=it.get("duration"),
            estimated_cost=it.get("estimated_cost"),
            facilitator_note=it.get("facilitator_note"),
        )
        db.session.add(act)
        db.session.flush()

        for sname in ["ספק א", "ספק ב", "ספק ג"]:
            sup = supplier_map.get(sname)
            if not sup:
                continue
            price = price_from_base(it.get("estimated_cost") or 0.0, sname)
            db.session.add(ActivityPrice(activity_id=act.activity_id, supplier_id=sup.supplier_id, price=price))

    db.session.commit()

@app.route("/initdb")
def initdb_route():
    init_db_with_seed()
    return "DB initialized ✅"

# ================== AUTH ==================
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        # מנהל
        manager_name  = (request.form.get("manager_name")  or "").strip()
        manager_email = (request.form.get("manager_email") or "").strip()
        phone         = (request.form.get("phone")         or "").strip()

        # סיסמה
        password  = request.form.get("password")  or ""
        password2 = request.form.get("password2") or ""

        # בית ספר
        school_name    = (request.form.get("school_name")    or "").strip()
        authority_name = (request.form.get("authority_name") or "").strip()
        budget_raw     = (request.form.get("budget")         or "").strip()

        # איש קשר מלווה
        contact_name  = (request.form.get("contact_name")  or "").strip()
        contact_email = (request.form.get("contact_email") or "").strip()
        contact_phone = (request.form.get("contact_phone") or "").strip()

        # ולידציות
        if not manager_name or not manager_email:
            flash("יש למלא שם מנהל ומייל מנהל.", "error")
            return render_template("register.html")
        if not EMAIL_RE.match(manager_email):
            flash("מייל מנהל לא תקין.", "error")
            return render_template("register.html")

        if not password or not password2:
            flash("סיסמה ואימות סיסמה הם שדות חובה.", "error")
            return render_template("register.html")
        if password != password2:
            flash("הסיסמאות אינן תואמות.", "error")
            return render_template("register.html")
        if len(password) < 4:
            flash("סיסמה חייבת להיות באורך 4 תווים לפחות.", "error")
            return render_template("register.html")

        if not school_name:
            flash("שם בית ספר הוא שדה חובה.", "error")
            return render_template("register.html")

        if budget_raw == "":
            flash("תקציב מאושר הוא שדה חובה.", "error")
            return render_template("register.html")
        try:
            budget = float(budget_raw)
            if budget < 0:
                raise ValueError
        except ValueError:
            flash("תקציב חייב להיות מספר אי-שלילי.", "error")
            return render_template("register.html")

        if not contact_name or not contact_email or not contact_phone:
            flash("שם, מייל וטלפון של איש הקשר המלווה – שדות חובה.", "error")
            return render_template("register.html")
        if not EMAIL_RE.match(contact_email):
            flash("מייל איש קשר לא תקין.", "error")
            return render_template("register.html")

        # ייחודיות מייל מנהל
        if User.query.filter_by(manager_email=manager_email).first():
            flash("מייל המנהל כבר קיים במערכת.", "error")
            return render_template("register.html")

        # יצירת/עדכון בית ספר
        school = School.query.filter_by(school_name=school_name).first()
        if school:
            school.authority_name = authority_name or school.authority_name
            school.budget = budget
            school.contact_name  = contact_name
            school.contact_email = contact_email
            school.contact_phone = contact_phone
        else:
            school = School(
                school_name=school_name,
                authority_name=authority_name or None,
                budget=budget,
                contact_name=contact_name,
                contact_email=contact_email,
                contact_phone=contact_phone,
            )
            db.session.add(school)
            db.session.flush()

        # יצירת משתמש
        user = User(
            manager_name=manager_name,
            manager_email=manager_email,
            phone=phone or None,
            school_id=school.school_id
        )
        user.set_password(password)

        db.session.add(user)
        db.session.commit()

        flash("נרשמת בהצלחה! אפשר להתחבר עכשיו.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        email_or_phone = (request.form.get("email_or_phone") or "").strip()
        password = request.form.get("password") or ""
        remember = bool(request.form.get("remember"))

        if not email_or_phone or not password:
            flash("נא למלא מייל מנהל/טלפון וסיסמה.", "error")
            return render_template("login.html")

        user = User.query.filter(
            (User.manager_email == email_or_phone) | (User.phone == email_or_phone)
        ).first()

        if user and user.check_password(password):
            login_user(user, remember=remember)
            flash("ברוך הבא!", "success")
            return redirect(url_for("home"))

        flash("מייל/טלפון או סיסמה שגויים.", "error")

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("התנתקת בהצלחה.", "success")
    return redirect(url_for("login"))

# ================== CART / ORDERS ==================
def get_or_create_pending_order(school_id: int) -> Order:
    o = Order.query.filter_by(school_id=school_id, is_confirmed=False).first()
    if o:
        return o
    o = Order(school_id=school_id, is_confirmed=False)
    db.session.add(o)
    db.session.flush()
    return o

def pending_total(order: Order) -> float:
    if not order:
        return 0.0
    return sum(float(d.unit_price) * d.quantity for d in order.details)

@app.route("/", methods=["GET"])
@login_required
def home():
    school = get_current_school()

    acts = Activity.query.order_by(Activity.activity_name.asc()).all()
    data = []
    for act in acts:
        prices = (
            db.session.query(ActivityPrice, Supplier)
            .join(Supplier, Supplier.supplier_id == ActivityPrice.supplier_id)
            .filter(ActivityPrice.activity_id == act.activity_id)
            .order_by(Supplier.supplier_name.asc())
            .all()
        )
        supplier_options = [
            {"supplier_id": sup.supplier_id, "supplier_name": sup.supplier_name, "price": float(ap.price)}
            for ap, sup in prices
        ]
        data.append({
            "activity_id": act.activity_id,
            "activity_name": act.activity_name,
            "category": act.category,
            "audience": act.audience,
            "participants": act.participants,
            "gender": act.gender,
            "duration": act.duration,
            "estimated_cost": float(act.estimated_cost) if act.estimated_cost is not None else None,
            "facilitator_note": act.facilitator_note,
            "suppliers": supplier_options
        })

    p_order = Order.query.filter_by(school_id=school.school_id, is_confirmed=False).first()
    has_pending = p_order is not None and len(p_order.details) > 0
    p_total = pending_total(p_order) if has_pending else 0.0

    return render_template(
        "index.html",
        school=school,
        activities=data,
        has_pending=has_pending,
        pending_total=p_total
    )

@app.route("/order", methods=["POST"])
@login_required
def order():
    school = get_current_school()
    if not school:
        flash("לא נמצא בית ספר למשתמש.", "error")
        return redirect(url_for("home"))

    try:
        activity_id = int(request.form.get("activity_id"))
        supplier_id = int(request.form.get("supplier_id"))
        quantity = int(request.form.get("quantity", 1))
    except (TypeError, ValueError):
        flash("בחירה לא תקינה.", "error")
        return redirect(url_for("home"))

    if quantity <= 0:
        flash("כמות חייבת להיות 1 ומעלה.", "error")
        return redirect(url_for("home"))

    ap = ActivityPrice.query.filter_by(activity_id=activity_id, supplier_id=supplier_id).first()
    if not ap:
        flash("לא נמצא מחיר עבור הפעילות והספק שנבחרו.", "error")
        return redirect(url_for("home"))

    p_order = get_or_create_pending_order(school.school_id)
    db.session.add(OrderDetail(
        order_id=p_order.order_id,
        activity_id=activity_id,
        supplier_id=supplier_id,
        quantity=quantity,
        unit_price=float(ap.price)
    ))
    db.session.commit()

    flash("נוסף לעגלה (לא אושר עדיין). אפשר לאשר בדף ההזמנות.", "success")
    return redirect(url_for("home"))

@app.route("/orders")
@login_required
def orders_list():
    school = get_current_school()
    if not school:
        flash("לא נמצא בית ספר למשתמש.", "error")
        return redirect(url_for("home"))

    p_order = Order.query.filter_by(school_id=school.school_id, is_confirmed=False).first()
    pending_rows, p_total = [], 0.0
    if p_order:
        pending_rows = (
            db.session.query(OrderDetail, Activity, Supplier)
            .join(Activity, Activity.activity_id == OrderDetail.activity_id)
            .join(Supplier, Supplier.supplier_id == OrderDetail.supplier_id)
            .filter(OrderDetail.order_id == p_order.order_id)
            .all()
        )
        p_total = pending_total(p_order)

    rows_approved = (
        db.session.query(Order, OrderDetail, Activity, Supplier)
        .join(OrderDetail, Order.order_id == OrderDetail.order_id)
        .join(Activity, Activity.activity_id == OrderDetail.activity_id)
        .join(Supplier, Supplier.supplier_id == OrderDetail.supplier_id)
        .filter(Order.school_id == school.school_id, Order.is_confirmed.is_(True))
        .order_by(Order.order_date.desc(), Order.order_id.desc())
        .all()
    )

    return render_template(
        "orders.html",
        school=school,
        pending_order=p_order,
        pending_rows=pending_rows,
        pending_total_value=p_total,
        approved_rows=rows_approved
    )

@app.route("/orders/confirm", methods=["POST"])
@login_required
def orders_confirm():
    school = get_current_school()
    p_order = Order.query.filter_by(school_id=school.school_id, is_confirmed=False).first()
    if not p_order or len(p_order.details) == 0:
        flash("אין עגלה לאישור.", "error")
        return redirect(url_for("orders_list"))

    total = pending_total(p_order)
    if total > school.remaining_budget():
        flash(
            f"אין מספיק תקציב לאישור. עלות {total:,.0f} ₪, "
            f"נותר {school.remaining_budget():,.0f} ₪.",
            "error"
        )
        return redirect(url_for("orders_list"))

    p_order.is_confirmed = True
    db.session.commit()
    flash("ההזמנה אושרה ✅ היתרה עודכנה.", "success")
    return redirect(url_for("orders_list"))

@app.route("/orders/cancel", methods=["POST"])
@login_required
def orders_cancel():
    school = get_current_school()
    p_order = Order.query.filter_by(school_id=school.school_id, is_confirmed=False).first()
    if not p_order:
        flash("אין עגלה לביטול.", "error")
        return redirect(url_for("orders_list"))

    OrderDetail.query.filter_by(order_id=p_order.order_id).delete()
    db.session.delete(p_order)
    db.session.commit()
    flash("העגלה בוטלה.", "success")
    return redirect(url_for("orders_list"))

@app.route("/orders/remove/<int:detail_id>", methods=["POST"])
@login_required
def orders_remove_detail(detail_id: int):
    school = get_current_school()
    d = (
        db.session.query(OrderDetail)
        .join(Order, Order.order_id == OrderDetail.order_id)
        .filter(OrderDetail.detail_id == detail_id, Order.school_id == school.school_id, Order.is_confirmed.is_(False))
        .first()
    )
    if not d:
        flash("לא ניתן להסיר את הפריט.", "error")
        return redirect(url_for("orders_list"))

    order_id = d.order_id
    db.session.delete(d)
    db.session.commit()

    rem = OrderDetail.query.filter_by(order_id=order_id).count()
    if rem == 0:
        o = Order.query.get(order_id)
        if o and not o.is_confirmed:
            db.session.delete(o)
            db.session.commit()

    flash("הפריט הוסר מהעגלה.", "success")
    return redirect(url_for("orders_list"))

# ================== MAIN ==================
if __name__ == "__main__":
    with app.app_context():
        init_db_with_seed()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=True)
