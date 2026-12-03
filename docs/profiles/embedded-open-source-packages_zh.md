[English](embedded-open-source-packages.md) | **中文**

# 常用嵌入式开源软件包待更新清单

本文用于记录后续可能加入 smart-build 的常用开源软件包和适配层。它是候选清单，
不表示这些项目已经能够在 RT-Thread Smart 上构建。Linux 项目通常假设存在 V4L2、
ALSA、DRM、udev、MTD 或完整 glibc 用户空间，移植时需要重新定义接口边界。

## 常用软件包

| 领域 | 软件包/项目 | 语言 | 主要用途 | 备注 |
| --- | --- | --- | --- | --- |
| JSON | cJSON | C | JSON 编解码 | 体积小，适合作为基础 C API |
| JSON | json-c | C | JSON 编解码和对象模型 | 功能完整，依赖和体积高于 cJSON |
| JSON | Jansson | C | JSON 编解码、类型安全对象 API | 适合服务端和配置工具 |
| JSON | yyjson | C | 高性能 JSON 编解码 | 性能好，需评估代码体积和内存策略 |
| JSON | Frozen | C | 极简 JSON 解析和模板式 API | 适合资源受限设备的简单场景 |
| XML | Expat | C | XML 流式解析 | 轻量、成熟，不负责完整 DOM |
| XML | libxml2 | C | XML 解析、XPath、XSLT、Schema | 功能最完整，但对小系统偏重 |
| XML | Mini-XML (mxml) | C | 小型 XML DOM/SAX 解析 | 适合配置和小文档 |
| XML | TinyXML-2 | C++ | 小型 XML DOM 解析 | 需要 C++ 运行时 |
| XML | pugixml | C++ | 高性能 XML DOM 解析 | 功能和体积适中，但不是 C API |
| WebSocket | libwebsockets | C | WebSocket、HTTP、TLS、MQTT 等 | 功能完整，构建选项多，需严格裁剪 |
| WebSocket | CivetWeb | C/C++ | HTTP、WebSocket、CGI | 适合嵌入式 HTTP 服务；需核对许可证选择 |
| WebSocket | Mongoose | C | HTTP、WebSocket、MQTT、网络协议 | 集成方便；需核对商业/开源许可证 |
| WebSocket | Wslay | C | 仅 WebSocket 协议库 | 依赖少，适合已有 HTTP server 的项目 |
| WebSocket | websocketpp | C++ | WebSocket/HTTP 客户端和服务端 | 依赖 Boost/Asio 风格 C++ 环境，32MB 下谨慎 |
| RTSP/RTP | LIVE555 | C++ | RTSP server/client、RTP/RTCP、H.264 等 | 摄像头和流媒体常用；C++ 和组件裁剪需评估 |
| RTSP/RTP | GStreamer gst-rtsp-server | C | 基于 GStreamer 的 RTSP server | 功能强，但依赖 GStreamer/GLib，32MB 下通常偏重 |
| RTSP/RTP | FFmpeg libavformat | C | RTP/RTSP 封装、收发和转协议 | 当前仓库已有 FFmpeg，但不是完整 RTSP 产品套件 |
| RTSP/RTP | oRTP | C | RTP/RTCP 协议库 | 适合自定义实时传输服务 |
| RTSP/RTP | PJMEDIA/PJSIP | C | RTP、音视频媒体和 SIP | 功能广，依赖和内存开销需要裁剪 |
| RTSP/RTP | jrtplib | C++ | RTP/RTCP 协议库 | C++ 项目常用，需评估运行时和线程模型 |
| MJPEG HTTP | ustreamer | C | V4L2/AV视频源到 HTTP MJPEG | 轻量，适合作为实现参考；依赖 Linux V4L2 |
| MJPEG HTTP | mjpg-streamer | C | 摄像头采集和 MJPEG HTTP | 插件式结构，项目较老，移植前需整理后端 |
| MJPEG HTTP | motion | C/C++ | MJPEG、运动检测、录像和摄像头管理 | 功能重，不建议作为 32MB 基础服务 |
| 摄像头 | libcamera | C++ | 摄像头枚举、pipeline、控制和帧管理 | 适合 Linux 标准化摄像头栈，RT-Thread 需重做 backend |
| 摄像头工具 | v4l-utils | C | v4l2-ctl、媒体设备调试工具 | 适合 Linux 开发机，不一定进入产品 rootfs |
| 摄像头工具 | media-ctl | C | Media Controller 拓扑和 pad 配置 | 用于 Linux 摄像头 pipeline 调试 |
| 音频 | tinyalsa | C | 极简 ALSA PCM/Mixer 访问 | 比完整 alsa-lib 更适合资源受限设备 |
| 音频 | alsa-lib | C | Linux ALSA 用户态 API | 依赖 Linux ALSA，不能直接替代 RT-Thread audio |
| 音频/媒体 | GStreamer | C | Pipeline、编解码、音视频同步 | 功能强但依赖和插件数量多 |
| UI | LVGL | C | 本地嵌入式图形界面 | 适合 RT-Thread 本地屏幕，需 BSP display/touch backend |
| MQTT | Eclipse Paho MQTT C | C | MQTT 客户端 | 嵌入式常用，可选择 TLS 和异步功能 |
| MQTT | wolfMQTT | C | 轻量 MQTT 客户端 | 适合与 wolfSSL 配套的资源受限设备 |
| MQTT | libmosquitto | C | MQTT 客户端库 | 功能成熟，通常比 Paho/wolfMQTT 更重 |
| OTA | RAUC | C | 签名更新、A/B 和回滚 | 依赖 Linux block/bootloader 生态，需要适配产品存储 |
| OTA | SWUpdate | C | 嵌入式固件更新和脚本 | 功能完整，适合参考升级流程和签名模型 |
| OTA | Mender client | C | 设备 OTA 和回滚 | 需要配套服务端和分区模型 |
| NOR/MTD | mtd-utils | C | flash_erase、nandwrite、ubi 等工具 | Linux 维护工具，不是 RT-Thread NOR API 的直接替代 |
| Boot 环境 | libubootenv | C | U-Boot 环境读写 | 需要 U-Boot environment 存储格式 |

## JSON 和 XML 选择建议

32MB DDR 的基础服务通常只需要一个 JSON 库和一个 XML 库：

```text
JSON: cJSON
XML:  Expat 或 Mini-XML
```

如果需要 XPath、Schema、XSLT 或复杂的第三方 XML 文档，才考虑 libxml2。不要在
同一生产镜像中同时放入 cJSON、json-c、Jansson 和 yyjson；native C 与脚本层应
约定一个统一的对象、错误和内存释放接口。

## WebSocket、RTSP、RTP 和 MJPEG 的选择建议

- WebSocket：已有 HTTP server 时优先参考 Wslay；需要 HTTP/WebSocket 一体化时
  参考 libwebsockets、CivetWeb 或 Mongoose。
- RTSP/RTP：需要完整摄像头服务时参考 LIVE555；如果已有 GStreamer pipeline，
  再考虑 gst-rtsp-server；只需要封装或转协议时使用 FFmpeg libavformat 或 oRTP。
- MJPEG HTTP：优先参考 ustreamer 或 mjpg-streamer，接口保持在“采集一帧 JPEG、
  输出 multipart HTTP”范围内，不要把运动检测和录像功能带入基础服务。

## libcamera 依赖和 Linux 内核要求

### 用户态构建依赖

libcamera 官方构建使用 Meson/Ninja。核心构建依赖通常包括：

| 类型 | 依赖 |
| --- | --- |
| 编译工具 | C++ 编译器（g++ 或 Clang）、Meson、Ninja、pkg-config |
| 核心生成/解析 | libyaml、python3-yaml、python3-ply、python3-jinja2 |
| IPA 签名 | OpenSSL 或 GnuTLS；启用签名可以避免 IPA 模块全部隔离到独立进程 |
| 设备枚举 | libudev，可选；没有它可以使用固定设备或其他枚举方式 |
| GStreamer 集成 | gstreamer-1.0、gstreamer-base、相关 plugins-base 开发文件，可选 |
| Python 绑定 | Python 开发文件、pybind11，可选 |
| `cam` 工具 | libevent；libdrm、libjpeg、SDL2、libtiff 按功能可选 |

这些是 Linux 主机或 Linux 目标用户态依赖。对于 RT-Thread Smart，通常不应直接
移植完整的 libcamera 构建系统，而应提取需要的 pipeline、控制和 buffer 抽象，
再写 RT-Thread backend。

### Linux 内核要求

libcamera 没有一个能覆盖所有 sensor 和 SoC 的单一内核版本要求。具体 pipeline
handler 决定所需接口，但通常需要：

| 内核接口/配置 | 用途 |
| --- | --- |
| V4L2 (`CONFIG_MEDIA_SUPPORT`、`CONFIG_VIDEO_V4L2`) | video node、capture 和 ioctl |
| Media Controller (`CONFIG_MEDIA_CONTROLLER`) | sensor、CSI、ISP、codec 的拓扑和 pad 链路 |
| V4L2 sub-device API (`CONFIG_VIDEO_V4L2_SUBDEV_API`) | sensor、镜头、ISP 子设备控制 |
| videobuf2 (`CONFIG_VIDEOBUF2_*`) | DMA buffer、队列和内存后端 |
| DMA-BUF (`CONFIG_DMA_SHARED_BUFFER`) | 跨驱动共享帧缓冲，显示或硬件 codec 常需要 |
| V4L2 request API/codec 相关选项 | stateless H.264/H.265 等硬件编解码，按 SoC 需要 |
| I2C、SPI、GPIO、regulator、clock、reset | 摄像头 sensor 和 ISP 的控制依赖 |
| udev、udev rules | Linux 用户态设备枚举和权限，可选但常用 |

如果只使用一个固定 sensor 和厂商 capture 驱动，可以不移植完整 libcamera；直接
定义一个小型 `camera-capture` API 往往更适合 32MB DDR。RT-Thread 侧需要提供
等价的设备枚举、帧队列、DMA buffer、控制命令和错误恢复接口，而不是假定存在
Linux 的 `/dev/video*`、media graph 和 udev。

## gst-rtsp-server 依赖

`gst-rtsp-server` 本身是 RTSP server 库，不负责摄像头驱动和所有编解码器。它的
主要依赖分为构建依赖和运行时 GStreamer 插件：

| 类型 | 依赖或组件 | 作用 |
| --- | --- | --- |
| 构建工具 | Meson、Ninja、pkg-config、C 编译器 | 构建 gst-rtsp-server |
| 基础运行库 | GLib/GObject/GIO | 对象系统、主循环、线程、网络 I/O |
| GStreamer 核心 | gstreamer-1.0 | pipeline、element、clock、bus |
| GStreamer 基础库 | gstreamer-base-1.0 | appsrc/appsink 等基础 element API |
| RTSP server 库 | gstreamer-rtsp-server-1.0 | gst-rtsp-server 对外提供的 RTSP server API |
| RTSP/RTP/SDP | gstreamer-rtsp-1.0、gstreamer-rtp-1.0、gstreamer-sdp-1.0 | RTSP 协议支持、RTP payloader 和 SDP |
| 网络 | GIO/GSocket，GStreamer net 支持按版本启用 | TCP/UDP、socket 和网络事件 |
| 编解码插件 | `rtph264pay`、`rtph265pay`、`rtpjpegpay`、`opusenc` 等 | 将输入媒体打包为 RTP；按业务选择 |
| 输入插件 | `appsrc`、`v4l2src`、`libcamerasrc`、`alsasrc` 等 | 从应用、V4L2、libcamera 或 ALSA 获取媒体 |
| 可选 TLS | GIO TLS 后端、OpenSSL/GnuTLS | RTSPS 或管理接口的 TLS，按构建启用 |

典型 Linux 运行时至少需要：

```text
glib-2.0
gstreamer-1.0
gstreamer-base-1.0
gstreamer-rtsp-server-1.0
gstreamer-rtp-1.0
gstreamer-rtsp-1.0
gstreamer-sdp-1.0
rtph264pay 或 rtpjpegpay
```

如果输入来自摄像头，还需要 `v4l2src` 或 `libcamerasrc`；如果输入来自应用，
则需要 `appsrc`。如果音频进入同一个 RTSP session，还需要对应的音频 source、
encoder 和 RTP payloader。

在 16MB NOR + 32MB DDR 设备上，完整 GStreamer + gst-rtsp-server 通常不应作为
基础镜像默认依赖。更实际的做法是只保留所需的 GStreamer core/base、RTSP/RTP、
一个 source、一个 encoder 和一个 payloader，或者直接采用 LIVE555/oRTP 加硬件
codec adapter 的专用服务。

## 待更新记录格式

后续将候选项目加入 smart-build 前，建议补充：

- 上游项目和固定版本；
- license 和静态链接限制；
- 目标架构和工具链要求；
- 运行时依赖和可裁剪开关；
- RT-Thread Smart API 适配边界；
- smoke command、真实硬件验证和内存/Flash 预算。
