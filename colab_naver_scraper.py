# ============================================================
# 셀 1 ─ 패키지 설치 (최초 1회만 실행)
# ============================================================
!pip install -q playwright beautifulsoup4 lxml nest_asyncio
!playwright install chromium --with-deps


# ============================================================
# 셀 2 ─ 라이브러리 불러오기
# ============================================================
import re, json, asyncio
from datetime import datetime
from pathlib import Path
from bs4 import BeautifulSoup
import nest_asyncio
nest_asyncio.apply()   # Colab 이벤트 루프 충돌 방지


# ============================================================
# 셀 3 ─ ★ 크롤링할 URL 입력 ★
# ============================================================
TARGET_URL = (
    "https://brand.naver.com/petromall/products/4597879742"
    "?NaPm=ct%3Dmmzdrq7j%7Cci%3Daffiliate%7Ctr%3Daff"
    "%7Ctrx%3D932816604196128"
    "%7Chk%3D164e56af4d589031bd592aad066767e9f32da00f"
)
OUTPUT_FILE = f"naver_product_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
print("타겟 URL:", TARGET_URL)


# ============================================================
# 셀 4 ─ 브라우저로 페이지 가져오기
# ============================================================
async def get_page(url):
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        print("🌐 브라우저 실행 중...")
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
            extra_http_headers={"Accept-Language": "ko-KR,ko;q=0.9"},
        )
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        page = await context.new_page()
        print("📄 페이지 로딩 중... (최대 45초)")
        await page.goto(url, wait_until="networkidle", timeout=45000)

        # 제품 정보 로딩 대기
        try:
            await page.wait_for_selector("h3, h2, [class*='product']", timeout=15000)
        except:
            await asyncio.sleep(3)

        # 스크롤로 스펙 lazy-load 유발
        print("📜 스크롤 중...")
        for _ in range(5):
            await page.evaluate("window.scrollBy(0, window.innerHeight * 0.8)")
            await asyncio.sleep(0.8)

        html = await page.content()
        await browser.close()
        print(f"✅ HTML 수집 완료 ({len(html):,} bytes)")
        return html

html = asyncio.run(get_page(TARGET_URL))
soup = BeautifulSoup(html, "lxml")


# ============================================================
# 셀 5 ─ 데이터 추출
# ============================================================
def _deep_get(obj, path):
    for key in path:
        if obj is None: return None
        if isinstance(obj, dict): obj = obj.get(key)
        elif isinstance(obj, list) and isinstance(key, int):
            obj = obj[key] if key < len(obj) else None
        else: return None
    return obj

def extract_from_next_data(soup):
    """Next.js 내장 JSON(__NEXT_DATA__)에서 제품 정보 추출"""
    result = {"제품명": "", "판매가격": "", "스펙": {}, "제품설명": ""}
    script = soup.find("script", id="__NEXT_DATA__")
    if not script:
        print("⚠️ __NEXT_DATA__ 없음 → DOM fallback 사용")
        return result

    data = json.loads(script.string)
    pp = data.get("props", {}).get("pageProps", {})

    for path in [["product","name"], ["product","productName"],
                 ["initialState","product","A","productName"]]:
        v = _deep_get(pp, path)
        if v and isinstance(v, str):
            result["제품명"] = v.strip(); break

    for path in [["product","salePrice"], ["product","price"],
                 ["initialState","product","A","salePrice"]]:
        v = _deep_get(pp, path)
        if v and str(v).isdigit():
            result["판매가격"] = f"{int(v):,}원"; break

    for path in [["product","productAttributes"], ["product","attributes"],
                 ["initialState","product","A","productAttributes"]]:
        attrs = _deep_get(pp, path)
        if isinstance(attrs, list):
            for a in attrs:
                k = a.get("attributeTypeName") or a.get("name","")
                v = a.get("attributeValueName") or a.get("value","")
                if k and v: result["스펙"][k] = v
            if result["스펙"]: break

    for path in [["product","detailContent"], ["product","productSummary"],
                 ["initialState","product","A","detailContent"]]:
        v = _deep_get(pp, path)
        if v and isinstance(v, str) and len(v) > 20:
            clean = re.sub(r"<[^>]+>", " ", v)
            clean = re.sub(r"\s+", " ", clean).strip()
            result["제품설명"] = clean[:500] + ("..." if len(clean) > 500 else "")
            break

    return result

def extract_from_dom(soup):
    """DOM CSS 선택자로 빠진 정보 보완"""
    result = {"제품명": "", "판매가격": "", "스펙": {}, "리뷰": []}

    for sel in ["h3._22kNQuEXmb", "._1eddO7u4UC",
                "[class*='productTitle']", "[class*='ProductName']", "h3"]:
        el = soup.select_one(sel)
        if el and el.get_text(strip=True):
            result["제품명"] = el.get_text(strip=True); break

    for sel in ["._1LY7DqCnwR", "[class*='salePrice']",
                "[class*='Price'] strong", "[class*='price'] em"]:
        el = soup.select_one(sel)
        if el:
            digits = "".join(c for c in el.get_text() if c.isdigit())
            if digits: result["판매가격"] = f"{int(digits):,}원"; break

    for table in soup.select("table"):
        for row in table.select("tr"):
            th, td = row.select_one("th"), row.select_one("td")
            if th and td:
                k, v = th.get_text(strip=True), td.get_text(strip=True)
                if k and v and len(k) < 40: result["스펙"][k] = v
        if result["스펙"]: break

    for sel in ["[class*='reviewItem']", "[class*='ReviewItem']", ".review li"]:
        for item in soup.select(sel)[:3]:
            txt = item.get_text(separator=" ", strip=True)
            if len(txt) > 15: result["리뷰"].append({"내용": txt[:300]})
        if result["리뷰"]: break

    return result

# 추출 실행
from_next = extract_from_next_data(soup)
from_dom  = extract_from_dom(soup)

# 병합 (NEXT_DATA 우선, 빈 곳은 DOM으로 채움)
product = dict(from_next)
if not product["제품명"]:    product["제품명"]    = from_dom["제품명"]
if not product["판매가격"]:  product["판매가격"]  = from_dom["판매가격"]
if not product["스펙"]:      product["스펙"]      = from_dom["스펙"]
product["베스트리뷰"] = from_dom.get("리뷰", [])
product["수집_일시"]  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
product["URL"]        = TARGET_URL


# ============================================================
# 셀 6 ─ 결과 확인
# ============================================================
print("\n" + "="*50)
print("  수집 결과")
print("="*50)
print(f"  제품명   : {product['제품명'] or '❌ 미수집'}")
print(f"  판매가격 : {product['판매가격'] or '❌ 미수집'}")
print(f"  스펙 항목: {list(product['스펙'].keys())[:6]}")
print(f"  설명(앞부분): {product.get('제품설명','')[:60]}...")
print("="*50)


# ============================================================
# 셀 7 ─ JSON 저장 + Colab에서 파일 다운로드
# ============================================================
Path(OUTPUT_FILE).write_text(
    json.dumps(product, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(f"✅ 저장 완료: {OUTPUT_FILE}")

# Colab 파일 다운로드 (로컬 PC로 저장)
from google.colab import files
files.download(OUTPUT_FILE)
