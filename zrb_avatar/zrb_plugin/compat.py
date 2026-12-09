"""Multi-version `zrb` import compatibility layer (zrb 4.0+ and zrb 3.x).

zrb 4.0 moved units under layer directories (`capabilities`, `contracts`,
`presentation`, `engine`). Centralizing all fallback imports here keeps every
other plugin module clean and easy to maintain as zrb evolves.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    class _ZrbObj:
        def __init__(self, *args: Any, **kwargs: Any) -> None: ...
        def __getattr__(self, name: str) -> Any: ...

    CFG: Any
    llm_chat: Any
    HookContext = _ZrbObj
    HookEvent: Any
    HookManager = _ZrbObj
    HookResult = _ZrbObj
    InputProvenance = _ZrbObj
    CameraConfig = _ZrbObj
    get_camera_backend: Any
    capture_photo: Any
    SpeechConfig = _ZrbObj
    enable_speech: Any
    AnySpeechBackend = _ZrbObj
    SpeechAudio = _ZrbObj
    get_speech_backend: Any
    is_speaking: Any
    auto_approve: Any
    TriggerInput = _ZrbObj
    AnyUIPicker = _ZrbObj
    ChoiceSpec = dict
    StdUI = _ZrbObj
    AnyApprovalChannel = _ZrbObj
    ApprovalContext = _ZrbObj
    ApprovalResult = _ZrbObj
else:
    from zrb import CFG
    from zrb.builtin import llm_chat

    try:
        from zrb.llm.capabilities.hook import HookContext, HookEvent, HookManager, HookResult
    except ImportError:  # zrb < 4.0 keeps the hook unit at the top of zrb.llm
        from zrb.llm.hook import HookContext, HookEvent, HookManager, HookResult

    try:
        from zrb.llm.contracts.shared.input_source import InputProvenance
    except ImportError:
        try:  # zrb 3.4x keeps the shared leaves under their own unit
            from zrb.llm.shared.input_source import InputProvenance
        except ImportError:  # anything older keeps it at the top of zrb.llm
            from zrb.llm.input_source import InputProvenance

    try:
        from zrb.llm.presentation.camera import CameraConfig
        from zrb.llm.presentation.camera.backend.builtin import get_camera_backend
        from zrb.llm.presentation.camera.feature import capture_photo
    except ImportError:  # zrb < 4.0 keeps the camera unit at the top of zrb.llm
        from zrb.llm.camera import CameraConfig
        from zrb.llm.camera.backend.builtin import get_camera_backend
        from zrb.llm.camera.feature import capture_photo

    try:
        from zrb.llm.presentation.speech import SpeechConfig, enable_speech
        from zrb.llm.presentation.speech.backend.any_speech_backend import AnySpeechBackend
        from zrb.llm.presentation.speech.backend.audio import SpeechAudio
        from zrb.llm.presentation.speech.backend.builtin import get_speech_backend
        from zrb.llm.presentation.speech.player import is_speaking
    except ImportError:  # zrb < 4.0 keeps the speech unit at the top of zrb.llm
        from zrb.llm.speech import SpeechConfig, enable_speech
        from zrb.llm.speech.backend.any_speech_backend import AnySpeechBackend
        from zrb.llm.speech.backend.audio import SpeechAudio
        from zrb.llm.speech.backend.builtin import get_speech_backend
        from zrb.llm.speech.player import is_speaking

    try:
        from zrb.llm.capabilities.tool_call import auto_approve
        from zrb.llm.presentation.ui.trigger import TriggerInput
    except ImportError:  # zrb < 4.0 keeps both units at the top of zrb.llm
        from zrb.llm.tool_call import auto_approve
        from zrb.llm.ui.trigger import TriggerInput

    try:
        from zrb.llm.contracts.ui.any_ui_picker import AnyUIPicker, ChoiceSpec
        from zrb.llm.presentation.ui.fallback.std_ui import StdUI
    except ImportError:  # zrb < 4.0 keeps the UI unit at the top of zrb.llm
        from zrb.llm.ui.any_ui_picker import AnyUIPicker, ChoiceSpec
        from zrb.llm.ui.fallback.std_ui import StdUI

    try:
        from zrb.llm.capabilities.approval import (
            AnyApprovalChannel,
            ApprovalContext,
            ApprovalResult,
        )
    except ImportError:  # zrb < 4.0 keeps the approval unit at the top of zrb.llm
        from zrb.llm.approval import (
            AnyApprovalChannel,
            ApprovalContext,
            ApprovalResult,
        )


def get_remote_voice_url() -> str | None:
    """Read zrb's `get_remote_url()`, or None on older zrb releases without remote voice."""
    try:
        from zrb.llm.contracts.util.face_server import get_remote_url
    except ImportError:  # zrb < 4.0 keeps the face server's contract at the top of zrb.llm
        try:
            from zrb.llm.util.face_server import get_remote_url
        except ImportError:  # a zrb from before the page could carry the voice
            return None
    return get_remote_url()


def get_image_tool_return():
    """Lazy-load zrb's `create_image_tool_return` helper across zrb 3.x / 4.0 layouts."""
    try:
        from zrb.llm.capabilities.tool.multimodal_describe import create_image_tool_return
    except ImportError:
        try:  # zrb 3.30 - 3.41 keeps the tool unit at the top of zrb.llm
            from zrb.llm.tool.multimodal_describe import create_image_tool_return
        except ImportError:  # zrb < 3.30.0 keeps the same helper under agent.run
            from zrb.llm.agent.run.multimodal_describe import create_image_tool_return
    return create_image_tool_return


def get_binary_content_cls():
    """Lazy-load zrb's `BinaryContent` type across zrb 3.x / 4.0 layouts."""
    try:  # zrb 4.0 keeps the engine's own types with the engine
        from zrb.llm.engine.agent.types import BinaryContent
    except ImportError:
        from zrb.llm.agent.types import BinaryContent
    return BinaryContent


__all__ = [
    "AnyApprovalChannel",
    "AnySpeechBackend",
    "AnyUIPicker",
    "ApprovalContext",
    "ApprovalResult",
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
    "enable_speech",
    "get_binary_content_cls",
    "get_camera_backend",
    "get_image_tool_return",
    "get_remote_voice_url",
    "get_speech_backend",
    "is_speaking",
    "llm_chat",
]
