import sqlite3
import os
import json
import shutil
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, 'student_schedule.db')
SNAPSHOTS_DIR = os.path.join(BASE_DIR, 'static', 'snapshots')
UPLOADS_DIR = os.path.join(BASE_DIR, 'static', 'uploads')

os.makedirs(SNAPSHOTS_DIR, exist_ok=True)
os.makedirs(UPLOADS_DIR, exist_ok=True)

# Copy root Prince.png into static/uploads if exists
prince_root = os.path.join(BASE_DIR, "Prince.png")
prince_upload = os.path.join(UPLOADS_DIR, "Prince.png")
if os.path.exists(prince_root) and not os.path.exists(prince_upload):
    try:
        shutil.copyfile(prince_root, prince_upload)
    except Exception as e:
        print(f"[DB] Error copying Prince.png: {e}")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    
    # 1. Students table
    c.execute('''
    CREATE TABLE IF NOT EXISTS students (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        roll_no TEXT UNIQUE,
        email TEXT,
        department TEXT DEFAULT 'Computer Science',
        photo_path TEXT,
        created_at TEXT NOT NULL
    )
    ''')
    
    # 2. Check and migrate schedules table
    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schedules'")
    if not c.fetchone():
        c.execute('''
        CREATE TABLE schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            student_name TEXT,
            class_name TEXT NOT NULL,
            classroom TEXT DEFAULT 'Room 101',
            days TEXT DEFAULT 'Mon,Tue,Wed,Thu,Fri,Sat,Sun',
            class_start_time TEXT NOT NULL,
            class_end_time TEXT NOT NULL,
            FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
        )
        ''')
    else:
        # Check existing columns in schedules table
        cols = [row[1] for row in c.execute("PRAGMA table_info(schedules)").fetchall()]
        if 'classroom' not in cols:
            try:
                c.execute("ALTER TABLE schedules ADD COLUMN classroom TEXT DEFAULT 'Room 101'")
            except Exception as e:
                print(f"[DB] Migration classroom error: {e}")
        if 'days' not in cols:
            try:
                c.execute("ALTER TABLE schedules ADD COLUMN days TEXT DEFAULT 'Mon,Tue,Wed,Thu,Fri,Sat,Sun'")
            except Exception as e:
                print(f"[DB] Migration days error: {e}")
        if 'id' not in cols:
            # Recreate with proper autoincrement id
            c.execute("ALTER TABLE schedules RENAME TO old_schedules")
            c.execute('''
            CREATE TABLE schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                student_name TEXT,
                class_name TEXT NOT NULL,
                classroom TEXT DEFAULT 'Room 101',
                days TEXT DEFAULT 'Mon,Tue,Wed,Thu,Fri,Sat,Sun',
                class_start_time TEXT NOT NULL,
                class_end_time TEXT NOT NULL
            )
            ''')
            # Copy data over safely
            try:
                c.execute("""
                    INSERT INTO schedules (student_id, student_name, class_name, classroom, days, class_start_time, class_end_time)
                    SELECT student_id, student_name, class_name, 'Room 101', 'Mon,Tue,Wed,Thu,Fri,Sat,Sun', class_start_time, class_end_time
                    FROM old_schedules
                """)
                c.execute("DROP TABLE old_schedules")
            except Exception as e:
                print(f"[DB] Recreate schedules copy error: {e}")
    
    # 3. Entry Logs table
    c.execute('''
    CREATE TABLE IF NOT EXISTS entry_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        student_id INTEGER,
        student_name TEXT NOT NULL,
        roll_no TEXT,
        timestamp TEXT NOT NULL,
        status TEXT NOT NULL,
        class_name TEXT,
        classroom TEXT,
        snapshot_path TEXT,
        email_sent INTEGER DEFAULT 0,
        notes TEXT
    )
    ''')
    
    # 4. Settings table
    c.execute('''
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )
    ''')
    
    default_settings = {
        'mailgun_api_key': os.getenv('MAILGUN_API_KEY', ''),
        'mailgun_domain': os.getenv('MAILGUN_DOMAIN', ''),
        'alert_email_to': os.getenv('ALERT_EMAIL_TO', ''),
        'alert_cooldown': '60',
        'recognition_tolerance': '0.55',
        'sound_alert_enabled': 'true',
        'camera_fps': '25'
    }
    for k, v in default_settings.items():
        c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
        
    # Check Prince kumar
    c.execute("SELECT id, photo_path FROM students WHERE name = ?", ("Prince kumar",))
    prince = c.fetchone()
    prince_photo_rel = "/static/uploads/Prince.png" if os.path.exists(prince_upload) else ""
    
    if not prince:
        now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        c.execute("""
            INSERT INTO students (name, roll_no, email, department, photo_path, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, ("Prince kumar", "CS-2024-001", "prince.pk962004@gmail.com", "Computer Science & AI", prince_photo_rel, now_str))
        student_id = c.lastrowid
    else:
        student_id = prince['id']
        if prince['photo_path'] != prince_photo_rel and prince_photo_rel:
            c.execute("UPDATE students SET photo_path = ? WHERE id = ?", (prince_photo_rel, student_id))
        
    # Ensure default schedule exists
    c.execute("SELECT COUNT(*) as count FROM schedules WHERE student_id = ?", (student_id,))
    if c.fetchone()['count'] == 0:
        c.execute("""
            INSERT INTO schedules (student_id, student_name, class_name, classroom, days, class_start_time, class_end_time)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (student_id, "Prince kumar", "Math 101", "Lecture Hall A", "Mon,Tue,Wed,Thu,Fri,Sat,Sun", "09:00", "18:00"))
        
    conn.commit()
    conn.close()

# ----------------- ENTRY LOGS -----------------

def log_entry(student_id, student_name, roll_no, status, class_name, classroom, snapshot_path, email_sent=0, notes=""):
    try:
        conn = get_db()
        c = conn.cursor()
        now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        c.execute("""
            INSERT INTO entry_logs (student_id, student_name, roll_no, timestamp, status, class_name, classroom, snapshot_path, email_sent, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (student_id, student_name, roll_no, now_str, status, class_name, classroom, snapshot_path, email_sent, notes))
        conn.commit()
        log_id = c.lastrowid
        conn.close()
        return log_id
    except Exception as e:
        print(f"[DB Error] log_entry: {e}")
        return None

def get_entry_logs(limit=100, offset=0, status=None, search=None, date=None):
    try:
        conn = get_db()
        c = conn.cursor()
        
        query = "SELECT * FROM entry_logs WHERE 1=1"
        params = []
        
        if status and status != 'ALL':
            query += " AND status = ?"
            params.append(status)
            
        if search:
            query += " AND (student_name LIKE ? OR roll_no LIKE ? OR class_name LIKE ?)"
            wildcard = f"%{search}%"
            params.extend([wildcard, wildcard, wildcard])
            
        if date:
            query += " AND timestamp LIKE ?"
            params.append(f"{date}%")
            
        query += " ORDER BY id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        
        c.execute(query, params)
        rows = [dict(row) for row in c.fetchall()]
        
        count_query = "SELECT COUNT(*) as total FROM entry_logs WHERE 1=1"
        count_params = []
        if status and status != 'ALL':
            count_query += " AND status = ?"
            count_params.append(status)
        if search:
            count_query += " AND (student_name LIKE ? OR roll_no LIKE ? OR class_name LIKE ?)"
            wildcard = f"%{search}%"
            count_params.extend([wildcard, wildcard, wildcard])
        if date:
            count_query += " AND timestamp LIKE ?"
            count_params.append(f"{date}%")
            
        c.execute(count_query, count_params)
        total = c.fetchone()['total']
        
        conn.close()
        return {"entries": rows, "total": total}
    except Exception as e:
        print(f"[DB Error] get_entry_logs: {e}")
        return {"entries": [], "total": 0}

# ----------------- STATS -----------------

def get_dashboard_stats():
    try:
        conn = get_db()
        c = conn.cursor()
        today_str = datetime.now().strftime('%Y-%m-%d')
        
        c.execute("SELECT COUNT(*) as cnt FROM entry_logs WHERE timestamp LIKE ?", (f"{today_str}%",))
        total_scans_today = c.fetchone()['cnt']
        
        c.execute("SELECT COUNT(*) as cnt FROM entry_logs WHERE timestamp LIKE ? AND status = 'VIOLATION'", (f"{today_str}%",))
        violations_today = c.fetchone()['cnt']
        
        c.execute("SELECT COUNT(*) as cnt FROM students")
        total_students = c.fetchone()['cnt']
        
        c.execute("SELECT COUNT(*) as cnt FROM schedules")
        total_schedules = c.fetchone()['cnt']
        
        c.execute("SELECT COUNT(*) as cnt FROM entry_logs WHERE timestamp LIKE ? AND email_sent = 1", (f"{today_str}%",))
        emails_sent_today = c.fetchone()['cnt']
        
        c.execute("""
            SELECT strftime('%H:00', timestamp) as hour, 
                   SUM(CASE WHEN status = 'VIOLATION' THEN 1 ELSE 0 END) as violations,
                   SUM(CASE WHEN status != 'VIOLATION' THEN 1 ELSE 0 END) as normal
            FROM entry_logs
            WHERE timestamp LIKE ?
            GROUP BY hour
            ORDER BY hour ASC
        """, (f"{today_str}%",))
        hourly_data = [dict(row) for row in c.fetchall()]
        
        conn.close()
        return {
            "total_scans_today": total_scans_today,
            "violations_today": violations_today,
            "total_students": total_students,
            "total_schedules": total_schedules,
            "emails_sent_today": emails_sent_today,
            "hourly_data": hourly_data
        }
    except Exception as e:
        print(f"[DB Error] get_dashboard_stats: {e}")
        return {
            "total_scans_today": 0,
            "violations_today": 0,
            "total_students": 0,
            "total_schedules": 0,
            "emails_sent_today": 0,
            "hourly_data": []
        }

# ----------------- STUDENTS -----------------

def get_all_students():
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("""
            SELECT s.*, 
                   (SELECT COUNT(*) FROM schedules sc WHERE sc.student_id = s.id) as schedule_count
            FROM students s
            ORDER BY s.id DESC
        """)
        students = [dict(row) for row in c.fetchall()]
        conn.close()
        return students
    except Exception as e:
        print(f"[DB Error] get_all_students: {e}")
        return []

def add_student(name, roll_no, email, department, photo_path=""):
    conn = get_db()
    c = conn.cursor()
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    c.execute("""
        INSERT INTO students (name, roll_no, email, department, photo_path, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (name, roll_no, email, department, photo_path, now_str))
    conn.commit()
    student_id = c.lastrowid
    conn.close()
    return student_id

def delete_student(student_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM schedules WHERE student_id = ?", (student_id,))
    c.execute("DELETE FROM students WHERE id = ?", (student_id,))
    conn.commit()
    conn.close()
    return True

# ----------------- SCHEDULES -----------------

def get_all_schedules():
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("""
            SELECT sc.*, s.name as student_name, s.roll_no as student_roll
            FROM schedules sc
            LEFT JOIN students s ON sc.student_id = s.id
            ORDER BY sc.class_start_time ASC
        """)
        schedules = [dict(row) for row in c.fetchall()]
        conn.close()
        return schedules
    except Exception as e:
        print(f"[DB Error] get_all_schedules: {e}")
        return []

def add_schedule(student_id, class_name, classroom, days, start_time, end_time):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT name FROM students WHERE id = ?", (student_id,))
    st = c.fetchone()
    student_name = st['name'] if st else "Student"
    
    c.execute("""
        INSERT INTO schedules (student_id, student_name, class_name, classroom, days, class_start_time, class_end_time)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (student_id, student_name, class_name, classroom, days, start_time, end_time))
    conn.commit()
    sched_id = c.lastrowid
    conn.close()
    return sched_id

def delete_schedule(schedule_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
    conn.commit()
    conn.close()
    return True

def check_student_schedule(student_id):
    """
    Returns (is_class_time, class_name, classroom, start_time, end_time)
    """
    try:
        conn = get_db()
        c = conn.cursor()
        current_time = datetime.now().strftime('%H:%M')
        current_day = datetime.now().strftime('%a')
        
        c.execute("""
            SELECT class_name, classroom, days, class_start_time, class_end_time 
            FROM schedules 
            WHERE student_id = ?
        """, (student_id,))
        schedules = c.fetchall()
        conn.close()
        
        for sched in schedules:
            c_name = sched['class_name']
            c_room = sched['classroom'] or 'Room 101'
            days = sched['days'] or ''
            start = sched['class_start_time']
            end = sched['class_end_time']
            
            if days and current_day not in days and 'Sun' not in days and 'Sat' not in days:
                continue
                
            if start <= current_time <= end:
                return True, c_name, c_room, start, end
                
        if schedules:
            latest = schedules[0]
            return False, latest['class_name'], latest['classroom'] or 'Room 101', latest['class_start_time'], latest['class_end_time']
            
        return False, "Free Time", "Campus", "00:00", "00:00"
    except Exception as e:
        print(f"[DB Error] check_student_schedule: {e}")
        return False, "Free Time", "Campus", "00:00", "00:00"

# ----------------- SETTINGS -----------------

def get_settings():
    try:
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT key, value FROM settings")
        settings = {row['key']: row['value'] for row in c.fetchall()}
        conn.close()
        return settings
    except Exception as e:
        print(f"[DB Error] get_settings: {e}")
        return {}

def update_setting(key, value):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()
