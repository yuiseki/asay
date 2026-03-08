# ADR 001: asay — Technology Selection and Design

## Status

Accepted for phased migration

## Context

`asay` is the **Mouth** of the AI agent body (see [yuiclaw ADR 002](../../yuiclaw/docs/ADR/002-sensorimotor-unix-philosophy.md)).

**Single Responsibility:** Receive text via stdin or acomm, synthesize speech via VOICEVOX, play audio output.

### PoC Reference

`/home/yuiseki/Workspaces/tmp/whispercpp-listen/voice_command_loop.py`

The PoC performs VOICEVOX synthesis inline within the voice command loop, mixed with command parsing and VacuumTube control. `asay` extracts only the **speak** portion: text → VOICEVOX → audio.

Additionally, `/home/yuiseki/Workspaces/repos/acaption/` now provides the caption IPC surface for subtitle-synchronized playback. The old Tauri PoC remains only as historical reference.

## Decision

### Language & Runtime

Final target remains **Rust**, but the first migrated slice is a **Python compatibility layer** extracted directly from `tmp/whispercpp-listen`.

Rationale:

- current runtime contract already exists in Python
- Wave 1 of the migration is extraction, not rewrite
- voice runtime regressions are more expensive than language inconsistency at this stage

### Text Synthesis

**VOICEVOX HTTP API** (`localhost:50021`):
- Already deployed on the target system
- Two-step API: `POST /audio_query` → `POST /synthesis` → WAV bytes
- Speaker ID: configurable via `--speaker` (default: 1)
- `asay` does **not** embed VOICEVOX. It is a client.

```sh
# Step 1
curl -s -X POST "http://localhost:50021/audio_query?text=こんにちは&speaker=1"
# → audio_query JSON

# Step 2
curl -s -X POST "http://localhost:50021/synthesis?speaker=1" \
  -H "Content-Type: application/json" \
  -d "<audio_query JSON>" \
  --output speech.wav
```

### Audio Playback

**Primary:** `paplay` subprocess (PipeWire PulseAudio compat) — WAV bytes piped via stdin.
**Fallback:** `rodio` (Rust crate) for direct PCM playback if `paplay` is unavailable.

Rationale: `paplay` is battle-tested in the PoC environment. `rodio` provides a pure-Rust fallback for portability.

### Subtitle Synchronization (Secondary Mode)

When `--subtitle` flag is set, send the text to `ashow` via acomm **before** audio starts:

```json
{"type": "ShowSubtitle", "text": "こんにちは", "duration_ms": 2400}
```

This enables synchronized caption display. In the current migration slice, the VOICEVOX helper accepts an injected `acaption` IPC client and prefers overlay-driven synchronized playback when available.

### Input Format

**stdin** — plain text, line-by-line. Each line is a separate utterance.

```sh
echo "今日の天気は晴れです" | asay
acore | asay         # pipe AI response directly to voice
ahear | acore | asay # full hear → think → speak loop
```

**acomm subscription:** When `--subscribe` flag is set, listen for `SpeakRequest` events on the acomm socket.

### CLI Interface

```
asay [OPTIONS] [TEXT]

Arguments:
  [TEXT]  Text to speak (if provided, ignores stdin)

Options:
  --speaker <ID>         VOICEVOX speaker ID (default: 1)
  --voicevox-url <URL>   VOICEVOX API endpoint (default: http://localhost:50021)
  --subtitle             Also send subtitle to ashow via acomm
  --subscribe            Subscribe to acomm SpeakRequest events (daemon mode)
  --acomm-socket <PATH>  acomm socket path (default: /tmp/acomm.sock)
  --speed <RATE>         Speech speed scale (default: 1.0)
  --quiet                Suppress status messages
```

### Output

`asay` produces **audio output only**. It writes nothing to stdout in normal operation (enabling clean pipe chains). Status/error messages go to stderr.

## Current Implementation Snapshot

As of 2026-03-08, `repos/asay/python/src/asay/voicevox.py` owns:

- VOICEVOX readiness probe
- two-step synthesis (`audio_query` -> `synthesis`)
- cache key / cache file policy
- sink detection via `pactl`
- `paplay` fallback
- optional overlay-first playback via injected caption client

Not yet implemented here:

- standalone `asay` CLI
- stdin / acomm subscription mode
- Rust runtime

## Consequences

- `asay` already serves as the reusable voice-output module for migration work
- `asay` will later become a composable UNIX sink: `... | asay`
- Any module can speak by piping text: `echo "hello" | asay`
- VOICEVOX lifecycle is managed externally (by `abeat` or user)
- Subtitle rendering is delegated to `ashow` — `asay` does not render UI

## Implementation Plan

### Phase 1: compatibility slice

1. Extract `VoiceVoxSpeaker` from `tmp/whispercpp-listen`
2. Freeze cache / overlay / fallback behavior with Python tests
3. Rewire `voice_command_loop.py` to import `asay`

### Phase 2: standalone runtime

1. Scaffold Rust project with `clap` CLI
2. Port the Python compatibility behavior without changing external contracts
3. Implement stdin line reader loop
4. Implement acomm `SpeakRequest` subscriber (daemon mode)
5. Implement `--subtitle` acomm publish to ashow
6. Keep Python tests or equivalent contract tests as migration oracle
