import sys
import time
import base64
import ctypes
import ctypes.wintypes
import io
import threading
import hashlib

import anthropic
import keyboard
import mss
from PIL import Image, ImageGrab

HOTKEY = "ctrl+shift+q"
MODEL = "claude-haiku-5-5"
MAX_WIDTH = 1600
CLIPBOARD_POLL_INTERVAL = 0.5

VK_CAPITAL = 0x14
KEYEVENTF_KEYUP = 0x0002

keybd_event = ctypes.windll.user32.keybd_event


def toggle_capslock():
    keybd_event(VK_CAPITAL, 0x45, 0, 0)
    keybd_event(VK_CAPITAL, 0x45, KEYEVENTF_KEYUP, 0)


def get_capslock_state():
    return bool(ctypes.windll.user32.GetKeyState(VK_CAPITAL) & 1)


def set_capslock(on: bool):
    if get_capslock_state() != on:
        toggle_capslock()


def blink_capslock(times: int, on_duration=0.3, off_duration=0.3):
    original = get_capslock_state()
    set_capslock(False)
    time.sleep(0.2)

    for i in range(times):
        set_capslock(True)
        time.sleep(on_duration)
        set_capslock(False)
        if i < times - 1:
            time.sleep(off_duration)

    time.sleep(0.2)
    set_capslock(original)


def image_to_b64(pil_img: Image.Image) -> str:
    if pil_img.width > MAX_WIDTH:
        ratio = MAX_WIDTH / pil_img.width
        pil_img = pil_img.resize((MAX_WIDTH, int(pil_img.height * ratio)), Image.LANCZOS)
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG", optimize=True)
    return base64.standard_b64encode(buf.getvalue()).decode("utf-8")


def image_hash(pil_img: Image.Image) -> str:
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    return hashlib.md5(buf.getvalue()).hexdigest()


def take_screenshot() -> str:
    with mss.MSS() as sct:
        monitor = sct.monitors[0]
        img = sct.grab(monitor)
        pil_img = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")
        return image_to_b64(pil_img)


def analyze_screenshot(client: anthropic.Anthropic, image_b64: str) -> int | None:
    response = client.messages.create(
        model=MODEL,
        max_tokens=256,
        system=(
            "You are a quiz answer identifier. You will receive a screenshot of a quiz question "
            "with multiple choice options. Identify which option is the correct answer. "
            "Respond with ONLY a single digit: 1, 2, 3, or 4 (corresponding to the option number). "
            "If the options are labeled A, B, C, D then A=1, B=2, C=3, D=4. "
            "If you cannot determine the answer, respond with 0. "
            "Do not explain. Just the number."
        ),
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": image_b64,
                    },
                },
                {"type": "text", "text": "Which option is the correct answer? Reply with only the option number."},
            ],
        }],
    )

    for block in response.content:
        if block.type == "text":
            text = block.text.strip()
            for ch in text:
                if ch.isdigit() and int(ch) in range(1, 10):
                    return int(ch)
    return None


def process_image(client: anthropic.Anthropic, image_b64: str, source: str):
    t0 = time.time()
    try:
        answer = analyze_screenshot(client, image_b64)
        elapsed = time.time() - t0
        if answer and answer > 0:
            print(f"[+] Answer: option {answer} — blink x{answer} ({elapsed:.1f}s) [{source}]")
            blink_capslock(answer)
        else:
            print(f"[-] Could not determine the answer ({elapsed:.1f}s) [{source}]")
    except Exception as e:
        print(f"[!] Error: {e}")


def on_hotkey(client: anthropic.Anthropic):
    def handler():
        print("\n[*] Full screen captured, analyzing...")
        image_b64 = take_screenshot()
        process_image(client, image_b64, "fullscreen")

    threading.Thread(target=handler, daemon=True).start()


def clipboard_watcher(client: anthropic.Anthropic):
    last_hash = None
    print("[~] Clipboard watcher active — snip a quiz and it auto-analyzes")

    while True:
        try:
            img = ImageGrab.grabclipboard()
            if img is not None and isinstance(img, Image.Image):
                h = image_hash(img)
                if h != last_hash:
                    last_hash = h
                    print("\n[*] New clipboard image detected, analyzing...")
                    image_b64 = image_to_b64(img.convert("RGB"))
                    threading.Thread(
                        target=process_image,
                        args=(client, image_b64, "clipboard"),
                        daemon=True,
                    ).start()
        except Exception:
            pass
        time.sleep(CLIPBOARD_POLL_INTERVAL)


def main():
    api_key = ""
    if len(sys.argv) > 1:
        api_key = sys.argv[1]

    client = anthropic.Anthropic(api_key=api_key, timeout=30.0)

    print("=" * 50)
    print("  Screenshot Quiz Helper")
    print("=" * 50)
    print(f"  Hotkey: {HOTKEY}  |  Model: {MODEL}")
    print("  Caps Lock blinks = answer option number")
    print()
    print("  Two modes:")
    print(f"    1. Press {HOTKEY} = full screen capture")
    print("    2. Snip with Win+Shift+S = auto-detects clipboard")
    print()
    print("  Ctrl+C to quit")
    print("=" * 50)

    keyboard.add_hotkey(HOTKEY, lambda: on_hotkey(client))

    watcher = threading.Thread(target=clipboard_watcher, args=(client,), daemon=True)
    watcher.start()

    try:
        keyboard.wait()
    except KeyboardInterrupt:
        print("\nExiting.")


if __name__ == "__main__":
    main()
