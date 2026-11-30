#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/generate-vulkan-compute.py --check
python3 scripts/prepare-vulkan.py
compiler="${MUSL_CC:-$PWD/target/busybox-build/musl/bin/musl-gcc}"
if ! command -v "$compiler" >/dev/null; then bash scripts/build-busybox.sh; fi
guest_libc="${TRAMES_GUEST_LIBC:-$PWD/target/alpine-build/lib/libc.so}"
if [[ ! -f "$guest_libc" ]]; then bash scripts/prepare-alpine.sh; fi
headers="$PWD/target/vulkan-upstream/headers/Vulkan-Headers-cfebfc96b2b0bce93da7d12f2c14cc01793ae25c/include"
output="${TRAMES_VULKAN_OUTPUT:-$PWD/target/vulkan-guest}"
export TRAMES_VULKAN_OUTPUT="$output"
mkdir -p "$output"
python3 - <<'PY'
from pathlib import Path
import re
source=''.join(Path('accelerator/vulkan/'+p).read_text() for p in ['icd.c','compute.inc','dynamic.inc','extended.inc','host-copy.inc','copy2.inc','graphics.inc','queries.inc','zink.inc','templates.inc','wsi.inc','wayland.inc','sync.inc','sync2.inc','core12.inc','external.inc'])
names=re.findall(r'VKAPI_CALL (vk\w+)\(',source)
# These promoted instance aliases intentionally share their core implementation.
# Keep them in the generated inventory instead of rejecting a valid catalog.
aliases={'vkEnumeratePhysicalDeviceGroups':'vkEnumeratePhysicalDeviceGroupsKHR',
         'vkGetPhysicalDeviceExternalBufferProperties':'vkGetPhysicalDeviceExternalBufferPropertiesKHR',
         'vkGetPhysicalDeviceExternalFenceProperties':'vkGetPhysicalDeviceExternalFencePropertiesKHR',
         'vkGetPhysicalDeviceExternalSemaphoreProperties':'vkGetPhysicalDeviceExternalSemaphorePropertiesKHR'}
expected='// SPDX-License-Identifier: GPL-3.0-or-later\n'
for name in names:
    if name.startswith('vk_icd'): continue
    expected+=f'    if(!strcmp(name,"{name}"))return (PFN_vkVoidFunction){name};\n'
    if name in aliases:
        expected+=f'    if(!strcmp(name,"{aliases[name]}"))return (PFN_vkVoidFunction){name};\n'
assert Path('accelerator/vulkan/entrypoints.inc').read_text()==expected, 'refresh entrypoint catalog after changing exports'
# All promoted core names must remain addressable. Feature availability and
# actual native output checks are separate from this ABI inventory.
import xml.etree.ElementTree as ET
registry=ET.parse('target/vulkan-upstream/headers/Vulkan-Headers-cfebfc96b2b0bce93da7d12f2c14cc01793ae25c/registry/vk.xml').getroot()
for feature in registry.findall('feature'):
    if feature.get('name') in ('VK_VERSION_1_0','VK_VERSION_1_1','VK_VERSION_1_2'):
        required={c.get('name') for r in feature.findall('require') for c in r.findall('command')}
        assert not required-set(names), (feature.get('name'), sorted(required-set(names)))
PY
# The ICD must use the process's original dynamic libc. Accidentally embedding
# static musl adds private auxv/loader state and breaks feature negotiation.
"$compiler" -O2 -fPIC -fvisibility=hidden -Wall -Wextra -Werror -Wno-misleading-indentation \
  -I "$headers" -I accelerator/vulkan -shared -nostdlib \
  accelerator/vulkan/icd.c accelerator/vulkan/calls.S "$guest_libc" \
  -Wl,--build-id=sha1 -Wl,-z,noexecstack -o "$output/libtrames_vulkan_icd.so"
"${AARCH64_READELF:-aarch64-linux-gnu-readelf}" -d "$output/libtrames_vulkan_icd.so" | awk '/NEEDED.*libc.musl-aarch64.so.1/ { found=1 } END { exit !found }'
python3 - <<'PY'
from pathlib import Path
import hashlib,json,os
p=Path(os.environ['TRAMES_VULKAN_OUTPUT'])
(p/'trames.json').write_text(json.dumps({'file_format_version':'1.0.0','ICD':{'api_version':'1.2.0','library_path':'/usr/lib/libtrames_vulkan_icd.so'}},indent=2)+'\n')
v={'profile':65542,'auxv_key':'0x54520008','wire_revision':22,'original_queues':{'capability_bit':32768,'create_operation':8,'create_arguments':[9,10],'record_words':3,'lookup_operation':10,'buffer_sharing_arguments':[4,5,6],'image_sharing_extra_tag':'UINT64_MAX-2','image_sharing_record_words':10},'descriptor_batch':{'capability_bit':16384,'operation':250,'record_words':9,'records_per_call':128,'legacy_records_per_call':32,'wide_capability_bit':131072,'synchronous':True},'optional_host_bridge':{'capability_operation':200,'shared_mapping_bit':1,'completion_wait_bit':2,'shared_map_hint':'0x534841524544','fence_wait_operation':201,'timeline_wait_operation':202,'wayland_acquire_bit':4,'wayland_acquire_operation':251,'batch_reset_bit':8,'batch_reset_operation':50,'batch_reset_arguments':[1,2],'legacy_single_reset_count':0},'multisample_graphics':{'resolve_image_operation':215,'image_samples_argument':14,'render_pass_attachment_metadata_argument':14,'pipeline_multisample_config_bit':16384},'render_graph':{'create':217,'next_subpass':218,'execute_secondary':219},'descriptor_indexing':{'copy':216,'feature_words':2,'layout_stride':6,'variable_allocation_argument':5},'core12_completion':{'events':[220,227],'memory_commitment':228,'subresource_layout':229,'ycbcr':[230,231],'peer_memory':232,'sparse_requirements':233,'draw_indirect_count':[235,236],'dedicated_requirements':239},'native_image_import':{'capability_bit':8192,'handle_type':'DMA_BUF','import_only':True,'formats':['R8','RG8','RGBA8','BGRA8'],'modifier':'LINEAR','fd_properties_operation':241,'modifier_operation':242,'image_barrier_stride':12},'gpu_indirect_commands':{'draw':203,'draw_indexed':204,'dispatch':205},'compute_features':{'capabilities_operation':206,'properties_operation':207,'buffer_device_address_operation':208,'host_query_reset_operation':209,'dispatch_base_operation':210,'device_mask_operation':211,'layout_support_operation':212,'update_buffer_operation':213,'render_granularity_operation':214,'schema_sha256':hashlib.sha256(Path('runtime/crates/trames-vulkan/compute-profile.json').read_bytes()).hexdigest()},'compressed_texture_blocks':'native-supported ETC2/EAC, ASTC LDR and BC','experimental':True,'instance_api':'1.2.0','device_api':'1.2.0','scope':'selected compute, graphics, queries, descriptor templates, Wayland and fixed-display WSI API; not Vulkan conformance or complete Zink','icd_sha256':hashlib.sha256((p/'libtrames_vulkan_icd.so').read_bytes()).hexdigest(),'loader':'unmodified distro libvulkan.so.1','headers':'1.3.281','native_moltenvk':'1.4.2','default_enabled':False}
v['command_batch']={'capability_bit':65536,'operation':276,'record_words':17,'records_per_call':64,'payload_bytes':16384,'payload_references':'owned byte offsets; zero is null','owner':'command buffer','publication':'synchronous on the executing worker','oversized_payload':'flush then original immediate call','failed_publication':'never replay'}
v['command_tape']={'capability_bit':262144,'operation':277,'capacity_bytes':65536,'header_bits':{'operation':[0,15],'argument_count':[16,20],'frame_qwords':[32,47]},'payload_references':'byte offsets relative to current frame; zero is null','end_record':39,'guest_option':'TRAMES_VULKAN_COMMAND_TAPE'}
v['compact_wire']={'capability_bit':524288,'argument_bytes_max':128,'alignment':8,'bootstrap_bytes':128,'guest_option':'TRAMES_VULKAN_COMPACT_WIRE'}
v['dynamic_rendering']={'extension_bit':34,'feature_bit':74,'begin_operation':253,'end_operation':254,'header_words':11,'attachment_words':9,'pipeline_config_bit':262144,'pipeline_format_word':111,'inheritance_operation':38,'inheritance_arguments':[4,5],'inheritance_words':6}
v['depth_clip_enable']={'extension_bit':45,'feature_bit':118,'dynamic_feature_bit':93,'dynamic_operation':255,'pipeline_config_bit':4194304,'pipeline_state_word':132}
v['memory_budget']={'extension_bit':35,'operation':252,'budget_argument':1,'memory_properties_argument':2,'budget_words':32,'accounting':'original native driver process/heap estimates; existing explicit session limit only'}
v['extended_dynamic_state']={'operation':255,'pipeline_config_bit':524288,'pipeline_state_word':116,'line_sample_config_bit':1048576,'line_sample_word':118,'raster_float_config_bit':2097152,'raster_float_word':128,'sample_properties_operation':264,'multisample_properties_operation':265,'original_driver_commands':True}
v['synchronization2']={'extension_bit':44,'feature_bit':117,'barrier_operation':266,'set_event_operation':267,'reset_event_operation':268,'wait_events_operation':269,'timestamp_operation':270,'submit_operation':271,'dependency_header_words':7,'memory_barrier_words':4,'buffer_barrier_words':9,'image_barrier_words':14,'submit_header_words':7,'semaphore_words':4,'command_words':2,'render_graph_dependency_stride':9,'masks_are_64_bit':True}
v['host_image_copy']={'format_properties3_operation':256,'properties_operation':257,'performance_operation':258,'copy_operations':[259,260,261],'transition_operation':262,'subresource_layout_operation':263,'synchronous':True,'gpu_staging':False}
v['build_recipe_sha256']=hashlib.sha256(Path('scripts/build-vulkan-guest.sh').read_bytes()).hexdigest()
v['source_sha256']={str(source):hashlib.sha256(source.read_bytes()).hexdigest()
                    for source in sorted(Path('accelerator/vulkan').iterdir())
                    if source.suffix in ('.c','.inc','.S')}
(p/'manifest.json').write_text(json.dumps(v,indent=2)+'\n')
PY
python3 scripts/check-guest-vulkan.py "$output"
cp LICENSE "$output/GPL-3.0.txt"
