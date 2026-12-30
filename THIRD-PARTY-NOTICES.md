# 第三方组件与许可声明

下表概述主要运行组件和构建依赖。各组件保留各自的版权、许可和通知。
发行包的 readme.txt 附录收录项目 MIT 原文、本声明、组件许可和 Android Platform-Tools 通知。
组件及其许可随版本而变，重新分发前请核对实际载荷和对应的源码提供等义务。

## 运行核心

| 组件 | 许可 | 说明 |
|---|---|---|
| [mitmproxy](https://github.com/mitmproxy/mitmproxy) | MIT | 抓包引擎（本工具以插件形式挂在其 `mitmdump` 上） |
| mitmproxy_rs 0.12.16 | MIT，依赖各按原许可 | Rust 扩展 |
| mitmproxy-windows 0.12.16 | LGPL-3.0-or-later | 包含 windows-redirector.exe |
| windivert 0.6.0 · windivert-sys 0.10.0 | LGPL-3.0-or-later | 上述程序的 Rust 绑定 |
| WinDivert 2.2.2（2.2.2-A 发行包） | LGPL v3 或 GPL v2，本说明按 LGPL v3 | 两处相同的 DLL、驱动，另有导入库 |
| [Python](https://www.python.org/) 3.15 | PSF-2.0 | 解释器 |
| Tcl/Tk 9.0.4 | Tcl/Tk 各自的 license.terms | 图形界面 |
| [OpenSSL](https://www.openssl.org/) | Apache-2.0 | TLS 实现 |
| [cryptography](https://github.com/pyca/cryptography) | Apache-2.0 OR BSD-3-Clause | 证书生成/解析 |
| [aioquic](https://github.com/aiortc/aioquic) · pylsqpack | BSD-3-Clause / MIT | QUIC 支持 |
| h11 · h2 · hpack · hyperframe · wsproto | MIT | HTTP/1.1、HTTP/2、WebSocket |
| Brotli | MIT | 压缩解码 |
| [tornado](https://www.tornadoweb.org/) | Apache-2.0 | 网络栈 |
| Flask · Werkzeug · Jinja2 · itsdangerous · blinker · asgiref · MarkupSafe · click | BSD-3-Clause | mitmproxy 的 web 接口（未启用） |
| urwid 4.0.13 · wcwidth 0.9.5 | LGPL-2.1-only（按发行元数据） / MIT | 包含 Python 模块和 wcwidth 扩展 |
| ldap3 2.9.1 | LGPL-3.0-or-later | mitmproxy 的 LDAP 认证（未启用） |
| pydivert 3.1.3 | LGPL-3.0-or-later 或 GPL-2.0-or-later，本说明按 LGPL v3 | mitmproxy 的 Windows 透明代理（本工具不用） |
| publicsuffix2 2.20191221 | 代码 MIT，数据 MPL-2.0 | 域名处理 |
| certifi 2026.11.20 | MPL-2.0 | Python 模块和公开 CA 数据 |
| pyOpenSSL · sortedcontainers | Apache-2.0 | |
| bcrypt · argon2-cffi | Apache-2.0 / MIT | mitmproxy 的密码保护功能 |
| kaitaistruct · ruamel.yaml · service-identity · attrs · pycparser · pyasn1 · pyperclip · typing_extensions | MIT / BSD / PSF-2.0 | 其他依赖 |
| cffi 2.1.1 | MIT-0 | 外部函数接口 |
| [Android Debug Bridge (adb)](https://developer.android.com/tools/releases/platform-tools) 及 AdbWinApi.dll / AdbWinUsbApi.dll | 见 Platform-Tools 原始 NOTICE 及各组件许可 | 随包内置的 adb 可执行文件（Android SDK Platform-Tools 36.0.0-13206524），用于连接模拟器；本项目未修改其源码 |

## 打包工具与引导程序

| 组件 | 许可 | 说明 |
|---|---|---|
| [PyInstaller](https://pyinstaller.org/) | GPL-2.0-or-later **WITH bootloader exception** | 本包使用未修改的引导程序及加载器，运行时钩子按 Apache-2.0，构建工具模块已排除 |
| pefile · altgraph · pywin32-ctypes | MIT / BSD-3-Clause | PyInstaller 的依赖 |

## 组件来源及替换

本包包含 LGPL 组件。urwid 4.0.13（Ian Ward 等）按 LGPL 2.1，ldap3 2.9.1（Giovanni Cannata）、pydivert 3.1.3（Fabio Falcinelli、Maximilian Hils 等）、WinDivert 2.2.2、mitmproxy-windows 0.12.16 及其 windivert 0.6.0 和 windivert-sys 0.10.0 绑定按 LGPL 3 路径说明，保留各上游的其他授权选项。相关组件及其使用受相应许可约束。完整许可和署名见附录二、三与对应源文件。
请在本程序下载处同时取得 FGOCapture-v1.0.8-sources.zip。附档含上述组件、MPL 2.0 数据与代码、应用源码、构建文件及版本校验表，可按说明在独立目录替换兼容库并重新构建。项目条款不限制为自用修改或为调试这些修改而进行的逆向工程。

- 运行时与构建依赖的对应版本和原许可见 tools/notices/runtime.txt。相同文本集中列出组件名。Python 包可按名称和版本从 https://pypi.org/ 查阅上游源码与说明。
- urwid、ldap3、pydivert、WinDivert 等含 LGPL 组件。可在独立构建目录替换依赖后按 docs/发布到GitHub.md 重建。对应源码 https://github.com/basil00/WinDivert/tree/1789526ecfb9ff5397c94f9f54c1a3dc2fb60440 和 https://github.com/mitmproxy/mitmproxy_rs/tree/029c0b30bcd4d27875eeaa6c08f54dc1c919fc01 。库代码未改，发行时排除构建钩子、部分测试或非运行材料，具体文件以附档清单为准。
- Tcl/Tk 许可来自 https://github.com/tcltk/tcl 和 https://github.com/tcltk/tk 的 core-9-0-4 版本。mitmproxy_rs 许可来自 https://github.com/mitmproxy/mitmproxy_rs 的 v0.12.16 版本。
- Android Platform-Tools 36.0.0 的完整发行通知见 tools/notices/platform-tools-36.0.0.txt，来源为 https://dl.google.com/android/repository/platform-tools_r36.0.0-win.zip 内的 NOTICE.txt。本项目只包含表中的三个文件，通知中还列有该上游发行包的其他组件。

## 本项目的许可

项目自有代码采用 MIT 许可，详见 LICENSE。第三方代码及材料按各自的许可分发。
发行构建在临时副本中移除 mitmproxy 未使用的示例密钥、关联参数和对应逻辑，保留正常证书验证。
本项目由 AI 辅助开发，与游戏运营方及 Chaldea 无官方隶属或背书关系，不包含用户的游戏数据。

## mitmproxy 12.3.1 · MIT

Copyright (c) 2013, Aldo Cortesi. All rights reserved.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
