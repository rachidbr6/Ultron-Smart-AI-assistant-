"""On-demand AI tip ("give me an AI tip"), shown in the dashboard popup."""

from __future__ import annotations


def handle_tip_action(action: str, params: dict, context: dict) -> bool | None:
    if action != "ai_tip":
        return None
    from ultron.runtime.ui_bridge import send_log
    from ultron.runtime.voice_personality import share_ai_tip

    return share_ai_tip(speak=context["speak"], send_log=send_log, logger=context.get("logger"))


__all__ = ["handle_tip_action"]
