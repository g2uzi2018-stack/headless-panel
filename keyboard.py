import asyncio
import logging

from evdev import InputDevice, ecodes as codes


NAVIGATION = {
    codes.KEY_LEFT: "left", codes.KEY_RIGHT: "right", codes.KEY_UP: "up", codes.KEY_DOWN: "down",
    codes.KEY_ENTER: "enter", codes.KEY_KPENTER: "enter", codes.KEY_ESC: "escape",
    codes.KEY_BACKSPACE: "backspace",
}
CHARACTERS = {
    getattr(codes, f"KEY_{letter.upper()}"): (letter, letter.upper())
    for letter in "abcdefghijklmnopqrstuvwxyz"
}
CHARACTERS.update({
    getattr(codes, f"KEY_{digit}"): (digit, shifted)
    for digit, shifted in zip("1234567890", "!@#$%^&*()")
})
CHARACTERS.update({
    codes.KEY_SPACE: (" ", " "), codes.KEY_MINUS: ("-", "_"), codes.KEY_EQUAL: ("=", "+"),
    codes.KEY_LEFTBRACE: ("[", "{"), codes.KEY_RIGHTBRACE: ("]", "}"),
    codes.KEY_BACKSLASH: ("\\", "|"), codes.KEY_SEMICOLON: (";", ":"),
    codes.KEY_APOSTROPHE: ("'", '"'), codes.KEY_GRAVE: ("`", "~"),
    codes.KEY_COMMA: (",", "<"), codes.KEY_DOT: (".", ">"), codes.KEY_SLASH: ("/", "?"),
})
SHIFT = {codes.KEY_LEFTSHIFT, codes.KEY_RIGHTSHIFT}


async def keyboard_loop(path, handle):
    last_error = None
    while True:
        try:
            keyboard = InputDevice(path)
            try:
                with keyboard.grab_context():
                    last_error = None
                    await read_keys(keyboard, handle)
            finally:
                keyboard.close()
        except OSError as error:
            if str(error) != last_error:
                logging.warning("Keyboard %s: %s", path, error)
                last_error = str(error)
            await asyncio.sleep(2)


async def read_keys(keyboard, handle):
    shifts = set()
    caps = codes.LED_CAPSL in keyboard.leds()
    async for event in keyboard.async_read_loop():
        if event.type != codes.EV_KEY:
            continue
        key, state = event.code, event.value
        if key in SHIFT:
            if state == 1:
                shifts.add(key)
            elif state == 0:
                shifts.discard(key)
        if key == codes.KEY_CAPSLOCK and state == 1:
            caps = not caps
        if state == 0:
            continue
        text = ""
        if key in CHARACTERS:
            normal, shifted = CHARACTERS[key]
            is_shifted = bool(shifts) ^ (caps and normal.isalpha())
            text = shifted if is_shifted else normal
        handle(NAVIGATION.get(key, "text"), text, state == 2)
