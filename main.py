import math
import time

import cv2
import mediapipe as mp
import numpy as np
import pyautogui

_volume_iface = None
HAS_PYCAW = False
try:
    from pycaw.pycaw import AudioUtilities

    _devices = AudioUtilities.GetSpeakers()
    # Újabb pycaw verziókban közvetlenül elérhető az EndpointVolume tulajdonság:
    if hasattr(_devices, "EndpointVolume"):
        _volume_iface = _devices.EndpointVolume
    else:
        # Régebbi pycaw verziókhoz:
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume

        _interface = _devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        _volume_iface = _interface.QueryInterface(IAudioEndpointVolume)

    HAS_PYCAW = _volume_iface is not None
except Exception as e:
    print(f"Figyelem: pycaw nem elerheto ({e}), becsult hangero hasznalata.")

pyautogui.PAUSE = 0

DEBOUNCE_S = 0.25         # ennyi ideig kell stabilnak lennie egy gesztusnak
TURN_THRESHOLD_DEG = 12   # ekkora szogelterestol szamit egy "kattanas"
VOLUME_PRESSES = 3

# --- MÉLYSÉGI KÜSZÖBÖK (Kalibrálható értékek) ---
MIN_HAND_TO_SHOULDER_RATIO = 0.36
MIN_REACH_Z = 0.20

GESTURES = {
    (True, True, True, True): "Nyitott tenyer",
    (False, False, False, False): "Okol",
    (True, True, True, False): "3 ujj",
    (True, True, False, False): "V-betu",
    (True, False, False, False): "1 ujj",
    (False, False, False, True): "Kisujj",
}

MEDIA_KEY_COMMANDS = {
    "3 ujj": ("playpause", "PLAY / PAUSE"),
    "V-betu": ("nexttrack", "KOVETKEZO SZAM"),
    "Kisujj": ("prevtrack", "ELOZO SZAM"),
}

WINDOW_KEY_COMMANDS = {
    "Nyitott tenyer": ("up", "TELJES KEPERNYO"),
    "Okol": ("down", "TARCARA / KIS MERET"),
    "Huvelyk balra": ("left", "BALRA IGAZITAS"),
    "Huvelyk jobbra": ("right", "JOBBRA IGAZITAS"),
}


def get_system_volume():
    """Lekérdezi a Windows aktuális hangerejét (0-100 között), ha elérhető a pycaw."""
    if HAS_PYCAW and _volume_iface is not None:
        try:
            return int(round(_volume_iface.GetMasterVolumeLevelScalar() * 100))
        except Exception:
            pass
    return None


def win_combo(arrow_key):
    """Biztonságosan lenyomja és felengedi a Win + Nyíl kombinációt."""
    pyautogui.keyDown("winleft")
    pyautogui.press(arrow_key)
    pyautogui.keyUp("winleft")


def classify_gesture(lm):
    fingers = tuple(lm[tip].y < lm[base].y for tip, base in ((8, 6), (12, 10), (16, 14), (20, 18)))
    base_gesture = GESTURES.get(fingers, "Ismeretlen")

    if base_gesture == "Okol":
        palm_width = math.hypot(lm[5].x - lm[17].x, lm[5].y - lm[17].y)
        thumb_ext = math.hypot(lm[4].x - lm[5].x, lm[4].y - lm[5].y)

        if palm_width > 0 and (thumb_ext / palm_width) > 0.65:
            if lm[4].x < lm[2].x:
                return "Huvelyk balra"
            else:
                return "Huvelyk jobbra"

    return base_gesture


def pinch_angle(lm):
    return math.degrees(math.atan2(lm[8].y - lm[4].y, lm[8].x - lm[4].x))


def get_body_metrics(pose_lm):
    if pose_lm is None:
        return None, None, None, 0.0, None, None

    s1, s2 = pose_lm[11], pose_lm[12]
    if s1.visibility < 0.5 or s2.visibility < 0.5:
        return None, None, None, 0.0, None, None

    if s1.x > s2.x:
        right_shoulder, right_wrist = s1, pose_lm[15]
        left_shoulder, left_wrist = s2, pose_lm[16]
    else:
        right_shoulder, right_wrist = s2, pose_lm[16]
        left_shoulder, left_wrist = s1, pose_lm[15]

    shoulder_width = math.hypot(s1.x - s2.x, s1.y - s2.y)
    if shoulder_width < 0.05:
        return None, None, None, 0.0, None, None

    r_zone = (
        max(0.0, right_shoulder.x - 0.05 * shoulder_width),
        max(0.0, right_shoulder.y - 1.15 * shoulder_width),
        min(1.0, right_shoulder.x + 1.15 * shoulder_width),
        min(1.0, right_shoulder.y + 0.35 * shoulder_width),
    )

    l_zone = (
        max(0.0, left_shoulder.x - 1.15 * shoulder_width),
        max(0.0, left_shoulder.y - 1.15 * shoulder_width),
        min(1.0, left_shoulder.x + 0.05 * shoulder_width),
        min(1.0, left_shoulder.y + 0.35 * shoulder_width),
    )

    # Arc tiltózónája szimmetrikusan az orr (0) körül
    face_zone = None
    nose = pose_lm[0]
    if nose.visibility > 0.5:
        face_zone = (
            max(0.0, nose.x - 0.38 * shoulder_width),
            max(0.0, nose.y - 0.45 * shoulder_width),
            min(1.0, nose.x + 0.38 * shoulder_width),
            min(1.0, nose.y + 0.45 * shoulder_width),
        )

    r_reach_z = (right_shoulder.z - right_wrist.z) if right_wrist.visibility > 0.65 else None
    l_reach_z = (left_shoulder.z - left_wrist.z) if left_wrist.visibility > 0.65 else None

    return r_zone, l_zone, face_zone, shoulder_width, r_reach_z, l_reach_z


def is_near_face(hand_lm, face_zone):
    if hand_lm is None or face_zone is None:
        return False

    fx_min, fy_min, fx_max, fy_max = face_zone
    for idx in (0, 4, 8, 9, 12, 16, 20):
        px, py = hand_lm[idx].x, hand_lm[idx].y
        if (fx_min <= px <= fx_max) and (fy_min <= py <= fy_max):
            return True

    return False


def evaluate_hand_in_body_space(hand_lm, zone, face_zone, shoulder_width, reach_z):
    if hand_lm is None or zone is None or shoulder_width == 0:
        return False, False, 0.0, False

    if is_near_face(hand_lm, face_zone):
        return False, False, 0.0, True

    x_min, y_min, x_max, y_max = zone
    center_x = (hand_lm[0].x + hand_lm[9].x) / 2
    center_y = (hand_lm[0].y + hand_lm[9].y) / 2
    in_zone = (x_min <= center_x <= x_max) and (y_min <= center_y <= y_max)

    palm_width = math.hypot(hand_lm[5].x - hand_lm[17].x, hand_lm[5].y - hand_lm[17].y)
    wrist_to_index = math.hypot(hand_lm[5].x - hand_lm[0].x, hand_lm[5].y - hand_lm[0].y)
    palm_size = max(palm_width, wrist_to_index)

    ratio = palm_size / shoulder_width
    z_ok = True if reach_z is None else (reach_z >= MIN_REACH_Z)
    is_active = in_zone and (ratio >= MIN_HAND_TO_SHOULDER_RATIO) and z_ok

    return is_active, in_zone, ratio, False


class Debouncer:
    def __init__(self):
        self.reset()

    def reset(self):
        self.pending = None
        self.stable = None
        self._since = 0.0

    def update(self, gesture, now):
        if gesture is None:
            self.reset()
            return None
        if gesture != self.pending:
            self.pending = gesture
            self._since = now
        if now - self._since >= DEBOUNCE_S and gesture != self.stable:
            self.stable = gesture
            return gesture
        return None

    def progress(self, now):
        if self.pending is None or self.pending == "Ismeretlen":
            return 0.0
        if self.pending == self.stable:
            return 1.0
        return min((now - self._since) / DEBOUNCE_S, 1.0)


class MediaController:
    """Jobb kéz: Média vezérlés + virtuális hangerő-potméter."""
    def __init__(self):
        self.muted = False
        self._wheel_ref = None
        self.est_volume = get_system_volume() or 50

    def on_confirmed(self, gesture, lm):
        if gesture in MEDIA_KEY_COMMANDS:
            key, text = MEDIA_KEY_COMMANDS[gesture]
            pyautogui.press(key)
            return text
        if gesture == "Okol" and not self.muted:
            pyautogui.press("volumemute")
            self.muted = True
            return "NEMITAS"
        if gesture == "Nyitott tenyer" and self.muted:
            pyautogui.press("volumemute")
            self.muted = False
            return "HANG VISSZA"
        if gesture == "1 ujj":
            self._wheel_ref = pinch_angle(lm)
            sys_vol = get_system_volume()
            if sys_vol is not None:
                self.est_volume = sys_vol
        return None

    def on_held(self, gesture, lm):
        if gesture != "1 ujj" or self._wheel_ref is None:
            return None
        angle = pinch_angle(lm)
        diff = (angle - self._wheel_ref + 180) % 360 - 180
        if abs(diff) < TURN_THRESHOLD_DEG:
            return None
        self._wheel_ref = angle
        key = "volumeup" if diff > 0 else "volumedown"
        pyautogui.press(key, presses=VOLUME_PRESSES)
        self.muted = False

        sys_vol = get_system_volume()
        if sys_vol is not None:
            self.est_volume = sys_vol
        else:
            delta = VOLUME_PRESSES * 2
            self.est_volume = max(0, min(100, self.est_volume + (delta if diff > 0 else -delta)))

        return f"HANGERO: {self.est_volume}%"


class WindowController:
    """Bal kéz: Aktív ablak rendezése."""
    def on_confirmed(self, gesture):
        if gesture in WINDOW_KEY_COMMANDS:
            arrow, text = WINDOW_KEY_COMMANDS[gesture]
            win_combo(arrow)
            return text
        return None


# --- AR HUD VIZUÁLIS ELEMEK ---

def draw_glass_rect(img, pt1, pt2, fill_color, alpha=0.22):
    h, w, _ = img.shape
    x1, y1 = max(0, pt1[0]), max(0, pt1[1])
    x2, y2 = min(w, pt2[0]), min(h, pt2[1])
    if x2 <= x1 or y2 <= y1:
        return
    roi = img[y1:y2, x1:x2]
    overlay = np.full(roi.shape, fill_color, dtype=np.uint8)
    cv2.addWeighted(overlay, alpha, roi, 1.0 - alpha, 0, roi)


def draw_hud_corners(img, pt1, pt2, color, length=18, thickness=2):
    x1, y1 = pt1
    x2, y2 = pt2
    cv2.line(img, (x1, y1), (x1 + length, y1), color, thickness)
    cv2.line(img, (x1, y1), (x1, y1 + length), color, thickness)
    cv2.line(img, (x2, y1), (x2 - length, y1), color, thickness)
    cv2.line(img, (x2, y1), (x2, y1 + length), color, thickness)
    cv2.line(img, (x1, y2), (x1 + length, y2), color, thickness)
    cv2.line(img, (x1, y2), (x1, y2 - length), color, thickness)
    cv2.line(img, (x2, y2), (x2 - length, y2), color, thickness)
    cv2.line(img, (x2, y2), (x2, y2 - length), color, thickness)


def draw_debounce_ring(img, hand_lm, progress, is_confirmed):
    if hand_lm is None or progress <= 0.0:
        return
    h, w, _ = img.shape
    cx = int(((hand_lm[0].x + hand_lm[9].x) / 2) * w)
    cy = int(((hand_lm[0].y + hand_lm[9].y) / 2) * h)
    radius = 34

    cv2.circle(img, (cx, cy), radius, (180, 180, 180), 2, cv2.LINE_AA)

    end_angle = int(-90 + 360 * progress)
    ring_color = (0, 170, 0) if is_confirmed else (0, 140, 230)
    cv2.ellipse(img, (cx, cy), (radius, radius), 0, -90, end_angle, ring_color, 4, cv2.LINE_AA)


def draw_rotary_dial(img, hand_lm, volume_pct, muted):
    if hand_lm is None:
        return
    h, w, _ = img.shape
    cx = int(((hand_lm[8].x + hand_lm[4].x) / 2) * w)
    cy = int(((hand_lm[8].y + hand_lm[4].y) / 2) * h)
    radius = 48

    pt_thumb = (int(hand_lm[4].x * w), int(hand_lm[4].y * h))
    pt_index = (int(hand_lm[8].x * w), int(hand_lm[8].y * h))
    cv2.line(img, pt_thumb, pt_index, (220, 220, 220), 2, cv2.LINE_AA)

    overlay = img.copy()
    cv2.circle(overlay, (cx, cy), radius, (30, 30, 30), -1, cv2.LINE_AA)
    cv2.addWeighted(overlay, 0.45, img, 0.55, 0, img)

    cv2.ellipse(img, (cx, cy), (radius - 6, radius - 6), 0, 135, 405, (120, 120, 120), 4, cv2.LINE_AA)

    vol_clamped = max(0, min(100, volume_pct))
    sweep = int(270 * (vol_clamped / 100.0))
    if muted:
        dial_color = (80, 80, 220)
    else:
        green = int(220 * (1.0 - vol_clamped / 140.0))
        red = int(40 + 200 * (vol_clamped / 100.0))
        dial_color = (40, green, red)

    if sweep > 0:
        cv2.ellipse(img, (cx, cy), (radius - 6, radius - 6), 0, 135, 135 + sweep, dial_color, 5, cv2.LINE_AA)

    label = "MUTE" if muted else f"{vol_clamped}%"
    text_size = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)[0]
    tx = cx - text_size[0] // 2
    ty = cy + text_size[1] // 2
    cv2.putText(img, label, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA)


def draw_ar_zone(img, zone, active, in_zone, idle_color, flash_ratio, title):
    if zone is None:
        return
    h, w, _ = img.shape
    pt1 = (int(zone[0] * w), int(zone[1] * h))
    pt2 = (int(zone[2] * w), int(zone[3] * h))

    if active:
        base_color = (0, 165, 0)
        alpha = 0.16 + 0.28 * flash_ratio
    elif in_zone:
        base_color = (0, 130, 210)
        alpha = 0.14
    else:
        base_color = idle_color
        alpha = 0.08

    draw_glass_rect(img, pt1, pt2, base_color, alpha=alpha)
    cv2.rectangle(img, pt1, pt2, base_color, 1, cv2.LINE_AA)
    draw_hud_corners(img, pt1, pt2, base_color, length=16, thickness=3)

    cv2.putText(img, title, (pt1[0] + 6, pt1[1] + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, base_color, 2, cv2.LINE_AA)


def draw_ui(img, r_state, l_state, face_zone, right_lm, left_lm, media):
    r_zone, r_active, r_in_zone, r_ratio, r_z, r_face, r_text, r_prog, r_flash = r_state
    l_zone, l_active, l_in_zone, l_ratio, l_z, l_face, l_text, l_prog, l_flash = l_state

    draw_ar_zone(img, r_zone, r_active, r_in_zone, (0, 0, 150), r_flash, "MEDIA HUD")
    draw_ar_zone(img, l_zone, l_active, l_in_zone, (150, 0, 0), l_flash, "WINDOW HUD")

    if face_zone is not None:
        h, w, _ = img.shape
        f_pt1 = (int(face_zone[0] * w), int(face_zone[1] * h))
        f_pt2 = (int(face_zone[2] * w), int(face_zone[3] * h))
        face_color = (0, 0, 210) if (r_face or l_face) else (130, 130, 130)
        cv2.rectangle(img, f_pt1, f_pt2, face_color, 1, cv2.LINE_AA)

    if r_active:
        draw_debounce_ring(img, right_lm, r_prog, r_prog >= 1.0)
    if l_active:
        draw_debounce_ring(img, left_lm, l_prog, l_prog >= 1.0)

    if r_active and r_prog >= 1.0 and right_lm is not None and classify_gesture(right_lm) == "1 ujj":
        vol = get_system_volume()
        if vol is None:
            vol = media.est_volume
        draw_rotary_dial(img, right_lm, vol, media.muted)

    draw_glass_rect(img, (8, 8), (470, 112), (245, 245, 245), alpha=0.65)
    cv2.rectangle(img, (8, 8), (470, 112), (100, 100, 100), 1, cv2.LINE_AA)

    if l_face:
        l_status = "Bal: Arc tiltva"
    elif l_active:
        l_status = f"Bal (Ablak): {l_text}"
    elif l_in_zone:
        l_status = "Bal: Nyulj elorebb!"
    else:
        l_status = "Bal: Zonan kivul"

    if r_face:
        r_status = "Jobb: Arc tiltva"
    elif r_active:
        r_status = f"Jobb (Media): {r_text}"
    elif r_in_zone:
        r_status = "Jobb: Nyulj elorebb!"
    else:
        r_status = "Jobb: Zonan kivul"

    cv2.putText(img, l_status, (16, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (140, 0, 0), 2, cv2.LINE_AA)
    cv2.putText(img, r_status, (16, 68), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (0, 0, 140), 2, cv2.LINE_AA)

    rz_str = f"{r_z:.2f}" if r_z is not None else "N/A"
    lz_str = f"{l_z:.2f}" if l_z is not None else "N/A"
    cv2.putText(
        img,
        f"B[Arany:{l_ratio:.2f} Z:{lz_str}] | J[Arany:{r_ratio:.2f} Z:{rz_str}]",
        (16, 98),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.52,
        (30, 30, 30),
        2,
        cv2.LINE_AA,
    )


def main():
    mp_hands = mp.solutions.hands
    mp_pose = mp.solutions.pose

    hands = mp_hands.Hands(max_num_hands=2, min_detection_confidence=0.7, min_tracking_confidence=0.7)
    pose = mp_pose.Pose(model_complexity=0, min_detection_confidence=0.5, min_tracking_confidence=0.5)
    mp_draw = mp.solutions.drawing_utils

    cap = cv2.VideoCapture(0)
    r_debounce, l_debounce = Debouncer(), Debouncer()
    media, window_ctrl = MediaController(), WindowController()

    r_last_action = "Varakozas..."
    l_last_action = "Varakozas..."
    r_flash_until = 0.0
    l_flash_until = 0.0
    FLASH_DURATION = 0.35

    while cap.isOpened():
        ok, img = cap.read()
        if not ok:
            break

        img = cv2.flip(img, 1)
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        now = time.time()

        pose_results = pose.process(rgb)
        pose_lm = pose_results.pose_landmarks.landmark if pose_results.pose_landmarks else None
        r_zone, l_zone, face_zone, shoulder_width, r_z, l_z = get_body_metrics(pose_lm)

        if pose_lm is not None and r_zone is not None:
            h, w, _ = img.shape
            for idx in (11, 12):
                cx, cy = int(pose_lm[idx].x * w), int(pose_lm[idx].y * h)
                cv2.circle(img, (cx, cy), 5, (90, 90, 90), -1, cv2.LINE_AA)

        hand_results = hands.process(rgb)
        right, left = None, None
        if hand_results.multi_hand_landmarks:
            for landmarks, handedness in zip(hand_results.multi_hand_landmarks, hand_results.multi_handedness):
                mp_draw.draw_landmarks(img, landmarks, mp_hands.HAND_CONNECTIONS)
                label = handedness.classification[0].label
                if label == "Right":
                    right = landmarks.landmark
                elif label == "Left":
                    left = landmarks.landmark

        # --- JOBB KÉZ FELDOLGOZÁSA (MÉDIA) ---
        r_active, r_in_zone, r_ratio, r_face = evaluate_hand_in_body_space(
            right, r_zone, face_zone, shoulder_width, r_z
        )
        r_gesture = classify_gesture(right) if r_active else None
        r_confirmed = r_debounce.update(r_gesture, now)

        if r_active and r_gesture is not None:
            action = None
            if r_confirmed:
                action = media.on_confirmed(r_confirmed, right)
            if r_gesture == r_debounce.stable:
                action = media.on_held(r_gesture, right) or action
            if action:
                r_last_action = action
                r_flash_until = now + FLASH_DURATION

        # --- BAL KÉZ FELDOLGOZÁSA (ABLAKKEZELÉS) ---
        l_active, l_in_zone, l_ratio, l_face = evaluate_hand_in_body_space(
            left, l_zone, face_zone, shoulder_width, l_z
        )
        l_gesture = classify_gesture(left) if l_active else None
        l_confirmed = l_debounce.update(l_gesture, now)

        if l_active and l_gesture is not None and l_confirmed:
            action = window_ctrl.on_confirmed(l_confirmed)
            if action:
                l_last_action = action
                l_flash_until = now + FLASH_DURATION

        r_flash_ratio = max(0.0, (r_flash_until - now) / FLASH_DURATION)
        l_flash_ratio = max(0.0, (l_flash_until - now) / FLASH_DURATION)

        draw_ui(
            img,
            (r_zone, r_active, r_in_zone, r_ratio, r_z, r_face, r_last_action, r_debounce.progress(now), r_flash_ratio),
            (l_zone, l_active, l_in_zone, l_ratio, l_z, l_face, l_last_action, l_debounce.progress(now), l_flash_ratio),
            face_zone,
            right,
            left,
            media,
        )
        cv2.imshow("AR gesztusvezerles", img)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
