// SPDX-License-Identifier: GPL-3.0-or-later
// Negotiate short envelopes through the actual physical-device discovery path.
#define _GNU_SOURCE
#include <assert.h>
#ifdef __APPLE__
#define MFD_CLOEXEC 1
static int memfd_create(const char *name,unsigned flags){(void)name;(void)flags;assert(!"unused Wayland path");return -1;}
#endif
#define getauxval compact_getauxval
#include "../../accelerator/vulkan/icd.c"
static int modern,disabled,negotiated;
static unsigned aux_queries;
unsigned long getauxval(unsigned long key){aux_queries++;return key==0x54520008UL?0x10006UL:0;}
struct result trames_vulkan_call(uint64_t op,const uint64_t *input,size_t size){
    size_t expected=128;
    if(negotiated && modern && !disabled){switch(op){case 206:expected=24;break;case 50:expected=16;break;case 93:expected=16;break;case 33:expected=64;break;case 999:expected=0;break;default:assert(!"unexpected compact call");}}
    assert(size==expected);uint64_t a[16]={0};memcpy(a,input,size);
    if(op==3){*(uint32_t *)(uintptr_t)a[1]=1;*(uint64_t *)(uintptr_t)a[2]=9;}
    else if(op==115){uint64_t *out=(void *)(uintptr_t)a[1];out[0]=modern?(1UL<<19):0;out[1]=0;negotiated=1;}
    else if(op==206){uint64_t *out=(void *)(uintptr_t)a[1];memset(out,0,a[2]*8);}
    else if(op==50){assert(a[0]==7 && a[1]==11 && a[2]==0);}
    else if(op==33){assert(a[0]==7 && a[1]==15 && a[4]==1 && a[5]==VK_DESCRIPTOR_TYPE_SAMPLER && a[7]==0 && a[8]==0);const uint64_t *data=(void *)(uintptr_t)a[6];assert(data[0]==13 && data[1]==0 && data[2]==0);}
    else if(op==93){assert(a[0]==7 && a[1]==13 && a[2]==0);}
    else {assert(op==999);for(unsigned i=0;i<16;i++)assert(!a[i]);return(struct result){(uint64_t)(int64_t)VK_ERROR_UNKNOWN,0};}
    return(struct result){0,0};
}
int main(int argc,char **argv){
    modern=argc<2 || strcmp(argv[1],"legacy");disabled=argc>1 && !strcmp(argv[1],"disabled");
    if(disabled)setenv("TRAMES_VULKAN_COMPACT_WIRE","0",1);setenv("TRAMES_VULKAN_TRACE","1",1);
    Dispatch instance={.key=1};uint32_t count=1;VkPhysicalDevice physical;
    assert(vkEnumeratePhysicalDevices((void *)&instance,&count,&physical)==VK_SUCCESS && count==1);
    Dispatch device={.key=7};VkFence fence=(VkFence)11;
    assert(vkResetFences((void *)&device,1,&fence)==VK_SUCCESS);
    VkDescriptorImageInfo image={.sampler=(VkSampler)13};
    VkWriteDescriptorSet write={.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=(VkDescriptorSet)15,.descriptorCount=1,.descriptorType=VK_DESCRIPTOR_TYPE_SAMPLER,.pImageInfo=&image};
    vkUpdateDescriptorSets((void *)&device,1,&write,0,NULL);
    vkDestroySampler((void *)&device,(VkSampler)13,NULL);
    assert(CALL(999)==VK_ERROR_UNKNOWN);assert(aux_queries==1);
    free_dispatch(instance.physical);
    puts("compact envelopes: bootstrap, actual capability negotiation, legacy host, environment rollback, implicit zero tail and zero-argument error tracing passed");
}
