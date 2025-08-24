import pandas as pd
from sqlalchemy import create_engine

DB_PATH = "sqlite:///school_store.db"   # או נתיב מלא

engine = create_engine(DB_PATH)

def df(sql):
    return pd.read_sql(sql, engine)

# דוגמאות טעינה
users      = df("SELECT id, manager_name, manager_email, phone, school_id FROM users")
schools    = df("SELECT school_id, school_name, authority_name, budget, contact_name, contact_email, contact_phone FROM schools")
activities = df("SELECT activity_id, activity_name, category, audience, participants, gender, duration, estimated_cost FROM activities")
prices     = df("""SELECT a.activity_name, s.supplier_name, ap.price
                   FROM activity_prices ap
                   JOIN activities a ON a.activity_id=ap.activity_id
                   JOIN suppliers s ON s.supplier_id=ap.supplier_id
                   ORDER BY a.activity_name, s.supplier_name""")
pending    = df("""SELECT o.order_id, sc.school_name, a.activity_name, s.supplier_name,
                          od.quantity, od.unit_price, (od.quantity*od.unit_price) AS total
                   FROM orders o
                   JOIN order_details od ON od.order_id = o.order_id
                   JOIN activities a     ON a.activity_id = od.activity_id
                   JOIN suppliers s      ON s.supplier_id = od.supplier_id
                   JOIN schools sc       ON sc.school_id  = o.school_id
                   WHERE o.is_confirmed = 0
                   ORDER BY o.order_id""")
approved   = df("""SELECT o.order_date, sc.school_name, a.activity_name, s.supplier_name,
                          od.quantity, od.unit_price, (od.quantity*od.unit_price) AS total
                   FROM orders o
                   JOIN order_details od ON od.order_id = o.order_id
                   JOIN activities a     ON a.activity_id = od.activity_id
                   JOIN suppliers s      ON s.supplier_id = od.supplier_id
                   JOIN schools sc       ON sc.school_id  = o.school_id
                   WHERE o.is_confirmed = 1
                   ORDER BY o.order_date DESC""")
budget_v   = df("""SELECT sc.school_name,
                          ROUND(sc.budget,0) AS budget,
                          ROUND(COALESCE(SUM(od.quantity*od.unit_price),0),0) AS spent,
                          ROUND(sc.budget - COALESCE(SUM(od.quantity*od.unit_price),0),0) AS remaining
                   FROM schools sc
                   LEFT JOIN orders o       ON o.school_id = sc.school_id AND o.is_confirmed = 1
                   LEFT JOIN order_details od ON od.order_id = o.order_id
                   GROUP BY sc.school_id
                   ORDER BY remaining DESC""")

# יצוא לאקסל עם גליונות
with pd.ExcelWriter("school_store_export.xlsx", engine="openpyxl") as w:
    users.to_excel(w,      index=False, sheet_name="users")
    schools.to_excel(w,    index=False, sheet_name="schools")
    activities.to_excel(w, index=False, sheet_name="activities")
    prices.to_excel(w,     index=False, sheet_name="activity_prices")
    pending.to_excel(w,    index=False, sheet_name="pending_carts")
    approved.to_excel(w,   index=False, sheet_name="approved_orders")
    budget_v.to_excel(w,   index=False, sheet_name="budget_view")

print("נוצר קובץ: school_store_export.xlsx")
