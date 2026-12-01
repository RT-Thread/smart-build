**English** | [中文](embedded-open-source-packages_zh.md)

# Embedded Open-Source Package Candidates

This page tracks common open-source projects that may later be added to
smart-build or used as adapter references. It is a candidate list, not a claim
that these projects build on RT-Thread Smart. Linux projects usually assume
V4L2, ALSA, DRM, udev, MTD, or a full glibc userspace and need an explicit porting
boundary.

## Common packages

| Area | Project | Language | Main use | Notes |
| --- | --- | --- | --- | --- |
| JSON | cJSON | C | JSON codec | Small and suitable as a base C API |
| JSON | json-c | C | JSON codec and object model | More complete, with more dependencies and footprint |
| JSON | Jansson | C | JSON codec and typed object API | Good for services and configuration tools |
| JSON | yyjson | C | High-performance JSON codec | Evaluate code size and allocation policy |
| JSON | Frozen | C | Minimal JSON parsing and templating API | Useful for small resource-constrained cases |
| XML | Expat | C | Streaming XML parser | Mature and light; no full DOM |
| XML | libxml2 | C | XML, XPath, XSLT, and Schema | Most complete, but heavy for a small system |
| XML | Mini-XML (mxml) | C | Small XML DOM/SAX parser | Suitable for configuration and small documents |
| XML | TinyXML-2 | C++ | Small XML DOM parser | Requires a C++ runtime |
| XML | pugixml | C++ | High-performance XML DOM parser | Moderate features and footprint; no C API |
| WebSocket | libwebsockets | C | WebSocket, HTTP, TLS, MQTT, and more | Feature-rich; trim build options aggressively |
| WebSocket | CivetWeb | C/C++ | HTTP, WebSocket, CGI | Suitable for embedded HTTP; check license choices |
| WebSocket | Mongoose | C | HTTP, WebSocket, MQTT, and network protocols | Easy to integrate; check commercial/open-source licensing |
| WebSocket | Wslay | C | WebSocket protocol only | Small dependency footprint for an existing HTTP server |
| WebSocket | websocketpp | C++ | WebSocket/HTTP client and server | Boost/Asio-style C++ environment; use caution at 32MB |
| RTSP/RTP | LIVE555 | C++ | RTSP server/client, RTP/RTCP, H.264, and more | Common for cameras; evaluate C++ and component trimming |
| RTSP/RTP | GStreamer gst-rtsp-server | C | GStreamer-based RTSP server | Powerful but depends on GStreamer/GLib and is usually heavy at 32MB |
| RTSP/RTP | FFmpeg libavformat | C | RTP/RTSP muxing, I/O, and protocol conversion | FFmpeg exists in this repository, but is not a complete RTSP product suite |
| RTSP/RTP | oRTP | C | RTP/RTCP protocol library | Suitable for a custom real-time transport service |
| RTSP/RTP | PJMEDIA/PJSIP | C | RTP, media, and SIP | Broad functionality; requires careful trimming |
| RTSP/RTP | jrtplib | C++ | RTP/RTCP protocol library | Common in C++ projects; evaluate threads and runtime |
| MJPEG HTTP | ustreamer | C | V4L2/AV source to HTTP MJPEG | Light and useful as an implementation reference; assumes Linux V4L2 |
| MJPEG HTTP | mjpg-streamer | C | Camera capture and MJPEG HTTP | Plugin-based and older; reorganize backends before porting |
| MJPEG HTTP | motion | C/C++ | MJPEG, motion detection, recording, and camera management | Too heavy for a 32MB base service |
| Camera | libcamera | C++ | Camera enumeration, pipelines, controls, and frame management | Standardized Linux camera stack; requires a new RT-Thread backend |
| Camera tools | v4l-utils | C | v4l2-ctl and media-device debug tools | Mainly for Linux development hosts |
| Camera tools | media-ctl | C | Media Controller topology and pad configuration | Useful for Linux camera pipeline bring-up |
| Audio | tinyalsa | C | Minimal ALSA PCM/mixer access | More suitable than full alsa-lib for constrained devices |
| Audio | alsa-lib | C | Linux ALSA userspace API | Requires Linux ALSA and does not replace RT-Thread audio |
| Audio/media | GStreamer | C | Pipelines, codecs, sync, and transport | Powerful, but many dependencies and plugins |
| UI | LVGL | C | Local embedded graphics UI | Fits RT-Thread local displays with BSP display/touch backends |
| MQTT | Eclipse Paho MQTT C | C | MQTT client | Common in embedded systems; select TLS and async features |
| MQTT | wolfMQTT | C | Lightweight MQTT client | Pairs well with wolfSSL on constrained targets |
| MQTT | libmosquitto | C | MQTT client library | Mature, but generally heavier than Paho/wolfMQTT |
| OTA | RAUC | C | Signed updates, A/B, and rollback | Strong Linux integration; needs product storage adaptation |
| OTA | SWUpdate | C | Embedded firmware updates and scripts | Useful as an update and signing reference |
| OTA | Mender client | C | Device OTA and rollback | Requires a server and partition model |
| NOR/MTD | mtd-utils | C | flash_erase, nandwrite, ubi, and related tools | Linux maintenance tools, not direct RT-Thread NOR APIs |
| Boot environment | libubootenv | C | U-Boot environment read/write | Requires the U-Boot environment storage format |

## JSON and XML choices

For a 32MB DDR base service, select one JSON library and one XML library:

```text
JSON: cJSON
XML:  Expat or Mini-XML
```

Use libxml2 only when XPath, Schema, XSLT, or complex third-party XML documents
are required. Do not ship cJSON, json-c, Jansson, and yyjson together in one
production image. Native code and scripts should share one object, error, and
allocation contract.

## WebSocket, RTSP, RTP, and MJPEG choices

- WebSocket: use Wslay when an HTTP server already exists; use libwebsockets,
  CivetWeb, or Mongoose when HTTP and WebSocket should be integrated.
- RTSP/RTP: use LIVE555 for a dedicated camera service; use gst-rtsp-server when
  a GStreamer pipeline already exists; use FFmpeg libavformat or oRTP for muxing
  and protocol conversion.
- MJPEG HTTP: start from ustreamer or mjpg-streamer, keeping the service limited
  to JPEG capture and multipart HTTP. Do not pull motion detection and recording
  into the base service.

## libcamera dependencies and Linux kernel requirements

### Userspace build dependencies

The official libcamera build uses Meson/Ninja. Core dependencies normally include:

| Type | Dependencies |
| --- | --- |
| Compiler | C++ compiler (g++ or Clang), Meson, Ninja, pkg-config |
| Core generation/parsing | libyaml, python3-yaml, python3-ply, python3-jinja2 |
| IPA signing | OpenSSL or GnuTLS; signing avoids isolating every IPA module in a separate process |
| Device enumeration | libudev, optional; fixed devices or another enumerator can be used |
| GStreamer integration | gstreamer-1.0, gstreamer-base, and plugins-base development files, optional |
| Python bindings | Python development files and pybind11, optional |
| `cam` utility | libevent; libdrm, libjpeg, SDL2, and libtiff by feature |

These are Linux host or Linux target userspace dependencies. For RT-Thread Smart,
porting the whole libcamera build is usually the wrong boundary. Extract the
needed pipeline, control, and buffer abstractions and implement an RT-Thread backend.

### Linux kernel requirements

libcamera has no single kernel version requirement that covers every sensor and
SoC. The selected pipeline handler determines the exact interfaces, but a typical
driver stack needs:

| Kernel interface/configuration | Purpose |
| --- | --- |
| V4L2 (`CONFIG_MEDIA_SUPPORT`, `CONFIG_VIDEO_V4L2`) | Video nodes, capture, and ioctls |
| Media Controller (`CONFIG_MEDIA_CONTROLLER`) | Sensor, CSI, ISP, and codec topology and pads |
| V4L2 sub-device API (`CONFIG_VIDEO_V4L2_SUBDEV_API`) | Sensor, lens, and ISP controls |
| videobuf2 (`CONFIG_VIDEOBUF2_*`) | DMA buffers, queues, and memory backends |
| DMA-BUF (`CONFIG_DMA_SHARED_BUFFER`) | Sharing frames with display or hardware codecs |
| Request API and codec options | Stateless H.264/H.265 hardware codecs, as required by the SoC |
| I2C, SPI, GPIO, regulator, clock, and reset | Sensor and ISP control |
| udev and udev rules | Linux userspace enumeration and permissions, common but optional |

If one fixed sensor and a vendor capture driver are used, a full libcamera port may
be unnecessary. A small `camera-capture` API is often more appropriate for 32MB DDR.
RT-Thread must provide equivalent enumeration, frame queues, DMA buffers, controls,
and recovery semantics instead of assuming Linux `/dev/video*`, media graphs, and udev.

## gst-rtsp-server dependencies

`gst-rtsp-server` is an RTSP server library; it does not provide camera drivers or
all codecs. Its dependencies split into build dependencies and runtime GStreamer
plugins:

| Type | Dependency/component | Purpose |
| --- | --- | --- |
| Build tools | Meson, Ninja, pkg-config, C compiler | Build gst-rtsp-server |
| Base runtime | GLib/GObject/GIO | Object system, main loop, threads, and network I/O |
| GStreamer core | gstreamer-1.0 | Pipelines, elements, clocks, and bus |
| GStreamer base | gstreamer-base-1.0 | appsrc/appsink and base element APIs |
| RTSP server library | gstreamer-rtsp-server-1.0 | The RTSP server API exposed by gst-rtsp-server |
| RTSP/RTP/SDP | gstreamer-rtsp-1.0, gstreamer-rtp-1.0, gstreamer-sdp-1.0 | RTSP support, RTP payloaders, and SDP |
| Network | GIO/GSocket and version-specific GStreamer net support | TCP/UDP sockets and network events |
| Codec plugins | `rtph264pay`, `rtph265pay`, `rtpjpegpay`, `opusenc`, and others | Packetize selected media into RTP |
| Source plugins | `appsrc`, `v4l2src`, `libcamerasrc`, `alsasrc`, and others | Read media from an app, V4L2, libcamera, or ALSA |
| Optional TLS | GIO TLS backend, OpenSSL/GnuTLS | RTSPS or management-interface TLS |

A typical Linux runtime needs at least:

```text
glib-2.0
gstreamer-1.0
gstreamer-base-1.0
gstreamer-rtsp-server-1.0
gstreamer-rtp-1.0
gstreamer-rtsp-1.0
gstreamer-sdp-1.0
rtph264pay or rtpjpegpay
```

Camera input additionally needs `v4l2src` or `libcamerasrc`; application-owned
buffers need `appsrc`. Audio in the same RTSP session needs the matching source,
encoder, and RTP payloader.

On a 16MB NOR + 32MB DDR device, complete GStreamer plus gst-rtsp-server should
not normally be a base-image dependency. Keep only the required GStreamer
core/base, RTSP/RTP pieces, one source, one encoder, and one payloader, or use a
dedicated LIVE555/oRTP service with a hardware codec adapter.

## Candidate update record

Before adding a candidate to smart-build, record its upstream version, license
and static-linking constraints, target/toolchain support, runtime dependencies,
trimming switches, RT-Thread Smart adapter boundary, smoke command, hardware
validation, and memory/Flash budget.
