"""YAML + environment configuration. Python 3.6 compatible."""

from __future__ import print_function

import copy
import os

try:
    import yaml
except ImportError:
    yaml = None


DEFAULTS = {
    "robot": {"name": "jetbot-nano", "simulate_if_missing": True, "allow_motion": False},
    "web": {"host": "0.0.0.0", "port": 8080, "jpeg_quality": 60, "mjpeg_fps": 12},
    "monitor": {"enabled": True, "port": 8090, "ssl_enabled": True, "live_path": "data/live_settings.json"},
    "camera": {
        "width": 320,
        "height": 240,
        "fps": 15,
        "capture_width": 816,
        "capture_height": 616,
        "sensor_mode": 3,
        "device": "/dev/video0",
    },
    "motors": {
        "i2c_bus": 1,
        "address": 96,
        "left_channel": 1,
        "right_channel": 2,
        "left_alpha": 1.0,
        "right_alpha": 1.0,
        "max_speed": 0.28,
        "min_command": 0.05,
    },
    "servo": {
        "enabled": False,
        "i2c_bus": 1,
        "address": 64,
        "pan_channel": 0,
        "tilt_channel": 1,
        "pan_min_deg": -70,
        "pan_max_deg": 70,
        "tilt_min_deg": -25,
        "tilt_max_deg": 25,
        "center_pan": 0,
        "center_tilt": 0,
    },
    "safety": {
        "min_obstacle_m": 0.18,
        "slow_obstacle_m": 0.36,
        "turn_obstacle_m": 0.06,
        "max_speed": 0.25,
        "max_turn": 0.35,
        "stale_perception_s": 0.90,
        "command_timeout_s": 1.20,
        "watchdog_hz": 20,
        "require_fresh_perception_to_move": True,
    },
    "perception": {
        "inference_width": 160,
        "inference_height": 120,
        "enable_depth": True,
        "enable_detection": True,
        "detection_interval_s": 0.20,
        "depth_interval_s": 0.07,
        "min_object_area": 400,
        "haar_cascade": "/usr/share/opencv4/haarcascades/haarcascade_frontalface_default.xml",
        "ssd_engine": "",
    },
    "navigation": {
        "goal_reach_m": 0.45,
        "turn_in_place_speed": 0.22,
        "cruise_speed": 0.18,
        "bins": 5,
        "blocked_bins_center": 0.35,
        "recovery_s": 2.0,
    },
    "llm": {
        "enabled_for_control": False,
        "enable_open_qa": True,
        "base_url": "http://192.168.20.150:8443/v1",
        "model": "gemma-4-E4B-it-Q4_K_M",
        "timeout_s": 30,
        "max_tokens": 400,
        "temperature": 0.2,
        "min_reason_interval_s": 6.0,
        "enable_thinking": False,
    },
    "whisper": {
        "base_url": "http://127.0.0.1:8003",
        "timeout_s": 90,
    },
    "sequencer": {"enabled": True, "tick_hz": 10, "max_steps": 6,
                  "step_grace_timeout_s": 1.5, "scan_timeout_s": 6., "max_redecide_per_task": 2},
    "typesafe": {
        "provider": "openai_compat",
        "max_tokens": 160,
        "temperature": 0.,
        "redecide_on_block": True,
        "enabled": True,
        "api_url": "http://192.168.20.150:8777/v1",
        "model": "h2o-lightning-4b",
        "timeout_s": 4.,
        "api_key": "",
    },
    "memory": {
        "path": "data/amem.json",
        "max_notes": 400,
        "retrieve_k": 5,
    },
    "loops": {
        "safety_hz": 20,
        "navigation_hz": 10,
        "agent_hz": 4,
        "telemetry_hz": 2,
    },
}

_ENV_MAP = {
    "JETBOT_DECISION_URL": ("typesafe", "api_url", str),
    "JETBOT_DECISION_MODEL": ("typesafe", "model", str),
    "JETBOT_DECISION_PROVIDER": ("typesafe", "provider", str),
    "JETBOT_WEB_PORT": ("web", "port", int),
    "JETBOT_WEB_HOST": ("web", "host", str),
    "JETBOT_MONITOR_PORT": ("monitor", "port", int),
    "JETBOT_LLM_URL": ("llm", "base_url", str),
    "JETBOT_LLM_MODEL": ("llm", "model", str),
    "JETBOT_WHISPER_URL": ("whisper", "base_url", str),
    "TYPESAFE_API_KEY": ("typesafe", "api_key", str),
    "OPENROUTER_API_KEY": ("typesafe", "api_key", str),
    "TYPESAFE_ENABLED": ("typesafe", "enabled", lambda v: str(v).lower() in ("1", "true", "yes")),
    "JETBOT_SIMULATE": ("robot", "simulate_if_missing", lambda v: str(v).lower() in ("1", "true", "yes")),
    "JETBOT_ALLOW_MOTION": ("robot", "allow_motion", lambda v: str(v).lower() in ("1", "true", "yes")),
}


def _deep_update(base, overlay):
    for key, value in (overlay or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def _load_yaml(path):
    if not path or not os.path.isfile(path):
        return {}
    if yaml is None:
        raise RuntimeError("PyYAML is required to load %s" % path)
    with open(path, "r") as handle:
        data = yaml.safe_load(handle) or {}
        # Ignore a trailing document separator if an editor added "---".
    if not isinstance(data, dict):
        raise ValueError("config root must be a mapping: %s" % path)
    return data


def _load_dotenv(path):
    """Load KEY=VALUE lines into os.environ without overriding existing vars."""
    if not path or not os.path.isfile(path):
        return
    try:
        with open(path, "r") as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception:
        pass


def load_config(path=None):
    """Return a nested dict. `path` defaults to CYJ/config.yaml."""
    cfg = copy.deepcopy(DEFAULTS)
    if path is None:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(here, "config.yaml")
    else:
        here = os.path.dirname(os.path.abspath(path))
    _load_dotenv(os.path.join(here, ".env"))
    _deep_update(cfg, _load_yaml(path))
    for env_name, spec in _ENV_MAP.items():
        if env_name not in os.environ:
            continue
        section, key, caster = spec
        raw = os.environ[env_name]
        try:
            cfg[section][key] = caster(raw)
        except Exception:
            cfg[section][key] = raw
    return cfg


class AttrDict(dict):
    """Nested attribute access for config sections."""

    def __getattr__(self, item):
        try:
            value = self[item]
        except KeyError:
            raise AttributeError(item)
        if isinstance(value, dict) and not isinstance(value, AttrDict):
            value = AttrDict(value)
            self[item] = value
        return value

    def __setattr__(self, key, value):
        self[key] = value
