import os
import cv2
import face_recognition
import numpy as np
import threading
from .database import get_all_students

class FaceRecognizer:
    _instance = None
    _lock = threading.RLock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(FaceRecognizer, cls).__new__(cls)
                cls._instance.known_encodings = []
                cls._instance.known_students = []
                cls._instance.base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                cls._instance.load_all_faces()
            return cls._instance

    def load_all_faces(self):
        """
        Loads and computes face encodings for all registered students.
        """
        with self._lock:
            self.known_encodings = []
            self.known_students = []

            students = get_all_students()
            prince_root = os.path.join(self.base_dir, "Prince.png")
            
            for student in students:
                photo_path = student.get('photo_path')
                full_path = None

                if photo_path and os.path.exists(photo_path):
                    full_path = photo_path
                elif photo_path and os.path.exists(os.path.join(self.base_dir, photo_path)):
                    full_path = os.path.join(self.base_dir, photo_path)
                elif photo_path and os.path.exists(os.path.join(self.base_dir, "static", "uploads", photo_path)):
                    full_path = os.path.join(self.base_dir, "static", "uploads", photo_path)
                elif student['name'] == 'Prince kumar' and os.path.exists(prince_root):
                    full_path = prince_root

                if full_path and os.path.exists(full_path):
                    try:
                        img = cv2.imread(full_path)
                        if img is not None:
                            h, w = img.shape[:2]
                            if max(h, w) > 800:
                                scale = 800 / max(h, w)
                                img = cv2.resize(img, (int(w * scale), int(h * scale)))
                            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                            encodings = face_recognition.face_encodings(rgb)
                            if len(encodings) > 0:
                                self.known_encodings.append(encodings[0])
                                self.known_students.append(student)
                                print(f"[OK] Loaded face for: {student['name']} ({student.get('roll_no', 'N/A')})")
                    except Exception as e:
                        print(f"[!] Error processing face for {student['name']}: {e}")

            print(f"[FaceRecognizer] Total enrolled face encodings: {len(self.known_encodings)}")

    def match_face(self, face_encoding, tolerance=0.55):
        """
        Compares an input encoding against known encodings.
        Returns (is_match, student_dict_or_none, distance)
        """
        with self._lock:
            if not self.known_encodings:
                return False, None, 1.0

            distances = face_recognition.face_distance(self.known_encodings, face_encoding)
            best_match_index = int(np.argmin(distances))
            best_distance = float(distances[best_match_index])

            if best_distance <= tolerance:
                return True, self.known_students[best_match_index], best_distance
            return False, None, best_distance

    def enroll_new_student(self, student_dict, image_path):
        """
        Instantly computes encoding and adds to active memory.
        """
        try:
            img = cv2.imread(image_path)
            if img is None:
                return False, "Could not read image file"
            h, w = img.shape[:2]
            if max(h, w) > 800:
                scale = 800 / max(h, w)
                img = cv2.resize(img, (int(w * scale), int(h * scale)))
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            encodings = face_recognition.face_encodings(rgb)
            if len(encodings) > 0:
                with self._lock:
                    self.known_encodings.append(encodings[0])
                    self.known_students.append(student_dict)
                print(f"[FaceRecognizer] Enrolled new student: {student_dict['name']}")
                return True, "Face enrolled successfully"
            else:
                return False, "No face found in uploaded photo"
        except Exception as e:
            return False, str(e)
