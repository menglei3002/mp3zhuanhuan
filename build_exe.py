# -*- coding: utf-8 -*-
"""
QQ音乐加密歌曲 → MP3 转换工具 (便携版)
将该文件拖入程序窗口，或将 .mgg/.mflac 文件拖到 exe 图标上即可转换
"""
import frida
import os
import sys
import shutil
import tempfile
import hashlib
import subprocess
import logging
import time
import atexit

# -- UTF-8 输出 --
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("QQMusic2MP3")


def _get_resource_dir():
    """获取资源目录（PyInstaller打包后用临时目录）"""
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def _find_ffmpeg():
    import shutil as _shutil
    # 先从同目录找
    exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
    for p in [
        os.path.join(exe_dir, "ffmpeg.exe"),
        os.path.join(_get_resource_dir(), "ffmpeg.exe"),
    ]:
        if os.path.exists(p):
            return p
    found = _shutil.which("ffmpeg")
    if found:
        return found
    for p in [r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"]:
        if os.path.exists(p):
            return p
    return None


def _find_qqmusic():
    paths = [
        r"D:\QQMusic\QQMusic.exe",
        r"C:\Program Files (x86)\Tencent\QQMusic\QQMusic.exe",
        r"C:\Program Files\Tencent\QQMusic\QQMusic.exe",
    ]
    # 用户目录
    for d in [os.environ.get("USERPROFILE", ""), os.environ.get("LOCALAPPDATA", "")]:
        if d:
            paths.append(os.path.join(d, r"AppData\Local\Tencent\QQMusic\QQMusic.exe"))
            paths.append(os.path.join(d, r"Tencent\QQMusic\QQMusic.exe"))
    for p in paths:
        if os.path.exists(p):
            return p
    # 注册表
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


def _ensure_qqmusic():
    """确保QQ音乐在运行，返回True"""
    try:
        frida.attach("QQMusic.exe")
        return True
    except frida.ProcessNotFoundError:
        pass

    qq = _find_qqmusic()
    if not qq:
        log.error("找不到 QQ音乐，请确认已安装")
        return False

    log.info("正在启动 QQ音乐...")
    subprocess.Popen([qq], shell=True)
    for i in range(30):
        time.sleep(1)
        try:
            frida.attach("QQMusic.exe")
            log.info("QQ音乐已启动")
            return True
        except frida.ProcessNotFoundError:
            pass
    log.error("QQ音乐启动超时")
    return False


def _ensure_frida():
    """确保Frida可用"""
    try:
        import frida
        return True
    except ImportError:
        log.error("Frida 未安装，请运行: pip install frida")
        return False


def decrypt_file(input_path, output_path, ffmpeg_path=None):
    """解密单个文件并转换为MP3"""
    ext = os.path.splitext(input_path)[1].lower()
    if ext not in [".mflac", ".mgg"]:
        log.warning(f"不支持的格式: {ext}")
        return False

    script_path = os.path.join(_get_resource_dir(), "hook_qq_music.js")
    if not os.path.exists(script_path):
        log.error(f"缺少核心脚本: hook_qq_music.js")
        return False

    try:
        session = frida.attach("QQMusic.exe")
    except frida.ProcessNotFoundError:
        log.error("QQ音乐未运行！")
        return False

    with open(script_path, "r", encoding="utf-8") as f:
        script = session.create_script(f.read())

    def on_message(msg, data):
        if msg["type"] == "error":
            log.error(f"[Frida] {msg.get('description', msg)}")
    script.on("message", on_message)
    script.load()

    temp_dir = tempfile.mkdtemp(prefix="qqm2mp3_")
    name_hash = hashlib.md5(input_path.encode()).hexdigest()
    raw_ext = ".ogg" if ext == ".mgg" else ".flac"
    temp_src = os.path.join(temp_dir, name_hash + ext)
    temp_raw = os.path.join(temp_dir, name_hash + raw_ext)

    try:
        shutil.copyfile(input_path, temp_src)
        log.info(f"解密: {os.path.basename(input_path)}")
        script.exports_sync.decrypt(temp_src, temp_raw)

        if ffmpeg_path:
            log.info("转码 MP3 (320kbps) ...")
            result = subprocess.run(
                [ffmpeg_path, "-i", temp_raw, "-b:a", "320k", "-y", output_path],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if result.returncode != 0:
                log.error(f"ffmpeg失败:\n{result.stderr[:500]}")
                return False
        else:
            raw_final = output_path.rsplit(".", 1)[0] + os.path.splitext(temp_raw)[1]
            shutil.move(temp_raw, raw_final)
            log.warning(f"未找到ffmpeg，输出: {raw_final}")
            return True

        log.info(f"完成: {output_path}")
        return True
    except Exception as e:
        log.error(f"失败: {e}")
        return False
    finally:
        session.detach()
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    ffmpeg_path = _find_ffmpeg()
    exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))

    print("\n" + "=" * 50)
    print("  QQ音乐加密歌曲 → MP3 转换工具")
    print("=" * 50)
    print()
    if ffmpeg_path:
        print(f"ffmpeg: 已就绪")
    else:
        print("ffmpeg: 未找到，将输出 ogg/flac 格式")
        print("  如需直接出MP3，请安装ffmpeg并加入PATH")
    print()

    if not _ensure_qqmusic():
        input("按回车键退出...")
        sys.exit(1)

    files_to_process = []

    # 从命令行参数收集
    for arg in sys.argv[1:]:
        if os.path.isfile(arg):
            ext = os.path.splitext(arg)[1].lower()
            if ext in (".mgg", ".mflac"):
                files_to_process.append(arg)

    # 无参数：自动扫描当前目录
    if not files_to_process:
        scanned = []
        for f in os.listdir(exe_dir):
            if os.path.splitext(f)[1].lower() in (".mgg", ".mflac"):
                scanned.append(os.path.join(exe_dir, f))
        if scanned:
            print(f"当前目录找到 {len(scanned)} 个加密文件:")
            for i, f in enumerate(scanned, 1):
                dst = os.path.splitext(f)[0] + ".mp3"
                exists = "(已转换)" if os.path.exists(dst) else ""
                print(f"  {i}. {os.path.basename(f)} {exists}")
            print()
            choice = input("输入 y 全部转换，或拖入文件路径，q 退出: ").strip().lower()
            if choice == "y":
                files_to_process = scanned
            elif choice == "q":
                return
            else:
                print("\n也可以把 .mgg/.mflac 文件直接拖到此程序图标上\n")
        else:
            print("当前目录没有 .mgg/.mflac 文件")
            print("把歌曲文件拖到此程序图标上即可转换\n")

        # 交互模式
        if not files_to_process:
            print("输入文件路径（或拖入），输入 q 退出:")
            while True:
                user_input = input("路径: ").strip().strip('"').strip("'")
                if user_input.lower() == "q":
                    break
                if os.path.isfile(user_input):
                    ext = os.path.splitext(user_input)[1].lower()
                    if ext in (".mgg", ".mflac"):
                        files_to_process.append(user_input)
                        break
                    else:
                        print(f"  不支持的格式: {ext}")
                elif user_input:
                    print("  文件不存在")

    if not files_to_process:
        return

    # 批量处理
    print()
    success = 0
    for src in files_to_process:
        dst = os.path.splitext(src)[0] + ".mp3"
        if os.path.exists(dst):
            print(f"  跳过: {os.path.basename(dst)} (已存在)")
            success += 1
            continue
        if decrypt_file(src, dst, ffmpeg_path):
            success += 1

    print(f"\n完成: {success}/{len(files_to_process)} 首")
    input("\n按回车键退出...")


if __name__ == "__main__":
    main()
