# asay

Voice output helpers for the `a*` stack.

## Current Scope

- Python compatibility slice for `tmp/whispercpp-listen` migration
- `VoiceVoxSpeaker` extracted from `voice_command_loop.py`
- VOICEVOX two-step HTTP synthesis
- local WAV cache
- caption-overlay aware playback via injected `acaption` IPC client
- `paplay` fallback when overlay playback is unavailable

## Current Layout

```text
python/
  src/asay/
  tests/
```

## Test

```bash
cd python
pytest tests/test_voicevox.py
```

## Notes

- This is not yet the final standalone `asay` CLI described in ADR 001
- current purpose is to shrink `tmp/whispercpp-listen` safely without rewriting runtime behavior
