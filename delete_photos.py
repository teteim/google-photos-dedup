# -*- coding: utf-8 -*-
"""
구글 포토 자동 삭제 (휴지통으로 이동)

사용법:
    python delete_photos.py 지울목록_확실.txt [--limit 10] [--delay 1.5]

- 목록에 있는 구글 포토 주소를 하나씩 열어서 '휴지통으로 이동'을 누릅니다.
- 휴지통에 60일 동안 남으니 잘못 지워도 되살릴 수 있어요.
- 지운 주소는 '지운기록.txt'에 적혀서, 다시 실행하면 이어서 합니다.
- 멈추려면 이 검은 창에서 Ctrl+C.
"""
import argparse
import os
import random
import sys
import time

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR = os.path.join(HERE, "구글포토_자동화_프로필")
DONE_LOG = os.path.join(HERE, "지운기록.txt")
FAIL_LOG = os.path.join(HERE, "실패기록.txt")
SHOT_DIR = os.path.join(HERE, "실패화면")
SKIP_LOG = os.path.join(HERE, "건너뜀기록.txt")
SKIPPED = "연속 촬영(버스트) 사진이라 건너뜀"
BURST_MARKS = ["버스트 썸네일", "Burst thumbnail"]           # 연속 촬영 사진 표시
ONLY_THIS = ["현재 사진만 해당", "Only this photo"]            # 버스트 메뉴의 '이 사진만' (영어는 추정)
COOLDOWN_MIN = 10  # 연속 실패 시 쉬는 시간(분)

# 구글 포토 화면 언어별 버튼 이름 (한국어는 실제 확인, 영어는 추정값)
TOOLBAR_LABELS = ["휴지통으로 이동", "Move to trash", "Delete"]
CONFIRM_LABELS = ["휴지통으로 이동", "Move to trash"]
MAX_FAIL_IN_ROW = 5
BURST_MODE = {"current": False}


def read_list(path):
    urls = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            url = line.split("\t")[-1]
            if url.startswith("https://photos.google.com/"):
                urls.append(url)
    return list(dict.fromkeys(urls))  # 중복 제거, 순서 유지


def read_done():
    done = set()
    for path in [DONE_LOG] + ([SKIP_LOG] if not BURST_MODE["current"] else []):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                done |= {l.strip() for l in f if l.strip()}
    return done


def append(path, text):
    with open(path, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def safe_goto(page, url, timeout=30000):
    """구글이 중간에 주소를 바꿔도(리다이렉트) 멈추지 않게"""
    for attempt in range(3):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            return
        except Exception as e:
            if "interrupted by another navigation" in str(e) or "ERR_ABORTED" in str(e):
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=timeout)
                except Exception:
                    pass
                return
            if attempt == 2:
                raise
            time.sleep(2)


def logged_in(page):
    u = page.url
    return "photos.google.com" in u and "/about" not in u and "accounts.google.com" not in u


def ensure_login(page):
    safe_goto(page, "https://photos.google.com/")
    time.sleep(3)
    if not logged_in(page):
        print()
        print("=" * 50)
        print(" 처음 한 번만: 열린 크롬 창에서 구글에 직접 로그인해 주세요.")
        print(" 구글 포토 화면이 보이면 여기서 엔터를 누르세요.")
        print("=" * 50)
        input()
        safe_goto(page, "https://photos.google.com/")
        time.sleep(3)
        if not logged_in(page):
            print("로그인이 확인되지 않았어요. 다시 실행해 주세요.")
            sys.exit(1)


def trash_one(page, url):
    """한 장 지우기 1회 시도. 성공하면 None, 실패하면 이유 문자열"""
    safe_goto(page, url)
    if "/photo/" not in page.url:
        return "사진 페이지가 아님 (이미 지워졌거나 주소가 바뀜)"
    # 주의: 사진 화면에서 Esc를 누르면 사진에서 나가버리므로 누르지 않음

    burst = page.locator(", ".join(f'button[aria-label^="{m}"]' for m in BURST_MARKS))
    if burst.count() and not BURST_MODE["current"]:
        return SKIPPED

    sel = ", ".join(f'button[aria-label="{l}"]:visible' for l in TOOLBAR_LABELS)
    btn = page.locator(sel)
    try:
        btn.first.wait_for(state="visible", timeout=15000)
    except PWTimeout:
        return "휴지통 버튼 없음 (이미 지워졌거나, 공유받은 사진이라 못 지움)"

    dialog = page.locator('[role="dialog"]:visible, [role="alertdialog"]:visible')
    menu = page.locator('[role="menu"]:visible').filter(has_text=ONLY_THIS[0]).or_(
        page.locator('[role="menu"]:visible').filter(has_text=ONLY_THIS[1]))
    either = dialog.or_(menu)
    def press_trash():
        if "/photo/" not in page.url:  # 사진 화면에서 벗어났으면 누르지 않음
            raise PWTimeout("사진 화면이 아님")
        page.mouse.move(640, 300)   # 마우스를 움직여 숨은 도구 막대를 보이게
        page.mouse.move(1100, 30)
        btn.first.click(timeout=8000)

    press_trash()
    try:
        either.first.wait_for(state="visible", timeout=6000)
    except PWTimeout:
        # 버튼이 안 먹었으면 잠깐 기다렸다 한 번 더 누르기
        time.sleep(1.5)
        try:
            press_trash()
            either.first.wait_for(state="visible", timeout=6000)
        except PWTimeout:
            return "확인 창이 안 뜸"

    if menu.count():
        # 연속 촬영 사진: '사진 총 N장'은 절대 누르지 않음
        if not BURST_MODE["current"]:
            page.keyboard.press("Escape")
            return SKIPPED
        item = None
        for label in ONLY_THIS:
            c = menu.first.get_by_role("menuitem", name=label, exact=True)
            if c.count():
                item = c.first
                break
        if item is None:
            page.keyboard.press("Escape")
            return "버스트 메뉴에서 '현재 사진만'을 못 찾음"
        item.click()
        try:
            menu.first.wait_for(state="hidden", timeout=10000)
        except PWTimeout:
            return "버스트 메뉴가 안 닫힘"
        try:  # 확인 창이 한 번 더 뜨는 경우 대비
            dialog.first.wait_for(state="visible", timeout=3000)
        except PWTimeout:
            time.sleep(0.8)
            return None
    confirm = None
    for label in CONFIRM_LABELS:
        c = dialog.first.get_by_role("button", name=label, exact=True)
        if c.count():
            confirm = c.first
            break
    if confirm is None:
        page.keyboard.press("Escape")
        return "확인 버튼을 못 찾음 (화면 언어/구성이 다름)"
    confirm.click()

    try:
        dialog.first.wait_for(state="hidden", timeout=15000)
    except PWTimeout:
        return "확인 창이 안 닫힘"
    time.sleep(0.8)
    return None


def trash_with_retry(page, url, n, tries=3):
    """실패하면 새로고침 후 최대 3번까지 다시 시도. 끝내 실패하면 화면을 캡처해 둠"""
    reason = None
    for t in range(tries):
        try:
            reason = trash_one(page, url)
        except Exception as e:
            reason = f"오류: {type(e).__name__}"
        if reason is None or reason == SKIPPED or reason.startswith("사진 페이지가 아님") or reason.startswith("휴지통 버튼 없음"):
            return reason
        time.sleep(3 + 3 * t)
    try:
        os.makedirs(SHOT_DIR, exist_ok=True)
        page.screenshot(path=os.path.join(SHOT_DIR, f"{n:05d}.png"))
    except Exception:
        pass
    return reason


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("listfile", help="결과 페이지에서 내보낸 지울목록 txt")
    ap.add_argument("--limit", type=int, default=10, help="이번에 지울 최대 장수 (0이면 전부)")
    ap.add_argument("--burst", choices=["skip", "current"], default="skip",
                    help="연속 촬영 사진: skip=건너뛰기(기본), current=그 사진 한 장만 지우기")
    ap.add_argument("--delay", type=float, default=1.5, help="한 장 지우고 쉬는 시간(초)")
    args = ap.parse_args()
    BURST_MODE["current"] = args.burst == "current"

    urls = read_list(args.listfile)
    done = read_done()
    todo = [u for u in urls if u not in done]
    if args.limit > 0:
        todo = todo[: args.limit]
    print(f"목록 {len(urls):,}장 · 이미 지운 것 {len(urls) - len([u for u in urls if u not in done]):,}장 · 이번에 지울 것 {len(todo):,}장")
    if not todo:
        print("지울 게 없어요.")
        return

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            PROFILE_DIR,
            channel="chrome",
            headless=False,
            ignore_default_args=["--enable-automation"],
            args=["--disable-blink-features=AutomationControlled"],
            viewport={"width": 1280, "height": 850},
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        ensure_login(page)

        ok = fail = fail_row = skip = 0
        finished = False
        cooldowns = 0
        start = time.time()
        try:
            for i, url in enumerate(todo, 1):
                reason = trash_with_retry(page, url, i)
                if reason == SKIPPED:
                    skip += 1
                    append(SKIP_LOG, url)
                elif reason is None:
                    ok += 1
                    fail_row = 0
                    cooldowns = 0
                    append(DONE_LOG, url)
                else:
                    fail += 1
                    fail_row += 1
                    append(FAIL_LOG, f"{url}\t{reason}")
                el = time.time() - start
                left = (el / i) * (len(todo) - i)
                print(f"[{i:,}/{len(todo):,}] 성공 {ok:,} · 실패 {fail:,} · 건너뜀 {skip:,} · 남은 시간 약 {int(left//3600)}시간 {int(left%3600//60)}분"
                      + (f"  ← {reason}" if reason else ""), flush=True)
                if fail_row >= MAX_FAIL_IN_ROW:
                    if cooldowns >= 2:
                        print(f"\n쉬었다 해도 계속 실패해서 멈췄어요. '실패화면' 폴더의 캡처를 Claude에게 보여주세요.")
                        break
                    cooldowns += 1
                    fail_row = 0
                    print(f"\n연속 {MAX_FAIL_IN_ROW}번 실패 → 구글이 잠깐 막았을 수 있어서 {COOLDOWN_MIN}분 쉬었다가 다시 할게요...")
                    time.sleep(COOLDOWN_MIN * 60)
                    safe_goto(page, "https://photos.google.com/")
                    time.sleep(3)
                time.sleep(args.delay + random.uniform(0, 0.7))
            else:
                finished = True
        except KeyboardInterrupt:
            print("\n멈췄어요. 다시 실행하면 이어서 해요.")
        try:
            ctx.close()
        except Exception:
            pass  # Ctrl+C로 크롬이 먼저 꺼진 경우

    if finished:
        print(f"\n전부 끝났어요! 휴지통으로 이동 {ok:,}장, 실패 {fail:,}장, 연속 촬영이라 건너뜀 {skip:,}장")
    else:
        print(f"\n중간에 멈췄어요 (다시 실행하면 이어서 해요). 이번에 휴지통으로 이동 {ok:,}장, 실패 {fail:,}장, 건너뜀 {skip:,}장")
    if fail:
        print("실패한 사진은 '실패기록.txt'에 있어요. 다시 실행하면 실패한 사진도 다시 시도해요.")


if __name__ == "__main__":
    main()
