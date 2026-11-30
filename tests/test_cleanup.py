"""수집 뒤 정리 단계 테스트: 지역 불명 다시 찾기, 같은 자료 안 중복 빼기, 원문 주소 채우기 (scripts/ingest.py).
인터넷·DB 없이 돈다."""
import csv

from app.services import messenger
from scripts import ingest, youth_policy


def resolver():
    with open(ingest.config.DATA_DIR / "regions.csv", encoding="utf-8", newline="") as f:
        return ingest.RegionResolver(list(csv.DictReader(f)))


def row(**kw):
    base = {"id": "X1", "name": "지원", "agency": None, "source": None, "region_code": None, "target": None,
            "url": None}
    base.update(kw)
    return base


def test_guess_region_from_text():
    r = resolver()
    assert r.guess("울릉장학회 울릉장학금 부모 또는 본인이 울릉도에 거주") == r.sigungu[("경상북도", "울릉군")]
    assert r.guess("재단법인 강서구장학회(서울) 특기장학생") == r.sigungu[("서울특별시", "강서구")]
    assert r.guess("청년정책과 아산시 청년의 날 행사") == r.sigungu[("충청남도", "아산시")]
    # 틀리기 쉬운 것: "광주"만 있으면 어느 광주인지 모른다, 마을 이름 "성동 1~3리"는 서울 성동구가 아니다
    assert r.guess("광주교통공사 도시철도 운임 면제") is None
    assert r.guess("한국중부발전 보령발전본부 웅천읍 성동 1~3리에 거주") is None
    # 대학 이름의 "서울", "전남"은 지역이 아니다
    assert r.guess("서울대학교 전남대학교 재학생") is None


def test_unknown_rows_get_region():
    r = resolver()
    rows = ingest.guess_unknown_regions([row(region_code="UNKNOWN", agency="울릉장학회", target="울릉도에 거주"),
                                         row(id="X2", region_code="UNKNOWN", agency="청년정책과")], r)
    assert rows[0]["region_code"] == r.sigungu[("경상북도", "울릉군")] and rows[1]["region_code"] == "UNKNOWN"


def test_drop_duplicates():
    rows = ingest.drop_duplicates([
        row(id="A", name="2025년 안성시 시민안전보험", agency="경기도 안성시", region_code="12"),
        row(id="B", name="2026년 안성시 시민안전보험", agency="경기도 안성시", region_code="12"),   # 새 연도만
        row(id="C", name="상수도요금 감면", agency="경기도 양평군", region_code="12"),
        row(id="D", name="상수도요금 감면", agency="경기도 양평군 수도사업소", region_code="12"),  # 기관이 달라 둘 다
        row(id="YTH1", name="충남 청년 뮤직 페스타", agency="문화정책과", region_code="25"),
        row(id="YTH2", name="충남 청년 뮤직 페스타", agency="충청남도", region_code="25"),       # 청년정책은 이름·지역만
        row(id="P1", name="장학사업", agency="롯데재단", source="민간 지원"),
        row(id="P2", name="장학사업", agency="귀뚜라미재단", source="민간 지원"),               # 다른 재단의 지원
    ])
    assert sorted(r["id"] for r in rows) == ["B", "C", "D", "P1", "P2", "YTH1"]


def test_missing_url_gets_search_link():
    [filled, kept] = ingest.fill_missing_urls([row(agency="롯데재단", name="장학사업"),
                                               row(id="X2", url="https://www.gov.kr/x")])
    assert filled["url"].startswith(messenger.SEARCH_URL_PREFIX) and "%EB%A1%AF%EB%8D%B0" in filled["url"]
    assert kept["url"] == "https://www.gov.kr/x"
    assert messenger.origin_label(filled["url"]) == "인터넷에서 찾아보기"
    assert messenger.origin_label(kept["url"]) == "원문 보기"


def test_youth_region_from_zip_codes():
    r = resolver()
    cheonan = r.sigungu[("충청남도", "천안시")]
    data = [{"plcyNm": "천안시 청년 지원", "sprvsnInstCdNm": "충청남도 천안시", "zipCd": "44130"},
            {"plcyNm": "청년인턴", "sprvsnInstCdNm": "청년정책과", "rgtrInstCdNm": "청년정책관", "zipCd": "44130"}]
    zip_regions = youth_policy.learn_zip_regions(data, r)
    assert zip_regions == {"44130": cheonan}
    assert youth_policy.region(data[1], r) == "UNKNOWN"
    assert youth_policy.region(data[1], r, zip_regions) == cheonan
