# Camara Imou Control

Turns a network IP camera into a virtual Windows webcam. Any program that accepts a webcam, such as Teams, Zoom, OBS or a browser, sees it as a normal camera.

> **Note:** this is a personal project built with the help of an AI ("vibe coding"). It works for me, but it has not been audited or tested on many cameras. Don't use it as a security system or in critical environments.

![Ejemplo1](ejemplo1.png)
![Ejemplo2](ejemplo2.png)

## Why this exists

I have several laptops and one network camera, and I wanted to use that same camera as a webcam on all of them.

I know this can be done with OBS and other approaches, but they tend to be heavy and either require proprietary software or programs that bring many other features I don't need. This project aims to do one thing only: take an RTSP stream and expose it as a webcam, with as little overhead as possible.

It was designed for **Imou** cameras (I tested it with an Imou Ranger 2). It should work with any camera that offers **RTSP** and, optionally, **ONVIF**. Common examples are Dahua, Hikvision, Reolink, Axis, TP-Link Tapo and Amcrest. I haven't tested these, so some may need tweaks.

## How this differs from similar projects

Other tools can turn an IP camera into a webcam on Windows, and some of them are more mature than this one. This section explains where Camara Imou Control sits among them. It is not a claim that it is better.

### OBS virtual camera plugins (for example obs-virtual-cam)

[obs-virtual-cam](https://github.com/miaulightouch/obs-virtual-cam) is a plugin for OBS Studio. It takes OBS output and exposes it as DirectShow virtual cameras. It is not an RTSP client by itself: you install OBS Studio, add the camera as a source inside OBS, and the plugin publishes the result as a webcam. It is licensed under GPL-2.0 and needs `regsvr32` registration of its DirectShow filters.

That is a good setup if you already use OBS for scenes, overlays or streaming. Camara Imou Control targets a narrower case: one camera, no scenes, nothing else to run. It connects to the RTSP stream directly and writes frames to a virtual capture device, without OBS in the middle.

### Other RTSP-to-virtual-webcam tools

- [rtsp-virtual-webcam](https://github.com/Rahideh/rtsp-virtual-webcam) (MIT) is the closest project. It also uses FFmpeg and Unity Capture and ships an Inno Setup installer with a Tkinter GUI and CLI. Its engine is written in Python and supervises FFmpeg processes. It adds a virtual microphone (through VB-CABLE), automatic reconnection and audio/video delay tuning, which this project does not have. It does not document ONVIF discovery. It does not work for me.
- [RTSP_to_VirtualCam](https://github.com/dabulina/RTSP_to_VirtualCam) (GPL-3.0) is a Python/PyQt5 application built on PyAV, OpenCV and pyvirtualcam. It runs on Windows, macOS and Linux, and has automatic reconnection with backoff and a test pattern while the stream is down. It has no installer and no ONVIF support.

What this project adds is a C++ video engine, ONVIF discovery and profile lookup, and an engine that can run without the GUI. If one of them fits your needs better, use it.

### What this project does differently

- **Native video path.** The engine that receives, converts and sends frames is written in C++ with FFmpeg libraries. The aim is to avoid per-frame work in Python and keep latency low. I have not benchmarked it against the projects above, so treat this as a design goal.
- **ONVIF for setup only.** ONVIF is used to discover cameras and read profiles and stream URLs. Video always travels over RTSP.
- **Engine and interface are separate.** The engine can run on its own from a config file. The Python/Tkinter interface is optional.
- **Small dependency set.** It uses Unity Capture as the virtual device (its DirectShow filter is MIT-licensed) and does not require OBS Studio.
- **Windows installer with per-user settings.** Program files go in Program Files; editable settings live in `%LOCALAPPDATA%\\CamaraImouControl\\`.
- **Move camera from the interface** 
- **Able to crop, flip and cut image**

## Why C++ for the engine

The engine is written in C++ on purpose. Speed matters here: every frame has to be received, decoded, converted to RGBA, cropped, scaled, flipped and copied into the virtual camera's shared memory, many times per second, for as long as a video call lasts. In C++ all of that happens in a single native process that calls the FFmpeg libraries directly, with no interpreter or extra layers in between.

It could be done in Python, and it is certainly possible, but the delay becomes a problem. Moving raw video frames through Python bindings, copying them between buffers and processing them per pixel adds latency and CPU use, and for a live webcam that lag is very noticeable in a call. I chose to keep the video path in C++ and use Python only where speed doesn't matter: the control UI, the configuration and the ONVIF discovery.

I had compiled the FFmeg libraries myself to reduce the project's file size. It takes a while but is worth.

## How it works

```text
IP camera --RTSP--> CamaraImou.exe --> Unity Capture --> Teams / Zoom / OBS
                      (C++ engine)     (virtual webcam)
                           ^
                           | config.ini
                           |
               CamaraImou-Control.exe (optional UI)
```

The project has two parts:

- **Engine (`CamaraImou.exe`)**: a C++ program that connects to the camera over RTSP and decodes the video with the FFmpeg libraries. It applies cropping, black bars, scaling and flipping, then sends the frames to Unity Capture.
- **UI (`CamaraImou-Control.exe`)**: a Python/Tkinter app that edits the configuration, starts and stops the engine, shows a preview, helps to move, and helps find the camera's URL through ONVIF.

The UI is optional: the engine works on its own.

### ONVIF

ONVIF is only used to discover cameras, list video profiles and get the RTSP URL. It does not carry the video. If it doesn't work for you, you can type the RTSP URL by hand.

To avoid a compatibility problem on Windows with the `onvif-zeep` library, the profile query uses direct SOAP requests (`onvif_direct.py`).

## With and without the UI

### With the UI

1. Open **Camara Imou Control**.
2. On the **URL** tab, paste your camera's RTSP URL. Under **Advanced** you can search via ONVIF or enter the IP, user and password.
3. Click **Save**, then **Start**.
4. In your video-call app, choose **Unity Video Capture** as the camera.

### Without the UI

Edit `config.ini` next to `CamaraImou.exe`:

```ini
[video]
rtsp=rtsp://user:password@192.168.1.50:554/path
ancho=1280
alto=720
dispositivo=0
transporte=tcp
```

Then run `CamaraImou.exe`. It also accepts an alternative configuration file:

```text
CamaraImou.exe --config path\to\config.ini
```

## Requirements

- 64-bit Windows.
- A camera reachable over the network with RTSP.
- [Unity Capture](https://github.com/schellingb/UnityCapture) registered as a DirectShow filter (the installer does this).

## Installation

The installer (Inno Setup) copies the files, registers Unity Capture and creates the shortcuts. It needs administrator rights only to install; afterwards the app runs as a normal user.

Editable settings and temporary files are stored in:

```text
%LOCALAPPDATA%\CamaraImouControl\
```

## Building

- **Engine:** `camara.cpp` with the FFmpeg libraries (libavformat, libavcodec, libswscale, libavutil).
- **UI:** Python with `Pillow` and `requests`, packaged with PyInstaller:

```bat
python -m PyInstaller --noconfirm --clean --name "CamaraImou-Control" --windowed --icon "camara-imou-control.ico" --add-data "camara-imou-control.png;." --add-data "camara-imou-control.ico;." interfaz.py
```

- **Installer:** Inno Setup with `instalador.iss`.

## Limitations

- Windows only.
- Video only, no audio.
- One camera per instance.
- Tested only with one Imou Ranger 2.
- RTSP credentials may be stored in plain text in `config.ini` if you enable the remember option.
- Testing has been manual.

## Third-party components

This project builds on other people's work and doesn't try to replace it:

| Component | Used for | License |
|---|---|---|
| [Unity Capture](https://github.com/schellingb/UnityCapture) | DirectShow virtual webcam | See its repository |
| [FFmpeg](https://ffmpeg.org) | RTSP decoding and preview | LGPL 2.1+, or GPL depending on the build |
| [PyInstaller](https://pyinstaller.org) | Packaging the UI | GPL 2.0 with an exception for your own applications |
| [Inno Setup](https://jrsoftware.org/isinfo.php) | Building the installer | Inno Setup's own license |
| ONVIF / WS-Discovery | Standards used to discover and query cameras | Public specifications |

If you distribute binaries that include FFmpeg, check the terms of the specific build. If it includes GPL parts, the applicable license changes.

## License

MIT. The original code is offered as is, with no warranty. Third-party components keep their original licenses.

## Credits

Code generated with the help of an AI, then reviewed and tested manually by me. Thanks to the authors of Unity Capture, FFmpeg and the tools listed above.
