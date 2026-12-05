// SPDX-License-Identifier: Apache-2.0
//
// The few OpenCV DNN calls the core makes, as plain C for src/dnn.rs. A network is
// read from bytes in memory (the bytes whose SHA-256 the core checked), on OpenCV's
// own engine, never its ONNX Runtime wrapper. No C++ exception crosses into Rust.

#include <opencv2/core.hpp>
#include <opencv2/dnn.hpp>

#include <cstddef>
#include <string>
#include <vector>

struct ow_dnn {
    cv::dnn::Net net;
    std::vector<std::string> names;
    std::vector<cv::Mat> outputs;
};

static thread_local std::string last_error;

template <typename F>
static int guarded(F&& body) {
    try {
        body();
        return 0;
    } catch (const std::exception& err) {
        last_error = err.what();
    } catch (...) {
        last_error = "unknown error";
    }
    return -1;
}

extern "C" {

const char* ow_dnn_last_error(void) { return last_error.c_str(); }

ow_dnn* ow_dnn_load(const unsigned char* bytes, size_t len) {
    ow_dnn* out = nullptr;
    int failed = guarded([&] {
        auto* net = new ow_dnn();
        try {
            net->net = cv::dnn::readNetFromONNX(reinterpret_cast<const char*>(bytes), len, cv::dnn::ENGINE_OPENCV);
            net->names = net->net.getUnconnectedOutLayersNames();
        } catch (...) {
            delete net;
            throw;
        }
        out = net;
    });
    return failed ? nullptr : out;
}

void ow_dnn_free(ow_dnn* net) { delete net; }

size_t ow_dnn_output_count(const ow_dnn* net) { return net->names.size(); }

const char* ow_dnn_output_name(const ow_dnn* net, size_t i) { return net->names[i].c_str(); }

// One NCHW float picture in; the outputs stay in `net` until the next run.
int ow_dnn_run(ow_dnn* net, const float* data, int n, int c, int h, int w) {
    return guarded([&] {
        const int shape[] = {n, c, h, w};
        cv::Mat input(4, shape, CV_32F, const_cast<float*>(data));
        net->net.setInput(input);
        std::vector<cv::Mat> outputs;
        net->net.forward(outputs, net->names);
        for (auto& out : outputs) {
            if (out.type() != CV_32F) {
                out.convertTo(out, CV_32F);
            }
            if (!out.isContinuous()) {
                out = out.clone();
            }
        }
        net->outputs = std::move(outputs);
    });
}

const float* ow_dnn_output(const ow_dnn* net, size_t i, size_t* len) {
    if (i >= net->outputs.size()) {
        *len = 0;
        return nullptr;
    }
    *len = net->outputs[i].total();
    return net->outputs[i].ptr<float>();
}

}  // extern "C"
