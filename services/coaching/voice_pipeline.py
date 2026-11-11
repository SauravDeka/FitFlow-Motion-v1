import time


class VoicePipeline:
    def __init__(self, llm, tts):
        self.llm = llm
        self.tts = tts
        self.last_spoken_at = 0

    def _find_form_issue(self, exercise, metrics):
        if "issue" in metrics:
            return metrics["issue"]

        if exercise == "Squats":
            depth = metrics.get("depth_status", "")
            back_angle = metrics.get("back_angle", 180)
            if depth == "TOO HIGH":
                return "Bend your knees a little more, only as far as feels comfortable."
            if isinstance(back_angle, (int, float)) and back_angle < 130:
                return "Keep your chest lifted and bring your torso a little more upright."

        elif exercise == "Push-ups":
            alignment = metrics.get("body_alignment", "")
            hip_status = metrics.get("hip_status", "")
            if alignment == "Poor Form":
                return "Keep your body in one straight line as you lower."
            if hip_status == "SAGGING":
                return "Brace your core and lift your hips into a straight line."
            if hip_status == "PIKED UP":
                return "Lower your hips slightly to keep your body in a straight line."

        elif exercise == "Biceps Curls (Dumbbell)":
            swing = metrics.get("swing_status", "")
            shoulder = metrics.get("shoulder_status", "")
            if swing == "SWINGING":
                return "Keep your torso still and curl with a smooth, controlled movement."
            if shoulder == "ELBOW DRIFTING":
                return "Keep your elbow close to your side as you curl."

        elif exercise == "Shoulder Press":
            back_arch = metrics.get("back_arch_status", "")
            if back_arch == "Excessive Arch":
                return "Brace your core and avoid arching your lower back during the press."
            if back_arch == "Slight Arch":
                return "Brace your core and keep your back comfortably steady."

        elif exercise == "Lunges" and metrics.get("balance_status", "") == "OFF BALANCE":
            return "Steady your balance and keep your feet about hip-width apart."

        return None

    def process_event(self, event, exercise, metrics):
        issue = self._find_form_issue(exercise, metrics)
        now = time.time()
        is_major_issue = event in ["workout_started", "set_completed", "workout_completed", "yoga_started", "surya_step_advanced", "surya_round_completed"]

        if not is_major_issue:
            if not issue:
                return None
            if now - self.last_spoken_at < 5:
                return None

        text = self.llm.give_feedback(event, issue)
        audio = self.tts.speak(text)
        self.last_spoken_at = now
        return audio, text
