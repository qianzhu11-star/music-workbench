"""Launch with visible diagnostics even when started through pythonw."""
import ctypes
import os
import sys
import traceback


if __name__ == '__main__':
    directory = os.path.dirname(os.path.abspath(__file__))
    os.chdir(directory)
    try:
        from musicdlgui import main
        main()
    except Exception:
        detail = traceback.format_exc()
        log_path = os.path.join(directory, 'startup-error.log')
        try:
            with open(log_path, 'w', encoding='utf-8') as output:
                output.write(detail)
        except OSError:
            pass
        ctypes.windll.user32.MessageBoxW(None,
            '音乐工作台未能启动。\n请检查 Python 环境和依赖。\n\n错误记录：' + log_path + '\n\n' + detail[-900:],
            '启动失败', 0x10)
        sys.exit(1)
