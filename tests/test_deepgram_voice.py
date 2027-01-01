import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from spritemedic.deepgram_voice import (DeepgramNotConfigured, speak,
                                        speak_to_file, ticket_markdown,
                                        transcribe, transcribe_file)


class FakeResp:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def stt_opener(seen):
    def opener(req, timeout=None):
        seen.append(req)
        return FakeResp(json.dumps({"results": {"channels": [{
            "alternatives": [{
                "transcript": "Checkout crashes with a KeyError "
                              "since the deploy.",
                "confidence": 0.97}]}]}}).encode())
    return opener


class DeepgramVoiceTest(unittest.TestCase):
    def test_not_configured_honest(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(DeepgramNotConfigured):
                transcribe(b"audio")
            with self.assertRaises(DeepgramNotConfigured):
                speak("hello")

    def test_transcribe_via_fake_gateway(self):
        seen = []
        result = transcribe(b"RIFFfake", "audio/wav",
                            gateway="https://gw.example",
                            opener=stt_opener(seen))
        self.assertIn("KeyError", result["transcript"])
        self.assertEqual(result["confidence"], 0.97)
        req = seen[0]
        self.assertIn("/v1/listen?", req.full_url)
        self.assertEqual(req.headers.get("Authorization"),
                         "Token placeholder")  # key never in Sprite
        self.assertEqual(req.data, b"RIFFfake")

    def test_voice_note_becomes_ticket(self):
        with tempfile.TemporaryDirectory() as tmp:
            note = Path(tmp) / "note.wav"
            note.write_bytes(b"RIFFfake")
            result = transcribe_file(note, gateway="https://gw.example",
                                     opener=stt_opener([]))
            ticket = ticket_markdown(result, "note.wav")
        self.assertIn("# Voice repair ticket", ticket)
        self.assertIn("KeyError", ticket)          # transcript + hint
        self.assertIn("0.97", ticket)
        self.assertIn("human reviews", ticket)

    def test_speak_report_via_fake_gateway(self):
        seen = []

        def opener(req, timeout=None):
            seen.append(req)
            return FakeResp(b"ID3fake-mp3")

        with tempfile.TemporaryDirectory() as tmp:
            out = speak_to_file("Incident discharged. Tests green.",
                                Path(tmp) / "report.mp3",
                                gateway="https://gw.example",
                                opener=opener)
            self.assertEqual(out.read_bytes(), b"ID3fake-mp3")
        req = seen[0]
        self.assertIn("/v1/speak?", req.full_url)
        self.assertEqual(json.loads(req.data.decode())["text"],
                         "Incident discharged. Tests green.")

    def test_caps(self):
        with self.assertRaises(ValueError):
            transcribe(b"", gateway="https://gw.example",
                       opener=stt_opener([]))
        with self.assertRaises(ValueError):
            speak("   ", gateway="https://gw.example",
                  opener=stt_opener([]))


if __name__ == "__main__":
    unittest.main()
