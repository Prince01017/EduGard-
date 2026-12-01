"""
EduGard - AI Smart Campus Surveillance & Student Attendance (Standalone CLI / OpenCV Mode)
Shares the unified database, face recognition engine, snapshot logging, and alert system.
"""

import cv2
import time
import os
from datetime import datetime

from core.database import (
    init_db, log_entry, check_student_schedule,
    get_settings, SNAPSHOTS_DIR
)
from core.face_recognizer import FaceRecognizer
from core.email_notifier import EmailNotifier
import face_recognition

def main():
    print("\n=======================================================")
    print(" EduGard AI Smart Campus & Surveillance System")
    print(" Standalone OpenCV Monitoring Mode")
    print("=======================================================\n")

    # Initialize Database
    init_db()

    # Initialize Face Recognizer & Notifier
    recognizer = FaceRecognizer()
    notifier = EmailNotifier()

    print(f"[EduGard] Enrolled {len(recognizer.known_encodings)} face(s) in active database.")
    
    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW if os.name == 'nt' else cv2.CAP_ANY)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0)

    if not cap.isOpened():
        print("[!] ERROR: Could not open camera device 0.")
        return

    print("\n[+] Surveillance Active. Press 'Q' inside camera window to exit.\n")

    frame_count = 0
    process_every_n_frames = 2
    face_locations = []
    face_results = []
    last_log_time = {}
    LOG_DEBOUNCE_SECONDS = 15

    while True:
        ret, frame = cap.read()
        if not ret:
            print("[!] Failed to grab frame from camera.")
            time.sleep(0.1)
            continue

        frame_count += 1
        settings = get_settings()
        tolerance = float(settings.get('recognition_tolerance', 0.55))

        # Face Recognition
        if frame_count % process_every_n_frames == 0:
            small_frame = cv2.resize(frame, (0, 0), fx=0.5, fy=0.5)
            rgb_small = cv2.cvtColor(small_frame, cv2.COLOR_BGR2RGB)

            face_locations = face_recognition.face_locations(rgb_small)
            encodings = face_recognition.face_encodings(rgb_small, face_locations)

            face_results = []
            now_epoch = time.time()

            for face_enc in encodings:
                is_match, student, distance = recognizer.match_face(face_enc, tolerance=tolerance)

                if is_match and student:
                    student_id = student['id']
                    student_name = student['name']
                    roll_no = student.get('roll_no', 'N/A')

                    is_class_time, class_name, classroom, start_t, end_t = check_student_schedule(student_id)

                    if is_class_time:
                        status = "VIOLATION"
                        status_text = f"ALERT: Outside {class_name} ({start_t}-{end_t})"
                        is_alert = True
                    else:
                        status = "FREE_TIME"
                        status_text = f"Free Time ({class_name})"
                        is_alert = False

                    # Log entry with debounce
                    last_logged = last_log_time.get(student_id, 0)
                    if (now_epoch - last_logged) >= LOG_DEBOUNCE_SECONDS:
                        last_log_time[student_id] = now_epoch

                        timestamp_clean = datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]
                        snapshot_filename = f"snap_{student_id}_{timestamp_clean}.jpg"
                        snapshot_disk_path = os.path.join(SNAPSHOTS_DIR, snapshot_filename)
                        snapshot_rel_url = f"/static/snapshots/{snapshot_filename}"
                        cv2.imwrite(snapshot_disk_path, frame)

                        email_sent = 0
                        if is_alert:
                            notifier.send_violation_alert_async(
                                student_name, roll_no, class_name, classroom, start_t, end_t
                            )
                            email_sent = 1

                        log_entry(
                            student_id=student_id,
                            student_name=student_name,
                            roll_no=roll_no,
                            status=status,
                            class_name=class_name,
                            classroom=classroom,
                            snapshot_path=snapshot_rel_url,
                            email_sent=email_sent,
                            notes=f"Confidence: {round((1-distance)*100, 1)}%"
                        )
                        print(f"[{status}] Logged entry for: {student_name} ({roll_no}) at {datetime.now().strftime('%I:%M:%S %p')}")

                    face_results.append({
                        "name": student_name,
                        "roll_no": roll_no,
                        "status": status,
                        "status_text": status_text,
                        "is_alert": is_alert,
                        "confidence": round((1 - distance) * 100, 1)
                    })

                else:
                    # Unregistered
                    status = "UNREGISTERED"
                    status_text = "Unregistered Person"

                    last_logged = last_log_time.get("unknown", 0)
                    if (now_epoch - last_logged) >= LOG_DEBOUNCE_SECONDS * 2:
                        last_log_time["unknown"] = now_epoch
                        timestamp_clean = datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]
                        snapshot_filename = f"snap_unknown_{timestamp_clean}.jpg"
                        snapshot_disk_path = os.path.join(SNAPSHOTS_DIR, snapshot_filename)
                        snapshot_rel_url = f"/static/snapshots/{snapshot_filename}"
                        cv2.imwrite(snapshot_disk_path, frame)

                        log_entry(
                            student_id=None,
                            student_name="Unknown Person",
                            roll_no="N/A",
                            status=status,
                            class_name="N/A",
                            classroom="N/A",
                            snapshot_path=snapshot_rel_url,
                            email_sent=0,
                            notes="Unrecognized face detected"
                        )
                        print(f"[UNREGISTERED] Unknown person detected at {datetime.now().strftime('%I:%M:%S %p')}")

                    face_results.append({
                        "name": "Unknown",
                        "roll_no": "N/A",
                        "status": status,
                        "status_text": status_text,
                        "is_alert": False,
                        "confidence": 0
                    })

        # Draw annotations
        display_frame = frame.copy()
        h, w, _ = display_frame.shape

        for (top, right, bottom, left), res in zip(face_locations, face_results):
            top *= 2
            right *= 2
            bottom *= 2
            left *= 2

            color = (0, 0, 240) if res['is_alert'] else ((0, 220, 100) if res['status'] == 'FREE_TIME' else (0, 165, 255))

            cv2.rectangle(display_frame, (left, top), (right, bottom), color, 2)
            label = f"{res['name']} ({res['confidence']}%)" if res['confidence'] > 0 else res['name']
            cv2.rectangle(display_frame, (left, bottom), (right, bottom + 30), color, cv2.FILLED)
            cv2.putText(display_frame, label, (left + 6, bottom + 20),
                        cv2.FONT_HERSHEY_DUPLEX, 0.6, (255, 255, 255), 1)

            if res['status_text']:
                cv2.putText(display_frame, res['status_text'], (max(10, left - 10), max(25, top - 10)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)

        # Status Bar
        now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        cv2.rectangle(display_frame, (0, 0), (w, 35), (15, 23, 42), -1)
        cv2.putText(display_frame, f"EduGard AI Surveillance | {now_str} | Press 'Q' to Exit", (15, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (200, 220, 240), 1)

        cv2.imshow("EduGard AI Surveillance System", display_frame)

        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()
    print("[EduGard] Surveillance system stopped cleanly.")

if __name__ == '__main__':
    main()