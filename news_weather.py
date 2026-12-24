# -*- coding: utf-8 -*-
"""날씨 탭 (weather.html): 파주 운정 동네 날씨 자료를 site/weather.json 으로 저장한다.

- 기상청 초단기실황·초단기예보·단기예보·중기예보·자외선지수, 에어코리아(운정 측정소), 구글 뉴스 '날씨'
- 열쇠: 환경변수 DATA_GO_KR_KEY (공공데이터포털 일반 인증키 Decoding). GitHub Actions 에서는 Secrets 의 DATA_GO_KR_KEY.
  열쇠가 없으면 뉴스만 담고 화면에 '열쇠 없음'을 보여 준다.
- 화면은 static/weather.html (weather.json 을 읽어 그림), 아이콘은 static/wx/ (Meteocons, MIT)
- 표준 라이브러리만 사용. 내데스크(desk/weather.py)와 같은 자료 모양을 쓴다.
"""
import html, json, math, os, re, threading, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
LOC = {"name": "파주시 운정1동", "lat": 37.7183, "lon": 126.7580, "air_station": "운정",
       "mid_land": "11B00000", "mid_ta": "11B20305", "area_no": "4148000000"}
KMA = "http://apis.data.go.kr/1360000"


def now_kst():
    return datetime.now(KST).replace(tzinfo=None)


def grid(lat, lon):
    """위경도 → 기상청 격자(nx, ny)"""
    RE, GRID, SLAT1, SLAT2, OLON, OLAT, XO, YO = 6371.00877, 5.0, 30.0, 60.0, 126.0, 38.0, 43, 136
    D = math.pi / 180.0
    re_ = RE / GRID
    sl1, sl2, olon, olat = SLAT1 * D, SLAT2 * D, OLON * D, OLAT * D
    sn = math.log(math.cos(sl1) / math.cos(sl2)) / math.log(math.tan(math.pi * .25 + sl2 * .5) / math.tan(math.pi * .25 + sl1 * .5))
    sf = (math.tan(math.pi * .25 + sl1 * .5) ** sn) * math.cos(sl1) / sn
    ro = re_ * sf / (math.tan(math.pi * .25 + olat * .5) ** sn)
    ra = re_ * sf / (math.tan(math.pi * .25 + lat * D * .5) ** sn)
    th = lon * D - olon
    th = (th + 2 * math.pi) % (2 * math.pi)
    if th > math.pi:
        th -= 2 * math.pi
    th *= sn
    return int(ra * math.sin(th) + XO + .5), int(ro - ra * math.cos(th) + YO + .5)


def get(url, params, timeout=20):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers={"User-Agent": "news-weather/1.0", "Accept": "application/json,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except ValueError:
        msg = raw[:200]
        try:
            root = ET.fromstring(raw)
            msg = " ".join(x.text or "" for x in root.iter() if x.tag in ("returnAuthMsg", "errMsg", "resultMsg")) or msg
        except Exception:
            pass
        raise RuntimeError(msg.strip())


def items(d):
    h = (d.get("response") or {}).get("header") or {}
    if h.get("resultCode") not in (None, "00", "0000"):
        raise RuntimeError(f"{h.get('resultCode')} {h.get('resultMsg')}")
    it = (((d.get("response") or {}).get("body") or {}).get("items") or {})
    it = it.get("item", it) if isinstance(it, dict) else it
    return it if isinstance(it, list) else ([it] if it else [])


def _try(fn, tries=4):
    """기상청이 막 발표 시각엔 '03 NO_DATA'를 주므로 한 시간씩 앞으로 당겨 다시 받는다"""
    t = now_kst() - timedelta(minutes=45)
    last = None
    for back in range(tries):
        try:
            got = fn(t - timedelta(hours=back))
            if got:
                return got
        except RuntimeError as e:
            last = e
            if "NO_DATA" not in str(e) and not str(e).startswith("03"):
                raise
    if last:
        raise last
    return {}


def ncst(key, nx, ny):
    def one(b):
        it = items(get(KMA + "/VilageFcstInfoService_2.0/getUltraSrtNcst", {"serviceKey": key, "pageNo": 1, "numOfRows": 50, "dataType": "JSON",
                                                                          "base_date": b.strftime("%Y%m%d"), "base_time": b.strftime("%H00"), "nx": nx, "ny": ny}))
        if not it:
            return {}
        out = {i["category"]: i["obsrValue"] for i in it}
        out["at"] = it[0]["baseDate"] + it[0]["baseTime"]
        return out
    return _try(one)


def ultra(key, nx, ny):
    def one(b):
        out = {}
        for i in items(get(KMA + "/VilageFcstInfoService_2.0/getUltraSrtFcst", {"serviceKey": key, "pageNo": 1, "numOfRows": 200, "dataType": "JSON",
                                                                             "base_date": b.strftime("%Y%m%d"), "base_time": b.strftime("%H30"), "nx": nx, "ny": ny})):
            out.setdefault(i["fcstDate"] + i["fcstTime"], {})[i["category"]] = i["fcstValue"]
        return out
    return _try(one)


def vilage(key, nx, ny):
    now = now_kst() - timedelta(minutes=15)
    h = max([s for s in (2, 5, 8, 11, 14, 17, 20, 23) if s <= now.hour], default=None)
    base = now if h is not None else now - timedelta(days=1)
    h = 23 if h is None else h
    out = {}
    for i in items(get(KMA + "/VilageFcstInfoService_2.0/getVilageFcst", {"serviceKey": key, "pageNo": 1, "numOfRows": 1500, "dataType": "JSON",
                                                                       "base_date": base.strftime("%Y%m%d"), "base_time": f"{h:02d}00", "nx": nx, "ny": ny})):
        out.setdefault(i["fcstDate"] + i["fcstTime"], {})[i["category"]] = i["fcstValue"]
    # [2026-11-09] 오후 발표분에는 오늘 지난 시간·오늘 최저(TMN)·최고(TMX)가 없어 '최고 8° (지금 11.9°)'처럼 어긋났다.
    #   오늘 02시 발표분을 더 받아 오늘 빠진 시간과 TMN·TMX를 채운다.
    if (h, base.date()) != (2, now.date()) and now.hour * 60 + now.minute >= 2 * 60 + 15:
        try:
            today = now.strftime("%Y%m%d")
            for i in items(get(KMA + "/VilageFcstInfoService_2.0/getVilageFcst", {"serviceKey": key, "pageNo": 1, "numOfRows": 400, "dataType": "JSON",
                                                                               "base_date": today, "base_time": "0200", "nx": nx, "ny": ny})):
                if i["fcstDate"] != today:
                    continue
                k = i["fcstDate"] + i["fcstTime"]
                if k not in out or i["category"] in ("TMN", "TMX"):
                    out.setdefault(k, {}).setdefault(i["category"], i["fcstValue"])
        except Exception:
            pass
    return {"base": base.strftime("%Y%m%d") + f"{h:02d}00", "hours": out}


def _mid_kma(key, tm):
    land = items(get(KMA + "/MidFcstInfoService/getMidLandFcst", {"serviceKey": key, "pageNo": 1, "numOfRows": 10, "dataType": "JSON", "regId": LOC["mid_land"], "tmFc": tm}))
    ta = items(get(KMA + "/MidFcstInfoService/getMidTa", {"serviceKey": key, "pageNo": 1, "numOfRows": 10, "dataType": "JSON", "regId": LOC["mid_ta"], "tmFc": tm}))
    land, ta = (land[0] if land else {}), (ta[0] if ta else {})
    base = datetime.strptime(tm[:8], "%Y%m%d")
    days = []
    for n in range(3, 11):
        day = {"date": (base + timedelta(days=n)).strftime("%Y%m%d")}
        if f"wf{n}Am" in land:
            day.update(am=land.get(f"wf{n}Am"), pm=land.get(f"wf{n}Pm"), popAm=land.get(f"rnSt{n}Am"), popPm=land.get(f"rnSt{n}Pm"))
        elif f"wf{n}" in land:
            day.update(am=land.get(f"wf{n}"), pm=land.get(f"wf{n}"), popAm=land.get(f"rnSt{n}"), popPm=land.get(f"rnSt{n}"))
        if f"taMin{n}" in ta:
            day.update(tmin=ta.get(f"taMin{n}"), tmax=ta.get(f"taMax{n}"))
        if len(day) > 1:
            days.append(day)
    return days


# Open-Meteo(무료·열쇠 없음) 날씨 코드 → 기상청식 하늘 상태
def _wmo(c):
    c = int(c or 0)
    return ("맑음" if c == 0 else "구름많음" if c in (1, 2) else "흐림" if c in (3, 45, 48) else "비" if 51 <= c <= 67 else
            "눈" if 71 <= c <= 77 or c in (85, 86) else "소나기" if 80 <= c <= 82 else "비" if c >= 95 else "흐림")


def _mid_openmeteo():
    q = urllib.parse.urlencode({"latitude": LOC["lat"], "longitude": LOC["lon"], "timezone": "Asia/Seoul", "forecast_days": 11,
                                "hourly": "weather_code,precipitation_probability", "daily": "temperature_2m_min,temperature_2m_max"})
    with urllib.request.urlopen(urllib.request.Request("https://api.open-meteo.com/v1/forecast?" + q, headers={"User-Agent": "news-weather"}), timeout=20) as r:
        j = json.loads(r.read())
    H, Dd = j["hourly"], j["daily"]
    hr = {t: (c, p) for t, c, p in zip(H["time"], H["weather_code"], H["precipitation_probability"])}
    days = []
    for d, lo, hi in zip(Dd["time"], Dd["temperature_2m_min"], Dd["temperature_2m_max"]):
        am = [hr[f"{d}T{h:02d}:00"] for h in range(6, 12) if f"{d}T{h:02d}:00" in hr]
        pm = [hr[f"{d}T{h:02d}:00"] for h in range(12, 18) if f"{d}T{h:02d}:00" in hr]
        if not am or not pm or lo is None:
            continue
        pick = lambda xs: max(xs, key=lambda x: (x[0] or 0))  # 그 반나절의 가장 궂은 날씨
        days.append({"date": d.replace("-", ""), "am": _wmo(pick(am)[0]), "pm": _wmo(pick(pm)[0]),
                     "popAm": max(x[1] or 0 for x in am), "popPm": max(x[1] or 0 for x in pm), "tmin": lo, "tmax": hi})
    return days


def mid(key):
    """기상청 중기예보(4~10일 뒤). 이번 발표가 아직 없으면 직전 발표들을, 그래도 없으면 Open-Meteo로 채운다."""
    now = now_kst()
    tm0 = datetime.strptime(now.strftime("%Y%m%d") + ("1800" if now.hour >= 18 else "0600"), "%Y%m%d%H%M") if now.hour >= 6 \
        else datetime.strptime((now - timedelta(days=1)).strftime("%Y%m%d") + "1800", "%Y%m%d%H%M")
    errs = []
    for back in range(3):
        tm = (tm0 - timedelta(hours=12 * back)).strftime("%Y%m%d%H%M")
        try:
            days = _mid_kma(key, tm)
            if days:
                return {"tmFc": tm, "days": days, "src": "kma"}
        except Exception as e:  # noqa: BLE001
            errs.append(f"{tm}: {str(e)[:60]}")
    days = _mid_openmeteo()
    return {"tmFc": None, "days": days, "src": "openmeteo", "kma_err": errs}


def air(key):
    for i in items(get("http://apis.data.go.kr/B552584/ArpltnInforInqireSvc/getMsrstnAcctoRltmMesureDnsty",
                       {"serviceKey": key, "returnType": "json", "numOfRows": 3, "pageNo": 1, "stationName": LOC["air_station"], "dataTerm": "DAILY", "ver": "1.3"})):
        if str(i.get("pm10Value", "-")).strip("-") or str(i.get("pm25Value", "-")).strip("-"):
            return {k: i.get(k) for k in ("dataTime", "pm10Value", "pm25Value")} | {"station": LOC["air_station"]}
    return {"station": LOC["air_station"]}


def uv(key):
    now = now_kst()
    for back in range(0, 13):
        try:
            it = items(get(KMA + "/LivingWthrIdxServiceV5/getUVIdxV5", {"serviceKey": key, "pageNo": 1, "numOfRows": 10, "dataType": "JSON",
                                                                        "areaNo": LOC["area_no"], "time": (now - timedelta(hours=back)).strftime("%Y%m%d%H")}))
        except Exception:
            continue
        if it:
            return it[0]
    raise RuntimeError("자외선지수 없음")


def news():
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": "날씨 when:1d", "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 news-weather"}), timeout=20) as r:
        root = ET.fromstring(r.read())
    out = []
    for it in root.iter("item"):
        title, src = (it.findtext("title") or "").strip(), (it.findtext("source") or "").strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        out.append({"title": title, "url": it.findtext("link") or "", "source": src, "pub": it.findtext("pubDate") or ""})
        if len(out) >= 14:
            break
    return out


def festivals(key):
    """파주시 축제·행사 (한국관광공사 국문 관광정보 KorService2 searchFestival2). 이번 달에 열리는 것만, 시작일 순."""
    now = now_kst()
    month0 = now.replace(day=1)
    nxt = (month0 + timedelta(days=32)).replace(day=1)
    start = (month0 - timedelta(days=365)).strftime("%Y%m%d")   # 1년 안에 시작해 아직 하는 행사도 잡도록
    base = {"serviceKey": key, "MobileOS": "ETC", "MobileApp": "news-rajin", "_type": "json", "numOfRows": 300, "pageNo": 1,
            "arrange": "A", "eventStartDate": start}
    rows, errs = [], []
    for extra in ({"lDongRegnCd": "41", "lDongSignguCd": "480"}, {"areaCode": "31"}):
        try:
            rows = items(get("https://apis.data.go.kr/B551011/KorService2/searchFestival2", base | extra))
            rows = [r for r in rows if "파주" in (r.get("addr1") or "") + (r.get("addr2") or "")]
            if rows:
                break
        except Exception as e:
            errs.append(str(e)[:120])
    if not rows and errs:
        raise RuntimeError(errs[-1])
    out = []
    nxt2 = (nxt + timedelta(days=32)).replace(day=1)   # 이번 달 + 다음 달까지
    m0, m1 = month0.strftime("%Y%m%d"), (nxt2 - timedelta(days=1)).strftime("%Y%m%d")
    for r in rows:
        s_, e_ = str(r.get("eventstartdate") or ""), str(r.get("eventenddate") or r.get("eventstartdate") or "")
        if not s_ or e_ < m0 or s_ > m1:
            continue
        out.append({"title": r.get("title", ""), "addr": (r.get("addr1") or "").replace("경기도 ", ""), "start": s_, "end": e_,
                    "img": (r.get("firstimage") or r.get("firstimage2") or "").replace("http://", "https://"), "id": r.get("contentid", ""),
                    "tel": r.get("tel", "")})
    today = now.strftime("%Y%m%d")
    out.sort(key=lambda x: (x["end"] < today, x["start"]))
    return {"month": now.month, "month2": nxt.month, "items": out[:60]}


# ── 파주 공연·전시 (2026-12-24 부터): 파주문화재단 + 파주시 '이달의 문화행사' 목록 화면 ──
#   예전에 쓰던 한국문화정보원 '한눈에보는문화정보' API 는 문화포털이 닫히면서(2027-02-12 예정) 중단된다.
#   열쇠가 필요 없고, 두 곳 모두 robots.txt 가 이 쪽들을 막지 않는다. 제목·날짜·장소·포스터 주소만 가져온다.
CF = "https://www.pajucf.or.kr/business/"
TOUR = "https://tour.paju.go.kr"


def _page(url, timeout=20):
    """웹 화면 하나 읽기. 접속이 끊기면 한 번 더 해 본다."""
    for i in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; news-rajin/1.0)"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if i:
                raise
            time.sleep(2)


def _text(h):
    return re.sub(r"[\s\u200b]+", " ", html.unescape(re.sub(r"<[^>]+>", "", h or ""))).strip()


def _days(t):
    """'2026-12-26(토) ~ 2026-12-26(토)' → (시작, 끝). 끝이 시작보다 빠르게 잘못 적힌 것은 하루짜리로 본다."""
    d = [x.replace("-", "") for x in re.findall(r"\d{4}-\d{2}-\d{2}", t or "")]
    if not d:
        return "", ""
    return d[0], max(d[0], d[1] if len(d) > 1 else d[0])


def paju_cf():
    """파주문화재단 공연(02_1)·전시(02_2) 목록"""
    out, cards = [], 0
    for page, kind in (("02_1.php", "공연"), ("02_1.php?page=2", "공연"), ("02_2.php", "전시")):
        for no, b in re.findall(r'<a href="02_\d_view\.php\?no=(\d+)[^"]*">(.*?)</a>', _page(CF + page), re.S):
            cards += 1
            p = [_text(x) for x in re.findall(r'<p class="txt[^>]*>(.*?)</p>', b, re.S)]
            if len(p) < 3 or p[0].startswith("[안내]"):
                continue
            s, e = _days(p[2])
            img = re.search(r'<img src="(/board/[^"]+)"', b)
            title = re.sub(r"^(\[(대관|기획|기획전시|공연|전시)\]\s*)+", "", p[0])
            if s and title:
                out.append({"title": title, "addr": p[1], "start": s, "end": e, "id": "cf" + no, "kind": kind,
                            "img": "https://www.pajucf.or.kr" + img.group(1) if img else "",
                            "url": f"{CF}{page[:4]}_view.php?no={no}"})
    if not cards:
        raise RuntimeError("파주문화재단 목록 모양이 바뀌었습니다")
    return out


def paju_tour():
    """파주시 '이달의 문화행사' 중 축제(1001)·전시(1003)·공연(1004)"""
    out, cards = [], 0
    for cd, kind in (("1004", "공연"), ("1003", "전시"), ("1001", "축제")):
        h = _page(f"{TOUR}/user/link/cultural/BD_selectCulturalList.do?q_cultClassCd={cd}")
        for b in re.findall(r"<li>(.*?)</li>", h, re.S):
            no = re.search(r"jsCulturalView\((\d+)\)", b)
            if not no:
                continue
            cards += 1
            t = re.search(r'<span class="titl">(.*?)</span>', b, re.S)
            title = re.sub(r"^\[[^\]]*\]\s*", "", _text(t.group(1))) if t else ""
            when = re.search(r"행사 :</strong>([^<]*)", b)
            place = re.search(r"장소 :</strong>(.*?)</em>", b, re.S)
            img = re.search(r'<img src="(/upload/[^"]+)"', b)
            s, e = _days(when.group(1) if when else "")
            if s and title:
                out.append({"title": title, "addr": _text(place.group(1)) if place else "", "start": s, "end": e, "id": "tour" + no.group(1),
                            "kind": kind, "img": TOUR + img.group(1).replace("//", "/") if img else "",
                            "url": f"{TOUR}/user/link/cultural/BD_selectCulturalView.do?cultMstSn={no.group(1)}"})
    if not cards:
        raise RuntimeError("파주시 문화행사 목록 모양이 바뀌었습니다")
    return out


def paju_events(key):
    """축제·공연·전시를 출처마다 따로 받는다. 못 받은 출처는 지난번에 받은 것을 이어 쓴다
    (자동 갱신이 해외 서버에서 돌아 국내 공공 사이트 접속이 자주 끊기기 때문)."""
    now = now_kst()
    month0 = now.replace(day=1)
    nxt = (month0 + timedelta(days=32)).replace(day=1)
    m0, m1 = month0.strftime("%Y%m%d"), ((nxt + timedelta(days=32)).replace(day=1) - timedelta(days=1)).strftime("%Y%m%d")
    fest = {"month": now.month, "month2": nxt.month, "items": [], "need_key": not key, "src": {}, "errors": {}}
    jobs = {"cf": paju_cf, "tour": paju_tour}
    if key:
        jobs["fest"] = lambda: festivals(key)["items"]
    got = {}

    def one(name, fn):
        try:
            got[name] = {"at": now.strftime("%Y-%m-%d %H:%M"), "items": fn()}
        except Exception as e:
            fest["errors"][name] = (str(e) or type(e).__name__)[:200]

    ths = [threading.Thread(target=one, args=x, daemon=True) for x in jobs.items()]
    for t in ths:
        t.start()
    for t in ths:
        t.join(130)
    prev = {}
    if len(got) < 3:
        try:
            prev = json.loads(_page("https://news.rajin.live/paju_fest.json", 10)).get("src") or {}
        except Exception as e:
            print("지난 행사 자료를 못 읽음:", e)
    for name in ("fest", "cf", "tour"):        # 앞의 것 우선 (겹치면 뒤의 것을 뺀다)
        if name not in got and name in jobs:
            fest["errors"].setdefault(name, "시간 초과")
        src = got.get(name) or prev.get(name)
        if not src:
            continue
        its = [x for x in src.get("items", []) if x.get("start", "") <= m1 and x.get("end", "") >= m0]
        fest["src"][name] = {"at": src.get("at", ""), "items": its}
        fest["items"] += its
    today = now.strftime("%Y%m%d")
    fest["items"] = sorted(fest["items"], key=lambda x: (x["end"] < today, x["start"]))[:100]
    return fest


# 전국 주요 도시 (이름, 위도, 경도) — 지도 위 위치에도 씀
CITIES = [("서울", 37.5665, 126.9780), ("인천", 37.4563, 126.7052), ("파주", 37.7183, 126.7580), ("수원", 37.2636, 127.0286), ("춘천", 37.8813, 127.7298),
          ("강릉", 37.7519, 128.8761), ("청주", 36.6424, 127.4890), ("대전", 36.3504, 127.3845), ("전주", 35.8242, 127.1480), ("광주", 35.1595, 126.8526),
          ("대구", 35.8714, 128.6014), ("울산", 35.5384, 129.3114), ("부산", 35.1796, 129.0756), ("제주", 33.4996, 126.5312), ("안동", 36.5684, 128.7294), ("목포", 34.8118, 126.3922)]


def nation(key):
    """전국 날씨: 도시마다 초단기실황(기온) + 초단기예보(하늘)"""
    out = []

    def one(name, lat, lon):
        nx, ny = grid(lat, lon)
        try:
            n = ncst(key, nx, ny)
            u = ultra(key, nx, ny)
            k = sorted(u)[0] if u else None
            out.append({"name": name, "lat": lat, "lon": lon, "t": n.get("T1H"), "rn": n.get("RN1"), "pty": n.get("PTY"),
                        "sky": (u[k].get("SKY") if k else None), "upty": (u[k].get("PTY") if k else None)})
        except Exception as e:
            out.append({"name": name, "lat": lat, "lon": lon, "err": str(e)[:80]})

    ths = [threading.Thread(target=one, args=c, daemon=True) for c in CITIES]
    for t in ths:
        t.start()
    for t in ths:
        t.join(40)
    order = [c[0] for c in CITIES]
    return sorted(out, key=lambda x: order.index(x["name"]))


def past(key, days=7):
    """지난 날씨: 기상청 종관기상관측(ASOS) 일자료 — 파주와 가장 가까운 문산(99) 관측소. 어제까지."""
    now = now_kst()
    end, start = now - timedelta(days=1), now - timedelta(days=days)
    it = items(get("http://apis.data.go.kr/1360000/AsosDalyInfoService/getWthrDataList",
                   {"serviceKey": key, "pageNo": 1, "numOfRows": 31, "dataType": "JSON", "dataCd": "ASOS", "dateCd": "DAY",
                    "startDt": start.strftime("%Y%m%d"), "endDt": end.strftime("%Y%m%d"), "stnIds": "99"}))
    return [{k: r.get(k) for k in ("tm", "avgTa", "minTa", "maxTa", "sumRn", "avgRhm", "avgWs", "sumSsHr", "ddMes", "iscs")} for r in it]


def collect():
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    nx, ny = grid(LOC["lat"], LOC["lon"])
    res = {"loc": {"name": LOC["name"], "lat": LOC["lat"], "lon": LOC["lon"], "nx": nx, "ny": ny, "air_station": LOC["air_station"]},
           "need_key": not key, "errors": {}, "built": datetime.now(KST).isoformat(timespec="seconds")}
    jobs = {"news": news}
    if key:
        jobs.update(ncst=lambda: ncst(key, nx, ny), ultra=lambda: ultra(key, nx, ny), vilage=lambda: vilage(key, nx, ny),
                    mid=lambda: mid(key), air=lambda: air(key), uv=lambda: uv(key), nation=lambda: nation(key), past=lambda: past(key, 15))

    def one(name, fn):
        try:
            res[name] = fn()
        except Exception as e:  # 한 곳이 실패해도 나머지는 보여 준다
            res["errors"][name] = (str(e) or type(e).__name__)[:200]

    ths = [threading.Thread(target=one, args=(n, f), daemon=True) for n, f in jobs.items()]
    for t in ths:
        t.start()
    for t in ths:
        t.join(40)
    return res


def build(out_dir):
    """site/weather.json 저장. 실패해도 뉴스 사이트 생성은 계속되도록 예외를 밖으로 내지 않는다."""
    t0 = time.time()
    try:
        d = collect()
        with open(os.path.join(out_dir, "weather.json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
        print(f"날씨: {'열쇠 없음' if d['need_key'] else '받음'} · 오류 {list(d['errors']) or '없음'} · {time.time() - t0:.1f}초")
        key = os.environ.get("DATA_GO_KR_KEY", "").strip()
        fest = paju_events(key)
        try:                           # 직접 적은 행사 (paju_fest_extra.json) — 두 API에 없는 것 보충
            ex = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "paju_fest_extra.json"), encoding="utf-8")).get("items", [])
            m0 = now_kst().replace(day=1).strftime("%Y%m%d")
            m1 = ((now_kst().replace(day=1) + timedelta(days=62)).replace(day=1) - timedelta(days=1)).strftime("%Y%m%d")
            names = {x["title"].replace(" ", "") for x in fest["items"]}
            add = [x for x in ex if x.get("end", "") >= m0 and x.get("start", "") <= m1 and x["title"].replace(" ", "") not in names]
            for x in add:   # 직접 적은 포스터는 남의 서버가 외부 연결을 막을 수 있어 사이트에 복사해 둔다
                if x.get("img", "").startswith("https://"):
                    try:
                        import hashlib
                        nm = "fest_" + hashlib.md5(x["img"].encode()).hexdigest()[:12] + os.path.splitext(x["img"].split("?")[0])[1][:5]
                        req = urllib.request.Request(x["img"], headers={"User-Agent": "Mozilla/5.0", "Referer": x.get("url") or x["img"]})
                        with urllib.request.urlopen(req, timeout=20) as r:
                            data = r.read()
                        if len(data) > 2000:
                            open(os.path.join(out_dir, nm), "wb").write(data)
                            x["img"] = nm
                    except Exception as e:
                        print("포스터 복사 실패:", x["title"], e)
            if add:
                today = now_kst().strftime("%Y%m%d")
                fest["items"] = sorted(fest["items"] + add, key=lambda x: (x["end"] < today, x["start"]))
        except Exception as e:
            print("직접 적은 행사 읽기 실패:", e)
        # 같은 행사 겹침 빼기: 연도·괄호말·띄어쓰기·기호를 떼고 같은 이름이면 하나만 (앞의 것 = 관광공사 자료 우선)
        import re as _re
        def _k(t):
            t = _re.sub(r"&[a-z]+;|\[[^\]]*\]|\([^)]*\)", "", t.lower())
            return _re.sub(r"(19|20)\d{2}|제\d+회|[^0-9a-z가-힣]", "", t)
        def _lcs(a, b):   # 가장 긴 공통 글자 줄 길이
            best = 0
            for i in range(len(a)):
                for j in range(i + best + 1, len(a) + 1):
                    if a[i:j] in b:
                        best = j - i
                    else:
                        break
            return best
        uniq = []
        for x in fest["items"]:
            k = _k(x["title"])
            dup = False
            for y in uniq:
                ky = _k(y["title"])
                over = x["start"] <= y.get("end", y["start"]) and y["start"] <= x.get("end", x["start"])
                if k and (k == ky or (over and _lcs(k, ky) >= 7)):   # 이름이 같거나, 기간이 겹치며 7글자 넘게 같은 이름(예: 쏙쏙들이페스티벌)
                    dup = True; break
            if not dup:
                uniq.append(x)
        fest["items"] = uniq
        with open(os.path.join(out_dir, "paju_fest.json"), "w", encoding="utf-8") as f:
            json.dump(fest, f, ensure_ascii=False, separators=(",", ":"))
        print(f"파주 축제·행사: {len(fest['items'])}건 · " + ", ".join(f"{k} {len(v['items'])}건({v['at']})" for k, v in fest["src"].items())
              + (f" · 오류 {fest['errors']}" if fest["errors"] else ""))
    except Exception as e:
        print("날씨 실패:", e)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, "site")
    os.makedirs(out, exist_ok=True)
    build(out)
