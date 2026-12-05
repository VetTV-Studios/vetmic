"""VetMic: DeepFilterNet noise-suppression tray app for PipeWire."""

# The app name lives in exactly this one place so the app can be rebranded
# without a sweep. Everything user-visible derives from these constants.
APP_NAME = "VetMic"
APP_SLUG = APP_NAME.lower()
VIRTUAL_SOURCE_NAME = f"{APP_SLUG}_source"
VIRTUAL_SOURCE_DESCRIPTION = f"{APP_NAME} — Noise-Canceling Microphone"

__version__ = "0.1.0"
