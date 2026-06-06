"""
main.py - 关键词推荐工具主入口
从财经新闻网站采集新闻 → 提取关键词 → 保存到指定文件夹

用法：
    python main.py                              # 使用默认配置
    python main.py --output D:/output           # 指定输出目录
    python main.py --top-k 50                   # 提取前50个关键词
    python main.py --source sina,eastmoney      # 只采集指定源
"""

import argparse
import sys
import os
from datetime import datetime

from collector import collect_all_news
from analyzer import extract_keywords_combined, categorize_keywords
from storage import save_keywords, save_news_raw, get_latest_output_dir


def run(output_dir: str = "./output", top_k: int = 30):
    """
    执行完整的关键词推荐流程：
    1. 采集财经新闻
    2. 提取关键词
    3. 分类
    4. 存储结果
    """
    print(f"\n{'#' * 55}")
    print(f"#  财经关键词推荐工具")
    print(f"#  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'#' * 55}\n")

    # 步骤1: 采集新闻
    print("【步骤1/4】采集财经新闻...")
    news_list = collect_all_news()
    if not news_list:
        print("\n[失败] 未采集到任何新闻，请检查网络连接或稍后重试。")
        return False

    # 步骤2: 提取关键词
    print("\n【步骤2/4】提取关键词...")
    texts = [f"{item['title']} {item['summary']}" for item in news_list]
    keywords = extract_keywords_combined(texts, top_k=top_k)
    print(f"  [成功] 提取到 {len(keywords)} 个关键词")

    if not keywords:
        print("\n[失败] 未提取到有效关键词。")
        return False

    # 步骤3: 关键词分类
    print("\n【步骤3/4】关键词分类...")
    categories = categorize_keywords(keywords)
    for cat, words in categories.items():
        if words:
            top_words = ", ".join(w["word"] for w in words[:5])
            print(f"  【{cat}】{top_words}")

    # 步骤4: 保存结果
    print(f"\n【步骤4/4】保存结果...")
    date_str = datetime.now().strftime("%Y-%m-%d")
    output_dir_final = get_latest_output_dir(output_dir)

    # 保存原始新闻
    news_path = save_news_raw(news_list, output_dir_final, date_str)
    print(f"  [成功] 原始新闻: {news_path}")

    # 保存关键词
    paths = save_keywords(keywords, categories, output_dir_final, date_str)
    for k, v in paths.items():
        print(f"  [成功] {k}: {v}")

    # 打印热词排行
    print(f"\n{'=' * 55}")
    print("今日热点关键词 TOP 10")
    print('=' * 55)
    for i, kw in enumerate(keywords[:10], 1):
        print(f"  {i:2d}. {kw['word']:12s}  热度得分: {kw['score']:.4f}")

    print(f"\n[完成] 结果已保存至: {output_dir_final}")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="财经关键词推荐工具 - 从财经新闻中提取当日热点关键词",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py                           # 默认运行
  python main.py --output D:/热词          # 自定义输出目录
  python main.py --top-k 50                # 提取前50个关键词
  python main.py --source sina,eastmoney   # 只采集特定来源
        """,
    )
    parser.add_argument(
        "--output", "-o",
        default="./output",
        help="输出目录（默认: ./output）",
    )
    parser.add_argument(
        "--top-k", "-k",
        type=int,
        default=30,
        help="提取关键词数量（默认: 30）",
    )
    parser.add_argument(
        "--source", "-s",
        help="数据源，逗号分隔（如: sina,eastmoney,xueqiu,stcn）",
    )

    args = parser.parse_args()

    # 检查输出目录
    output_dir = os.path.abspath(args.output)
    print(f"输出目录: {output_dir}")
    print(f"提取数量: {args.top_k}")

    # 运行
    success = run(output_dir=output_dir, top_k=args.top_k)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
