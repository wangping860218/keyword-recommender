"""
llm_extractor.py - 基于 LLM 的智能统计数据提取引擎
调用 DeepSeek API 从文章正文中提取结构化数值数据
"""

import json
import re
import os
import time
import threading
from datetime import datetime
from collections import defaultdict
from openai import OpenAI

# ── 配置 ──

API_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "api_config.json")

DEFAULT_EXTRACTION_PROMPT = """你是一个专业行业数据研究分析师。请从以下文章正文中，穷尽式提取所有可量化数据指标。

【提取要求】
1. 提取所有出现的数值数据：市场规模、增长率、营收、利润、产量、销量、价格、占比、数量等
2. 每条数据必须包含明确的主体归属（公司名/行业名/区域名）
3. 必须包含时间信息（年份/季度/月份）
4. 对每一条数据提供完整的上下文描述

【输出格式】
请严格按照以下JSON数组格式输出，不要包含任何其他内容：
[
  {
    "metric_name": "数据指标名称（如：营业收入、市场规模、同比增长率等）",
    "subject": "主体名称（如：贵州茅台、中国白酒行业、广东省等）",
    "region": "区域（如：中国/华东/全球/未标注）",
    "value": 数值（纯数字）,
    "unit": "单位（如：亿元、%、万吨、万千升等）",
    "time": "时间（如：2023年、2024年Q1等）",
    "metric_type": "类型（percentage/quantity/monetary/market_metric）",
    "raw_text": "原文中的完整表述",
    "context": "上下文描述，格式：【主体】的【指标】为【数值】【单位】",
    "confidence": "可信度（A官方统计/B权威报告/C媒体估算）"
  }
]

如果文章中没有可提取的数值数据，请输出空数组 []。
"""


def _load_api_config() -> dict:
    """加载 API 配置。"""
    if os.path.exists(API_CONFIG_PATH):
        try:
            with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_api_config(config: dict) -> None:
    """保存 API 配置。"""
    with open(API_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def get_api_key() -> str | None:
    """获取已保存的 API key。"""
    return _load_api_config().get("deepseek_api_key")


def save_api_key(key: str) -> None:
    """保存 API key。"""
    cfg = _load_api_config()
    cfg["deepseek_api_key"] = key
    _save_api_config(cfg)


def has_api_key() -> bool:
    """检查是否已配置 API key。"""
    key = get_api_key()
    return bool(key) and len(key) > 10


# ── LLM 提取器 ──


class LLMExtractor:
    """基于 LLM 的数据提取器。"""

    def __init__(self, api_key: str | None = None, model: str = "deepseek-chat"):
        self.api_key = api_key or get_api_key()
        if not self.api_key:
            raise ValueError("未配置 API key")
        self.client = OpenAI(
            api_key=self.api_key,
            base_url="https://api.deepseek.com"
        )
        self.model = model

    def extract_article(self, body: str, title: str = "", url: str = "", source: str = "") -> list[dict]:
        """提取单篇文章中的数据。

        Returns:
            list[dict]: 提取到的数据点列表
        """
        if not body or not body.strip():
            return []

        # 截断过长的正文（DeepSeek 模型 64K 上下文）
        max_chars = 15000
        truncated = body[:max_chars] if len(body) > max_chars else body

        prompt = f"""文章标题：{title}
文章来源：{source}
文章URL：{url}

--- 正文开始 ---
{truncated}
--- 正文结束 ---

{DEFAULT_EXTRACTION_PROMPT}"""

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": "你是一个专业行业数据研究分析师，从文章中提取结构化数据。只输出JSON数组，不要包含其他内容。"},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,
                max_tokens=4096,
                response_format={"type": "json_object"}  # DeepSeek 支持 JSON 模式
            )
            # 解析返回的 JSON
            content = response.choices[0].message.content.strip()
            return self._parse_response(content, title, url, source)
        except Exception as e:
            print(f"LLM extraction error for '{title[:30]}': {e}")
            return []

    def _parse_response(self, content: str, title: str, url: str, source: str) -> list[dict]:
        """解析 LLM 返回的 JSON 响应。"""
        # 尝试直接解析 JSON
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            # 尝试从 markdown 代码块中提取
            m = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', content)
            if m:
                try:
                    data = json.loads(m.group(1))
                except json.JSONDecodeError:
                    return []
            else:
                return []

        if not isinstance(data, list):
            # 可能是 {"data": [...]} 格式
            if isinstance(data, dict):
                for v in data.values():
                    if isinstance(v, list):
                        data = v
                        break
                else:
                    return []
            else:
                return []

        results = []
        for item in data:
            try:
                value = float(item.get("value", 0))
            except (ValueError, TypeError):
                continue

            metric_type = item.get("metric_type", "quantity")
            # 映射 metric_type 到系统支持的分类
            if metric_type not in ("percentage", "quantity", "monetary", "market_metric"):
                if any(kw in metric_type for kw in ["百分比", "率", "增长"]):
                    metric_type = "percentage"
                elif any(kw in metric_type for kw in ["金额", "货币", "收入", "利润", "营收"]):
                    metric_type = "monetary"
                elif any(kw in metric_type for kw in ["市场", "规模", "产量", "销量"]):
                    metric_type = "market_metric"
                else:
                    metric_type = "quantity"

            results.append({
                "article_title": title,
                "article_url": url,
                "article_source": source,
                "metric_name": item.get("metric_name", ""),
                "subject": item.get("subject", ""),
                "region": item.get("region", "未标注"),
                "value": value,
                "raw_text": item.get("raw_text", ""),
                "unit": item.get("unit", ""),
                "time": item.get("time", ""),
                "metric_type": metric_type,
                "context": item.get("context", ""),
                "confidence": item.get("confidence", "D"),
            })

        return results

    def extract_all(self, articles: list[dict], batch_size: int = 5, delay: float = 0,
                    progress_callback=None, max_workers: int = 5) -> dict:
        """并行批量提取所有文章。

        Args:
            articles: 文章列表，每篇包含 title, url, source, body
            batch_size: 保留兼容
            delay: 保留兼容
            progress_callback: 进度回调(current, total, title, status)
            max_workers: 最大并行线程数（默认5）

        Returns:
            dict: 按 metric_type 分组的结果
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed

        by_type = defaultdict(list)
        seen_urls = set()
        processed_urls = set()
        result_lock = threading.Lock()
        counter = {"done": 0}

        # 去重
        valid = []
        for a in articles:
            url = a.get("url", "")
            if url and url not in seen_urls and a.get("body"):
                seen_urls.add(url)
                valid.append(a)
        seen_urls.clear()
        total = len(valid)

        def process_one(article):
            try:
                pts = self.extract_article(
                    body=article.get("body", ""),
                    title=article.get("title", ""),
                    url=article.get("url", ""),
                    source=article.get("source", ""),
                )
                return (article.get("url", ""), article.get("title", ""), pts)
            except Exception:
                return (article.get("url", ""), article.get("title", ""), [])

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(process_one, a): a for a in valid}

            for future in as_completed(futures):
                url, title, points = future.result()
                with result_lock:
                    for p in points:
                        by_type[p["metric_type"]].append(p)
                    if url:
                        processed_urls.add(url)
                    counter["done"] += 1
                    if progress_callback:
                        progress_callback(counter["done"], total, title,
                                          f"{len(points)}条" if points else "无数据")

        # 各类内按数值倒排
        for t in by_type:
            by_type[t].sort(key=lambda x: x["value"], reverse=True)

        all_points = sum(len(v) for v in by_type.values())
        return {
            "total": all_points,
            "article_count": len(processed_urls),
            "source_count": len(set(a.get("source", "") for a in articles if a.get("source"))),
            "by_type": dict(by_type),
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
