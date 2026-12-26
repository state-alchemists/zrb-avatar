"""The names this plugin takes from `zrb.plugin`, imported in one place.

`zrb.plugin` promises them under `PLUGIN_API_VERSION`, so none of them is reached
through a `zrb.llm...` path and none of them needs a fallback: the modules here
import this one and stay free of zrb's internals. The version check runs before
the imports, so a zrb too old for this plugin says so by name instead of failing
on a path inside itself.
"""

from zrb.plugin import require_plugin_api

require_plugin_api(1, 0, plugin="zrb-avatar")

from zrb.plugin import (  # noqa: E402
    CFG,
    BinaryContent,
    HookContext,
    HookEvent,
    HookManager,
    HookResult,
    InputProvenance,
    TriggerInput,
    auto_approve,
    create_image_tool_return,
)
from zrb.plugin.media import (  # noqa: E402
    AnySpeechBackend,
    CameraConfig,
    SpeechAudio,
    SpeechConfig,
    capture_photo,
    enable_speech,
    get_camera_backend,
    get_listen_mode,
    get_remote_voice_url,
    get_speech_backend,
    get_talk_command,
    is_speaking,
)
from zrb.plugin.ui import (  # noqa: E402
    AnyApprovalChannel,
    AnyUIPicker,
    ApprovalContext,
    ApprovalResult,
    ChoiceSpec,
    StdUI,
)

__all__ = [
    "AnyApprovalChannel",
    "AnySpeechBackend",
    "AnyUIPicker",
    "ApprovalContext",
    "ApprovalResult",
    "BinaryContent",
    "CFG",
    "CameraConfig",
    "ChoiceSpec",
    "HookContext",
    "HookEvent",
    "HookManager",
    "HookResult",
    "InputProvenance",
    "SpeechAudio",
    "SpeechConfig",
    "StdUI",
    "TriggerInput",
    "auto_approve",
    "capture_photo",
    "create_image_tool_return",
    "enable_speech",
    "get_camera_backend",
    "get_listen_mode",
    "get_remote_voice_url",
    "get_speech_backend",
    "get_talk_command",
    "is_speaking",
]
