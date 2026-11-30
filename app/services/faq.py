"""자주 묻는 질문으로 AI 없이 답하기 (키워드 방식).

data/faq.json 에 주제마다 "확실한 낱말"(keys)과 "보여 줄 정책 이름 낱말"(names)을 적어 둔다.
질문에 딱 한 주제의 낱말만 들어 있으면, 그 주제의 이름 낱말이 들어간 정책을 사용자 조건(나이·지역 등)으로
걸러서 보여 준다. 이때 AI(질문 분석·답변 생성)를 한 번도 부르지 않는다. 카드 내용은 모두 DB 값 그대로다.
두 주제 이상이 걸리거나 아무것도 안 걸리면 None 을 돌려주고, 부르는 쪽이 지금처럼 AI로 처리한다.

처음에는 질문 문장끼리 의미 거리(임베딩)로 비교하려 했지만, 말투가 비슷하면 내용이 달라도 가깝게 나와서
("암 치료비" ↔ "난임 치료비") 맞는 것만큼 틀렸다 (2026-11-21, 질문 412개: 거리 0.08 기준 맞음 60 / 틀림 78).
정책은 ID가 아니라 이름 낱말로 찾으므로, 지역판 정책도 같이 나오고 정책을 다시 수집해도 깨지지 않는다.
"""
import json

from app import config, db
from app.services import retriever, tags

TOPICS = json.loads((config.DATA_DIR / "faq.json").read_text(encoding="utf-8"))
BY_ID = {t["id"]: t for t in TOPICS}
NATION_LIMIT = 3   # 전국 정책 몇 건
LOCAL_LIMIT = 2    # 사는 지역 정책 몇 건
# 대출 상품(갚아야 하는 돈)을 보여 줄 주제. 다른 주제는 질문에 "대출·빌리" 같은 말이 있을 때만 보여 준다
# ("월세가 올라 싼 집이 없나요" 질문에 "월세자금보증" 대출이 나왔다, 2026-11-29)
LOAN_TOPICS = {"student_loan", "jeonse_loan", "home_buying", "small_loan", "debt"}
LOAN_WORDS = ("대출", "빌리", "빌려", "융자", "대부")
# 여러 가지를 이어서 묻는 말. 한 주제 낱말만 걸려도 다른 걱정이 같이 있으니 AI가 판단한다
# ("아들이 취직을 못 해서 걱정이에요 그리고 저도 아파요").
SEVERAL_THINGS = ["그리고", "게다가", "뿐만 아니라", "그 밖에도", "그밖에도"]
RESULT_TEXT ="'{title}' 관련 지원을 찾았어요. 자격은 신청하는 곳에서 최종 확인해 주세요."


def _squash(text):
    """띄어쓰기를 빼고 영문은 소문자로 ("독감 주사" = "독감주사")."""
    return "".join((text or "").split()).lower()


# 낱말 하나 = 띄어쓰기를 뺀 조각 목록. "일하다+다쳤"처럼 +로 이으면 조각이 모두 있어야 걸린다.
_KEYS = [(t["id"], [[_squash(p) for p in k.split("+")] for k in t["keys"]]) for t in TOPICS]


# 주제 낱말을 품고 있지만 뜻이 다른 흔한 말. 낱말을 찾기 전에 지운다.
# "이가 다 빠져서 밥을 제대로 못 씹어요"가 "제대"(군 제대)에 걸려 제대군인 정책이 나왔다 (2026-11-23).
# 어른 기저귀는 아기 기저귀·분유 주제가 아니다 (75세가 "보행기랑 어른 기저귀"를 묻자 영아용 기저귀·분유가 나왔다).
# 띄어쓰기를 뺀 글에서 찾으므로 붙여서 적는다.
FALSE_FRIENDS = ["제대로", "어른기저귀", "성인기저귀", "성인용기저귀", "노인기저귀", "노인용기저귀"]


def matched_topics(message):
    """질문에 낱말이 들어 있는 주제 ID 목록."""
    text = _squash(message)
    for word in FALSE_FRIENDS:
        text = text.replace(word, " ")
    return [tid for tid, keys in _KEYS if any(all(p in text for p in parts) for parts in keys)]


def match(message):
    """질문에 걸린 주제가 하나면 그 주제. 없거나 여럿이면 None (AI가 판단한다).

    여럿이 걸리면 단계(level)가 가장 높은 주제만 남긴다: -1 아주 넓음("병원비") < 0 넓음 < 1 보통(기본) < 2 좁음.
    "무릎 수술비"는 "큰 병원비"(넓음)와 "무릎 관절 수술"(보통)에 둘 다 걸리는데, 좁은 쪽이 맞다.
    """
    hits = matched_topics(message)
    if not hits or any(w in message for w in SEVERAL_THINGS):
        return None
    top = max(BY_ID[h].get("level", 1) for h in hits)
    hits = [h for h in hits if BY_ID[h].get("level", 1) == top]
    return BY_ID[hits[0]] if len(hits) == 1 else None


# 이 단계 이상인 주제만 AI 없이 바로 답한다. 넓은 주제(-1 아주 넓음, 0 넓음: "큰 병원비", "생활비", "보훈")는
# 낱말 하나("수술비", "형편이 어려", "참전")로 걸려도 질문이 실제로 묻는 것이 더 구체적인 경우가 많았다
# ("눈이 흐려 수술하라는데 수술비" → 큰 병원비, 실제로는 개안수술. "중학생 아들 학교 돈이 부담, 형편이 어려워" → 생활비,
# 실제로는 교육급여). 꼬리표를 보지 않고 쓴 새 시험 60개에서 AI 없이 틀린 답 6개 중 3개가 이런 경우였다 (2026-11-23).
# 넓은 주제는 고르기(match)에는 그대로 쓰고(좁은 주제와 함께 걸리면 좁은 쪽을 고르려고), 바로 답하지만 않는다.
MIN_ANSWER_LEVEL = 1


def answerable(topic):
    """AI 없이 바로 답할 주제인지 (넓은 주제는 AI가 판단한다)."""
    return bool(topic) and topic.get("level", 1) >= MIN_ANSWER_LEVEL


def pick(message):
    """채팅에서 AI 없이 바로 답할 주제. 없으면 None (AI가 판단한다)."""
    topic = match(message)
    return topic if answerable(topic) else None


def name_filter(names):
    """정책 이름에 낱말 중 하나라도 들어 있는지 보는 SQL 조각."""
    params = {f"faq{i}": retriever.like_pattern(n) for i, n in enumerate(names)}
    return " OR ".join(f"name ILIKE %({k})s" for k in params), params


def name_order(params, count):
    """앞에 적은 이름 낱말에 맞는 정책을 먼저 ("휴양림" 질문에 산림복지 일자리보다 휴양림 정책)."""
    cases = " ".join(f"WHEN name ILIKE %(faq{i})s THEN {i}" for i in range(count))
    return f"CASE {cases} ELSE {count} END"


# ---------- 나이 무리 검사 ----------
# DB의 나이 칸은 일부러 느슨하게 채웠다 (잘못 뽑으면 받을 수 있는 사람에게 숨겨지므로, ingest.py age_from_text).
# AI 경로에서는 답변 AI가 지원 대상 글을 읽고 나이가 안 맞는 정책을 뺐지만, 이 경로에는 AI가 없어서
# 75세에게 "학교 급식비", "난임 부부 상담"이 나왔다 (2026-11-21 카카오톡). 그래서 정책 이름과 지원 대상 글
# 앞부분에 나이 무리를 뜻하는 말이 있으면, 사용자 나이대와 맞는 무리일 때만 보여 준다.
GROUP_WORDS = {
    "youth": ["청년", "대학생", "대학원생", "대학(원)생"],   # "대학생"의 "학생"이 아이 무리로 잡히지 않게 먼저 지운다
    "child": ["아동", "어린이", "영유아", "영아", "유아", "초등", "중학생", "고등학생", "고교생", "청소년", "학생",
              "소년소녀"],   # "자녀"는 넣지 않는다: "자녀를 둔 부모"는 부모가 받는 정책이다
    "elder": ["노인", "어르신", "경로", "고령"],
    "pregnant": ["임산부", "임신부", "산모", "난임", "임신"],
}
USER_GROUPS = {   # 나이대 → 맞는 무리
    "u19": {"child"}, "19_34": {"youth", "pregnant"}, "35_49": {"pregnant"},
    "50_64": set(), "65_74": {"elder"}, "75plus": {"elder"},
}
HEAD_LENGTH = 80   # 지원 대상 글에서 볼 앞부분 글자 수 (뒤쪽은 예외·제외 조건이 많다)
# 누구나 받는다는 말. 이런 말이 있으면 뒤에 나오는 무리는 우대 대상일 뿐이다
# ("만 19세 이상의 국민 - 청년층: ..." K-패스가 청년 전용으로 잘못 보였다).
EVERYONE_WORDS = ["국민", "누구나", "전 연령", "제한 없", "제한없"]


def age_groups(name, target, summary=""):
    """정책 이름 + 지원 대상 글 앞부분 + 요약 앞부분에 나오는 나이 무리. 누구나 받는 정책이면 빈 집합.

    요약도 본다: 독감 예방접종은 지원 대상 글 앞 80자에 "어린이"만 있고 "어르신"은 뒤에 있어서
    75세에게 빠졌다. 요약에는 "어린이, 임신부, 어르신 등"이 다 적혀 있다 (2026-11-22).
    누구나 받는다는 말은 요약에서는 보지 않는다 ("국민연금 보험료"의 "국민"이 잘못 걸리지 않게).
    """
    head = (name or "") + " " + " ".join((target or "").split())[:HEAD_LENGTH]
    if any(w in head for w in EVERYONE_WORDS):
        return set()
    text = head + " " + " ".join((summary or "").split())[:HEAD_LENGTH]
    found = set()
    for group, words in GROUP_WORDS.items():
        if any(w in text for w in words):
            found.add(group)
            for w in words:
                text = text.replace(w, " ")
    return found


def fits_age(row, age_group, for_child, context=""):
    """나이 무리가 적혀 있으면 사용자 나이대와 맞는 무리일 때만 True. 적혀 있지 않거나 나이를 모르면 True.

    정책에 꼬리표(tag_ages, services/tags.py)가 있으면 꼬리표로 판단한다. 없으면 이름·글의 낱말로 본다.
    context: 질문 글 (장애 이야기를 했으면 장애인 정책은 나이와 상관없이 보여 준다)
    """
    if not age_group:
        return True
    if row.get("tag_ages"):
        return tags.fits(row["tag_ages"], row.get("tag_special"), row["name"], age_group, for_child, context)
    groups = age_groups(row["name"], row.get("target"), row.get("summary"))
    if not groups:
        return True
    # 아이를 위한 질문이면 아이·청년(대학생 자녀 등록금) 무리도 맞는 것으로 본다
    allowed = USER_GROUPS[age_group] | ({"child", "youth"} if for_child else set())
    return bool(groups & allowed)


# 특정 대상 전용 정책. 질문이나 주제에 그 말이 없으면 뒤로 미룬다 (빼지는 않는다. 다른 정책이 없으면 보여 준다).
# 장애 이야기가 없는 치과 질문에 "장애인 치과치료비"가 먼저 나왔다 (2026-11-21).
SPECIAL_GROUPS = [
    ["장애"],
    ["국가유공자", "유공자", "보훈", "제대군인", "참전"],
    ["북한이탈", "탈북"],
    ["다문화", "결혼이민", "외국인"],
    ["건설노동자", "건설근로자"],
    # 농사 이야기를 한 질문이면 농업인 전용 정책을 미루지 않는다 ("트랙터 빌려 쓸 수 있는 곳" → 농기계 임대)
    ["농업인", "어업", "어업인", "농어업", "농가", "축산", "농사", "농기계", "트랙터", "영농", "귀농", "귀어",
     "양봉", "어민", "어선"],
    ["산재", "진폐"],
]
# SPECIAL_GROUPS 와 같은 순서의 꼬리표 값 (tags.SPECIALS). 건설노동자는 꼬리표가 없어 이름 낱말로만 본다.
SPECIAL_CODES = ["disabled", "veteran", "defector", "multicultural", None, "farmer", "injured_worker"]


def _unmentioned(context):
    """context(질문·주제 글)에 말이 나오지 않은 특정 대상 묶음의 번호."""
    return [i for i, group in enumerate(SPECIAL_GROUPS) if not any(w in (context or "") for w in group)]


def is_special(name, context, tag_special=None):
    """특정 대상 전용 정책인데 context(질문·검색 문장)에 그 대상의 말이 없는지.

    이름 낱말("장애인 치과치료비")이나 꼬리표(tag_special)로 본다. 꼬리표는 이름에 대상이 드러나지 않는
    전용 정책("발달재활서비스", "LPG 세금인상분 지원")도 잡는다.
    """
    codes = set(tag_special or [])
    return any(any(w in (name or "") for w in SPECIAL_GROUPS[i]) or SPECIAL_CODES[i] in codes
               for i in _unmentioned(context))


def special_rank(params, context):
    """특정 대상 전용 정책이면 1, 아니면 0 인 SQL. context(질문·주제 글)에 그 대상의 말이 있으면 미루지 않는다."""
    groups = _unmentioned(context)
    words = [w for i in groups for w in SPECIAL_GROUPS[i]]
    codes = [SPECIAL_CODES[i] for i in groups if SPECIAL_CODES[i]]
    if not words:
        return "0"
    for i, w in enumerate(words):
        params[f"sp{i}"] = retriever.like_pattern(w)
    params["spc"] = codes
    by_name = " OR ".join(f"name ILIKE %(sp{i})s" for i in range(len(words)))
    return f"CASE WHEN {by_name} OR tag_special && %(spc)s::text[] THEN 1 ELSE 0 END"


def policies(topic, conditions, message=""):
    """주제의 이름 낱말이 들어간 정책을 조건으로 걸러서: 전국 정책 3건 + 사는 지역 정책 2건.

    - 순서: 특정 대상 전용 정책은 뒤로(special_rank) → 앞에 적은 이름 낱말 → 주제 검색 문장과 뜻이 가까운 순
      (조회수 순이면 "국토교통부 전세보증금"처럼 이름에 낱말만 우연히 들어간 정책이 위로 올라왔다)
    - message: 사용자 질문 (버튼으로 고른 뒤의 재호출에는 없다. 질문 글은 저장하지 않으므로 주제 글만 본다)
    - 뜻이 먼 정책(MAX_DISTANCE 초과)은 이름 낱말이 맞아도 뺀다
    - 나이 무리가 맞지 않는 정책은 뺀다 (fits_age)
    """
    from app.services.analyzer import expand
    from app.services.embedder import embed_query

    where, params = retriever.build_filter(
        conditions.get("age_group"), conditions.get("gender"), conditions.get("region_code"),
        conditions.get("household"), for_child=bool(conditions.get("for_child")),
    )
    names, name_params = name_filter(topic["names"])
    params.update(name_params)
    # 이름 낱말 말고 요약 앞머리로도 고른다 ("고등학생 장학금 · 100만원": 이름이 "장학생"뿐인 장학금)
    for i, text in enumerate(topic.get("summaries", [])):
        params[f"sum{i}"] = text + "%"
        names += f" OR summary ILIKE %(sum{i})s"
    for i, text in enumerate(topic.get("not_summaries", [])):   # 대학생 장학금 주제에 고등학생 장학금이 섞이지 않게
        params[f"nsum{i}"] = text + "%"
        names = f"({names}) AND summary NOT ILIKE %(nsum{i})s"
    params["v"] = embed_query(expand(topic["search_text"]))
    params["max_distance"] = config.MAX_DISTANCE
    context = " ".join([message or "", topic["title"], topic["search_text"], " ".join(topic["keys"])])
    special = special_rank(params, context)
    # 이번 모집이 끝난 지원(장학금·청년정책의 "지난 모집")은 지금 신청할 수 있는 지원 뒤로
    order = f"{special}, {retriever.CLOSED_SQL}, {name_order(params, len(topic['names']))}"
    no_loan = ""
    if topic.get("id") not in LOAN_TOPICS and not any(w in (message or "") for w in LOAN_WORDS):
        no_loan = " AND source IS DISTINCT FROM '대출 상품'"
    base = (f"SELECT {retriever.CARD_COLUMNS}, target, tag_ages, tag_special, {special} AS special FROM policy "
            f"WHERE for_person AND {where} AND ({names}){no_loan} AND embedding <=> %(v)s <= %(max_distance)s")
    distance = "embedding <=> %(v)s"

    def pick(rows, limit):
        age, for_child = conditions.get("age_group"), bool(conditions.get("for_child"))
        return [r for r in rows if fits_age(r, age, for_child, context)][:limit]

    # 나이 무리 검사로 빠질 몫까지 넉넉히 가져온 뒤 고른다
    rows = pick(db.query(f"{base} AND region_code IS NULL ORDER BY {order}, {distance}, id LIMIT 20", params),
                NATION_LIMIT)
    if conditions.get("region_code"):
        rows += pick(db.query(
            f"{base} AND region_code IS NOT NULL "
            f"ORDER BY length(region_code) DESC, {order}, {distance}, id LIMIT 20", params), LOCAL_LIMIT)
    # 특정 대상 전용 정책만 남았으면(장애 이야기가 없는 치과 질문에 장애인 치과치료비만) AI가 판단하게 넘긴다
    if all(r["special"] for r in rows):
        return []
    return [retriever.to_card(r) for r in rows]


def for_child(topic, message):
    """아이를 위한 질문인지: 주제가 아이 주제이거나, 글에 "아이·손주" 같은 말이 있으면 ("아이가 태권도장을 다니는데")."""
    from app.services.analyzer import analyze_by_rules
    return bool(topic.get("for_child")) or analyze_by_rules(message)["for_child"]


def result_text(topic):
    return RESULT_TEXT.format(title=topic["title"])
