import os
import io
import csv
import time
import base64
from flask import Flask, render_template, Response, request, jsonify, send_file
from werkzeug.utils import secure_filename

from core.database import (
    init_db, get_db, get_dashboard_stats, get_entry_logs,
    get_all_students, add_student, delete_student,
    get_all_schedules, add_schedule, delete_schedule,
    get_settings, update_setting, UPLOADS_DIR, SNAPSHOTS_DIR
)
from core.face_recognizer import FaceRecognizer
from core.camera_engine import CameraEngine
from core.email_notifier import EmailNotifier

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('FLASK_SECRET_KEY', 'dev-secret-key-change-me')
app.config['UPLOAD_FOLDER'] = UPLOADS_DIR

# Initialize Database, Face Recognizer, Email Notifier, and Camera
init_db()
recognizer = FaceRecognizer()
notifier = EmailNotifier()
camera = CameraEngine()
camera.start()

def generate_video_stream():
    """Video streaming generator function."""
    while True:
        frame_bytes = camera.get_latest_jpeg()
        if frame_bytes is not None:
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
        time.sleep(0.035)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/video_feed')
def video_feed():
    """Video streaming route for live surveillance."""
    return Response(generate_video_stream(),
                    mimetype='multipart/x-mixed-replace; boundary=frame')

# ----------------- REST API: STATS & LIVE -----------------

@app.route('/api/stats')
def api_stats():
    stats = get_dashboard_stats()
    stats['fps'] = round(camera.fps, 1)
    stats['camera_active'] = camera.is_running
    return jsonify(stats)

@app.route('/api/live_events')
def api_live_events():
    events = camera.get_live_events()
    return jsonify({"events": events, "active_detections": camera.active_detections})

# ----------------- REST API: ENTRY LOGS -----------------

@app.route('/api/entries')
def api_entries():
    limit = int(request.args.get('limit', 50))
    offset = int(request.args.get('offset', 0))
    status = request.args.get('status', 'ALL')
    search = request.args.get('search', '').strip()
    date = request.args.get('date', '').strip()
    
    result = get_entry_logs(limit=limit, offset=offset, status=status, search=search, date=date)
    return jsonify(result)

@app.route('/api/export/csv')
def export_csv():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, student_name, roll_no, timestamp, status, class_name, classroom, email_sent, notes FROM entry_logs ORDER BY id DESC")
    rows = c.fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Log ID", "Student Name", "Roll Number", "Timestamp", "Status", "Class Scheduled", "Classroom", "Email Alert Sent", "Notes"])

    for row in rows:
        writer.writerow([
            row['id'],
            row['student_name'],
            row['roll_no'] or 'N/A',
            row['timestamp'],
            row['status'],
            row['class_name'] or 'N/A',
            row['classroom'] or 'N/A',
            "Yes" if row['email_sent'] else "No",
            row['notes'] or ''
        ])

    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=edugard_attendance_logs.csv"}
    )

# ----------------- REST API: EMAIL DISPATCH -----------------

@app.route('/api/send_email', methods=['POST'])
def api_send_email():
    """
    Public REST API to send custom emails or test notifications.
    Accepts JSON or Form payload:
      - to: Recipient email (optional, defaults to settings)
      - subject: Subject line (optional)
      - message / text: Text content
      - html: Optional HTML body
    """
    data = request.json or request.form.to_dict() or {}
    
    to_email = data.get('to') or data.get('recipient')
    subject = data.get('subject') or "[EduGard Alert] Security Notification"
    text_body = data.get('message') or data.get('text') or "Test message from EduGard AI System."
    html_body = data.get('html')

    # If student info is passed, format automatically
    student_name = data.get('student_name')
    if student_name:
        roll_no = data.get('roll_no', 'N/A')
        class_name = data.get('class_name', 'Active Lecture')
        classroom = data.get('classroom', 'Room 101')
        start_t = data.get('start_time', '09:00')
        end_t = data.get('end_time', '18:00')
        
        subject = f"[EduGard ALERT] Student Outside Class: {student_name} ({roll_no})"
        text_body = f"EduGard Alert: {student_name} ({roll_no}) detected outside {class_name} ({classroom}) during scheduled hours ({start_t} - {end_t})."

    success, message, status_code = notifier.send_direct_email(
        to_email=to_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body
    )

    return jsonify({
        "success": success,
        "message": message,
        "status_code": status_code,
        "recipient": to_email or "default configured recipient",
        "subject": subject
    }), (200 if success else (status_code if status_code >= 400 else 500))

@app.route('/api/send_alert_email', methods=['POST'])
def api_send_alert_email():
    """
    Trigger a structured security alert email for a student outside class.
    """
    data = request.json or request.form.to_dict() or {}
    student_name = data.get('student_name', 'Prince kumar')
    roll_no = data.get('roll_no', 'CS-2024-001')
    class_name = data.get('class_name', 'Math 101')
    classroom = data.get('classroom', 'Lecture Hall A')
    start_t = data.get('start_time', '09:00')
    end_t = data.get('end_time', '18:00')
    to_email = data.get('to')

    success, msg, code = notifier.send_direct_email(
        to_email=to_email,
        subject=f"[EduGard ALERT] Student Outside Class: {student_name} ({roll_no})",
        text_body=f"Alert: {student_name} was detected roaming outside during {class_name} hours."
    )

    return jsonify({"success": success, "message": msg, "code": code})

# ----------------- REST API: STUDENTS -----------------

@app.route('/api/students', methods=['GET'])
def api_get_students():
    students = get_all_students()
    return jsonify({"students": students})

@app.route('/api/students', methods=['POST'])
def api_add_student():
    name = request.form.get('name', '').strip()
    roll_no = request.form.get('roll_no', '').strip()
    email = request.form.get('email', '').strip()
    department = request.form.get('department', 'Computer Science').strip()
    photo_file = request.files.get('photo')
    captured_base64 = request.form.get('captured_image')

    if not name or not roll_no:
        return jsonify({"success": False, "error": "Name and Roll Number are required."}), 400

    saved_photo_path = ""
    full_disk_path = ""

    # Case 1: File upload
    if photo_file and photo_file.filename != '':
        filename = secure_filename(f"{roll_no}_{photo_file.filename}")
        full_disk_path = os.path.join(UPLOADS_DIR, filename)
        photo_file.save(full_disk_path)
        saved_photo_path = f"/static/uploads/{filename}"

    # Case 2: Base64 capture from webcam
    elif captured_base64:
        try:
            if ',' in captured_base64:
                captured_base64 = captured_base64.split(',')[1]
            img_data = base64.b64decode(captured_base64)
            filename = f"{roll_no}_captured_{int(time.time())}.jpg"
            full_disk_path = os.path.join(UPLOADS_DIR, filename)
            with open(full_disk_path, 'wb') as f:
                f.write(img_data)
            saved_photo_path = f"/static/uploads/{filename}"
        except Exception as e:
            return jsonify({"success": False, "error": f"Failed to process captured image: {e}"}), 400

    student_id = add_student(name, roll_no, email, department, saved_photo_path)
    
    student_dict = {
        'id': student_id,
        'name': name,
        'roll_no': roll_no,
        'email': email,
        'department': department,
        'photo_path': saved_photo_path
    }
    
    if full_disk_path and os.path.exists(full_disk_path):
        success, msg = recognizer.enroll_new_student(student_dict, full_disk_path)
        if not success:
            print(f"[Warning] Face enrollment warning: {msg}")

    return jsonify({"success": True, "student_id": student_id, "photo_path": saved_photo_path})

@app.route('/api/students/<int:student_id>', methods=['DELETE'])
def api_delete_student(student_id):
    delete_student(student_id)
    recognizer.load_all_faces()
    return jsonify({"success": True})

# ----------------- REST API: SCHEDULES -----------------

@app.route('/api/schedules', methods=['GET'])
def api_get_schedules():
    schedules = get_all_schedules()
    return jsonify({"schedules": schedules})

@app.route('/api/schedules', methods=['POST'])
def api_add_schedule():
    data = request.json or request.form
    student_id = data.get('student_id')
    class_name = data.get('class_name', '').strip()
    classroom = data.get('classroom', 'Room 101').strip()
    days = data.get('days', 'Mon,Tue,Wed,Thu,Fri').strip()
    start_time = data.get('class_start_time', '').strip()
    end_time = data.get('class_end_time', '').strip()

    if not student_id or not class_name or not start_time or not end_time:
        return jsonify({"success": False, "error": "Missing required schedule fields."}), 400

    sched_id = add_schedule(student_id, class_name, classroom, days, start_time, end_time)
    return jsonify({"success": True, "schedule_id": sched_id})

@app.route('/api/schedules/<int:schedule_id>', methods=['DELETE'])
def api_delete_schedule(schedule_id):
    delete_schedule(schedule_id)
    return jsonify({"success": True})

# ----------------- REST API: SETTINGS & CONTROLS -----------------

@app.route('/api/settings', methods=['GET'])
def api_get_settings():
    settings = get_settings()
    return jsonify(settings)

@app.route('/api/settings', methods=['POST'])
def api_update_settings():
    data = request.json or {}
    for k, v in data.items():
        update_setting(k, v)
    return jsonify({"success": True})

@app.route('/api/camera/snapshot', methods=['POST'])
def api_take_snapshot():
    path = camera.trigger_instant_snapshot()
    if path:
        return jsonify({"success": True, "snapshot_url": path})
    return jsonify({"success": False, "error": "Camera not available"}), 400

@app.route('/api/camera/toggle_overlay', methods=['POST'])
def api_toggle_overlay():
    camera.show_overlay = not camera.show_overlay
    return jsonify({"success": True, "overlay_enabled": camera.show_overlay})

if __name__ == '__main__':
    print("\n=======================================================")
    print(" EduGard AI Smart Campus & Surveillance Server")
    print(" Running at: http://127.0.0.1:5000")
    print("=======================================================\n")
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
