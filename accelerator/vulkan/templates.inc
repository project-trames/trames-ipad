// SPDX-License-Identifier: GPL-3.0-or-later
// Templates unpack ordinary guest descriptor data into the existing validated
// native writes. No guest pointer, allocation callback or template handle is
// sent to the host. Vulkan's original descriptor-set synchronization applies.
struct descriptor_template {
    DescriptorTemplate *next;
    uint32_t count;
    VkAllocationCallbacks callbacks;int custom_allocator;
    VkDescriptorUpdateTemplateEntry entries[];
};
static void free_template(DescriptorTemplate *t){if(t->custom_allocator){VkAllocationCallbacks a=t->callbacks;a.pfnFree(a.pUserData,t);}else free(t);}
static void free_templates(DescriptorTemplate *head) {
    while(head){DescriptorTemplate *next=head->next;free_template(head);head=next;}
}
static size_t descriptor_record_size(VkDescriptorType type) {
    switch(type){
    case VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER:case VK_DESCRIPTOR_TYPE_STORAGE_BUFFER:case VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC:case VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC:return sizeof(VkDescriptorBufferInfo);
    case VK_DESCRIPTOR_TYPE_SAMPLER:case VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER:case VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE:case VK_DESCRIPTOR_TYPE_STORAGE_IMAGE:case VK_DESCRIPTOR_TYPE_INPUT_ATTACHMENT:return sizeof(VkDescriptorImageInfo);
    case VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER:case VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER:return sizeof(VkBufferView);
    default:return 0;
    }
}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateDescriptorUpdateTemplate(VkDevice device,const VkDescriptorUpdateTemplateCreateInfo *info,const VkAllocationCallbacks *allocator,VkDescriptorUpdateTemplate *out) {
    CHECK(info,VK_STRUCTURE_TYPE_DESCRIPTOR_UPDATE_TEMPLATE_CREATE_INFO);OBJECT_ALLOCATOR(device,allocator,VK_SYSTEM_ALLOCATION_SCOPE_OBJECT);
    if(info->flags || info->templateType!=VK_DESCRIPTOR_UPDATE_TEMPLATE_TYPE_DESCRIPTOR_SET)return VK_ERROR_FEATURE_NOT_PRESENT;
    for(uint32_t i=0;i<info->descriptorUpdateEntryCount;i++){
        const VkDescriptorUpdateTemplateEntry *e=info->pDescriptorUpdateEntries+i;
        size_t size=descriptor_record_size(e->descriptorType);
        if(!size || !e->descriptorCount || e->offset>SIZE_MAX-size ||
           (e->descriptorCount>1 && e->stride>(SIZE_MAX-size-e->offset)/(e->descriptorCount-1)))return VK_ERROR_FEATURE_NOT_PRESENT;
    }
    const VkAllocationCallbacks *callbacks=allocation.record?&allocation.record->callbacks:NULL;
    size_t size=sizeof(DescriptorTemplate)+(size_t)info->descriptorUpdateEntryCount*sizeof(VkDescriptorUpdateTemplateEntry);
    DescriptorTemplate *t=callbacks?callbacks->pfnAllocation(callbacks->pUserData,size,_Alignof(DescriptorTemplate),allocation.scope):malloc(size);
    if(!t)return VK_ERROR_OUT_OF_HOST_MEMORY;
    t->custom_allocator=callbacks!=NULL;if(callbacks)t->callbacks=*callbacks;
    t->count=info->descriptorUpdateEntryCount;
    if(t->count)memcpy(t->entries,info->pDescriptorUpdateEntries,t->count*sizeof(*t->entries));
    Dispatch *d=D(device);pthread_mutex_lock(&d->lock);t->next=d->templates;d->templates=t;pthread_mutex_unlock(&d->lock);
    *out=(VkDescriptorUpdateTemplate)(uintptr_t)t;return VK_SUCCESS;
}
VKAPI_ATTR VkResult VKAPI_CALL vkCreateDescriptorUpdateTemplateKHR(VkDevice d,const VkDescriptorUpdateTemplateCreateInfo *info,const VkAllocationCallbacks *allocator,VkDescriptorUpdateTemplate *out) {return vkCreateDescriptorUpdateTemplate(d,info,allocator,out);}
VKAPI_ATTR void VKAPI_CALL vkDestroyDescriptorUpdateTemplate(VkDevice device,VkDescriptorUpdateTemplate handle,const VkAllocationCallbacks *allocator) {
    if(!handle)return;Dispatch *d=D(device);DescriptorTemplate *released=NULL;pthread_mutex_lock(&d->lock);
    for(DescriptorTemplate **p=&d->templates;*p;p=&(*p)->next)if((uintptr_t)*p==(uintptr_t)handle){released=*p;*p=released->next;break;}
    pthread_mutex_unlock(&d->lock);if(released)free_template(released);
    if(allocator || d->custom_allocator)allocation_release(d,(uint64_t)handle);
}
VKAPI_ATTR void VKAPI_CALL vkDestroyDescriptorUpdateTemplateKHR(VkDevice d,VkDescriptorUpdateTemplate t,const VkAllocationCallbacks *allocator) {vkDestroyDescriptorUpdateTemplate(d,t,allocator);}
VKAPI_ATTR void VKAPI_CALL vkUpdateDescriptorSetWithTemplate(VkDevice device,VkDescriptorSet set,VkDescriptorUpdateTemplate handle,const void *data) {
    DescriptorTemplate *t=(DescriptorTemplate *)(uintptr_t)handle;
    // Template data is immutable. Destroying a template while updating with it
    // requires external synchronization in Vulkan; no new algorithm lock.
    struct descriptor_batch batch;batch.device=D(device);batch.count=0;batch.used=0;
    for(uint32_t i=0;i<t->count;i++){
        const VkDescriptorUpdateTemplateEntry *e=t->entries+i;
        for(uint32_t at=0;at<e->descriptorCount;){
            uint32_t count=e->descriptorCount-at;if(count>64)count=64;
            if(batch.used+count*3>DESCRIPTOR_BATCH_WORDS)descriptor_batch_flush(&batch);
            uint64_t *payload=batch.payload+batch.used;
            const unsigned char *source=(const unsigned char *)data+e->offset+(size_t)at*e->stride;
            for(uint32_t j=0;j<count;j++){
                const void *record=source+(size_t)j*e->stride;
                if(e->descriptorType>=VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER && e->descriptorType<=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC){
                    VkDescriptorBufferInfo value;memcpy(&value,record,sizeof(value));
                    payload[j*3]=(uint64_t)value.buffer;payload[j*3+1]=value.offset;payload[j*3+2]=value.range;
                }else if(e->descriptorType==VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER || e->descriptorType==VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER){
                    VkBufferView value;memcpy(&value,record,sizeof(value));payload[j*3]=(uint64_t)value;payload[j*3+1]=0;payload[j*3+2]=0;
                }else{
                    VkDescriptorImageInfo value;memcpy(&value,record,sizeof(value));
                    payload[j*3]=e->descriptorType>=VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE?0:(uint64_t)value.sampler;
                    payload[j*3+1]=e->descriptorType==VK_DESCRIPTOR_TYPE_SAMPLER?0:(uint64_t)value.imageView;
                    payload[j*3+2]=e->descriptorType==VK_DESCRIPTOR_TYPE_SAMPLER?0:value.imageLayout;
                }
            }
            uint64_t row[9]={33,batch.device->key,(uint64_t)set,e->dstBinding,e->dstArrayElement+at,count,e->descriptorType,PTR(payload),0};
            memcpy(batch.records[batch.count],row,sizeof(row));batch.used+=count*3;
            if(++batch.count==descriptor_batch_limit(&batch))descriptor_batch_flush(&batch);
            at+=count;
        }
    }
    descriptor_batch_flush(&batch);
}
VKAPI_ATTR void VKAPI_CALL vkUpdateDescriptorSetWithTemplateKHR(VkDevice d,VkDescriptorSet set,VkDescriptorUpdateTemplate t,const void *data) {vkUpdateDescriptorSetWithTemplate(d,set,t,data);}
