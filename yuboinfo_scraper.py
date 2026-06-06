import requests, re

COOKIES = {
    'Hm_lvt_ccfe3d81160dbda5ee6cf4f0fb74b2cd': '1779429026,1779842328',
    'HMACCOUNT': '0A3D00DBB4CE944C',
    'user_search_key': 'eyJpdiI6IitKQ1dUZUR5OCtDSGVKa0ZLcWYrQlE9PSIsInZhbHVlIjoiSWpLeWpwd2h6UVc3TVhmck1Ud0hNSlhER1NUSExpYlYxbkZDK1R1NXE4eFp2c0p6MFFpc2hVbkZlY3F3QXBUTTZRQVRMWU1UWnBxOEpkVzA2Q2dDbW5hS3hWVlJpa3RGMUtFdU9Ca0QzUFk9IiwibWFjIjoiZDlhN2E4YTM3ZWJjY2E1YWMwYjVmYjE0M2NhZjdhMjIyNzQxZmMzMDM1NTRkYzhhODVhZmNjMzI1ZjM1NWU2MCIsInRhZyI6IiJ9',
    'bgwtoken': 'eyJpdiI6IjdweGhnQmJDaUFuRTNvSWx1V2REUnc9PSIsInZhbHVlIjoiK3dmWktXaUp0dVFoTFVQQmw3NG5zajhjN2FVUG9OU0pFbmdHWDhuK0RsQnduSkJSV3N4NEhrZmtValdXVGZPdm1uNG56bkFTQ0l1SFBvaDlPbVFyekplTjNZZVFKeVVwRmJ2UkgxdTY3VzRBS3lRQzR0eDlhdytpQk5Qb0ZBZnNNSFNtbGRNakJTTHgvbXRaSExqOWl1M0lkdmpPT3hCVGF1UGlxTmZlTzFIUitTT3loNkJLeUFicTZ4a3greTZmQ283elQxUWUxQmhPNzhXOE9pQzdBNGF4STRtcUQvSTVBOWVtWSs4cEMzbERLWVZJYys0VEtUcGp2SEFxSGJsRlB1QnpDbDZ2YkkzaTRrNWVoc0lDM0U4VS9BYlpjTUc0UFg0cldWTWpxWWNQUVRCRGZIVUpuQlQ0Q01CeFl0TnF1TzFZcE9LN295YXBSOXFCbjdoQVhwQmZFUXMyM0E0Y2VsbkQ5U1lOZEdjaW1EWVhxWitxUTIwYW9ma0FFby9LciIsIm1hYyI6ImUzNTc4Mzc4YmU4OGU1OWYzZDk5YmMyYTE4YmNhOTA3YzkxYWFjMTdmNWYxYTU0YzhhNmE3NzQ3YWNlY2ZjM2EiLCJ0YWciOiIifQ==',
    'Hm_lpvt_ccfe3d81160dbda5ee6cf4f0fb74b2cd': '1780448843',
    'XSRF-TOKEN': 'eyJpdiI6IjdFS0JsK1lSRUlxczZya0FCa256Wnc9PSIsInZhbHVlIjoiRG5HUE4wT2Qzand0bUFaNXV3WVU4ek12NHhtOWpVM0FmZU5QYkNJY1Q4OVB3N0x0UUtKMW1ZTUJCNXBUVVZPMjFnaStMTW1NZTdZa1RVU3Z6clVXTXRady9ySXdQemVkL1RKOUVjOHFpanNySXk5a2I2aWhwc05Nb25aOU5RY1AiLCJtYWMiOiIyZjQ2NDMzYzZhNTdmMmRmYWYxYWRkNzJmODRiMjI2YjczNjEzZmI3MTdmZjJjMDNmYzk3OGYyZjFlNmE4MTNlIiwidGFnIjoiIn0=',
    'zhiku_session': 'eyJpdiI6IldCSWwyZVVlSmpXRjVZVHEzWFplclE9PSIsInZhbHVlIjoiNU1EY3J4a01VT2diSnlReHhvVHAvRkl4MjcxTkRVczl1ZWJTRUt1S0tOc2Mvb29wVXo3QlRmTWYvSmpjUi9tMEg3SCs4eU5LOWZmaDJPNUpTT1lhKzd6UzhWU2hVZElYWmpqYmlmaTg5ZXdSeCtsU1Z2eUdMQ1c4VENLalBLOXEiLCJtYWMiOiIxYjgwYjY1Y2YxNTUzZmVmMDJiZjM0YzI0N2NmNmI0OGZlZWZiYThhNDRkNzFiOWVlYTNmOTA0ODVhZjU2ZThhIiwidGFnIjoiIn0='
}
HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36', 'Referer': 'https://d.yuboinfo.com/price'}

s = requests.Session()
s.cookies.update(COOKIES)
s.headers.update(HEADERS)

print('=== 价格页面分析 ===')
html = s.get('https://d.yuboinfo.com/price', timeout=15).text

# 找价格分类
ids = re.findall(r'/price/(\d+)', html)
print('价格分类ID:', sorted(set(ids))[:30])

# 找JS文件
js_files = re.findall(r'src=["\']([^"\']+\.js[^"\']*)["\']', html)
print('JS文件:', js_files)

# 分析主要JS
for js in js_files:
    content = s.get('https://d.yuboinfo.com' + js, timeout=10).text
    if len(content) > 100 and ('api' in content.lower() or 'ajax' in content.lower() or 'url' in content.lower()):
        print(f'\n--- {js} (len={len(content)}) ---')
        # 找可能的API
        matches = re.findall(r'["\'](https?[^"\']*(?:api|data|list|price|hangye)[^"\']*)["\']', content)
        for m in matches[:30]:
            print(' ', m)
        # 找url配置
        url_configs = re.findall(r'(?:url|api|baseUrl|baseURL)\s*[:=]\s*["\']([^"\']+)["\']', content)
        for u in url_configs[:20]:
            print(' url:', u)

print('\n=== 测试价格分类241数据 ===')
# 访问数据详情页
r = s.get('https://d.yuboinfo.com/hydata/hangye241-chanpin0-diqu0-leixing0-shijian0.html', timeout=15)
print('数据页状态:', r.status_code, '长度:', len(r.text))
# 找表格内容
tables = re.findall(r'<td[^>]*>([^<]+)</td>', r.text)
print('表格数据示例:', tables[:30])
# 找JSON
json_blocks = re.findall(r'\{\s*"[^}]+\}', r.text)
print('JSON块数:', len(json_blocks))