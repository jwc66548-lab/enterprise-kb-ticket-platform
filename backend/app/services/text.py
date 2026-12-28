"""文本工具：中英文混合分词（BM25 / 哈希向量共用）、停用词、问题归一化、token 估算。"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
WORD_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_\-.]*")
PUNCT_RE = re.compile(r"[\s\u3000]+")

# 轻量停用词：只覆盖高频虚词，避免过度过滤导致召回丢失
STOPWORDS: frozenset[str] = frozenset(
    {
        "的", "了", "是", "在", "和", "与", "及", "或", "而", "也", "就", "都", "还", "被", "把", "对", "于", "为", "以",
        "请", "问", "我", "你", "他", "她", "它", "我们", "你们", "他们", "这", "那", "这个", "那个", "什么", "怎么",
        "如何", "怎样", "哪些", "哪个", "多少", "多久", "是否", "可以", "需要", "能否", "一个", "一下", "吗", "呢", "啊",
        "吧", "么", "有", "没有", "要", "会", "能", "该", "其", "之", "并", "且", "但", "如果", "因为", "所以",
        "a", "an", "the", "of", "to", "and", "or", "is", "are", "was", "were", "be", "in", "on", "at", "for", "with",
        "how", "what", "when", "where", "who", "why", "do", "does", "did", "can", "could", "should", "i", "we", "you",
    }
)


def normalize_text(text: str) -> str:
    """全角转半角 + 压缩空白。"""
    return PUNCT_RE.sub(" ", unicodedata.normalize("NFKC", text)).strip()


def normalize_question(question: str) -> str:
    """用于缓存键：归一化、去标点、转小写。"""
    text = normalize_text(question).lower()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text)


def tokenize(text: str) -> list[str]:
    """中文按二元组（bigram）+ 英文/数字按词切分，供 BM25 使用。"""
    text = normalize_text(text).lower()
    tokens: list[str] = []
    tokens.extend(m.group().strip(".-") for m in WORD_RE.finditer(text))
    for run in CJK_RUN_RE.findall(text):
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return [t for t in tokens if t]


def significant_tokens(text: str) -> list[str]:
    """去掉停用词后的有效词元。"""
    return [t for t in tokenize(text) if t not in STOPWORDS]


def embedding_features(text: str) -> Counter[str]:
    """哈希向量特征：英文词权重 1.0，中文 bigram 权重 1.0，中文 unigram 权重 0.35。"""
    text = normalize_text(text).lower()
    weights: Counter[str] = Counter()
    for m in WORD_RE.finditer(text):
        word = m.group().strip(".-")
        if word:
            weights[f"w:{word}"] += 1.0
    for run in CJK_RUN_RE.findall(text):
        for ch in run:
            weights[f"u:{ch}"] += 0.35
        for i in range(len(run) - 1):
            weights[f"b:{run[i : i + 2]}"] += 1.0
    return weights


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数：中文 1 字 ≈ 1 token，英文 1 词 ≈ 1.3 token。"""
    cjk = len(CJK_RUN_RE.findall(text))
    cjk_chars = sum(len(run) for run in CJK_RUN_RE.findall(text))
    words = len(WORD_RE.findall(text))
    return max(1, int(cjk_chars * 1.0 + words * 1.3 + cjk * 0))
