**English** | [中文](profile-proposals_zh.md)

# Product Profile Proposals

This page is a proposal for profiles aimed at real small hardware. It does not
mean that smart-build currently implements the names or package combinations
listed here. A proposal should become a public rootfs option only after it has
been checked with the target hardware, toolchain, boot flow, and storage layout.

The assumed target is 16 MB NOR Flash and 32 MB DDR. QEMU should continue to
cover boot, filesystem, networking, and basic userspace smoke tests, but it is
not a substitute for product validation on 32 MB hardware.

## Principles

1. Select one scripting runtime per product image. Lua, PikaScript, and QuickJS
   should be mutually exclusive profiles.
2. Build Web UI assets on the host. TypeScript should compile to JavaScript in
   the host or CI pipeline; the TypeScript compiler does not belong in the device.
3. Use SoC DMA and hardware JPEG/H.264/H.265 whenever possible. FFmpeg and
   OpenCV should remain optional media or development images.
4. Keep remote Web UI separate from local display UI. A device without a screen
   should not pull in a graphics stack.
5. Treat code, read-only assets, configuration, logs, and update scratch space
   as separate storage concerns. A rootfs image size alone is not a NOR layout.

## Profile layers

| Profile | Purpose | Proposed contents | Current repository status |
| --- | --- | --- | --- |
| `core-32m` | Headless network product base | BusyBox, zlib, Dropbear | BusyBox rootfs exists; Dropbear and zlib exist but are not assembled into this profile |
| `web-lua` | Local HTTP administration and small scripts | `core-32m`, Lua, uhttpd | Lua/uhttpd exist; uhttpd currently has TLS disabled |
| `web-pika` | Python-like device scripts and Web APIs | `core-32m`, WebNet or another small HTTP server, PikaScript | Kernel Env has a PikaScript option; userspace package and HTTP binding are missing |
| `web-js` | JavaScript business logic and JSON APIs | `core-32m`, WebNet/uhttpd, QuickJS, JS API binding | QuickJS exists; HTTP binding, module policy, and persistence APIs are missing |
| `camera-lite` | One low-resolution camera, snapshots, and MJPEG | `web-lua` or `web-pika`, libjpeg-turbo, capture API, MJPEG server | libjpeg-turbo exists; capture, buffer pool, and MJPEG server are missing |
| `camera-media` | Hardware encoding, recording, or RTSP/RTP | `camera-lite`, hardware codec adapter, RTSP/RTP, optional FFmpeg | FFmpeg exists; the hardware media path and RTSP/RTP layer are missing |
| `ui-lvgl` | Local display and touch UI | LVGL, display/touch drivers, trimmed fonts and image decoders | RT-Thread Env has LVGL options; no product profile or resource policy exists here |
| `media-dev` | Media development and algorithm validation | FFmpeg, OpenCV, SDL2, libjpeg-turbo, libpng | Packages exist; this should not be a 16 MB NOR + 32 MB DDR production image |

## Suggested first combinations

For a headless product:

```text
BusyBox + zlib + Dropbear
```

For local Web administration:

```text
Lua + uhttpd
```

For a camera product:

```text
libjpeg-turbo + camera-capture + mjpeg-httpd
```

For a local screen:

```text
LVGL + display-driver + touch-driver
```

Do not place Lua, PikaScript, and QuickJS together in the base image. Likewise,
FFmpeg, OpenCV, and SDL2 should be selected by a development or media profile.

## Scripting and Web choices

### Lua + uhttpd

This is the closest option to a repository-native first product. The current
uhttpd build statically links Lua and enables CGI, which is suitable for device
configuration pages, small business rules, and local JSON APIs. Its build sets
`TLS_SUPPORT=0`, so HTTPS needs a later adaptation or an external TLS termination
layer. Authentication, certificate storage, permissions, and script failure
handling still need a product policy.

### PikaScript/PikaPython

Pika is appropriate for teams that want Python-like syntax without CPython
compatibility. Keep the first port constrained to a fixed module set, a fixed
heap limit, no dynamic module installation, and explicit GPIO, device, network,
filesystem, and JSON APIs. The kernel defconfigs expose `PKG_USING_PIKASCRIPT`,
but the repository has no userspace `package.yaml`, rootfs install path, or HTTP
binding for it.

### QuickJS and TypeScript

QuickJS is useful when device business logic is heavily JavaScript-oriented or
when frontend and device data models should share JavaScript conventions. The
recommended flow is:

```text
TypeScript -> host compilation/minification/checks -> JavaScript bundle -> QuickJS
```

The TypeScript compiler should stay on the host. The current QuickJS package only
provides `qjs` and a static library. A controlled module set, HTTP API, resource
loader, script update mechanism, and sandbox policy are still required, so this
should begin as an experimental profile.

## Camera suite concept

The camera feature should be a pipeline, not just an FFmpeg dependency:

```text
sensor/USB UVC
    -> camera-capture
    -> DMA buffer pool
    -> JPEG/MJPEG or hardware H.264/H.265
    -> HTTP MJPEG or RTSP/RTP
    -> optional recording, snapshots, and callbacks
```

The first `camera-lite` milestone should cover one camera, 320x240 or 640x480,
JPEG snapshots, HTTP MJPEG, a fixed DMA buffer count, basic controls, recovery,
frame-rate limits, and memory-watermark reporting. `camera-media` can then add
hardware H.264/H.265, RTSP/RTP, timestamp synchronization, and recording.

The current OpenCV package builds core, imgproc, and imgcodecs while disabling
FFmpeg, GStreamer, and V4L. It therefore cannot replace the capture layer. The
current FFmpeg package builds several static libraries and command-line tools;
it is better suited to a development or media extension image.

## LVGL UI concept

For a local display, prefer LVGL over pulling a browser engine into the device:

- use RGB565, partial refresh, and DMA;
- choose single or double buffering based on display resolution;
- keep only required fonts, widgets, and image formats;
- store UI assets in a separate read-only asset area;
- expose touch, backlight, encoder, and buttons as input drivers;
- use hardware scaling or low-resolution JPEG for camera preview.

RT-Thread kernel defconfigs expose LVGL options, but smart-build has no product
LVGL profile, display capability metadata, or asset trimming policy yet.

## Missing or incomplete packages

This list is for scope confirmation only. Nothing in this list is being added by
this document. Linux projects are design and API references; they cannot be
assumed to build directly on RT-Thread Smart.

| Candidate | Common Linux references | Purpose | Current repository status |
| --- | --- | --- | --- |
| `camera-capture` | V4L2, libcamera, libv4l2, v4l-utils | Common sensor, CSI, USB UVC, DMA buffer, and capture API | Missing; requires real SoC backends |
| `mjpeg-httpd` | ustreamer, mjpg-streamer, motion | JPEG snapshots, multipart MJPEG, and basic control API | Missing; can reuse uhttpd HTTP capabilities |
| `hardware-codec` | V4L2 M2M, FFmpeg v4l2_m2m, GStreamer v4l2codecs | H.264/H.265/JPEG hardware codec adapter | Missing; depends on the SoC driver contract |
| `rtsp-rtp` | LIVE555, gst-rtsp-server, FFmpeg libavformat, MediaMTX | RTSP sessions, RTP packetization, timestamps, and auth | Missing; start with one video stream |
| `product-storage` | Linux MTD, mtd-utils, JFFS2, littlefs, libubootenv | NOR partitions, configuration, certificates, logs, and update scratch space | Missing; design with OTA and bootloader |
| `pikascript` | PikaScript/PikaPython, MicroPython, mruby, Lua | Python-like embedded scripting runtime | Kernel Env option exists; userspace package is missing |
| `pika-http-api` | CivetWeb, libmicrohttpd, Mongoose, cJSON | Pika bindings for HTTP/JSON, devices, and permissions | Missing; needs an HTTP server |
| `quickjs-runtime` | QuickJS, QuickJS-NG, Duktape, JerryScript | Trimmed JavaScript runtime, module allowlist, and script loader | QuickJS exists, but only CLI and static library outputs |
| `quickjs-http-api` | CivetWeb, Mongoose, libwebsockets, cJSON | QuickJS HTTP, JSON, device, and timer APIs | Missing; needs memory and execution-time limits |
| `cjson` | cJSON, Jansson, json-c, yyjson, Frozen | Small JSON API shared by native and script code | No independent smart-build package; an Env package may be reused |
| `websocket` | libwebsockets, CivetWeb, Mongoose, Wslay | Live state, control events, and camera status push | Missing; HTTP/SSE may be enough for configuration pages |
| `lvgl-profile` | LVGL | LVGL trimming, fonts, image decoders, and memory policy | RT-Thread Env option exists; product profile is missing |
| `display-backend` | DRM/KMS, libdrm, fbdev, SDL2 backend | Framebuffer, RGB, MIPI-DSI, or SoC display output | Missing; must declare real BSP capabilities |
| `touch-input` | libinput, libevdev, tslib, evdev | Touch, buttons, and encoder input bound to LVGL | Missing; needs a concrete controller adapter |
| `audio-pipeline` | ALSA, tinyalsa, GStreamer, FFmpeg | I2S/codec, sample buffers, volume, basic playback/recording | Only generic audio headers exist; product pipeline is missing |
| `mqtt-client` | Eclipse Paho MQTT C, Mosquitto/libmosquitto, wolfMQTT | Cloud telemetry, commands, and device status | Kernel Env has MQTT options; userspace package is missing |
| `ota-update` | SWUpdate, RAUC, Mender, U-Boot A/B | A/B updates, signatures, rollback, and power-loss recovery | Missing; depends on NOR partition design |
| `media-dev` | FFmpeg, OpenCV, SDL2 | Media development, offline conversion, and algorithm validation | Related packages exist; should not enter the production base image |

## Confirmation order

Before implementation, confirm:

1. The first scripting runtime: Lua, PikaScript, QuickJS, or static Web API only.
2. The first camera milestone: JPEG/MJPEG or H.264/RTSP.
3. Camera input: CSI sensor, USB UVC, or both.
4. Whether there is a local display, including resolution, color depth, and touch interface.
5. Whether NOR partitioning and OTA are in the first product scope.

After those boundaries are confirmed, create profile metadata, missing packages,
BSP capability declarations, and real-hardware validation flows. This page does
not change any build default and does not claim that these profiles can build yet.
