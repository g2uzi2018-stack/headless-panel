# Headless Panel

给无头 Ubuntu 主机使用的 MSU2 MINI 160×80 USB 状态面板。目标系统为 Ubuntu 22.04 和 24.04，支持 ARM64 和 x86_64。程序通过 USB 串口直接绘图，通过 NetworkManager 配置 Wi‑Fi。只看状态时可不接键盘，交互操作需要一把指定的本地键盘。

## 操作

- 主页用 `←` `→` 在 Wi‑Fi 和电池之间切换，按 `Enter` 进入，`Esc` 返回。
- Wi‑Fi 一次显示一个网络。用 `↑` `↓` 切换。信号强度由弧线表示。锁代表加密，勾代表已连接，转圈代表正在连接，红色感叹号代表连接失败或该加密方式暂不支持。
- 按 `Enter` 优先复用当前网卡上 SSID 和加密方式匹配的 NetworkManager 客户端配置。存在多份时，选最近使用的一份。同名的本机热点不会被激活。纯 WPA3 Personal 网络只复用 SAE 配置，PSK/SAE 混合网络可复用两种配置。
- 开放网络可以直接连接。WPA/WPA2/WPA3 Personal 网络没有匹配的配置时会进入密码框，已保存的配置连接失败时可再次按 `Enter` 输入密码。输入时只显示圆点。`Backspace` 删除，`Esc` 取消，`Enter` 提交并回到列表。新连接激活后，程序会请求 NetworkManager 保存配置。WPA3 需要网卡和驱动支持。企业认证和手动输入隐藏 SSID 暂不支持。
- 默认 15 秒无按键就把画面刷黑。第一键只唤醒，Ubuntu 下长按唤醒键产生的连发也不会操作面板。未提交的密码留在内存中，已提交的连接继续。无键盘时请设 `PANEL_IDLE_TIMEOUT=0` 保持常亮，否则刷黑后无法用按键唤醒。原厂 MINI 的背光接固定 3.3 V，因此刷黑后背光仍有供电。

## Windows 实体屏演示

使用 Python 3.10 或更高版本。将小屏接到 Windows，关闭占用其串口的程序，在仓库目录运行：

```powershell
py -m pip install Pillow pyserial
py preview_windows.py --seconds 120
```

保持终端焦点，用方向键、`Enter` 和 `Esc` 操作实体屏。选择 `Workshop-5G` 后输入示例密码 `12345678`，可查看转圈和连接成功图标。电量与网络均为示例数据。演示结束后释放串口，小屏会回到出厂待机状态。可通过 `--port COM6` 指定串口。

## Ubuntu 安装

按下列路径安装，就能直接使用仓库里的 systemd 单元。接入 MSU2 MINI。需要在面板上选择网络或输入密码时，接入一把专用于面板的 USB 键盘。

```sh
sudo apt update
sudo apt install git network-manager python3-venv python3-evdev python3-pil python3-serial fonts-noto-cjk
sudo git clone https://github.com/g2uzi2018-stack/headless-panel.git /opt/headless-panel
sudo python3 -m venv --system-site-packages /opt/headless-panel/.venv
sudo /opt/headless-panel/.venv/bin/python -m pip install 'dbus-next==0.2.3'

ls -l /dev/input/by-id/*-event-kbd
nmcli -f DEVICE,TYPE,STATE device status
```

目标 Wi‑Fi 网卡需由 NetworkManager 管理。Ubuntu Server 上如果状态是 `unmanaged`，先检查该网卡的 Netplan `renderer`。主机配置需要切换时，仅调整目标 Wi‑Fi 网卡。以太网、SSH 和其他网络接口可以沿用原来的配置。

用 `sudoedit /etc/default/headless-panel` 保存下面的配置。systemd 单元要求此文件存在，即使只保存注释也可以。使用键盘时，取消 `PANEL_KEYBOARD` 行的注释并填写实际路径。进程会独占所选键盘，密码输入因此不会同时进入本机控制台。密码支持美式键位的字母、数字和符号。

```sh
# PANEL_KEYBOARD=/dev/input/by-id/usb-Your_Keyboard-event-kbd
# 无键盘时取消下一行的注释，保持常亮。
# PANEL_IDLE_TIMEOUT=0
# 有多块网卡时，明确指定面板控制哪一块 Wi-Fi 网卡。
# PANEL_WIFI_INTERFACE=wlan0
# 有多块小屏时，明确指定串口或 /dev/serial/by-id 下的路径。
# PANEL_PORT=/dev/ttyACM0
# 电池提供程序以普通用户运行时，可改用它能原子写入的路径。
# PANEL_BATTERY_FILE=/run/my-device/battery.json
```

```sh
sudo install -m 644 /opt/headless-panel/headless-panel.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now headless-panel
journalctl -u headless-panel -f
```

更新配置后运行 `sudo systemctl restart headless-panel`。用 `systemctl is-enabled headless-panel` 和 `systemctl is-active headless-panel` 检查开机启用和当前运行状态。需要释放键盘和串口时，运行 `sudo systemctl stop headless-panel`。

### Raspberry Pi 5

在 Ubuntu 24.04 ARM64 上按上面的步骤安装，并在 `/etc/default/headless-panel` 中使用以下配置。

```sh
PANEL_WIFI_INTERFACE=wlan0
PANEL_IDLE_TIMEOUT=0
```

主页持续显示 Wi-Fi 信号和电池状态。无电池时显示斜线电池图标和「无电池」。省略 `PANEL_KEYBOARD` 时，无需键盘即可在启动后查看状态。配置专用键盘后，按 `Enter` 进入选中的页面，按 `Esc` 返回主页。

只连接一块 MSU2 MINI 时，省略 `PANEL_PORT`。程序按 USB 设备 ID 自动识别小屏，插到其他 USB 口后会重新找到串口。

## 电量接口

电量由你的程序提供。默认每秒读一次 `/run/headless-panel/battery.json`。写入方可以在同目录写好临时文件，再用 `rename` 原子替换。

```json
{"present": true, "percent": 72}
```

`percent` 使用 `0` 到 `100` 的整数，`0` 表示电量耗尽。`{"present": false}` 或文件缺失时显示斜线电池。`present` 为 `true` 时，`percent` 为 `null`、缺失或无效均显示「—」。文件存在但读取失败、JSON 不完整或格式错误、`present` 缺失或不是布尔值时，保留上次的读数。

## 参考

- [MSU2 系列可编程 USB 屏幕使用及开发指南](docs/使用及开发指南-MSU2系列可编程USB屏幕.pdf)
- [MSU2 MINI 显示协议](https://github.com/kxn/msu2-ip-display/blob/master/docs/msu2-protocol-and-flash-layout.md#lcd-显示命令)
- [NetworkManager 1.36 D-Bus API](https://networkmanager.dev/docs/api/1.36.0/)
