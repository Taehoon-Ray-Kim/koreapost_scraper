import re
import time
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup
import pandas as pd
import streamlit as st

# ==========================================
# 페이지 기본 설정 (모바일 친화적 레이아웃)
# ==========================================
st.set_page_config(
    page_title="코포 이사 매물 수집기",
    page_icon="🚚",
    layout="wide",
)

BASE_URL = "https://www.nzkoreapost.com/bbs/board.php"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.nzkoreapost.com/",
}


def parse_post_date(text):
    now = datetime.now()
    match = re.search(r"(202\d)[.-](\d{2})[.-](\d{2})", text)
    if match:
        year, month, day = map(int, match.groups())
        return datetime(year, month, day)

    rel_day = re.search(r"(\d+)\s*일\s*전", text)
    if rel_day:
        return (now - timedelta(days=int(rel_day.group(1)))).replace(hour=0, minute=0, second=0, microsecond=0)

    if re.search(r"\d+\s*(?:시간|분)\s*전", text):
        return now.replace(hour=0, minute=0, second=0, microsecond=0)

    return None


def extract_info(text):
    prices = re.findall(r"(?:\$\s?\d+(?:,\d{3})*|\d+(?:,\d{3})*\s?불)", text)
    price_str = ", ".join(dict.fromkeys(prices)) if prices else "본문 확인"

    pickup_dates = re.findall(r"(?:\d{1,2}/\d{1,2}\s*[~-]\s*\d{1,2}/\d{1,2}|\d{1,2}월\s*\d{1,2}일)", text)
    pickup_str = ", ".join(dict.fromkeys(pickup_dates)) if pickup_dates else "-"

    phones = re.findall(r"02\d[\s-]?\d{3,4}[\s-]?\d{3,4}", text)
    phone_str = ", ".join(dict.fromkeys(phones)) if phones else "-"

    kakao_links = re.findall(r"https?://open\.kakao\.com/o/[A-Za-z0-9]+", text)
    kakao_ids = re.findall(r"(?:카톡|카카오톡)\s*[:：]?\s*([A-Za-z0-9_.-]{4,20})", text)
    kakao_str = ", ".join(dict.fromkeys(kakao_links + kakao_ids)) if (kakao_links or kakao_ids) else "-"

    status = "예약중" if "예약" in text else "판매중"
    return price_str, pickup_str, phone_str, kakao_str, status


def fetch_post_detail(wr_id):
    params = {"bo_table": "market_buynsell", "wr_id": wr_id}
    res = requests.get(BASE_URL, params=params, headers=HEADERS, timeout=10)
    res.encoding = "utf-8"
    soup = BeautifulSoup(res.text, "html.parser")

    body_text = ""
    for selector in ["#bo_v_con", ".view-content", "#bo_v_atc"]:
        content_div = soup.select_one(selector)
        if content_div:
            body_text = content_div.get_text(separator="\n", strip=True)
            break

    top_area = soup.get_text(" ", strip=True)[:1200]
    post_date = parse_post_date(top_area)

    clean_body = re.sub(r"\n{2,}", "\n", body_text).strip()
    return clean_body, post_date


@st.cache_data(ttl=600, show_spinner=False)
def run_scraper(keywords, days_limit, max_pages):
    items = []
    seen_global = set()
    cutoff_date = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_limit)

    progress_bar = st.progress(0, text="코포 벼룩시장 검색 준비 중...")
    total_steps = len(keywords) * max_pages
    step = 0

    for keyword in keywords:
        for page in range(1, max_pages + 1):
            step += 1
            progress_bar.progress(step / total_steps, text=f"🔍 '{keyword}' 검색 중 ({page}/{max_pages} 페이지)...")

            params = {
                "bo_table": "market_buynsell",
                "sfl": "wr_subject",
                "stx": keyword,
                "sop": "and",
                "page": page,
            }
            try:
                res = requests.get(BASE_URL, params=params, headers=HEADERS, timeout=10)
                res.encoding = "utf-8"
            except Exception:
                continue

            soup = BeautifulSoup(res.text, "html.parser")
            links = soup.find_all("a", href=re.compile(r"market_buynsell.*wr_id=\d+"))

            for a_tag in links:
                href = a_tag.get("href", "")
                match = re.search(r"wr_id=(\d+)", href)
                if not match:
                    continue

                wr_id = match.group(1)
                if int(wr_id) < 900000 or wr_id in seen_global:
                    continue

                title = a_tag.get_text(strip=True)
                if not title or len(title) < 2 or title == "더보기":
                    continue

                seen_global.add(wr_id)

                if any(done in title for done in ["판매완료", "거래완료", "[완료]", "(완료)"]):
                    continue

                time.sleep(0.5)
                try:
                    body, post_date = fetch_post_detail(wr_id)
                except Exception:
                    continue

                if post_date and post_date < cutoff_date:
                    continue

                date_str = post_date.strftime("%Y-%m-%d") if post_date else "확인필요"
                price_str, pickup_str, phone_str, kakao_str, status = extract_info(title + "\n" + body)
                full_url = f"{BASE_URL}?bo_table=market_buynsell&wr_id={wr_id}"
                summary = body.replace("\n", " / ")[:220] if body else "(본문 링크 확인)"

                items.append(
                    {
                        "작성일": date_str,
                        "키워드": keyword,
                        "상태": status,
                        "제목": title,
                        "가격": price_str,
                        "픽업일정": pickup_str,
                        "연락처": phone_str,
                        "카톡": kakao_str,
                        "본문요약": summary,
                        "링크": full_url,
                        "글번호": wr_id,
                    }
                )

    progress_bar.empty()
    return pd.DataFrame(items)


# ==========================================
# UI 구성
# ==========================================
st.title("🚚 코포 이사 가구·가전 수집기")
st.caption("뉴질랜드 코리아포스트 벼룩시장 실시간 매물 검색 및 정리")

with st.expander("⚙️ 검색 조건 설정 (클릭해서 열기/닫기)", expanded=True):
    default_kw = ["세탁기", "건조기", "드라이어", "냉장고", "식탁", "청소기", "전자레인지", "귀국"]
    selected_kw = st.multiselect(
        "검색 키워드",
        options=["세탁기", "건조기", "드라이어", "냉장고", "식탁", "청소기", "전자레인지", "귀국", "소파", "책상"],
        default=default_kw,
    )
    col1, col2 = st.columns(2)
    with col1:
        days_limit = st.slider("최근 며칠 이내 글", min_value=1, max_value=30, value=7)
    with col2:
        max_pages = st.selectbox("키워드당 탐색 페이지", options=[1, 2, 3], index=0)

    col_btn1, col_btn2 = st.columns(2)
    with col_btn1:
        run_btn = st.button("🔍 매물 수집 실행", type="primary", use_container_width=True)
    with col_btn2:
        if st.button("🔄 캐시 비우고 새로고침", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

if run_btn:
    if not selected_kw:
        st.warning("최소 1개 이상의 키워드를 선택해 주세요.")
    else:
        df = run_scraper(tuple(selected_kw), days_limit, max_pages)
        st.session_state["df"] = df

if "df" in st.session_state and not st.session_state["df"].empty:
    df = st.session_state["df"]

    st.divider()
    f_col1, f_col2, f_col3 = st.columns([2, 2, 1])
    with f_col1:
        region_query = st.text_input("📍 동네 / 단어 필터 (예: Forrest Hill, Albany, 알바니, 시티)", "")
    with f_col2:
        kw_filter = st.selectbox("📦 품목 필터", ["전체"] + list(df["키워드"].unique()))
    with f_col3:
        hide_reserved = st.checkbox("예약중 제외", value=True)

    filtered = df.copy()
    if kw_filter != "전체":
        filtered = filtered[filtered["키워드"] == kw_filter]
    if hide_reserved:
        filtered = filtered[filtered["상태"] != "예약중"]
    if region_query.strip():
        q = region_query.strip().lower()
        filtered = filtered[
            filtered["제목"].str.lower().str.contains(q, na=False)
            | filtered["본문요약"].str.lower().str.contains(q, na=False)
        ]

    st.success(f"총 **{len(filtered)}개**의 매물이 검색되었습니다.")

    view_mode = st.radio("보기 방식", ["📱 모바일 카드 보기", "📊 표(Table)로 보기"], horizontal=True)

    if view_mode == "📱 모바일 카드 보기":
        for _, row in filtered.iterrows():
            with st.container(border=True):
                badge = "🔴 예약중" if row["상태"] == "예약중" else "🟢 판매중"
                st.markdown(f"**[{row['키워드']}] {row['제목']}** ({badge})")
                st.markdown(f"💰 **가격:** {row['가격']} &nbsp;|&nbsp; 📅 **작성일:** {row['작성일']}")
                if row["연락처"] != "-" or row["카톡"] != "-":
                    st.markdown(f"📞 **연락처:** `{row['연락처']}` &nbsp;|&nbsp; 💬 **카톡:** `{row['카톡']}`")
                st.caption(row["본문요약"])
                st.link_button("🔗 코포 원문 및 사진 보기", row["링크"], use_container_width=True)
    else:
        st.dataframe(
            filtered,
            column_config={
                "링크": st.column_config.LinkColumn("원문 링크", display_text="열기"),
            },
            hide_index=True,
            use_container_width=True,
        )

    csv_data = filtered.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
    st.download_button(
        label="📥 CSV 파일로 다운로드",
        data=csv_data,
        file_name=f"koreapost_{datetime.now().strftime('%Y%m%d')}.csv",
        mime="text/csv",
    )
elif "df" in st.session_state:
    st.info("조건에 맞는 새 매물이 없습니다.")
