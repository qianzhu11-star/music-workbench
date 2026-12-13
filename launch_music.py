"""Launch with visible diagnostics even when started through pythonw."""
import ctypes
import os
import sys
import traceback


if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    directory = os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(__file__))
    os.chdir(directory)
    try:
        if '--instance-check' in sys.argv:
            from instance_checks import child_probe
            index = sys.argv.index('--instance-check')
            sys.exit(child_probe(sys.argv[index+1], sys.argv[index+2], '--crash' in sys.argv))
        if '--self-test' in sys.argv:
            from application_checks import run_checks
            index = sys.argv.index('--self-test')
            report = sys.argv[index + 1] if len(sys.argv) > index + 1 else os.path.join(directory, 'self-test.json')
            sys.exit(run_checks(report))
        from single_instance import SingleInstance
        with SingleInstance() as instance:
            if instance.is_primary:
                from musicdlgui import main
                main(instance)
            else:
                instance.notify_existing()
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
