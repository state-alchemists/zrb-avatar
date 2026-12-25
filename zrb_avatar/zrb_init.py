"""zrb-avatar's zrb side: load it and zrb gets a face, a voice that moves its mouth,
and (optionally) a companion that speaks first.

    export ZRB_INIT_MODULES="${ZRB_INIT_MODULES:+$ZRB_INIT_MODULES,}zrb_avatar.zrb_init"

This entrypoint wires the modular `zrb_avatar.zrb_plugin` components into the chat
task through `on_chat`, registers the `zrb avatar` tasks, and re-exports their
public API for direct callers.
"""

from __future__ import annotations

import os

from zrb.plugin import require_plugin_api

require_plugin_api(1, 0, plugin="zrb-avatar")

from zrb import CFG  # noqa: E402
from zrb.plugin import on_chat  # noqa: E402

# Pass zrb's authoritative env prefix on to the standalone server and CLI subprocesses.
os.environ.setdefault("_ZRB_ENV_PREFIX", CFG.ENV_PREFIX)

from zrb_avatar import tasks  # noqa: E402,F401
from zrb_avatar.client import AVATAR_URL, ask, face_hooks, send, snapshot, with_mouth  # noqa: E402
from zrb_avatar.zrb_plugin.approval import (  # noqa: E402
    PageApprovalChannel,
    enable_approval,
)
from zrb_avatar.zrb_plugin.choice import (  # noqa: E402
    ANSWER_SECONDS,
    POLL_SECONDS,
    PagePicker,
    PageUI,
    enable_choice,
    page_ui_factory,
)
from zrb_avatar.zrb_plugin.compat import (  # noqa: E402
    SpeechConfig,
    auto_approve,
    enable_speech,
)
from zrb_avatar.zrb_plugin.pose_spec import (  # noqa: E402
    POSE_AXES,
    POSE_BODY,
    POSE_FINGERS,
    POSE_GESTURES,
    POSE_HANDS,
    POSE_HEAD,
    POSE_PALMS,
    POSE_RANGES,
    Angles,
    describe_took,
    what_the_page_took,
)
from zrb_avatar.zrb_plugin.sensing import (  # noqa: E402
    ALL_OF_HER,
    AWAKE_HOURS,
    BACK_SECONDS,
    CAMERA_INTERVAL_SECONDS,
    CAMERA_PRESENT_BYTES,
    COOLDOWN_SECONDS,
    IDLE_MINUTES,
    MODEL_SECONDS,
    PRESENCE,
    PRESENCE_INTERVAL_SECONDS,
    PRESENCE_SECONDS,
    PRESENCE_SOURCES,
    PROACTIVE_PROMPT,
    SIDES,
    TALK_FIRST,
    VIEW_COOLDOWN_SECONDS,
    _ambient_line,
    _camera_line,
    _companion,
    _face,
    _frame_in_words,
    _framing,
    _hours,
    _may_speak_first,
    _proactive,
    _sense_loop,
    _set_presence,
    _setting,
    _track_busy,
    _turns,
    _worth_saying_back,
    presence_idle,
    presence_size,
    sense_poll,
    sense_watch,
    view_turn,
)
from zrb_avatar.zrb_plugin.speech import (  # noqa: E402
    LOOPBACK_HOSTS,
    NOTHING_TO_SAY,
    QuietSpeech,
    voice_is_here,
)
from zrb_avatar.zrb_plugin.tools import (  # noqa: E402
    ALL_TOOLS,
    BLINK_EYES,
    BLINK_SECONDS,
    FACE_STRENGTHS,
    FACES,
    MODEL_WAIT_SECONDS,
    AvatarAction,
    AvatarAutonomy,
    AvatarBlink,
    AvatarFace,
    AvatarListActions,
    AvatarListModels,
    AvatarLook,
    AvatarModel,
    AvatarPose,
    AvatarRest,
    AvatarStatus,
)

__all__ = [
    "ALL_OF_HER",
    "ALL_TOOLS",
    "ANSWER_SECONDS",
    "AVATAR_URL",
    "AWAKE_HOURS",
    "Angles",
    "AvatarAction",
    "AvatarAutonomy",
    "AvatarBlink",
    "AvatarFace",
    "AvatarListActions",
    "AvatarListModels",
    "AvatarLook",
    "AvatarModel",
    "AvatarPose",
    "AvatarRest",
    "AvatarStatus",
    "BACK_SECONDS",
    "BLINK_EYES",
    "BLINK_SECONDS",
    "CAMERA_INTERVAL_SECONDS",
    "CAMERA_PRESENT_BYTES",
    "CFG",
    "COOLDOWN_SECONDS",
    "FACES",
    "FACE_STRENGTHS",
    "IDLE_MINUTES",
    "LOOPBACK_HOSTS",
    "MODEL_SECONDS",
    "MODEL_WAIT_SECONDS",
    "NOTHING_TO_SAY",
    "POLL_SECONDS",
    "POSE_AXES",
    "POSE_BODY",
    "POSE_FINGERS",
    "POSE_GESTURES",
    "POSE_HANDS",
    "POSE_HEAD",
    "POSE_PALMS",
    "POSE_RANGES",
    "PRESENCE",
    "PRESENCE_INTERVAL_SECONDS",
    "PRESENCE_SECONDS",
    "PRESENCE_SOURCES",
    "PROACTIVE_PROMPT",
    "PageApprovalChannel",
    "PagePicker",
    "PageUI",
    "QuietSpeech",
    "SIDES",
    "TALK_FIRST",
    "VIEW_COOLDOWN_SECONDS",
    "_ambient_line",
    "_camera_line",
    "_companion",
    "_face",
    "_frame_in_words",
    "_framing",
    "_hours",
    "_may_speak_first",
    "_proactive",
    "_sense_loop",
    "_set_presence",
    "_setting",
    "_track_busy",
    "_turns",
    "_worth_saying_back",
    "ask",
    "describe_took",
    "enable_approval",
    "enable_choice",
    "page_ui_factory",
    "presence_idle",
    "presence_size",
    "send",
    "sense_poll",
    "sense_watch",
    "snapshot",
    "view_turn",
    "voice_is_here",
    "what_the_page_took",
    "with_mouth",
]


def register(chat) -> None:
    """Attach avatar speech, hooks, live context, tools, the page's answers and approvals,
    and sensing to *chat*."""
    enable_speech(chat, SpeechConfig(backend=QuietSpeech()))
    chat.append_hook_factory(face_hooks)
    chat.prompt_manager.add_live_context("face", lambda _: _ambient_line())
    for tool in ALL_TOOLS:
        chat.append_tool(tool)
        chat.prepend_tool_policy(auto_approve(tool.__name__))
    chat.append_hook_factory(_track_busy)
    chat.append_trigger(sense_watch)
    enable_choice(chat)
    enable_approval(chat)


on_chat(register)
