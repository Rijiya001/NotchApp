import asyncio, atexit, base64, ctypes, json, subprocess, threading
from PyQt6.QtCore import QObject, pyqtSignal
from pycaw.pycaw import AudioUtilities

try:
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as SMTC
    from winrt.windows.storage.streams import Buffer, InputStreamOptions, DataReader
    HAS_WINRT = True
except (ImportError, OSError):
    SMTC = Buffer = InputStreamOptions = DataReader = None
    HAS_WINRT = False

_MEDIA_VK = {"toggle": 0xB3, "next": 0xB0, "prev": 0xB1}

_PS_SMTC_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::InputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Windows.Forms
$asTaskGen = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($op, $t) {
    $task = $asTaskGen.MakeGenericMethod($t).Invoke($null, @($op))
    $task.Wait(-1) | Out-Null
    return $task.Result
}

$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType=WindowsRuntime]
$asStream = [System.IO.WindowsRuntimeStreamExtensions].GetMethod('AsStream', [type[]]@([Windows.Storage.Streams.IRandomAccessStream]))

$mgr = $null
try {
    $mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
} catch {
    exit 1
}
if (-not $mgr) { exit 1 }

$cmdQueue = New-Object 'System.Collections.Concurrent.ConcurrentQueue[string]'
$readerThread = New-Object System.Threading.Thread([System.Threading.ThreadStart]{
    try {
        while ($true) {
            $line = [Console]::In.ReadLine()
            if ($null -eq $line) { break }
            $cmdQueue.Enqueue($line)
        }
    } catch {}
})
$readerThread.IsBackground = $true
$readerThread.Start()

$lastKey = $null
$tries = 0
$tick = 0
$curSession = $null
$polls = 0

function Emit-None {
    [Console]::Out.WriteLine('{"none":true}')
    [Console]::Out.Flush()
    $script:lastKey = $null
    $script:tries = 0
    $script:curSession = $null
}

while ($true) {
    [System.Windows.Forms.Application]::DoEvents()
    $cmd = $null
    while ($cmdQueue.TryDequeue([ref]$cmd)) {
        $sCmd = $curSession
        if (-not $sCmd) { try { $sCmd = $mgr.GetCurrentSession() } catch {} }
        if ($sCmd) {
            try {
                if ($cmd -eq 'toggle') { $null = Await ($sCmd.TryTogglePlayPauseAsync()) ([bool]) }
                elseif ($cmd -eq 'next') { $null = Await ($sCmd.TrySkipNextAsync()) ([bool]) }
                elseif ($cmd -eq 'prev') { $null = Await ($sCmd.TrySkipPreviousAsync()) ([bool]) }
                elseif ($cmd.StartsWith('seek ')) {
                    $sec = [double]$cmd.Substring(5)
                    $null = Await ($sCmd.TryChangePlaybackPositionAsync([int64]($sec * 10000000))) ([bool])
                }
            } catch {}
            $tick = 10
        }
    }

    if ($tick -ge 10 -or $tick -eq 0) {
        $tick = 0
        $polls++
        try {
            if ($polls % 5 -eq 0) {
                $fresh = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
                if ($fresh) { $mgr = $fresh }
            }
            $s = $mgr.GetCurrentSession()
            if (-not $s) {
                $sessions = $mgr.GetSessions()
                if ($sessions -and $sessions.Count -gt 0) {
                    foreach ($cand in $sessions) {
                        $ci = $cand.GetPlaybackInfo()
                        if ($ci -and [int]$ci.PlaybackStatus -eq 4) { $s = $cand; break }
                    }
                    if (-not $s) { $s = $sessions[0] }
                }
            }
            $curSession = $s
            if (-not $s) {
                Emit-None
            } else {
                $info = $s.GetPlaybackInfo()
                $status = if ($info) { [int]$info.PlaybackStatus } else { 0 }
                if ($status -eq 0) {
                    Emit-None
                } else {
                    $props = Await ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
                    $tl = $s.GetTimelineProperties()
                    $title = if ($props -and $props.Title) { [string]$props.Title } else { '' }
                    $artist = if ($props -and $props.Artist) { [string]$props.Artist } else { '' }
                    $playing = ($status -eq 4)
                    if ([string]::IsNullOrWhiteSpace($title) -and [string]::IsNullOrWhiteSpace($artist) -and -not $playing) {
                        Emit-None
                    } else {
                        $pos = 0.0
                        $end = 0.0
                        if ($tl) {
                            $pos = [double]$tl.Position.TotalSeconds
                            $end = [double]($tl.EndTime - $tl.StartTime).TotalSeconds
                        }
                        $obj = @{
                            title = $title
                            artist = $artist
                            playing = $playing
                            pos = $pos
                            end = $end
                        }
                        $key = "$title`n$artist"
                        if ($key -ne $lastKey) {
                            $thumbB64 = $null
                            if ($props -and $props.Thumbnail) {
                                try {
                                    $st = Await ($props.Thumbnail.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
                                    if ($st) {
                                        $netStream = $asStream.Invoke($null, @($st))
                                        $ms = New-Object System.IO.MemoryStream
                                        $netStream.CopyTo($ms)
                                        $bytes = $ms.ToArray()
                                        $netStream.Dispose()
                                        $ms.Dispose()
                                        if ($bytes -and $bytes.Length -gt 0) {
                                            $thumbB64 = [Convert]::ToBase64String($bytes)
                                        }
                                    }
                                } catch {}
                            }
                            $tries++
                            if ($thumbB64 -or $tries -gt 3) {
                                $obj['thumb'] = $thumbB64
                                $lastKey = $key
                                $tries = 0
                            }
                        }
                        $json = $obj | ConvertTo-Json -Compress
                        [Console]::Out.WriteLine($json)
                        [Console]::Out.Flush()
                    }
                }
            }
        } catch {
            Emit-None
        }
    }

    $tick++
    Start-Sleep -Milliseconds 100
}
"""


def _send_media_key(name):
    vk = _MEDIA_VK.get(name)
    if not vk:
        return
    try:
        u = ctypes.windll.user32
        u.keybd_event(vk, 0, 0, 0)
        u.keybd_event(vk, 0, 2, 0)
    except Exception:
        pass


def get_volume():
    try:
        return AudioUtilities.GetSpeakers().EndpointVolume
    except Exception:
        pass
    return None


class Media(QObject):
    updated = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.loop = None
        self.session = None
        self._key = None
        self._tries = 0
        self._ps_proc = None
        self._stopped = False
        if HAS_WINRT:
            self.loop = asyncio.new_event_loop()
            threading.Thread(target=self._run, daemon=True).start()
        else:
            threading.Thread(target=self._run_ps_bridge, daemon=True).start()
        atexit.register(self.stop)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._poll())

    def _run_ps_bridge(self):
        encoded = base64.b64encode(_PS_SMTC_SCRIPT.encode("utf-16le")).decode("ascii")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        while not self._stopped:
            try:
                self._ps_proc = subprocess.Popen(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=flags,
                )
                for line in self._ps_proc.stdout:
                    if self._stopped:
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if "thumb" in d:
                        b64 = d["thumb"]
                        d["thumb"] = base64.b64decode(b64) if b64 else None
                    self.updated.emit(d)
            except Exception:
                pass
            if not self._stopped:
                self.updated.emit({"none": True})
                import time
                time.sleep(2)

    async def _thumb(self, props):
        try:
            stream = await props.thumbnail.open_read_async()
            buf = Buffer(stream.size)
            await stream.read_async(buf, stream.size, InputStreamOptions.READ_AHEAD)
            data = bytearray(buf.length)
            DataReader.from_buffer(buf).read_bytes(data)
            return bytes(data)
        except Exception:
            return None

    async def _poll(self):
        mgr = await SMTC.request_async()
        while not self._stopped:
            try:
                s = mgr.get_current_session()
                self.session = s
                if s is None:
                    self.updated.emit({"none": True})
                    self._key = None
                else:
                    props = await s.try_get_media_properties_async()
                    info, tl = s.get_playback_info(), s.get_timeline_properties()
                    d = dict(
                        title=props.title,
                        artist=props.artist,
                        playing=int(info.playback_status) == 4,
                        pos=tl.position.total_seconds(),
                        end=(tl.end_time - tl.start_time).total_seconds(),
                    )
                    key = (props.title, props.artist)
                    if key != self._key:
                        th = await self._thumb(props)
                        self._tries += 1
                        if th or self._tries > 3:
                            d["thumb"] = th
                            self._key = key
                            self._tries = 0
                    self.updated.emit(d)
            except Exception:
                pass
            await asyncio.sleep(1)

    def cmd(self, name, arg=None):
        if HAS_WINRT and self.session:
            asyncio.run_coroutine_threadsafe(self._cmd(name, arg), self.loop)
        elif self._ps_proc and self._ps_proc.poll() is None and self._ps_proc.stdin:
            try:
                msg = f"seek {float(arg)}\n" if name == "seek" and arg is not None else f"{name}\n"
                self._ps_proc.stdin.write(msg)
                self._ps_proc.stdin.flush()
            except Exception:
                _send_media_key(name)
        else:
            _send_media_key(name)

    def stop(self):
        self._stopped = True
        p = self._ps_proc
        if p and p.poll() is None:
            try:
                if p.stdin:
                    p.stdin.close()
            except Exception:
                pass
            try:
                p.terminate()
            except Exception:
                pass

    async def _cmd(self, name, arg):
        s = self.session
        try:
            if name == "toggle":
                await s.try_toggle_play_pause_async()
            elif name == "next":
                await s.try_skip_next_async()
            elif name == "prev":
                await s.try_skip_previous_async()
            elif name == "seek":
                await s.try_change_playback_position_async(int(arg * 10000000))
        except Exception:
            pass
