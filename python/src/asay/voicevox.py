from __future__ import annotations

import hashlib
import json
import os
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable


def run_cmd(
    cmd: list[str],
    *,
    check: bool = True,
    capture_output: bool = True,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=check, text=True, capture_output=capture_output, env=env)


def desktop_env(*, display: str | None = None) -> dict[str, str]:
    env = os.environ.copy()
    if display:
        env["DISPLAY"] = display
    if "XDG_RUNTIME_DIR" not in env:
        candidate = f"/run/user/{os.getuid()}"
        if os.path.isdir(candidate):
            env["XDG_RUNTIME_DIR"] = candidate
    if "DBUS_SESSION_BUS_ADDRESS" not in env:
        xdg_runtime = env.get("XDG_RUNTIME_DIR")
        if xdg_runtime:
            bus = os.path.join(xdg_runtime, "bus")
            if os.path.exists(bus):
                env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    return env


class VoiceVoxSpeaker:
    def __init__(
        self,
        *,
        base_url: str,
        speaker: int,
        volume_scale: float,
        speed_scale: float,
        sink: str | None,
        cache_dir: str,
        enabled: bool,
        overlay_client: Any | None,
        logger: Callable[[str], None],
        _run_cmd: Callable[..., subprocess.CompletedProcess[str]] = run_cmd,
        _desktop_env: Callable[[], dict[str, str]] | None = None,
        _urlopen: Callable[..., Any] = urllib.request.urlopen,
        _popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.speaker = speaker
        self.volume_scale = volume_scale
        self.speed_scale = speed_scale
        self.log = logger
        self._run_cmd = _run_cmd
        self._desktop_env_provider = _desktop_env or desktop_env
        self._urlopen = _urlopen
        self._popen = _popen
        self.sink = sink or self._default_sink()
        self.cache_dir = Path(cache_dir)
        self.enabled = enabled
        self.overlay = overlay_client
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _audio_env(self) -> dict[str, str]:
        return self._desktop_env_provider()

    def _default_sink(self) -> str | None:
        env = self._audio_env()
        try:
            completed = self._run_cmd(["pactl", "info"], env=env)
            for line in completed.stdout.splitlines():
                if line.startswith("Default Sink: "):
                    sink = line.split(": ", 1)[1].strip()
                    if sink:
                        return sink
        except Exception:
            pass
        try:
            completed = self._run_cmd(["pactl", "list", "short", "sinks"], env=env)
            sinks: list[str] = []
            for line in completed.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    sinks.append(parts[1])
            for sink in sinks:
                if "hdmi" in sink.lower():
                    return sink
            for sink in sinks:
                if ".monitor" not in sink.lower():
                    return sink
        except Exception:
            pass
        return None

    def ready(self) -> bool:
        try:
            with self._urlopen(f"{self.base_url}/version", timeout=2.0) as response:
                return 200 <= response.status < 300
        except Exception:
            return False

    def _synth_to_file(self, text: str, out_path: Path) -> None:
        query_url = f"{self.base_url}/audio_query?text={urllib.parse.quote(text)}&speaker={self.speaker}"
        query_request = urllib.request.Request(query_url, method="POST")
        with self._urlopen(query_request, timeout=10.0) as response:
            query = json.loads(response.read().decode("utf-8"))
        query["volumeScale"] = self.volume_scale
        query["speedScale"] = self.speed_scale
        body = json.dumps(query).encode("utf-8")
        synth_url = f"{self.base_url}/synthesis?speaker={self.speaker}"
        synth_request = urllib.request.Request(
            synth_url,
            method="POST",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        with self._urlopen(synth_request, timeout=20.0) as response:
            out_path.write_bytes(response.read())

    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha1(
            f"{self.speaker}|{self.volume_scale}|{self.speed_scale}|{text}".encode("utf-8")
        ).hexdigest()[:16]
        return self.cache_dir / f"ack-{key}.wav"

    def prepare(self, texts: list[str]) -> None:
        if not self.enabled:
            return
        if self.overlay and getattr(self.overlay, "enabled", False):
            self.log(f"VOICEVOX overlay IPC target: {self.overlay.endpoint}")
        self.log(
            f"VOICEVOX audio sink: {self.sink or '<none>'}"
        )
        self.log(
            "VOICEVOX params: "
            f"speaker={self.speaker} volumeScale={self.volume_scale} speedScale={self.speed_scale}"
        )
        if not self.ready():
            self.log("VOICEVOX not ready; continuing without voice")
            self.enabled = False
            return
        for text in texts:
            path = self._cache_path(text)
            if path.exists() and path.stat().st_size > 44:
                continue
            try:
                self._synth_to_file(text, path)
                self.log(f"VOICEVOX cached: {path}")
            except Exception as exc:
                self.log(f"VOICEVOX cache error: {exc}")
                self.enabled = False
                return

    def speak(self, text: str, *, wait: bool = False) -> Any | None:
        if not self.enabled:
            return None
        wav_path = self._cache_path(text)
        try:
            if not wav_path.exists() or wav_path.stat().st_size <= 44:
                self._synth_to_file(text, wav_path)
        except Exception as exc:
            self.log(f"VOICEVOX synth error: {exc}")
            return None
        if self.overlay and getattr(self.overlay, "enabled", False):
            try:
                return self.overlay.speak(text=text, wav_path=wav_path, wait=wait)
            except Exception as exc:
                self.log(f"overlay speak failed; fallback to paplay: {exc}")
        if not self.sink:
            self.sink = self._default_sink()
        if not self.sink:
            self.log("VOICEVOX speak skipped: no sink")
            return None
        cmd = ["paplay", "--device", self.sink, str(wav_path)]
        env = self._audio_env()
        try:
            if wait:
                self._run_cmd(cmd, capture_output=True, env=env)
                return None
            return self._popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
        except Exception as exc:
            self.log(f"paplay error: {exc}")
            return None
