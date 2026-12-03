// SPDX-License-Identifier: GPL-3.0-or-later
// Independent device graphs and independent pools on one device. Queue submit
// keeps Vulkan's original external synchronization; recording occurs outside it.
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <vulkan/vulkan.h>
#define OK(call) do { VkResult r = (call); if (r != VK_SUCCESS) { fprintf(stderr, "%s: %d\n", #call, r); abort(); } } while (0)
enum { WORDS = 64, ROUNDS = 16, MAX_THREADS = 4 };
static pthread_barrier_t start;
static pthread_mutex_t queue_lock = PTHREAD_MUTEX_INITIALIZER;
struct worker { VkPhysicalDevice physical; VkDevice device; VkQueue queue; uint32_t family, id; int shared; };
static void *run(void *data) {
    struct worker *w = data;
    VkBuffer buffer;
    VkBufferCreateInfo bi = {.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size=WORDS*4, .usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT};
    OK(vkCreateBuffer(w->device, &bi, NULL, &buffer));
    VkMemoryRequirements req;
    VkPhysicalDeviceMemoryProperties properties;
    vkGetBufferMemoryRequirements(w->device, buffer, &req);
    vkGetPhysicalDeviceMemoryProperties(w->physical, &properties);
    uint32_t type = 0, flags = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    while (type < properties.memoryTypeCount && (!(req.memoryTypeBits & (1u << type)) || (properties.memoryTypes[type].propertyFlags & flags) != flags)) type++;
    assert(type < properties.memoryTypeCount);
    VkDeviceMemory memory;
    VkMemoryAllocateInfo ai = {.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .allocationSize=req.size, .memoryTypeIndex=type};
    OK(vkAllocateMemory(w->device, &ai, NULL, &memory));
    OK(vkBindBufferMemory(w->device, buffer, memory, 0));
    uint32_t *mapped;
    OK(vkMapMemory(w->device, memory, 0, VK_WHOLE_SIZE, 0, (void **)&mapped));
    VkCommandPool pool;
    VkCommandPoolCreateInfo pi = {.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, .queueFamilyIndex=w->family};
    OK(vkCreateCommandPool(w->device, &pi, NULL, &pool));
    VkCommandBuffer command;
    VkCommandBufferAllocateInfo ci = {.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool=pool, .level=VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount=1};
    OK(vkAllocateCommandBuffers(w->device, &ci, &command));
    VkFence fence;
    VkFenceCreateInfo fi = {.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    OK(vkCreateFence(w->device, &fi, NULL, &fence));
    int barrier = pthread_barrier_wait(&start);
    assert(barrier == 0 || barrier == PTHREAD_BARRIER_SERIAL_THREAD);
    for (uint32_t round = 0; round < ROUNDS; round++) {
        OK(vkResetFences(w->device, 1, &fence));
        OK(vkResetCommandBuffer(command, 0));
        VkCommandBufferBeginInfo begin = {.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, .flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
        OK(vkBeginCommandBuffer(command, &begin));
        for (uint32_t i = 0; i < WORDS; i++) vkCmdFillBuffer(command, buffer, i*4, 4, (w->id << 24) | (round << 8) | i);
        VkBufferMemoryBarrier visible = {.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER, .srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT, .dstAccessMask=VK_ACCESS_HOST_READ_BIT, .srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED, .dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED, .buffer=buffer, .size=VK_WHOLE_SIZE};
        vkCmdPipelineBarrier(command, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 0, NULL, 1, &visible, 0, NULL);
        OK(vkEndCommandBuffer(command));
        VkSubmitInfo submit = {.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount=1, .pCommandBuffers=&command};
        if (w->shared) assert(!pthread_mutex_lock(&queue_lock));
        OK(vkQueueSubmit(w->queue, 1, &submit, fence));
        if (w->shared) assert(!pthread_mutex_unlock(&queue_lock));
        OK(vkWaitForFences(w->device, 1, &fence, VK_TRUE, UINT64_MAX));
        for (uint32_t i = 0; i < WORDS; i++) assert(mapped[i] == ((w->id << 24) | (round << 8) | i));
    }
    vkDestroyFence(w->device, fence, NULL);
    vkDestroyCommandPool(w->device, pool, NULL);
    vkUnmapMemory(w->device, memory);
    vkDestroyBuffer(w->device, buffer, NULL);
    vkFreeMemory(w->device, memory, NULL);
    return NULL;
}
int main(int argc, char **argv) {
    unsigned threads = argc > 1 ? (unsigned)atoi(argv[1]) : 4;
    int shared = argc > 2 ? atoi(argv[2]) : 0;
    assert(threads > 0 && threads <= MAX_THREADS && (shared == 0 || shared == 1));
    VkInstance instance;
    VkInstanceCreateInfo ii = {.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    OK(vkCreateInstance(&ii, NULL, &instance));
    uint32_t count = 1;
    VkPhysicalDevice physical;
    OK(vkEnumeratePhysicalDevices(instance, &count, &physical));
    assert(count == 1);
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &count, NULL);
    VkQueueFamilyProperties *families = calloc(count, sizeof(*families));
    assert(families);
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &count, families);
    uint32_t family = 0;
    while (family < count && !(families[family].queueFlags & VK_QUEUE_COMPUTE_BIT)) family++;
    assert(family < count);
    free(families);
    float priority = 1;
    VkDeviceQueueCreateInfo qi = {.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex=family, .queueCount=1, .pQueuePriorities=&priority};
    VkDeviceCreateInfo di = {.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .queueCreateInfoCount=1, .pQueueCreateInfos=&qi};
    struct worker workers[MAX_THREADS];
    pthread_t ids[MAX_THREADS];
    assert(!pthread_barrier_init(&start, NULL, threads));
    for (unsigned i = 0; i < threads; i++) {
        workers[i] = (struct worker){.physical=physical, .family=family, .id=i+1, .shared=shared};
        if (shared && i) workers[i].device = workers[0].device;
        else OK(vkCreateDevice(physical, &di, NULL, &workers[i].device));
        vkGetDeviceQueue(workers[i].device, family, 0, &workers[i].queue);
    }
    for (unsigned i = 0; i < threads; i++) assert(!pthread_create(&ids[i], NULL, run, &workers[i]));
    for (unsigned i = 0; i < threads; i++) assert(!pthread_join(ids[i], NULL));
    assert(!pthread_barrier_destroy(&start));
    for (unsigned i = 0; i < threads; i++) if (!shared || !i) vkDestroyDevice(workers[i].device, NULL);
    vkDestroyInstance(instance, NULL);
    printf("vulkan-concurrent-ok threads=%u shared=%d words=%u rounds=%u\n", threads, shared, WORDS, ROUNDS);
    return 0;
}
