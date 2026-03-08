from __future__ import annotations

import json
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from asay.voicevox import VoiceVoxSpeaker


class _FakeResponse:
    def __init__(self, payload: bytes, *, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None

    def read(self) -> bytes:
        return self._payload


def test_prepare_disables_voice_when_voicevox_is_not_ready() -> None:
    logs: list[str] = []
    speaker = VoiceVoxSpeaker(
        base_url="http://127.0.0.1:50021",
        speaker=89,
        volume_scale=2.5,
        speed_scale=1.25,
        sink=None,
        cache_dir=tempfile.mkdtemp(prefix="asay-cache-"),
        enabled=True,
        overlay_client=None,
        logger=logs.append,
        _run_cmd=lambda *args, **kwargs: types.SimpleNamespace(stdout="Default Sink: sink0\n"),
        _desktop_env=lambda: {},
        _urlopen=lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("down")),
    )

    speaker.prepare(["承知しました"])

    assert speaker.enabled is False
    assert any("VOICEVOX not ready" in line for line in logs)


def test_speak_prefers_overlay_client_when_enabled() -> None:
    overlay = types.SimpleNamespace(
        enabled=True,
        endpoint="127.0.0.1:47832",
        speak=mock.Mock(return_value="overlay-handle"),
    )
    with tempfile.TemporaryDirectory(prefix="asay-cache-") as cache_dir:
        speaker = VoiceVoxSpeaker(
            base_url="http://127.0.0.1:50021",
            speaker=89,
            volume_scale=2.5,
            speed_scale=1.25,
            sink="sink0",
            cache_dir=cache_dir,
            enabled=True,
            overlay_client=overlay,
            logger=lambda _msg: None,
            _run_cmd=lambda *args, **kwargs: types.SimpleNamespace(stdout=""),
            _desktop_env=lambda: {},
            _urlopen=lambda *_args, **_kwargs: _FakeResponse(b"{}"),
        )

        wav_path = Path(cache_dir) / "ack-test.wav"
        wav_path.write_bytes(b"RIFF" + (b"\0" * 64))
        with mock.patch.object(speaker, "_cache_path", return_value=wav_path):
            result = speaker.speak("承知しました", wait=False)

    assert result == "overlay-handle"
    overlay.speak.assert_called_once_with(text="承知しました", wav_path=wav_path, wait=False)


def test_speak_falls_back_to_paplay_when_overlay_fails() -> None:
    overlay = types.SimpleNamespace(
        enabled=True,
        endpoint="127.0.0.1:47832",
        speak=mock.Mock(side_effect=RuntimeError("overlay down")),
    )
    popen_calls: list[list[str]] = []

    def fake_popen(cmd: list[str], **_kwargs):
        popen_calls.append(cmd)
        return "paplay-proc"

    with tempfile.TemporaryDirectory(prefix="asay-cache-") as cache_dir:
        speaker = VoiceVoxSpeaker(
            base_url="http://127.0.0.1:50021",
            speaker=89,
            volume_scale=2.5,
            speed_scale=1.25,
            sink="sink0",
            cache_dir=cache_dir,
            enabled=True,
            overlay_client=overlay,
            logger=lambda _msg: None,
            _run_cmd=lambda *args, **kwargs: types.SimpleNamespace(stdout=""),
            _desktop_env=lambda: {},
            _urlopen=lambda *_args, **_kwargs: _FakeResponse(b"{}"),
            _popen=fake_popen,
        )

        wav_path = Path(cache_dir) / "ack-test.wav"
        wav_path.write_bytes(b"RIFF" + (b"\0" * 64))
        with mock.patch.object(speaker, "_cache_path", return_value=wav_path):
            result = speaker.speak("承知しました", wait=False)

    assert result == "paplay-proc"
    assert popen_calls == [["paplay", "--device", "sink0", str(wav_path)]]


def test_prepare_primes_missing_cache_entries() -> None:
    calls: list[str] = []

    def fake_urlopen(request, timeout=0.0):  # noqa: ANN001
        url = request.full_url if hasattr(request, "full_url") else str(request)
        calls.append(url)
        if "audio_query" in url:
            return _FakeResponse(json.dumps({"accentPhrases": [], "speedScale": 1.0}).encode("utf-8"))
        return _FakeResponse(b"RIFF" + (b"\0" * 64))

    with tempfile.TemporaryDirectory(prefix="asay-cache-") as cache_dir:
        speaker = VoiceVoxSpeaker(
            base_url="http://127.0.0.1:50021",
            speaker=89,
            volume_scale=2.5,
            speed_scale=1.25,
            sink="sink0",
            cache_dir=cache_dir,
            enabled=True,
            overlay_client=None,
            logger=lambda _msg: None,
            _run_cmd=lambda *args, **kwargs: types.SimpleNamespace(stdout=""),
            _desktop_env=lambda: {},
            _urlopen=fake_urlopen,
        )

        speaker.prepare(["承知しました"])

        assert len(list(Path(cache_dir).glob("ack-*.wav"))) == 1
        assert any("audio_query" in url for url in calls)
        assert any("synthesis" in url for url in calls)
