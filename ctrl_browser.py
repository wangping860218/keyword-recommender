"""通过 CDP 控制 360 浏览器登录 GitHub 并添加 SSH key"""
import asyncio, json, websockets, http.client, base64

call_id = 0

async def cmd(ws, method, params=None):
    global call_id
    if params is None: params = {}
    call_id += 1
    await ws.send(json.dumps({"id": call_id, "method": method, "params": params}))
    while True:
        data = json.loads(await ws.recv())
        if data.get("id") == call_id:
            return data.get("result", {})

async def js(ws, code):
    r = await cmd(ws, "Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": True})
    return r.get("result", {}).get("value")

async def main():
    # 获取最新 GitHub 页面 WS URL
    conn = http.client.HTTPConnection("127.0.0.1", 9222, timeout=5)
    conn.request("GET", "/json")
    pages = json.loads(conn.getresponse().read())
    conn.close()
    target = None
    for p in pages:
        if "github.com" in p.get("url", ""):
            target = p
            break
    if not target:
        print("没有 GitHub 页面")
        return

    ws_url = target["webSocketDebuggerUrl"]
    print(f"页面: {target['url'][:80]}")

    async with websockets.connect(ws_url) as ws:
        await cmd(ws, "Page.enable")
        print("连接成功")

        # 1. 导航到 SSH keys 页面
        await cmd(ws, "Page.navigate", {"url": "https://github.com/settings/ssh/new"})
        await asyncio.sleep(3)

        url = await js(ws, "window.location.href")
        print(f"URL: {url}")

        # 2. 如果在登录页则登录
        if "login" in url:
            print("填写登录表单...")
            await js(ws, "document.querySelector('#login_field').value = 'wangping860218'")
            await js(ws, "document.querySelector('#password').value = 'xiaoshou860218'")
            await asyncio.sleep(0.5)
            await js(ws, "document.querySelector('input[name=\"commit\"]').click()")
            print("登录中...")
            await asyncio.sleep(5)

            # 尝试直接导航到目标页
            await cmd(ws, "Page.navigate", {"url": "https://github.com/settings/ssh/new"})
            await asyncio.sleep(5)

        # 3. 检查状态
        url = await js(ws, "window.location.href") or ""
        title = await js(ws, "document.title") or ""
        print(f"标题: {title[:60]}")
        print(f"URL: {url[:80]}")

        # 截图
        shot = await cmd(ws, "Page.captureScreenshot", {"format": "png"})
        with open(r"C:\Users\Admin\Desktop\github_state.png", "wb") as f:
            f.write(base64.b64decode(shot.get("data", "")))

        # 4. 检查是否需要点 "New SSH key" 按钮
        has_form = await js(ws, "!!document.querySelector('#key_title')")
        has_new_btn = await js(ws, "Array.from(document.querySelectorAll('a')).some(a => a.textContent.includes('New SSH'))")

        if has_form:
            print("填写 SSH key...")
            await js(ws, "document.querySelector('#key_title').value = 'Windows Desktop'")
            await js(ws, "document.querySelector('#public_key').value = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILWwFZD/ZOxFN6DTfxSk1LOsRH2XsrEbpUNbSE+JSpdQ pinggood666@163.com'")
            await asyncio.sleep(1)
            await js(ws, "document.querySelector('button[type=\"submit\"]').click()")
            await asyncio.sleep(3)
            result = (await js(ws, "document.body.innerText.substring(0,500)")) or ""
            if "successfully" in result.lower():
                print("✅ SSH 密钥添加成功!")
            else:
                print(f"结果: {result[:200]}")
        elif has_new_btn:
            print("点击 New SSH key...")
            await js(ws, "Array.from(document.querySelectorAll('a')).find(a => a.textContent.includes('New SSH')).click()")
            await asyncio.sleep(3)
            # 再检查表单
            has_form2 = await js(ws, "!!document.querySelector('#key_title')")
            if has_form2:
                print("填写 SSH key...")
                await js(ws, "document.querySelector('#key_title').value = 'Windows Desktop'")
                await js(ws, "document.querySelector('#public_key').value = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILWwFZD/ZOxFN6DTfxSk1LOsRH2XsrEbpUNbSE+JSpdQ pinggood666@163.com'")
                await asyncio.sleep(1)
                await js(ws, "document.querySelector('button[type=\"submit\"]').click()")
                await asyncio.sleep(3)
                result = (await js(ws, "document.body.innerText.substring(0,500)")) or ""
                if "successfully" in result.lower():
                    print("✅ SSH 密钥添加成功!")
                else:
                    print(f"结果: {result[:200]}")
            else:
                print("表单未加载")
        else:
            print(f"未登录或不在 SSH 页面")
            body = (await js(ws, "document.body.innerText.substring(0,200)")) or ""
            print(f"内容: {body[:100]}")

        # 最终截图
        shot = await cmd(ws, "Page.captureScreenshot", {"format": "png"})
        with open(r"C:\Users\Admin\Desktop\github_done.png", "wb") as f:
            f.write(base64.b64decode(shot.get("data", "")))

    print("\n完成!")

asyncio.run(main())
