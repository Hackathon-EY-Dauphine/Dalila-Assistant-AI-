"""Passerelle voix : VAD (Silero), ASR (LinTO via Vosk), TTS (edge-tts), appel WebSocket.

Audio entrant : PCM 16 bits, 16 kHz, mono (little-endian).
Audio sortant : une trame binaire = une phrase complète en MP3 (edge-tts).
"""

TAUX = 16_000  # Hz
OCTETS_PAR_ECHANTILLON = 2
