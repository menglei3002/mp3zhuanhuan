# -*- coding: utf-8 -*-
"""音乐加密解密转MP3 — 安装程序 (Windows 单文件安装包)"""
import os
import sys
import shutil
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


def _res(path):
    """PyInstaller 打包后的资源路径"""
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), path)


def _create_shortcut(target_path, shortcut_path, description="", work_dir=None):
    """使用 PowerShell 创建 Windows 快捷方式 (.lnk)"""
    ps = f"""
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut('{shortcut_path}')
$Shortcut.TargetPath = '{target_path}'
$Shortcut.WorkingDirectory = '{work_dir or os.path.dirname(target_path)}'
$Shortcut.Description = '{description}'
$Shortcut.Save()
"""
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, timeout=15)
        return os.path.exists(shortcut_path)
    except Exception:
        return False


def _create_start_menu_shortcuts(target_dir):
    """在开始菜单创建程序组"""
    try:
        programs = os.path.join(os.environ.get("APPDATA", ""),
                               r"Microsoft\Windows\Start Menu\Programs")
        group = os.path.join(programs, "音乐加密解密转MP3")
        os.makedirs(group, exist_ok=True)

        target_exe = os.path.join(target_dir, "音乐加密解密转MP3.exe")
        if not os.path.exists(target_exe):
            return

        # 主程序快捷方式
        _create_shortcut(target_exe, os.path.join(group, "音乐加密解密转MP3.lnk"),
                        "万能音频格式转换工具 — 支持 NCM/QMC/MGG/MFLAC 等加密格式",
                        target_dir)
        # 卸载快捷方式 (指向安装目录，用户手动删除)
    except Exception:
        pass


class Installer:
    # 与主程序一致的暗色主题
    C_BG      = "#16162a"
    C_CARD    = "#1f1f3a"
    C_SURFACE = "#2a2a48"
    C_BORDER  = "#333358"
    C_ACCENT  = "#7c5cfc"
    C_ACCENT_H = "#9171ff"
    C_TEXT    = "#e4e4f0"
    C_TEXT_DIM = "#8a8aaa"
    C_SUCCESS = "#44d9a0"
    C_ERROR   = "#ff5c5c"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("音乐加密解密转MP3 安装程序")
        self.root.geometry("540x520")
        self.root.minsize(460, 460)
        self.root.configure(bg=self.C_BG)
        self._setup_theme()

        # 默认安装到 LocalAppData (无需管理员权限)
        local_apps = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")
        self.default_dir = os.path.join(local_apps, "音乐加密解密转MP3")

        self.install_dir = tk.StringVar(value=self.default_dir)
        self.create_desktop = tk.BooleanVar(value=True)
        self.create_startmenu = tk.BooleanVar(value=True)
        self._installing = False

        self._build_ui()

    def _setup_theme(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=self.C_BG, foreground=self.C_TEXT,
                        fieldbackground=self.C_SURFACE, borderwidth=0,
                        font=("Microsoft YaHei UI", 9))
        style.configure("TFrame", background=self.C_BG)
        style.configure("TLabel", background=self.C_BG, foreground=self.C_TEXT)
        style.configure("TLabelFrame", background=self.C_BG, foreground=self.C_TEXT,
                        bordercolor=self.C_BORDER, relief="solid", borderwidth=1)
        style.configure("TLabelFrame.Label", background=self.C_BG,
                        foreground=self.C_TEXT_DIM,
                        font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("TButton", background=self.C_SURFACE, foreground=self.C_TEXT,
                        borderwidth=1, bordercolor=self.C_BORDER, relief="solid",
                        font=("Microsoft YaHei UI", 9), padding=(14, 6))
        style.map("TButton",
                  background=[("active", self.C_ACCENT), ("disabled", self.C_BG)],
                  foreground=[("active", "#ffffff"), ("disabled", self.C_TEXT_DIM)],
                  bordercolor=[("active", self.C_ACCENT)])
        style.configure("TEntry", fieldbackground=self.C_SURFACE,
                        foreground=self.C_TEXT, insertcolor=self.C_TEXT)
        style.configure("TCheckbutton", background=self.C_BG,
                        foreground=self.C_TEXT)
        style.map("TCheckbutton",
                  background=[("active", self.C_BG)],
                  foreground=[("active", self.C_TEXT)])
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 15, "bold"),
                        foreground=self.C_TEXT, background=self.C_BG)
        style.configure("Install.TButton", font=("Microsoft YaHei UI", 12, "bold"),
                        background=self.C_ACCENT, foreground="#ffffff",
                        borderwidth=0, padding=(24, 10))
        style.map("Install.TButton",
                  background=[("active", self.C_ACCENT_H), ("disabled", self.C_SURFACE)],
                  foreground=[("disabled", self.C_TEXT_DIM)])
        style.configure("Small.TButton", font=("Microsoft YaHei UI", 9),
                        padding=(10, 4))
        style.configure("TProgressbar", background=self.C_ACCENT,
                        troughcolor=self.C_SURFACE, borderwidth=0, thickness=8)

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=24)
        main.pack(fill="both", expand=True)

        # 标题
        ttk.Label(main, text="音乐加密解密转MP3", style="Title.TLabel").pack(pady=(0, 4))
        ttk.Label(main, text="万能音频格式转换工具 · 一键安装到您的电脑",
                  font=("Microsoft YaHei UI", 9),
                  foreground=self.C_TEXT_DIM, background=self.C_BG).pack(pady=(0, 20))

        # 安装目录
        dir_card = tk.Frame(main, bg=self.C_CARD, highlightthickness=1,
                           highlightbackground=self.C_BORDER)
        dir_card.pack(fill="x", pady=(0, 14))

        dir_inner = tk.Frame(dir_card, bg=self.C_CARD, padx=14, pady=12)
        dir_inner.pack(fill="x")
        tk.Label(dir_inner, text="安装目录", bg=self.C_CARD, fg=self.C_TEXT,
                font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w")

        dir_row = tk.Frame(dir_inner, bg=self.C_CARD)
        dir_row.pack(fill="x", pady=(6, 0))
        self.dir_entry = ttk.Entry(dir_row, textvariable=self.install_dir,
                                   font=("Consolas", 9))
        self.dir_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ttk.Button(dir_row, text="浏览", style="Small.TButton",
                   command=self._browse_dir).pack(side="right")

        # 提示
        tk.Label(dir_inner, text="推荐安装到 LocalAppData，无需管理员权限",
                bg=self.C_CARD, fg=self.C_TEXT_DIM,
                font=("Microsoft YaHei UI", 7)).pack(anchor="w", pady=(4, 0))

        # 组件信息
        info_frame = ttk.LabelFrame(main, text="安装内容", padding=12)
        info_frame.pack(fill="x", pady=(0, 14))

        files_info = [
            ("音乐加密解密转MP3.exe", "主程序 — 加解密与格式转换"),
            ("ffmpeg.exe", "音频转码引擎 — 多格式输出支持"),
        ]

        for fname, fdesc in files_info:
            path = _res(fname)
            if os.path.exists(path):
                sz = os.path.getsize(path) / (1024 * 1024)
                info = f"{sz:.0f} MB"
            else:
                info = "未找到"

            row = tk.Frame(info_frame, bg=self.C_BG)
            row.pack(fill="x", pady=(0, 6))
            tk.Label(row, text=f"{fname}", bg=self.C_BG, fg=self.C_TEXT,
                    font=("Consolas", 9)).pack(anchor="w")
            tk.Label(row, text=f"{fdesc}  ({info})", bg=self.C_BG,
                    fg=self.C_TEXT_DIM, font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=(12, 0))

        # 总大小
        total = sum(os.path.getsize(_res(f)) for f, _ in files_info if os.path.exists(_res(f)))
        tk.Label(info_frame, text=f"总计: {total / (1024*1024):.0f} MB · 无需额外依赖 · 支持 Windows 10/11",
                bg=self.C_BG, fg=self.C_TEXT_DIM,
                font=("Microsoft YaHei UI", 7)).pack(anchor="w", pady=(2, 0))

        # 选项
        opt_frame = tk.Frame(main, bg=self.C_BG)
        opt_frame.pack(fill="x", pady=(0, 14))
        ttk.Checkbutton(opt_frame, text="创建桌面快捷方式",
                        variable=self.create_desktop).pack(anchor="w", pady=(0, 3))
        ttk.Checkbutton(opt_frame, text="创建开始菜单程序组",
                        variable=self.create_startmenu).pack(anchor="w")

        # 安装按钮 (使用 tk.Button 确保文字可靠显示)
        self.install_btn = tk.Button(main, text="安装",
                                     font=("Microsoft YaHei UI", 12, "bold"),
                                     bg=self.C_ACCENT, fg="#ffffff",
                                     activebackground=self.C_ACCENT_H,
                                     activeforeground="#ffffff",
                                     borderwidth=0, padx=30, pady=10,
                                     cursor="hand2", relief="flat",
                                     command=self._install)
        self.install_btn.pack(pady=(0, 12))

        # 进度
        self.progress = ttk.Progressbar(main, mode="indeterminate")
        self.status_label = tk.Label(main, text="", bg=self.C_BG, fg=self.C_TEXT_DIM,
                                     font=("Microsoft YaHei UI", 9))

    def _browse_dir(self):
        d = filedialog.askdirectory(title="选择安装目录", initialdir=self.install_dir.get())
        if d:
            self.install_dir.set(d)

    def _install(self):
        if self._installing:
            return
        target = self.install_dir.get().strip()
        if not target:
            messagebox.showwarning("提示", "请选择安装目录")
            return

        # 检查目录是否存在且有内容
        if os.path.isdir(target) and os.listdir(target):
            if not messagebox.askyesno("确认覆盖", f"目录已存在，是否覆盖安装？\n\n{target}"):
                return

        self._installing = True
        self.install_btn.configure(state="disabled")
        self.progress.pack(fill="x", pady=(0, 10))
        self.status_label.pack()
        self.progress.start()

        try:
            self._do_install(target)
        except PermissionError:
            messagebox.showerror("权限不足",
                                f"无法写入:\n{target}\n\n"
                                "请以管理员身份运行安装程序，\n"
                                "或选择其他目录（如 C:\\Users\\<用户名>\\AppData\\Local\\Programs）")
            self._reset_ui()
        except Exception as e:
            messagebox.showerror("安装失败", f"{e}")
            self._reset_ui()

    def _reset_ui(self):
        self.progress.stop()
        self.progress.pack_forget()
        self.status_label.pack_forget()
        self.install_btn.configure(state="normal")
        self._installing = False

    def _do_install(self, target):
        os.makedirs(target, exist_ok=True)

        files_to_copy = ["音乐加密解密转MP3.exe", "ffmpeg.exe"]
        total = len(files_to_copy)

        for i, filename in enumerate(files_to_copy):
            src = _res(filename)
            dst = os.path.join(target, filename)
            self.status_label.configure(text=f"正在安装: {filename} ({i + 1}/{total})")
            self.root.update()

            if not os.path.exists(src):
                raise RuntimeError(f"缺少组件: {filename}")
            shutil.copy2(src, dst)

        # 桌面快捷方式
        if self.create_desktop.get():
            self.status_label.configure(text="正在创建桌面快捷方式...")
            self.root.update()
            desktop = os.path.join(os.environ["USERPROFILE"], "Desktop")
            # 兼容 OneDrive 桌面
            if not os.path.isdir(desktop):
                desktop = os.path.join(os.environ["USERPROFILE"], "OneDrive", "Desktop")
            if os.path.isdir(desktop):
                shortcut_path = os.path.join(desktop, "音乐加密解密转MP3.lnk")
                target_exe = os.path.join(target, "音乐加密解密转MP3.exe")
                _create_shortcut(target_exe, shortcut_path,
                                "万能音频格式转换工具 — NCM/QMC/MGG/MFLAC 等", target)

        # 开始菜单快捷方式
        if self.create_startmenu.get():
            self.status_label.configure(text="正在创建开始菜单程序组...")
            self.root.update()
            _create_start_menu_shortcuts(target)

        self.progress.stop()
        self.progress.pack_forget()
        self.status_label.configure(text="安装完成！", foreground=self.C_SUCCESS)

        target_exe = os.path.join(target, "音乐加密解密转MP3.exe")
        self.install_btn.configure(text="完成 ✓", bg=self.C_SUCCESS,
                                   activebackground=self.C_SUCCESS,
                                   command=lambda: self._finish(target, target_exe))

    def _finish(self, target, target_exe):
        """点击完成按钮后"""
        if os.path.exists(target_exe):
            if messagebox.askyesno("安装完成",
                                   f"已成功安装到:\n{target}\n\n是否立即启动？"):
                subprocess.Popen([target_exe], shell=True)
        self.root.destroy()

    def run(self):
        # 检查组件是否完整
        missing = []
        for f in ["音乐加密解密转MP3.exe", "ffmpeg.exe"]:
            if not os.path.exists(_res(f)):
                missing.append(f)
        if missing:
            messagebox.showerror("组件缺失", f"缺少以下文件:\n" + "\n".join(missing))
            return
        self.root.mainloop()


if __name__ == "__main__":
    Installer().run()
