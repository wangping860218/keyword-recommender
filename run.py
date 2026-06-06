"""启动脚本 - 保持服务稳定"""
import sys, os
sys.stdout.reconfigure(encoding="utf-8")

# 切换到项目目录
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from app import app

if __name__ == "__main__":
    print("=" * 50)
    print("  行业研究热点关键词工具（数据统计版）")
    print("=" * 50)
    print("  启动地址: http://localhost:5000")
    print("=" * 50)
    app.run(debug=False, host="0.0.0.0", port=5000, use_reloader=False)
