"""Free Microsoft Edge neural speech for spoken coaching cues."""

import asyncio

import edge_tts


class TextToSpeech:
    def __init__(self):
        self.voice = "en-US-GuyNeural"
        self.rate = "-4%"
        self.pitch = "+0Hz"
        self.content_type = "audio/mpeg"

    def speak(self, text):
        return asyncio.run(self._speak(text))

    async def _speak(self, text):
        communicate = edge_tts.Communicate(
            text=text,
            voice=self.voice,
            rate=self.rate,
            pitch=self.pitch,
        )
        audio_chunks = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_chunks.append(chunk["data"])
        return b"".join(audio_chunks)


