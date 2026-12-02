"""URL 호스트 -> 한국 언론사 이름. 목록에 없으면 등록 도메인을 그대로 쓴다."""
from __future__ import annotations

from urllib.parse import urlsplit

PRESS_MAP: dict[str, str] = {
    "yna.co.kr": "연합뉴스",
    "newsis.com": "뉴시스",
    "news1.kr": "뉴스1",
    "hankyung.com": "한국경제",
    "mk.co.kr": "매일경제",
    "chosun.com": "조선일보",
    "biz.chosun.com": "조선비즈",
    "it.chosun.com": "IT조선",
    "joongang.co.kr": "중앙일보",
    "donga.com": "동아일보",
    "hani.co.kr": "한겨레",
    "khan.co.kr": "경향신문",
    "sedaily.com": "서울경제",
    "mt.co.kr": "머니투데이",
    "edaily.co.kr": "이데일리",
    "etnews.com": "전자신문",
    "zdnet.co.kr": "지디넷코리아",
    "ddaily.co.kr": "디지털데일리",
    "dt.co.kr": "디지털타임스",
    "asiae.co.kr": "아시아경제",
    "fnnews.com": "파이낸셜뉴스",
    "heraldcorp.com": "헤럴드경제",
    "hankookilbo.com": "한국일보",
    "seoul.co.kr": "서울신문",
    "kmib.co.kr": "국민일보",
    "segye.com": "세계일보",
    "munhwa.com": "문화일보",
    "kbs.co.kr": "KBS",
    "imbc.com": "MBC",
    "sbs.co.kr": "SBS",
    "ytn.co.kr": "YTN",
    "jtbc.co.kr": "JTBC",
    "mbn.co.kr": "MBN",
    "newspim.com": "뉴스핌",
    "inews24.com": "아이뉴스24",
    "bizwatch.co.kr": "비즈워치",
    "thebell.co.kr": "더벨",
    "motorgraph.com": "모터그래프",
    "electimes.com": "전기신문",
    "energy-news.co.kr": "에너지신문",
    "ekn.kr": "에너지경제",
    "etoday.co.kr": "이투데이",
    "newsway.co.kr": "뉴스웨이",
    "ajunews.com": "아주경제",
    "nocutnews.co.kr": "노컷뉴스",
    "kyeonggi.com": "경기일보",
    "mtn.co.kr": "MTN",
    "wowtv.co.kr": "한국경제TV",
    "sentv.co.kr": "서울경제TV",
    "dailian.co.kr": "데일리안",
    "newdaily.co.kr": "뉴데일리",
    "ebn.co.kr": "EBN",
}

NAVER_NEWS_HOSTS = frozenset({"n.news.naver.com", "news.naver.com"})
# 이 2단계 아래에 오면 등록 도메인은 마지막 3라벨 (예: example.co.kr)
_MULTI_PART_KR = frozenset({"co", "or", "go", "ac", "ne", "re"})


def _host(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    labels = host.split(".")
    while len(labels) > 2 and labels[0] in ("www", "m"):
        labels.pop(0)
    return ".".join(labels)


def registered_domain(host: str) -> str:
    labels = host.split(".")
    if len(labels) >= 3 and labels[-1] == "kr" and labels[-2] in _MULTI_PART_KR:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:]) if len(labels) >= 2 else host


def press_from_url(url: str) -> str:
    host = _host(url)
    if not host:
        return ""
    if host in NAVER_NEWS_HOSTS:
        return "네이버뉴스"
    best: tuple[str, str] | None = None
    for domain, name in PRESS_MAP.items():
        if host == domain or host.endswith("." + domain):
            if best is None or len(domain) > len(best[0]):
                best = (domain, name)
    if best is not None:
        return best[1]
    return registered_domain(host)
