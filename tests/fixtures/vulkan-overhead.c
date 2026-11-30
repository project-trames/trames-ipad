// SPDX-License-Identifier: GPL-3.0-or-later
// Native frontend regression: same ICD source, deterministic original transport
// and clock adapters. Each option variant runs in its own process.
#define getauxval test_getauxval
#define getenv test_getenv
#define nanosleep test_nanosleep
#define clock_gettime test_clock_gettime
#include "../../accelerator/vulkan/icd.c"
#include <assert.h>
static unsigned aux_queries, env_queries, resets, polls, sleeps;
static int disabled, incompatible;
static uint64_t current_ns, ready_ns, delays[32];
unsigned long test_getauxval(unsigned long key) {assert(key==0x54520008UL);aux_queries++;return incompatible?0:0x10006UL;}
char *test_getenv(const char *name) {env_queries++;if(!strcmp(name,"TRAMES_VULKAN_TRACE"))return NULL;return disabled?"0":NULL;}
int test_clock_gettime(clockid_t clock,struct timespec *out) {assert(clock==CLOCK_MONOTONIC);out->tv_sec=current_ns/1000000000;out->tv_nsec=current_ns%1000000000;return 0;}
int test_nanosleep(const struct timespec *requested,struct timespec *remaining) {(void)remaining;assert(requested->tv_sec==0);assert(sleeps<32);delays[sleeps++]=requested->tv_nsec;current_ns+=requested->tv_nsec;return 0;}
struct result trames_vulkan_call(uint64_t op,const uint64_t *args,size_t bytes) {
    assert(bytes==128 && args[0]==7);
    if(op==50){resets++;if(args[2]){assert(args[2]<=65536);if(args[2]==8){const VkFence *f=(void *)(uintptr_t)args[1];assert((uint64_t)f[7]==108);}}return (struct result){0,0};}
    if(op==51 || op==119){polls++;return (struct result){current_ns>=ready_ns?VK_SUCCESS:(op==51?VK_NOT_READY:VK_TIMEOUT),0};}
    return (struct result){(uint64_t)(int64_t)VK_ERROR_FEATURE_NOT_PRESENT,0};
}
int main(int argc,char **argv) {
    disabled=argc>1 && !strcmp(argv[1],"disabled");incompatible=argc>1 && !strcmp(argv[1],"incompatible");
    Dispatch device={.key=7,.bridge=8};VkDevice d=(VkDevice)&device;
    VkFence fences[8];for(unsigned i=0;i<8;i++)fences[i]=(VkFence)(uintptr_t)(101+i);
    if(incompatible){for(unsigned i=0;i<64;i++)assert(vkResetFences(d,8,fences)==VK_ERROR_INCOMPATIBLE_DRIVER);assert(aux_queries==1 && resets==0);return 0;}
    for(unsigned i=0;i<64;i++)assert(vkResetFences(d,8,fences)==VK_SUCCESS);
    assert(resets==(disabled?512:64));assert(aux_queries==1);
    resets=0;VkFence *many=calloc(65537,sizeof(*many));assert(many);
    assert(vkResetFences(d,65537,many)==VK_SUCCESS);assert(resets==(disabled?65537:2));free(many);
    resets=0;assert(vkResetFences(d,1,fences)==VK_SUCCESS);assert(resets==1);
    device.bridge=0;resets=0;assert(vkResetFences(d,8,fences)==VK_SUCCESS);assert(resets==8);
    assert(vkResetFences(d,0,NULL)==VK_SUCCESS);
    ready_ns=50000;
    assert(vkWaitForFences(d,1,fences,VK_TRUE,2000000)==VK_SUCCESS);
    assert(current_ns==(disabled?1000000:60000));assert(sleeps==(disabled?1:2));
    if(!disabled)assert(delays[0]==20000 && delays[1]==40000);
    sleeps=current_ns=0;ready_ns=100000;
    assert(vkWaitForFences(d,1,fences,VK_TRUE,30000)==VK_TIMEOUT);
    assert(current_ns==30000 && delays[sleeps-1]==(disabled?30000:10000));
    sleeps=current_ns=0;ready_ns=50000;
    VkSemaphore sem=(VkSemaphore)(uintptr_t)2;uint64_t value=1;
    VkSemaphoreWaitInfo info={.sType=VK_STRUCTURE_TYPE_SEMAPHORE_WAIT_INFO,.semaphoreCount=1,.pSemaphores=&sem,.pValues=&value};
    assert(vkWaitSemaphores(d,&info,2000000)==VK_SUCCESS);
    assert(current_ns==(disabled?1000000:60000));
    unsigned env_before=env_queries;
    for(unsigned i=0;i<64;i++){assert(!vulkan_trace_enabled());assert(vulkan_wait_initial()==(disabled?1000000:20000));}
    // One initial diagnostic query, then cached for every subsequent call.
    assert(env_queries==env_before+1);
    sleeps=current_ns=0;uint64_t delay=vulkan_wait_initial();
    for(unsigned i=0;i<12;i++)vulkan_wait_backoff(&delay,UINT64_MAX);
    assert(delay==1000000 && delays[11]==1000000);
    printf("frontend options=%s gate_queries=%u reset_calls=%u polls=%u max_delay=%llu OK\n",disabled?"disabled":"default",aux_queries,resets,polls,(unsigned long long)delay);
    return 0;
}
