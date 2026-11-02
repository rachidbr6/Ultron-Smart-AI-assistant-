"""Command listening helpers."""

from __future__ import annotations

import os
import re

import speech_recognition as sr

from ultron.audio.speech_backend import recognition_mode, transcribe_audio
from ultron.health.observability import record_runtime_event
from ultron.runtime.ui_bridge import send_state
from ultron.security.jarvis_admin import format_actionable_message

_cmd_recognizer = sr.Recognizer()
# Match the wake-word listener's default so a command isn't harder to hear
# than the wake word that opened this listening window.
_cmd_recognizer.energy_threshold = int(os.getenv("JARVIS_ENERGY_THRESHOLD", "150"))
_cmd_recognizer.dynamic_energy_threshold = False
_cmd_recognizer.pause_threshold = float(os.getenv("JARVIS_PAUSE_THRESHOLD", "1.0"))


# Leading wake words are redundant when already listening ("Ultron, open
# Spotify" -> "open spotify"), and would otherwise confuse the local router.
_WAKE_PREFIX = re.compile(r"^(?:(?:hey|ok|okay|yo)\s+)?(?:ultron|ultra|jarvis)\b[\s,.!?:-]*", re.IGNORECASE)

# Single noises/fillers the recognizer often returns for background sound.
# In direct listening mode these are ignored instead of being sent to the AI.
_FILLER_UTTERANCES = {
    "", "a", "ah", "uh", "um", "hmm", "hm", "huh", "oh", "the", "and", "yeah", "yes", "no", "ok", "okay",
    "mm", "mhm", "so", "i", "it", "you", "what", "hey", "hi", "bye",
}


def strip_wake_prefix(command: str) -> str:
    return _WAKE_PREFIX.sub("", command.strip(), count=1).strip()


def clean_direct_command(command: str) -> str:
    """Normalize a command heard without a wake word; '' means ignore it."""

    cleaned = strip_wake_prefix(command)
    if re.sub(r"[^a-z' ]", "", cleaned.lower()).strip() in _FILLER_UTTERANCES:
        return ""
    return cleaned


def listen_for_command(*, logger, send_log, speak, conversational: bool = False) -> str:
    """Listen for a command and degrade safely when audio input is unavailable.

    ``conversational`` is the always-on mode used while the dashboard window is
    open: it listens silently (no per-cycle log/state spam, no spoken
    complaints about unclear audio) and ignores filler noises.
    """

    try:
        with sr.Microphone() as source:
            logger.info("Listening for command%s.", " (direct mode)" if conversational else "")
            if not conversational:
                print("Listening for command...")
                send_log("[VOICE] Listening started")
                send_state("LISTENING", "Voice input active")
            try:
                audio = _cmd_recognizer.listen(source, timeout=10, phrase_time_limit=20)
            except sr.WaitTimeoutError:
                return ""
    except (OSError, RuntimeError, ValueError) as exc:
        if conversational:
            logger.debug("Direct listening could not open the microphone: %s", exc)
            return ""
        logger.warning("Microphone not detected while listening for a command: %s", exc)
        record_runtime_event("microphone_missing", "Microphone not detected", "warning", {"mode": recognition_mode()})
        send_log("[ERROR] Microphone not detected. Check input device settings.")
        send_state("ERROR", "Microphone not detected")
        return ""

    try:
        command = transcribe_audio(_cmd_recognizer, audio, language="en-US")
        if command and conversational:
            command = clean_direct_command(command)
        if not command:
            if recognition_mode() == "offline" and not conversational:
                speak(
                    format_actionable_message(
                        "I heard something, but couldn't decode it.",
                        "Offline speech recognition returned an empty transcription.",
                        "Speak a little closer to the microphone and try again.",
                    )
                )
            return ""
        command = strip_wake_prefix(command) or command
        logger.info("Recognized command: %s", command)
        print(f"You: {command}")
        send_log(f"[CMD] You: {command}")
        record_runtime_event("command_recognized", command, "info", {"mode": recognition_mode()})
        return command.lower()
    except (OSError, RuntimeError, ValueError):
        record_runtime_event("voice_error", "Speech recognition failure", "warning", {"mode": recognition_mode()})
        if conversational:
            logger.warning("Speech recognition failed in direct listening mode.")
            return ""
        speak(
            format_actionable_message(
                "Voice recognition is unavailable.",
                "Neither online nor offline speech recognition could transcribe the audio.",
                "Check your internet connection, microphone, and offline model path.",
            )
        )
        return ""
