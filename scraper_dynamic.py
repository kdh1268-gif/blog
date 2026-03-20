"""
=============================================================
 제품 스펙 크롤러 (동적 페이지용 - Playwright)
=============================================================
대상: JavaScript로 렌더링되는 동적 쇼핑몰 페이지
     (쿠팡, 네이버쇼핑, 무신사 등 SPA 구조)
저장: product_data_dynamic_*.json

[설치 방법]
pip install playwright beautifulsoup4 lxml
playwright install chromium

[실행 방법]
python scraper_dynamic.py

[언제 이 파일을 쓰나요?]
- scraper_static.py 실행 시 데이터가 비어 있을 때
- 페이지 소스(Ctrl+U)에서 제품 정보가 안 보일 때
- 로그인 후에만 접근 가능한 페이지일 때
=============================================================
"""

import json
import time
import random
import logging
import asyncio
from datetime import datetime
from pathlib import Path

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
    # ※ 네이버 브랜드스토어 전용 크롤러는 scraper_naver.py 를 사용하세요.
)

OUTPUT_FILE = f"product_data_dynamic_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"


# ──────────────────────────────────────────────
# Playwright로 HTML 가져오기
# ──────────────────────────────────────────────
async def get_html_dynamic(url: str) -> BeautifulSoup | None:
    """
    Playwright를 사용해 JavaScript까지 실행된 완전한 HTML을 가져옵니다.
    headless=False 로 바꾸면 실제 브라우저 창이 열려 디버깅이 쉽습니다.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        log.error("Playwright가 설치되지 않았습니다.")
        log.error("다음 명령어를 실행하세요:")
        log.error("  pip install playwright")
        log.error("  playwright install chromium")
        return None

    async with async_playwright() as p:
        log.info("브라우저 실행 중...")
        browser = await p.chromium.launch(
            headless=True,  # False로 바꾸면 브라우저 창이 보입니다 (디버깅용)
        )

        # 실제 사람처럼 보이는 브라우저 컨텍스트 설정
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1920, "height": 1080},
            locale="ko-KR",
            timezone_id="Asia/Seoul",
        )

        page = await context.new_page()

        # 봇 탐지 우회: webdriver 속성 숨기기
        await page.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        try:
            log.info(f"페이지 접속 중: {url}")
            await page.goto(url, wait_until="networkidle", timeout=30000)

            # 페이지가 완전히 로딩될 때까지 추가 대기
            await asyncio.sleep(random.uniform(2, 4))

            # 스크롤 다운 (lazy-load 이미지/스펙 로딩 유도)
            log.info("스크롤 다운 (지연 로딩 항목 로딩 중)...")
            for _ in range(3):
                await page.evaluate("window.scrollBy(0, window.innerHeight)")
                await asyncio.sleep(1)

            html = await page.content()
            log.info("HTML 수집 완료")
            return BeautifulSoup(html, "lxml")

        except Exception as e:
            log.error(f"페이지 로딩 오류: {e}")
            return None
        finally:
            await browser.close()


# ──────────────────────────────────────────────
# 데이터 추출 함수들 (scraper_static.py와 동일)
# ──────────────────────────────────────────────
def extract_product_name(soup: BeautifulSoup) -> str:
    selectors = [
        "h1.product-title", "h1.pdp-title", "h1#productTitle",
        ".prod-buy-header__title", ".prd_name", "h1",
    ]
    for sel in selectors:
        el = soup.select_one(sel)
        if el and el.get_text(strip=True):
            return el.get_text(strip=True)
    return "제품명을 찾지 못했습니다. CSS 선택자를 수정해주세요."


def extract_price(soup: BeautifulSoup) -> str:
    selectors = [
        ".price-value", ".prod-price", ".sale_price",
        ".priceWrap .price", "[class*='sale'][class*='price']",
        "[class*='Price']", "span.price",
    ]
    for sel in selectors:
        el = soup.select_one(sel)
        if el and el.get_text(strip=True):
            price_text = el.get_text(strip=True)
            return "".join(c for c in price_text if c.isdigit() or c in ",원")
    return "가격을 찾지 못했습니다."


def extract_specs(soup: BeautifulSoup) -> dict:
    specs = {}

    # 테이블 구조
    for table in soup.select("table"):
        for row in table.select("tr"):
            th = row.select_one("th")
            td = row.select_one("td")
            if th and td:
                key = th.get_text(strip=True)
                value = td.get_text(strip=True)
                if key and value:
                    specs[key] = value

    # dl/dt/dd 구조
    if not specs:
        for dl in soup.select("dl"):
            for k, v in zip(dl.select("dt"), dl.select("dd")):
                key = k.get_text(strip=True)
                value = v.get_text(strip=True)
                if key and value:
                    specs[key] = value

    return specs if specs else {"안내": "스펙표를 찾지 못했습니다. CSS 선택자를 직접 수정해주세요."}


def extract_description(soup: BeautifulSoup) -> str:
    selectors = [
        ".product-description", ".prod-description",
        ".item_detail_info", "#productDescription",
        "[class*='description']", "[class*='detail']",
    ]
    for sel in selectors:
        el = soup.select_one(sel)
        if el:
            text = el.get_text(separator=" ", strip=True)
            if len(text) > 30:
                return text[:500] + ("..." if len(text) > 500 else "")
    return "제품 설명을 찾지 못했습니다."


def extract_reviews(soup: BeautifulSoup, limit: int = 3) -> list[dict]:
    reviews = []
    for sel in [".review-item", ".review_item", "[class*='review'][class*='item']"]:
        items = soup.select(sel)
        for item in items[:limit]:
            text = item.get_text(separator=" ", strip=True)
            if len(text) > 10:
                reviews.append({"내용": text[:300]})
        if reviews:
            break
    return reviews if reviews else [{"안내": "리뷰를 찾지 못했습니다."}]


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
async def main():
    log.info("=" * 50)
    log.info("제품 스펙 크롤러 (동적 페이지) 시작")
    log.info(f"대상 URL: {TARGET_URL}")
    log.info("=" * 50)

    soup = await get_html_dynamic(TARGET_URL)
    if soup is None:
        log.error("HTML 파싱 실패. 프로그램을 종료합니다.")
        return

    product = {
        "수집_일시": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "URL": TARGET_URL,
        "크롤러": "Playwright (동적)",
        "제품명": extract_product_name(soup),
        "판매가격": extract_price(soup),
        "스펙": extract_specs(soup),
        "제품설명": extract_description(soup),
        "베스트리뷰": extract_reviews(soup),
    }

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
    asyncio.run(main())
