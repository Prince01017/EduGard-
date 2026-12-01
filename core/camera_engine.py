import cv2
import time
import os
import threading
import numpy as np
from datetime import datetime
from collections import deque
import face_recognition

from .database import log_entry, check_student_schedule, get_settings, SNAPSHOTS_DIR
from .face_recognizer import FaceRecognizer
from .email_notifier import EmailNotifier

class CameraEngine:
    _instance = None
    _lock = threading.RLock()

    def __new__(cls, camera_index=0):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(CameraEngine, cls).__new__(cls)
                cls._instance.camera_index = camera_index
                cls._instance.cap = None
                cls._instance.is_running = False
                cls._instance.thread = None
                cls._instance.current_frame = None
                cls._instance.processed_frame = None
                cls._instance.live_events = deque(maxlen=50)
                
                # Smart Presence Session Tracker:
                # { key: {'last_seen': epoch, 'status': str, 'email_sent': bool} }
                cls._instance.active_sessions = {}
                cls._instance.SESSION_TIMEOUT_SECONDS = 90  # 90s absence ends a presence session
                
                cls._instance.show_overlay = True
                cls._instance.active_detections = []
                cls._instance.fps = 0
                cls._instance.frame_count = 0
                cls._instance.last_fps_calc = time.time()
                cls._instance.recognizer = FaceRecognizer()
                cls._instance.notifier = EmailNotifier()
            return cls._instance

    def start(self):
        with self._lock:
            if not self.is_running:
                self.is_running = True
                self.thread = threading.Thread(target=self._capture_loop, daemon=True)
                self.thread.start()
                print("[CameraEngine] Background surveillance engine started.")

    def stop(self):
        with self._lock:
            self.is_running = False
        if self.thread:
            self.thread.join(timeout=2)
        if self.cap and self.cap.isOpened():
            self.cap.release()
        print("[CameraEngine] Camera engine stopped.")

    def _create_placeholder_frame(self, message="Initializing Camera..."):
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        frame[:] = (15, 23, 42)
        cv2.putText(frame, "EduGard AI Surveillance", (160, 220), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 242, 254), 2)
        cv2.putText(frame, message, (190, 260), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (148, 163, 184), 1)
        return frame

    def _open_camera(self):
        try:
            if self.cap is not None and self.cap.isOpened():
                self.cap.release()
            
            cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW if os.name == 'nt' else cv2.CAP_ANY)
            if not cap.isOpened():
                cap = cv2.VideoCapture(self.camera_index)

            if cap.isOpened():
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                return cap
        except Exception as e:
            print(f"[CameraEngine] Failed to open camera: {e}")
        return None

    def _capture_loop(self):
        self.processed_frame = self._create_placeholder_frame("Connecting to Camera...")
        self.cap = self._open_camera()

        process_every_n_frames = 2
        frame_idx = 0
        face_locations = []
        face_results = []

        while self.is_running:
            try:
                if self.cap is None or not self.cap.isOpened():
                    self.processed_frame = self._create_placeholder_frame("Waiting for Camera...")
                    time.sleep(1)
                    self.cap = self._open_camera()
                    continue

                ret, frame = self.cap.read()
                if not ret:
                    time.sleep(0.04)
                    continue

                frame_idx += 1
                self.frame_count += 1

                now = time.time()
                if now - self.last_fps_calc >= 1.0:
                    self.fps = self.frame_count / (now - self.last_fps_calc)
                    self.frame_count = 0
                    self.last_fps_calc = now

                self.current_frame = frame.copy()
                settings = get_settings()
                tolerance = float(settings.get('recognition_tolerance', 0.55))

                if frame_idx % process_every_n_frames == 0:
                    small_frame = cv2.resize(frame, (0, 0), fx=0.5, fy=0.5)
                    rgb_small = cv2.cvtColor(small_frame, cv2.COLOR_BGR2RGB)

                    face_locations = face_recognition.face_locations(rgb_small)
                    encodings = face_recognition.face_encodings(rgb_small, face_locations)

                    face_results = []
                    current_time_epoch = time.time()

                    # Clean expired presence sessions (gone for > 90s)
                    expired_keys = [
                        k for k, v in self.active_sessions.items()
                        if (current_time_epoch - v['last_seen']) > self.SESSION_TIMEOUT_SECONDS
                    ]
                    for k in expired_keys:
                        del self.active_sessions[k]

                    for face_enc in encodings:
                        is_match, student, distance = self.recognizer.match_face(face_enc, tolerance=tolerance)

                        if is_match and student:
                            student_id = student['id']
                            student_name = student['name']
                            roll_no = student.get('roll_no', 'N/A')

                            is_class_time, class_name, classroom, start_t, end_t = check_student_schedule(student_id)

                            if is_class_time:
                                status = "VIOLATION"
                                status_text = f"ALERT: In {class_name} ({start_t}-{end_t})"
                                is_alert = True
                            else:
                                status = "FREE_TIME"
                                status_text = f"Free Time ({class_name})"
                                is_alert = False

                            session_key = f"student_{student_id}"
                            is_new_session = (
                                session_key not in self.active_sessions or 
                                (current_time_epoch - self.active_sessions[session_key]['last_seen']) > self.SESSION_TIMEOUT_SECONDS or
                                self.active_sessions[session_key]['status'] != status
                            )

                            # LOG ONLY ONCE per entry session
                            if is_new_session:
                                self.active_sessions[session_key] = {
                                    'last_seen': current_time_epoch,
                                    'status': status,
                                    'email_sent': False
                                }

                                timestamp_clean = datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]
                                snapshot_filename = f"snap_{student_id}_{timestamp_clean}.jpg"
                                snapshot_disk_path = os.path.join(SNAPSHOTS_DIR, snapshot_filename)
                                snapshot_rel_url = f"/static/snapshots/{snapshot_filename}"
                                cv2.imwrite(snapshot_disk_path, frame)

                                email_sent = 0
                                # Send exactly ONE email per violation incident
                                if is_alert:
                                    self.notifier.send_violation_alert_async(
                                        student_name, roll_no, class_name, classroom, start_t, end_t
                                    )
                                    email_sent = 1
                                    self.active_sessions[session_key]['email_sent'] = True

                                log_id = log_entry(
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

                                self.live_events.appendleft({
                                    "id": log_id,
                                    "student_id": student_id,
                                    "student_name": student_name,
                                    "roll_no": roll_no,
                                    "status": status,
                                    "class_name": class_name,
                                    "classroom": classroom,
                                    "schedule": f"{start_t} - {end_t}",
                                    "timestamp": datetime.now().strftime('%I:%M:%S %p'),
                                    "snapshot_url": snapshot_rel_url,
                                    "is_alert": is_alert
                                })
                                print(f"[EduGard] New session logged: {student_name} ({status}) | Alert email: {'Sent (1x)' if is_alert else 'None'}")

                            else:
                                # Student is still present in the existing session - just refresh timestamp
                                self.active_sessions[session_key]['last_seen'] = current_time_epoch

                            face_results.append({
                                "name": student_name,
                                "roll_no": roll_no,
                                "status": status,
                                "status_text": status_text,
                                "is_alert": is_alert,
                                "confidence": round((1 - distance) * 100, 1)
                            })

                        else:
                            # Unregistered Person
                            status = "UNREGISTERED"
                            status_text = "Unregistered Person"
                            session_key = "unregistered_person"

                            is_new_session = (
                                session_key not in self.active_sessions or 
                                (current_time_epoch - self.active_sessions[session_key]['last_seen']) > self.SESSION_TIMEOUT_SECONDS
                            )

                            if is_new_session:
                                self.active_sessions[session_key] = {
                                    'last_seen': current_time_epoch,
                                    'status': status,
                                    'email_sent': False
                                }

                                timestamp_clean = datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]
                                snapshot_filename = f"snap_unknown_{timestamp_clean}.jpg"
                                snapshot_disk_path = os.path.join(SNAPSHOTS_DIR, snapshot_filename)
                                snapshot_rel_url = f"/static/snapshots/{snapshot_filename}"
                                cv2.imwrite(snapshot_disk_path, frame)

                                log_id = log_entry(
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
                                self.live_events.appendleft({
                                    "id": log_id,
                                    "student_id": None,
                                    "student_name": "Unknown Person",
                                    "roll_no": "N/A",
                                    "status": status,
                                    "class_name": "N/A",
                                    "classroom": "N/A",
                                    "schedule": "N/A",
                                    "timestamp": datetime.now().strftime('%I:%M:%S %p'),
                                    "snapshot_url": snapshot_rel_url,
                                    "is_alert": False
                                })
                                print(f"[EduGard] New session logged: Unknown Person")
                            else:
                                self.active_sessions[session_key]['last_seen'] = current_time_epoch

                            face_results.append({
                                "name": "Unknown Person",
                                "roll_no": "N/A",
                                "status": status,
                                "status_text": status_text,
                                "is_alert": False,
                                "confidence": 0
                            })

                    self.active_detections = face_results

                # Render overlay annotations
                display_frame = frame.copy()
                h, w, _ = display_frame.shape

                if self.show_overlay:
                    for (top, right, bottom, left), res in zip(face_locations, face_results):
                        top *= 2
                        right *= 2
                        bottom *= 2
                        left *= 2

                        if res['is_alert']:
                            box_color = (0, 0, 240)
                        elif res['status'] == 'FREE_TIME':
                            box_color = (0, 220, 100)
                        else:
                            box_color = (0, 165, 255)

                        cv2.rectangle(display_frame, (left, top), (right, bottom), box_color, 2)
                        label = f"{res['name']} ({res['confidence']}%)" if res['confidence'] > 0 else res['name']
                        cv2.rectangle(display_frame, (left, bottom), (right, bottom + 32), box_color, cv2.FILLED)
                        cv2.putText(display_frame, label, (left + 6, bottom + 22),
                                    cv2.FONT_HERSHEY_DUPLEX, 0.6, (255, 255, 255), 1)

                        if res['status_text']:
                            cv2.putText(display_frame, res['status_text'], (max(10, left - 10), max(25, top - 10)),
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, box_color, 2)

                    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    cv2.rectangle(display_frame, (0, 0), (w, 38), (15, 23, 42), -1)
                    cv2.putText(display_frame, f"EduGard AI Monitor | {now_str} | FPS: {int(self.fps)}", (15, 25),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (200, 220, 240), 1)

                    badge_text = f"Faces: {len(face_locations)}"
                    cv2.putText(display_frame, badge_text, (w - 110, 25),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (56, 189, 248), 1)

                self.processed_frame = display_frame
                time.sleep(0.01)

            except Exception as e:
                print(f"[CameraEngine] Unexpected loop exception (auto-recovered): {e}")
                time.sleep(0.05)

        if self.cap and self.cap.isOpened():
            self.cap.release()

    def get_latest_jpeg(self):
        frame = self.processed_frame if self.processed_frame is not None else self.current_frame
        if frame is None:
            frame = self._create_placeholder_frame()
        ret, jpeg = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if ret:
            return jpeg.tobytes()
        return None

    def get_live_events(self):
        return list(self.live_events)

    def trigger_instant_snapshot(self):
        frame = self.current_frame if self.current_frame is not None else self.processed_frame
        if frame is not None:
            timestamp_clean = datetime.now().strftime('%Y%m%d_%H%M%S')
            filename = f"manual_{timestamp_clean}.jpg"
            disk_path = os.path.join(SNAPSHOTS_DIR, filename)
            cv2.imwrite(disk_path, frame)
            return f"/static/snapshots/{filename}"
        return None
