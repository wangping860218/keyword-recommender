import subprocess
import sys

# 运行 gh auth login --web 并捕获输出
proc = subprocess.Popen(
    [r"C:\Users\Admin\AppData\Local\GitHubCLI\gh.exe", "auth", "login", "--web"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
    encoding="utf-8"
)

for line in proc.stdout:
    print(line, end="", flush=True)
    if "one-time code" in line.lower():
        # 提取验证码
        import re
        match = re.search(r'[\w-]+-\w+', line)
        if match:
            print(f"\n=== 验证码: {match.group()} ===")
    if "successfully" in line.lower():
        print("\n=== 登录成功! ===")

proc.wait()
