"""Do not let SDK diagnostic logs persist user materials or provider responses.
Business run traces (stage/time/status only) are stored in SQLite instead.
"""

from openjiuwen.core.common.logging.log_config import configure_log_config

configure_log_config(
    {
        "backend": "default",
        "level": "CRITICAL",
        "output": [],
        "interface_output": [],
        "performance_output": [],
        "propagate": False,
    }
)
