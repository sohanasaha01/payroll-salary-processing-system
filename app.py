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
DB_PATH = (
    "/tmp/payroll.db"
    if os.environ.get("RENDER")
    else os.path.join(os.path.dirname(__file__), "payroll.db")
)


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


init_db()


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