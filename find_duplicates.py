# -*- coding: utf-8 -*-
"""
구글 포토 중복 사진 찾기 (테이크아웃 폴더용)

사용법:
    python find_duplicates.py "테이크아웃_압축푼_폴더" [--threshold 6]

결과:
    폴더 안에 '중복정리_결과' 폴더가 생기고, 그 안의 report.html 을 열면 됩니다.

사진은 절대 지우거나 옮기지 않습니다. 읽기만 합니다.
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone

from PIL import Image, ImageOps
import imagehash

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIC_OK = True
except Exception:
    HEIC_OK = False

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".3gp", ".avi", ".mkv"}
EDITED_SUFFIXES = ["-edited", "-수정됨", "-편집됨"]
OUT_DIR_NAME = "중복정리_결과"
CACHE_NAME = "cache.json"


# ---------------------------------------------------------------- 날짜 찾기
def find_sidecar(path):
    """테이크아웃은 사진 옆에 촬영 날짜가 든 .json 파일을 둡니다. 이름 규칙이 제각각이라 여러 개 시도."""
    folder, name = os.path.split(path)
    candidates = [
        name + ".supplemental-metadata.json",
        name + ".json",
    ]
    # 이름이 길면 잘린 형태로 저장되기도 함
    candidates += [name[:46] + ".json"]
    for c in candidates:
        p = os.path.join(folder, c)
        if os.path.exists(p):
            return p
    # 접두어로 시작하는 json 찾기 (예: IMG_1234.JPG.supplemental-meta.json)
    try:
        for f in os.listdir(folder):
            if f.endswith(".json") and f.startswith(name[:40]) and f != name:
                return os.path.join(folder, f)
    except OSError:
        pass
    return None


def get_taken_time(path, img=None):
    sc = find_sidecar(path)
    if sc:
        try:
            with open(sc, encoding="utf-8") as f:
                ts = int(json.load(f)["photoTakenTime"]["timestamp"])
            if ts > 0:
                return ts
        except Exception:
            pass
    if img is not None:
        try:
            exif = img.getexif()
            raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
            if raw:
                return int(datetime.strptime(str(raw)[:19], "%Y:%m:%d %H:%M:%S").timestamp())
        except Exception:
            pass
    return int(os.path.getmtime(path))


# ---------------------------------------------------------------- 파일 하나 분석
def md5_of(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def analyze(path):
    ext = os.path.splitext(path)[1].lower()
    info = {"path": path, "size": os.path.getsize(path), "md5": md5_of(path),
            "kind": "video" if ext in VIDEO_EXT else "photo"}
    if info["kind"] == "video":
        info["time"] = get_taken_time(path)
        return info
    try:
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            info["w"], info["h"] = img.size
            info["time"] = get_taken_time(path, img)
            rgb = img.convert("RGB")
            info["phash"] = str(imagehash.phash(rgb))
            thumb = rgb.copy()
            thumb.thumbnail((360, 360))
            info["_thumb"] = thumb
    except Exception as e:
        info["error"] = str(e)
        info["time"] = int(os.path.getmtime(path))
    return info


def analyze_and_thumb(args):
    path, thumb_dir = args
    info = analyze(path)
    thumb = info.pop("_thumb", None)
    if thumb is not None:
        tname = info["md5"] + ".jpg"
        tpath = os.path.join(thumb_dir, tname)
        if not os.path.exists(tpath):
            thumb.save(tpath, "JPEG", quality=80)
        info["thumb"] = tname
    return info


# ---------------------------------------------------------------- 그룹 만들기
class UnionFind:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def base_name(path):
    stem, ext = os.path.splitext(os.path.basename(path))
    for s in EDITED_SUFFIXES:
        if stem.endswith(s):
            stem = stem[: -len(s)]
    stem = re.sub(r"\(\d+\)$", "", stem)
    return stem.lower()


def collapse_same_item(items):
    """
    테이크아웃 특성상 구글 포토에서는 '사진 1장'인데 파일이 여러 개 나오는 경우가 있음:
      1) 같은 사진이 앨범 폴더와 'Photos from 2023' 폴더에 똑같이 들어감 (내용 완전 동일)
      2) 원본과 '-edited / -수정됨' 파일이 따로 나옴 (구글 포토에선 1장)
    이런 건 진짜 중복이 아니니 하나로 합칩니다.
    """
    by_md5 = {}
    for it in items:
        by_md5.setdefault(it["md5"], []).append(it)
    merged = []
    for group in by_md5.values():
        rep = dict(group[0])
        rep["copies"] = [g["path"] for g in group]
        merged.append(rep)

    # 원본 + 수정본 짝 합치기 (같은 폴더, 같은 기본 이름)
    by_key = {}
    for it in merged:
        key = (os.path.dirname(it["path"]), base_name(it["path"]))
        by_key.setdefault(key, []).append(it)
    result = []
    for group in by_key.values():
        if len(group) == 1:
            result.append(group[0])
            continue
        originals = [g for g in group if not any(os.path.splitext(os.path.basename(g["path"]))[0].endswith(s) for s in EDITED_SUFFIXES)]
        edited = [g for g in group if g not in originals]
        if originals and edited:
            # 수정본은 원본에 딸린 것으로 보고 목록에서 뺌
            for o in originals:
                o["has_edited"] = True
            result.extend(originals)
        else:
            result.extend(group)
    return result


def find_groups(items, threshold):
    photos = [it for it in items if it.get("phash")]
    n = len(photos)
    hashes = [int(p["phash"], 16) for p in photos]
    uf = UnionFind(n)

    # 비둘기집 원리: 64비트를 (threshold+1)조각으로 나누면,
    # 차이가 threshold 이하인 두 지문은 최소 한 조각이 완전히 같음 → 그 조각이 같은 것끼리만 비교
    chunks = threshold + 1
    bounds = [round(64 * i / chunks) for i in range(chunks + 1)]
    for c in range(chunks):
        lo, hi = bounds[c], bounds[c + 1]
        mask = (1 << (hi - lo)) - 1
        buckets = {}
        for idx, h in enumerate(hashes):
            buckets.setdefault((h >> lo) & mask, []).append(idx)
        for members in buckets.values():
            if len(members) < 2:
                continue
            if len(members) > 3000:  # 단색/빈 이미지 같은 특이 케이스 보호
                continue
            for i in range(len(members)):
                a = members[i]
                for j in range(i + 1, len(members)):
                    b = members[j]
                    if bin(hashes[a] ^ hashes[b]).count("1") <= threshold:
                        uf.union(a, b)

    groups = {}
    for i in range(n):
        groups.setdefault(uf.find(i), []).append(photos[i])
    return [g for g in groups.values() if len(g) > 1]


def pick_keep(group):
    """남길 사진 추천
    - 일반 사진: 해상도 큰 것 → 파일 큰 것 → 먼저 찍은 것
    - 캡처 묶음: 해상도 큰 것 → 먼저 찍은 것 (캡처는 알림 배너 등 군더더기가 많을수록 파일이 커져서 용량 기준이 안 맞음)"""
    if all(is_screenshot(x) for x in group):
        return max(group, key=lambda x: (x.get("w", 0) * x.get("h", 0), -x.get("time", 0)))
    return max(group, key=lambda x: (x.get("w", 0) * x.get("h", 0), x["size"], -x.get("time", 0)))


# ---------------------------------------------------------------- 결과 페이지
def fmt_time(ts):
    d = datetime.fromtimestamp(ts)
    return f"{d.year}년 {d.month}월 {d.day}일 {d.hour:02d}:{d.minute:02d}"


def fmt_size(n):
    return f"{n/1024/1024:.1f}MB" if n >= 1024 * 1024 else f"{n/1024:.0f}KB"


def google_url(item):
    """테이크아웃 정보 파일(.json)에 적힌 구글 포토 사진 주소 찾기"""
    for p in item.get("copies", [item["path"]]):
        sc = find_sidecar(p)
        if not sc:
            continue
        try:
            with open(sc, encoding="utf-8") as f:
                url = json.load(f).get("url", "")
            if url.startswith("https://photos.google.com/"):
                return url
        except Exception:
            pass
    return ""


SHOT_WORDS = ["screenshot", "screen shot", "스크린샷", "캡처", "캡쳐", "capture"]


def is_screenshot(x):
    """캡처 사진인지 추측: 이름에 screenshot/캡처 등이 있거나, PNG 파일 (아이폰 캡처는 IMG_1234.PNG)"""
    name = os.path.basename(x["path"]).lower()
    if any(w in name for w in SHOT_WORDS):
        return True
    return os.path.splitext(name)[1] == ".png"


def build_report(groups, out_dir, root, total_files, total_items, threshold):
    groups.sort(key=lambda g: min(x["time"] for x in g), reverse=True)
    removable = sum(len(g) - 1 for g in groups)
    shot_groups = [g for g in groups if all(is_screenshot(x) for x in g)]
    shot_removable = sum(len(g) - 1 for g in shot_groups)
    url_found = 0
    cards = []
    for gi, g in enumerate(groups):
        keep = pick_keep(g)
        g_sorted = [keep] + [x for x in g if x is not keep]
        dist = max(bin(int(keep["phash"], 16) ^ int(x["phash"], 16)).count("1") for x in g)
        kind = "완전 똑같아 보임" if dist <= 2 else "거의 비슷함"
        shot = all(is_screenshot(x) for x in g)
        tiles = []
        for ti, x in enumerate(g_sorted):
            is_keep = x is keep
            url = google_url(x)
            if url:
                url_found += 1
            rel = os.path.relpath(x["path"], root)
            extra = " · 수정본 있음" if x.get("has_edited") else ""
            date_only = fmt_time(x["time"]).rsplit(" ", 1)[0]
            open_btn = (f'<a class="open" href="{html.escape(url)}" target="_blank" rel="noopener">구글 포토에서 열기 ↗</a>'
                        if url else f'<span class="nourl">검색: <code>{html.escape(date_only)}</code></span>')
            tiles.append(f"""
            <div class="tile {'keep' if is_keep else 'del'}" data-t="{ti}" data-url="{html.escape(url)}">
              <img loading="lazy" src="thumbs/{x['thumb']}" alt="" title="누르면 남기기/지우기 바뀜">
              <div class="badge"></div>
              <div class="meta">
                <b>{html.escape(fmt_time(x['time']))}</b><br>
                {x.get('w','?')}×{x.get('h','?')} · {fmt_size(x['size'])}{extra}<br>
                <span class="path" title="{html.escape(rel)}">{html.escape(os.path.basename(x['path']))}</span><br>
                {open_btn}
              </div>
            </div>""")
        cards.append(f"""
        <section class="group" data-id="g{gi}" data-sure="{1 if dist <= 2 else 0}" data-shot="{1 if shot else 0}">
          <header>
            <span class="gtitle">묶음 {gi+1} · {len(g)}장 · {kind}</span>{'<span class="shotbadge">📱 캡처</span>' if shot else ''}
            <button class="openall">지울 사진 모두 열기</button>
            <label><input type="checkbox" class="done"> 정리 완료</label>
          </header>
          <div class="tiles">{''.join(tiles)}</div>
        </section>""")

    page = f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<title>중복 사진 정리</title>
<style>
 body{{font-family:-apple-system,"Malgun Gothic",sans-serif;margin:0;background:#f4f4f5;color:#18181b}}
 .top{{position:sticky;top:0;background:#fff;padding:14px 20px;border-bottom:1px solid #e4e4e7;z-index:5}}
 .top h1{{font-size:20px;margin:0 0 6px}}
 .top p{{margin:2px 0;font-size:14px;color:#52525b}}
 .bar{{height:8px;background:#e4e4e7;border-radius:4px;margin-top:8px;overflow:hidden}}
 .bar div{{height:100%;background:#16a34a;width:0}}
 .filters{{margin-top:8px;font-size:14px}}
 main{{padding:16px 20px;max-width:1400px;margin:auto}}
 .group{{background:#fff;border-radius:10px;padding:12px;margin-bottom:14px;box-shadow:0 1px 2px #0001}}
 .group.isdone{{opacity:.35}}
 header{{display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin-bottom:10px;font-size:14px}}
 .gtitle{{font-weight:600}}
 button.openall{{background:#ef4444;color:#fff;border:0;border-radius:6px;padding:6px 12px;font-size:13px;cursor:pointer}}
 button.openall:hover{{background:#dc2626}}
 code{{background:#f4f4f5;padding:1px 5px;border-radius:4px}}
 .tiles{{display:flex;gap:10px;flex-wrap:wrap}}
 .tile{{width:220px;border-radius:8px;overflow:hidden;border:3px solid transparent;position:relative;background:#fafafa}}
 .tile.keep{{border-color:#16a34a}}
 .tile.del{{border-color:#ef4444}}
 .tile img{{width:100%;height:200px;object-fit:contain;background:#111;display:block;cursor:pointer}}
 .badge{{position:absolute;top:6px;left:6px;font-size:12px;padding:2px 8px;border-radius:10px;color:#fff;pointer-events:none}}
 .keep .badge{{background:#16a34a}} .keep .badge::after{{content:"남기기"}}
 .del .badge{{background:#ef4444}} .del .badge::after{{content:"지우기"}}
 .meta{{font-size:12px;padding:6px 8px;line-height:1.6}}
 .path{{color:#71717a;word-break:break-all}}
 a.open{{color:#2563eb;font-weight:600;text-decoration:none}}
 .keep a.open{{color:#71717a;font-weight:400}}
 .hide-done .isdone{{display:none}}
 .shots-only .group[data-shot="0"]{{display:none}}
 .shotbadge{{background:#eef2ff;color:#4338ca;border-radius:10px;padding:2px 8px;font-size:12px;font-weight:600}}
 button.exp.shot{{background:#4338ca}}
 button.exp{{background:#18181b;color:#fff;border:0;border-radius:6px;padding:5px 10px;font-size:13px;cursor:pointer}}
</style></head><body>
<div class="top">
  <h1>중복 사진 정리</h1>
  <p>파일 {total_files:,}개 → 구글 포토 기준 {total_items:,}장 분석 · 중복 묶음 <b>{len(groups):,}개</b> · 지워도 되는 사진 약 <b>{removable:,}장</b> (기준값 {threshold})</p>
  <p>캡처 사진 묶음 <b>{len(shot_groups):,}개</b> · 지워도 되는 캡처 약 <b>{shot_removable:,}장</b></p>
  <p>① 사진을 누르면 <b style="color:#16a34a">남기기</b> ↔ <b style="color:#ef4444">지우기</b>가 바뀌어요 ② <b>지울 목록 내보내기</b> → 받은 txt를 <b>지우기.bat</b>에 끌어다 놓기</p>
  <div class="bar"><div id="prog"></div></div>
  <div class="filters"><label><input type="checkbox" id="hideDone"> 완료한 묶음 숨기기</label>
   &nbsp;<label><input type="checkbox" id="shotsOnly"> 📱 캡처 묶음만 보기</label> <span id="cnt"></span>
   &nbsp; <button class="exp" data-mode="sure">지울 목록 내보내기 (완전 똑같은 것만)</button>
   <button class="exp shot" data-mode="shots">지울 목록 내보내기 (캡처, 거의 비슷함까지)</button>
   <button class="exp" data-mode="all">지울 목록 내보내기 (전체)</button></div>
</div>
<main>{''.join(cards) if cards else '<p>중복 사진을 찾지 못했어요.</p>'}</main>
<script>
 const KEY='dedup-state-v2';
 let st={{done:{{}},pick:{{}}}};
 try{{const s=JSON.parse(localStorage.getItem(KEY)||'null'); if(s&&s.done) st=s;}}catch(e){{}}
 const groups=[...document.querySelectorAll('.group')];
 function save(){{try{{localStorage.setItem(KEY,JSON.stringify(st))}}catch(e){{}}}}
 function refresh(){{
   const n=groups.filter(g=>st.done[g.dataset.id]).length;
   document.getElementById('prog').style.width=(groups.length?100*n/groups.length:0)+'%';
   document.getElementById('cnt').textContent=` · ${{n.toLocaleString()}} / ${{groups.length.toLocaleString()}} 묶음 완료`;
 }}
 groups.forEach(g=>{{
   const id=g.dataset.id, tiles=[...g.querySelectorAll('.tile')];
   const saved=st.pick[id];
   if(saved) tiles.forEach(t=>{{const keep=saved.includes(+t.dataset.t); t.classList.toggle('keep',keep); t.classList.toggle('del',!keep);}});
   tiles.forEach(t=>t.querySelector('img').addEventListener('click',()=>{{
     t.classList.toggle('keep'); t.classList.toggle('del');
     st.pick[id]=tiles.filter(x=>x.classList.contains('keep')).map(x=>+x.dataset.t); save();
   }}));
   const cb=g.querySelector('.done');
   if(st.done[id]){{cb.checked=true;g.classList.add('isdone')}}
   cb.addEventListener('change',()=>{{st.done[id]=cb.checked;g.classList.toggle('isdone',cb.checked);save();refresh()}});
   g.querySelector('.openall').addEventListener('click',()=>{{
     const urls=tiles.filter(t=>t.classList.contains('del')).map(t=>t.dataset.url).filter(Boolean);
     if(!urls.length){{alert('이 묶음에는 구글 포토 주소가 없어요. 사진 아래 날짜로 검색해 주세요.');return;}}
     let blocked=false;
     urls.forEach(u=>{{const w=window.open(u,'_blank'); if(!w) blocked=true;}});
     if(blocked) alert('브라우저가 새 탭을 막았어요. 주소창 오른쪽의 팝업 차단 아이콘을 눌러 "항상 허용"으로 바꾼 뒤 다시 눌러 주세요.');
   }});
 }});
 document.querySelectorAll('button.exp').forEach(b=>b.addEventListener('click',()=>{{
   const mode=b.dataset.mode, lines=[];
   groups.forEach(g=>{{
     if(st.done[g.dataset.id]) return;            // 이미 정리 완료한 묶음은 빼기
     if(mode==='sure' && g.dataset.sure!=='1') return;
     if(mode==='shots' && g.dataset.shot!=='1') return;  // 캡처 묶음만
     const tiles=[...g.querySelectorAll('.tile')];
     if(!tiles.some(t=>t.classList.contains('keep'))) return;  // 전부 지우기로 된 묶음은 안전을 위해 빼기
     tiles.filter(t=>t.classList.contains('del')&&t.dataset.url).forEach(t=>lines.push(g.dataset.id+'\\t'+t.dataset.url));
   }});
   if(!lines.length){{alert('내보낼 사진이 없어요.');return;}}
   const blob=new Blob([lines.join('\\n')+'\\n'],{{type:'text/plain'}});
   const a=document.createElement('a'); a.href=URL.createObjectURL(blob);
   a.download={{sure:'지울목록_확실.txt',shots:'지울목록_캡처.txt',all:'지울목록_전체.txt'}}[mode]; a.click();
   alert(lines.length.toLocaleString()+'장을 목록으로 내보냈어요.');
 }}));
 document.getElementById('hideDone').addEventListener('change',e=>document.body.classList.toggle('hide-done',e.target.checked));
 document.getElementById('shotsOnly').addEventListener('change',e=>document.body.classList.toggle('shots-only',e.target.checked));
 refresh();
</script>
</body></html>"""
    path = os.path.join(out_dir, "report.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path, removable, url_found


# ---------------------------------------------------------------- 실행
def main():
    ap = argparse.ArgumentParser(description="구글 포토 테이크아웃 중복 사진 찾기")
    ap.add_argument("folder", help="테이크아웃 압축을 푼 폴더")
    ap.add_argument("--threshold", type=int, default=6,
                    help="얼마나 비슷하면 중복으로 볼지 (0=거의 똑같은 것만, 기본 6, 10=연속 촬영까지 넓게)")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 1))
    args = ap.parse_args()

    root = os.path.abspath(args.folder)
    if not os.path.isdir(root):
        print("폴더를 찾을 수 없어요:", root)
        sys.exit(1)
    out_dir = os.path.join(root, OUT_DIR_NAME)
    thumb_dir = os.path.join(out_dir, "thumbs")
    os.makedirs(thumb_dir, exist_ok=True)

    files = []
    for dp, dn, fn in os.walk(root):
        if OUT_DIR_NAME in dp:
            continue
        for f in fn:
            ext = os.path.splitext(f)[1].lower()
            if ext in PHOTO_EXT or ext in VIDEO_EXT:
                files.append(os.path.join(dp, f))
    print(f"파일 {len(files):,}개를 찾았어요.")
    if not HEIC_OK:
        print("※ HEIC 사진을 읽는 부품(pillow-heif)이 없어서 HEIC는 건너뜁니다.")

    # 이전에 분석한 결과 재사용 (중간에 끊겨도 다시 하면 빠름)
    cache_path = os.path.join(out_dir, CACHE_NAME)
    cache = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    def cache_key(p):
        st = os.stat(p)
        return f"{p}|{st.st_size}|{int(st.st_mtime)}"

    todo = [p for p in files if cache_key(p) not in cache
            or ("thumb" in cache[cache_key(p)] and not os.path.exists(os.path.join(thumb_dir, cache[cache_key(p)]["thumb"])))]
    print(f"새로 분석할 파일 {len(todo):,}개 (나머지는 이전 결과 사용)")

    done = 0
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for info in ex.map(analyze_and_thumb, [(p, thumb_dir) for p in todo], chunksize=16):
            cache[cache_key(info["path"])] = info
            done += 1
            if done % 200 == 0 or done == len(todo):
                print(f"  분석 중... {done:,}/{len(todo):,}", flush=True)
            if done % 2000 == 0:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(cache, f, ensure_ascii=False)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)

    items = [cache[cache_key(p)] for p in files]
    errors = [it for it in items if it.get("error")]
    items = collapse_same_item([it for it in items if not it.get("error")])
    print(f"구글 포토 기준 사진/영상 약 {len(items):,}장 (앨범 폴더 중복·수정본 합친 뒤)")

    groups = find_groups(items, args.threshold)
    report, removable, url_found = build_report(groups, out_dir, root, len(files), len(items), args.threshold)
    if groups and url_found == 0:
        print("※ 구글 포토 주소를 못 찾았어요. 날짜 검색으로 찾아야 해요.")

    if errors:
        with open(os.path.join(out_dir, "읽지못한파일.txt"), "w", encoding="utf-8") as f:
            for e in errors:
                f.write(f"{e['path']}\t{e['error']}\n")
        print(f"※ 읽지 못한 파일 {len(errors)}개 → 읽지못한파일.txt")

    print()
    print(f"끝! 중복 묶음 {len(groups):,}개, 지워도 되는 사진 약 {removable:,}장")
    print("결과 페이지:", report)
    try:
        os.startfile(report)  # 윈도우에서 자동으로 열기
    except Exception:
        pass


if __name__ == "__main__":
    main()
