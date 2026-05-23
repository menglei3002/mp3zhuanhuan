# -*- coding: utf-8 -*-
"""音乐加密格式 → MP3 转换工具 (GUI版)
支持: NCM, QMC, MGG, MFLAC, KGM, KGMA, VPR, KWM, 及 OGG/FLAC 等通用格式
"""
import os
import sys
import json
import shutil
import tempfile
import hashlib
import subprocess
import time
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinterdnd2 import TkinterDnD

# frida 为延迟导入（仅 MGG/MFLAC 需要，用到时才 import）
_frida_module = None
_HAS_FRIDA = None  # None=未检测, True/False=已检测


def _get_frida():
    """延迟导入 frida，避免 PyInstaller 自动打包"""
    global _frida_module, _HAS_FRIDA
    if _HAS_FRIDA is not None:
        return _frida_module
    try:
        import frida as _f
        _frida_module = _f
        _HAS_FRIDA = True
    except ImportError:
        _frida_module = None
        _HAS_FRIDA = False
    return _frida_module


def has_frida():
    _get_frida()
    return _HAS_FRIDA

# -- UTF-8 --
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ============================================================
# 持久化配置
# ============================================================

def _config_path():
    appdata = os.environ.get("APPDATA", os.path.expanduser("~"))
    cfg_dir = os.path.join(appdata, "音乐加密解密转MP3")
    os.makedirs(cfg_dir, exist_ok=True)
    return os.path.join(cfg_dir, "config.json")


def _load_config():
    try:
        with open(_config_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_config(cfg):
    try:
        with open(_config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        import sys
        print(f"[ConfigSaveError] {e}", file=sys.stderr)


# ============================================================
# 环境检测
# ============================================================

def _res(path):
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), path)


def _find_ffmpeg():
    exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    for p in [os.path.join(exe_dir, "ffmpeg.exe"), _res("ffmpeg.exe")]:
        if os.path.exists(p):
            return p
    found = shutil.which("ffmpeg")
    if found:
        return found
    # 标准安装路径
    local_apps = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs",
                              "音乐加密解密转MP3", "ffmpeg.exe")
    for p in [local_apps,
              r"C:\Program Files\音乐加密解密转MP3\ffmpeg.exe",
              r"C:\Program Files (x86)\音乐加密解密转MP3\ffmpeg.exe",
              r"C:\ffmpeg\bin\ffmpeg.exe"]:
        if os.path.exists(p):
            return p
    return None


def _find_qqmusic():
    paths = [
        r"D:\QQMusic\QQMusic.exe",
        r"C:\Program Files (x86)\Tencent\QQMusic\QQMusic.exe",
        r"C:\Program Files\Tencent\QQMusic\QQMusic.exe",
    ]
    for d in [os.environ.get("USERPROFILE", ""), os.environ.get("LOCALAPPDATA", "")]:
        if d:
            paths.append(os.path.join(d, r"AppData\Local\Tencent\QQMusic\QQMusic.exe"))
    for p in paths:
        if os.path.exists(p):
            return p
    try:
        import winreg
        for root, key in [(winreg.HKEY_CURRENT_USER, r"Software\Tencent\QQMusic"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Tencent\QQMusic")]:
            try:
                with winreg.OpenKey(root, key) as k:
                    d = winreg.QueryValueEx(k, "InstallDir")[0]
                    qq = os.path.join(d, "QQMusic.exe")
                    if os.path.exists(qq):
                        return qq
            except OSError:
                pass
    except ImportError:
        pass
    return None


# ============================================================
# 格式检测
# ============================================================

ALL_ENCRYPTED_EXTS = {".ncm", ".qmc0", ".qmc2", ".qmc3", ".qmcflac", ".qmcogg",
                      ".qmcra", ".mflac", ".mflac0", ".mgg", ".mgg1", ".mggl",
                      ".kgm", ".kgma", ".vpr", ".kwm",
                      ".xm", ".x2m", ".x3m", ".mg3d"}
PLAIN_EXTS = {".ogg", ".flac", ".wav", ".ape", ".wma", ".m4a", ".aac", ".wv",
              ".opus", ".aiff", ".mp3"}

SUPPORTED_EXTS = ALL_ENCRYPTED_EXTS | PLAIN_EXTS

AUDIO_FORMATS = {
    "mp3":  {"ext": ".mp3",  "label": "MP3 (320kbps)",   "args": ["-b:a", "320k"]},
    "ogg":  {"ext": ".ogg",  "label": "OGG Vorbis",       "args": ["-c:a", "libvorbis", "-q:a", "6"]},
    "flac": {"ext": ".flac", "label": "FLAC (无损)",       "args": ["-c:a", "flac"]},
    "wav":  {"ext": ".wav",  "label": "WAV (无损)",        "args": []},
    "aac":  {"ext": ".m4a",  "label": "AAC (320kbps)",     "args": ["-c:a", "aac", "-b:a", "320k", "-strict", "-2"]},
    "opus": {"ext": ".opus", "label": "Opus (256kbps)",    "args": ["-c:a", "libopus", "-b:a", "256k"]},
}


def _is_musicex(filepath):
    ext = os.path.splitext(filepath)[1].lower()
    if ext not in (".mgg", ".mflac"):
        return False
    try:
        with open(filepath, "rb") as f:
            f.seek(-32, 2)
            tail = f.read(32)
            return b"musicex" in tail
    except Exception:
        return False


def _detect_format(filepath):
    ext = os.path.splitext(filepath)[1].lower()

    if _is_musicex(filepath):
        return "musicex"

    try:
        from takiyasha.algorithms import get_encryption_format
        fmt = get_encryption_format(ext)
        if fmt:
            return fmt
    except Exception:
        pass

    if ext == ".kwm":
        return "kwm"

    if ext in PLAIN_EXTS:
        return "plain"

    return None


# ============================================================
# 元数据写入 (mutagen)
# ============================================================

def _write_metadata(output_path, metadata):
    """将歌曲信息与封面写入输出文件"""
    if not metadata:
        return
    has_tags = any(metadata.get(k) for k in ("title", "artist", "album", "cover_data"))
    if not has_tags:
        return

    ext = os.path.splitext(output_path)[1].lower()
    try:
        if ext == ".mp3":
            _write_mp3_metadata(output_path, metadata)
        elif ext == ".flac":
            _write_flac_metadata(output_path, metadata)
    except Exception:
        pass


def _write_mp3_metadata(output_path, metadata):
    from mutagen.mp3 import MP3
    from mutagen.id3 import ID3, APIC, TIT2, TPE1, TALB

    audio = MP3(output_path, ID3=ID3)
    if audio.tags is None:
        audio.add_tags()

    if metadata.get("title"):
        audio.tags.add(TIT2(encoding=3, text=metadata["title"]))
    if metadata.get("artist"):
        audio.tags.add(TPE1(encoding=3, text=metadata["artist"]))
    if metadata.get("album"):
        audio.tags.add(TALB(encoding=3, text=metadata["album"]))
    if metadata.get("cover_data"):
        cover = metadata["cover_data"]
        mime = "image/jpeg" if cover[:4] == b"\xff\xd8\xff" else "image/png"
        audio.tags.add(APIC(encoding=3, mime=mime, type=3, data=cover))

    audio.save()


def _write_flac_metadata(output_path, metadata):
    from mutagen.flac import FLAC, Picture

    audio = FLAC(output_path)
    if metadata.get("title"):
        audio["title"] = metadata["title"]
    if metadata.get("artist"):
        audio["artist"] = metadata["artist"]
    if metadata.get("album"):
        audio["album"] = metadata["album"]
    if metadata.get("cover_data"):
        cover = metadata["cover_data"]
        pic = Picture()
        pic.type = 3
        pic.mime = "image/jpeg" if cover[:4] == b"\xff\xd8\xff" else "image/png"
        pic.desc = "Cover"
        pic.data = cover
        audio.add_picture(pic)
        audio.save()
    else:
        audio.save()


# ============================================================
# 解密引擎
# ============================================================

class DecryptEngine:
    def __init__(self):
        self.ffmpeg_path = _find_ffmpeg()
        self._frida_session = None
        self._frida_script = None

    # ---- Frida (musicex) ----

    def _frida_ensure(self):
        fr = _get_frida()
        if not fr:
            return False
        if self._frida_session:
            try:
                self._frida_script.exports_sync.decrypt
                return True
            except Exception:
                self._frida_cleanup()
        try:
            self._frida_session = fr.attach("QQMusic.exe")
        except fr.ProcessNotFoundError:
            return False
        with open(_res("hook_qq_music.js"), "r", encoding="utf-8") as f:
            self._frida_script = self._frida_session.create_script(f.read())
        self._frida_script.load()
        return True

    def _frida_cleanup(self):
        try:
            if self._frida_session:
                self._frida_session.detach()
        except Exception:
            pass
        self._frida_session = None
        self._frida_script = None

    def _decrypt_musicex(self, src, dst, output_fmt="mp3", progress=None, log=None,
                         cancel_flag=None):
        if not self._frida_ensure():
            raise RuntimeError("无法连接QQ音乐，musicex格式需要QQ音乐运行并登录")

        if cancel_flag and cancel_flag.is_set():
            return False

        ext = os.path.splitext(src)[1].lower()
        raw_ext = ".ogg" if ext == ".mgg" else ".flac"

        tmpdir = tempfile.mkdtemp(prefix="mu_")
        tmp_src = os.path.join(tmpdir, "src" + ext)
        tmp_raw = os.path.join(tmpdir, "out" + raw_ext)
        try:
            shutil.copyfile(src, tmp_src)
            if log: log("Frida解密(musicex): " + os.path.basename(src))
            if progress: progress(10)
            self._frida_script.exports_sync.decrypt(tmp_src, tmp_raw)

            if cancel_flag and cancel_flag.is_set():
                return False

            if progress: progress(50)
            self._transcode(tmp_raw, dst, output_fmt, progress, log)
            return True
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # ---- takiyasha (ncm, qmc, kgm) ----

    def _decrypt_takiyasha(self, src, dst, output_fmt="mp3", progress=None, log=None,
                           cancel_flag=None):
        from takiyasha import new_decoder

        if log: log("解密: " + os.path.basename(src))
        if progress: progress(10)

        tmpdir = tempfile.mkdtemp(prefix="tk_")
        try:
            decoder = new_decoder(src)

            # 提取元数据
            metadata = {}
            for attr, key in [("music_title", "title"),
                              ("music_artists", "artist"),
                              ("music_album", "album")]:
                val = getattr(decoder, attr, None)
                if val:
                    metadata[key] = str(val)
            cover = getattr(decoder, "music_cover_data", None)
            if cover and isinstance(cover, bytes) and len(cover) > 100:
                metadata["cover_data"] = cover

            if cancel_flag and cancel_flag.is_set():
                return False

            out_name = getattr(decoder, 'get_filename', lambda: None)() \
                       or getattr(decoder, 'music_title', None) \
                       or os.path.splitext(os.path.basename(src))[0]
            tmp_out = os.path.join(tmpdir, out_name)

            with open(tmp_out, "wb") as outf:
                decoder.seek(0, 2)
                total = decoder.tell()
                decoder.seek(0)
                chunk_size = 1024 * 1024
                while True:
                    if cancel_flag and cancel_flag.is_set():
                        return False
                    data = decoder.read(chunk_size)
                    if not data:
                        break
                    outf.write(data)

            if progress: progress(50)
            self._transcode(tmp_out, dst, output_fmt, progress, log)
            if progress: progress(90)

            # 写入元数据（封面、歌曲信息）
            if metadata:
                try:
                    _write_metadata(dst, metadata)
                except Exception:
                    pass

            if progress: progress(100)
            return True
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # ---- KWM 解密 ----

    def _decrypt_kwm(self, src, dst, output_fmt="mp3", progress=None, log=None,
                     cancel_flag=None):
        """酷我音乐 KWM 格式解密"""
        if log: log("解密(KWM): " + os.path.basename(src))
        if progress: progress(10)

        tmpdir = tempfile.mkdtemp(prefix="kwm_")
        try:
            with open(src, "rb") as f:
                data = bytearray(f.read())

            if cancel_flag and cancel_flag.is_set():
                return False

            # KWM 头部通常 0x400 字节; 尝试多种 XOR mask
            header_offset = 0x400 if len(data) > 0x400 else 0
            xor_masks = [0xCD, 0xA3, 0x7F, 0xB2]

            audio_start = header_offset
            # 检测原始格式的 magic bytes 以确定是否需要 XOR
            post_header = bytes(data[header_offset:header_offset + 16])
            known_magics = [b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2",
                            b"fLaC", b"OggS", b"RIFF"]

            if not any(post_header.startswith(m) for m in known_magics):
                # 需要解密: 尝试 XOR masks
                best_mask = xor_masks[0]
                for mask in xor_masks:
                    test = bytearray(data[header_offset:header_offset + 4])
                    for i in range(4):
                        test[i] ^= mask
                    if bytes(test)[:2] in (b"ID", b"\xff\xfb", b"\xff\xf3",
                                           b"\xff\xf2", b"fL", b"Og", b"RI"):
                        best_mask = mask
                        break

                for i in range(header_offset, len(data)):
                    data[i] ^= best_mask

                # 检测解密后的实际音频格式
                decrypted_start = bytes(data[header_offset:header_offset + 4])
                if decrypted_start.startswith(b"ID3") or decrypted_start[:2] == b"\xff\xfb":
                    out_ext = ".mp3"
                elif decrypted_start.startswith(b"fLaC"):
                    out_ext = ".flac"
                elif decrypted_start.startswith(b"OggS"):
                    out_ext = ".ogg"
                elif decrypted_start.startswith(b"RIFF"):
                    out_ext = ".wav"
                else:
                    out_ext = ".mp3"
            else:
                out_ext = ".mp3"
                if post_header.startswith(b"fLaC"):
                    out_ext = ".flac"
                elif post_header.startswith(b"OggS"):
                    out_ext = ".ogg"

            tmp_out = os.path.join(tmpdir, "decoded" + out_ext)
            with open(tmp_out, "wb") as f:
                f.write(data[audio_start:])

            if progress: progress(50)
            self._transcode(tmp_out, dst, output_fmt, progress, log)
            return True
        except Exception as e:
            raise RuntimeError(f"KWM解密失败: {e}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # ---- 通用转码 ----

    def _transcode(self, src_audio, dst_path, output_fmt="mp3", progress=None, log=None,
                   metadata=None):
        if not self.ffmpeg_path:
            raise RuntimeError("ffmpeg未找到，请将ffmpeg.exe放在程序同目录")
        os.makedirs(os.path.dirname(dst_path) or ".", exist_ok=True)
        fmt_info = AUDIO_FORMATS.get(output_fmt, AUDIO_FORMATS["mp3"])
        if log: log(f"转码{output_fmt.upper()}: " + os.path.basename(dst_path))

        cmd = [self.ffmpeg_path, "-i", src_audio]

        # 文本元数据
        if metadata:
            for tag, ff_key in [("title", "title"), ("artist", "artist"), ("album", "album")]:
                if metadata.get(tag):
                    cmd += ["-metadata", f"{ff_key}={metadata[tag]}"]

        cmd += fmt_info["args"] + ["-y", dst_path]
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                                errors="replace")
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg失败:\n{result.stderr[:300]}")
        if progress: progress(95)

    # ---- 统一入口 ----

    def convert(self, src, dst, output_fmt="mp3", progress=None, log=None,
                cancel_flag=None):
        fmt = _detect_format(src)
        if fmt is None:
            raise ValueError(f"不支持的格式: {os.path.splitext(src)[1]}")

        if cancel_flag and cancel_flag.is_set():
            return False

        if fmt == "musicex":
            return self._decrypt_musicex(src, dst, output_fmt, progress, log, cancel_flag)
        elif fmt in ("ncm", "qmc", "kgm"):
            try:
                return self._decrypt_takiyasha(src, dst, output_fmt, progress, log, cancel_flag)
            except Exception as e:
                # .mgg/.mflac QMCv2 旧格式 takiyasha 可能不识别, 降级到 Frida
                ext = os.path.splitext(src)[1].lower()
                if ext in (".mgg", ".mflac") and not _is_musicex(src):
                    if log: log(f"takiyasha失败({e}), 尝试Frida...")
                    return self._decrypt_musicex(src, dst, output_fmt, progress, log, cancel_flag)
                raise
        elif fmt == "kwm":
            return self._decrypt_kwm(src, dst, output_fmt, progress, log, cancel_flag)
        elif fmt == "plain":
            if log: log("直接转码: " + os.path.basename(src))
            if progress: progress(10)
            self._transcode(src, dst, output_fmt, progress, log)
            if progress: progress(100)
            return True
        else:
            raise ValueError(f"未知格式: {fmt}")

    def needs_qqmusic(self, files):
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext in (".mgg", ".mflac"):
                return True
        return False

    def cleanup(self):
        self._frida_cleanup()


# ============================================================
# GUI
# ============================================================

class App:
    # -- 暗色主题配色 --
    C_BG       = "#16162a"
    C_CARD     = "#1f1f3a"
    C_SURFACE  = "#2a2a48"
    C_BORDER   = "#333358"
    C_ACCENT   = "#7c5cfc"
    C_ACCENT_H = "#9171ff"
    C_TEXT     = "#e4e4f0"
    C_TEXT_DIM = "#8a8aaa"
    C_SUCCESS  = "#44d9a0"
    C_ERROR    = "#ff5c5c"
    C_WARN     = "#ffa940"

    def __init__(self):
        self.root = TkinterDnD.Tk()
        self.root.title("音乐加密解密转MP3")
        self.root.geometry("800x700")
        self.root.minsize(720, 550)
        self.root.configure(bg=self.C_BG)

        self._setup_theme()
        self.engine = DecryptEngine()
        self.files = {}
        self._cancel_flag = threading.Event()
        self._converting = False

        cfg = _load_config()
        exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        self.output_dir = cfg.get("output_dir", exe_dir)
        if not os.path.isdir(self.output_dir):
            self.output_dir = exe_dir
        self.default_output_fmt = cfg.get("default_format", "mp3")
        if self.default_output_fmt not in AUDIO_FORMATS:
            self.default_output_fmt = "mp3"

        self._build_ui()
        self.root.after(200, self._setup_drag_drop)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _setup_theme(self):
        style = ttk.Style()
        style.theme_use("clam")

        # 全局默认
        style.configure(".", background=self.C_BG, foreground=self.C_TEXT,
                        fieldbackground=self.C_SURFACE, borderwidth=0,
                        font=("Microsoft YaHei UI", 9))
        style.configure("TFrame", background=self.C_BG)
        style.configure("TLabel", background=self.C_BG, foreground=self.C_TEXT)
        style.configure("TLabelFrame", background=self.C_BG, foreground=self.C_TEXT,
                        bordercolor=self.C_BORDER, relief="solid", borderwidth=1)
        style.configure("TLabelFrame.Label", background=self.C_BG, foreground=self.C_TEXT_DIM,
                        font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("TButton", background=self.C_SURFACE, foreground=self.C_TEXT,
                        borderwidth=1, bordercolor=self.C_BORDER, relief="solid",
                        font=("Microsoft YaHei UI", 9), padding=(14, 6))
        style.map("TButton",
                  background=[("active", self.C_ACCENT), ("disabled", self.C_BG)],
                  foreground=[("active", "#ffffff"), ("disabled", self.C_TEXT_DIM)],
                  bordercolor=[("active", self.C_ACCENT)])
        style.configure("TProgressbar", background=self.C_ACCENT,
                        troughcolor=self.C_SURFACE, borderwidth=0, thickness=8)
        style.configure("TCombobox", fieldbackground=self.C_SURFACE, background=self.C_SURFACE,
                        foreground=self.C_TEXT, arrowcolor=self.C_TEXT,
                        selectbackground=self.C_ACCENT, selectforeground="#fff")
        style.map("TCombobox",
                  fieldbackground=[("readonly", self.C_SURFACE)],
                  background=[("readonly", self.C_SURFACE)])
        self.root.option_add("*TCombobox*Listbox.background", self.C_SURFACE)
        self.root.option_add("*TCombobox*Listbox.foreground", self.C_TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", self.C_ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        # Scrollbar
        style.configure("Vertical.TScrollbar", background=self.C_SURFACE,
                        troughcolor=self.C_BG, arrowcolor=self.C_TEXT_DIM,
                        borderwidth=0)
        style.map("Vertical.TScrollbar",
                  background=[("active", self.C_BORDER)])

        # 标题
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 16, "bold"),
                        foreground=self.C_TEXT, background=self.C_BG)
        # 普通标签
        style.configure("Dim.TLabel", foreground=self.C_TEXT_DIM, background=self.C_BG,
                        font=("Microsoft YaHei UI", 8))
        # 主按钮
        style.configure("Primary.TButton", font=("Microsoft YaHei UI", 11, "bold"),
                        background=self.C_ACCENT, foreground="#ffffff",
                        borderwidth=0, padding=(18, 8))
        style.map("Primary.TButton",
                  background=[("active", self.C_ACCENT_H), ("disabled", self.C_SURFACE)],
                  foreground=[("disabled", self.C_TEXT_DIM)])
        # 停止按钮
        style.configure("Danger.TButton", font=("Microsoft YaHei UI", 11, "bold"),
                        background=self.C_ERROR, foreground="#ffffff",
                        borderwidth=0, padding=(18, 8))
        style.map("Danger.TButton",
                  background=[("active", "#ff7070")])
        # 小按钮
        style.configure("Small.TButton", font=("Microsoft YaHei UI", 9),
                        padding=(10, 4))

        # Treeview
        style.configure("Treeview", background=self.C_CARD, foreground=self.C_TEXT,
                        fieldbackground=self.C_CARD, borderwidth=0,
                        font=("Microsoft YaHei UI", 9))
        style.configure("Treeview.Heading", background=self.C_SURFACE,
                        foreground=self.C_TEXT_DIM, relief="flat",
                        font=("Microsoft YaHei UI", 9, "bold"), padding=(8, 6))
        style.map("Treeview.Heading",
                  background=[("active", self.C_BORDER)])
        style.map("Treeview",
                  background=[("selected", self.C_ACCENT)],
                  foreground=[("selected", "#ffffff")])

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=(20, 16))
        main.pack(fill="both", expand=True)

        # === 顶部标题栏 ===
        header = ttk.Frame(main)
        header.pack(fill="x", pady=(0, 12))
        ttk.Label(header, text="音乐加密格式转换", style="Title.TLabel").pack(side="left")
        # ffmpeg 状态胶囊
        ff_ok = bool(self.engine.ffmpeg_path)
        ff_badge = tk.Frame(header, bg=self.C_SUCCESS if ff_ok else self.C_WARN,
                            padx=10, pady=2, cursor="hand2")
        ff_badge.pack(side="right")
        tk.Label(ff_badge, text="ffmpeg ✓" if ff_ok else "ffmpeg ✗",
                bg=ff_badge["bg"], fg="#000000" if ff_ok else "#1a1a2e",
                font=("Microsoft YaHei UI", 8, "bold")).pack()
        ff_badge.bind("<Button-1>", lambda e: self._open_output_dir())

        # 格式说明
        fmts = "NCM · QMC · MGG · MFLAC · KGM · KGMA · VPR · KWM · 通用音频"
        ttk.Label(main, text=fmts, style="Dim.TLabel").pack(pady=(0, 12))

        # === 输出目录卡片 ===
        out_card = tk.Frame(main, bg=self.C_CARD, highlightthickness=1,
                           highlightbackground=self.C_BORDER)
        out_card.pack(fill="x", pady=(0, 12))

        out_inner = tk.Frame(out_card, bg=self.C_CARD, padx=14, pady=10)
        out_inner.pack(fill="x")
        tk.Label(out_inner, text="输出目录", bg=self.C_CARD, fg=self.C_TEXT_DIM,
                font=("Microsoft YaHei UI", 8, "bold")).pack(anchor="w")

        out_row = tk.Frame(out_inner, bg=self.C_CARD)
        out_row.pack(fill="x", pady=(4, 0))
        self.out_dir_label = tk.Label(out_row, text=self.output_dir,
                                      bg=self.C_CARD, fg=self.C_ACCENT,
                                      font=("Consolas", 9), cursor="hand2",
                                      anchor="w")
        self.out_dir_label.pack(side="left", fill="x", expand=True)
        self.out_dir_label.bind("<Button-1>", lambda e: self._open_output_dir())
        ttk.Button(out_row, text="打开", style="Small.TButton",
                   command=self._open_output_dir).pack(side="left", padx=(8, 4))
        ttk.Button(out_row, text="更改", style="Small.TButton",
                   command=self._change_output_dir).pack(side="left")

        # === 工具栏 ===
        toolbar = ttk.Frame(main)
        toolbar.pack(fill="x", pady=(0, 10))

        ttk.Button(toolbar, text="＋ 添加歌曲", style="Small.TButton",
                   command=self._add_files).pack(side="left", padx=(0, 8))

        self.convert_btn = ttk.Button(toolbar, text="▶ 全部转换", style="Primary.TButton",
                                       command=self._convert_all, state="disabled")
        self.convert_btn.pack(side="left", padx=(0, 8))

        tk.Label(toolbar, text="格式", bg=self.C_BG, fg=self.C_TEXT_DIM,
                font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(4, 4))
        self.fmt_var = tk.StringVar(value=self.default_output_fmt)
        self.fmt_combo = ttk.Combobox(toolbar, textvariable=self.fmt_var,
                                      values=list(AUDIO_FORMATS.keys()),
                                      state="readonly", width=6)
        self.fmt_combo.pack(side="left", padx=(0, 8))
        self.fmt_combo.bind("<<ComboboxSelected>>", self._on_format_changed)

        ttk.Button(toolbar, text="清空", style="Small.TButton",
                   command=self._clear_list).pack(side="left")

        self.status_label = tk.Label(toolbar, text="", bg=self.C_BG, fg=self.C_TEXT_DIM,
                                     font=("Microsoft YaHei UI", 9))
        self.status_label.pack(side="right")

        # === 文件列表 ===
        list_card = tk.Frame(main, bg=self.C_CARD, highlightthickness=1,
                            highlightbackground=self.C_BORDER)
        list_card.pack(fill="both", expand=True, pady=(0, 10))

        list_header = tk.Frame(list_card, bg=self.C_CARD, padx=14, pady=10)
        list_header.pack(fill="x")
        tk.Label(list_header, text="待转换文件", bg=self.C_CARD, fg=self.C_TEXT_DIM,
                font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")

        columns = ("filename", "size", "fmt", "status")
        self.tree = ttk.Treeview(list_card, columns=columns, show="headings", height=9,
                                 selectmode="extended")
        self.tree.heading("filename", text="文件名")
        self.tree.heading("size", text="大小")
        self.tree.heading("fmt", text="格式")
        self.tree.heading("status", text="状态")
        self.tree.column("filename", width=360, minwidth=200)
        self.tree.column("size", width=70, minwidth=60, anchor="center")
        self.tree.column("fmt", width=75, minwidth=60, anchor="center")
        self.tree.column("status", width=100, minwidth=80, anchor="center")

        scrollbar = ttk.Scrollbar(list_card, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(14, 0), pady=(0, 10))
        scrollbar.pack(side="right", fill="y", pady=(0, 10), padx=(0, 4))

        # Treeview 隔行变色
        self.tree.tag_configure("even", background="#1c1c34")
        self._tree_alt_row()

        # 右键菜单
        self.tree_menu = tk.Menu(self.root, tearoff=0,
                                 bg=self.C_SURFACE, fg=self.C_TEXT,
                                 activebackground=self.C_ACCENT, activeforeground="#fff",
                                 borderwidth=0, font=("Microsoft YaHei UI", 9))
        self.fmt_menu = tk.Menu(self.tree_menu, tearoff=0,
                                bg=self.C_SURFACE, fg=self.C_TEXT,
                                activebackground=self.C_ACCENT, activeforeground="#fff",
                                borderwidth=0, font=("Microsoft YaHei UI", 9))
        for fmt_key in AUDIO_FORMATS:
            self.fmt_menu.add_command(
                label=AUDIO_FORMATS[fmt_key]["label"],
                command=lambda f=fmt_key: self._convert_selected_to(f)
            )
        self.tree_menu.add_cascade(label="转换为 ▸", menu=self.fmt_menu)
        self.tree_menu.add_separator()
        self.tree_menu.add_command(label="打开输出目录", command=self._open_selected_dir)
        self.tree_menu.add_command(label="删除选中", command=self._remove_selected)
        self.tree.bind("<Button-3>", self._on_tree_right_click)
        self.tree.bind("<Delete>", lambda e: self._remove_selected())
        self.tree.bind("<Double-1>", self._on_tree_double_click)

        # === 进度条 ===
        self.progress = ttk.Progressbar(main, mode="determinate")
        self.progress.pack(fill="x", pady=(0, 8))

        # === 日志面板 ===
        log_card = tk.Frame(main, bg=self.C_CARD, highlightthickness=1,
                           highlightbackground=self.C_BORDER)
        log_card.pack(fill="both", expand=True)

        log_header = tk.Frame(log_card, bg=self.C_CARD, padx=14, pady=10)
        log_header.pack(fill="x")
        tk.Label(log_header, text="转换日志", bg=self.C_CARD, fg=self.C_TEXT_DIM,
                font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")

        self.log_text = tk.Text(log_card, height=15, wrap="word", state="disabled",
                                font=("Consolas", 10), bg=self.C_BG, fg=self.C_TEXT,
                                insertbackground=self.C_TEXT, relief="flat",
                                borderwidth=0, padx=14, pady=8,
                                selectbackground=self.C_ACCENT, selectforeground="#fff")
        log_scroll = ttk.Scrollbar(log_card, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True, padx=(14, 0), pady=(0, 10))
        log_scroll.pack(side="right", fill="y", pady=(0, 10), padx=(0, 4))

        # 日志颜色标签
        self.log_text.tag_configure("success", foreground=self.C_SUCCESS)
        self.log_text.tag_configure("error", foreground=self.C_ERROR)
        self.log_text.tag_configure("warn", foreground=self.C_WARN)

    def _tree_alt_row(self):
        """为 Treeview 添加隔行背景色"""
        for i, item in enumerate(self.tree.get_children()):
            tag = "even" if i % 2 == 0 else ""
            self.tree.item(item, tags=(tag,))

    # ---- 拖放 ----

    def _setup_drag_drop(self):
        try:
            self.root.drop_target_register("*")
            self.root.dnd_bind("<<Drop>>", self._on_drop)
        except Exception as e:
            self._log(f"拖放初始化失败: {e}")

    def _on_drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        for path in paths:
            if os.path.isfile(path):
                self._add_file(path)

    # ---- 日志 ----

    def _log(self, msg, level="info"):
        tag = ""
        if level == "success":
            tag = "success"
        elif level == "error":
            tag = "error"
        elif level == "warn":
            tag = "warn"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{time.strftime('%H:%M:%S')}  {msg}\n", (tag,))
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    # ---- 文件管理 ----

    @property
    def _cache_dir(self):
        d = os.path.join(tempfile.gettempdir(), "qqmusic_convert_cache")
        os.makedirs(d, exist_ok=True)
        return d

    def _cache_path(self, src_path):
        """生成缓存路径，基于文件内容hash避免冲突"""
        h = hashlib.md5(src_path.encode()).hexdigest()[:12]
        name = os.path.basename(src_path)
        return os.path.join(self._cache_dir, h + "_" + name)

    def _add_file(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext not in SUPPORTED_EXTS:
            return
        # 去重：基于原始路径
        for cached_path, info in self.files.items():
            if info.get("original_path") == path:
                self._log(f"已存在，跳过: {os.path.basename(path)}")
                return
        fmt = _detect_format(path) or ext
        size_mb = os.path.getsize(path) / (1024 * 1024)
        target_ext = AUDIO_FORMATS[self.default_output_fmt]["ext"]
        out_name = os.path.splitext(os.path.basename(path))[0] + target_ext
        # 复制到缓存目录，使原始文件移动后不受影响
        cached = self._cache_path(path)
        try:
            shutil.copy2(path, cached)
        except Exception as e:
            self._log(f"缓存复制失败，使用原始路径: {e}")
            cached = path
        else:
            self._log(f"已缓存: {os.path.basename(path)}")
        self.files[cached] = {"dst": os.path.join(self.output_dir, out_name),
                               "status": "等待中", "original_path": path}
        self.tree.insert("", "end", values=(os.path.basename(path), f"{size_mb:.1f}MB",
                                             fmt.upper(), "等待中"))
        self._tree_alt_row()
        self._update_convert_btn()
        self.status_label.configure(text=f"共 {len(self.files)} 首")
        self._save_config()

    def _add_files(self):
        ext_patterns = " ".join("*" + e for e in sorted(ALL_ENCRYPTED_EXTS | {".ogg", ".flac", ".wav"}))
        paths = filedialog.askopenfilenames(
            title="选择音乐文件",
            filetypes=[
                ("所有支持的格式", ext_patterns),
                ("加密音乐", "*.ncm *.qmc* *.mflac *.mflac0 *.mgg *.mgg1 *.kgm *.kgma *.vpr *.kwm"),
                ("通用音频", "*.ogg *.flac *.wav *.ape *.m4a *.aac"),
                ("所有文件", "*.*"),
            ]
        )
        for path in paths:
            self._add_file(path)

    # ---- 右键菜单 ----

    def _on_tree_right_click(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            if item not in self.tree.selection():
                self.tree.selection_set(item)
            # 正在转换中禁用菜单
            if not self._converting:
                self.tree_menu.post(event.x_root, event.y_root)

    # ---- 双击 ----

    def _on_tree_double_click(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return
        vals = self.tree.item(item, "values")
        filename = vals[0]

        for src, info in self.files.items():
            orig_name = os.path.basename(info.get("original_path", src))
            if orig_name == filename:
                dst = info.get("dst", "")
                if os.path.isfile(dst):
                    os.startfile(dst)
                    self._log(f"打开文件: {os.path.basename(dst)}")
                elif os.path.isdir(self.output_dir):
                    os.startfile(self.output_dir)
                return

        # 没找到文件，打开输出目录
        if os.path.isdir(self.output_dir):
            os.startfile(self.output_dir)

    def _open_selected_dir(self):
        """右键菜单：打开选中文件的输出目录"""
        selected = self.tree.selection()
        for item in selected:
            vals = self.tree.item(item, "values")
            for src, info in self.files.items():
                orig_name = os.path.basename(info.get("original_path", src))
                if orig_name == vals[0]:
                    dst = info.get("dst", "")
                    if os.path.isfile(dst):
                        os.startfile(os.path.dirname(dst))
                    else:
                        os.startfile(self.output_dir)
                    return
        os.startfile(self.output_dir)

    def _remove_selected(self):
        if self._converting:
            return
        selected = self.tree.selection()
        for item in selected:
            vals = self.tree.item(item, "values")
            for path in list(self.files.keys()):
                info = self.files[path]
                orig_name = os.path.basename(info.get("original_path", path))
                if orig_name == vals[0]:
                    # 删除缓存文件
                    if path != info.get("original_path") and os.path.isfile(path):
                        try:
                            os.remove(path)
                        except Exception:
                            pass
                    del self.files[path]
                    break
            self.tree.delete(item)
        self._tree_alt_row()
        self._update_convert_btn()
        self.status_label.configure(text=f"共 {len(self.files)} 首" if self.files else "")

    # ---- 输出目录 ----

    def _open_output_dir(self):
        os.startfile(self.output_dir)

    def _change_output_dir(self):
        d = filedialog.askdirectory(title="选择输出目录", initialdir=self.output_dir)
        if d:
            # 规范化路径
            d = os.path.abspath(d)
            try:
                os.makedirs(d, exist_ok=True)
            except Exception as e:
                self._log(f"无法使用该目录: {e}", "error")
                return
            if not os.access(d, os.W_OK):
                self._log(f"目录无写入权限: {d}", "error")
                return
            old = self.output_dir
            self.output_dir = d
            self.out_dir_label.configure(text=d)
            target_ext = AUDIO_FORMATS[self.default_output_fmt]["ext"]
            for src, info in self.files.items():
                orig_name = os.path.basename(info.get("original_path", src))
                out_name = os.path.splitext(orig_name)[0] + target_ext
                info["dst"] = os.path.join(self.output_dir, out_name)
            self._log(f"输出目录已更改: {old} → {d}")
            self._save_config()

    # ---- 格式选择器 ----

    def _on_format_changed(self, event=None):
        new_fmt = self.fmt_var.get()
        if new_fmt not in AUDIO_FORMATS:
            return
        self.default_output_fmt = new_fmt
        target_ext = AUDIO_FORMATS[new_fmt]["ext"]
        for src, info in self.files.items():
            orig_name = os.path.basename(info.get("original_path", src))
            out_name = os.path.splitext(orig_name)[0] + target_ext
            info["dst"] = os.path.join(self.output_dir, out_name)
        self._log(f"默认输出格式切换为: {AUDIO_FORMATS[new_fmt]['label']}")
        self._save_config()

    # ---- 配置持久化 ----

    def _save_config(self):
        _save_config({
            "output_dir": self.output_dir,
            "default_format": self.default_output_fmt,
        })

    # ---- 转换 ----

    def _set_item_status(self, item, status):
        vals = list(self.tree.item(item, "values"))
        vals[-1] = status
        tags = self.tree.item(item, "tags")
        self.tree.item(item, values=vals, tags=tags)

    def _update_tree_item(self, filename, status):
        for item in self.tree.get_children():
            if self.tree.item(item, "values")[0] == filename:
                vals = list(self.tree.item(item, "values"))
                vals[-1] = status
                tags = self.tree.item(item, "tags")
                self.tree.item(item, values=vals, tags=tags)
                return

    def _set_converting(self, active):
        """切换转换中/空闲的 UI 状态"""
        self._converting = active
        if active:
            self.convert_btn.configure(text="■ 停止转换", style="Danger.TButton",
                                       command=self._stop_conversion,
                                       state="normal")
            self.fmt_combo.configure(state="disabled")
        else:
            self._cancel_flag.clear()
            self.convert_btn.configure(text="▶ 全部转换", style="Primary.TButton",
                                       command=self._convert_all)
            self.fmt_combo.configure(state="readonly")
            self._update_convert_btn()

    def _stop_conversion(self):
        self._cancel_flag.set()
        self._log("正在取消... (处理完当前文件后停止)")
        self.convert_btn.configure(state="disabled")

    def _ensure_qqmusic(self, files):
        if not self.engine.needs_qqmusic(files):
            return
        fr = _get_frida()
        if not fr:
            self._log("未安装Frida，MGG/MFLAC格式需要: pip install frida")
            return
        try:
            fr.attach("QQMusic.exe")
        except fr.ProcessNotFoundError:
            qq = _find_qqmusic()
            if qq:
                self._log("musicex格式需要QQ音乐，正在启动...")
                subprocess.Popen([qq], shell=True, creationflags=0x08000000)
                for _ in range(30):
                    time.sleep(1)
                    try:
                        fr.attach("QQMusic.exe")
                        self._log("QQ音乐已连接 ✓")
                        return
                    except fr.ProcessNotFoundError:
                        pass
                self._log("QQ音乐启动超时，musicex格式将失败")
            else:
                self._log("未找到QQ音乐，musicex格式将无法解密")

    def _clear_list(self):
        if self._converting:
            return
        # 删除所有缓存文件
        for path, info in self.files.items():
            if path != info.get("original_path") and os.path.isfile(path):
                try:
                    os.remove(path)
                except Exception:
                    pass
        self.files.clear()
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._update_convert_btn()
        self.status_label.configure(text="")

    def _update_convert_btn(self):
        if not self._converting:
            self.convert_btn.configure(state="normal" if self.files else "disabled")

    # ---- 批量转换（全部转换按钮） ----

    def _convert_all(self):
        if not self.files or self._converting:
            return

        self._ensure_qqmusic(list(self.files.keys()))

        # 输出目录预检
        out_dir = self.output_dir
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as e:
            self._log(f"无法创建输出目录: {out_dir} → {e}", "error")
            return
        if not os.access(out_dir, os.W_OK):
            self._log(f"输出目录无写入权限: {out_dir}", "error")
            return

        self._log(f"▶ 开始转换 {len(self.files)} 首 → {AUDIO_FORMATS[self.default_output_fmt]['label']}")
        self._log(f"   输出到: {out_dir}")

        self._set_converting(True)
        output_fmt = self.default_output_fmt
        target_ext = AUDIO_FORMATS[output_fmt]["ext"]

        self.progress["maximum"] = 100 * len(self.files)
        self.progress["value"] = 0

        def _run():
            total = len(self.files)
            done = 0
            cancelled = False

            for src, info in list(self.files.items()):
                if self._cancel_flag.is_set():
                    cancelled = True
                    break

                orig_name = os.path.basename(info.get("original_path", src))
                out_name = os.path.splitext(orig_name)[0] + target_ext
                dst = os.path.join(self.output_dir, out_name)
                info["dst"] = dst

                if os.path.exists(dst):
                    self._log(f"跳过(已存在): {orig_name}", "warn")
                    info["status"] = "已完成"
                    self.root.after(0, lambda n=orig_name: self._update_tree_item(n, f"已完成 ✓"))
                    self.root.after(0, lambda d=done: self.progress.configure(value=(d + 1) * 100))
                    done += 1
                    continue

                # 缓存恢复：如果缓存丢失但原始文件还在，重新缓存
                if not os.path.isfile(src):
                    original = info.get("original_path", "")
                    if original and os.path.isfile(original):
                        try:
                            cached = self._cache_path(original)
                            shutil.copy2(original, cached)
                            src = cached
                            # 更新 files 字典的 key
                            self.files[cached] = self.files.pop(src)
                            self._log(f"已重新缓存: {orig_name}")
                        except Exception:
                            pass
                    if not os.path.isfile(src):
                        self._log(f"失败: {orig_name} → 源文件未找到", "error")
                        info["status"] = "失败"
                        self.root.after(0, lambda n=orig_name: self._update_tree_item(n, "源文件丢失 ✗"))
                        done += 1
                        self.root.after(0, lambda d=done: self.progress.configure(value=d * 100))
                        continue

                try:
                    def progress_cb(pct):
                        self.root.after(0, lambda p=done, v=pct: self.progress.configure(value=p * 100 + v))

                    def log_cb(msg):
                        self.root.after(0, lambda: self._log(msg))

                    info["status"] = "转换中"
                    self.root.after(0, lambda n=orig_name: self._update_tree_item(n, "转换中..."))
                    self.root.after(0, lambda d=dst: self._log(f"  输出路径: {os.path.dirname(d)}"))
                    self.engine.convert(src, dst, output_fmt=output_fmt,
                                        progress=progress_cb, log=log_cb,
                                        cancel_flag=self._cancel_flag)
                    info["status"] = "已完成"
                    self.root.after(0, lambda n=orig_name: self._update_tree_item(n, f"已完成 ✓"))
                    self._log(f"成功: {orig_name} → {os.path.basename(dst)}", "success")
                    done += 1
                    self.root.after(0, lambda d=done: self.progress.configure(value=d * 100))
                except Exception as e:
                    info["status"] = "失败"
                    self.root.after(0, lambda n=orig_name: self._update_tree_item(n, "失败 ✗"))
                    self._log(f"失败: {orig_name} → {e}", "error")
                    done += 1
                    self.root.after(0, lambda d=done: self.progress.configure(value=d * 100))

            if cancelled:
                self.root.after(0, lambda: self._log(f"已取消 (完成 {done}/{total} 首)", "warn"))
            else:
                self.root.after(0, lambda: self._log(f"全部完成 {done}/{total} 首", "success"))
            self.root.after(0, lambda: self.status_label.configure(text=f"完成 {done}/{total} 首"))
            self.root.after(0, lambda: self._set_converting(False))

        threading.Thread(target=_run, daemon=True).start()

    # ---- 右键转换（单个/多个） ----

    def _convert_selected_to(self, output_fmt):
        selected = self.tree.selection()
        if not selected or self._converting:
            return
        targets = []
        for item in selected:
            vals = self.tree.item(item, "values")
            for src, info in self.files.items():
                orig_name = os.path.basename(info.get("original_path", src))
                if orig_name == vals[0]:
                    targets.append((src, info, item))
                    break
        if not targets:
            return

        self._ensure_qqmusic([s for s, _, _ in targets])
        self._log(f"▶ 开始转换 {len(targets)} 首 → {AUDIO_FORMATS[output_fmt]['label']}")
        self._set_converting(True)

        def _run():
            cancelled = False
            for src, info, item in targets:
                if self._cancel_flag.is_set():
                    cancelled = True
                    break

                target_ext = AUDIO_FORMATS[output_fmt]["ext"]
                orig_name = os.path.basename(info.get("original_path", src))
                out_name = os.path.splitext(orig_name)[0] + target_ext
                dst = os.path.join(self.output_dir, out_name)
                info["dst"] = dst
                self.root.after(0, lambda i=item: self._set_item_status(i, "转换中..."))
                try:
                    self.engine.convert(src, dst, output_fmt=output_fmt,
                                        cancel_flag=self._cancel_flag)
                    info["status"] = "已完成"
                    self.root.after(0, lambda i=item: self._set_item_status(i, f"已完成 ✓"))
                    self.root.after(0, lambda: self._log(f"成功: {orig_name} → {output_fmt.upper()}", "success"))
                except Exception as e:
                    info["status"] = "失败"
                    self.root.after(0, lambda i=item: self._set_item_status(i, "失败 ✗"))
                    self.root.after(0, lambda: self._log(f"失败: {orig_name} → {e}", "error"))

            if cancelled:
                self.root.after(0, lambda: self._log("已取消", "warn"))
            self.root.after(0, lambda: self._set_converting(False))

        threading.Thread(target=_run, daemon=True).start()

    # ---- 关闭 ----

    def _on_close(self):
        if self._converting:
            self._cancel_flag.set()
        self.engine.cleanup()
        self.root.destroy()

    # ---- 启动 ----

    def run(self):
        # 清理上次残留的缓存
        cache_dir = os.path.join(tempfile.gettempdir(), "qqmusic_convert_cache")
        if os.path.isdir(cache_dir):
            shutil.rmtree(cache_dir, ignore_errors=True)

        self._log("音乐加密格式转换工具已启动")
        if self.engine.ffmpeg_path:
            self._log(f"ffmpeg已就绪 | 输出: {AUDIO_FORMATS[self.default_output_fmt]['label']} | {self.output_dir}")
        else:
            self._log(f"未找到ffmpeg，将输出原始音频格式 | {self.output_dir}")
        if not has_frida():
            self._log("提示: MGG/MFLAC 格式需 pip install frida + QQ音乐运行")
        self._log("拖入文件或点击「添加歌曲」开始")

        # 命令行参数（拖到exe上）
        has_args = False
        for arg in sys.argv[1:]:
            if os.path.isfile(arg):
                self._add_file(arg)
                has_args = True

        if has_args:
            self.root.after(1000, self._convert_all)

        self.root.mainloop()


if __name__ == "__main__":
    App().run()
