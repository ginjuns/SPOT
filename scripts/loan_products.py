"""서민 대출 상품 (서민금융진흥원_대출상품한눈에 정보 서비스, 공공데이터포털 API, 무료).

햇살론, 미소금융, 근로복지공단 생활안정자금, 지역 신용보증재단 대출처럼 정부·공공기관·지자체·재단이 운영하는
서민 대출 318개 (2026-11-29). 정부24에 같은 이름이 있는 것은 뺀다. 인증키는 DATA_GO_KR_API_KEY 그대로다.
지원금이 아니라 **갚아야 하는 돈**이라서 source 를 "대출 상품"으로 두어 카드·상세·AI 답변에서 구분한다.

  - 주소: https://apis.data.go.kr/B553701/LoanProductSearchingInfo/LoanProductSearchingInfo/getLoanProductSearchingInfo
    (포털 문서에는 앞부분만 적혀 있다. 2026-11-29 실제 호출로 확인. 응답은 XML)
  - 연 1회 갱신되는 자료라 한 번에 다 받는다 (500건씩 1번).
"""
import re
import xml.etree.ElementTree as ET
from datetime import date

import httpx

from scripts.private_data import base_row, make_id

URL = ("https://apis.data.go.kr/B553701/LoanProductSearchingInfo/LoanProductSearchingInfo/"
       "getLoanProductSearchingInfo")
SOURCE = "대출 상품"
# 용도가 이것뿐이면 기업·가게 운영에 쓰는 대출이다 (for_person = False). 생계·주거·학자금이 섞여 있으면 개인도 쓴다
BUSINESS_USES = {"운영", "시설", "운전", "창업", "운영·시설"}
BUSINESS_WHO = {"소상공인", "중소기업", "소기업", "사업자", "중소기업 및 소상공인", "사회적경제기업", "중견기업", "기업"}
# 용도 → 정부24 분야
USE_CATEGORY = [("주거", "주거·자립"), ("학자금", "보육·교육"), ("창업", "고용·창업"), ("운영", "고용·창업"),
                ("운전", "고용·창업"), ("시설", "고용·창업")]
# 거주지역 칸의 줄임말 → 시·도 이름 앞부분 (regions.csv 의 시·도 이름에서 찾는다)
AREA = {"서울": "서울", "부산": "부산", "대구": "대구", "인천": "인천", "광주": "광주광역시", "대전": "대전",
        "울산": "울산", "세종": "세종", "경기": "경기", "강원": "강원", "충북": "충청북", "충남": "충청남",
        "전북": "전북", "전남": "전남", "경북": "경상북", "경남": "경상남", "제주": "제주"}
EMPTY = {"", "-", "없음", "무관", "0"}


def fetch(key):
    """전체 상품을 받는다."""
    items, page = [], 1
    while True:
        r = httpx.get(URL, params={"serviceKey": key, "pageNo": page, "numOfRows": 500}, timeout=60)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        got = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
        items += got
        total = int(root.findtext(".//totalCount") or 0)
        print(f"  대출 상품: {len(items)}/{total}")
        if len(items) >= total or not got:
            return {"fetched_at": date.today().isoformat(), "data": items}
        page += 1


def _v(value):
    value = (value or "").strip()
    return None if value in EMPTY else value


def _norm(name):
    return re.sub(r"[^가-힣A-Za-z0-9]", "", name or "")


def in_gov24(name, gov_names):
    """정부24에 같은 상품이 있는지. 이름이 같거나, 대출 이름이 정부24 이름 안에 통째로 들어 있으면 같다고 본다
    ("햇살론유스", "버팀목전세자금" ↔ "버팀목전세자금대출").
    반대(정부24 이름이 대출 이름 안에 있음)는 보지 않는다. 정부24에 "소상공인 지원", "중소기업 육성자금 지원"처럼
    일반적인 이름이 많아서 "서울시 중소기업 육성자금 지원(…)", "울산광역시 남구 소상공인 경영안정자금" 같은
    다른 지역의 다른 상품이 107개나 빠졌다 (2026-11-29)."""
    mine = _norm(name)
    return any(mine == g or (len(mine) >= 4 and mine in g) for g in gov_names)


def region(area, resolver):
    """거주지역 칸 → region_code. "전국"·빈 값은 전국(None), 여러 시·도이거나 못 찾으면 UNKNOWN."""
    area = (area or "").strip()
    if area in ("", "-", "전국"):
        return None
    head = AREA.get(area)
    if head:
        found = [code for name, code in resolver.sido.items() if name.startswith(head)]
        if len(found) == 1:
            return found[0]
        if head == "전남" or head == "광주광역시":   # 전남광주통합특별시
            found = [code for name, code in resolver.sido.items() if name.startswith("전남광주")]
            if found:
                return found[0]
    return "UNKNOWN"


def for_person(use, who):
    """개인이 쓰는 대출인지. 용도가 운영·시설·창업뿐이면 기업·가게용, 용도가 없으면 대상으로 본다."""
    uses = {u.strip() for u in re.split(r"[,/]", use or "") if _v(u)}
    if uses:
        return not uses <= BUSINESS_USES
    return not who or any(w not in BUSINESS_WHO for w in who)


def category(use):
    return next((c for word, c in USE_CATEGORY if word in (use or "")), "생활안정")


def money(limit):
    """대출 한도 칸(만원) → "2,000만 원". 숫자가 아니면 그대로."""
    limit = _v(limit)
    if limit and limit.isdigit():
        n = int(limit)
        return f"{n // 10000}억 원" if n >= 10000 and n % 10000 == 0 else f"{n:,}만 원"
    return limit


def rows(data, resolver, gov_names, collected_at, age_from_text):
    gov = {_norm(n) for n in gov_names}
    out, seen = [], set()
    for d in data:
        name, agency = _v(d.get("finprdnm")), _v(d.get("ofrinstnm"))
        if not name or in_gov24(name, gov):
            continue
        pid = make_id("LOAN", agency, name)
        if pid in seen:
            continue
        seen.add(pid)
        who = [t.strip() for t in re.split(r"[,/]", d.get("tgtFltr") or d.get("trgt") or "") if t.strip()]
        limit, rate = money(d.get("lnlmt")), _v(d.get("irt"))
        if rate and rate[-1].isdigit():   # "~19.99" → "~19.99%"
            rate += "%"
        kind = _v(d.get("irtCtg"))
        lines = [
            f"대출 한도: 최대 {limit}" if limit else None,
            f"금리: {rate}" + (f" ({kind})" if kind else "") if rate else None,
            f"대출 기간: {_v(d.get('maxtotlntrm'))}년" if _v(d.get("maxtotlntrm")) else None,
            f"갚는 방법: {_v(d.get('rdptmthd'))}" if _v(d.get("rdptmthd")) else None,
            f"쓸 곳: {_v(d.get('usge'))}" if _v(d.get("usge")) else None,
            _v(d.get("etcrefsbjc")),
        ]
        target = "\n".join(t for t in (
            f"대상: {_v(d.get('trgt'))}" if _v(d.get("trgt")) else None,
            _v(d.get("suprtgtdtlcond")),
            f"나이: {_v(d.get('age'))}" if _v(d.get("age")) else None,
            f"소득: {_v(d.get('incm'))}" if _v(d.get("incm")) else None,
            f"집: {_v(d.get('housholdcnt'))}" if _v(d.get("housholdcnt")) else None,
        ) if t) or None
        criteria = "\n".join(t for t in (
            f"신용: {_v(d.get('crdtsc'))}" if _v(d.get("crdtsc")) else None,
            f"우대 조건: {_v(d.get('prftaddirtcond'))}" if _v(d.get("prftaddirtcond")) else None,
            f"보증: {_v(d.get('grninst'))}" if _v(d.get("grninst")) else None,
        ) if t) or None
        row = base_row(
            id=pid, name=name, agency=agency, source=SOURCE, category=category(d.get("usge")),
            # 카드 한 줄 요약: 빌리는 돈이라는 것과 한도·금리를 먼저 보인다
            summary=" · ".join(t for t in ("빌리는 돈(대출)", f"최대 {limit}" if limit else None,
                                           f"금리 {rate}" if rate else None) if t),
            target=target, criteria=criteria, content="\n".join(t for t in lines if t) or None,
            how_to_apply=_v(d.get("jnmthd")),
            # 취급기관 상세에 취급기관 이름이 다시 들어 있는 경우가 많다 ("한국주택금융공사, 취급은행" + 같은 말)
            apply_place=_v(d.get("hdlinstdtlvw")) or _v(d.get("hdlinst")),
            apply_period={"상시": "상시신청"}.get(_v(d.get("prdoprprid")), _v(d.get("prdoprprid"))),
            contact=_v(d.get("cnpl")) or _v(d.get("rfrccnpl")),
            url=_v(d.get("rltsite")) if (_v(d.get("rltsite")) or "").startswith("http") else None,
            region_code=region(d.get("rsdAreaPamtEqltIstm"), resolver),
            has_income_rule=bool(_v(d.get("incm"))),
            for_person=for_person(d.get("usge"), who),
            collected_at=collected_at,
        )
        row["age_min"], row["age_max"] = age_from_text(name, _v(d.get("age")) or "")
        ages = ["youth", "middle", "elder"]
        if "청년" in name or (row["age_max"] is not None and row["age_max"] <= 39):
            ages = ["youth", "middle"] if (row["age_max"] or 34) > 34 else ["youth"]
        special = ["defector"] if "북한이탈" in name else ["disabled"] if "장애인" in name else []
        # 일상 표현은 용도별로만 붙인다. 모든 대출에 같은 말("급하게 돈이 필요해요")을 붙였더니
        # 생활비 질문에 집 사는 대출(보금자리론)이 먼저 나왔다 (2026-11-29)
        words = {"주거": "전세 보증금 빌리기 집 구할 돈 빌리기", "학자금": "학비 빌리기 등록금 대출",
                 "생계": "생활비 빌리기 급하게 돈이 필요해요 싼 이자로 돈 빌리기",
                 "창업": "가게 차릴 돈 빌리기", "운영": "가게 운영 자금 빌리기", "운전": "가게 운영 자금 빌리기"}
        row["_rule_tags"] = (ages, special, " ".join(
            dict.fromkeys(w for k, w in words.items() if k in (d.get("usge") or ""))) or None)
        out.append(row)
    return out
