"""온통청년 청년정책 정리 (scripts/youth_policy.py) 테스트. 인터넷·DB 없이 돈다."""
import csv
from datetime import date

from scripts import ingest, local_welfare, youth_policy

TODAY = date(2026, 11, 30)


def resolver():
    with open(ingest.config.DATA_DIR / "regions.csv", encoding="utf-8", newline="") as f:
        return ingest.RegionResolver(list(csv.DictReader(f)))


def item(**kw):
    row = {"plcyNo": "20261126005400214896", "plcyNm": "2026년 화순군 청년·신혼부부 만원임대주택 지원사업",
           "plcyKywdNm": "주거지원", "plcyExplnCn": "월 임대료 1만원에 공급", "lclsfNm": "주거", "mclsfNm": "주택 및 거주지",
           "plcySprtCn": "부영아파트를 월 임대료 1만원에 공급", "sprvsnInstCdNm": "전남광주통합특별시",
           "operInstCdNm": "전남광주통합특별시", "rgtrInstCdNm": "전남광주통합특별시", "rgtrUpInstCdNm": "",
           "rgtrHghrkInstCdNm": "", "aplyPrdSeCd": "0057002", "aplyYmd": "", "plcyAplyMthdCn": "정부24 온라인 신청",
           "srngMthdCn": "추첨", "aplyUrlAddr": "", "sbmsnDcmntCn": "입주신청서", "refUrlAddr1": "https://www.hwasun.go.kr/youth",
           "sprtTrgtMinAge": "18", "sprtTrgtMaxAge": "50", "sprtTrgtAgeLmtYn": "Y", "earnCndSeCd": "0043001",
           "earnMinAmt": "0", "earnMaxAmt": "0", "earnEtcCn": "", "addAplyQlfcCndCn": "", "ptcpPrpTrgtCn": "",
           "inqCnt": "3", "lastMdfcnDt": "2026-11-26 15:38:00"}
    row.update(kw)
    return row


def make(*items, gov=()):
    r = resolver()
    return youth_policy.rows(list(items), r, local_welfare.Matcher(r, list(gov)), "2026-11-30", TODAY)


def test_row():
    [row] = make(item())
    r = resolver()
    assert row["id"] == "YTH20261126005400214896" and row["source"] is None
    assert row["region_code"] == r.sigungu[("전남광주통합특별시", "화순군")]   # 시·도 기관이 낸 화순군 정책
    assert (row["age_min"], row["age_max"]) == (18, 50) and "나이: 만 18세~50세" in row["target"]
    assert row["apply_period"] == "상시신청" and row["url"] == "https://www.hwasun.go.kr/youth"
    assert row["category"] == "주거·자립" and row["_rule_tags"][0] == ["youth", "middle"]


def test_skips():
    rows = make(item(plcyNo="1", plcyNm="제6기 경기도 청년참여기구 모집", mclsfNm="청년참여"),          # 참여 사업
                item(plcyNo="2", plcyNm="청년 월세 지원", aplyPrdSeCd="0057001", aplyYmd="20240101 ~ 20240301"),  # 오래 전 끝남
                item(plcyNo="3", plcyNm="2025년 청년 면접수당", lastMdfcnDt="2025-03-01 00:00:00"),
                item(plcyNo="4", plcyNm="2026년 청년 면접수당", lastMdfcnDt="2026-03-01 00:00:00"),         # 지난해 판은 빼고 이것만
                item(plcyNo="5", plcyNm="청년 자격증 응시료 지원", sprvsnInstCdNm="고용노동부", operInstCdNm="",
                     rgtrInstCdNm="고용노동부"),
                gov=[{"name": "청년 자격증 응시료 지원", "region_code": None}])                         # 정부24에 있음
    assert [r["id"] for r in rows] == ["YTH4"]


def test_status_prefix_is_removed_and_grouped():
    rows = make(item(plcyNo="8", plcyNm="[8월 마감] 2026년 구직청년 자격증 취득 지원", lastMdfcnDt="2026-08-01 00:00:00"),
                item(plcyNo="9", plcyNm="[9월 마감] 2026년 구직청년 자격증 취득 지원", lastMdfcnDt="2026-09-01 00:00:00"))
    assert [(r["id"], r["name"]) for r in rows] == [("YTH9", "2026년 구직청년 자격증 취득 지원")]


def test_period_and_region():
    [ended] = make(item(aplyPrdSeCd="0057001", aplyYmd="20260301 ~ 20260331"))
    assert ended["apply_period"].startswith("지난 모집 2026-03-01 ~ 2026-03-31")
    [national] = make(item(sprvsnInstCdNm="고용노동부", operInstCdNm="", rgtrInstCdNm="고용노동부", plcyNm="청년 면접수당"))
    assert national["region_code"] is None
    [unknown] = make(item(sprvsnInstCdNm="청년정책과", operInstCdNm="", rgtrInstCdNm="청년정책과", plcyNm="청년 면접수당"))
    assert unknown["region_code"] == "UNKNOWN"


def test_zero_age_means_no_limit():
    # "0~0세"로 적힌 정책이 1,040건이다. 그대로 두면 어떤 나이로 찾아도 숨겨진다
    [row] = make(item(sprtTrgtMinAge="0", sprtTrgtMaxAge="0"))
    assert (row["age_min"], row["age_max"]) == (None, None) and "나이" not in row["target"]
    [row] = make(item(sprtTrgtMinAge="19", sprtTrgtMaxAge="0"))
    assert (row["age_min"], row["age_max"]) == (19, None) and "나이: 만 19세~" in row["target"]
