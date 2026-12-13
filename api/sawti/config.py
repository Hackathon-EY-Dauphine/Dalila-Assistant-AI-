"""Lecture des variables d'environnement (voir .env.example)."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # LLM : « compatible » = API compatible OpenAI (Ollama local, Groq, Gemini…)
    sawti_llm_backend: Literal["compatible", "claude"] = "compatible"
    sawti_llm_url: str = "http://localhost:11434/v1"
    sawti_llm_model: str = "qwen3.5:4b"
    sawti_llm_api_key: SecretStr | None = None
    sawti_llm_reflexion: bool = False  # « thinking » du modèle : plus lent
    # reasoning_effort envoyé quand la réflexion est coupée : none (Ollama), low (Groq), vide = rien
    sawti_llm_effort: str = "none"
    # 429 (quota par minute) : attendre au plus N s ce que demande le fournisseur, puis rejouer
    sawti_llm_attente_max_s: float = 0.0
    sawti_llm_timeout_s: float = 300.0

    # Claude (plus tard, SAWTI_LLM_BACKEND=claude)
    anthropic_api_key: SecretStr | None = None
    sawti_model_orchestrateur: str = "claude-opus-5-5"
    sawti_effort_orchestrateur: str = "low"
    sawti_model_juridique: str = "claude-opus-5-5"
    sawti_effort_juridique: str = "medium"
    sawti_model_documents: str = "claude-opus-5-5"
    sawti_model_demarches: str = "claude-haiku-5-5"

    # Voix
    sawti_tts_backend: Literal["edge", "silma", "azure"] = "edge"
    sawti_edge_voice: str = "ar-TN-ReemNeural"
    azure_speech_key: SecretStr | None = None
    azure_speech_region: str | None = None
    linto_model_dir: str = "./models/linto-asr-ar-tn-0.1"
    # ASR : « linto » (Vosk, en continu) ou « whisper » (TuniSpeech-AI/whisper-tunisian-dialect,
    # CC-BY-NC-4.0, démo seulement). Si le modèle Whisper manque, retour automatique à LinTO.
    sawti_asr_backend: Literal["linto", "whisper"] = "whisper"
    whisper_model_dir: str = "./models/whisper-tunisian-dialect-ct2"  # CTranslate2 int8
    sawti_vad_model: str = "./models/silero_vad.onnx"
    # Silence qui marque la fin de sa phrase. 600 ms coupait les phrases hésitantes en deux.
    sawti_vad_silence_ms: int = 900
    hf_token: SecretStr | None = None

    # Base et secrets internes
    database_url: str | None = None
    sawti_hmac_secret: SecretStr | None = None
    sawti_db_encryption_key: SecretStr | None = None

    # Comportement
    sawti_max_tool_calls_per_turn: int = 2
    sawti_verif_max_caracteres: int = 400

    # Serveurs MCP : URL (Docker) ou, si vide, serveurs lancés dans le même processus
    sawti_mcp_dossier_url: str | None = None
    sawti_mcp_droits_url: str | None = None
    # DÉMO seulement : chercher_article sert aussi les articles importés non relus (a_valider).
    sawti_articles_non_valides: bool = False
    sawti_mcp_recherche_url: str | None = None
    sawti_mcp_documents_url: str | None = None

    # Recherche hors catalogue : index local des sites officiels (scripts/indexer_sources.py)
    sawti_index_sources: str = "data/index_sources.json"

    # Documents photographiés : dépôt partagé API / mcp-documents, purge après N heures
    sawti_documents_dir: str = "data/documents"
    sawti_documents_retention_h: float = 24
    # Modèle de vision (API compatible OpenAI) : Ollama local par défaut, ou Groq
    sawti_vision_url: str = "http://localhost:11434/v1"
    sawti_vision_model: str = "qwen3.5:4b"
    sawti_vision_api_key: SecretStr | None = None
    sawti_vision_effort: str = "none"  # vide pour Groq
    sawti_vision_attente_max_s: float = 0.0
    sawti_wait_clip_after_ms: int = 1500
    # Rien d'audio n'est écrit sur disque ; les textes ASR gardés en base sont vidés après N h.
    sawti_audio_retention_hours: int = 24

    # Rôles (phase 8) : un jeton par rôle, envoyé en « Authorization: Bearer … ».
    # Un rôle sans jeton défini est fermé. L'utilisatrice, elle, entre par son code à 4 chiffres.
    sawti_jeton_relais: SecretStr | None = None
    sawti_jeton_juriste: SecretStr | None = None
    sawti_jeton_ministere: SecretStr | None = None
    sawti_jeton_admin: SecretStr | None = None
    # Code à 4 chiffres : blocage après N essais faux, pendant M minutes
    sawti_code_essais_max: int = 5
    sawti_code_blocage_min: int = 15


@lru_cache
def get_settings() -> Settings:
    return Settings()
