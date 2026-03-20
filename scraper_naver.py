"""
=============================================================
 네이버 브랜드스토어 / 스마트스토어 제품 스펙 크롤러
=============================================================
대상  : https://brand.naver.com/petromall/products/4597879742
저장  : naver_product_*.json

[설치 방법]
  pip install playwright beautifulsoup4 lxml
  playwright install chromium

[실행 방법]
  python scraper_naver.py

[작동 원리]
  네이버 스마트스토어는 Next.js 기반 SPA입니다.
  1순위: 페이지에 내장된 __NEXT_DATA__ JSON을 파싱 (가장 정확)
  2순위: window.__SSR_DATA__ / 기타 스크립트 JSON
  3순위: 렌더링된 DOM에서 직접 CSS 선택자로 추출 (fallback)
=============================================================
"""

import re
import json
import asyncio
import logging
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
# 설정
# ──────────────────────────────────────────────
TARGET_URL = (
    "https://brand.naver.com/petromall/products/4597879742"
    "?NaPm=ct%3Dmmzdrq7j%7Cci%3Daffiliate%7Ctr%3Daff"
    "%7Ctrx%3D932816604196128"
    "%7Chk%3D164e56af4d589031bd592aad066767e9f32da00f"
)
OUTPUT_FILE = f"naver_product_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"


# ──────────────────────────────────────────────
# 1단계: Playwright로 완전히 렌더링된 HTML 가져오기
# ──────────────────────────────────────────────
async def get_rendered_page(url: str) -> tuple[str, BeautifulSoup] | tuple[None, None]:
    """
    Playwright로 페이지를 완전히 렌더링한 뒤
    (raw_html 문자열, BeautifulSoup 객체) 를 반환합니다.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        log.error("Playwright 미설치. 아래 명령어를 실행하세요:")
        log.error("  pip install playwright")
        log.error("  playwright install chromium")
        return None, None

    async with async_playwright() as p:
        log.info("Chromium 브라우저 실행 중...")
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )

        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1920, "height": 1080},
            locale="ko-KR",
            timezone_id="Asia/Seoul",
            extra_http_headers={
                "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        )

        # webdriver 속성 숨겨서 봇 탐지 우회
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        page = await context.new_page()

        try:
            log.info(f"페이지 접속: {url}")
            await page.goto(url, wait_until="networkidle", timeout=45000)

            # 제품명이 나타날 때까지 최대 15초 대기
            try:
                await page.wait_for_selector(
                    "h3._22kNQuEXmb, ._1eddO7u4UC, [class*='productTitle'], h2, h3",
                    timeout=15000,
                )
                log.info("제품명 요소 감지됨")
            except Exception:
                log.warning("제품명 요소 탐지 실패 — 3초 추가 대기")
                await asyncio.sleep(3)

            # 페이지 끝까지 스크롤 (스펙표 lazy-load 유발)
            log.info("스펙 영역 로딩을 위해 스크롤 중...")
            for _ in range(5):
                await page.evaluate("window.scrollBy(0, window.innerHeight * 0.8)")
                await asyncio.sleep(0.8)

            # 스펙 탭이 있으면 클릭
            spec_tab_selectors = [
                "a:has-text('상품정보')",
                "a:has-text('스펙')",
                "button:has-text('상품정보')",
                "[class*='specTab']",
            ]
            for sel in spec_tab_selectors:
                try:
                    tab = page.locator(sel).first
                    if await tab.is_visible():
                        await tab.click()
                        await asyncio.sleep(1.5)
                        log.info(f"탭 클릭: {sel}")
                        break
                except Exception:
                    pass

            html = await page.content()
            log.info(f"HTML 수집 완료 ({len(html):,} bytes)")
            return html, BeautifulSoup(html, "lxml")

        except Exception as e:
            log.error(f"페이지 로딩 오류: {e}")
            return None, None
        finally:
            await browser.close()


# ──────────────────────────────────────────────
# 2단계: __NEXT_DATA__ JSON 파싱 (가장 신뢰도 높음)
# ──────────────────────────────────────────────
def parse_next_data(soup: BeautifulSoup) -> dict:
    """
    Next.js 앱은 <script id="__NEXT_DATA__"> 태그에
    서버에서 받아온 모든 데이터를 JSON으로 내장합니다.
    이를 파싱하면 CSS 선택자 없이도 정확한 데이터를 얻을 수 있습니다.
    """
    script = soup.find("script", id="__NEXT_DATA__")
    if not script:
        log.warning("__NEXT_DATA__ 태그 없음")
        return {}

    try:
        data = json.loads(script.string)
        log.info("__NEXT_DATA__ 파싱 성공")
        return data
    except json.JSONDecodeError as e:
        log.error(f"__NEXT_DATA__ JSON 파싱 오류: {e}")
        return {}


def extract_from_next_data(next_data: dict) -> dict:
    """
    __NEXT_DATA__ 안에서 제품명, 가격, 스펙을 추출합니다.
    네이버 스마트스토어의 데이터 경로를 순서대로 탐색합니다.
    """
    result = {"제품명": "", "판매가격": "", "스펙": {}, "제품설명": ""}

    if not next_data:
        return result

    # props.pageProps 안의 다양한 키 탐색
    page_props = (
        next_data.get("props", {})
        .get("pageProps", {})
    )

    # ── 제품명 ──
    name_paths = [
        ["product", "name"],
        ["product", "productName"],
        ["initialState", "product", "A", "productName"],
        ["initialState", "product", "productName"],
        ["dehydratedState", "queries", 0, "state", "data", "productName"],
    ]
    for path in name_paths:
        val = _deep_get(page_props, path)
        if val and isinstance(val, str):
            result["제품명"] = val.strip()
            log.info(f"제품명 (NEXT_DATA): {result['제품명']}")
            break

    # ── 가격 ──
    price_paths = [
        ["product", "salePrice"],
        ["product", "price"],
        ["initialState", "product", "A", "salePrice"],
        ["initialState", "product", "salePrice"],
        ["dehydratedState", "queries", 0, "state", "data", "salePrice"],
    ]
    for path in price_paths:
        val = _deep_get(page_props, path)
        if val and str(val).isdigit():
            result["판매가격"] = f"{int(val):,}원"
            log.info(f"가격 (NEXT_DATA): {result['판매가격']}")
            break

    # ── 스펙 ──
    spec_paths = [
        ["product", "productAttributes"],
        ["product", "attributes"],
        ["initialState", "product", "A", "productAttributes"],
    ]
    for path in spec_paths:
        val = _deep_get(page_props, path)
        if isinstance(val, list) and val:
            for attr in val:
                if isinstance(attr, dict):
                    k = attr.get("attributeTypeName") or attr.get("name") or attr.get("key", "")
                    v = attr.get("attributeValueName") or attr.get("value") or attr.get("val", "")
                    if k and v:
                        result["스펙"][str(k)] = str(v)
            if result["스펙"]:
                log.info(f"스펙 {len(result['스펙'])}개 추출 (NEXT_DATA)")
                break

    # ── 제품 설명 ──
    desc_paths = [
        ["product", "detailContent"],
        ["product", "productSummary"],
        ["initialState", "product", "A", "detailContent"],
    ]
    for path in desc_paths:
        val = _deep_get(page_props, path)
        if val and isinstance(val, str) and len(val) > 20:
            # HTML 태그 제거
            clean = re.sub(r"<[^>]+>", " ", val)
            clean = re.sub(r"\s+", " ", clean).strip()
            result["제품설명"] = clean[:500] + ("..." if len(clean) > 500 else "")
            break

    return result


def _deep_get(obj, path: list):
    """중첩 dict/list에서 경로를 따라 값을 꺼냅니다."""
    for key in path:
        if obj is None:
            return None
        if isinstance(obj, dict):
            obj = obj.get(key)
        elif isinstance(obj, list) and isinstance(key, int):
            obj = obj[key] if key < len(obj) else None
        else:
            return None
    return obj


# ──────────────────────────────────────────────
# 3단계: window.__SSR_DATA__ 및 기타 인라인 JSON
# ──────────────────────────────────────────────
def parse_ssr_scripts(html: str) -> dict:
    """
    페이지 HTML에서 window.__SSR_DATA__, window.NAVER_PRODUCT_DETAIL 등
    인라인 스크립트 블록에 담긴 JSON을 추출합니다.
    """
    patterns = [
        r"window\.__SSR_DATA__\s*=\s*(\{.*?\})(?:;|\s*</script>)",
        r"window\.INITIAL_STATE\s*=\s*(\{.*?\})(?:;|\s*</script>)",
        r'"product"\s*:\s*(\{[^}]{100,}\})',   # product 블록만 추출
    ]
    for pat in patterns:
        m = re.search(pat, html, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                continue
    return {}


# ──────────────────────────────────────────────
# 4단계: DOM CSS 선택자 fallback
# ──────────────────────────────────────────────
def extract_from_dom(soup: BeautifulSoup) -> dict:
    """
    __NEXT_DATA__ 에서 데이터를 찾지 못한 항목을
    렌더링된 DOM에서 CSS 선택자로 보완합니다.
    네이버 스마트스토어의 실제 클래스명 패턴을 사용합니다.
    """
    result = {"제품명": "", "판매가격": "", "스펙": {}, "리뷰": []}

    # ── 제품명 ──
    name_selectors = [
        "h3._22kNQuEXmb",          # 브랜드스토어 구버전
        "._1eddO7u4UC",             # 스마트스토어
        "[class*='productTitle']",
        "[class*='product_title']",
        "[class*='ProductName']",
        "h2.product_title",
        "h3",
    ]
    for sel in name_selectors:
        el = soup.select_one(sel)
        if el and el.get_text(strip=True):
            result["제품명"] = el.get_text(strip=True)
            log.info(f"제품명 (DOM): {result['제품명'][:50]}")
            break

    # ── 가격 ──
    price_selectors = [
        "._1LY7DqCnwR",            # 네이버 스마트스토어 할인가
        "[class*='salePrice']",
        "[class*='sale_price']",
        "[class*='Price'] strong",
        "[class*='price'] em",
        ".price_area .price",
    ]
    for sel in price_selectors:
        el = soup.select_one(sel)
        if el:
            txt = el.get_text(strip=True)
            digits = "".join(c for c in txt if c.isdigit())
            if digits:
                result["판매가격"] = f"{int(digits):,}원"
                log.info(f"가격 (DOM): {result['판매가격']}")
                break

    # ── 스펙표 ──
    # 네이버는 <table> 또는 definition list 형태로 스펙을 표시
    spec_table_selectors = [
        "table[class*='spec']",
        "table[class*='Spec']",
        "table[class*='attribute']",
        ".product_detail table",
        "[class*='ProductSpec'] table",
        "table",                    # 마지막 fallback
    ]
    for sel in spec_table_selectors:
        tables = soup.select(sel)
        for table in tables:
            for row in table.select("tr"):
                th = row.select_one("th")
                td = row.select_one("td")
                if th and td:
                    k = th.get_text(strip=True)
                    v = td.get_text(strip=True)
                    if k and v and len(k) < 40:
                        result["스펙"][k] = v
        if result["스펙"]:
            log.info(f"스펙 {len(result['스펙'])}개 추출 (DOM table)")
            break

    # dl/dt/dd 구조
    if not result["스펙"]:
        for dl in soup.select("[class*='spec'] dl, [class*='Spec'] dl, dl"):
            for dt, dd in zip(dl.select("dt"), dl.select("dd")):
                k = dt.get_text(strip=True)
                v = dd.get_text(strip=True)
                if k and v and len(k) < 40:
                    result["스펙"][k] = v
            if result["스펙"]:
                log.info(f"스펙 {len(result['스펙'])}개 추출 (DOM dl/dt/dd)")
                break

    # ── 베스트 리뷰 ──
    review_selectors = [
        "[class*='reviewItem']",
        "[class*='review_item']",
        "[class*='ReviewItem']",
        ".review li",
    ]
    for sel in review_selectors:
        items = soup.select(sel)
        for item in items[:3]:
            txt = item.get_text(separator=" ", strip=True)
            if len(txt) > 15:
                result["리뷰"].append({"내용": txt[:300]})
        if result["리뷰"]:
            break

    if not result["리뷰"]:
        result["리뷰"] = [{"안내": "리뷰는 별도 API로 로딩됩니다. 로그인 후 크롤링 필요."}]

    return result


# ──────────────────────────────────────────────
# 데이터 병합 (NEXT_DATA 우선, DOM으로 보완)
# ──────────────────────────────────────────────
def merge_data(from_next: dict, from_dom: dict) -> dict:
    """NEXT_DATA 결과를 기본으로, 빈 필드는 DOM 결과로 채웁니다."""
    merged = dict(from_next)

    if not merged.get("제품명") and from_dom.get("제품명"):
        merged["제품명"] = from_dom["제품명"]
    if not merged.get("판매가격") and from_dom.get("판매가격"):
        merged["판매가격"] = from_dom["판매가격"]
    if not merged.get("스펙") and from_dom.get("스펙"):
        merged["스펙"] = from_dom["스펙"]

    # 리뷰는 DOM에서만 추출
    merged["베스트리뷰"] = from_dom.get("리뷰", [])

    return merged


# ──────────────────────────────────────────────
# JSON 저장
# ──────────────────────────────────────────────
def save_to_json(data: dict, filepath: str) -> None:
    Path(filepath).write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info(f"저장 완료 → {filepath}")


# ──────────────────────────────────────────────
# 메인
# ──────────────────────────────────────────────
async def main():
    log.info("=" * 55)
    log.info("  네이버 브랜드스토어 제품 스펙 크롤러")
    log.info(f"  URL: {TARGET_URL[:60]}...")
    log.info("=" * 55)

    # 1. Playwright로 완전 렌더링
    html, soup = await get_rendered_page(TARGET_URL)
    if soup is None:
        log.error("페이지 로딩 실패. 종료합니다.")
        return

    # 2. __NEXT_DATA__ JSON 우선 파싱
    next_data = parse_next_data(soup)
    from_next = extract_from_next_data(next_data)

    # 3. 추가로 인라인 SSR 스크립트 탐색
    if html and not from_next.get("제품명"):
        ssr = parse_ssr_scripts(html)
        if ssr:
            from_next_ssr = extract_from_next_data({"props": {"pageProps": ssr}})
            for k, v in from_next_ssr.items():
                if v and not from_next.get(k):
                    from_next[k] = v

    # 4. DOM fallback
    from_dom = extract_from_dom(soup)

    # 5. 병합
    product = merge_data(from_next, from_dom)
    product.update({
        "수집_일시": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "URL": TARGET_URL,
        "크롤러": "Playwright + NEXT_DATA",
    })

    # ── 결과 출력 ──
    print("\n" + "=" * 55)
    print("  수집 결과")
    print("=" * 55)
    print(f"  제품명   : {product.get('제품명', '—')}")
    print(f"  판매가격 : {product.get('판매가격', '—')}")
    spec_keys = list(product.get("스펙", {}).keys())
    print(f"  스펙 항목: {spec_keys[:8]}")
    if product.get("제품설명"):
        print(f"  설명(일부): {product['제품설명'][:80]}...")
    print("=" * 55 + "\n")

    # 수집 결과가 모두 비어있으면 경고
    if not product.get("제품명") and not product.get("스펙"):
        log.warning("=" * 55)
        log.warning("데이터를 수집하지 못했습니다!")
        log.warning("아래를 확인하세요:")
        log.warning("  1. Playwright 설치: pip install playwright && playwright install chromium")
        log.warning("  2. headless=True → headless=False 로 변경 후 직접 확인")
        log.warning("  3. 네이버 로그인이 필요한 페이지인지 확인")
        log.warning("=" * 55)

    save_to_json(product, OUTPUT_FILE)
    log.info("완료!")


if __name__ == "__main__":
    asyncio.run(main())
