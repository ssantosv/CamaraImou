#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstdint>
#include <cstring>
#include <cwchar>
#include <vector>
#include <iostream>
#include <string>
#include <stdexcept>
#include <atomic>
#include <shellapi.h>
#pragma comment(lib, "Shell32.lib")

extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libswscale/swscale.h>
#include <libavutil/imgutils.h>
}

#include "shared.inl"

std::atomic<bool> running{true};

BOOL WINAPI stop(DWORD) {
    running = false;
    return TRUE;
}

int interrupt(void*) {
    return running ? 0 : 1;
}

std::wstring config;

int number(const wchar_t* key, int fallback) {
    return GetPrivateProfileIntW(L"video", key, fallback, config.c_str());
}

std::string text(const wchar_t* key, const wchar_t* fallback) {
    wchar_t b[4096];
    GetPrivateProfileStringW(L"video", key, fallback, b, 4096, config.c_str());

    int n = WideCharToMultiByte(CP_UTF8, 0, b, -1, nullptr, 0, nullptr, nullptr);
    std::string s(n, '\0');
    WideCharToMultiByte(CP_UTF8, 0, b, -1, s.data(), n, nullptr, nullptr);
    s.pop_back();

    return s;
}

struct Session {
    AVFormatContext* input = nullptr;
    AVCodecContext* codec = nullptr;
    AVPacket* packet = av_packet_alloc();
    AVFrame* frame = av_frame_alloc();
    SwsContext* rgba = nullptr;
    SwsContext* resize = nullptr;

    ~Session() {
        sws_freeContext(rgba);
        sws_freeContext(resize);
        av_packet_free(&packet);
        av_frame_free(&frame);
        avcodec_free_context(&codec);
        avformat_close_input(&input);
    }
};

int abrirRtsp(Session& s, const std::string& url, const std::string& transporte) {
    if (s.input) {
        avformat_close_input(&s.input);
        s.input = nullptr;
    }

    s.input = avformat_alloc_context();

    if (!s.input) {
        return AVERROR(ENOMEM);
    }

    s.input->interrupt_callback.callback = interrupt;
    s.input->interrupt_callback.opaque = nullptr;

    AVDictionary* opts = nullptr;
    av_dict_set(&opts, "rtsp_transport", transporte.c_str(), 0);
    av_dict_set(&opts, "rw_timeout", "5000000", 0);

    int status = avformat_open_input(&s.input, url.c_str(), nullptr, &opts);
    av_dict_free(&opts);

    if (status < 0) {
        avformat_close_input(&s.input);
        s.input = nullptr;
        return status;
    }

    status = avformat_find_stream_info(s.input, nullptr);

    if (status < 0) {
        avformat_close_input(&s.input);
        s.input = nullptr;
    }

    return status;
}

void mostrarErrorFfmpeg(const std::string& transporte, int status) {
    char error[AV_ERROR_MAX_STRING_SIZE] = {0};
    av_strerror(status, error, sizeof(error));

    std::cerr << "RTSP " << transporte << " failed: "
              << status << " (" << error << ")\n";
}

struct SenderInstance {
    HANDLE handle = nullptr;
    bool acquire(int device) {
        std::wstring name = L"Local\\CamaraImou_Emisor_" + std::to_wstring(device);
        handle = CreateMutexW(nullptr, FALSE, name.c_str());
        return handle && GetLastError() != ERROR_ALREADY_EXISTS;
    }
    ~SenderInstance() { if (handle) CloseHandle(handle); }
};

int main() {
    std::cout << std::unitbuf;
    std::cerr << std::unitbuf;
    SetConsoleCtrlHandler(stop, TRUE);

    wchar_t path[32768];
    GetModuleFileNameW(nullptr, path, 32768);

    config = path;
    config = config.substr(0, config.find_last_of(L"\\/") + 1) + L"config.ini";

    int argumentCount = 0;
    LPWSTR* arguments = CommandLineToArgvW(GetCommandLineW(), &argumentCount);
    if (!arguments) return 2;
    bool validArguments = argumentCount == 1;
    if (argumentCount == 3 && std::wcscmp(arguments[1], L"--config") == 0) {
        config = arguments[2];
        validArguments = true;
    }
    LocalFree(arguments);
    if (!validArguments) {
        std::cerr << "Usage: CamaraImou.exe [--config file.ini]\n";
        return 2;
    }

    av_log_set_level(AV_LOG_QUIET);
    avformat_network_init();
    try {
        std::string url = text(L"rtsp", L"");

        if (url.empty() || url.find("CAMBIAR") != std::string::npos) {
            throw std::runtime_error("Edit rtsp in config.ini next to the EXE.");
        }

        int w = number(L"ancho", 1280);
        int h = number(L"alto", 720);
        int device = number(L"dispositivo", 0);

        if (w < 16 || h < 16 || w > 3840 || h > 2160 || device < 0 || device > 41) {
            throw std::runtime_error("Invalid resolution or device.");
        }

        std::string transport = text(L"transporte", L"tcp");

        if (transport != "tcp" && transport != "udp") {
            transport = "tcp";
        }

        SenderInstance instance;
        if (!instance.acquire(device)) throw std::runtime_error("Another engine already exists for this output, or it could not be acquired.");
        SharedImageMemory sender(device);

        std::cout << "Sender active. Unity Capture, index " << device
                  << ". Open Teams and select that camera. Ctrl+C to exit.\n";
        std::cout << "RTSP configured. Credentials omitted from the log.\n";
        std::cout << "Configured transport: " << transport << "\n";

        while (running) {
            Session s;

            if (!s.packet || !s.frame) {
                throw std::runtime_error("Out of memory.");
            }

            int status = abrirRtsp(s, url, transport);

            if (status < 0 && running) {
                mostrarErrorFfmpeg(transport, status);

                std::string alternativo = "udp";

                if (transport == "udp") {
                    alternativo = "tcp";
                }

                status = abrirRtsp(s, url, alternativo);

                if (status >= 0) {
                    transport = alternativo;
                    std::cerr << "RTSP connected using " << alternativo << ".\n";
                } else if (running) {
                    mostrarErrorFfmpeg(alternativo, status);
                }
            }

            if (status < 0) {
                if (!running) {
                    break;
                }

                std::cerr << "Could not open RTSP. Retrying in 2 seconds.\n";
                Sleep(2000);
                continue;
            }

            const AVCodec* dec = nullptr;

            int stream = av_find_best_stream(
                s.input,
                AVMEDIA_TYPE_VIDEO,
                -1,
                -1,
                &dec,
                0
            );

            if (stream < 0) {
                throw std::runtime_error("The stream does not contain compatible video.");
            }

            s.codec = avcodec_alloc_context3(dec);

            if (!s.codec) {
                throw std::runtime_error("Out of memory for the decoder.");
            }

            avcodec_parameters_to_context(
                s.codec,
                s.input->streams[stream]->codecpar
            );

            s.codec->thread_count = 1;

            if (avcodec_open2(s.codec, dec, nullptr) < 0) {
                throw std::runtime_error("Could not open the decoder.");
            }

            std::vector<uint8_t> original;
            std::vector<uint8_t> output(size_t(w) * h * 4);

            bool first = true;
            int reportedWidth = 0, reportedHeight = 0;
            bool waiting = false;

            while (running && av_read_frame(s.input, s.packet) >= 0) {
                if (s.packet->stream_index == stream) {
                    int sent = avcodec_send_packet(s.codec, s.packet);

                    if (sent >= 0) {
                        while (avcodec_receive_frame(s.codec, s.frame) == 0) {
                            int iw = s.frame->width;
                            int ih = s.frame->height;
                            if (iw != reportedWidth || ih != reportedHeight) {
                                std::cout << "Input RTSP: " << iw << "x" << ih << "\n";
                                reportedWidth = iw; reportedHeight = ih;
                            }

                            int left = number(L"recorte_izquierda", 0);
                            int top = number(L"recorte_arriba", 0);
                            int right = number(L"recorte_derecha", 0);
                            int bottom = number(L"recorte_abajo", 0);

                            int cw = iw - left - right;
                            int ch = ih - top - bottom;

                            if (left < 0 || top < 0 || right < 0 || bottom < 0 ||
                                cw < 16 || ch < 16) {
                                throw std::runtime_error(
                                    "Invalid crop for the RTSP resolution."
                                );
                            }

                            original.resize(size_t(iw) * ih * 4);

                            s.rgba = sws_getCachedContext(
                                s.rgba,
                                iw,
                                ih,
                                (AVPixelFormat)s.frame->format,
                                iw,
                                ih,
                                AV_PIX_FMT_RGBA,
                                SWS_BILINEAR,
                                nullptr,
                                nullptr,
                                nullptr
                            );

                            s.resize = sws_getCachedContext(
                                s.resize,
                                cw,
                                ch,
                                AV_PIX_FMT_RGBA,
                                w,
                                h,
                                AV_PIX_FMT_RGBA,
                                SWS_BILINEAR,
                                nullptr,
                                nullptr,
                                nullptr
                            );

                            if (!s.rgba || !s.resize) {
                                throw std::runtime_error("Conversion error.");
                            }

                            uint8_t* dst[4];
                            dst[0] = original.data();
                            dst[1] = nullptr;
                            dst[2] = nullptr;
                            dst[3] = nullptr;

                            int stride[4];
                            stride[0] = iw * 4;
                            stride[1] = 0;
                            stride[2] = 0;
                            stride[3] = 0;

                            sws_scale(
                                s.rgba,
                                s.frame->data,
                                s.frame->linesize,
                                0,
                                ih,
                                dst,
                                stride
                            );

                            // Black masks applied in pixels of the original RTSP image.
                            // Applied before the final crop, scaling, and flip.
                            int franjaArriba = number(L"franja_negra_arriba", 0);
                            int franjaAbajo = number(L"franja_negra_abajo", 0);
                            if (franjaArriba < 0) franjaArriba = 0;
                            if (franjaArriba > ih) franjaArriba = ih;
                            if (franjaAbajo < 0) franjaAbajo = 0;
                            if (franjaAbajo > ih) franjaAbajo = ih;

                            for (int y = 0; y < ih; ++y) {
                                if (y >= franjaArriba && y < ih - franjaAbajo)
                                    continue;
                                uint8_t* fila = original.data() + size_t(y) * iw * 4;
                                for (int x = 0; x < iw; ++x) {
                                    fila[x * 4 + 0] = 0;
                                    fila[x * 4 + 1] = 0;
                                    fila[x * 4 + 2] = 0;
                                    fila[x * 4 + 3] = 255;
                                }
                            }

                            const uint8_t* src[4];
                            src[0] = original.data() + (size_t(top) * iw + left) * 4;
                            src[1] = nullptr;
                            src[2] = nullptr;
                            src[3] = nullptr;

                        const bool voltear = number(L"voltear_vertical", 0) != 0;

						uint8_t* out[4];
						out[0] = output.data();
						out[1] = nullptr;
						out[2] = nullptr;
						out[3] = nullptr;

						int outstride[4];
						outstride[0] = w * 4;
						outstride[1] = 0;
						outstride[2] = 0;
						outstride[3] = 0;

						if (voltear) {
							out[0] = output.data() + (size_t(h - 1) * w * 4);
							outstride[0] = -(w * 4);
						}

						sws_scale(
							s.resize,
							src,
							stride,
							0,
							ch,
							out,
							outstride
						);

                            if (sender.SendIsReady()) {
                                auto result = sender.Send(
                                    w,
                                    h,
                                    w,
                                    (DWORD)output.size(),
                                    SharedImageMemory::FORMAT_UINT8,
                                    SharedImageMemory::RESIZEMODE_LINEAR,
                                    (SharedImageMemory::EMirrorMode)0,
                                    1000,
                                    output.data()
                                );

                                if (result == SharedImageMemory::SENDRES_TOOLARGE) {
                                    throw std::runtime_error(
                                        "Resolution too large for Unity Capture."
                                    );
                                }

                                if (first) {
                                    std::cout << "First frame sent. Input: "
                                              << iw << "x" << ih
                                              << ". Output: " << w << "x" << h << "\n";
                                    first = false;
                                }

                                waiting = false;
                            } else if (!waiting) {
                                std::cout << "Waiting for receiver: open Unity Capture in Teams.\n";
                                waiting = true;
                            }

                            av_frame_unref(s.frame);
                        }
                    }
                }

                av_packet_unref(s.packet);
            }

            if (running) {
                std::cerr << "RTSP disconnected. Reconnecting...\n";
                Sleep(1000);
            }
        }
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << "\n";

        avformat_network_deinit();
        return 1;
    }

    avformat_network_deinit();
    return 0;
}