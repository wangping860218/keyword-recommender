# -*- coding: utf-8 -*-
"""导出宇博后台生物制药行业数据"""
import requests, re, json, sys, csv, time

sys.stdout.reconfigure(encoding='utf-8')

COOKIES = {
    'remember_admin_59ba36addc2b2f9401580f014c7f58ea4e30989d': 'eyJpdiI6IlRlbU0xcXNubmVvci91YWhTZUhXNFE9PSIsInZhbHVlIjoiRXVoY0U4TGtEejZHUjZTNk1tQnJ3MzBqMWloK0JadEJab3J2NC9uWFArZ3krN2Q0Ni84VWdzZWtqekF1MkdnRUxzaXJtVzNsL0E2bjRBVGdFYjY0Z1dSK2dlUzh2OGo3YWJBTjdEbDJHNmFpV296cnN2bENpSHRsdUhWT2NxSS9nRXRFNk0vdHh6TmFMVGE0MGpEbEM4QlhnNGhtb3FtZ2RGbTdtK2dvdWl6MUhrUTh6cHlwTzdaQUpxbTV3Tk5EZlpNSnFPelhBRE1FVWZOaGJmWXJzbGFacWxTQWV1dlUrWTlhOEhmdW03WT0iLCJtYWMiOiI3YzQ1MjNiMTc2NDI1OWVjNDkwZDE3ZTdhMDAzZWZlNTY3MDU4ODIwMWQ1NGMxMDRlMTYxMDg3Y2JiODZjMWY2IiwidGFnIjoiIn0=',
    'XSRF-TOKEN': 'eyJpdiI6InYwVkxlN0d3VzM5cDAyekdGbkswVlE9PSIsInZhbHVlIjoibi94RWswYnE0NXJkQnpnL0RYeEZOV2xlQWswUk1EUWx5SkdSQnR5YS9vWHRGa3JoK3FYT3JsVUVaRTVMUDBDUHJiYkxGck1rUkE0Ym1tUVFnazgxM1A3ZzRNd09IU2FPY3R6QitGZWlhTVRmb2NHZ3paRVprbkZrbFFaV3poRVMiLCJtYWMiOiI4ZDYyZGNmMzU5NzE2YzFjNDc5Mjc3MWMwMmMwMDhiMWY2ZTA4OTAyYzNhYmE4MjI4NTI5MDgzNjJhYmJkNTMzIiwidGFnIjoiIn0=',
    'laravel_session': 'eyJpdiI6ImpEZVBRdDJmMmZ5cDBLLzN2TVViZHc9PSIsInZhbHVlIjoiRXAzbitsMWJiVWNCdUs4QnR2bkxrRnhpVFJMdDdRZmcyUGNnRk0zcTZ2TVVOcXBGQ3d4eVh0V1hQamw0bnRFclpQcXhuUmRIaHlQNzJ1czArNTM3cGR6VmFHZVhBQ0tROExJMEJsUlR6VXFYUnNGVXE3UklVTDNxQTNza3VuQzAiLCJtYWMiOiJlZTk0M2E0NTgzNTI1YTAzMGVhNWNkMTMyOTdiOTg2MjE4OWRmNWE2ZDkzMDkyMjRiZjlhYzFiZjNlNTFmMTQwIiwidGFnIjoiIn0='
}
HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36', 'Referer': 'http://biz.yuboinfo.net/admin/orig-crawl-data'}

BASE_URL = 'http://biz.yuboinfo.net/admin/orig-crawl-data'
FIELDS = ['id', 'article_id', '指标名称', '数据类型', '地区', '数值', '单位', '开始时间', '结束时间', '年份', '行业', '关键词', '优先级', '数据来源', '原文摘要', '状态', '更新时间']

def fetch_page(params=None):
    resp = requests.get(BASE_URL, cookies=COOKIES, headers=HEADERS, params=params, timeout=15)
    resp.encoding = 'utf-8'
    return resp.text

def parse_page(html):
    all_td = re.findall(r'<td[^>]*>(.*?)</td>', html, re.DOTALL)
    cleaned = [re.sub(r'<[^>]+>', '', t).strip() for t in all_td]
    cleaned = [re.sub(r'\s+', ' ', c) for c in cleaned]

    records = []
    cols = 18
    for i in range(0, len(cleaned) - cols + 1, cols):
        row = cleaned[i:i+cols]
        if row[0].isdigit():
            r = dict(zip(FIELDS, row))
            r['指标名称'] = row[2]
            r['数值'] = row[5]
            r['原文摘要'] = row[14][:200] if len(row) > 14 else ''
            records.append(r)
    return records

# 获取第一页，每页100条
params = {'industry': '生物制药', 'per-page': '100'}
html = fetch_page(params)
records = parse_page(html)

# 检查总页数
next_links = re.findall(r'href="[^"]*_page%5D=(\d+)[^"]*"[^>]*>\s*(\d+)\s*</a>', html)
total_pages = max([int(p) for _, p in next_links] + [1])
print(f'第1页: {len(records)}条, 总页数: {total_pages}')

# 继续获取后续页面
page_num = 2
while page_num <= total_pages:
    params_page = {'industry': '生物制药', 'per-page': '100', '_page': page_num}
    try:
        html = fetch_page(params_page)
        page_records = parse_page(html)
        if not page_records:
            break
        records.extend(page_records)
        print(f'第{page_num}页: {len(page_records)}条, 累计: {len(records)}')
        page_num += 1
        time.sleep(0.3)
    except Exception as e:
        print(f'第{page_num}页失败: {e}')
        break

print(f'\n总计获取 {len(records)} 条记录')

# 过滤只保留生物制药行业
bio_records = [r for r in records if '生物制药' in r.get('行业', '')]
print(f'生物制药行业: {len(bio_records)} 条')

# 保存CSV
output_path = r'C:\Users\Admin\Desktop\生物制药数据.csv'
with open(output_path, 'w', newline='', encoding='utf-8-sig') as f:
    writer = csv.DictWriter(f, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(bio_records)

print(f'\n已导出: {output_path}')
print(f'共 {len(bio_records)} 条数据')