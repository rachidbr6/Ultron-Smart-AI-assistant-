"""Smoke helpers for validating the desktop UI without starting Ultron runtime."""

from __future__ import annotations


def run_ui_smoke() -> dict:
    """Instantiate the main window, build widgets, and close it immediately."""

    import os

    from ultron.ui.arayuz import JarvisApp

    # Never open the real microphone just to smoke-test widget construction.
    saved = {name: os.environ.get(name) for name in ("JARVIS_VISUALIZER_ENABLED", "JARVIS_CLAP_ENABLED")}
    os.environ["JARVIS_VISUALIZER_ENABLED"] = "false"
    os.environ["JARVIS_CLAP_ENABLED"] = "false"

    class SmokeJarvisApp(JarvisApp):
        def _start_onboarding_or_jarvis(self):
            return None

        def _draw_rings(self):
            return None

    app = SmokeJarvisApp()
    try:
        app.update_idletasks()
        return {
            "status": "ok",
            "title": app.title(),
            "geometry": app.geometry(),
            "widgets": len(app.winfo_children()),
        }
    finally:
        app.destroy()
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def main() -> int:
    result = run_ui_smoke()
    print(f"UI smoke: {result['status']}")
    print(f"Window title: {result['title']}")
    print(f"Top-level widgets: {result['widgets']}")
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
