"""测试 WebSocket 连接到 360 浏览器"""
import asyncio, json, websockets, base64

async def main():
    ws_url = "ws://127.0.0.1:9222/devtools/page/E6B4E40DAD6A296C8667FF8EA54B8F12"
    print("连接中...")
    try:
        async with websockets.connect(ws_url) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Page.enable", "params": {}}))
            resp = json.loads(await ws.recv())
            print(f"Page.enable OK")

            await ws.send(json.dumps({"id": 2, "method": "Runtime.evaluate", "params": {"expression": "window.location.href", "returnByValue": True}}))
            resp = json.loads(await ws.recv())
            url = resp.get("result", {}).get("result", {}).get("value", "")
            print(f"URL: {url}")

            await ws.send(json.dumps({"id": 3, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
            resp = json.loads(await ws.recv())
            data = resp.get("result", {}).get("data", "")
            if data:
                with open(r"C:\Users\Admin\Desktop\github_test.png", "wb") as f:
                    f.write(base64.b64decode(data))
                print("截图已保存")

            print("✅ WebSocket 连接和通信正常!")
    except Exception as e:
        print(f"❌ 失败: {e}")

asyncio.run(main())
