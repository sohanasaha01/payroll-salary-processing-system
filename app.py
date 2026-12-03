import os
import sqlite3
import csv
import io
from datetime import datetime
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, jsonify, Response
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "payroll_srs_prototype_secret_2026")
DB_PATH = os.path.join(os.path.dirname(__file__), "payroll.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def log_audit(conn, user_id, action, entity, entity_id, details):
    conn.execute(
        """
        INSERT INTO audit_logs (user_id, action, entity, entity_id, timestamp, details)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            action,
            entity,
            str(entity_id),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            details,
        ),
    )


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('HR_Admin', 'Approver', 'Employee')),
            employee_code TEXT,
            status TEXT NOT NULL DEFAULT 'Active'
        );

        CREATE TABLE IF NOT EXISTS employees (
            employee_id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            department TEXT NOT NULL,
            designation TEXT NOT NULL,
            joining_date TEXT NOT NULL,
            contact_email TEXT NOT NULL,
            contact_phone TEXT NOT NULL,
            bank_account TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Active'
        );

        CREATE TABLE IF NOT EXISTS salary_structures (
            salary_id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id TEXT NOT NULL,
            basic_salary REAL NOT NULL,
            hra_allowance REAL NOT NULL DEFAULT 0,
            special_allowance REAL NOT NULL DEFAULT 0,
            bonus REAL NOT NULL DEFAULT 0,
            overtime_rate_per_hour REAL NOT NULL DEFAULT 0,
            pf_deduction_pct REAL NOT NULL DEFAULT 12.0,
            tax_deduction_pct REAL NOT NULL DEFAULT 5.0,
            other_deductions REAL NOT NULL DEFAULT 0,
            effective_start TEXT NOT NULL,
            effective_end TEXT,
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        );

        CREATE TABLE IF NOT EXISTS attendance (
            attendance_id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id TEXT NOT NULL,
            att_date TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('Present', 'Absent', 'Half-Day', 'Paid Leave')),
            leave_details TEXT,
            overtime_hours REAL NOT NULL DEFAULT 0,
            UNIQUE(employee_id, att_date),
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        );

        CREATE TABLE IF NOT EXISTS payroll_runs (
            payroll_id INTEGER PRIMARY KEY AUTOINCREMENT,
            payroll_period TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            department_filter TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Draft' CHECK(status IN ('Draft', 'Approved', 'Rejected')),
            created_by INTEGER,
            created_date TEXT NOT NULL,
            approved_by INTEGER,
            approval_comments TEXT,
            approval_date TEXT,
            UNIQUE(payroll_period, department_filter)
        );

        CREATE TABLE IF NOT EXISTS payroll_details (
            payroll_detail_id INTEGER PRIMARY KEY AUTOINCREMENT,
            payroll_id INTEGER NOT NULL,
            employee_id TEXT NOT NULL,
            working_days_payable REAL NOT NULL,
            overtime_hours REAL NOT NULL,
            basic_earned REAL NOT NULL,
            allowances_earned REAL NOT NULL,
            overtime_pay REAL NOT NULL,
            bonus_amount REAL NOT NULL,
            gross_salary REAL NOT NULL,
            pf_deduction REAL NOT NULL,
            tax_deduction REAL NOT NULL,
            other_deductions REAL NOT NULL,
            total_deductions REAL NOT NULL,
            net_salary REAL NOT NULL,
            FOREIGN KEY (payroll_id) REFERENCES payroll_runs(payroll_id),
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        );

        CREATE TABLE IF NOT EXISTS payslips (
            payslip_id TEXT PRIMARY KEY,
            payroll_id INTEGER NOT NULL,
            employee_id TEXT NOT NULL,
            payroll_period TEXT NOT NULL,
            generated_date TEXT NOT NULL,
            UNIQUE(payroll_id, employee_id),
            FOREIGN KEY (payroll_id) REFERENCES payroll_runs(payroll_id),
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            action TEXT NOT NULL,
            entity TEXT NOT NULL,
            entity_id TEXT,
            timestamp TEXT NOT NULL,
            details TEXT
        );
        """
    )

    # Seed initial demo data if empty
    existing = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing == 0:
        users = [
            ("Sohana Saha (HR Admin)", "admin", "admin@payroll.in", generate_password_hash("Admin@123"), "HR_Admin", None, "Active"),
            ("Rajesh Verma (Finance Approver)", "approver", "approver@payroll.in", generate_password_hash("Approve@123"), "Approver", None, "Active"),
            ("Ananya Sen", "EMP001", "ananya.sen@payroll.in", generate_password_hash("Emp@123"), "Employee", "EMP001", "Active"),
        ]
        cur.executemany(
            "INSERT INTO users (full_name, username, email, password_hash, role, employee_code, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
            users,
        )

        employees = [
            ("EMP001", "Ananya Sen", "Engineering", "Senior Software Engineer", "2024-03-15", "ananya.sen@payroll.in", "9830011223", "HDFC0001234 / 50100234981", "Active"),
            ("EMP002", "Rohan Dasgupta", "Engineering", "Backend Developer", "2024-07-01", "rohan.d@payroll.in", "9831122334", "ICIC0000451 / 00450156782", "Active"),
            ("EMP003", "Priya Nair", "Finance", "Senior Accountant", "2023-11-10", "priya.nair@payroll.in", "9874455667", "SBIN0001920 / 30981276543", "Active"),
            ("EMP004", "Arjun Mukherjee", "Human Resources", "HR Executive", "2025-01-20", "arjun.m@payroll.in", "9007788990", "UTIB0000812 / 91801004562", "Active"),
        ]
        cur.executemany(
            "INSERT INTO employees VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            employees,
        )

        structures = [
            ("EMP001", 60000, 24000, 10000, 5000, 650, 12.0, 10.0, 1500, "2026-01-01", "2026-12-31"),
            ("EMP002", 45000, 18000, 7000, 2500, 500, 12.0, 5.0, 1000, "2026-01-01", "2026-12-31"),
            ("EMP003", 52000, 20800, 8000, 3000, 550, 12.0, 8.0, 1200, "2026-01-01", "2026-12-31"),
            ("EMP004", 38000, 15200, 5000, 2000, 400, 12.0, 5.0, 800, "2026-01-01", "2026-12-31"),
        ]
        cur.executemany(
            """
            INSERT INTO salary_structures
            (employee_id, basic_salary, hra_allowance, special_allowance, bonus, overtime_rate_per_hour,
             pf_deduction_pct, tax_deduction_pct, other_deductions, effective_start, effective_end)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            structures,
        )

        # Seed October 2026 attendance records (22 standard working days)
        sample_days = [f"2026-10-{d:02d}" for d in range(1, 23)]
        att_rows = []
        for emp_id in ["EMP001", "EMP002", "EMP003", "EMP004"]:
            for idx, dt in enumerate(sample_days):
                status = "Present"
                ot = 0.0
                leave_note = ""
                if emp_id == "EMP001" and idx in (4, 12):
                    ot = 3.0
                elif emp_id == "EMP002" and idx == 9:
                    status = "Absent"
                    leave_note = "Unplanned absence"
                elif emp_id == "EMP003" and idx == 15:
                    status = "Paid Leave"
                    leave_note = "Approved annual leave"
                elif emp_id == "EMP004" and idx == 6:
                    status = "Half-Day"
                    leave_note = "Medical half-day"
                att_rows.append((emp_id, dt, status, leave_note, ot))

        cur.executemany(
            "INSERT INTO attendance (employee_id, att_date, status, leave_details, overtime_hours) VALUES (?, ?, ?, ?, ?)",
            att_rows,
        )

        log_audit(conn, 1, "SYSTEM_INIT", "System", "BOOT", "Initialized Payroll & Salary Processing System with demo master records.")

    conn.commit()
    conn.close()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access the Payroll System.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


def roles_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            if session.get("role") not in roles:
                flash("Access Denied: Your role does not have permission for that operation.", "danger")
                return redirect(url_for("dashboard"))
            return f(*args, **kwargs)
        return decorated
    return decorator


# --- SRS FR-1: User Registration ---
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        role = request.form.get("role", "Employee")
        employee_code = request.form.get("employee_code", "").strip() or None

        if not all([full_name, username, email, password, confirm_password]):
            flash("Error 1.3.5: All required fields must be filled.", "danger")
            return render_template("register.html")
        if "@" not in email or "." not in email:
            flash("Error 1.3.4: Invalid email address format.", "danger")
            return render_template("register.html")
        if password != confirm_password:
            flash("Error 1.3.3: Password and confirm password do not match.", "danger")
            return render_template("register.html")
        if len(password) < 6:
            flash("Error 1.3.6: Password must be at least 6 characters long.", "danger")
            return render_template("register.html")

        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO users (full_name, username, email, password_hash, role, employee_code) VALUES (?, ?, ?, ?, ?, ?)",
                (full_name, username, email, generate_password_hash(password), role, employee_code),
            )
            log_audit(conn, None, "USER_REGISTER", "User", username, f"New account registered with role {role}")
            conn.commit()
            flash("Registration successful! Please sign in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError as e:
            msg = str(e)
            if "username" in msg:
                flash("Error 1.3.1: Username already exists.", "danger")
            else:
                flash("Error 1.3.2: Email already registered.", "danger")
        finally:
            conn.close()
    return render_template("register.html")


# --- SRS FR-2 & FR-4: Login & Logout ---
@app.route("/", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")
        if not identifier or not password:
            flash("Error 2.3.4: Username/Email and password are required.", "danger")
            return render_template("login.html")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? OR email = ?", (identifier, identifier)
        ).fetchone()
        if not user:
            conn.close()
            flash("Error 2.3.1: Username or email does not exist.", "danger")
            return render_template("login.html")
        if user["status"] != "Active":
            conn.close()
            flash("Error 2.3.3: Account is inactive or disabled.", "danger")
            return render_template("login.html")
        if not check_password_hash(user["password_hash"], password):
            conn.close()
            flash("Error 2.3.2: Incorrect password.", "danger")
            return render_template("login.html")

        session["user_id"] = user["user_id"]
        session["full_name"] = user["full_name"]
        session["username"] = user["username"]
        session["role"] = user["role"]
        session["employee_code"] = user["employee_code"]
        log_audit(conn, user["user_id"], "USER_LOGIN", "User", user["username"], "Authenticated session started")
        conn.commit()
        conn.close()
        flash(f"Welcome back, {user['full_name']}!", "success")
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    if "user_id" in session:
        conn = get_db()
        log_audit(conn, session["user_id"], "USER_LOGOUT", "User", session.get("username"), "Session terminated")
        conn.commit()
        conn.close()
    session.clear()
    flash("You have been logged out securely.", "info")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    conn = get_db()
    emp_count = conn.execute("SELECT COUNT(*) FROM employees WHERE status='Active'").fetchone()[0]
    struct_count = conn.execute("SELECT COUNT(DISTINCT employee_id) FROM salary_structures").fetchone()[0]
    att_count = conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0]
    runs = conn.execute("SELECT * FROM payroll_runs ORDER BY payroll_id DESC LIMIT 5").fetchall()
    payslip_count = conn.execute("SELECT COUNT(*) FROM payslips").fetchone()[0]
    conn.close()
    return render_template(
        "dashboard.html",
        emp_count=emp_count,
        struct_count=struct_count,
        att_count=att_count,
        runs=runs,
        payslip_count=payslip_count,
    )


# --- SRS FR-5, FR-6, FR-7: Employee Management (Add, Search, Update) ---
@app.route("/employees", methods=["GET", "POST"])
@login_required
def employees():
    conn = get_db()
    if request.method == "POST":
        if session.get("role") != "HR_Admin":
            conn.close()
            flash("Error 5.3.4: Only HR Admin can add employees.", "danger")
            return redirect(url_for("employees"))

        emp_id = request.form.get("employee_id", "").strip().upper()
        full_name = request.form.get("full_name", "").strip()
        department = request.form.get("department", "").strip()
        designation = request.form.get("designation", "").strip()
        joining_date = request.form.get("joining_date", "").strip()
        contact_email = request.form.get("contact_email", "").strip()
        contact_phone = request.form.get("contact_phone", "").strip()
        bank_account = request.form.get("bank_account", "").strip()
        status = request.form.get("status", "Active")

        if not all([emp_id, full_name, department, designation, joining_date, contact_email, contact_phone, bank_account]):
            conn.close()
            flash("Error 5.3.2: All employee fields are mandatory.", "danger")
            return redirect(url_for("employees"))

        try:
            conn.execute(
                "INSERT INTO employees VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (emp_id, full_name, department, designation, joining_date, contact_email, contact_phone, bank_account, status),
            )
            log_audit(conn, session["user_id"], "ADD_EMPLOYEE", "Employee", emp_id, f"Added {full_name} ({department})")
            conn.commit()
            flash(f"Employee {emp_id} ({full_name}) added successfully and ready for payroll.", "success")
        except sqlite3.IntegrityError:
            flash(f"Error 5.3.1: Duplicate Employee ID '{emp_id}'.", "danger")
        conn.close()
        return redirect(url_for("employees"))

    # SRS FR-6: Search Employee Function
    q_id = request.args.get("emp_id", "").strip()
    q_name = request.args.get("name", "").strip()
    q_dept = request.args.get("department", "").strip()
    q_status = request.args.get("status", "").strip()

    query = "SELECT * FROM employees WHERE 1=1"
    params = []
    if q_id:
        query += " AND employee_id LIKE ?"
        params.append(f"%{q_id}%")
    if q_name:
        query += " AND full_name LIKE ?"
        params.append(f"%{q_name}%")
    if q_dept:
        query += " AND department = ?"
        params.append(q_dept)
    if q_status:
        query += " AND status = ?"
        params.append(q_status)
    query += " ORDER BY employee_id ASC"

    emp_list = conn.execute(query, params).fetchall()
    conn.close()
    return render_template("employees.html", employees=emp_list, filters={"emp_id": q_id, "name": q_name, "department": q_dept, "status": q_status})


@app.route("/employees/update/<emp_id>", methods=["POST"])
@roles_required("HR_Admin")
def update_employee(emp_id):
    conn = get_db()
    emp = conn.execute("SELECT * FROM employees WHERE employee_id = ?", (emp_id,)).fetchone()
    if not emp:
        conn.close()
        flash("Error 7.3.1: Employee ID does not exist.", "danger")
        return redirect(url_for("employees"))

    full_name = request.form.get("full_name", "").strip()
    department = request.form.get("department", "").strip()
    designation = request.form.get("designation", "").strip()
    contact_email = request.form.get("contact_email", "").strip()
    contact_phone = request.form.get("contact_phone", "").strip()
    bank_account = request.form.get("bank_account", "").strip()
    status = request.form.get("status", "Active")

    if not all([full_name, department, designation, contact_email, contact_phone, bank_account]):
        conn.close()
        flash("Error 7.3.2: Invalid updated information; fields cannot be blank.", "danger")
        return redirect(url_for("employees"))

    conn.execute(
        """
        UPDATE employees
        SET full_name=?, department=?, designation=?, contact_email=?, contact_phone=?, bank_account=?, status=?
        WHERE employee_id=?
        """,
        (full_name, department, designation, contact_email, contact_phone, bank_account, status, emp_id),
    )
    log_audit(conn, session["user_id"], "UPDATE_EMPLOYEE", "Employee", emp_id, f"Updated profile for {full_name}, Status={status}")
    conn.commit()
    conn.close()
    flash(f"Employee {emp_id} updated successfully.", "success")
    return redirect(url_for("employees"))


# --- SRS FR-8: Manage Salary Structure Function ---
@app.route("/salary-structures", methods=["GET", "POST"])
@login_required
def salary_structures():
    conn = get_db()
    if request.method == "POST":
        if session.get("role") != "HR_Admin":
            conn.close()
            flash("Unauthorized: Only HR Admin can manage salary structures.", "danger")
            return redirect(url_for("salary_structures"))

        emp_id = request.form.get("employee_id", "").strip()
        try:
            basic = float(request.form.get("basic_salary", 0))
            hra = float(request.form.get("hra_allowance", 0))
            special = float(request.form.get("special_allowance", 0))
            bonus = float(request.form.get("bonus", 0))
            ot_rate = float(request.form.get("overtime_rate_per_hour", 0))
            pf_pct = float(request.form.get("pf_deduction_pct", 12))
            tax_pct = float(request.form.get("tax_deduction_pct", 5))
            other_ded = float(request.form.get("other_deductions", 0))
        except ValueError:
            conn.close()
            flash("Error 8.3.2: Salary and deduction values must be valid numbers.", "danger")
            return redirect(url_for("salary_structures"))

        eff_start = request.form.get("effective_start", "").strip()
        eff_end = request.form.get("effective_end", "").strip()

        emp = conn.execute("SELECT * FROM employees WHERE employee_id = ?", (emp_id,)).fetchone()
        if not emp:
            conn.close()
            flash("Error 8.3.1: Employee does not exist.", "danger")
            return redirect(url_for("salary_structures"))
        if basic <= 0 or any(v < 0 for v in [hra, special, bonus, ot_rate, pf_pct, tax_pct, other_ded]):
            conn.close()
            flash("Error 8.3.2: Basic salary must be positive and allowances/deductions cannot be negative.", "danger")
            return redirect(url_for("salary_structures"))
        if not eff_start or (eff_end and eff_end < eff_start):
            conn.close()
            flash("Error 8.3.3: Invalid effective start/end dates.", "danger")
            return redirect(url_for("salary_structures"))

        conn.execute(
            """
            INSERT INTO salary_structures
            (employee_id, basic_salary, hra_allowance, special_allowance, bonus, overtime_rate_per_hour,
             pf_deduction_pct, tax_deduction_pct, other_deductions, effective_start, effective_end)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (emp_id, basic, hra, special, bonus, ot_rate, pf_pct, tax_pct, other_ded, eff_start, eff_end or None),
        )
        log_audit(conn, session["user_id"], "SET_SALARY_STRUCTURE", "SalaryStructure", emp_id, f"Basic=₹{basic:,.2f}, Eff={eff_start}")
        conn.commit()
        flash(f"Salary structure saved for {emp_id} ({emp['full_name']}).", "success")
        conn.close()
        return redirect(url_for("salary_structures"))

    employees_list = conn.execute("SELECT employee_id, full_name, department FROM employees ORDER BY employee_id").fetchall()
    structures = conn.execute(
        """
        SELECT s.*, e.full_name, e.department
        FROM salary_structures s
        JOIN employees e ON s.employee_id = e.employee_id
        ORDER BY s.salary_id DESC
        """
    ).fetchall()
    conn.close()
    return render_template("salary_structures.html", employees=employees_list, structures=structures)


# --- SRS FR-9: Record Attendance Function ---
@app.route("/attendance", methods=["GET", "POST"])
@login_required
def attendance():
    conn = get_db()
    if request.method == "POST":
        if session.get("role") != "HR_Admin":
            conn.close()
            flash("Unauthorized: Only HR Admin can record attendance.", "danger")
            return redirect(url_for("attendance"))

        emp_id = request.form.get("employee_id", "").strip()
        att_date = request.form.get("att_date", "").strip()
        status = request.form.get("status", "").strip()
        leave_details = request.form.get("leave_details", "").strip()
        try:
            ot_hours = float(request.form.get("overtime_hours", 0) or 0)
        except ValueError:
            ot_hours = -1

        emp = conn.execute("SELECT * FROM employees WHERE employee_id = ?", (emp_id,)).fetchone()
        if not emp:
            conn.close()
            flash("Error 9.3.1: Employee ID does not exist.", "danger")
            return redirect(url_for("attendance"))
        if not att_date:
            conn.close()
            flash("Error 9.3.2: Invalid attendance date.", "danger")
            return redirect(url_for("attendance"))
        if status not in ("Present", "Absent", "Half-Day", "Paid Leave"):
            conn.close()
            flash("Error 9.3.3: Invalid attendance status.", "danger")
            return redirect(url_for("attendance"))
        if ot_hours < 0:
            conn.close()
            flash("Error 9.3.5: Negative overtime hours are not permitted.", "danger")
            return redirect(url_for("attendance"))

        try:
            conn.execute(
                "INSERT INTO attendance (employee_id, att_date, status, leave_details, overtime_hours) VALUES (?, ?, ?, ?, ?)",
                (emp_id, att_date, status, leave_details, ot_hours),
            )
            log_audit(conn, session["user_id"], "RECORD_ATTENDANCE", "Attendance", f"{emp_id}:{att_date}", f"Status={status}, OT={ot_hours}h")
            conn.commit()
            flash(f"Attendance recorded for {emp_id} on {att_date}.", "success")
        except sqlite3.IntegrityError:
            flash(f"Error 9.3.4: Duplicate attendance record exists for {emp_id} on {att_date}.", "danger")
        conn.close()
        return redirect(url_for("attendance"))

    employees_list = conn.execute("SELECT employee_id, full_name FROM employees WHERE status='Active' ORDER BY employee_id").fetchall()
    records = conn.execute(
        """
        SELECT a.*, e.full_name, e.department
        FROM attendance a
        JOIN employees e ON a.employee_id = e.employee_id
        ORDER BY a.att_date DESC, a.employee_id ASC
        LIMIT 100
        """
    ).fetchall()
    conn.close()
    return render_template("attendance.html", employees=employees_list, records=records)


# --- Helper: SRS FR-10 Salary Calculation Engine ---
def compute_employee_salary(conn, emp_id, start_date, end_date):
    structure = conn.execute(
        """
        SELECT * FROM salary_structures
        WHERE employee_id = ? AND effective_start <= ? AND (effective_end IS NULL OR effective_end >= ?)
        ORDER BY salary_id DESC LIMIT 1
        """,
        (emp_id, end_date, start_date),
    ).fetchone()
    if not structure:
        return None, "Error 10.3.2: No applicable salary structure exists for period."

    att_rows = conn.execute(
        """
        SELECT status, overtime_hours FROM attendance
        WHERE employee_id = ? AND att_date BETWEEN ? AND ?
        """,
        (emp_id, start_date, end_date),
    ).fetchall()
    if not att_rows:
        return None, "Error 10.3.3: Required attendance information is missing for selected period."

    total_days = len(att_rows)
    payable_days = 0.0
    total_ot = 0.0
    for r in att_rows:
        if r["status"] in ("Present", "Paid Leave"):
            payable_days += 1.0
        elif r["status"] == "Half-Day":
            payable_days += 0.5
        total_ot += float(r["overtime_hours"] or 0.0)

    ratio = payable_days / total_days if total_days > 0 else 0
    basic_earned = round(structure["basic_salary"] * ratio, 2)
    allowances_earned = round((structure["hra_allowance"] + structure["special_allowance"]) * ratio, 2)
    overtime_pay = round(total_ot * structure["overtime_rate_per_hour"], 2)
    bonus_amount = round(structure["bonus"], 2) if payable_days > 0 else 0.0

    gross_salary = round(basic_earned + allowances_earned + overtime_pay + bonus_amount, 2)
    pf_deduction = round(basic_earned * (structure["pf_deduction_pct"] / 100.0), 2)
    tax_deduction = round(gross_salary * (structure["tax_deduction_pct"] / 100.0), 2)
    other_deductions = round(structure["other_deductions"], 2)
    total_deductions = round(pf_deduction + tax_deduction + other_deductions, 2)
    net_salary = round(max(0.0, gross_salary - total_deductions), 2)

    return {
        "employee_id": emp_id,
        "total_days": total_days,
        "working_days_payable": payable_days,
        "overtime_hours": total_ot,
        "basic_earned": basic_earned,
        "allowances_earned": allowances_earned,
        "overtime_pay": overtime_pay,
        "bonus_amount": bonus_amount,
        "gross_salary": gross_salary,
        "pf_deduction": pf_deduction,
        "tax_deduction": tax_deduction,
        "other_deductions": other_deductions,
        "total_deductions": total_deductions,
        "net_salary": net_salary,
    }, None


# --- SRS FR-10: Interactive Single-Employee Salary Calculator API ---
@app.route("/api/calculate-salary", methods=["POST"])
@login_required
def api_calculate_salary():
    data = request.get_json() or {}
    emp_id = data.get("employee_id", "").strip()
    start_date = data.get("start_date", "").strip()
    end_date = data.get("end_date", "").strip()

    if not emp_id or not start_date or not end_date or end_date < start_date:
        return jsonify({"ok": False, "error": "Error 10.3.5: Invalid employee or payroll period dates."}), 400

    conn = get_db()
    emp = conn.execute("SELECT * FROM employees WHERE employee_id = ?", (emp_id,)).fetchone()
    if not emp:
        conn.close()
        return jsonify({"ok": False, "error": "Error 10.3.1: Employee does not exist."}), 404

    result, err = compute_employee_salary(conn, emp_id, start_date, end_date)
    conn.close()
    if err:
        return jsonify({"ok": False, "error": err}), 400

    result["employee_name"] = emp["full_name"]
    result["department"] = emp["department"]
    return jsonify({"ok": True, "calculation": result})


# --- SRS FR-11 & FR-12: Generate Payroll & Approve Payroll ---
@app.route("/payroll", methods=["GET", "POST"])
@login_required
def payroll():
    conn = get_db()
    if request.method == "POST":
        if session.get("role") != "HR_Admin":
            conn.close()
            flash("Unauthorized: Only HR Admin can generate payroll runs.", "danger")
            return redirect(url_for("payroll"))

        payroll_period = request.form.get("payroll_period", "").strip()
        start_date = request.form.get("start_date", "").strip()
        end_date = request.form.get("end_date", "").strip()
        dept_filter = request.form.get("department_filter", "ALL").strip() or "ALL"

        if not payroll_period or not start_date or not end_date or end_date < start_date:
            conn.close()
            flash("Error 11.3.1: Invalid payroll period or date range.", "danger")
            return redirect(url_for("payroll"))

        dup = conn.execute(
            "SELECT * FROM payroll_runs WHERE payroll_period = ? AND department_filter = ?",
            (payroll_period, dept_filter),
        ).fetchone()
        if dup:
            conn.close()
            flash(f"Error 11.3.5: Duplicate payroll run already exists for {payroll_period} ({dept_filter}).", "danger")
            return redirect(url_for("payroll"))

        if dept_filter == "ALL":
            emps = conn.execute("SELECT * FROM employees WHERE status='Active'").fetchall()
        else:
            emps = conn.execute("SELECT * FROM employees WHERE status='Active' AND department=?", (dept_filter,)).fetchall()

        if not emps:
            conn.close()
            flash("Error 11.3.2: No eligible active employees found.", "danger")
            return redirect(url_for("payroll"))

        calculated_items = []
        exceptions = []
        for e in emps:
            calc, err = compute_employee_salary(conn, e["employee_id"], start_date, end_date)
            if err:
                exceptions.append(f"{e['employee_id']} ({e['full_name']}): {err}")
            else:
                calculated_items.append(calc)

        if not calculated_items:
            conn.close()
            flash("Error 11.3.3 / 11.3.4: Payroll run aborted. " + "; ".join(exceptions), "danger")
            return redirect(url_for("payroll"))

        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO payroll_runs (payroll_period, start_date, end_date, department_filter, status, created_by, created_date)
            VALUES (?, ?, ?, ?, 'Draft', ?, ?)
            """,
            (payroll_period, start_date, end_date, dept_filter, session["user_id"], datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        payroll_id = cur.lastrowid

        for item in calculated_items:
            cur.execute(
                """
                INSERT INTO payroll_details
                (payroll_id, employee_id, working_days_payable, overtime_hours, basic_earned,
                 allowances_earned, overtime_pay, bonus_amount, gross_salary, pf_deduction,
                 tax_deduction, other_deductions, total_deductions, net_salary)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payroll_id, item["employee_id"], item["working_days_payable"], item["overtime_hours"],
                    item["basic_earned"], item["allowances_earned"], item["overtime_pay"], item["bonus_amount"],
                    item["gross_salary"], item["pf_deduction"], item["tax_deduction"], item["other_deductions"],
                    item["total_deductions"], item["net_salary"],
                ),
            )

        log_audit(conn, session["user_id"], "GENERATE_PAYROLL", "PayrollRun", payroll_id, f"Period={payroll_period}, Dept={dept_filter}, Processed={len(calculated_items)}")
        conn.commit()
        conn.close()

        msg = f"Draft Payroll Run #{payroll_id} created for {len(calculated_items)} employee(s)."
        if exceptions:
            msg += " Exceptions skipped: " + "; ".join(exceptions)
        flash(msg, "success")
        return redirect(url_for("payroll"))

    runs = conn.execute(
        """
        SELECT r.*,
               COUNT(d.payroll_detail_id) as emp_count,
               COALESCE(SUM(d.gross_salary), 0) as total_gross,
               COALESCE(SUM(d.total_deductions), 0) as total_ded,
               COALESCE(SUM(d.net_salary), 0) as total_net
        FROM payroll_runs r
        LEFT JOIN payroll_details d ON r.payroll_id = d.payroll_id
        GROUP BY r.payroll_id
        ORDER BY r.payroll_id DESC
        """
    ).fetchall()

    selected_run_id = request.args.get("run_id", type=int)
    if not selected_run_id and runs:
        selected_run_id = runs[0]["payroll_id"]

    run_details = []
    selected_run = None
    if selected_run_id:
        selected_run = conn.execute("SELECT * FROM payroll_runs WHERE payroll_id = ?", (selected_run_id,)).fetchone()
        run_details = conn.execute(
            """
            SELECT d.*, e.full_name, e.department, e.designation
            FROM payroll_details d
            JOIN employees e ON d.employee_id = e.employee_id
            WHERE d.payroll_id = ?
            ORDER BY d.employee_id
            """,
            (selected_run_id,),
        ).fetchall()

    active_emps = conn.execute("SELECT employee_id, full_name FROM employees WHERE status='Active' ORDER BY employee_id").fetchall()
    conn.close()
    return render_template("payroll.html", runs=runs, selected_run=selected_run, run_details=run_details, employees=active_emps)


# --- SRS FR-12: Approve / Reject Payroll Function ---
@app.route("/payroll/<int:payroll_id>/decision", methods=["POST"])
@login_required
def payroll_decision(payroll_id):
    if session.get("role") not in ("Approver", "HR_Admin"):
        flash("Error 12.3.2: User is not authorized to approve payroll.", "danger")
        return redirect(url_for("payroll", run_id=payroll_id))

    decision = request.form.get("decision", "").strip()
    comments = request.form.get("comments", "").strip()

    conn = get_db()
    run = conn.execute("SELECT * FROM payroll_runs WHERE payroll_id = ?", (payroll_id,)).fetchone()
    if not run:
        conn.close()
        flash("Error 12.3.1: Payroll run ID does not exist.", "danger")
        return redirect(url_for("payroll"))
    if run["status"] != "Draft":
        conn.close()
        flash(f"Error 12.3.3: Payroll run #{payroll_id} is already {run['status']}.", "danger")
        return redirect(url_for("payroll", run_id=payroll_id))
    if decision not in ("Approved", "Rejected"):
        conn.close()
        flash("Invalid approval decision.", "danger")
        return redirect(url_for("payroll", run_id=payroll_id))

    conn.execute(
        """
        UPDATE payroll_runs
        SET status = ?, approved_by = ?, approval_comments = ?, approval_date = ?
        WHERE payroll_id = ?
        """,
        (decision, session["user_id"], comments, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), payroll_id),
    )
    log_audit(conn, session["user_id"], f"PAYROLL_{decision.upper()}", "PayrollRun", payroll_id, f"Decision={decision}. Comments: {comments}")
    conn.commit()
    conn.close()
    flash(f"Payroll Run #{payroll_id} has been {decision}.", "success" if decision == "Approved" else "warning")
    return redirect(url_for("payroll", run_id=payroll_id))


# --- SRS FR-13 & FR-14: Generate Payslip & View Payslip ---
@app.route("/payslips/generate/<int:payroll_id>", methods=["POST"])
@roles_required("HR_Admin", "Approver")
def generate_payslips(payroll_id):
    conn = get_db()
    run = conn.execute("SELECT * FROM payroll_runs WHERE payroll_id = ?", (payroll_id,)).fetchone()
    if not run:
        conn.close()
        flash("Error 13.3.2: Payroll record does not exist.", "danger")
        return redirect(url_for("payroll"))
    if run["status"] != "Approved":
        conn.close()
        flash("Error 13.3.3: Payroll run must be Approved/Finalized before generating payslips.", "danger")
        return redirect(url_for("payroll", run_id=payroll_id))

    details = conn.execute("SELECT * FROM payroll_details WHERE payroll_id = ?", (payroll_id,)).fetchall()
    created_count = 0
    for d in details:
        exists = conn.execute(
            "SELECT 1 FROM payslips WHERE payroll_id = ? AND employee_id = ?",
            (payroll_id, d["employee_id"]),
        ).fetchone()
        if not exists:
            ps_id = f"PS-{payroll_id:03d}-{d['employee_id']}"
            conn.execute(
                "INSERT INTO payslips (payslip_id, payroll_id, employee_id, payroll_period, generated_date) VALUES (?, ?, ?, ?, ?)",
                (ps_id, payroll_id, d["employee_id"], run["payroll_period"], datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
            created_count += 1

    if created_count == 0:
        conn.close()
        flash("Error 13.3.4: Payslips already exist for this payroll run and regeneration is not permitted.", "warning")
        return redirect(url_for("payslips"))

    log_audit(conn, session["user_id"], "GENERATE_PAYSLIPS", "Payslip", payroll_id, f"Generated {created_count} payslips for {run['payroll_period']}")
    conn.commit()
    conn.close()
    flash(f"Generated {created_count} official payslip(s) for {run['payroll_period']}.", "success")
    return redirect(url_for("payslips"))


@app.route("/payslips")
@login_required
def payslips():
    conn = get_db()
    if session.get("role") == "Employee":
        emp_code = session.get("employee_code")
        rows = conn.execute(
            """
            SELECT p.*, e.full_name, e.department, e.designation, d.gross_salary, d.total_deductions, d.net_salary
            FROM payslips p
            JOIN employees e ON p.employee_id = e.employee_id
            JOIN payroll_details d ON p.payroll_id = d.payroll_id AND p.employee_id = d.employee_id
            WHERE p.employee_id = ?
            ORDER BY p.generated_date DESC
            """,
            (emp_code,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT p.*, e.full_name, e.department, e.designation, d.gross_salary, d.total_deductions, d.net_salary
            FROM payslips p
            JOIN employees e ON p.employee_id = e.employee_id
            JOIN payroll_details d ON p.payroll_id = d.payroll_id AND p.employee_id = d.employee_id
            ORDER BY p.generated_date DESC
            """
        ).fetchall()
    conn.close()
    return render_template("payslips.html", payslips=rows)


@app.route("/payslips/<payslip_id>")
@login_required
def view_payslip(payslip_id):
    conn = get_db()
    ps = conn.execute(
        """
        SELECT p.*, e.full_name, e.department, e.designation, e.joining_date, e.bank_account, e.contact_email,
               d.working_days_payable, d.overtime_hours, d.basic_earned, d.allowances_earned,
               d.overtime_pay, d.bonus_amount, d.gross_salary, d.pf_deduction, d.tax_deduction,
               d.other_deductions, d.total_deductions, d.net_salary,
               r.start_date, r.end_date, r.approval_date
        FROM payslips p
        JOIN employees e ON p.employee_id = e.employee_id
        JOIN payroll_details d ON p.payroll_id = d.payroll_id AND p.employee_id = d.employee_id
        JOIN payroll_runs r ON p.payroll_id = r.payroll_id
        WHERE p.payslip_id = ?
        """,
        (payslip_id,),
    ).fetchone()
    conn.close()

    if not ps:
        flash("Error 14.3.3: Payslip does not exist.", "danger")
        return redirect(url_for("payslips"))

    if session.get("role") == "Employee" and session.get("employee_code") != ps["employee_id"]:
        flash("Error 14.3.2: You are not authorized to view another employee's payslip.", "danger")
        return redirect(url_for("payslips"))

    return render_template("payslip_detail.html", ps=ps)


# --- SRS FR-15: Generate Payroll Report Function (HTML + CSV Export) ---
@app.route("/reports")
@login_required
def reports():
    if session.get("role") == "Employee":
        flash("Error 15.3.3: Employees are not authorized to access organizational payroll reports.", "danger")
        return redirect(url_for("dashboard"))

    report_type = request.args.get("report_type", "summary")
    dept = request.args.get("department", "").strip()
    emp_id = request.args.get("employee_id", "").strip()
    export_fmt = request.args.get("export", "").strip()

    conn = get_db()
    query = """
        SELECT r.payroll_id, r.payroll_period, r.status as run_status,
               e.employee_id, e.full_name, e.department, e.designation,
               d.working_days_payable, d.overtime_hours, d.basic_earned, d.allowances_earned,
               d.overtime_pay, d.bonus_amount, d.gross_salary, d.pf_deduction,
               d.tax_deduction, d.other_deductions, d.total_deductions, d.net_salary
        FROM payroll_details d
        JOIN payroll_runs r ON d.payroll_id = r.payroll_id
        JOIN employees e ON d.employee_id = e.employee_id
        WHERE 1=1
    """
    params = []
    if dept:
        query += " AND e.department = ?"
        params.append(dept)
    if emp_id:
        query += " AND e.employee_id = ?"
        params.append(emp_id)
    query += " ORDER BY r.payroll_id DESC, e.employee_id ASC"

    rows = conn.execute(query, params).fetchall()

    dept_summary = conn.execute(
        """
        SELECT e.department,
               COUNT(DISTINCT e.employee_id) as headcount,
               COALESCE(SUM(d.gross_salary), 0) as total_gross,
               COALESCE(SUM(d.total_deductions), 0) as total_deductions,
               COALESCE(SUM(d.net_salary), 0) as total_net
        FROM payroll_details d
        JOIN employees e ON d.employee_id = e.employee_id
        GROUP BY e.department
        """
    ).fetchall()

    if export_fmt == "csv":
        if not rows:
            conn.close()
            flash("Error 15.3.2: No matching payroll records found to export.", "warning")
            return redirect(url_for("reports"))
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "Payroll ID", "Period", "Run Status", "Employee ID", "Employee Name", "Department",
            "Payable Days", "OT Hours", "Basic", "Allowances", "OT Pay", "Bonus",
            "Gross Salary", "PF", "Tax/TDS", "Other Deductions", "Total Deductions", "Net Salary"
        ])
        for r in rows:
            writer.writerow([
                r["payroll_id"], r["payroll_period"], r["run_status"], r["employee_id"],
                r["full_name"], r["department"], r["working_days_payable"], r["overtime_hours"],
                r["basic_earned"], r["allowances_earned"], r["overtime_pay"], r["bonus_amount"],
                r["gross_salary"], r["pf_deduction"], r["tax_deduction"], r["other_deductions"],
                r["total_deductions"], r["net_salary"]
            ])
        log_audit(conn, session["user_id"], "EXPORT_REPORT", "Report", report_type, f"Exported CSV report ({len(rows)} rows)")
        conn.commit()
        conn.close()
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment;filename=payroll_report_{report_type}.csv"},
        )

    conn.close()
    return render_template("reports.html", rows=rows, dept_summary=dept_summary, report_type=report_type, dept=dept, emp_id=emp_id)


# --- SRS FR-16: View Audit Log Function ---
@app.route("/audit-logs")
@login_required
def audit_logs():
    if session.get("role") not in ("HR_Admin", "Approver"):
        flash("Error 16.3.1: User is not authorized to view audit logs.", "danger")
        return redirect(url_for("dashboard"))

    action_filter = request.args.get("action", "").strip()
    entity_filter = request.args.get("entity", "").strip()

    conn = get_db()
    query = """
        SELECT a.*, COALESCE(u.username, 'System/Public') as username
        FROM audit_logs a
        LEFT JOIN users u ON a.user_id = u.user_id
        WHERE 1=1
    """
    params = []
    if action_filter:
        query += " AND a.action LIKE ?"
        params.append(f"%{action_filter}%")
    if entity_filter:
        query += " AND a.entity LIKE ?"
        params.append(f"%{entity_filter}%")
    query += " ORDER BY a.audit_id DESC LIMIT 150"

    logs = conn.execute(query, params).fetchall()
    conn.close()
    return render_template("audit_logs.html", logs=logs, action_filter=action_filter, entity_filter=entity_filter)


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=True)
