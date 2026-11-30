"""청년정책 (온통청년 청년정책 API, 한국고용정보원, 무료. 키는 YOUTHCENTER_API_KEY).

중앙부처·지자체의 청년 정책 약 4,000건 (2026-11-30). 정부24·지자체 복지와 겹치는 것, 같은 정책의 지난해 판,
위원 모집·행사 같은 참여 사업은 빼고 넣는다. 나라·지자체 정책이라 source 는 NULL 이다 (정부24 정책과 똑같이 다룬다).

  - 주소: https://www.youthcenter.go.kr/go/ythip/getPlcy?apiKeyNm=…&pageNum=1&pageSize=1000&rtnType=json
    (2026-11-30 실제 호출로 확인. pageSize 1000이면 4번에 다 받는다)
  - 받은 것은 data/raw/youth_policy.json 에 둔다.
"""
import re
from datetime import date, timedelta

import httpx

from scripts.private_data import base_row

URL = "https://www.youthcenter.go.kr/go/ythip/getPlcy"
# 온통청년 정책 상세 화면 (기관 주소가 없을 때 원문 링크). TODO(확인): 화면이 스크립트로 그려져서 내용까지는 확인 못 했다
DETAIL_URL = "https://www.youthcenter.go.kr/youthPolicy/ythPlcyTotalSearch/ythPlcyDetail/{}"
PER_PAGE = 1000
# 코드 값 (2026-11-30 실제 값 분포로 판단. TODO(확인): 공식 코드표를 찾지 못했다)
APPLY_PERIOD = "0057001"   # 신청 기간이 정해져 있음 (aplyYmd 에 날짜가 있다)
APPLY_ALWAYS = "0057002"   # 상시
APPLY_CLOSED = "0057003"   # 마감 (예: "입주자 선정 추첨 완료")
INCOME_ANY = "0043001"     # 소득 조건 없음 (0043002 연소득 범위, 0043003 기타 글)
# 지원이 아니라 위원 모집·행사·공간 운영 같은 참여 사업
SKIP_MIDDLE = {"청년참여", "정책인프라구축"}
RECENT_DAYS = 400          # 신청이 끝난 지 이만큼 안이면 "지난 모집"으로 남긴다 (해마다 비슷한 때 다시 모집한다)
LARGE_CATEGORY = [("일자리", "고용·창업"), ("주거", "주거·자립"), ("교육", "보육·교육")]
MIDDLE_CATEGORY = {"건강": "보건·의료", "문화활동": "문화·환경", "문화활동 및 생활지원": "문화·환경", "예술인지원": "문화·환경"}
# 기관 이름에 지역이 없는 중앙부처·전국 공공기관
NATIONAL = re.compile(r"부$|처$|청$|위원회$|^한국|공단$|공사$|진흥원$|재단$|^국립|^국가")


def fetch(key):
    items, page = [], 1
    while True:
        r = httpx.get(URL, params={"apiKeyNm": key, "pageNum": page, "pageSize": PER_PAGE, "rtnType": "json"},
                      timeout=120)
        r.raise_for_status()
        body = r.json()["result"]
        got = body["youthPolicyList"]
        items += got
        total = body["pagging"]["totCount"]
        print(f"  청년정책: {len(items)}/{total}")
        if len(items) >= total or not got:
            return {"fetched_at": date.today().isoformat(), "data": items}
        page += 1


def _v(value):
    value = (value or "").strip()
    return value or None


def _ymd(value):
    value = re.sub(r"\D", "", value or "")
    return f"{value[:4]}-{value[4:6]}-{value[6:8]}" if len(value) == 8 else None


STATUS_PREFIX = re.compile(r"^\s*[\[(][^\])]{0,12}(마감|접수|모집|공개|\d+\s*차)[^\])]{0,6}[\])]\s*")


def clean_name(name):
    """이름 앞의 모집 상태 말머리를 뗀다 ("[9월 마감] 2026년 구직청년 …", "(접수 마감)…"). 신청 기간은 따로 보여 준다.
    "(동구)"처럼 지역을 적은 말머리는 지역을 찾는 데 쓰므로 둔다."""
    return STATUS_PREFIX.sub("", name or "").strip()


def base_name(name):
    """연도·차수를 뗀 이름 ("2026년 청년 월세 지원(2차)" → "청년월세지원"). 해마다 올라오는 같은 정책을 묶는 데 쓴다."""
    name = re.sub(r"^\s*['‘]?\d{2,4}\s*년?\s*(도)?\s*", "", clean_name(name))
    name = re.sub(r"\(\s*\d+\s*차\s*\)|\d+\s*차\b|제\s*\d+\s*기", "", name)
    return re.sub(r"[^가-힣A-Za-z0-9]", "", name)


def zips(item):
    return [z for z in (item.get("zipCd") or "").split(",") if z.strip()]


def learn_zip_regions(data, resolver):
    """법정시군구코드 → 이 프로젝트 지역 코드. 기관 이름으로 시·군·구를 찾은 정책 중 코드가 하나뿐인 것에서 배운다.

    이 프로젝트 지역 코드는 직접 붙인 번호라 법정 코드표와 맞출 수 없다. 대신 같은 자료 안에서 짝을 배운다
    (2026-11-30, 128개 코드). 한 코드가 여러 지역으로 갈리면 쓰지 않는다."""
    seen = {}
    for item in data:
        codes = zips(item)
        if len(codes) != 1:
            continue
        code = region(item, resolver)
        if code and code != "UNKNOWN" and len(code) == 5:
            seen.setdefault(codes[0], set()).add(code)
    return {z: next(iter(c)) for z, c in seen.items() if len(c) == 1}


def region_by_zip(item, zip_regions):
    """법정시군구코드로 찾은 지역. 코드가 다 아는 것이고 한 시·군·구면 그곳, 한 시·도 안이면 그 시·도.
    코드가 많으면(전국에 다 적힌 정책이 많다) 쓰지 않는다."""
    codes = zips(item)
    if not codes or len(codes) > 40 or any(z not in zip_regions for z in codes):
        return None
    found = {zip_regions[z] for z in codes}
    if len(found) == 1:
        return next(iter(found))
    sidos = {c[:2] for c in found}
    return next(iter(sidos)) if len(sidos) == 1 else None


def region(item, resolver, zip_regions=None):
    """기관 이름과 정책 이름으로 지역을 정한다. 전국은 None, 지역 기관인데 어디인지 모르면 UNKNOWN.

    법정시군구코드(zipCd)는 이 프로젝트 지역 코드와 다르고, 지역 정책에도 전국 코드가 다 들어 있는 경우가 많아서 쓰지 않는다.
    """
    names = [_v(item.get(k)) for k in ("sprvsnInstCdNm", "operInstCdNm", "rgtrInstCdNm", "rgtrUpInstCdNm",
                                       "rgtrHghrkInstCdNm")]
    names = [n.replace("광주시청", "경기도 광주시") for n in names if n]   # 옛 광주광역시는 전남광주통합특별시다
    found = [resolver.resolve(n, None) for n in names]
    found = [c for c in found if c and c != "UNKNOWN"]
    if not found:
        if names and all(NATIONAL.search(n.split()[0]) for n in names):
            return None
        # 기관 이름이 "청년정책과"처럼 지역 없이 적혀 있으면 법정시군구코드로 찾는다
        return (region_by_zip(item, zip_regions) if zip_regions else None) or "UNKNOWN"
    code = max(found, key=len)
    if len(code) == 2:   # 시·도 기관이 낸 시·군·구 정책 ("2026년 화순군 … 지원사업", "청년 일자리스테이션 광산")
        title = item.get("plcyNm") or ""
        inside = [(g, c) for (s, g), c in resolver.sigungu.items() if c.startswith(code)
                  and (g in title or (len(g) >= 3 and re.search(g[:-1] + r"(?![가-힣])", title)))]
        if len(inside) == 1:
            return inside[0][1]
    return code


def age_range(item):
    """지원 나이 (최소, 최대). 0 은 "적지 않음"이다.

    나이 제한 있음(Y)인데 "0~0세"로 적힌 정책이 1,040건, "18~0세"가 9건이다. 그대로 저장하면 어떤 나이로
    찾아도 숨겨져서(2026-11-30, 704건) 0 은 제한 없음으로 본다. 70세를 넘는 끝 나이도 제한 없음으로 본다."""
    if item.get("sprtTrgtAgeLmtYn") != "Y":
        return None, None
    low, high = (int(v) if (v or "").isdigit() else 0 for v in (item.get("sprtTrgtMinAge"), item.get("sprtTrgtMaxAge")))
    low = low if 0 < low <= 100 else None
    # "34~99세"처럼 끝을 크게 적은 것은 끝 제한이 없다는 뜻이다 (인천 청년 정책 여러 건)
    high = high if 0 < high <= 70 else None
    if low is not None and high is not None and high < low:
        return None, None
    return low, high


def category(item):
    large, middle = item.get("lclsfNm") or "", (item.get("mclsfNm") or "").split(",")[0].strip()
    if middle in MIDDLE_CATEGORY:
        return MIDDLE_CATEGORY[middle]
    return next((c for word, c in LARGE_CATEGORY if word in large), "생활안정")


def latest_only(items, resolver, zip_regions=None):
    """같은 지역의 같은 정책이 여러 번 올라와 있으면(해마다, 또는 도청·부서가 따로) 가장 최근에 고친 것만 남긴다.

    기관 이름으로 묶었더니 같은 정책을 "충청남도"와 "문화정책과", "국토교통부"와 "국토교통부 주택기금과"가
    따로 올린 것이 두 번씩 들어갔다 (2026-11-30, 90묶음). 그래서 이름 + 지역으로 묶는다."""
    latest = {}
    for item in items:
        key = (base_name(item.get("plcyNm")), region(item, resolver, zip_regions))
        if key not in latest or (item.get("lastMdfcnDt") or "") > (latest[key].get("lastMdfcnDt") or ""):
            latest[key] = item
    return list(latest.values())


def apply_period(item, today):
    """신청 기간 글. 끝난 지 오래된 것은 None (넣지 않는다)."""
    oldest = (today - timedelta(days=RECENT_DAYS)).isoformat()
    kind, days = item.get("aplyPrdSeCd"), (item.get("aplyYmd") or "").split("~")
    start, end = (_ymd(days[0]), _ymd(days[-1])) if len(days) == 2 else (None, None)
    if kind == APPLY_ALWAYS:
        return "상시신청"
    if kind == APPLY_CLOSED:
        changed = (item.get("lastMdfcnDt") or "")[:10]
        if changed < oldest:
            return None
        return "이번 모집은 마감됐어요 (해마다 비슷한 때 모집하는 경우가 많아요. 기관에 확인해 주세요)"
    if start and end:
        if end >= today.isoformat():
            return f"{start} ~ {end}"
        if end < oldest:
            return None
        return f"지난 모집 {start} ~ {end} (해마다 비슷한 때 모집하는 경우가 많아요. 기관에 확인해 주세요)"
    return _v(item.get("bizPrdEtcCn")) or "기관에 확인해 주세요"


def rows(data, resolver, matcher, collected_at, today=None):
    """청년정책 → policy 행. matcher 는 local_welfare.Matcher (정부24·지자체 복지와 겹치는지)."""
    today = today or date.today()
    out = []
    zip_regions = learn_zip_regions(data, resolver)
    for item in latest_only(data, resolver, zip_regions):
        name = _v(clean_name(item.get("plcyNm")))
        if not name or (item.get("mclsfNm") or "").split(",")[0].strip() in SKIP_MIDDLE:
            continue
        period = apply_period(item, today)
        if period is None:
            continue
        code = region(item, resolver, zip_regions)
        if matcher.in_gov24(name, code):
            continue
        ages = age_range(item)
        age_text = ("나이: 만 " + (f"{ages[0]}세" if ages[0] is not None else "") + "~"
                    + (f"{ages[1]}세" if ages[1] is not None else "")) if ages != (None, None) else None
        income = None
        if item.get("earnCndSeCd") == "0043002":
            income = f"소득: 연 {item.get('earnMinAmt')}~{item.get('earnMaxAmt')}만 원"
        elif item.get("earnCndSeCd") not in (INCOME_ANY, "", None):
            income = f"소득: {_v(item.get('earnEtcCn')) or '기준 있음'}"
        target = "\n".join(t for t in (age_text, income, _v(item.get("addAplyQlfcCndCn")),
                                       f"받을 수 없는 사람: {_v(item.get('ptcpPrpTrgtCn'))}" if _v(item.get("ptcpPrpTrgtCn")) else None)
                           if t) or None
        agency = _v(item.get("sprvsnInstCdNm")) or _v(item.get("operInstCdNm")) or _v(item.get("rgtrInstCdNm"))
        url = next((u for u in (_v(item.get("aplyUrlAddr")), _v(item.get("refUrlAddr1"))) if u and u.startswith("http")),
                   DETAIL_URL.format(item["plcyNo"]))
        row = base_row(
            id="YTH" + item["plcyNo"], name=name, agency=agency, source=None, category=category(item),
            summary=_v(item.get("plcyExplnCn")), target=target or "청년", criteria=_v(item.get("srngMthdCn")),
            content=_v(item.get("plcySprtCn")), how_to_apply=_v(item.get("plcyAplyMthdCn")),
            apply_place=_v(item.get("operInstCdNm")) or agency, apply_period=period,
            documents=_v(item.get("sbmsnDcmntCn")), url=url, region_code=code,
            has_income_rule=item.get("earnCndSeCd") not in (INCOME_ANY, "", None),
            views=int(item.get("inqCnt") or 0), collected_at=collected_at,
        )
        row["age_min"], row["age_max"] = ages
        # 꼬리표: 나이 범위로 무리를 정한다 (청년 정책이라 기본은 청년). 일상 표현은 정책 낱말
        low = ages[0] if ages[0] is not None else (19 if ages[1] is None else 15)
        high = ages[1] if ages[1] is not None else (34 if ages[0] is None else 39)
        groups = [g for g, (a, b) in (("child", (0, 18)), ("youth", (19, 34)), ("middle", (35, 64)))
                  if low <= b - 2 and high >= a + 2] or ["youth"]
        row["_rule_tags"] = (groups, [], " ".join(dict.fromkeys(
            ["청년 지원"] + [w.strip() for w in (item.get("plcyKywdNm") or "").split(",") if w.strip()])))
        out.append(row)
    return out
