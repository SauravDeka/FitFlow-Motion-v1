import time


class VoicePipeline:
    def __init__(self, llm, tts):
        self.llm = llm
        self.tts = tts
        self.last_spoken_at = 0

    def process_event(self, event, exercise, metrics):
        issue = metrics.get("issue")
        now = time.time()
        is_major_issue = event in ["yoga_started", "surya_step_advanced", "surya_round_completed"]

        if not is_major_issue:
            if not issue:
                return None
            if now - self.last_spoken_at < 5:
                return None

        text = self.llm.give_feedback(event, issue)
        audio = self.tts.speak(text)
        self.last_spoken_at = now
        return audio, text
