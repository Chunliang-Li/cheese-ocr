// Apple Silicon ONNX Runtime bridge. Each graph has one input and one output.
#include "Runtime.h"
#define ORT_API_MANUAL_INIT
#include <onnxruntime_cxx_api.h>
#include <dlfcn.h>
#include <algorithm>
#include <array>
#include <cstdio>
#include <stdexcept>
#include <string>
namespace {
// Only load the embedded library when a model is explicitly requested.
// If macOS rejects it, report one error and stop. No retries or security overrides.
struct Runtime {
    void* handle = nullptr;
    std::string problem;
    Runtime() {
        handle = dlopen("@executable_path/../Frameworks/libonnxruntime.1.23.2.dylib", RTLD_NOW | RTLD_LOCAL);
        if (!handle) {
            problem = "系统未能载入 ONNX Runtime。已停止识别，不会重试。请检查应用完整性和签名。";
            return;
        }
        auto base = reinterpret_cast<decltype(&OrtGetApiBase)>(dlsym(handle,"OrtGetApiBase"));
        const OrtApi* api = base ? base()->GetApi(ORT_API_VERSION) : nullptr;
        if (!api) { problem = "ONNX Runtime 版本不匹配。"; return; }
        Ort::InitApi(api);
    }
};
Runtime& sharedRuntime() { static Runtime runtime; return runtime; }
struct Model {
    Ort::Session session{nullptr};
    std::string input, output;
    explicit Model(const char *path, int threads) {
        static Ort::Env env(ORT_LOGGING_LEVEL_ERROR, "CheeseMac");
        Ort::SessionOptions options;
        options.SetIntraOpNumThreads(threads);
        options.SetInterOpNumThreads(1);
        options.DisableMemPattern();
        options.DisableCpuMemArena();
        options.AddConfigEntry("session.intra_op.allow_spinning", "0");
        options.AddConfigEntry("session.inter_op.allow_spinning", "0");
        session = Ort::Session(env, path, options);
        if (session.GetInputCount() != 1 || session.GetOutputCount() != 1)
            throw std::runtime_error("Unexpected number of graph endpoints");
        Ort::AllocatorWithDefaultOptions allocator;
        input = session.GetInputNameAllocated(0, allocator).get();
        output = session.GetOutputNameAllocated(0, allocator).get();
    }
};
}
void *cheese_open(const char *path, int threads, char *error) {
    try {
        auto& runtime = sharedRuntime();
        if (!runtime.problem.empty()) throw std::runtime_error(runtime.problem);
        return new Model(path, threads);
    }
    catch (const std::exception &e) { std::snprintf(error, 2048, "%s", e.what()); return nullptr; }
}
void cheese_close(void *handle) { delete static_cast<Model *>(handle); }
int cheese_infer(void *handle, const float *pixels, int batch, int height, int width,
                 float *scores, int64_t *tokens, int count, char *error) {
    try {
        Model &m = *static_cast<Model *>(handle);
        const std::array<int64_t,4> shape{batch, 3, height, width};
        auto memory = Ort::MemoryInfo::CreateCpu(OrtDeviceAllocator, OrtMemTypeDefault);
        auto tensor = Ort::Value::CreateTensor<float>(memory, const_cast<float *>(pixels),
                        size_t(batch)*3*height*width, shape.data(), shape.size());
        const char *input = m.input.c_str(), *output = m.output.c_str();
        auto values = m.session.Run(Ort::RunOptions{nullptr}, &input, &tensor, 1, &output, 1);
        const auto info = values[0].GetTensorTypeAndShapeInfo();
        auto dims = info.GetShape();
        if (count <= 0 || info.GetElementCount() != size_t(count) || dims.empty() || dims[0] != batch)
            throw std::runtime_error("Unexpected ONNX output shape");
        if (tokens && info.GetElementType() == ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64 &&
            dims.size()==2 && dims[1]==width/8)
            std::copy_n(values[0].GetTensorData<int64_t>(), count, tokens);
        else if (scores && info.GetElementType() == ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT &&
                 ((dims.size()==4 && dims[1]==1 && dims[2]==height && dims[3]==width) ||
                  (dims.size()==2 && dims[1]==2)))
            std::copy_n(values[0].GetTensorData<float>(), count, scores);
        else throw std::runtime_error("Unexpected ONNX output type or dimensions");
        return 1;
    } catch (const std::exception &e) { std::snprintf(error, 2048, "%s", e.what()); return 0; }
}

// Layout models use multiple inputs and outputs. Resolve the tensors by
// their actual graph names, independent of the order produced by the exporter.
#include <map>
#include <vector>
#include <memory>
namespace {
struct LayoutSession {
    Ort::Session session{nullptr};
    std::vector<std::string> input, output;
    LayoutSession(const char *path, int threads) {
        auto& rt=sharedRuntime();
        if(!rt.problem.empty())throw std::runtime_error(rt.problem);
        static Ort::Env env(ORT_LOGGING_LEVEL_ERROR, "CheeseLayout");
        Ort::SessionOptions options;
        options.SetIntraOpNumThreads(threads);
        options.SetInterOpNumThreads(1);
        options.DisableMemPattern();
        options.DisableCpuMemArena();
        options.AddConfigEntry("session.intra_op.allow_spinning","0");
        options.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_EXTENDED);
        session=Ort::Session(env,path,options);
        Ort::AllocatorWithDefaultOptions alloc;
        for(size_t i=0;i<session.GetInputCount();i++)
            input.emplace_back(session.GetInputNameAllocated(i,alloc).get());
        for(size_t i=0;i<session.GetOutputCount();i++)
            output.emplace_back(session.GetOutputNameAllocated(i,alloc).get());
        if(input.empty()||output.empty()||input.size()>8||output.size()>8)
            throw std::runtime_error("Unexpected layout graph endpoints");
    }
};
struct LayoutData { std::vector<int64_t> dims; std::vector<float> values; };
using LayoutResults = std::vector<LayoutData>;
}
void* cheese_layout_open(const char* path,int threads,char* error){
    try{return new LayoutSession(path,threads);}
    catch(const std::exception& e){std::snprintf(error,2048,"%s",e.what());return nullptr;}
}
void cheese_layout_close(void* handle){delete static_cast<LayoutSession*>(handle);}
void *cheese_layout_run(void* model,const char* names,int namesSize,const float* data,int64_t length,
                       const int64_t* dimensions,int dimCount,int inputCount,int* outputCount,char* error){
    try {
        if(!model||!data||!names||!dimensions||inputCount<1||inputCount>8||length<=0||namesSize<=0)
            throw std::runtime_error("Empty layout input");
        auto& m=*static_cast<LayoutSession*>(model);
        auto mem=Ort::MemoryInfo::CreateCpu(OrtDeviceAllocator,OrtMemTypeDefault);
        std::map<std::string,Ort::Value> tensors;
        int pos=0,off=0;
        int64_t read=0;
        for(int k=0;k<inputCount;k++){
            if(off>=dimCount||pos>=namesSize)throw std::runtime_error("Invalid tensor metadata");
            auto end=std::find(names+pos,names+namesSize,0);
            if(end==names+namesSize)throw std::runtime_error("Bad input name");
            std::string key(names+pos,end);
            pos=int(end-names)+1;
            auto rank=dimensions[off++];
            if(rank<1||rank>6||off+rank>dimCount)throw std::runtime_error("Invalid tensor rank");
            int64_t size=1;
            for(int j=0;j<rank;j++){
                auto n=dimensions[off+j];
                if(n<1||size>(length-read)/n)throw std::runtime_error("Invalid tensor shape");
                size*=n;
            }
            tensors.emplace(key,Ort::Value::CreateTensor<float>(mem,const_cast<float*>(data+read),
                                                                size,dimensions+off,rank));
            read+=size; off+=int(rank);
        }
        if(read!=length||off!=dimCount)throw std::runtime_error("Bad tensor length");
        std::vector<Ort::Value> inputs;
        std::vector<const char*> ins,outs;
        for(auto& key:m.input) {
            auto found=tensors.find(key);
            if(found==tensors.end() && tensors.size()==1 && m.input.size()==1)found=tensors.begin();
            if(found==tensors.end())throw std::runtime_error("Missing input "+key);
            ins.push_back(key.c_str());inputs.push_back(std::move(found->second));
        }
        for(auto& key:m.output)outs.push_back(key.c_str());
        auto result=m.session.Run(Ort::RunOptions{nullptr},ins.data(),inputs.data(),ins.size(),outs.data(),outs.size());
        auto output=std::make_unique<LayoutResults>();
        for(auto& value:result) {
            auto info=value.GetTensorTypeAndShapeInfo();
            auto n=info.GetElementCount();
            if(n>16000000||info.GetDimensionsCount()>6)throw std::runtime_error("Oversized layout output");
            LayoutData item;
            item.dims=info.GetShape();
            if(n)switch(info.GetElementType()){
                case ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT: {
                    auto ptr=value.GetTensorData<float>();item.values.assign(ptr,ptr+n);break; }
                case ONNX_TENSOR_ELEMENT_DATA_TYPE_INT32: {
                    auto ptr=value.GetTensorData<int32_t>();item.values.assign(ptr,ptr+n);break; }
                case ONNX_TENSOR_ELEMENT_DATA_TYPE_INT64: {
                    auto ptr=value.GetTensorData<int64_t>();item.values.assign(ptr,ptr+n);break; }
                default:throw std::runtime_error("Unsupported layout output type");
            }
            output->push_back(std::move(item));
        }
        *outputCount=int(output->size());return output.release();
    }catch(const std::exception& e){std::snprintf(error,2048,"%s",e.what());return nullptr;}
}
int cheese_layout_result(void* result,int index,FullOutputView* view){
    if(!result||!view||index<0)return 0;
    auto& all=*static_cast<LayoutResults*>(result);
    if(index>=int(all.size()))return 0;
    auto& item=all[index];
    view->rank=int(item.dims.size());
    std::copy(item.dims.begin(),item.dims.end(),view->dims);
    view->size=int64_t(item.values.size());view->data=item.values.data();return 1;
}
void cheese_layout_release(void* result){delete static_cast<LayoutResults*>(result);}
