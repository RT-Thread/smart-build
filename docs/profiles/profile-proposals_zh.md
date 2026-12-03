[English](profile-proposals.md) | **中文**

# 产品 Profile 提案

本文是面向真实小型硬件的 profile 设计提案，不代表当前 smart-build 已经实现
这些 profile。文中出现的名称、软件包组合和内存预算需要经过硬件样机、实际
工具链和启动流程验证后，才能进入公开的 rootfs 配置。

目标硬件假设为：

- 16 MB NOR Flash，程序和只读资源需要放在受限的非易失存储中；
- 32 MB DDR，供 RT-Thread Smart、用户态程序、网络缓冲和摄像头缓冲共同使用；
- QEMU 只用于启动、文件系统、网络和用户态冒烟测试，不作为 32 MB DDR 产品
  认证的替代品；
- 设备可能有网络、摄像头、音频、显示屏和触摸输入，但不是每个产品都同时具备。

## 设计原则

1. 一个产品镜像只选择一个脚本运行时。Lua、PikaScript 和 QuickJS 应通过不同
   profile 互斥选择，避免同时承担多个解释器的代码和运行时开销。
2. Web 管理界面优先采用主机端构建的静态 HTML/CSS/JavaScript 加设备 JSON API。
   TypeScript 在主机或 CI 编译为 JavaScript，不需要把 TypeScript 编译器放进设备。
3. 摄像头链路优先使用 SoC 的 DMA 和硬件 JPEG/H.264/H.265 编解码。FFmpeg 和
   OpenCV 是可选的处理工具或开发镜像，不应成为 16 MB NOR 的基础依赖。
4. 本地 UI 与远程 Web UI 分开。带屏产品使用 LVGL 和硬件显示/触摸驱动；没有屏幕
   的网络设备不应因为 UI 复用而引入图形栈。
5. 代码、只读资源、配置、日志和升级临时区应分区管理。16 MB NOR 的镜像大小
   不能只用 `ROOTFS_IMAGE_SIZE_MB` 一个字段表达完整的产品存储布局。

## Profile 分层

下表中的“当前状态”只描述本仓库已有内容。`建议新增` 表示需要确认后再实现。

| Profile | 目标 | 建议组合 | 当前状态 |
| --- | --- | --- | --- |
| `core-32m` | 无屏网络设备的最小产品系统 | BusyBox、zlib、Dropbear | BusyBox rootfs 已有；Dropbear 和 zlib 已有包，但尚未组成此 profile |
| `web-lua` | 本地 HTTP 管理、CGI 和轻量业务脚本 | `core-32m`、Lua、uhttpd | Lua/uhttpd 已有；uhttpd 当前关闭 TLS |
| `web-pika` | Python 风格的设备脚本和 Web API | `core-32m`、WebNet 或轻量 HTTP server、PikaScript | 内核 Env 配置有 PikaScript 选项；用户态 package 和 HTTP 绑定尚缺 |
| `web-js` | JavaScript 业务逻辑和 JSON API | `core-32m`、WebNet/uhttpd、QuickJS、JS API 绑定 | QuickJS 已有；HTTP 绑定、模块裁剪和持久化 API 尚缺 |
| `camera-lite` | 单路低分辨率摄像头、快照和 MJPEG | `web-lua` 或 `web-pika`、libjpeg-turbo、采集 API、MJPEG server | libjpeg-turbo 已有；采集、buffer pool 和 MJPEG 服务尚缺 |
| `camera-media` | 硬件编码、录像或 RTSP/RTP | `camera-lite`、硬件 codec adapter、RTSP/RTP、可选 FFmpeg | FFmpeg 已有，但完整媒体链路、硬件 codec 和 RTSP/RTP 尚缺 |
| `ui-lvgl` | 本地屏幕和触摸 UI | LVGL、显示/触摸驱动、精简字体和图片解码 | RT-Thread Env 有 LVGL 选项；本仓库没有产品级 LVGL profile 和资源约束 |
| `media-dev` | 媒体开发、离线转码和算法验证 | FFmpeg、OpenCV、SDL2、libjpeg-turbo、libpng | 相关包已有；不建议放入 16 MB NOR + 32 MB DDR 生产镜像 |

## 建议的基础组合

第一版无屏产品建议从下面的组合开始：

```text
BusyBox + zlib + Dropbear
```

需要 Web 管理时，优先增加：

```text
Lua + uhttpd
```

需要摄像头时，建议在此基础上增加：

```text
libjpeg-turbo + camera-capture + mjpeg-httpd
```

如果产品有本地屏幕，则使用独立的：

```text
LVGL + display-driver + touch-driver
```

不要把 `Lua + PikaScript + QuickJS`、`FFmpeg + OpenCV + SDL2` 默认放到同一个
基础镜像中。它们应通过互斥 profile 或开发镜像选择。

## 脚本和 Web 方案取舍

### Lua + uhttpd

这是当前仓库最接近可落地的方案。uhttpd 已经与 Lua 静态链接并启用 CGI，适合：

- 设备配置页面；
- 参数校验和简单业务规则；
- 本地 REST/JSON 接口；
- 不需要复杂异步模型的管理服务。

当前实现将 `TLS_SUPPORT` 设为 `0`，因此 HTTPS 需要后续适配或由外部安全层
终止 TLS。生产版本还需要明确认证、证书存储、权限和脚本异常隔离策略。

### PikaScript/PikaPython

Pika 更适合已有 Python 经验、但不需要 CPython 兼容性的设备团队。建议先限定：

- 固定模块集合；
- 固定堆上限；
- 禁止动态安装模块；
- 明确 GPIO、设备、网络、文件和 JSON API；
- 使用 WebNet 或独立轻量 HTTP server 提供 API。

当前 kernel defconfig 中已经能看到 `PKG_USING_PIKASCRIPT`，但仓库没有对应的
用户态 `package.yaml`、rootfs 安装入口或 HTTP 绑定，不应把这个选项误认为产品
profile 已经完成。

### QuickJS 和 TypeScript

QuickJS 适合业务逻辑大量使用 JavaScript、需要统一前后端数据模型或希望让 AI
生成的代码直接进入设备脚本层的场景。推荐的工作流是：

```text
TypeScript -> 主机端编译/压缩/检查 -> JavaScript bundle -> 设备 QuickJS
```

设备端不放 TypeScript 编译器，也不建议为一个简单 JSON API 引入完整 JavaScript
运行时。当前 QuickJS 包只有 `qjs` 和静态库，尚没有受控模块、HTTP API、资源加载、
脚本更新和沙箱策略，因此应作为独立实验 profile 推进。

## Camera 套件思路

摄像头不应只增加一个 FFmpeg 包，建议定义一组清晰的包和接口：

```text
sensor/USB UVC
    -> camera-capture
    -> DMA buffer pool
    -> JPEG/MJPEG 或硬件 H.264/H.265
    -> HTTP MJPEG 或 RTSP/RTP
    -> 可选录像、截图和业务回调
```

`camera-lite` 的第一阶段目标：

- 单路摄像头；
- 320x240 或 640x480；
- JPEG 快照和 HTTP MJPEG；
- 固定数量 DMA buffer；
- 分辨率、帧率、曝光和白平衡的最小控制集；
- 采集失败恢复、帧率限制和内存水位监控。

`camera-media` 再增加：

- SoC 硬件 H.264/H.265 编码；
- RTSP/RTP 会话管理；
- 音视频时间戳和同步；
- 本地录像或循环缓存；
- 必要时才引入裁剪版 FFmpeg 做复用或协议转换。

OpenCV 当前只构建 core、imgproc 和 imgcodecs，并关闭 FFmpeg、GStreamer 和
V4L 支持，因此它不能代替采集层。FFmpeg 当前构建多个静态库和命令行工具，适合
开发或媒体扩展镜像，不适合作为基础产品依赖。

## LVGL UI 思路

有本地显示屏时，建议使用 LVGL，而不是为了复用 Web UI 引入浏览器引擎：

- 使用 RGB565、局部刷新和 DMA；
- 根据屏幕分辨率选择单缓冲或双缓冲；
- 只保留实际使用的字体、控件和图片格式；
- 将 UI 资源放在独立只读资源区；
- 触摸、背光、旋钮和按键作为独立输入驱动；
- 摄像头预览优先使用硬件缩放或低分辨率 JPEG，避免在 UI 线程中做复杂处理。

当前 RT-Thread kernel defconfig 有 LVGL 选项，但 smart-build 尚未提供产品级
LVGL package/profile、显示驱动能力声明或资源裁剪规则。

## 需要新增或补齐的软件包

以下清单只用于确认范围，不代表本轮要实现。Linux 项目是设计和接口参考，不能
假设可以直接在 RT-Thread Smart 上编译。

| 候选包/适配层 | Linux 常见参考 | 作用 | 当前仓库状态 |
| --- | --- | --- | --- |
| `camera-capture` | V4L2、libcamera、libv4l2、v4l-utils | 统一 sensor、CSI、USB UVC、DMA buffer 和采集控制 API | 缺少；需要真实 SoC 后端 |
| `mjpeg-httpd` | ustreamer、mjpg-streamer、motion | JPEG 快照、multipart MJPEG 和基本 HTTP 控制接口 | 缺少；可复用 uhttpd 的 HTTP 能力 |
| `hardware-codec` | V4L2 M2M、FFmpeg v4l2_m2m、GStreamer v4l2codecs | H.264/H.265/JPEG 硬件编解码适配 | 缺少；依赖 SoC 驱动契约 |
| `rtsp-rtp` | LIVE555、gst-rtsp-server、FFmpeg libavformat、MediaMTX | RTSP 会话、RTP 打包、时间戳和鉴权 | 缺少；建议先支持单路视频 |
| `product-storage` | Linux MTD、mtd-utils、JFFS2、littlefs、libubootenv | NOR 分区、配置、证书、日志和升级临时区 | 缺少；需要和 OTA/bootloader 一起设计 |
| `pikascript` | PikaScript/PikaPython、MicroPython、mruby、Lua | Python 风格的嵌入式脚本运行时 | 只有 kernel Env 选项，缺少 userspace package |
| `pika-http-api` | CivetWeb、libmicrohttpd、Mongoose、cJSON | Pika 与 HTTP/JSON、设备对象和权限模型绑定 | 缺少；需要配套 HTTP server |
| `quickjs-runtime` | QuickJS、QuickJS-NG、Duktape、JerryScript | 裁剪 JavaScript 运行时、模块白名单和脚本加载 | QuickJS 已有，但只有命令行和静态库输出 |
| `quickjs-http-api` | CivetWeb、Mongoose、libwebsockets、cJSON | QuickJS 的 HTTP、JSON、设备和定时器 API | 缺少；需要内存和执行时间限制 |
| `cjson` | cJSON、Jansson、json-c、yyjson、Frozen | native C 与脚本层共用的轻量 JSON API | 缺少独立 smart-build 包；可复用 RT-Thread Env 包 |
| `websocket` | libwebsockets、CivetWeb、Mongoose、Wslay | 实时状态、控制事件和摄像头状态推送 | 缺少；普通配置页面可先用 HTTP/SSE |
| `lvgl-profile` | LVGL | LVGL 裁剪、字体、图片解码和内存策略 | RT-Thread 有 Env 选项，缺少产品 profile |
| `display-backend` | DRM/KMS、libdrm、fbdev、SDL2 backend | framebuffer、RGB、MIPI-DSI 或 SoC 显示输出 | 缺少；必须按真实 BSP 声明能力 |
| `touch-input` | libinput、libevdev、tslib、evdev | 触摸、按键和旋钮输入，并绑定 LVGL | 缺少；需要具体触摸控制器适配 |
| `audio-pipeline` | ALSA、tinyalsa、GStreamer、FFmpeg | I2S/codec、采样缓冲、音量和基础播放/录音 | 只有通用 audio 头文件，缺少产品链路 |
| `mqtt-client` | Eclipse Paho MQTT C、Mosquitto/libmosquitto、wolfMQTT | 云端遥测、命令和设备状态 | kernel Env 有多个 MQTT 选项，userspace package 缺少 |
| `ota-update` | SWUpdate、RAUC、Mender、U-Boot A/B | A/B 更新、签名校验、回滚和断电恢复 | 缺少；依赖 NOR 分区设计 |
| `media-dev` | FFmpeg、OpenCV、SDL2 | 媒体开发、离线转码和算法验证 | 相关包已有，不应进入生产基础镜像 |

## 建议的确认顺序

在实现前建议先确认以下选择：

1. 第一版脚本运行时：Lua、PikaScript、QuickJS，还是只提供静态 Web API。
2. 摄像头第一阶段：JPEG/MJPEG，还是直接要求 H.264/RTSP。
3. 摄像头输入：CSI sensor、USB UVC，还是两者都需要。
4. 是否有本地屏幕；如果有，确认 LVGL、分辨率、色深和触摸接口。
5. NOR 分区和 OTA 是否属于第一版产品范围。

确认这些边界后，再分别创建 profile 元数据、缺失 package、BSP 能力声明和真实
硬件验证流程。当前文档不改变任何构建默认值，也不宣称上述 profile 已经可构建。
