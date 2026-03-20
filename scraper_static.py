"""
=============================================================
 제품 스펙 크롤러 (정적 페이지용 - requests + BeautifulSoup)
=============================================================
대상: 일반 쇼핑몰/브랜드 사이트의 제품 상세 페이지
저장: product_data.json

[설치 방법]
pip install requests beautifulsoup4 lxml fake-useragent

[실행 방법]
python scraper_static.py

[주의] 페이지가 JavaScript로 동적 렌더링된다면
       scraper_dynamic.py (Selenium/Playwright 버전) 을 사용하세요.
=============================================================
"""

import json
import time
import random
import logging
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# ──────────────────────────────────────────────
# 로깅 설정
# ──────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)


# ──────────────────────────────────────────────
# ★ 여기에 크롤링할 URL을 입력하세요 ★
# ──────────────────────────────────────────────
TARGET_URL = (
    "https://brand.naver.com/petromall/products/4597879742"
    # ※ 네이버 브랜드스토어는 JS 렌더링 페이지이므로
    #   scraper_naver.py 사용을 권장합니다.
)

# 저장 파일 이름 (자동으로 현재 시각 포함)
OUTPUT_FILE = f"product_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"


# ──────────────────────────────────────────────
# HTTP 요청 헬퍼
# ──────────────────────────────────────────────
def get_html(url: str, retries: int = 3) -> BeautifulSoup | None:
    """
    URL에 접속하여 HTML을 파싱한 BeautifulSoup 객체를 반환합니다.
    크롤링 차단을 피하기 위해 실제 브라우저처럼 헤더를 설정합니다.
    """
    # 실제 Chrome 브라우저처럼 보이는 헤더
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Referer": "https://www.google.com/",  # 구글에서 검색해서 들어온 것처럼 위장
    }

    for attempt in range(1, retries + 1):
        try:
            log.info(f"[{attempt}/{retries}] 요청 중: {url}")
            # 요청 사이에 무작위 대기 (봇 차단 방지)
            time.sleep(random.uniform(1.5, 3.5))

            response = requests.get(url, headers=headers, timeout=15)
            response.raise_for_status()  # 4xx/5xx 에러 시 예외 발생

            log.info(f"응답 성공: HTTP {response.status_code}")
            return BeautifulSoup(response.text, "lxml")

        except requests.exceptions.HTTPError as e:
            log.error(f"HTTP 오류: {e}")
            if response.status_code == 403:
                log.warning("403 Forbidden: 크롤링 차단됨. scraper_dynamic.py를 사용하세요.")
                return None
        except requests.exceptions.ConnectionError:
            log.error("연결 실패: 인터넷 연결을 확인하세요.")
        except requests.exceptions.Timeout:
            log.error(f"타임아웃 (시도 {attempt}/{retries})")
        except Exception as e:
            log.error(f"예상치 못한 오류: {e}")

        if attempt < retries:
            wait = 2 ** attempt  # 지수 백오프: 2s, 4s, 8s
            log.info(f"{wait}초 후 재시도...")
            time.sleep(wait)

    log.error("모든 재시도 실패. scraper_dynamic.py를 시도해보세요.")
    return None


# ──────────────────────────────────────────────
# 데이터 추출 함수들
# ──────────────────────────────────────────────
def extract_product_name(soup: BeautifulSoup) -> str:
    """제품명/모델명 추출"""
    # 일반적인 쇼핑몰 CSS 선택자들을 순서대로 시도
    selectors = [
        "h1.product-title",
        "h1.pdp-title",
        "h1#productTitle",         # 쿠팡
        ".prod-buy-header__title", # 11번가
        ".prd_name",               # 인터파크
        "h1",                      # 기본 fallback
    ]
    for sel in selectors:
        el = soup.select_one(sel)
        if el and el.get_text(strip=True):
            return el.get_text(strip=True)
    return "제품명을 찾지 못했습니다. CSS 선택자를 수정해주세요."


def extract_price(soup: BeautifulSoup) -> str:
    """현재 판매 가격 추출"""
    selectors = [
        ".price-value",
        ".prod-price",
        ".sale_price",
        ".priceWrap .price",
        "[class*='sale'][class*='price']",
        "[class*='Price']",
        "span.price",
    ]
    for sel in selectors:
        el = soup.select_one(sel)
        if el and el.get_text(strip=True):
            price_text = el.get_text(strip=True)
            # 숫자와 '원', ',' 만 남기기
            return "".join(c for c in price_text if c.isdigit() or c in ",원")
    return "가격을 찾지 못했습니다."


def extract_specs(soup: BeautifulSoup) -> dict:
    """
    스펙표(CPU, 램, 용량 등) 추출.
    대부분의 쇼핑몰은 <table> 또는 <dl>/<dt>/<dd> 구조를 사용합니다.
    """
    specs = {}

    # 방법 1: <table> 스펙표 (행: <tr>, 헤더: <th>, 값: <td>)
    spec_tables = soup.select("table")
    for table in spec_tables:
        rows = table.select("tr")
        for row in rows:
            th = row.select_one("th")
            td = row.select_one("td")
            if th and td:
                key = th.get_text(strip=True)
                value = td.get_text(strip=True)
                if key and value:
                    specs[key] = value

    # 방법 2: <dl>/<dt>/<dd> 구조 (스펙표가 테이블이 아닌 경우)
    if not specs:
        dls = soup.select("dl")
        for dl in dls:
            keys = dl.select("dt")
            values = dl.select("dd")
            for k, v in zip(keys, values):
                key = k.get_text(strip=True)
                value = v.get_text(strip=True)
                if key and value:
                    specs[key] = value

    # 방법 3: 흔히 쓰이는 스펙 키워드를 직접 검색
    if not specs:
        keywords = ["CPU", "RAM", "메모리", "저장", "배터리", "무게", "크기", "해상도", "카메라"]
        body_text = soup.get_text()
        for kw in keywords:
            idx = body_text.find(kw)
            if idx != -1:
                snippet = body_text[idx: idx + 60].strip().replace("\n", " ")
                specs[kw] = snippet

    return specs if specs else {"안내": "스펙표를 찾지 못했습니다. CSS 선택자를 직접 수정해주세요."}


def extract_description(soup: BeautifulSoup) -> str:
    """제품 설명 주요 텍스트 추출 (최대 500자)"""
    selectors = [
        ".product-description",
        ".prod-description",
        ".item_detail_info",
        "#productDescription",
        "[class*='description']",
        "[class*='detail']",
    ]
    for sel in selectors:
        el = soup.select_one(sel)
        if el:
            text = el.get_text(separator=" ", strip=True)
            if len(text) > 30:  # 너무 짧은 건 스킵
                return text[:500] + ("..." if len(text) > 500 else "")

    return "제품 설명을 찾지 못했습니다."


def extract_reviews(soup: BeautifulSoup, limit: int = 3) -> list[dict]:
    """
    베스트 리뷰 최대 3개 추출.
    많은 쇼핑몰은 리뷰를 별도 API로 로딩하므로 없을 수 있습니다.
    """
    reviews = []
    review_selectors = [
        ".review-item",
        ".review_item",
        ".prod-review-item",
        "[class*='review'][class*='item']",
    ]
    for sel in review_selectors:
        items = soup.select(sel)
        for item in items[:limit]:
            text = item.get_text(separator=" ", strip=True)
            if len(text) > 10:
                reviews.append({"내용": text[:300]})
        if reviews:
            break

    return reviews if reviews else [{"안내": "리뷰는 JavaScript로 동적 로딩됩니다. scraper_dynamic.py를 사용하세요."}]


# ──────────────────────────────────────────────
# JSON 저장
# ──────────────────────────────────────────────
def save_to_json(data: dict, filepath: str) -> None:
    Path(filepath).write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info(f"저장 완료: {filepath}")


# ──────────────────────────────────────────────
# 메인 실행
# ──────────────────────────────────────────────
def main():
    log.info("=" * 50)
    log.info("제품 스펙 크롤러 시작")
    log.info(f"대상 URL: {TARGET_URL}")
    log.info("=" * 50)

    soup = get_html(TARGET_URL)
    if soup is None:
        log.error("HTML 파싱 실패. 프로그램을 종료합니다.")
        return

    product = {
        "수집_일시": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "URL": TARGET_URL,
        "제품명": extract_product_name(soup),
        "판매가격": extract_price(soup),
        "스펙": extract_specs(soup),
        "제품설명": extract_description(soup),
        "베스트리뷰": extract_reviews(soup),
    }

    # 결과 출력
    print("\n" + "=" * 50)
    print("  수집 결과 미리보기")
    print("=" * 50)
    print(f"  제품명  : {product['제품명']}")
    print(f"  가격    : {product['판매가격']}")
    print(f"  스펙 항목: {list(product['스펙'].keys())[:5]}")
    print("=" * 50 + "\n")

    save_to_json(product, OUTPUT_FILE)
    log.info("크롤링 완료!")


if __name__ == "__main__":
    main()
