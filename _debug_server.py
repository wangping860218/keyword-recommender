"""调试用：直接启动服务器并在控制台看错误"""
import sys, os
sys.stdout.reconfigure(encoding="utf-8")
os.chdir(os.path.dirname(__file__))

# 设置日志
import logging
logging.basicConfig(level=logging.DEBUG,
                    filename=os.path.join(os.path.dirname(__file__), "_server_debug.log"),
                    format="%(asctime)s [%(levelname)s] %(message)s",
                    encoding="utf-8")

# 捕获未处理异常
def handle_exception(exc_type, exc_value, exc_traceback):
    import traceback
    msg = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    logging.error(f"未捕获异常:\n{msg}")
    print(f"FATAL: {exc_type.__name__}: {exc_value}", file=sys.stderr)
    # 不退出，让线程自己处理

sys.excepthook = handle_exception
threading_ex = None
try:
    import threading
    threading_ex = threading.excepthook
except:
    pass

if hasattr(threading, 'excepthook'):
    def thread_exception_handler(args):
        logging.error(f"线程异常: {args.exc_type.__name__}: {args.exc_value}")
        print(f"线程异常: {args.exc_type.__name__}: {args.exc_value}", file=sys.stderr)
    threading.excepthook = thread_exception_handler

from app import app
print(f"服务器启动，PID: {os.getpid()}")
print("日志写入 _server_debug.log")
app.run(debug=False, host="0.0.0.0", port=5000, use_reloader=False)
