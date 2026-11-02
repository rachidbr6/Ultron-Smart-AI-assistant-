# Changelog

All notable changes to J.A.R.V.I.S will be documented in this file.

The format follows Keep a Changelog, and this project uses semantic versioning for tagged releases.

## Unreleased

### Removed

- The Claude (Anthropic API) brain - ULTRON's AI routing is Groq-only again.

### Added

- Spotify playlists by voice now work reliably: all playlists are read (not just the first 50), names are matched tolerantly (emoji, accents, punctuation, case and small transcription errors ignored; the user's own playlists win ties), natural phrasings are understood locally ("play my gym playlist", "put on my wild playlist", "play my liked songs", with or without "on Spotify"), Spotify is opened if closed, and playback is verified and retried when a freshly started app ignores the first command.

- Instant small talk (`ultron/commands/small_talk.py`): greetings, how-are-you, thanks, who-are-you, praise, apologies, good night and similar lines are answered locally from replies pre-recorded in the chosen voice (best of three takes by speaker verification), with time-of-day greetings and no immediate repeats. First word now plays in ~0.03 s instead of 2.4-10.9 s; also fixes "thank you" sometimes producing an invalid-payload error from Groq. Ready-to-play clips are pre-built for all recorded phrases.

- Faster replies: new sentences are streamed from Fish Audio and played while generating (median first word 2.5 s instead of 5.7 s, same voice by speaker verification); visible actions (open, search, Spotify) start immediately while ULTRON talks instead of after the reply; 79 common open-app/website acknowledgements pre-recorded in the chosen voice. Speech is serialized so replies never overlap.

- AI-tip popup (`ultron/ui/tip_popup.py`): when ULTRON shares an AI tip, a card appears on the dashboard while it is read, then fades out slowly after `JARVIS_TIP_POPUP_SECONDS` (default 6); hover pauses it, X closes it. New voice command "give me an AI tip".

- ULTRON's voice is now cloned from the user's chosen take (the cached AI tip about fine-tuning on sensitive data, plus the two closest takes by speaker verification) instead of the greeting takes, which measured as the most different voice in the cache. 97 saved phrases were re-recorded in that voice and installed when clearly closer (originals backed up under `~/.ultron/tts_cache/voice_backup_before_ai_tip_voice`).

- Double-clap trigger (`ultron/audio/clap_detector.py`, `ultron/runtime/clap_trigger.py`): two claps 0.15-0.8 s apart, isolated from surrounding sound, play the configured Spotify track (default Black Sabbath - Iron Man). Active only while the window is on screen. New `spotify_play_track` action opens the track in the Spotify app (starting Spotify if needed) and falls back to the Web API.


- Neon purple "Neon Plasma" theme replacing the red cockpit palette, including state accents, log colors, and a new plasma-orb window and tray icon.
- Voice-reactive plasma core (`ultron/ui/plasma_orb.py`, `ultron/ui/orb_view.py`) driven by a live microphone spectrum analyzer (`ultron/audio/spectrum_monitor.py`). The equalizer and waveform meters now show the real spectrum too.
- Redesigned home dashboard: greeting with live weather, Todoist agenda, a command bar for typed commands, a quick-actions grid, live system vitals with ring gauges, and voice-command hints.
- News briefings (`ultron/integrations/news.py`, `ultron/ui/news_page.py`): French headlines from franceinfo and Le Monde and AI headlines from MIT Technology Review, The Verge and TechCrunch, by voice, quick action, or the new News page.
- Direct listening: while the window is open on screen, ULTRON hears commands without the wake word (filler noises are ignored and a spoken "Ultron" prefix is stripped). Minimized or in the tray, the wake word is required again. Controlled by `JARVIS_DIRECT_LISTEN_WHEN_VISIBLE`.
- Todoist integration (`ultron/integrations/todoist.py`) with voice actions to list, add, and complete tasks, plus a Connect Todoist dialog that saves the token to `.env`.

### Changed

- Greeting-voice cloning: every live Fish Audio request now sends the cached greeting recordings as reference audio (MessagePack, new `msgpack` dependency), so news and AI answers use the same voice as the greetings instead of a new interpretation of the voice model each time. `JARVIS_FISH_REFERENCE_MODE=voice_id` restores the old behaviour.
- One consistent Ultron voice: every live reply is generated in a single Fish Audio request cloned from the greeting recordings, with conservative sampling (`temperature` 0.45, `top_p` 0.6, `condition_on_previous_chunks`). Verified with an ECAPA speaker-verification simulation of a full session: per-sentence requests and pitch-shifting (tried first) produced segments that scored as a different speaker; the final pipeline kept every segment on the greeting voice. Clips are only loudness-matched afterwards (`JARVIS_VOICE_MATCH`).

- Lowered and aligned the wake-word and command listeners' default microphone energy threshold (300/200 → 150) so normal speaking volume registers without needing to raise your voice.
- Made the wake listener's pause threshold configurable via `JARVIS_PAUSE_THRESHOLD` instead of a hardcoded value, matching the command listener.

## v1.0.0 - Stable Release

### Added

- Added stable release readiness documentation for the first `v1.0.0` release line.
- Added explicit stable-release scope and limitations so public docs do not overclaim sandboxing, encryption, installer signing, or cloud privacy behavior.

### Changed

- Aligned package metadata and CLI version output with the `1.0.0` stable release.
- Updated README, SECURITY, and CONTRIBUTING guidance for stable public release readiness while preserving v0.9.0 security hardening language.

### Verified

- Stable readiness is covered by README/version contract tests, release checks, hygiene checks, security tests, provider tests, memory privacy tests, Ruff, unittest, pytest, and CI-equivalent smoke commands.

### Added

- Added an MIT license for public open-source distribution.
- Added a public roadmap with feature gaps, missing features, difficulty groups, and implementation phases.
- Added an open-source readiness audit check for required public repository files.
- Added a pull request template for safer community contributions.
- Added a code of conduct for public collaboration.
- Added provider health checks for Groq, Gemini, and optional local LLM endpoints.
- Added privacy masking for runtime event details and structured context before disk writes.
- Added active permission profile visibility to the desktop cockpit.
- Added Health Center safe repair plans with dry-run and apply actions for allowlisted local fixes.
- Added masked runtime audit events for Health Center dry-run, apply, and unsupported repair attempts.
- Added safe Health Center log rotation for runtime posture warnings.
- Redesigned the desktop shell into a black cyber hologram JARVIS interface with a central figure, large title, and primary speak control.
- Reworked the central hologram into a circular HUD ring with rotating arcs, radial ticks, spokes, pulse core, and particles.
- Polished the UI into a larger arc-reactor-focused cockpit with inner triads, light channels, stronger glow rings, and tighter bottom telemetry.
- Replaced the misleading press-to-talk control with a wake-word status panel and moved reactor labels outside the core.
- Added an optimization workflow document with scan baselines, latency targets, UI performance work, memory cleanup, and release gates.
- Added GPU telemetry to the cockpit status strip while keeping Groq AI visibility.
- Added premium HUD depth effects, sidebar pulse dots, terminal corner accents, and animated mini-reactor details.
- Added dashboard assistant state profiles for booting, standby, listening, processing, executing, speaking, error, and offline modes.
- Added structured command stream events with `[INFO]`, `[VOICE]`, `[CMD]`, `[TASK]`, `[OK]`, `[WARN]`, and `[ERROR]` prefixes.
- Added sidebar navigation for Dashboard, System Monitor, Modules, Integrations, Security, and Settings pages.
- Added live secondary page data for system telemetry, module readiness, integrations, security, and settings.
- Added runtime lifecycle UI events for listening, routing, executing, speaking, completion, and failure states.
- Added screenshot regression checks for core cockpit pages to catch blank or visually broken UI renders.
- Added public release readiness reporting for docs, local hygiene, quality gates, and signing readiness.
- Added repository hygiene and public release commands for GitHub publication preparation.
- Added recursive hygiene scanning for generated artifacts, bytecode, archives, runtime event streams, and suspicious non-placeholder secret assignments.
- Added v0.3.0 local plugin manifest validation, plugin permission registry, safe plugin context, registry, loader, lifecycle hooks, and failure-isolation tests.
- Added plugin developer documentation for manifests, permissions, lifecycle hooks, and safe local testing.
- Added v0.4.0 voice UX foundations: explicit voice state machine, safer wake-word matching, microphone diagnostics, push-to-talk fallback, TTS queue, and injected voice controller tests.
- Added voice setup and troubleshooting documentation for optional wake-word, push-to-talk, microphone, TTS, and offline STT behavior.
- Added v0.5.0 Windows portable package policy, dry-run build workflow, artifact verifier, and release-focused tests.
- Added Windows portable usage and build documentation with SmartScreen, privacy, and cleanup guidance.
- Added v0.6.0 configuration foundations: typed non-secret settings schema, ConfigManager, user-local and portable-aware paths, validation diagnostics, safe export, environment compatibility bridge, and Settings UI model.
- Added release-safety coverage to keep real `config/settings.json` files out of source and portable packages.
- Added v0.7.0 memory privacy and data controls for masked listing/viewing, explicit note deletion, clear, and masked JSON export flows.
- Added v0.8.0 provider routing foundations with a local-first provider, isolated Groq provider adapter, explicit cloud fallback control, and provider privacy tests.
- Added v0.9.0 security hardening helpers for process command validation, scoped path checks, stricter URL rejection, plugin loader entrypoint boundaries, and plugin/runtime artifact coverage.

### Changed

- Split the monolithic product feature test suite into smaller domain-focused files for easier CI triage and maintenance.
- Updated README status and license information for GitHub publication.
- Cleaned repository ignore rules into plain English.
- Expanded environment template comments around free-first and optional integrations.
- Removed visible Settings, Plugins, Logs, and large wake-word control clutter from the main cockpit.
- Kept the assistant in wake-word standby with a minimal `STANDBY - SAY JARVIS` status.
- Hardened startup greeting voice output so TTS failures are logged without stopping the runtime.
- Kept arc reactor labels inside the canvas at smaller UI sizes.
- Updated the cockpit background to the blue-black `#0B0E1B` palette, reduced reactor label overlap, and modernized the window control cluster.
- Fine-tuned reactor label spacing, moved the title/subtitle block lower, and restyled the window controls into a flat dark strip with cyan controls.
- Removed the custom top-right window control strip, centered the date capsule independently, and refined vertical spacing around the reactor and title stack.
- Rebuilt the cockpit around the reference HUD layout with the requested palette, left icon rail, framed shell, terminal equalizer, top controls, and bottom status dock.
- Animated the terminal equalizer and bottom waveform so both HUD signal areas update continuously instead of using static drawings.
- Moved reusable HUD canvas drawing into `ui_hud_effects.py` to keep the main desktop window easier to maintain.
- Connected the reactor, status line, subtitle, title, equalizer activity, and runtime UI callbacks to the assistant state system.
- Normalized legacy runtime UI messages into professional terminal event categories.
- Split sidebar navigation and secondary page builders into focused UI modules.
- Replaced Phase 4 placeholder cards with live status/value/detail cards.
- Connected command routing, action execution, and TTS speech output to the cockpit state machine.
- Added a visual quality gate that captures Dashboard, System Monitor, Integrations, and Security pages.
- Updated CI dependency installation to include developer tooling required for linting and PyInstaller release builds.
- Hardened `.gitignore` for Python caches, env files, logs, archives, coverage output, IDE files, and generated release artifacts while keeping `.env.example` trackable.
- Treated release signing as optional for public source releases while keeping signing checks visible for executable and model artifact releases.
- Documented source release exclusions and pytest-compatible test execution.
- Reduced optional integration traceback noise for Groq, Spotify, microphone input, and TTS audio fallback paths.
- Improved plugin marketplace metadata with plugin IDs, permission summaries, risk levels, and manifest compatibility warnings.
- Preserved legacy plugin manifest compatibility while guiding new plugins toward stable `id` and explicit `permissions` fields.
- Hardened wake-word listener matching to use normalized whole-token detection and wake-word disabled mode.
- Expanded `.env.example` with optional voice, wake-word, push-to-talk, and TTS flags.
- Kept portable packaging additive to the source workflow and documented full installer support as future work.
- Updated the Settings UI path so non-secret preferences save through ConfigManager instead of writing raw `.env` files.
- Connected normal note, habit, and preference writes to ConfigManager privacy flags so privacy mode can stop new persistent memory collection.
- Changed AI fallback defaults so local routing remains first and Groq cloud fallback stays off unless explicitly enabled in non-secret settings and environment configuration.
- Hardened runtime process helpers to keep `shell=False` while blocking destructive executables, shell execution flags, and pipe-to-shell command patterns unless a guarded runtime action explicitly permits them.
- Hardened release hygiene and portable policy coverage for plugin cache/state artifacts alongside provider cache/state artifacts.

### Verified

- Product feature coverage now runs through focused startup/workflow, command/provider, security/memory, release/eval, audio/offline, and quality/maintenance test modules.
- Plugin coverage now includes manifest validation, permission boundaries, safe context behavior, registry discovery, loader isolation, lifecycle hooks, and security-boundary tests.
- Voice coverage now uses mocked microphone, wake-word, push-to-talk, TTS, and controller flows without requiring real audio hardware.
- Portable release coverage now verifies artifact layout, dry-run behavior, include rules, private-data exclusions, folder checks, and ZIP traversal rejection without running PyInstaller.
- Security coverage now includes command/process safety, path traversal, unsafe URL protocols, plugin entrypoint boundaries, and plugin/provider runtime artifact blockers.
- Unit tests, Ruff linting, project audit, health check, and feature quality checks are used as the current quality gate.
