// Two-pass volume renderer derived from the project's output/hip30/render.mm.
// The per-shot shader and texture data live in the current job, not in this host.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <cstdio>
#include <cstdlib>
#include <chrono>
#include <vector>

static void require(bool ok, NSString *message) {
    if (!ok) {
        fprintf(stderr, "%s\n", (message ?: @"Metal 调用失败").UTF8String);
        exit(1);
    }
}
static id<MTLTexture> texture(id<MTLDevice> gpu, int w, int h, int d, NSString *format, NSString *path) {
    auto desc = [MTLTextureDescriptor new];
    desc.textureType = d > 1 ? MTLTextureType3D : MTLTextureType2D;
    desc.width = w; desc.height = h; desc.depth = d;
    // Intel Macs with discrete GPUs can use managed textures for CPU uploads.
    // The intermediate texture is read and written only by the GPU.
    if (!path) desc.storageMode = MTLStorageModePrivate;
    else if (gpu.hasUnifiedMemory) desc.storageMode = MTLStorageModeShared;
    else desc.storageMode = MTLStorageModeManaged;
    desc.usage = MTLTextureUsageShaderRead | (path ? 0 : MTLTextureUsageShaderWrite);
    size_t stride = 0;
    if ([format isEqual:@"r16f"]) { desc.pixelFormat = MTLPixelFormatR16Float; stride = 2; }
    if ([format isEqual:@"rgba16f"]) { desc.pixelFormat = MTLPixelFormatRGBA16Float; stride = 8; }
    if ([format isEqual:@"rgba8"]) { desc.pixelFormat = MTLPixelFormatRGBA8Unorm; stride = 4; }
    require(w>0 && h>0 && d>0 && stride, @"无效纹理");
    auto tex = [gpu newTextureWithDescriptor:desc];
    require(tex != nil, @"纹理分配失败");
    if (path) {
        NSData *data = [NSData dataWithContentsOfFile:path options:NSDataReadingMappedIfSafe error:nil];
        require(data.length == stride*w*h*d, [@"纹理长度不符 " stringByAppendingString:path]);
        [tex replaceRegion:MTLRegionMake3D(0,0,0,w,h,d) mipmapLevel:0 slice:0 withBytes:data.bytes
                 bytesPerRow:stride*w bytesPerImage:stride*w*h];
    }
    return tex;
}
int main(int argc, char **argv) {
    @autoreleasepool {
        require(argc==6 || (argc>=7 && strcmp(argv[4],"--frames")==0),
                @"usage: render width height samples first last | --frames i j ...");
        int w=atoi(argv[1]), h=atoi(argv[2]), spp=atoi(argv[3]), first=atoi(argv[4]), last=atoi(argv[5]);
        std::vector<int> selected;
        if (argc>6) {
            for (int i=5;i<argc;i++) selected.push_back(atoi(argv[i]));
            first=0; last=int(selected.size())-1;
        }
        require(w>0 && h>0 && w<=8192 && h<=8192 && spp>0 && first>=0 && last>=first, @"无效的渲染范围");
        auto gpu=MTLCreateSystemDefaultDevice();
        require(gpu != nil, @"当前环境无 Metal 设备");
        auto queue=[gpu newCommandQueue];
        NSError *err=nil;
        NSString *src=[NSString stringWithContentsOfFile:@"scene.metal" encoding:NSUTF8StringEncoding error:&err];
        require(src != nil,err.description);
        auto lib=[gpu newLibraryWithSource:src options:nil error:&err];
        require(lib != nil,err.description);
        id<MTLComputePipelineState> pipeline[2];
        for (int i=0;i<2;i++) {
            auto fn=[lib newFunctionWithName:i?@"optics":@"trace"];
            require(fn != nil,@"scene.metal 需提供 trace 和 optics");
            pipeline[i]=[gpu newComputePipelineStateWithFunction:fn error:&err];
            require(pipeline[i] != nil,err.description);
        }
        auto inputs=[NSMutableDictionary<NSNumber *,id<MTLTexture>> dictionary];
        NSData *file=[NSData dataWithContentsOfFile:@"textures.json"];
        require(file != nil,@"缺少 textures.json");
        NSArray *spec=[NSJSONSerialization JSONObjectWithData:file options:0 error:&err];
        require([spec isKindOfClass:NSArray.class],@"纹理清单需为数组");
        for (NSArray *row in spec) @autoreleasepool {
            require([row isKindOfClass:NSArray.class] && row.count==6,@"纹理清单每项需 6 个值");
            int index=[row[0] intValue];
            require(index>=0 && index<31 && index!=5 && !inputs[@(index)],@"纹理编号冲突");
            inputs[@(index)]=texture(gpu,[row[2] intValue],[row[3] intValue],[row[4] intValue],row[1],row[5]);
        }
        // One ordered Metal queue serializes the shared intermediate. Two final buffers
        // let the GPU render the next frame while the encoder consumes the previous one.
        auto shade=texture(gpu,w,h,1,@"rgba16f",nil);
        size_t size=size_t(w)*h*4;
        id<MTLBuffer> output[2];
        id<MTLCommandBuffer> work[2];
        for (int i=0;i<2;i++) {
            output[i]=[gpu newBufferWithLength:size options:MTLResourceStorageModeShared];
            require(output[i] != nil,@"渲染缓冲区不足");
        }
        auto start=std::chrono::steady_clock::now();
        for (long f=first;f<=long(last)+1;f++) @autoreleasepool {
            int slot=f%2;
            if (f<=last) {
                auto cmd=[queue commandBuffer];
                int cfg[4]={w,h,selected.empty()?int(f):selected[f],spp};
                for (int pass=0;pass<2;pass++) {
                    auto enc=[cmd computeCommandEncoder];
                    [enc setComputePipelineState:pipeline[pass]];
                    [enc setBytes:cfg length:sizeof(cfg) atIndex:0];
                    if (pass==0) {
                        for (NSNumber *i in inputs) [enc setTexture:inputs[i] atIndex:i.unsignedIntegerValue];
                        [enc setTexture:shade atIndex:5];
                    } else {
                        [enc setTexture:shade atIndex:0];
                        [enc setBuffer:output[slot] offset:0 atIndex:1];
                    }
                    [enc dispatchThreads:MTLSizeMake(w,h,1) threadsPerThreadgroup:MTLSizeMake(16,8,1)];
                    [enc endEncoding];
                }
                [cmd commit]; work[slot]=cmd;
            }
            if (f==first) continue;
            auto prev=work[1-slot];
            [prev waitUntilCompleted];
            require(prev.status==MTLCommandBufferStatusCompleted,prev.error.description);
            require(fwrite(output[1-slot].contents,1,size,stdout)==size,@"图像管道中断");
            if ((f-first)%12==0 || f>last)
                fprintf(stderr,"%ld/%d %.3fs\n", f-first, last-first+1,
                        std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count());
        }
        return fflush(stdout)==0 ? 0 : 2;
    }
}
