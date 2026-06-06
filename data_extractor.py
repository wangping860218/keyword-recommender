"""
data_extractor.py - 统计数据抽取引擎
从文章正文中提取数值型统计数据（百分比、增长率、金额、数量等）
"""

import re
import json
import os
from dataclasses import dataclass, asdict
from datetime import datetime
from collections import defaultdict

# ── 数据结构 ──

@dataclass
class StatsDataPoint:
    article_title: str = ""
    article_url: str = ""
    article_source: str = ""
    rule_id: str = ""
    rule_name: str = ""
    metric_type: str = ""
    value: float = 0.0
    raw_text: str = ""
    unit: str = ""
    context: str = ""
    date: str = ""


# ── 默认规则 ──

DEFAULT_RULES = [
    # ── 增长/变化百分比 ──
    {
        "id": "pct_growth",
        "name": "同比增长/增长率",
        "enabled": True,
        "pattern": r"(?:同比|环比|较上年同期|较上期|较去年同期)(?:\s*)?(?:增长|提升|上升|下降|回落|下滑|减少|扩大|收窄|提高|降低)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)%",
        "metric_type": "percentage",
        "unit": "%",
        "min_value": -200.0,
        "max_value": 5000.0,
        "context_chars": 35,
    },
    {
        "id": "pct_growth2",
        "name": "增长率后缀",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)%(?:的)?(?:同比|环比|增速|增长率|增幅|降幅)",
        "metric_type": "percentage",
        "unit": "%",
        "min_value": -200.0,
        "max_value": 5000.0,
        "context_chars": 30,
    },
    {
        "id": "pct_plain",
        "name": "百分比指标(占比率等)",
        "enabled": True,
        "pattern": r"(?:渗透率|占有率|占比|覆盖率|合格率|毛利率|净利率|市占率|份额|集中度|利用率|产能利用率|开工率|负荷率|国产化率|自给率|进口依存度|出口依存度|普及率|渗透率|失业率|通胀率|CPI|PPI)(?:约|超|达|近|为|在)?(\d+(?:\.\d+)?)%",
        "metric_type": "percentage",
        "unit": "%",
        "min_value": 0.0,
        "max_value": 100.0,
        "context_chars": 35,
    },
    {
        "id": "pct_change",
        "name": "独立增长百分比(通用)",
        "enabled": True,
        "pattern": r"(?:增长|提升|上升|下降|减少|提高|下滑|回落|扩大|收窄)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)%",
        "metric_type": "percentage",
        "unit": "%",
        "min_value": -200.0,
        "max_value": 5000.0,
        "context_chars": 25,
    },
    {
        "id": "ratio_pp",
        "name": "百分点变化",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)个(?:百分|千分)点",
        "metric_type": "percentage",
        "unit": "pp",
        "min_value": -100.0,
        "max_value": 100.0,
        "context_chars": 30,
    },
    # ── 市场规模/收入/产值（货币类） ──
    {
        "id": "monetary_large",
        "name": "大额货币(万亿/亿/万)",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)(?:万亿元|亿元|万元)(?:人民币|美元|欧元|港元)?(?:\s*)?(?:的)?(?:市场规模|营收|收入|销售额|利润|产值|GDP|总投资|融资额|交易额|成交额|进出口额|贸易额)?",
        "metric_type": "monetary",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 30,
    },
    {
        "id": "monetary_revenue",
        "name": "营收/利润/收入指标",
        "enabled": True,
        "pattern": r"(?:营收|营业收入|销售收入|营业总收入|净利润|归母净利润|利润总额|利润|收入|销售额|成交额|交易额|融资额|投资额|产值|总产值|增加值|GDP)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)(?:万亿元|亿元|万元|美元|欧元|港元)?",
        "metric_type": "monetary",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 35,
    },
    {
        "id": "monetary_cost",
        "name": "成本/费用/支出",
        "enabled": True,
        "pattern": r"(?:成本|费用|支出|投入|研发投入|研发费用|营销费用|管理费用|财务费用)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)(?:万亿元|亿元|万元|美元|欧元|港元)?",
        "metric_type": "monetary",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 30,
    },
    # ── 市场指标（生产/销售/贸易） ──
    {
        "id": "market_metric_big",
        "name": "市场指标值(带单位)",
        "enabled": True,
        "pattern": r"(?:市场规模|出货量|装机量|产量|销量|产能|产值|保有量|进口量|出口量|装机容量|消费量|需求量|供给量|库存量|仓储量|运输量|周转量|吞吐量|载运量|采购量|订货量|成交量|交割量)(?:约|超|达|近|为|突破)?(\d+(?:\.\d+)?)(?:万|亿)?(?:吨|万吨|亿吨|千克|公斤|斤|辆|万台|套|台|GW|MW|kW|kWh|MWh|Wh|万千升|千升|升|毫升|平方米|平米|亩|公顷|平方公里|只|件|箱|桶|包|袋)?",
        "metric_type": "market_metric",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 35,
    },
    {
        "id": "market_metric_plain",
        "name": "市场指标(纯数值)",
        "enabled": True,
        "pattern": r"(?:市场规模|出货量|装机量|产量|销量|产能|产值|保有量|进口量|出口量|消费量|需求量|供给量|库存量)(?:约|超|达|近|为|突破)?(\d+(?:\.\d+)?)",
        "metric_type": "market_metric",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 35,
    },
    # ── 万/亿单位数量（通用型） ──
    {
        "id": "quantity_wan",
        "name": "万/亿单位数量",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)(?:万|亿)(?:元|辆|台|套|吨|万吨|GW|MW|kWh|MWh|Wh|只|件|箱|户|人|次|美元|欧元|港元|公里|平方米|平米|亩|公顷|公斤|千克|千瓦时|度|桶|包|袋|艘|架|列|头|匹|条|根|块|片|张|本|册|份|个|家|户|人|名|位|处|所|间|栋|层|级|类|种|款|式|色|型|号)",
        "metric_type": "quantity",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 30,
    },
    # ── 增速/增长率（其他表述） ──
    {
        "id": "growth_rate_suffix",
        "name": "增速/增幅后缀",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)%\s*(?:以上|以下|左右|上下|附近)?\s*(?:的)?(?:增速|增幅|降速|降幅|增长率|增长速度|增长幅度|同比|环比)",
        "metric_type": "percentage",
        "unit": "%",
        "min_value": -200.0,
        "max_value": 5000.0,
        "context_chars": 25,
    },
    # ── CAGR/复合增长率 ──
    {
        "id": "cagr",
        "name": "复合增长率/CAGR",
        "enabled": True,
        "pattern": r"(?:CAGR|复合增长率|年均增长率|年复合增长率|年化增长率)(?:约|超|达|为)?(\d+(?:\.\d+)?)%",
        "metric_type": "percentage",
        "unit": "%",
        "min_value": -100.0,
        "max_value": 5000.0,
        "context_chars": 30,
    },
    # ── 价格/单价 ──
    {
        "id": "price_unit",
        "name": "价格/单价",
        "enabled": True,
        "pattern": r"(?:价格|单价|均价|售价|出厂价|批发价|零售价|市场价|成本价|采购价|投标价|中标价|拍卖价)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)(?:元|美元|欧元|港元|日元|英镑)?(?:/?)(?:吨|公斤|千克|斤|升|毫升|平方米|平米|亩|只|件|个|箱|桶|包|袋|千瓦时|度|辆|台|套)?",
        "metric_type": "monetary",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 30,
    },
    # ── 人均指标 ──
    {
        "id": "per_capita",
        "name": "人均指标",
        "enabled": True,
        "pattern": r"(?:人均|平均每|每万人|每千人|每户|每家庭|每 capita)(?:可支配收入|收入|消费支出|支出|GDP|产值|产量|消费量|拥有量|占有量)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)(?:元|美元|欧元|港元|万元|亿元|公斤|千克|斤|升|千瓦时|度)?",
        "metric_type": "quantity",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 30,
    },
    # ── 排名/位次 ──
    {
        "id": "ranking",
        "name": "排名/位次",
        "enabled": True,
        "pattern": r"(?:排名第|位列第|位居第|第(\d+)(?:位|名|席)|(?:跻身|入围|入选)(?:前|TOP|top)(\d+)|位居(?:\s*)(?:前|TOP|top)(\d+))",
        "metric_type": "quantity",
        "unit": "位",
        "min_value": 1.0,
        "max_value": 10000.0,
        "context_chars": 30,
    },
    # ── 企业/机构数量 ──
    {
        "id": "count_entity",
        "name": "企业/机构数量",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)(?:万|亿)?(?:家|个|户|所|处)(?:企业|公司|机构|工厂|门店|店铺|网点|品牌|供应商|客户|用户|会员|订阅)?",
        "metric_type": "quantity",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 25,
    },
    # ── 时间跨度/期限 ──
    {
        "id": "time_span",
        "name": "时间跨度/期限",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)(?:年|个月|周|天|日|小时|分钟)(?:的)?(?:周期|期限|时间|历史|之久|以上|以内|左右)?",
        "metric_type": "quantity",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 100000.0,
        "context_chars": 25,
    },
    # ── 产能/产量单位（独立） ──
    {
        "id": "capacity_independent",
        "name": "产能/产量(独立数值+单位)",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)(?:万吨|亿吨|万千升|万千瓦|万千瓦时|亿千瓦时|万kW|万KW|万kWh|万MWh|亿kWh|GW|MW)(?:\s*)(?:以上|以下|左右|附近)?",
        "metric_type": "quantity",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 30,
    },
    # ── 面积/土地指标 ──
    {
        "id": "area_metric",
        "name": "面积/土地指标",
        "enabled": True,
        "pattern": r"(\d+(?:\.\d+)?)(?:万|亿)?(?:亩|公顷|平方公里|平方千米|平方米|平米)(?:的)?(?:土地|面积|用地|耕地|林地|草地|水域|海域|园区|厂房)?",
        "metric_type": "quantity",
        "unit": "auto",
        "min_value": 0.0,
        "max_value": 1e15,
        "context_chars": 25,
    },
]

# ── 自然语言规则解析 ──
# 关键词 → 规则模板映射
_RULE_TEMPLATES = [
    # ── 百分比/增长率 ──
    {
        "triggers": ["同比增长", "增长率", "同比", "环比", "增速", "增幅", "降幅"],
        "rules": [
            {"id": "pct_growth", "name": "同比增长/增长率", "metric_type": "percentage", "unit": "%",
             "pattern": r"(?:同比|环比|较上年同期|较上期|较去年同期)(?:\s*)?(?:增长|提升|上升|下降|回落|下滑|减少|扩大|收窄|提高|降低)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)%",
             "min_value": -200, "max_value": 5000, "context_chars": 35},
            {"id": "pct_growth2", "name": "增长率后缀", "metric_type": "percentage", "unit": "%",
             "pattern": r"(\d+(?:\.\d+)?)%(?:的)?(?:同比|环比|增速|增长率|增幅|降幅)",
             "min_value": -200, "max_value": 5000, "context_chars": 30},
        ]
    },
    {
        "triggers": ["百分比", "占比", "率", "渗透率", "占有率", "毛利率", "净利率", "集中度", "覆盖率"],
        "rules": [
            {"id": "pct_share", "name": "百分比指标(占比率等)", "metric_type": "percentage", "unit": "%",
             "pattern": r"(?:渗透率|占有率|占比|覆盖率|合格率|毛利率|净利率|市占率|份额|集中度|利用率|产能利用率|开工率|负荷率|国产化率|自给率|进口依存度|出口依存度|普及率|失业率|通胀率)(?:约|超|达|近|为|在)?(\d+(?:\.\d+)?)%",
             "min_value": 0, "max_value": 100, "context_chars": 35},
        ]
    },
    {
        "triggers": ["百分点", "个点"],
        "rules": [
            {"id": "ratio_pp", "name": "百分点变化", "metric_type": "percentage", "unit": "pp",
             "pattern": r"(\d+(?:\.\d+)?)个(?:百分|千分)点",
             "min_value": -100, "max_value": 100, "context_chars": 30},
        ]
    },
    {
        "triggers": ["CAGR", "复合增长率", "年均增长", "年化增长"],
        "rules": [
            {"id": "cagr", "name": "复合增长率/CAGR", "metric_type": "percentage", "unit": "%",
             "pattern": r"(?:CAGR|复合增长率|年均增长率|年复合增长率|年化增长率)(?:约|超|达|为)?(\d+(?:\.\d+)?)%",
             "min_value": -100, "max_value": 5000, "context_chars": 30},
        ]
    },
    # ── 金额/货币 ──
    {
        "triggers": ["金额", "营收", "收入", "利润", "销售额", "产值", "GDP", "融资", "成交额", "交易额", "亿元", "万元", "万亿"],
        "rules": [
            {"id": "monetary_large", "name": "大额货币(万亿/亿/万)", "metric_type": "monetary", "unit": "auto",
             "pattern": r"(\d+(?:\.\d+)?)(?:万亿元|亿元|万元)(?:人民币|美元|欧元|港元)?(?:\s*)?(?:的)?(?:市场规模|营收|收入|销售额|利润|产值|GDP|总投资|融资额|交易额|成交额|进出口额|贸易额)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 30},
            {"id": "monetary_revenue", "name": "营收/利润/收入指标", "metric_type": "monetary", "unit": "auto",
             "pattern": r"(?:营收|营业收入|销售收入|营业总收入|净利润|归母净利润|利润总额|利润|收入|销售额|成交额|交易额|融资额|投资额|产值|总产值|增加值|GDP)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)(?:万亿元|亿元|万元|美元|欧元|港元)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 35},
            {"id": "monetary_cost", "name": "成本/费用/支出", "metric_type": "monetary", "unit": "auto",
             "pattern": r"(?:成本|费用|支出|投入|研发投入|研发费用|营销费用|管理费用|财务费用)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)(?:万亿元|亿元|万元|美元|欧元|港元)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 30},
        ]
    },
    {
        "triggers": ["价格", "单价", "均价", "售价", "出厂价"],
        "rules": [
            {"id": "price_unit", "name": "价格/单价", "metric_type": "monetary", "unit": "auto",
             "pattern": r"(?:价格|单价|均价|售价|出厂价|批发价|零售价|市场价|成本价|采购价)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)(?:元|美元|欧元|港元|日元|英镑)?(?:/?)(?:吨|公斤|千克|斤|升|毫升|平方米|平米|亩|只|件|个|箱|桶|包|袋|千瓦时|度|辆|台|套)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 30},
        ]
    },
    # ── 市场指标 ──
    {
        "triggers": ["市场规模", "市场", "出货量", "装机量", "产量", "销量", "产能", "保有量", "进口量", "出口量", "消费量", "需求量"],
        "rules": [
            {"id": "market_big", "name": "市场指标值(带单位)", "metric_type": "market_metric", "unit": "auto",
             "pattern": r"(?:市场规模|出货量|装机量|产量|销量|产能|产值|保有量|进口量|出口量|装机容量|消费量|需求量|供给量|库存量|仓储量|运输量|周转量|吞吐量|采购量|订货量|成交量|交割量)(?:约|超|达|近|为|突破)?(\d+(?:\.\d+)?)(?:万|亿)?(?:吨|万吨|亿吨|千克|公斤|斤|辆|万台|套|台|GW|MW|kW|kWh|MWh|Wh|万千升|千升|升|毫升|平方米|平米|亩|公顷|平方公里|只|件|箱|桶|包|袋)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 35},
            {"id": "market_plain", "name": "市场指标(纯数值)", "metric_type": "market_metric", "unit": "auto",
             "pattern": r"(?:市场规模|出货量|装机量|产量|销量|产能|产值|保有量|进口量|出口量|消费量|需求量|供给量|库存量)(?:约|超|达|近|为|突破)?(\d+(?:\.\d+)?)",
             "min_value": 0, "max_value": 1e15, "context_chars": 35},
        ]
    },
    # ── 数量 ──
    {
        "triggers": ["数量", "万", "亿", "万单位", "亿单位"],
        "rules": [
            {"id": "quantity_wan", "name": "万/亿单位数量", "metric_type": "quantity", "unit": "auto",
             "pattern": r"(\d+(?:\.\d+)?)(?:万|亿)(?:元|辆|台|套|吨|万吨|GW|MW|kWh|MWh|Wh|只|件|箱|户|人|次|美元|欧元|港元|公里|平方米|平米|亩|公顷|公斤|千克|千瓦时|度|桶|包|袋|艘|架|列|头|匹|条|根|块|片|张|本|册|份|个|家|户|人|名|位|处|所|间|栋|层|级|类|种|款|式|色|型|号)",
             "min_value": 0, "max_value": 1e15, "context_chars": 30},
        ]
    },
    {
        "triggers": ["企业数量", "公司数量", "门店", "工厂", "机构数量", "家", "供应商", "客户"],
        "rules": [
            {"id": "count_entity", "name": "企业/机构数量", "metric_type": "quantity", "unit": "auto",
             "pattern": r"(\d+(?:\.\d+)?)(?:万|亿)?(?:家|个|户|所|处)(?:企业|公司|机构|工厂|门店|店铺|网点|品牌|供应商|客户|用户|会员|订阅)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 25},
        ]
    },
    {
        "triggers": ["产能", "产量单位", "万千升", "万千瓦", "亿千瓦时", "万吨", "GW", "MW"],
        "rules": [
            {"id": "capacity_unit", "name": "产能/产量(独立数值+单位)", "metric_type": "quantity", "unit": "auto",
             "pattern": r"(\d+(?:\.\d+)?)(?:万吨|亿吨|万千升|万千瓦|万千瓦时|亿千瓦时|万kW|万KW|万kWh|万MWh|亿kWh|GW|MW)(?:\s*)(?:以上|以下|左右|附近)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 30},
        ]
    },
    {
        "triggers": ["面积", "土地", "亩", "公顷", "平方公里", "平方米"],
        "rules": [
            {"id": "area_metric", "name": "面积/土地指标", "metric_type": "quantity", "unit": "auto",
             "pattern": r"(\d+(?:\.\d+)?)(?:万|亿)?(?:亩|公顷|平方公里|平方千米|平方米|平米)(?:的)?(?:土地|面积|用地|耕地|林地|草地|水域|海域|园区|厂房)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 25},
        ]
    },
    {
        "triggers": ["人均", "平均", "每万人", "每千人", "每户"],
        "rules": [
            {"id": "per_capita", "name": "人均指标", "metric_type": "quantity", "unit": "auto",
             "pattern": r"(?:人均|平均每|每万人|每千人|每户|每家庭)(?:可支配收入|收入|消费支出|支出|GDP|产值|产量|消费量|拥有量|占有量)(?:约|超|达|近|为)?(\d+(?:\.\d+)?)(?:元|美元|欧元|港元|万元|亿元|公斤|千克|斤|升|千瓦时|度)?",
             "min_value": 0, "max_value": 1e15, "context_chars": 30},
        ]
    },
    {
        "triggers": ["排名", "位次", "TOP", "前"],
        "rules": [
            {"id": "ranking", "name": "排名/位次", "metric_type": "quantity", "unit": "位",
             "pattern": r"(?:排名第|位列第|位居第|第(\d+)(?:位|名|席)|(?:跻身|入围|入选|进入)(?:前|TOP|top)(\d+)|位居(?:\s*)(?:前|TOP|top)(\d+))",
             "min_value": 1, "max_value": 10000, "context_chars": 30},
        ]
    },
    {
        "triggers": ["时间跨度", "年限", "周期", "天", "个月", "周"],
        "rules": [
            {"id": "time_span", "name": "时间跨度/期限", "metric_type": "quantity", "unit": "auto",
             "pattern": r"(\d+(?:\.\d+)?)(?:年|个月|周|天|日|小时|分钟)(?:的)?(?:周期|期限|时间|历史|之久|以上|以内|左右)?",
             "min_value": 0, "max_value": 100000, "context_chars": 25},
        ]
    },
]


def parse_natural_rules(text: str) -> list[dict]:
    """将自然语言规则文本解析为规则列表。

    每行一条规则，关键词自动匹配预定义模板生成正则规则。
    支持 # 和 // 注释行。空行跳过。
    """
    lines = [l.strip() for l in text.strip().split('\n') if l.strip()]
    matched_ids = set()
    rules = []

    for line in lines:
        if line.startswith('#') or line.startswith('//'):
            continue
        for template in _RULE_TEMPLATES:
            if any(kw in line for kw in template["triggers"]):
                for rule_tpl in template["rules"]:
                    rid = rule_tpl["id"]
                    if rid not in matched_ids:
                        matched_ids.add(rid)
                        rule = dict(rule_tpl)
                        rule["enabled"] = True
                        rules.append(rule)
                break  # 一行只匹配第一个模板

    # 如果没有任何匹配，返回默认规则
    if not rules:
        return list(DEFAULT_RULES)
    return rules


def render_rules_as_text(rules: list[dict]) -> str:
    """将规则列表渲染为自然语言文本（每行一个关键词描述）。"""
    # 建立 关键词 → 规则ID 的反向映射
    kw_to_ids = {}
    for template in _RULE_TEMPLATES:
        trigger = template["triggers"][0]  # 用第一个关键词代表
        for rule_tpl in template["rules"]:
            kw_to_ids[rule_tpl["id"]] = trigger

    lines = []
    for r in rules:
        rid = r["id"]
        if rid in kw_to_ids:
            kw = kw_to_ids[rid]
        else:
            kw = r.get("name", rid)
        status = "" if r.get("enabled", True) else " # 已禁用"
        lines.append(f"{kw}{status}")
    return "\n".join(lines)


# 编译好的规则缓存
_rules_cache: list[dict] | None = None
_compiled_patterns: dict[str, re.Pattern] = {}


# ── 规则管理 ──


def get_rules_config_path(output_base: str) -> str:
    return os.path.join(output_base, "stats_rules.json")


def get_cache_path(output_base: str) -> str:
    return os.path.join(output_base, "stats_cache.json")


def load_processed_urls(cache_path: str) -> set[str]:
    """从缓存中加载已处理的URL列表。"""
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return set(data.get("processed_urls", []))
        except Exception:
            pass
    return set()


def save_cache(cache_path: str, result: dict, processed_urls: set[str]) -> None:
    """保存缓存，包含处理过的URL列表。"""
    result["processed_urls"] = sorted(processed_urls)
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
    except Exception:
        pass


def load_rules(config_path: str) -> list[dict]:
    """加载规则，文件不存在则返回默认规则。"""
    global _rules_cache
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            rules = data.get("rules", DEFAULT_RULES)
            _rules_cache = rules
            return rules
        except Exception:
            pass
    _rules_cache = DEFAULT_RULES
    return DEFAULT_RULES


def save_rules(config_path: str, rules: list[dict], source_text: str | None = None) -> None:
    """保存规则到 JSON 文件，可选保留原始文本。"""
    global _rules_cache, _compiled_patterns
    data = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rules": rules,
    }
    if source_text is not None:
        data["source_text"] = source_text
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    _rules_cache = rules
    _compiled_patterns = {}  # 清除编译缓存


def load_rules_source_text(config_path: str) -> str | None:
    """加载规则时返回原始文本（如果有）。"""
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("source_text")
        except Exception:
            pass
    return None


# ── 正文抽取 ──


def _compile_patterns(rules: list[dict]) -> dict[str, re.Pattern]:
    """编译所有启用规则的 pattern。"""
    global _compiled_patterns
    if _compiled_patterns:
        return _compiled_patterns
    for rule in rules:
        if rule.get("enabled", True):
            try:
                _compiled_patterns[rule["id"]] = re.compile(rule["pattern"])
            except re.error:
                pass  # 跳过无效正则
    return _compiled_patterns


def _extract_context(text: str, match_start: int, match_end: int, context_chars: int) -> str:
    """提取匹配位置前后的上下文文本。"""
    start = max(0, match_start - context_chars)
    end = min(len(text), match_end + context_chars)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return prefix + text[start:end].replace("\n", " ").replace("\r", "") + suffix


def extract_stats_from_body(body_text: str, rules: list[dict]) -> list[StatsDataPoint]:
    """对单篇正文运行所有启用的规则，返回匹配的数据点列表。"""
    if not body_text or not body_text.strip():
        return []

    patterns = _compile_patterns(rules)
    results = []
    seen_spans: set[tuple[int, int]] = set()  # 去重

    for rule in rules:
        if not rule.get("enabled", True):
            continue
        pattern = patterns.get(rule["id"])
        if not pattern:
            continue

        for match in pattern.finditer(body_text):
            span = match.span()
            # 去重：同一位置只取第一个匹配的规则
            if any(s[0] <= span[0] < s[1] or s[0] < span[1] <= s[1] for s in seen_spans):
                continue

            value_str = match.group(1)
            value_group_idx = 1
            if value_str is None:
                # 多捕获组正则：找到第一个非 None 的组
                for gi in range(1, len(match.groups()) + 1):
                    v = match.group(gi)
                    if v is not None:
                        value_str = v
                        value_group_idx = gi
                        break
            if value_str is None:
                continue
            try:
                value = float(value_str.replace(",", ""))
            except (ValueError, IndexError):
                continue

            min_v = rule.get("min_value", 0.0)
            max_v = rule.get("max_value", 1e15)
            if value < min_v or value > max_v:
                continue

            # 确定单位
            unit = rule.get("unit", "")
            if unit == "auto":
                full_text = match.group(0)
                after_num = full_text[match.end(value_group_idx) - match.start(0):]
                unit = after_num.strip()

            context = _extract_context(body_text, span[0], span[1], rule.get("context_chars", 30))
            seen_spans.add(span)

            results.append(StatsDataPoint(
                rule_id=rule["id"],
                rule_name=rule.get("name", ""),
                metric_type=rule.get("metric_type", ""),
                value=value,
                raw_text=match.group(0).strip(),
                unit=unit,
                context=context,
            ))

    return results


def scan_all_articles(output_dir: str, rules: list[dict], existing_urls: set | None = None) -> dict:
    """
    扫描所有 news_raw 文件，从正文中抽取统计数据。

    参数:
        output_dir: 数据目录
        rules: 规则列表
        existing_urls: 已处理的URL集合（增量模式用），为None时全量扫描

    返回:
    {
        "total": int,
        "article_count": int,
        "source_count": int,
        "by_type": { metric_type: [StatsDataPoint, ...], ... },
        "updated_at": str,
        "new_urls": [str, ...],  # 新增的URL列表
    }
    """
    if not os.path.isdir(output_dir):
        return {"total": 0, "article_count": 0, "source_count": 0, "by_type": {}, "updated_at": "", "new_urls": []}

    by_type: dict[str, list[dict]] = defaultdict(list)
    seen_urls: set[str] = set(existing_urls) if existing_urls else set()
    article_sources: set[str] = set()
    total_points = 0
    new_urls: list[str] = []

    for entry in sorted(os.listdir(output_dir)):
        subdir = os.path.join(output_dir, entry)
        if not os.path.isdir(subdir) or entry.startswith("."):
            continue
        for fname in sorted(os.listdir(subdir)):
            if not fname.startswith("news_raw_") or not fname.endswith(".json"):
                continue
            try:
                with open(os.path.join(subdir, fname), "r", encoding="utf-8") as f:
                    raw_data = json.load(f)
            except Exception:
                continue
            for article in raw_data.get("news", []):
                url = article.get("url", "")
                if not url or url in seen_urls:
                    continue
                body = article.get("body", "")
                if not body:
                    continue
                seen_urls.add(url)
                is_new = existing_urls is not None and url not in existing_urls
                article_sources.add(article.get("source", "其他"))
                points = extract_stats_from_body(body, rules)
                for p in points:
                    p.article_title = article.get("title", "")
                    p.article_url = url
                    p.article_source = article.get("source", "")
                    p.date = entry  # 日期目录名
                if points:
                    total_points += len(points)
                    for p in points:
                        by_type[p.metric_type].append(asdict(p))
                    if is_new:
                        new_urls.append(url)

    # 各类内按数值倒排
    for t in by_type:
        by_type[t].sort(key=lambda x: x["value"], reverse=True)

    return {
        "total": total_points,
        "article_count": len(seen_urls),
        "source_count": len(article_sources),
        "by_type": dict(by_type),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "new_urls": new_urls,
    }


def collect_all_body_urls(output_dir: str) -> set[str]:
    """收集所有有正文的文章URL。"""
    urls = set()
    if not os.path.isdir(output_dir):
        return urls
    for entry in sorted(os.listdir(output_dir)):
        subdir = os.path.join(output_dir, entry)
        if not os.path.isdir(subdir) or entry.startswith("."):
            continue
        for fname in sorted(os.listdir(subdir)):
            if not fname.startswith("news_raw_") or not fname.endswith(".json"):
                continue
            try:
                with open(os.path.join(subdir, fname), "r", encoding="utf-8") as f:
                    raw_data = json.load(f)
            except Exception:
                continue
            for article in raw_data.get("news", []):
                url = article.get("url", "")
                if url and article.get("body"):
                    urls.add(url)
    return urls
