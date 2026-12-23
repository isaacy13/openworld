// SPDX-License-Identifier: Apache-2.0
//
// Core ML for the `coreml` feature (decisions §22: Apple's engine). The calls `src/coreml.rs`
// makes, as `src/dnn.rs` makes of OpenCV: load a model, read its input sizes and output names,
// run one picture. A model is the package `eval/coreml/convert.py` wrote, copied by the bundle
// from the bytes it checked; it is compiled here and runs on the CPU, or the CPU and GPU.

#import <CoreML/CoreML.h>
#import <Foundation/Foundation.h>

#include <algorithm>
#include <cstddef>
#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace {

thread_local std::string last_error;

void fail(NSString *what, NSError *error) {
  NSString *text = error ? [NSString stringWithFormat:@"%@ %@", what, error.localizedDescription] : what;
  last_error = text.UTF8String ? text.UTF8String : "Core ML gave no reason.";
}

}  // namespace

// The compiled model, removed when the last instance made from it is freed.
struct Compiled {
  NSURL *url = nil;
  ~Compiled() {
    if (url) [[NSFileManager defaultManager] removeItemAtURL:url error:nil];
  }
};

struct OwCml {
  MLModel *model = nil;
  MLModelConfiguration *config = nil;
  std::shared_ptr<Compiled> compiled;
  std::vector<std::string> names;
  std::vector<std::vector<float>> outputs;
  // 0: one fixed size; 1: any size in a range; 2: a list of sizes. Sizes are (height, width).
  int kind = 0;
  std::vector<std::pair<int, int>> sizes;
};

extern "C" const char *ow_cml_last_error(void) { return last_error.c_str(); }

extern "C" OwCml *ow_cml_load(const char *package, int gpu) {
  @autoreleasepool {
    NSError *error = nil;
    NSURL *url = [NSURL fileURLWithPath:[NSString stringWithUTF8String:package]];
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    auto compiled = std::make_shared<Compiled>();
    compiled->url = [MLModel compileModelAtURL:url error:&error];
#pragma clang diagnostic pop
    if (!compiled->url) {
      fail(@"The model did not compile.", error);
      return nullptr;
    }
    MLModelConfiguration *config = [[MLModelConfiguration alloc] init];
    config.computeUnits = gpu ? MLComputeUnitsCPUAndGPU : MLComputeUnitsCPUOnly;
    MLModel *model = [MLModel modelWithContentsOfURL:compiled->url configuration:config error:&error];
    if (!model) {
      fail(@"The model did not load.", error);
      return nullptr;
    }
    MLMultiArrayConstraint *input = model.modelDescription.inputDescriptionsByName[@"input"].multiArrayConstraint;
    if (!input || input.shape.count != 4) {
      fail(@"The model has no picture input named input.", nil);
      return nullptr;
    }
    auto *m = new OwCml();
    m->model = model;
    m->config = config;
    m->compiled = compiled;
    MLMultiArrayShapeConstraint *shapes = input.shapeConstraint;
    if (shapes.type == MLMultiArrayShapeConstraintTypeEnumerated) {
      m->kind = 2;
      for (NSArray<NSNumber *> *shape in shapes.enumeratedShapes) {
        if (shape.count == 4) m->sizes.emplace_back(shape[2].intValue, shape[3].intValue);
      }
    } else if (shapes.type == MLMultiArrayShapeConstraintTypeRange && shapes.sizeRangeForDimension.count == 4 &&
               (shapes.sizeRangeForDimension[2].rangeValue.length > 1 || shapes.sizeRangeForDimension[3].rangeValue.length > 1)) {
      m->kind = 1;
    } else {
      // One size, however Core ML describes it: no constraint, or a range that holds one size.
      m->sizes.emplace_back(input.shape[2].intValue, input.shape[3].intValue);
    }
    for (NSString *name in model.modelDescription.outputDescriptionsByName) m->names.emplace_back(name.UTF8String);
    std::sort(m->names.begin(), m->names.end());
    return m;
  }
}

// Another instance of the model, from the same compiled model and settings.
extern "C" OwCml *ow_cml_copy(const OwCml *m) {
  @autoreleasepool {
    NSError *error = nil;
    MLModel *model = [MLModel modelWithContentsOfURL:m->compiled->url configuration:m->config error:&error];
    if (!model) {
      fail(@"The model did not load.", error);
      return nullptr;
    }
    auto *copy = new OwCml(*m);
    copy->model = model;
    copy->outputs.clear();
    return copy;
  }
}

extern "C" void ow_cml_free(OwCml *m) {
  if (!m) return;
  @autoreleasepool {
    delete m;
  }
}

extern "C" int ow_cml_kind(const OwCml *m) { return m->kind; }
extern "C" size_t ow_cml_size_count(const OwCml *m) { return m->sizes.size(); }

extern "C" void ow_cml_size(const OwCml *m, size_t i, int *h, int *w) {
  *h = m->sizes[i].first;
  *w = m->sizes[i].second;
}

extern "C" size_t ow_cml_output_count(const OwCml *m) { return m->names.size(); }
extern "C" const char *ow_cml_output_name(const OwCml *m, size_t i) { return m->names[i].c_str(); }

// Every element of `array`, in row-major order, as f32 whatever its strides and type.
static bool copy_out(MLMultiArray *array, std::vector<float> &out) {
  const NSInteger rank = (NSInteger)array.shape.count;
  std::vector<NSInteger> shape(rank), strides(rank);
  size_t count = 1;
  for (NSInteger k = 0; k < rank; ++k) {
    shape[k] = array.shape[k].integerValue;
    strides[k] = array.strides[k].integerValue;
    if (shape[k] < 0 || strides[k] < 0) return false;
    count *= (size_t)shape[k];
  }
  const MLMultiArrayDataType type = array.dataType;
  size_t width = type == MLMultiArrayDataTypeFloat32 ? 4 : type == MLMultiArrayDataTypeFloat16 ? 2 : type == MLMultiArrayDataTypeDouble ? 8 : 0;
  if (width == 0) return false;
  out.assign(count, 0.0f);
  float *dst = out.data();
  __block bool ok = true;
  [array getBytesWithHandler:^(const void *bytes, NSInteger size) {
    std::vector<NSInteger> index(rank, 0);
    for (size_t i = 0; i < count; ++i) {
      NSInteger offset = 0;
      for (NSInteger k = 0; k < rank; ++k) offset += index[k] * strides[k];
      if ((size_t)(offset + 1) * width > (size_t)size) {
        ok = false;
        return;
      }
      if (type == MLMultiArrayDataTypeFloat32) {
        dst[i] = static_cast<const float *>(bytes)[offset];
      } else if (type == MLMultiArrayDataTypeFloat16) {
        dst[i] = (float)static_cast<const __fp16 *>(bytes)[offset];
      } else {
        dst[i] = (float)static_cast<const double *>(bytes)[offset];
      }
      for (NSInteger k = rank - 1; k >= 0; --k) {
        if (++index[k] < shape[k]) break;
        index[k] = 0;
      }
    }
  }];
  return ok;
}

extern "C" int ow_cml_run(OwCml *m, const float *data, int n, int c, int h, int w) {
  @autoreleasepool {
    NSError *error = nil;
    NSArray<NSNumber *> *shape = @[ @(n), @(c), @(h), @(w) ];
    NSArray<NSNumber *> *strides = @[ @(c * h * w), @(h * w), @(w), @1 ];
    MLMultiArray *array = [[MLMultiArray alloc] initWithDataPointer:(void *)data
                                                              shape:shape
                                                           dataType:MLMultiArrayDataTypeFloat32
                                                            strides:strides
                                                        deallocator:nil
                                                              error:&error];
    if (!array) {
      fail(@"The picture was not accepted.", error);
      return 1;
    }
    MLDictionaryFeatureProvider *features =
        [[MLDictionaryFeatureProvider alloc] initWithDictionary:@{@"input" : [MLFeatureValue featureValueWithMultiArray:array]}
                                                          error:&error];
    if (!features) {
      fail(@"The picture was not accepted.", error);
      return 1;
    }
    id<MLFeatureProvider> result = [m->model predictionFromFeatures:features error:&error];
    if (!result) {
      fail(@"The model did not run.", error);
      return 1;
    }
    m->outputs.assign(m->names.size(), {});
    for (size_t i = 0; i < m->names.size(); ++i) {
      NSString *name = [NSString stringWithUTF8String:m->names[i].c_str()];
      MLMultiArray *out = [result featureValueForName:name].multiArrayValue;
      if (!out || !copy_out(out, m->outputs[i])) {
        fail([NSString stringWithFormat:@"The output %@ was not read.", name], nil);
        return 1;
      }
    }
    return 0;
  }
}

extern "C" const float *ow_cml_output(const OwCml *m, size_t i, size_t *len) {
  if (i >= m->outputs.size()) return nullptr;
  *len = m->outputs[i].size();
  return m->outputs[i].data();
}
