// SPDX-License-Identifier: GPL-3.0-or-later
// Standard Linux ICD frontend. Little-endian words and owned recording frames
// cross NativeCall; every returned function pointer is ordinary guest ELF code.
#define _GNU_SOURCE
#define VK_ENABLE_BETA_EXTENSIONS
#define VK_USE_PLATFORM_WAYLAND_KHR
#include <vulkan/vulkan.h>
#include <vulkan/vk_icd.h>
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/auxv.h>
#include <sys/mman.h>
#include <time.h>
#include <pthread.h>

struct result { uint64_t value, fallback; };
extern struct result trames_vulkan_call(uint64_t, const uint64_t *, size_t);
typedef struct memory_record { uint64_t key,size; void *base,*mapped; size_t length; struct memory_record *next; VkAllocationCallbacks callbacks;int custom_allocator;
#ifdef __ANDROID__
    void *android_buffer;
#endif
} Memory;
typedef struct descriptor_template DescriptorTemplate;
static void free_templates(DescriptorTemplate *head);
typedef struct object_allocation ObjectAllocation;
typedef struct command_batch CommandBatch;
typedef struct dispatch {
    uintptr_t magic; uint64_t key;
    struct dispatch *device, *physical, *queue, *commands, *next;
    uint64_t parent,map_alignment,capabilities[2],compute_caps[4],enabled,bridge; uint32_t family,level;
    pthread_mutex_t lock; Memory *memories; DescriptorTemplate *templates;
    ObjectAllocation *allocations;VkAllocationCallbacks callbacks;VkSystemAllocationScope allocation_scope;int custom_allocator;
    CommandBatch *batch;
} Dispatch;
#define D(h) ((Dispatch *)(h))
#define KEY(h) (D(h)->key)
#define DEVICE(h) (D(h)->device)
#define DEVKEY(h) (DEVICE(h)->key)
#include "allocator.inc"
// Immutable process ABI and diagnostic options; no libc query on steady calls.
static int vulkan_gate(void) {
    static int state;int value=__atomic_load_n(&state,__ATOMIC_RELAXED);
    if(__builtin_expect(value!=0,1))return value>0;
    value=getauxval(0x54520008UL)==0x10006UL?1:-1;
    __atomic_store_n(&state,value,__ATOMIC_RELAXED);return value>0;
}
static int vulkan_trace_enabled(void) {
    static int state;int value=__atomic_load_n(&state,__ATOMIC_RELAXED);
    if(__builtin_expect(value!=0,1))return value>0;
    value=getenv("TRAMES_VULKAN_TRACE")?1:-1;
    __atomic_store_n(&state,value,__ATOMIC_RELAXED);return value>0;
}
static int vulkan_env_flag(const char *name) {const char *v=getenv(name);return !v || (strcmp(v,"0") && strcmp(v,"false") && strcmp(v,"off"));}
#define VULKAN_OPTION(name,env) static int name(void) {static int state;int v=__atomic_load_n(&state,__ATOMIC_RELAXED);if(v)return v>0;v=vulkan_env_flag(env)?1:-1;__atomic_store_n(&state,v,__ATOMIC_RELAXED);return v>0;}
VULKAN_OPTION(vulkan_batch_reset_enabled,"TRAMES_VULKAN_BATCH_RESET")
VULKAN_OPTION(vulkan_wait_backoff_enabled,"TRAMES_VULKAN_WAIT_BACKOFF")
VULKAN_OPTION(vulkan_compact_enabled,"TRAMES_VULKAN_COMPACT_WIRE")
VULKAN_OPTION(vulkan_tape_enabled,"TRAMES_VULKAN_COMMAND_TAPE")
static int vulkan_compact_calls;
static uint64_t vulkan_wait_initial(void) {return vulkan_wait_backoff_enabled()?20000:1000000;}
// Existing nanosleep yields the execution slot. Only the initial latency changes.
static void vulkan_wait_backoff(uint64_t *delay,uint64_t remaining) {
    uint64_t n=*delay<remaining?*delay:remaining;
    struct timespec sleep={0,(long)n};nanosleep(&sleep,NULL);
    *delay=*delay<500000?*delay*2:1000000;
}
static VkResult call_sized(unsigned op,const uint64_t *a,size_t bytes,const char *name) {
    if(!vulkan_gate())return VK_ERROR_INCOMPATIBLE_DRIVER;
    uint64_t legacy[16];const uint64_t *wire=a;size_t size=bytes;
    // Bootstrap and older hosts keep the original 128-byte envelope. Capability
    // negotiation happens once on physical-device discovery, before hot calls.
    if(!__atomic_load_n(&vulkan_compact_calls,__ATOMIC_RELAXED)){
        memset(legacy,0,sizeof(legacy));memcpy(legacy,a,bytes);wire=legacy;size=128;
    }
    VkResult r=(VkResult)(int32_t)trames_vulkan_call(op,wire,size).value;
    if(r<0 && vulkan_trace_enabled()){
        uint64_t preview[6]={0};memcpy(preview,a,bytes<sizeof(preview)?bytes:sizeof(preview));
        fprintf(stderr,"Trames Vulkan: %s op=%u result=%d args=[%llx,%llx,%llx,%llx,%llx,%llx]\n",name,op,r,(unsigned long long)preview[0],(unsigned long long)preview[1],(unsigned long long)preview[2],(unsigned long long)preview[3],(unsigned long long)preview[4],(unsigned long long)preview[5]);
    }
    return r;
}
#define VULKAN_ARG_BYTES(...) sizeof((const uint64_t[]){__VA_ARGS__})
#define CALL(op, ...) ((void)sizeof(char[VULKAN_ARG_BYTES(__VA_ARGS__)<=128?1:-1]),call_sized(op,(const uint64_t[]){__VA_ARGS__},VULKAN_ARG_BYTES(__VA_ARGS__),__func__))
#define PTR(p) ((uint64_t)(uintptr_t)(p))
// Unknown extension records belong to other loader/layer components. Decode
// known records at their ingress; never reject or inspect unknown payloads.
static int supported_next(const void *next) { (void)next; return 1; }
static const void *find_next(const void *chain,VkStructureType type) {
    const VkBaseInStructure *p=chain;for(unsigned n=0;p && n<64;n++,p=p->pNext)if(p->sType==type)return p;return NULL;
}
#define VALID(p, st) ((p) && (p)->sType==(st) && supported_next((p)->pNext))
#define CHECK(p, st) do { if (!VALID(p,st)) return VK_ERROR_FEATURE_NOT_PRESENT; } while (0)
static void check_result(VkResult r,const char *name) { if (r!=VK_SUCCESS) { fprintf(stderr,"Trames Vulkan: %s failed (%d)\n",name,r); abort(); } }
#define checked(r) check_result((r),__func__)
#include "command-batch.inc"
static void free_dispatch(Dispatch *d) {VkAllocationCallbacks callbacks=d->callbacks;int custom=d->custom_allocator;command_batch_free(d);allocations_clear(d);pthread_mutex_destroy(&d->lock);if(custom)callbacks.pfnFree(callbacks.pUserData,d);else free(d);}
static void free_memory_record(Memory *r){if(r->custom_allocator){VkAllocationCallbacks a=r->callbacks;a.pfnFree(a.pUserData,r);}else free(r);}
static Memory *memory(Dispatch *d,VkDeviceMemory key) {for (Memory *m=d->memories;m;m=m->next) if(m->key==(uint64_t)key)return m;return NULL;}

static uint64_t now_ns(void);
static int display_info(uint64_t key,uint64_t out[3]) { return CALL(key?80:79,key?key:PTR(out),key?PTR(out):0)==VK_SUCCESS && out[0]; }
#include "compute.inc"
static int wayland_available(void) {uint64_t available=0;return CALL(109,PTR(&available))==VK_SUCCESS && available;}
static VkResult display_extensions(const char *layer,uint32_t *count,VkExtensionProperties *out,int device,uint64_t caps,uint64_t compute) {
    if(layer)return VK_ERROR_LAYER_NOT_PRESENT;
    uint64_t info[3]={0};int fixed=display_info(0,info),wayland=wayland_available();
    const char *names[32+sizeof(compute_extensions)/sizeof(*compute_extensions)];uint32_t n=0;
    if(device){
        if(fixed || wayland)names[n++]=VK_KHR_SWAPCHAIN_EXTENSION_NAME;
        if(fixed || wayland)names[n++]=VK_KHR_INCREMENTAL_PRESENT_EXTENSION_NAME;
        names[n++]=VK_KHR_GET_MEMORY_REQUIREMENTS_2_EXTENSION_NAME;
        names[n++]=VK_KHR_DESCRIPTOR_UPDATE_TEMPLATE_EXTENSION_NAME;
        if(caps&1)names[n++]=VK_KHR_MAINTENANCE_1_EXTENSION_NAME;
        if(caps&2)names[n++]=VK_KHR_TIMELINE_SEMAPHORE_EXTENSION_NAME;
        if(caps&4)names[n++]=VK_KHR_DRIVER_PROPERTIES_EXTENSION_NAME;
        if(caps&8)names[n++]=VK_KHR_MAINTENANCE_2_EXTENSION_NAME;
        if(caps&16)names[n++]=VK_KHR_MULTIVIEW_EXTENSION_NAME;
        if(caps&32)names[n++]=VK_KHR_IMAGE_FORMAT_LIST_EXTENSION_NAME;
        if(caps&64)names[n++]=VK_KHR_CREATE_RENDERPASS_2_EXTENSION_NAME;
        if(caps&128)names[n++]=VK_KHR_IMAGELESS_FRAMEBUFFER_EXTENSION_NAME;
        if(caps&256)names[n++]=VK_EXT_SCALAR_BLOCK_LAYOUT_EXTENSION_NAME;
        if(caps&512)names[n++]=VK_KHR_PORTABILITY_SUBSET_EXTENSION_NAME;
        if(caps&1024)names[n++]=VK_EXT_TRANSFORM_FEEDBACK_EXTENSION_NAME;
        if(caps&2048)names[n++]=VK_EXT_VERTEX_ATTRIBUTE_DIVISOR_EXTENSION_NAME;
        if(caps&8192) {
            names[n++]=VK_KHR_EXTERNAL_MEMORY_EXTENSION_NAME;
            names[n++]=VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME;
            names[n++]=VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME;
            names[n++]=VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME;
            names[n++]=VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME;
        }
        for(unsigned i=0;i<sizeof(compute_extensions)/sizeof(*compute_extensions);i++)if(compute&compute_extensions[i].bit){int duplicate=0;for(unsigned j=0;j<n;j++)if(!strcmp(names[j],compute_extensions[i].name)){duplicate=1;break;}if(!duplicate)names[n++]=compute_extensions[i].name;}
    }
    else {
        if(fixed || wayland)names[n++]=VK_KHR_SURFACE_EXTENSION_NAME;
        if(fixed)names[n++]=VK_KHR_DISPLAY_EXTENSION_NAME;
        if(wayland)names[n++]=VK_KHR_WAYLAND_SURFACE_EXTENSION_NAME;
        names[n++]=VK_KHR_GET_PHYSICAL_DEVICE_PROPERTIES_2_EXTENSION_NAME;
        names[n++]=VK_KHR_EXTERNAL_MEMORY_CAPABILITIES_EXTENSION_NAME;
    }
    if(!out){*count=n;return VK_SUCCESS;}uint32_t capacity=*count;*count=capacity<n?capacity:n;
    for(uint32_t i=0;i<*count;i++){memset(out+i,0,sizeof(*out));strcpy(out[i].extensionName,names[i]);out[i].specVersion=!strcmp(names[i],VK_EXT_VERTEX_ATTRIBUTE_DIVISOR_EXTENSION_NAME)?3:(!strcmp(names[i],VK_KHR_FORMAT_FEATURE_FLAGS_2_EXTENSION_NAME) || !strcmp(names[i],VK_EXT_EXTENDED_DYNAMIC_STATE_3_EXTENSION_NAME))?2:(!strcmp(names[i],VK_KHR_GET_PHYSICAL_DEVICE_PROPERTIES_2_EXTENSION_NAME) || !strcmp(names[i],VK_KHR_MAINTENANCE_1_EXTENSION_NAME) || !strcmp(names[i],VK_KHR_TIMELINE_SEMAPHORE_EXTENSION_NAME))?2:1;}
    return capacity<n?VK_INCOMPLETE:VK_SUCCESS;
}
static int extensions(uint32_t count,const char *const *names,int device) {
    unsigned bits=0;for(uint32_t i=0;i<count;i++){
        unsigned bit=0;if(!strcmp(names[i],device?VK_KHR_SWAPCHAIN_EXTENSION_NAME:VK_KHR_SURFACE_EXTENSION_NAME))bit=1;
        else if(!device && !strcmp(names[i],VK_KHR_DISPLAY_EXTENSION_NAME))bit=2;
        else if(!device && !strcmp(names[i],VK_KHR_WAYLAND_SURFACE_EXTENSION_NAME))bit=4;
        else if(!device && !strcmp(names[i],VK_KHR_GET_PHYSICAL_DEVICE_PROPERTIES_2_EXTENSION_NAME))bit=8;
        else if(device && !strcmp(names[i],VK_KHR_GET_MEMORY_REQUIREMENTS_2_EXTENSION_NAME))bit=8;
        else if(device && !strcmp(names[i],VK_KHR_DESCRIPTOR_UPDATE_TEMPLATE_EXTENSION_NAME))bit=16;
        if(device && !strcmp(names[i],VK_KHR_MAINTENANCE_1_EXTENSION_NAME))bit=32;
        else if(device && !strcmp(names[i],VK_KHR_TIMELINE_SEMAPHORE_EXTENSION_NAME))bit=64;
        else if(device && !strcmp(names[i],VK_KHR_DRIVER_PROPERTIES_EXTENSION_NAME))bit=128;
        else if(device && !strcmp(names[i],VK_KHR_MAINTENANCE_2_EXTENSION_NAME))bit=256;
        else if(device && !strcmp(names[i],VK_KHR_MULTIVIEW_EXTENSION_NAME))bit=512;
        else if(device && !strcmp(names[i],VK_KHR_IMAGE_FORMAT_LIST_EXTENSION_NAME))bit=1024;
        else if(device && !strcmp(names[i],VK_KHR_CREATE_RENDERPASS_2_EXTENSION_NAME))bit=2048;
        else if(device && !strcmp(names[i],VK_KHR_IMAGELESS_FRAMEBUFFER_EXTENSION_NAME))bit=4096;
        else if(device && !strcmp(names[i],VK_EXT_SCALAR_BLOCK_LAYOUT_EXTENSION_NAME))bit=8192;
        else if(device && !strcmp(names[i],VK_KHR_PORTABILITY_SUBSET_EXTENSION_NAME))bit=16384;
        else if(device && !strcmp(names[i],VK_EXT_TRANSFORM_FEEDBACK_EXTENSION_NAME))bit=32768;
        else if(device && !strcmp(names[i],VK_EXT_VERTEX_ATTRIBUTE_DIVISOR_EXTENSION_NAME))bit=65536;
        else if(device && !strcmp(names[i],VK_KHR_INCREMENTAL_PRESENT_EXTENSION_NAME))bit=131072;
        if(!device && !strcmp(names[i],VK_KHR_EXTERNAL_MEMORY_CAPABILITIES_EXTENSION_NAME))continue;
        if(device && (!strcmp(names[i],VK_KHR_EXTERNAL_MEMORY_EXTENSION_NAME) || !strcmp(names[i],VK_KHR_EXTERNAL_MEMORY_FD_EXTENSION_NAME) ||
            !strcmp(names[i],VK_EXT_EXTERNAL_MEMORY_DMA_BUF_EXTENSION_NAME) || !strcmp(names[i],VK_EXT_IMAGE_DRM_FORMAT_MODIFIER_EXTENSION_NAME) || !strcmp(names[i],VK_EXT_QUEUE_FAMILY_FOREIGN_EXTENSION_NAME)))continue;
        // Original loaders may append an already enabled promoted extension.
        if(!bit){if(device && compute_extension(names[i]))continue;return -1;}bits|=bit;
    }
    if(device)return (bits&1)!=0;
    // These selected native render routes have different final image layouts.
    // A single instance uses one route; separate instances may use either.
    if((bits&6)==6)return -1;
    if(bits&4)return 2;if(bits&2)return 1;
    return bits&1 ? (wayland_available()?2:1) : 0;
}

static int has_extension(uint32_t count,const char *const *names,const char *name) {
    for(uint32_t i=0;i<count;i++)if(!strcmp(names[i],name))return 1;return 0;
}

VKAPI_ATTR VkResult VKAPI_CALL vkCreateInstance(const VkInstanceCreateInfo *info,const VkAllocationCallbacks *allocator,VkInstance *out) {
    *out=VK_NULL_HANDLE;if(!info || info->sType!=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO)return VK_ERROR_FEATURE_NOT_PRESENT;
    int wsi=extensions(info->enabledExtensionCount,info->ppEnabledExtensionNames,0);if(wsi<0 || info->enabledLayerCount)return VK_ERROR_EXTENSION_NOT_PRESENT;
    // Accept applications targeting newer versions. Physical-device queries
    // report the selected native profile, capped at Vulkan 1.2.
    if(info->flags)return VK_ERROR_INCOMPATIBLE_DRIVER;
    if(info->pApplicationInfo){
        const VkApplicationInfo *app=info->pApplicationInfo;
        if(!VALID(app,VK_STRUCTURE_TYPE_APPLICATION_INFO) || (app->apiVersion &&
           (VK_API_VERSION_VARIANT(app->apiVersion) || VK_API_VERSION_MAJOR(app->apiVersion)!=1)))return VK_ERROR_INCOMPATIBLE_DRIVER;
    }
    Dispatch *d=dispatch_with_allocator(0,NULL,allocator,VK_SYSTEM_ALLOCATION_SCOPE_INSTANCE);if(!d)return VK_ERROR_OUT_OF_HOST_MEMORY;
    VkResult r=CALL(1,PTR(&d->key),wsi);if(r!=VK_SUCCESS){free_dispatch(d);return r;}*out=(VkInstance)d;return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL vkDestroyInstance(VkInstance instance,const VkAllocationCallbacks *allocator) { (void)allocator;if (!instance)return;checked(CALL(2,KEY(instance)));if(D(instance)->physical)free_dispatch(D(instance)->physical);free_dispatch(D(instance)); }
VKAPI_ATTR VkResult VKAPI_CALL vkEnumerateInstanceVersion(uint32_t *out) {*out=VK_API_VERSION_1_2;return VK_SUCCESS;}
VKAPI_ATTR VkResult VKAPI_CALL vkEnumerateInstanceExtensionProperties(const char *layer,uint32_t *count,VkExtensionProperties *out) {return display_extensions(layer,count,out,0,0,0);}
VKAPI_ATTR VkResult VKAPI_CALL vkEnumerateInstanceLayerProperties(uint32_t *count,VkLayerProperties *out) {(void)out;*count=0;return VK_SUCCESS;}
VKAPI_ATTR VkResult VKAPI_CALL vkEnumerateDeviceExtensionProperties(VkPhysicalDevice physical,const char *layer,uint32_t *count,VkExtensionProperties *out) {return display_extensions(layer,count,out,1,D(physical)->capabilities[0],D(physical)->compute_caps[0]);}
VKAPI_ATTR VkResult VKAPI_CALL vkEnumerateDeviceLayerProperties(VkPhysicalDevice physical,uint32_t *count,VkLayerProperties *out) {(void)physical;(void)out;*count=0;return VK_SUCCESS;}
VKAPI_ATTR VkResult VKAPI_CALL vkEnumeratePhysicalDevices(VkInstance instance,uint32_t *count,VkPhysicalDevice *out) {
    uint32_t n=1;uint64_t key=0;VkResult r=CALL(3,KEY(instance),PTR(&n),PTR(&key));if(r!=VK_SUCCESS)return r;
    if (!out){*count=1;return VK_SUCCESS;}if (!*count)return VK_INCOMPLETE;
    Dispatch *i=D(instance);if(!i->physical)i->physical=dispatch_with_allocator(key,NULL,dispatch_allocator(i),VK_SYSTEM_ALLOCATION_SCOPE_INSTANCE);if(!i->physical)return VK_ERROR_OUT_OF_HOST_MEMORY;
    checked(CALL(115,key,PTR(i->physical->capabilities)));
    __atomic_store_n(&vulkan_compact_calls,(i->physical->capabilities[0]&(1UL<<19)) && vulkan_compact_enabled(),__ATOMIC_RELAXED);
    if(CALL(206,key,PTR(i->physical->compute_caps),4)!=VK_SUCCESS)memset(i->physical->compute_caps,0,sizeof(i->physical->compute_caps));
    *count=1;out[0]=(VkPhysicalDevice)i->physical;return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceProperties(VkPhysicalDevice p,VkPhysicalDeviceProperties *out) {checked(CALL(4,KEY(p),PTR(out)));}
VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceMemoryProperties(VkPhysicalDevice p,VkPhysicalDeviceMemoryProperties *out) {checked(CALL(5,KEY(p),PTR(out)));}
VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceQueueFamilyProperties(VkPhysicalDevice p,uint32_t *count,VkQueueFamilyProperties *out) {checked(CALL(6,KEY(p),PTR(count),PTR(out)));}
VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceFeatures(VkPhysicalDevice p,VkPhysicalDeviceFeatures *out) {checked(CALL(7,KEY(p),PTR(out)));}
VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceFormatProperties(VkPhysicalDevice p,VkFormat format,VkFormatProperties *out) {checked(CALL(58,KEY(p),format,PTR(out)));}
VKAPI_ATTR VkResult VKAPI_CALL vkGetPhysicalDeviceImageFormatProperties(VkPhysicalDevice p,VkFormat format,VkImageType type,VkImageTiling tiling,VkImageUsageFlags usage,VkImageCreateFlags flags,VkImageFormatProperties *out) {return CALL(59,KEY(p),format,type,tiling,usage,flags,PTR(out));}
VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceSparseImageFormatProperties(VkPhysicalDevice p,VkFormat format,VkImageType type,VkSampleCountFlagBits samples,VkImageUsageFlags usage,VkImageTiling tiling,uint32_t *count,VkSparseImageFormatProperties *out) {(void)p;(void)format;(void)type;(void)samples;(void)usage;(void)tiling;(void)out;*count=0;}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateDevice(VkPhysicalDevice p,const VkDeviceCreateInfo *info,const VkAllocationCallbacks *allocator,VkDevice *out) {
    *out=VK_NULL_HANDLE;if(!info || info->sType!=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO)return VK_ERROR_FEATURE_NOT_PRESENT;
    const VkPhysicalDeviceFeatures *features=info->pEnabledFeatures;
    const VkBaseInStructure *next=info->pNext;unsigned chain=0;int timeline=0,seen_timeline=0,imageless=0,seen_imageless=0,scalar=0,seen_scalar=0,seen_portability=0,feedback=0,seen_feedback=0,divisor=0,zero_divisor=0,seen_divisor=0;
    uint64_t compute_seen=0,legacy_features=0;FeatureBits compute_features=0;
    while(next && chain++<64){
        if(next->sType==VK_STRUCTURE_TYPE_DEVICE_GROUP_DEVICE_CREATE_INFO){
            const VkDeviceGroupDeviceCreateInfo *group=(const void *)next;
            if(group->physicalDeviceCount!=1 || !group->pPhysicalDevices || group->pPhysicalDevices[0]!=p)return VK_ERROR_FEATURE_NOT_PRESENT;
        }else if(next->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2){
            if(features)return VK_ERROR_FEATURE_NOT_PRESENT;
            features=&((const VkPhysicalDeviceFeatures2 *)next)->features;
        }else if(next->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_TIMELINE_SEMAPHORE_FEATURES){
            if(seen_timeline++)return VK_ERROR_FEATURE_NOT_PRESENT;
            timeline=((const VkPhysicalDeviceTimelineSemaphoreFeatures *)next)->timelineSemaphore;
            if(timeline!=VK_FALSE && timeline!=VK_TRUE)return VK_ERROR_FEATURE_NOT_PRESENT;
        }else if(next->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_IMAGELESS_FRAMEBUFFER_FEATURES){
            if(seen_imageless++)return VK_ERROR_FEATURE_NOT_PRESENT;
            imageless=((const VkPhysicalDeviceImagelessFramebufferFeatures *)next)->imagelessFramebuffer;
            if(imageless!=VK_FALSE && imageless!=VK_TRUE)return VK_ERROR_FEATURE_NOT_PRESENT;
        }else if(next->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PORTABILITY_SUBSET_FEATURES_KHR){
            if(seen_portability++ || !(D(p)->capabilities[0]&512))return VK_ERROR_FEATURE_NOT_PRESENT;
            uint32_t supported[16];VkResult r=CALL(133,KEY(p),PTR(supported));if(r!=VK_SUCCESS)return r;
            const VkPhysicalDevicePortabilitySubsetFeaturesKHR *v=(const void *)next;
            const VkBool32 *values=&v->constantAlphaColorBlendFactors;
            for(unsigned i=0;i<15;i++)if(values[i]>VK_TRUE || (values[i] && !supported[i]))return VK_ERROR_FEATURE_NOT_PRESENT;
        }else if(next->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SCALAR_BLOCK_LAYOUT_FEATURES){
            if(seen_scalar++)return VK_ERROR_FEATURE_NOT_PRESENT;
            scalar=((const VkPhysicalDeviceScalarBlockLayoutFeatures *)next)->scalarBlockLayout;
            if(scalar!=VK_FALSE && scalar!=VK_TRUE)return VK_ERROR_FEATURE_NOT_PRESENT;
        }else if(next->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_TRANSFORM_FEEDBACK_FEATURES_EXT){
            const VkPhysicalDeviceTransformFeedbackFeaturesEXT *v=(const void *)next;
            if(seen_feedback++ || v->geometryStreams || v->transformFeedback>VK_TRUE)return VK_ERROR_FEATURE_NOT_PRESENT;
            feedback=v->transformFeedback;
        }else if(next->sType==VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VERTEX_ATTRIBUTE_DIVISOR_FEATURES_EXT){
            const VkPhysicalDeviceVertexAttributeDivisorFeaturesEXT *v=(const void *)next;
            if(seen_divisor++ || v->vertexAttributeInstanceRateDivisor>VK_TRUE || v->vertexAttributeInstanceRateZeroDivisor>VK_TRUE)return VK_ERROR_FEATURE_NOT_PRESENT;
            divisor=v->vertexAttributeInstanceRateDivisor;zero_divisor=v->vertexAttributeInstanceRateZeroDivisor;
        }else if(next->sType!=VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO){
            if(compute_feature(next,&compute_seen,&compute_features,&legacy_features)<0)return VK_ERROR_FEATURE_NOT_PRESENT;
        }
        next=next->pNext;
    }
    if(next)return VK_ERROR_FEATURE_NOT_PRESENT;
    if((compute_seen&(1UL<<62)) && (seen_timeline || seen_imageless || seen_scalar))return VK_ERROR_FEATURE_NOT_PRESENT;
    int wsi=extensions(info->enabledExtensionCount,info->ppEnabledExtensionNames,1);if(info->flags || !info->queueCreateInfoCount || info->queueCreateInfoCount>64 || wsi<0)return VK_ERROR_FEATURE_NOT_PRESENT;
    const VkDeviceQueueCreateInfo *q=info->pQueueCreateInfos;CHECK(q,VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO);
    uint64_t queues[64][3];
    if(!(D(p)->capabilities[0]&(1UL<<15)) && (info->queueCreateInfoCount!=1 || q->queueCount!=1))return VK_ERROR_FEATURE_NOT_PRESENT;
    for(uint32_t i=0;i<info->queueCreateInfoCount;i++){
        const VkDeviceQueueCreateInfo *v=q+i;CHECK(v,VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO);
        if(v->flags || !v->queueCount || v->queueCount>64)return VK_ERROR_FEATURE_NOT_PRESENT;
        queues[i][0]=v->queueFamilyIndex;queues[i][1]=v->queueCount;queues[i][2]=PTR(v->pQueuePriorities);
    }
    uint64_t feature_bits=0;
    if(features){
        const VkBool32 *v=(const VkBool32 *)features;
        const size_t offsets[]={offsetof(VkPhysicalDeviceFeatures,samplerAnisotropy),offsetof(VkPhysicalDeviceFeatures,logicOp),offsetof(VkPhysicalDeviceFeatures,fillModeNonSolid),offsetof(VkPhysicalDeviceFeatures,shaderClipDistance),offsetof(VkPhysicalDeviceFeatures,independentBlend),offsetof(VkPhysicalDeviceFeatures,imageCubeArray),offsetof(VkPhysicalDeviceFeatures,sampleRateShading),offsetof(VkPhysicalDeviceFeatures,shaderImageGatherExtended),offsetof(VkPhysicalDeviceFeatures,shaderStorageImageExtendedFormats),offsetof(VkPhysicalDeviceFeatures,shaderStorageImageReadWithoutFormat),offsetof(VkPhysicalDeviceFeatures,shaderStorageImageWriteWithoutFormat),offsetof(VkPhysicalDeviceFeatures,vertexPipelineStoresAndAtomics),offsetof(VkPhysicalDeviceFeatures,fragmentStoresAndAtomics),offsetof(VkPhysicalDeviceFeatures,shaderUniformBufferArrayDynamicIndexing),offsetof(VkPhysicalDeviceFeatures,shaderSampledImageArrayDynamicIndexing),offsetof(VkPhysicalDeviceFeatures,shaderStorageBufferArrayDynamicIndexing),offsetof(VkPhysicalDeviceFeatures,shaderStorageImageArrayDynamicIndexing),offsetof(VkPhysicalDeviceFeatures,multiDrawIndirect),offsetof(VkPhysicalDeviceFeatures,drawIndirectFirstInstance),offsetof(VkPhysicalDeviceFeatures,textureCompressionETC2),offsetof(VkPhysicalDeviceFeatures,textureCompressionASTC_LDR),offsetof(VkPhysicalDeviceFeatures,textureCompressionBC),offsetof(VkPhysicalDeviceFeatures,shaderInt16),offsetof(VkPhysicalDeviceFeatures,shaderInt64),offsetof(VkPhysicalDeviceFeatures,alphaToOne),offsetof(VkPhysicalDeviceFeatures,robustBufferAccess),offsetof(VkPhysicalDeviceFeatures,fullDrawIndexUint32),offsetof(VkPhysicalDeviceFeatures,occlusionQueryPrecise),offsetof(VkPhysicalDeviceFeatures,depthClamp)};
        for(size_t j=0;j<sizeof(VkPhysicalDeviceFeatures)/sizeof(VkBool32);j++)if(v[j]){
            int found=0;if(v[j]!=VK_TRUE)return VK_ERROR_FEATURE_NOT_PRESENT;
            for(unsigned k=0;k<sizeof(offsets)/sizeof(offsets[0]);k++)if(j==offsets[k]/sizeof(VkBool32)){feature_bits|=1UL<<k;found=1;}
            if(!found)return VK_ERROR_FEATURE_NOT_PRESENT;
        }
    }
    Dispatch *d=dispatch_with_allocator(0,NULL,allocator,VK_SYSTEM_ALLOCATION_SCOPE_DEVICE);if(!d)return VK_ERROR_OUT_OF_HOST_MEMORY;d->device=d;d->family=q->queueFamilyIndex;
    uint64_t enabled=(has_extension(info->enabledExtensionCount,info->ppEnabledExtensionNames,VK_KHR_MAINTENANCE_1_EXTENSION_NAME)?1UL:0)
        |(has_extension(info->enabledExtensionCount,info->ppEnabledExtensionNames,VK_KHR_TIMELINE_SEMAPHORE_EXTENSION_NAME)?8UL:0)
        |(has_extension(info->enabledExtensionCount,info->ppEnabledExtensionNames,VK_KHR_DRIVER_PROPERTIES_EXTENSION_NAME)?4UL:0)|(timeline?2UL:0);
    const char *extra[]={VK_KHR_MAINTENANCE_2_EXTENSION_NAME,VK_KHR_MULTIVIEW_EXTENSION_NAME,VK_KHR_IMAGE_FORMAT_LIST_EXTENSION_NAME,VK_KHR_CREATE_RENDERPASS_2_EXTENSION_NAME,VK_KHR_IMAGELESS_FRAMEBUFFER_EXTENSION_NAME};
    for(unsigned i=0;i<5;i++)if(has_extension(info->enabledExtensionCount,info->ppEnabledExtensionNames,extra[i]))enabled|=16UL<<i;
    if(imageless)enabled|=512;
    if(has_extension(info->enabledExtensionCount,info->ppEnabledExtensionNames,VK_EXT_SCALAR_BLOCK_LAYOUT_EXTENSION_NAME))enabled|=1024;
    if(scalar)enabled|=2048;
    if(has_extension(info->enabledExtensionCount,info->ppEnabledExtensionNames,VK_KHR_PORTABILITY_SUBSET_EXTENSION_NAME))enabled|=4096;
    if(has_extension(info->enabledExtensionCount,info->ppEnabledExtensionNames,VK_EXT_TRANSFORM_FEEDBACK_EXTENSION_NAME))enabled|=8192;
    if(feedback)enabled|=16384;
    if(has_extension(info->enabledExtensionCount,info->ppEnabledExtensionNames,VK_EXT_VERTEX_ATTRIBUTE_DIVISOR_EXTENSION_NAME))enabled|=32768;
    if(divisor)enabled|=65536;if(zero_divisor)enabled|=131072;
    if((divisor || zero_divisor) && !(enabled&32768)){free_dispatch(d);return VK_ERROR_FEATURE_NOT_PRESENT;}
    if(feedback && !(enabled&8192)){free_dispatch(d);return VK_ERROR_FEATURE_NOT_PRESENT;}
    if(timeline && !(enabled&8) && D(p)->compute_caps[2]<VK_API_VERSION_1_2){free_dispatch(d);return VK_ERROR_FEATURE_NOT_PRESENT;}
    // Promoted operations remain available without repeating extension names.
    if(D(p)->compute_caps[2]>=VK_API_VERSION_1_1){
        if(D(p)->capabilities[0]&1)enabled|=1;
        if(D(p)->capabilities[0]&8)enabled|=16;
    }
    if(D(p)->compute_caps[2]>=VK_API_VERSION_1_2){
        if(D(p)->capabilities[0]&32)enabled|=64;
        if(D(p)->capabilities[0]&64)enabled|=128;
    }
    if(timeline)enabled|=8;if(imageless)enabled|=256;if(scalar)enabled|=1024;
    enabled|=legacy_features;
    if(legacy_features&2)enabled|=8;if(legacy_features&512)enabled|=256;if(legacy_features&2048)enabled|=1024;
    uint64_t compute_extensions;VkResult cr=compute_device(D(p),info,&compute_features,compute_seen,&compute_extensions);if(cr!=VK_SUCCESS){free_dispatch(d);return cr;}
    d->enabled=enabled;d->capabilities[0]=D(p)->capabilities[0];
    VkResult r=CALL(8,KEY(p),q->queueFamilyIndex,PTR(&d->key),wsi,feature_bits,enabled,compute_extensions,(uint64_t)compute_features,(uint64_t)(compute_features>>64),PTR(queues),info->queueCreateInfoCount);if(r!=VK_SUCCESS){free_dispatch(d);return r;}
    r=CALL(57,d->key,PTR(&d->map_alignment));if(r!=VK_SUCCESS){checked(CALL(9,d->key));free_dispatch(d);return r;}
    if(CALL(200,d->key,PTR(&d->bridge))!=VK_SUCCESS)d->bridge=0;
    // Publish immutable queue wrappers at device creation: void queue lookup
    // cannot fail allocation, and callbacks never run while holding a lock.
    for(uint32_t i=0;i<info->queueCreateInfoCount;i++)for(uint32_t j=0;j<q[i].queueCount;j++){
        uint64_t key=0;r=CALL(10,d->key,q[i].queueFamilyIndex,j,PTR(&key));
        Dispatch *v=r==VK_SUCCESS?dispatch_with_allocator(key,d,dispatch_allocator(d),VK_SYSTEM_ALLOCATION_SCOPE_DEVICE):NULL;
        if(!v){while(d->queue){Dispatch *v=d->queue;d->queue=v->next;free_dispatch(v);}checked(CALL(9,d->key));free_dispatch(d);return r==VK_SUCCESS?VK_ERROR_OUT_OF_HOST_MEMORY:r;}
        v->family=q[i].queueFamilyIndex;v->level=j;v->next=d->queue;d->queue=v;
    }
    *out=(VkDevice)d;return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL vkDestroyDevice(VkDevice device,const VkAllocationCallbacks *allocator) {
    (void)allocator;if(!device)return;Dispatch *d=D(device);checked(CALL(9,d->key));
    free_templates(d->templates);
    while(d->memories){Memory *m=d->memories;d->memories=m->next;if(m->mapped)munmap(m->base,m->length);free_memory_record(m);}
    while(d->commands){Dispatch *c=d->commands;d->commands=c->next;free_dispatch(c);}while(d->queue){Dispatch *v=d->queue;d->queue=v->next;free_dispatch(v);}free_dispatch(d);
}
VKAPI_ATTR void VKAPI_CALL vkGetDeviceQueue(VkDevice device,uint32_t family,uint32_t index,VkQueue *out) {
    *out=VK_NULL_HANDLE;for(Dispatch *v=D(device)->queue;v;v=v->next)if(v->family==family && v->level==index){*out=(VkQueue)v;return;}
}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateBuffer(VkDevice d,const VkBufferCreateInfo *info,const VkAllocationCallbacks *allocator,VkBuffer *out) {CHECK(info,VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO);OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);if(info->flags || info->sharingMode>VK_SHARING_MODE_CONCURRENT)return VK_ERROR_FEATURE_NOT_PRESENT;return CALL(11,KEY(d),info->size,info->usage,PTR(out),info->sharingMode,PTR(info->pQueueFamilyIndices),info->queueFamilyIndexCount);}
VKAPI_ATTR void VKAPI_CALL vkDestroyBuffer(VkDevice d,VkBuffer b,const VkAllocationCallbacks *allocator) {if(b)checked(CALL(12,KEY(d),(uint64_t)b));if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)b);}
VKAPI_ATTR void VKAPI_CALL vkGetBufferMemoryRequirements(VkDevice d,VkBuffer b,VkMemoryRequirements *out) {checked(CALL(13,KEY(d),(uint64_t)b,PTR(out)));}
VKAPI_ATTR VkResult VKAPI_CALL vkAllocateMemory(VkDevice device,const VkMemoryAllocateInfo *info,const VkAllocationCallbacks *allocator,VkDeviceMemory *out) {
    if(!info || info->sType!=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO)return VK_ERROR_FEATURE_NOT_PRESENT;OBJECT_ALLOCATOR(device,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
    const VkMemoryAllocateFlagsInfo *flags=NULL;const VkMemoryDedicatedAllocateInfo *dedicated=NULL;
    const VkImportMemoryFdInfoKHR *import=NULL;
    for(const VkBaseInStructure *n=info->pNext;n;n=n->pNext){
        if(n->sType==VK_STRUCTURE_TYPE_IMPORT_MEMORY_FD_INFO_KHR && !import){import=(const void *)n;if(import->handleType!=VK_EXTERNAL_MEMORY_HANDLE_TYPE_DMA_BUF_BIT_EXT || import->fd<0)return VK_ERROR_INVALID_EXTERNAL_HANDLE;}
        else if(n->sType==VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO && !flags){flags=(const void *)n;if(flags->flags&~VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT)return VK_ERROR_FEATURE_NOT_PRESENT;}
        else if(n->sType==VK_STRUCTURE_TYPE_MEMORY_DEDICATED_ALLOCATE_INFO && !dedicated){dedicated=(const void *)n;if(dedicated->image&&dedicated->buffer)return VK_ERROR_FEATURE_NOT_PRESENT;}
    }
    const VkAllocationCallbacks *callbacks=allocation.record?&allocation.record->callbacks:NULL;
    Memory *r=callbacks?callbacks->pfnAllocation(callbacks->pUserData,sizeof(*r),_Alignof(Memory),allocation.scope):malloc(sizeof(*r));if(!r)return VK_ERROR_OUT_OF_HOST_MEMORY;
    memset(r,0,sizeof(*r));if(callbacks){r->callbacks=*callbacks;r->custom_allocator=1;}
    VkResult v=CALL(14,KEY(device),info->allocationSize,info->memoryTypeIndex,PTR(&r->key),flags?flags->flags:0,dedicated?(dedicated->image?2:dedicated->buffer?1:0):0,dedicated?(dedicated->image?(uint64_t)dedicated->image:(uint64_t)dedicated->buffer):0,import?(uint64_t)import->fd+1:0,import?import->handleType:0);if(v!=VK_SUCCESS){free_memory_record(r);return v;}r->size=info->allocationSize;
    Dispatch *d=D(device);pthread_mutex_lock(&d->lock);r->next=d->memories;d->memories=r;pthread_mutex_unlock(&d->lock);*out=(VkDeviceMemory)r->key;return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL vkFreeMemory(VkDevice device,VkDeviceMemory mem,const VkAllocationCallbacks *allocator) {
    if(!mem)return;checked(CALL(15,KEY(device),(uint64_t)mem));Dispatch *d=D(device);Memory *released=NULL;pthread_mutex_lock(&d->lock);
    for(Memory **p=&d->memories;*p;p=&(*p)->next)if((*p)->key==(uint64_t)mem){released=*p;*p=released->next;break;}
    pthread_mutex_unlock(&d->lock);
    if(released){if(released->mapped)munmap(released->base,released->length);free_memory_record(released);}
    if(allocator || d->custom_allocator)allocation_release(d,(uint64_t)mem);
}
VKAPI_ATTR VkResult VKAPI_CALL vkBindBufferMemory(VkDevice d,VkBuffer b,VkDeviceMemory mem,VkDeviceSize offset) {return CALL(16,KEY(d),(uint64_t)b,(uint64_t)mem,offset);}
VKAPI_ATTR VkResult VKAPI_CALL vkMapMemory(VkDevice device,VkDeviceMemory mem,VkDeviceSize offset,VkDeviceSize size,VkMemoryMapFlags flags,void **out) {
    if(flags)return VK_ERROR_FEATURE_NOT_PRESENT;Dispatch *d=D(device);pthread_mutex_lock(&d->lock);Memory *r=memory(d,mem);
    if(!r || r->mapped || offset>=r->size){pthread_mutex_unlock(&d->lock);return VK_ERROR_MEMORY_MAP_FAILED;}uint64_t n=size==VK_WHOLE_SIZE?r->size-offset:size;pthread_mutex_unlock(&d->lock);
    if(!n)return VK_ERROR_MEMORY_MAP_FAILED;
    uint64_t alignment=d->map_alignment;if(!alignment || alignment>1048576)return VK_ERROR_MEMORY_MAP_FAILED;
    if((d->bridge&1) && alignment<4096)alignment=4096;
    // Align (pData-offset), as Vulkan requires, even for unaligned offsets.
    if(n>SIZE_MAX-(alignment-1))return VK_ERROR_MEMORY_MAP_FAILED;
    size_t allocation=(size_t)(n+alignment-1);void *base=mmap(NULL,allocation,PROT_READ|PROT_WRITE,((d->bridge&1)?MAP_SHARED:MAP_PRIVATE)|MAP_ANONYMOUS,-1,0);if(base==MAP_FAILED)return VK_ERROR_OUT_OF_HOST_MEMORY;
    size_t padding=(size_t)((offset%alignment+alignment-(uintptr_t)base%alignment)%alignment);void *p=(char *)base+padding;
    VkResult v=CALL(17,KEY(d),(uint64_t)mem,offset,n,PTR(p),(d->bridge&1)?0x534841524544UL:0);if(v!=VK_SUCCESS){munmap(base,allocation);return v;}
    pthread_mutex_lock(&d->lock);r->base=base;r->mapped=p;r->length=allocation;pthread_mutex_unlock(&d->lock);*out=p;return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL vkUnmapMemory(VkDevice device,VkDeviceMemory mem) {checked(CALL(18,KEY(device),(uint64_t)mem));Dispatch *d=D(device);pthread_mutex_lock(&d->lock);Memory *r=memory(d,mem);if(r && r->mapped){munmap(r->base,r->length);r->base=NULL;r->mapped=NULL;r->length=0;}pthread_mutex_unlock(&d->lock);}
VKAPI_ATTR VkResult VKAPI_CALL vkFlushMappedMemoryRanges(VkDevice d,uint32_t count,const VkMappedMemoryRange *ranges) {for(uint32_t i=0;i<count;i++){CHECK(&ranges[i],VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE);VkResult r=CALL(19,KEY(d),(uint64_t)ranges[i].memory,ranges[i].offset,ranges[i].size);if(r!=VK_SUCCESS)return r;}return VK_SUCCESS;}
VKAPI_ATTR VkResult VKAPI_CALL vkInvalidateMappedMemoryRanges(VkDevice d,uint32_t count,const VkMappedMemoryRange *ranges) {for(uint32_t i=0;i<count;i++){CHECK(&ranges[i],VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE);VkResult r=CALL(20,KEY(d),(uint64_t)ranges[i].memory,ranges[i].offset,ranges[i].size);if(r!=VK_SUCCESS)return r;}return VK_SUCCESS;}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateShaderModule(VkDevice d,const VkShaderModuleCreateInfo *info,const VkAllocationCallbacks *allocator,VkShaderModule *out) {CHECK(info,VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO);OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);if(info->flags)return VK_ERROR_FEATURE_NOT_PRESENT;return CALL(21,KEY(d),PTR(info->pCode),info->codeSize,PTR(out));}
VKAPI_ATTR void VKAPI_CALL vkDestroyShaderModule(VkDevice d,VkShaderModule shader,const VkAllocationCallbacks *allocator) {if(shader)checked(CALL(22,KEY(d),(uint64_t)shader));if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)shader);}
static int descriptor_layout_wire(const VkDescriptorSetLayoutCreateInfo *info,uint64_t **data) {
    if(info->flags&~VK_DESCRIPTOR_SET_LAYOUT_CREATE_UPDATE_AFTER_BIND_POOL_BIT)return 0;
    const VkDescriptorSetLayoutBindingFlagsCreateInfo *flags=(void *)find_next(info->pNext,VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO);
    if(flags && (!VALID(flags,VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_BINDING_FLAGS_CREATE_INFO) || (flags->bindingCount && flags->bindingCount!=info->bindingCount)))return 0;
    *data=info->bindingCount?malloc((size_t)info->bindingCount*6*sizeof(uint64_t)):NULL;if(info->bindingCount && !*data)return -1;
    for(uint32_t i=0;i<info->bindingCount;i++){
        const VkDescriptorSetLayoutBinding *b=&info->pBindings[i];uint64_t *v=*data+i*6;
        v[0]=b->binding;v[1]=b->descriptorType;v[2]=b->descriptorCount;v[3]=b->stageFlags;v[4]=flags && flags->bindingCount?flags->pBindingFlags[i]:0;v[5]=PTR(b->pImmutableSamplers);
    }return 1;
}
VKAPI_ATTR void VKAPI_CALL vkGetDescriptorSetLayoutSupport(VkDevice d,const VkDescriptorSetLayoutCreateInfo *info,VkDescriptorSetLayoutSupport *out) {
    if(!out || out->sType!=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_SUPPORT)checked(VK_ERROR_FEATURE_NOT_PRESENT);
    VkDescriptorSetVariableDescriptorCountLayoutSupport *variable=(void *)find_next(out->pNext,VK_STRUCTURE_TYPE_DESCRIPTOR_SET_VARIABLE_DESCRIPTOR_COUNT_LAYOUT_SUPPORT);
    if(variable && !VALID(variable,VK_STRUCTURE_TYPE_DESCRIPTOR_SET_VARIABLE_DESCRIPTOR_COUNT_LAYOUT_SUPPORT))checked(VK_ERROR_FEATURE_NOT_PRESENT);
    out->supported=VK_FALSE;if(variable)variable->maxVariableDescriptorCount=0;if(!info || info->sType!=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO)return;
    uint64_t *data=NULL;if(descriptor_layout_wire(info,&data)!=1)return;
    VkResult r=CALL(212,KEY(d),PTR(data),info->bindingCount,PTR(&out->supported),info->flags,6,variable?PTR(&variable->maxVariableDescriptorCount):0);free(data);checked(r);
}
VKAPI_ATTR void VKAPI_CALL vkGetDescriptorSetLayoutSupportKHR(VkDevice d,const VkDescriptorSetLayoutCreateInfo *info,VkDescriptorSetLayoutSupport *out) {vkGetDescriptorSetLayoutSupport(d,info,out);}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateDescriptorSetLayout(VkDevice d,const VkDescriptorSetLayoutCreateInfo *info,const VkAllocationCallbacks *allocator,VkDescriptorSetLayout *out) {
    if(!info || info->sType!=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO)return VK_ERROR_FEATURE_NOT_PRESENT;OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
    uint64_t *data=NULL;int v=descriptor_layout_wire(info,&data);if(v!=1)return v<0?VK_ERROR_OUT_OF_HOST_MEMORY:VK_ERROR_FEATURE_NOT_PRESENT;
    VkResult r=CALL(23,KEY(d),PTR(data),info->bindingCount,PTR(out),info->flags,6);free(data);return r;
}
VKAPI_ATTR void VKAPI_CALL vkDestroyDescriptorSetLayout(VkDevice d,VkDescriptorSetLayout layout,const VkAllocationCallbacks *allocator) {if(layout)checked(CALL(24,KEY(d),(uint64_t)layout));if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)layout);}
VKAPI_ATTR VkResult VKAPI_CALL vkCreatePipelineLayout(VkDevice d,const VkPipelineLayoutCreateInfo *info,const VkAllocationCallbacks *allocator,VkPipelineLayout *out) {
    CHECK(info,VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO);OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);if(info->flags || info->pushConstantRangeCount>8)return VK_ERROR_FEATURE_NOT_PRESENT;
    uint64_t ranges[24];for(uint32_t i=0;i<info->pushConstantRangeCount;i++){ranges[i*3]=info->pPushConstantRanges[i].stageFlags;ranges[i*3+1]=info->pPushConstantRanges[i].offset;ranges[i*3+2]=info->pPushConstantRanges[i].size;}
    return CALL(25,KEY(d),PTR(info->pSetLayouts),info->setLayoutCount,PTR(ranges),info->pushConstantRangeCount,PTR(out));
}
VKAPI_ATTR void VKAPI_CALL vkDestroyPipelineLayout(VkDevice d,VkPipelineLayout layout,const VkAllocationCallbacks *allocator) {if(layout)checked(CALL(26,KEY(d),(uint64_t)layout));if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)layout);}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateComputePipelines(VkDevice d,VkPipelineCache cache,uint32_t count,const VkComputePipelineCreateInfo *info,const VkAllocationCallbacks *allocator,VkPipeline *out) {
    if(count!=1){memset(out,0,count*sizeof(*out));VkResult result=VK_SUCCESS;for(uint32_t i=0;i<count;i++){VkResult r=vkCreateComputePipelines(d,cache,1,info+i,allocator,out+i);if(r!=VK_SUCCESS){result=r;if(info[i].flags&VK_PIPELINE_CREATE_EARLY_RETURN_ON_FAILURE_BIT)break;}}return result;}
    OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);CHECK(info,VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO);if(info->stage.sType!=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO)return VK_ERROR_FEATURE_NOT_PRESENT;
    const VkPipelineShaderStageRequiredSubgroupSizeCreateInfo *subgroup=find_next(info->stage.pNext,VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_REQUIRED_SUBGROUP_SIZE_CREATE_INFO);
    if(subgroup && (!VALID(subgroup,VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_REQUIRED_SUBGROUP_SIZE_CREATE_INFO) || !subgroup->requiredSubgroupSize))return VK_ERROR_FEATURE_NOT_PRESENT;
    if((info->flags&~(VK_PIPELINE_CREATE_DISPATCH_BASE_BIT|VK_PIPELINE_CREATE_DISABLE_OPTIMIZATION_BIT|VK_PIPELINE_CREATE_ALLOW_DERIVATIVES_BIT|VK_PIPELINE_CREATE_DERIVATIVE_BIT|VK_PIPELINE_CREATE_FAIL_ON_PIPELINE_COMPILE_REQUIRED_BIT|VK_PIPELINE_CREATE_EARLY_RETURN_ON_FAILURE_BIT)) || (info->stage.flags&~3U) || info->stage.stage!=VK_SHADER_STAGE_COMPUTE_BIT)return VK_ERROR_FEATURE_NOT_PRESENT;
    const VkSpecializationInfo *s=info->stage.pSpecializationInfo;uint64_t entries[192];
    if(s){if(s->mapEntryCount>64 || s->dataSize>65536 || (s->mapEntryCount && !s->pMapEntries) || (s->dataSize && !s->pData))return VK_ERROR_FEATURE_NOT_PRESENT;
        for(uint32_t i=0;i<s->mapEntryCount;i++){entries[i*3]=s->pMapEntries[i].constantID;entries[i*3+1]=s->pMapEntries[i].offset;entries[i*3+2]=s->pMapEntries[i].size;}}
    return CALL(27,KEY(d),(uint64_t)info->layout,(uint64_t)info->stage.module,PTR(info->stage.pName),PTR(out),PTR(entries),s?s->mapEntryCount:0,s?PTR(s->pData):0,s?s->dataSize:0,(uint64_t)cache,info->flags,info->stage.flags,subgroup?subgroup->requiredSubgroupSize:0);
}
VKAPI_ATTR void VKAPI_CALL vkDestroyPipeline(VkDevice d,VkPipeline pipeline,const VkAllocationCallbacks *allocator) {if(pipeline)checked(CALL(28,KEY(d),(uint64_t)pipeline));if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)pipeline);}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateDescriptorPool(VkDevice d,const VkDescriptorPoolCreateInfo *info,const VkAllocationCallbacks *allocator,VkDescriptorPool *out) {
    CHECK(info,VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO);OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);if(info->poolSizeCount>64)return VK_ERROR_FEATURE_NOT_PRESENT;
    uint64_t sizes[128];for(uint32_t i=0;i<info->poolSizeCount;i++){sizes[i*2]=info->pPoolSizes[i].type;sizes[i*2+1]=info->pPoolSizes[i].descriptorCount;}return CALL(29,KEY(d),PTR(sizes),info->poolSizeCount,info->maxSets,info->flags,PTR(out));
}
VKAPI_ATTR void VKAPI_CALL vkDestroyDescriptorPool(VkDevice d,VkDescriptorPool pool,const VkAllocationCallbacks *allocator) {if(pool)checked(CALL(30,KEY(d),(uint64_t)pool));if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)pool);}
VKAPI_ATTR VkResult VKAPI_CALL vkAllocateDescriptorSets(VkDevice d,const VkDescriptorSetAllocateInfo *info,VkDescriptorSet *out) {
    if(!info || info->sType!=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO)return VK_ERROR_FEATURE_NOT_PRESENT;
    const VkDescriptorSetVariableDescriptorCountAllocateInfo *v=(void *)find_next(info->pNext,VK_STRUCTURE_TYPE_DESCRIPTOR_SET_VARIABLE_DESCRIPTOR_COUNT_ALLOCATE_INFO);
    if(v && (!VALID(v,VK_STRUCTURE_TYPE_DESCRIPTOR_SET_VARIABLE_DESCRIPTOR_COUNT_ALLOCATE_INFO) || (v->descriptorSetCount && v->descriptorSetCount!=info->descriptorSetCount)))return VK_ERROR_FEATURE_NOT_PRESENT;
    return CALL(31,KEY(d),(uint64_t)info->descriptorPool,PTR(info->pSetLayouts),info->descriptorSetCount,PTR(out),v && v->descriptorSetCount?PTR(v->pDescriptorCounts):0);
}
VKAPI_ATTR VkResult VKAPI_CALL vkFreeDescriptorSets(VkDevice d,VkDescriptorPool pool,uint32_t count,const VkDescriptorSet *sets) {return CALL(32,KEY(d),(uint64_t)pool,PTR(sets),count);}
#include "descriptor-batch.inc"
VKAPI_ATTR void VKAPI_CALL vkUpdateDescriptorSets(VkDevice d,uint32_t count,const VkWriteDescriptorSet *writes,uint32_t copies,const VkCopyDescriptorSet *copy) {
    struct descriptor_batch batch;batch.device=D(d);batch.count=0;batch.used=0;
    for(uint32_t j=0;j<count;j++)descriptor_write(&batch,writes+j);
    for(uint32_t i=0;i<copies;i++){
        const VkCopyDescriptorSet *c=copy+i;if(!VALID(c,VK_STRUCTURE_TYPE_COPY_DESCRIPTOR_SET))checked(VK_ERROR_FEATURE_NOT_PRESENT);
        descriptor_batch_copy(&batch,c);
    }
    descriptor_batch_flush(&batch);
}

VKAPI_ATTR VkResult VKAPI_CALL vkCreateCommandPool(VkDevice d,const VkCommandPoolCreateInfo *info,const VkAllocationCallbacks *allocator,VkCommandPool *out) {CHECK(info,VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO);OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);return CALL(34,KEY(d),info->queueFamilyIndex,info->flags,PTR(out));}
static void unlink_commands(Dispatch *d,uint64_t pool,Dispatch *specific) {
    Dispatch *released=NULL;pthread_mutex_lock(&d->lock);
    for(Dispatch **p=&d->commands;*p;){Dispatch *c=*p;if((specific && c==specific) || (!specific && c->parent==pool)){*p=c->next;c->next=released;released=c;}else p=&c->next;}
    pthread_mutex_unlock(&d->lock);
    while(released){Dispatch *next=released->next;free_dispatch(released);released=next;}
}
VKAPI_ATTR void VKAPI_CALL vkDestroyCommandPool(VkDevice d,VkCommandPool pool,const VkAllocationCallbacks *allocator) {if(pool){checked(command_pool_flush(D(d),(uint64_t)pool));checked(CALL(35,KEY(d),(uint64_t)pool));unlink_commands(D(d),(uint64_t)pool,NULL);}if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)pool);}
VKAPI_ATTR VkResult VKAPI_CALL vkAllocateCommandBuffers(VkDevice device,const VkCommandBufferAllocateInfo *info,VkCommandBuffer *out) {
    CHECK(info,VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO);if(info->level>VK_COMMAND_BUFFER_LEVEL_SECONDARY)return VK_ERROR_FEATURE_NOT_PRESENT;
    Dispatch *d=D(device);VkAllocationCallbacks callbacks;int custom=pool_allocator(d,(uint64_t)info->commandPool,&callbacks);
    memset(out,0,(size_t)info->commandBufferCount*sizeof(*out));
    for(uint32_t i=0;i<info->commandBufferCount;i++){Dispatch *c=dispatch_with_allocator(0,d,custom?&callbacks:NULL,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);VkResult r=c?CALL(36,d->key,(uint64_t)info->commandPool,PTR(&c->key),info->level):VK_ERROR_OUT_OF_HOST_MEMORY;
        if(r!=VK_SUCCESS){if(c)free_dispatch(c);for(uint32_t j=0;j<i;j++){checked(CALL(37,d->key,(uint64_t)info->commandPool,KEY(out[j])));unlink_commands(d,0,D(out[j]));}return r;}
        c->parent=(uint64_t)info->commandPool;c->level=info->level;pthread_mutex_lock(&d->lock);c->next=d->commands;d->commands=c;pthread_mutex_unlock(&d->lock);out[i]=(VkCommandBuffer)c;
    }return VK_SUCCESS;
}
VKAPI_ATTR void VKAPI_CALL vkFreeCommandBuffers(VkDevice d,VkCommandPool pool,uint32_t count,const VkCommandBuffer *commands) {for(uint32_t i=0;i<count;i++){checked(command_batch_flush(D(commands[i]),"free"));checked(CALL(37,KEY(d),(uint64_t)pool,KEY(commands[i])));unlink_commands(D(d),0,D(commands[i]));}}
VKAPI_ATTR VkResult VKAPI_CALL vkBeginCommandBuffer(VkCommandBuffer c,const VkCommandBufferBeginInfo *info) {
    if(!info || info->sType!=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO)return VK_ERROR_FEATURE_NOT_PRESENT;
    const VkDeviceGroupCommandBufferBeginInfo *group=(void *)find_next(info->pNext,VK_STRUCTURE_TYPE_DEVICE_GROUP_COMMAND_BUFFER_BEGIN_INFO);
    if(group && (!VALID(group,VK_STRUCTURE_TYPE_DEVICE_GROUP_COMMAND_BUFFER_BEGIN_INFO) || group->deviceMask!=1))return VK_ERROR_FEATURE_NOT_PRESENT;
    const VkCommandBufferInheritanceInfo *v=D(c)->level==VK_COMMAND_BUFFER_LEVEL_SECONDARY?info->pInheritanceInfo:NULL;uint64_t inherited[6],rendering[6];const VkCommandBufferInheritanceRenderingInfo *dr=NULL;
    if(v){if(!VALID(v,VK_STRUCTURE_TYPE_COMMAND_BUFFER_INHERITANCE_INFO))return VK_ERROR_FEATURE_NOT_PRESENT;inherited[0]=(uint64_t)v->renderPass;inherited[1]=v->subpass;inherited[2]=(uint64_t)v->framebuffer;inherited[3]=v->occlusionQueryEnable;inherited[4]=v->queryFlags;inherited[5]=v->pipelineStatistics;}
    if(v && !v->renderPass && (info->flags&VK_COMMAND_BUFFER_USAGE_RENDER_PASS_CONTINUE_BIT)){
        dr=find_next(v->pNext,VK_STRUCTURE_TYPE_COMMAND_BUFFER_INHERITANCE_RENDERING_INFO);
        if(dr){rendering[0]=dr->viewMask;rendering[1]=dr->colorAttachmentCount;rendering[2]=PTR(dr->pColorAttachmentFormats);rendering[3]=dr->depthAttachmentFormat;rendering[4]=dr->stencilAttachmentFormat;rendering[5]=dr->rasterizationSamples;}
    }
    return COMMAND(38,c,D(c)->level==VK_COMMAND_BUFFER_LEVEL_PRIMARY?(info->flags&~VK_COMMAND_BUFFER_USAGE_RENDER_PASS_CONTINUE_BIT):info->flags,v?PTR(inherited):0,dr?PTR(rendering):0,dr?dr->flags:0);
}
VKAPI_ATTR void VKAPI_CALL vkCmdExecuteCommands(VkCommandBuffer c,uint32_t count,const VkCommandBuffer *commands) {
    uint64_t *keys=count?malloc((size_t)count*8):NULL;if(count && !keys)checked(VK_ERROR_OUT_OF_HOST_MEMORY);
    for(uint32_t i=0;i<count;i++)keys[i]=KEY(commands[i]);VkResult r=COMMAND(219,c,PTR(keys),count);free(keys);checked(r);
}
VKAPI_ATTR VkResult VKAPI_CALL vkEndCommandBuffer(VkCommandBuffer c) {return COMMAND(39,c);}
VKAPI_ATTR VkResult VKAPI_CALL vkResetCommandBuffer(VkCommandBuffer c,VkCommandBufferResetFlags flags) {return COMMAND(40,c,flags);}
VKAPI_ATTR VkResult VKAPI_CALL vkResetCommandPool(VkDevice d,VkCommandPool pool,VkCommandPoolResetFlags flags) {VkResult r=command_pool_flush(D(d),(uint64_t)pool);return r==VK_SUCCESS?CALL(53,KEY(d),(uint64_t)pool,flags):r;}
VKAPI_ATTR void VKAPI_CALL vkCmdBindPipeline(VkCommandBuffer c,VkPipelineBindPoint point,VkPipeline p) {if(point!=VK_PIPELINE_BIND_POINT_COMPUTE && point!=VK_PIPELINE_BIND_POINT_GRAPHICS)checked(VK_ERROR_FEATURE_NOT_PRESENT);checked(COMMAND(41,c,(uint64_t)p,point));}
VKAPI_ATTR void VKAPI_CALL vkCmdBindDescriptorSets(VkCommandBuffer c,VkPipelineBindPoint point,VkPipelineLayout layout,uint32_t first,uint32_t count,const VkDescriptorSet *sets,uint32_t offsets,const uint32_t *offset) {if((point!=VK_PIPELINE_BIND_POINT_COMPUTE && point!=VK_PIPELINE_BIND_POINT_GRAPHICS) || offsets>64)checked(VK_ERROR_FEATURE_NOT_PRESENT);checked(COMMAND(42,c,(uint64_t)layout,first,PTR(sets),count,point==VK_PIPELINE_BIND_POINT_GRAPHICS,PTR(offset),offsets));}
VKAPI_ATTR void VKAPI_CALL vkCmdDispatch(VkCommandBuffer c,uint32_t x,uint32_t y,uint32_t z) {checked(COMMAND(43,c,x,y,z));}
VKAPI_ATTR void VKAPI_CALL vkCmdPipelineBarrier(VkCommandBuffer c,VkPipelineStageFlags src,VkPipelineStageFlags dst,VkDependencyFlags flags,uint32_t count,const VkMemoryBarrier *barriers,uint32_t buffers,const VkBufferMemoryBarrier *buffer,uint32_t images,const VkImageMemoryBarrier *image) {
    if(flags&~(VK_DEPENDENCY_BY_REGION_BIT|VK_DEPENDENCY_VIEW_LOCAL_BIT|VK_DEPENDENCY_DEVICE_GROUP_BIT) || images>64)checked(VK_ERROR_FEATURE_NOT_PRESENT);VkAccessFlags sa=0,da=0;uint64_t data[64][12];uint64_t *bw=buffers?malloc((size_t)buffers*7*8):NULL;if(buffers&&!bw)checked(VK_ERROR_OUT_OF_HOST_MEMORY);
    for(uint32_t i=0;i<images;i++){const VkImageMemoryBarrier *b=&image[i];if(!VALID(b,VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER) || (b->subresourceRange.aspectMask!=VK_IMAGE_ASPECT_COLOR_BIT && (!b->subresourceRange.aspectMask || (b->subresourceRange.aspectMask&~(VK_IMAGE_ASPECT_DEPTH_BIT|VK_IMAGE_ASPECT_STENCIL_BIT)))))checked(VK_ERROR_FEATURE_NOT_PRESENT);data[i][0]=(uint64_t)b->image;data[i][1]=b->srcAccessMask;data[i][2]=b->dstAccessMask;data[i][3]=b->oldLayout;data[i][4]=b->newLayout;data[i][5]=b->subresourceRange.aspectMask;data[i][6]=b->subresourceRange.baseMipLevel;data[i][7]=b->subresourceRange.levelCount;data[i][8]=b->subresourceRange.baseArrayLayer;data[i][9]=b->subresourceRange.layerCount;data[i][10]=b->srcQueueFamilyIndex;data[i][11]=b->dstQueueFamilyIndex;}
    for(uint32_t i=0;i<count;i++){if(!VALID(&barriers[i],VK_STRUCTURE_TYPE_MEMORY_BARRIER))checked(VK_ERROR_FEATURE_NOT_PRESENT);sa|=barriers[i].srcAccessMask;da|=barriers[i].dstAccessMask;}
    for(uint32_t i=0;i<buffers;i++){
        const VkBufferMemoryBarrier *v=buffer+i;if(!VALID(v,VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER))checked(VK_ERROR_FEATURE_NOT_PRESENT);uint64_t *x=bw+i*7;x[0]=(uint64_t)v->buffer;x[1]=v->srcAccessMask;x[2]=v->dstAccessMask;x[3]=v->srcQueueFamilyIndex;x[4]=v->dstQueueFamilyIndex;x[5]=v->offset;x[6]=v->size;
    }
    VkResult result=COMMAND(44,c,src,dst,sa,da,PTR(data),images,12,flags,PTR(bw),buffers);free(bw);checked(result);
}
VKAPI_ATTR void VKAPI_CALL vkCmdCopyBuffer(VkCommandBuffer c,VkBuffer src,VkBuffer dst,uint32_t count,const VkBufferCopy *regions) {if(count>64)checked(VK_ERROR_FEATURE_NOT_PRESENT);uint64_t data[192];for(uint32_t i=0;i<count;i++){data[i*3]=regions[i].srcOffset;data[i*3+1]=regions[i].dstOffset;data[i*3+2]=regions[i].size;}checked(COMMAND(45,c,(uint64_t)src,(uint64_t)dst,PTR(data),count));}
VKAPI_ATTR void VKAPI_CALL vkCmdFillBuffer(VkCommandBuffer c,VkBuffer buffer,VkDeviceSize offset,VkDeviceSize size,uint32_t value) {checked(COMMAND(46,c,(uint64_t)buffer,offset,size,value));}
VKAPI_ATTR void VKAPI_CALL vkCmdPushConstants(VkCommandBuffer c,VkPipelineLayout layout,VkShaderStageFlags stages,uint32_t offset,uint32_t size,const void *values) {if(stages!=VK_SHADER_STAGE_ALL && (!stages || (stages & ~0x3fU)))checked(VK_ERROR_FEATURE_NOT_PRESENT);checked(COMMAND(47,c,(uint64_t)layout,offset,size,PTR(values),stages));}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateFence(VkDevice d,const VkFenceCreateInfo *info,const VkAllocationCallbacks *allocator,VkFence *out) {CHECK(info,VK_STRUCTURE_TYPE_FENCE_CREATE_INFO);OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);return CALL(48,KEY(d),info->flags,PTR(out));}
VKAPI_ATTR void VKAPI_CALL vkDestroyFence(VkDevice d,VkFence f,const VkAllocationCallbacks *allocator) {if(f)checked(CALL(49,KEY(d),(uint64_t)f));if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)f);}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateSemaphore(VkDevice d,const VkSemaphoreCreateInfo *info,const VkAllocationCallbacks *allocator,VkSemaphore *out) {
    if(!info || info->sType!=VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO || info->flags)return VK_ERROR_FEATURE_NOT_PRESENT;OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
    const VkSemaphoreTypeCreateInfo *type=(void *)find_next(info->pNext,VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO);
    if(type && (!VALID(type,VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO) || type->semaphoreType>VK_SEMAPHORE_TYPE_TIMELINE ||
       (type->semaphoreType==VK_SEMAPHORE_TYPE_TIMELINE && !(D(d)->enabled&2)) || (type->semaphoreType==VK_SEMAPHORE_TYPE_BINARY && type->initialValue)))return VK_ERROR_FEATURE_NOT_PRESENT;
    return CALL(54,KEY(d),PTR(out),type?type->semaphoreType:0,type?type->initialValue:0);
}
VKAPI_ATTR void VKAPI_CALL vkDestroySemaphore(VkDevice d,VkSemaphore s,const VkAllocationCallbacks *allocator) {if(s)checked(CALL(55,KEY(d),(uint64_t)s));if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)s);}
VKAPI_ATTR VkResult VKAPI_CALL vkResetFences(VkDevice d,uint32_t count,const VkFence *fences) {
    if(!count)return VK_SUCCESS;
    if(count>1 && (D(d)->bridge&8) && vulkan_batch_reset_enabled()) {
        // Keep transport staging bounded without imposing a new API count cap.
        for(uint32_t at=0;at<count;){uint32_t n=count-at;if(n>65536)n=65536;VkResult r=CALL(50,KEY(d),PTR(fences+at),n);if(r!=VK_SUCCESS)return r;at+=n;}
        return VK_SUCCESS;
    }
    for(uint32_t i=0;i<count;i++){VkResult r=CALL(50,KEY(d),(uint64_t)fences[i]);if(r!=VK_SUCCESS)return r;}return VK_SUCCESS;
}
VKAPI_ATTR VkResult VKAPI_CALL vkGetFenceStatus(VkDevice d,VkFence f) {return CALL(51,KEY(d),(uint64_t)f);}
static uint64_t now_ns(void) {struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000UL+(uint64_t)t.tv_nsec;}
VKAPI_ATTR VkResult VKAPI_CALL vkWaitForFences(VkDevice d,uint32_t count,const VkFence *fences,VkBool32 all,uint64_t timeout) {
    if(D(d)->bridge&2)return CALL(201,KEY(d),PTR(fences),count,all,timeout);
    if(!count)return VK_ERROR_FEATURE_NOT_PRESENT;uint64_t began=now_ns(),delay=vulkan_wait_initial();
    for(;;){unsigned ready=0;for(uint32_t i=0;i<count;i++){VkResult r=vkGetFenceStatus(d,fences[i]);if(r==VK_SUCCESS)ready++;else if(r!=VK_NOT_READY)return r;}
        if(ready==(all?count:1) || (!all && ready))return VK_SUCCESS;
        uint64_t elapsed=now_ns()-began;if(timeout!=UINT64_MAX && elapsed>=timeout)return VK_TIMEOUT;
        vulkan_wait_backoff(&delay,timeout==UINT64_MAX?UINT64_MAX:timeout-elapsed);
    }
}
// Queue submission packing shares Sync2's call-owned stack/spill arena below.
VKAPI_ATTR VkResult VKAPI_CALL vkQueueWaitIdle(VkQueue q) {VkFence fence;VkFenceCreateInfo f={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};VkDevice d=(VkDevice)DEVICE(q);VkResult r=vkCreateFence(d,&f,NULL,&fence);if(r!=VK_SUCCESS)return r;r=vkQueueSubmit(q,0,NULL,fence);if(r==VK_SUCCESS)r=vkWaitForFences(d,1,&fence,VK_TRUE,UINT64_MAX);vkDestroyFence(d,fence,NULL);return r;}
VKAPI_ATTR VkResult VKAPI_CALL vkDeviceWaitIdle(VkDevice d) {for(Dispatch *q=D(d)->queue;q;q=q->next){VkResult r=vkQueueWaitIdle((VkQueue)q);if(r!=VK_SUCCESS)return r;}return VK_SUCCESS;}


VKAPI_ATTR VkResult VKAPI_CALL vkCreatePipelineCache(VkDevice d,const VkPipelineCacheCreateInfo *info,const VkAllocationCallbacks *allocator,VkPipelineCache *out) {
    CHECK(info,VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO);OBJECT_ALLOCATOR(d,allocator,VK_SYSTEM_ALLOCATION_SCOPE_CACHE);
    if((info->flags&~VK_PIPELINE_CACHE_CREATE_EXTERNALLY_SYNCHRONIZED_BIT) || info->initialDataSize>64UL*1024*1024)return VK_ERROR_FEATURE_NOT_PRESENT;
    return CALL(112,KEY(d),PTR(out),PTR(info->pInitialData),info->initialDataSize,info->flags);
}
VKAPI_ATTR void VKAPI_CALL vkDestroyPipelineCache(VkDevice d,VkPipelineCache cache,const VkAllocationCallbacks *allocator) {
    if(cache)checked(CALL(113,KEY(d),(uint64_t)cache));
if(allocator || D(d)->custom_allocator)allocation_release(D(d),(uint64_t)cache);}

VKAPI_ATTR VkResult VKAPI_CALL vkResetDescriptorPool(VkDevice d,VkDescriptorPool pool,VkDescriptorPoolResetFlags flags) {return CALL(129,KEY(d),(uint64_t)pool,flags);}
VKAPI_ATTR VkResult VKAPI_CALL vkGetPipelineCacheData(VkDevice d,VkPipelineCache cache,size_t *size,void *data) {return CALL(130,KEY(d),(uint64_t)cache,PTR(size),PTR(data));}
VKAPI_ATTR VkResult VKAPI_CALL vkMergePipelineCaches(VkDevice d,VkPipelineCache dest,uint32_t count,const VkPipelineCache *sources) {if(count>64)return VK_ERROR_FEATURE_NOT_PRESENT;return CALL(131,KEY(d),(uint64_t)dest,count,PTR(sources));}

#include "dynamic.inc"
#include "extended.inc"
#include "graphics.inc"
#include "rendergraph.inc"
#include "external.inc"
#include "queries.inc"
#include "host-copy.inc"
#include "copy2.inc"
#include "zink.inc"
#include "sync.inc"
#include "sync2.inc"
#include "core12.inc"
#include "templates.inc"
#include "wayland.inc"
#include "wsi.inc"

static PFN_vkVoidFunction find(const char *name) {
    if(!name)return NULL;
#include "entrypoints.inc"
    return NULL;
}
static int global_name(const char *name) {return name && (!strcmp(name,"vkCreateInstance") || !strcmp(name,"vkGetInstanceProcAddr") || !strcmp(name,"vkEnumerateInstanceVersion") || !strcmp(name,"vkEnumerateInstanceExtensionProperties") || !strcmp(name,"vkEnumerateInstanceLayerProperties"));}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vkGetInstanceProcAddr(VkInstance instance,const char *name) {if(!instance && !global_name(name))return NULL;return find(name);}
VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vkGetDeviceProcAddr(VkDevice device,const char *name) {if(!device || !name || global_name(name) || !strcmp(name,"vkDestroyInstance") || !strcmp(name,"vkCreateDevice") || !strncmp(name,"vkEnumeratePhysicalDevice",25) || !strncmp(name,"vkGetPhysicalDevice",19) || !strcmp(name,"vkEnumerateDeviceExtensionProperties") || !strcmp(name,"vkEnumerateDeviceLayerProperties"))return NULL;return find(name);}
__attribute__((visibility("default"))) VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vk_icdGetInstanceProcAddr(VkInstance instance,const char *name) {(void)instance;return find(name);}
__attribute__((visibility("default"))) VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vk_icdGetPhysicalDeviceProcAddr(VkInstance instance,const char *name) {(void)instance;return find(name);}
__attribute__((visibility("default"))) VKAPI_ATTR VkResult VKAPI_CALL vk_icdNegotiateLoaderICDInterfaceVersion(uint32_t *version) {if(*version>5)*version=5;return VK_SUCCESS;}
