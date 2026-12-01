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

# 구글 포토 화면 언어별 버튼 이름 (한국어는 실제 확인, 영어는 추정값)
TOOLBAR_LABELS = ["휴지통으로 이동", "Move to trash", "Delete"]
CONFIRM_LABELS = ["휴지통으로 이동", "Move to trash"]
MAX_FAIL_IN_ROW = 5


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
    if not os.path.exists(DONE_LOG):
        return set()
    with open(DONE_LOG, encoding="utf-8") as f:
        return {l.strip() for l in f if l.strip()}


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
    """한 장 지우기. 성공하면 None, 실패하면 이유 문자열"""
    safe_goto(page, url)
    if "/photo/" not in page.url:
        return "사진 페이지가 아님 (이미 지워졌거나 주소가 바뀜)"

    sel = ", ".join(f'button[aria-label="{l}"]:visible' for l in TOOLBAR_LABELS)
    btn = page.locator(sel)
    try:
        btn.first.wait_for(state="visible", timeout=15000)
    except PWTimeout:
        return "휴지통 버튼 없음 (이미 지워졌거나, 공유받은 사진이라 못 지움)"
    btn.first.click()

    dialog = page.locator('[role="dialog"]:visible')
    try:
        dialog.first.wait_for(state="visible", timeout=10000)
    except PWTimeout:
        return "확인 창이 안 뜸"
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("listfile", help="결과 페이지에서 내보낸 지울목록 txt")
    ap.add_argument("--limit", type=int, default=10, help="이번에 지울 최대 장수 (0이면 전부)")
    ap.add_argument("--delay", type=float, default=1.5, help="한 장 지우고 쉬는 시간(초)")
    args = ap.parse_args()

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

        ok = fail = fail_row = 0
        start = time.time()
        try:
            for i, url in enumerate(todo, 1):
                try:
                    reason = trash_one(page, url)
                except Exception as e:
                    reason = f"오류: {type(e).__name__}"
                if reason is None:
                    ok += 1
                    fail_row = 0
                    append(DONE_LOG, url)
                else:
                    fail += 1
                    fail_row += 1
                    append(FAIL_LOG, f"{url}\t{reason}")
                el = time.time() - start
                left = (el / i) * (len(todo) - i)
                print(f"[{i:,}/{len(todo):,}] 성공 {ok:,} · 실패 {fail:,} · 남은 시간 약 {int(left//3600)}시간 {int(left%3600//60)}분"
                      + (f"  ← {reason}" if reason else ""), flush=True)
                if fail_row >= MAX_FAIL_IN_ROW:
                    print(f"\n연속 {MAX_FAIL_IN_ROW}번 실패해서 멈췄어요. 구글 화면이 바뀌었거나 잠깐 막혔을 수 있어요.")
                    print("크롬 창 화면을 캡처해서 Claude에게 보여주세요.")
                    break
                time.sleep(args.delay + random.uniform(0, 0.7))
        except KeyboardInterrupt:
            print("\n멈췄어요. 다시 실행하면 이어서 해요.")
        ctx.close()

    print(f"\n끝! 휴지통으로 이동 {ok:,}장, 실패 {fail:,}장")
    if fail:
        print("실패한 사진은 '실패기록.txt'에 있어요.")


if __name__ == "__main__":
    main()
