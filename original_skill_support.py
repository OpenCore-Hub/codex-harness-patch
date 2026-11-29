"""Reviewed single-request OpenRouter video capability configuration."""
import json
VIDEO_CONFIG = json.loads(r"""{
  "default_model": "openrouter_mischief_image_video",
  "adapter_contract_version": "1.1",
  "models": {
    "openrouter_mischief_image_video": {
      "enabled": true,
      "skill_adapter_status": "supported_schema_verified",
      "adapter_contract_version": "1.1",
      "adapter_supported_inputs": [
        "source_image",
        "prompt",
        "duration",
        "aspect_ratio",
        "resolution"
      ],
      "adapter_unsupported_provider_features": [
        "audio_generation",
        "external_audio_input",
        "lipsync",
        "multiple_reference_images",
        "text_to_video"
      ],
      "adapter_notes": "OpenRouter API adapter implemented. Supply deployment byte limits and explicitly enable in a private model config after schema/local transport acceptance. No real generation is yet verified.",
      "provider": "openrouter",
      "base_url": "https://openrouter.ai/api/v1",
      "generation_path": "/videos",
      "poll_path_template": "/videos/{request_id}",
      "model": "tbc/mischief-1",
      "official_model": "tbc/mischief-1",
      "capability_source": "https://openrouter.ai/api/v1/videos/models",
      "verified_at": "2026-11-21",
      "provider_route": "openrouter_video_api_v1",
      "verification_level": "official_schema_and_local_transport_only",
      "input_mode": "image-to-video",
      "mode": "single-image-to-video",
      "supports_image_to_video": true,
      "supports_reference_images": false,
      "supports_reference_to_video": false,
      "source_image_becomes_first_frame": true,
      "max_reference_images": 1,
      "supports_audio_input": false,
      "supports_lipsync": false,
      "supports_script_to_speech": false,
      "lipsync_mode": "not_supported",
      "external_audio_lipsync": false,
      "external_audio_alignment_level": "not_supported",
      "supports_avatar_reference": true,
      "supports_text_to_video": false,
      "requires_image": true,
      "source_image_field": "frame_images",
      "source_payload_format": "first_frame_images",
      "reference_field": "input_references",
      "audio_field": "",
      "duration_field": "duration",
      "min_duration_seconds": 3,
      "max_duration_seconds": 5,
      "allowed_durations_seconds": [
        3,
        5
      ],
      "default_duration_seconds": 3,
      "max_script_chars": null,
      "default_aspect_ratio": "16:9",
      "default_resolution": "720p",
      "supported_aspect_ratios": [
        "16:9"
      ],
      "supported_resolutions": [
        "480p",
        "720p"
      ],
      "auth_scheme": "Bearer",
      "api_key_env_names": [
        "OPENROUTER_API_KEY"
      ],
      "payload_defaults": {
        "generate_audio": false,
        "provider": {
          "allow_fallbacks": false
        }
      },
      "max_download_bytes": 134217728,
      "max_control_bytes": 8388608
    }
  }
}""")
