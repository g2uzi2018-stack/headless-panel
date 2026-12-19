import struct
from time import monotonic

import serial
from PIL import ImageChops
from serial.tools import list_ports


WIDTH, HEIGHT = 160, 80
USB_ID = (0x1A86, 0xFE0C)
HELLO = b"\x00MSNCN"
LCD_ADDRESS = b"\x02\x03\x07\x00\x00\x00"


class Display:
    def __init__(self, port=None):
        if port is None:
            ports = [p.device for p in list_ports.comports() if (p.vid, p.pid) == USB_ID]
            if len(ports) != 1:
                raise serial.SerialException("Connect one MSU2 MINI or specify --port")
            port = ports[0]

        self.link = serial.Serial(port, 921600, rtscts=True, timeout=0.45, write_timeout=1)
        self.previous = None
        self.last_write = 0.0
        try:
            for _ in range(3):
                self.link.write(HELLO)
                if self.link.read_until(HELLO, size=512).endswith(HELLO):
                    return
            raise serial.SerialException(f"No MSU2 handshake on {port}")
        except BaseException:
            # 构造失败时调用方还拿不到 Display，需在这里释放串口。
            self.close()
            raise

    def close(self):
        self.link.close()

    def show(self, frame):
        region = (0, 0, WIDTH, HEIGHT)
        if self.previous is not None:
            region = ImageChops.difference(self.previous, frame).getbbox()
            if region is None:
                if monotonic() - self.last_write < 1:
                    return
                # Touch one unchanged pixel to keep the firmware in host mode.
                region = (0, 0, 1, 1)

        left, top, right, bottom = region
        self.link.reset_input_buffer()
        self.link.write(
            struct.pack(">BBHH", 2, 0, left, top)
            + struct.pack(">BBHH", 2, 1, right - left, bottom - top)
            + LCD_ADDRESS
        )
        self.link.read_until(LCD_ADDRESS, size=512)
        data = rgb565(frame.crop(region))
        for offset in range(0, len(data), 256):
            self.link.write(lcd_page(data[offset : offset + 256]))

        self.previous = frame
        self.last_write = monotonic()


def rgb565(image):
    data = bytearray(image.width * image.height * 2)
    for index, (red, green, blue) in enumerate(image.getdata()):
        pixel = ((red >> 3) << 11) | ((green >> 2) << 5) | (blue >> 3)
        struct.pack_into(">H", data, 2 * index, pixel)
    return data


def lcd_page(data):
    padded = data.ljust(256, b"\x00")
    packet = bytearray()
    for offset in range(0, 256, 4):
        packet.extend((4, offset // 4))
        packet.extend(padded[offset : offset + 4])
    packet.extend(struct.pack(">BBBHB", 2, 3, 8, len(data), 0))
    return packet
