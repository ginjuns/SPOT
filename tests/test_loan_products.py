"""서민 대출 상품 정리 (scripts/loan_products.py) 테스트. 인터넷·DB 없이 돈다."""
import csv

from app.services import answerer
from scripts import ingest, loan_products


def resolver():
    with open(ingest.config.DATA_DIR / "regions.csv", encoding="utf-8", newline="") as f:
        return ingest.RegionResolver(list(csv.DictReader(f)))


def item(**kw):
    row = {"finprdnm": "사잇돌Ⅱ대출_대환형", "ofrinstnm": "SGI서울보증", "lnlmt": "2000", "irtCtg": "변동금리",
           "irt": "~19.99", "maxtotlntrm": "5", "rdptmthd": "원(리)금균등분할상환", "usge": "생계",
           "trgt": "근로자, 사업자, 연금소득자", "tgtFltr": "근로자, 사업자, 연금소득자", "rsdAreaPamtEqltIstm": "전국",
           "suprtgtdtlcond": "중저신용 거래자", "age": "없음", "incm": "없음", "crdtsc": "없음",
           "jnmthd": "취급 금융기관 방문", "hdlinst": "저축은행", "hdlinstdtlvw": "취급 저축은행(신한, 하나)",
           "cnpl": "서민금융콜센터 1397", "rltsite": "https://www.fsb.or.kr", "prdoprprid": "상시"}
    row.update(kw)
    return row


def make(*items, gov=()):
    return loan_products.rows(list(items), resolver(), list(gov), "2026-11-29", ingest.age_from_text)


def test_row():
    [row] = make(item())
    assert row["id"].startswith("LOAN") and row["source"] == "대출 상품"
    assert row["summary"] == "빌리는 돈(대출) · 최대 2,000만 원 · 금리 ~19.99%"
    assert "대출 한도: 최대 2,000만 원" in row["content"] and "금리: ~19.99% (변동금리)" in row["content"]
    assert row["apply_period"] == "상시신청" and row["region_code"] is None and row["for_person"]
    assert row["apply_place"] == "취급 저축은행(신한, 하나)" and not row["has_income_rule"]
    assert row["category"] == "생활안정"


def test_same_as_gov24_is_skipped_but_not_general_names():
    rows = make(item(finprdnm="버팀목전세자금"),                                  # 정부24 "버팀목전세자금대출" 안에 있다
                item(finprdnm="서울시 중소기업 육성자금 지원(운전_긴급자영업자금)"),  # 일반적인 이름이 들어 있을 뿐이다
                gov=["버팀목전세자금대출", "중소기업 육성자금 지원"])
    assert [r["name"] for r in rows] == ["서울시 중소기업 육성자금 지원(운전_긴급자영업자금)"]


def test_business_loan_and_region():
    [row] = make(item(finprdnm="경기도 중소기업 육성자금", usge="운영·시설", tgtFltr="중소기업",
                      rsdAreaPamtEqltIstm="경기", lnlmt="50000"))
    assert not row["for_person"] and row["category"] == "고용·창업"
    assert row["region_code"] == resolver().sido["경기도"] and "최대 5억 원" in row["summary"]


def test_answer_marks_loans():
    assert "갚아야" in answerer._source_note("대출 상품")
    assert answerer._source_note("민간 지원") == " (민간 지원, 정부 지원 아님)"
    assert answerer._source_note(None) == ""
