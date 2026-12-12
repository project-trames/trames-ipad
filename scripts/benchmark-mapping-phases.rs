---cargo
[package]
edition = "2021"

[dependencies]
trames-memory = { path = "../runtime/crates/trames-memory" }
---
// SPDX-License-Identifier: GPL-3.0-or-later
//! Run on the host with cargo -Zscript run --release --manifest-path scripts/benchmark-mapping-phases.rs.
//! Each row gives pages and median ns for view acquisition, full token refresh,
//! one sparse lookup, rearming on first publication, and joined provider commit.
//! The synthetic provider acknowledges writes, without VFS or hypervisor calls.
use std::{
    hint::black_box,
    sync::{
        atomic::{AtomicUsize, Ordering},
        Arc,
    },
    time::Instant,
};
use trames_memory::{
    parallel::Registry, HardwareWrites, Memory, Permissions, SharedPage, PAGE_SIZE,
};
struct PublishedPage {
    bytes: Arc<SharedPage>,
    identity: u64,
    published: AtomicUsize,
    fail: std::sync::atomic::AtomicBool,
}
impl PublishedPage {
    fn new() -> Arc<Self> {
        Arc::new(Self {
            bytes: Arc::new(SharedPage::new([0; PAGE_SIZE as usize])),
            identity: trames_memory::new_backing_identity(),
            published: AtomicUsize::new(0),
            fail: Default::default(),
        })
    }
}
impl trames_memory::PageBacking for PublishedPage {
    fn shared_page(&self) -> Option<Arc<SharedPage>> {
        Some(self.bytes.clone())
    }
    fn hardware_writer_versions(&self) -> bool {
        true
    }
    fn parallel_key(&self) -> Option<(u64, u64)> {
        Some((self.identity, 0))
    }
    fn parallel_versioned(&self) -> bool {
        true
    }
    fn parallel_change_domain(&self) -> Option<(u64, u64)> {
        Some((self.identity, self.version()))
    }
    fn parallel_metadata_domain(&self) -> Option<(u64, u64)> {
        Some((self.identity, 0))
    }
    fn parallel_metadata_changes_since(&self, _: u64) -> Option<Vec<std::ops::Range<u64>>> {
        Some(Vec::new())
    }
    fn publish_write(&self, _: usize, _: usize) -> Result<(), trames_memory::MemoryError> {
        if self.fail.swap(false, Ordering::Relaxed) {
            return Err(trames_memory::MemoryError::BackingIo(5));
        }
        self.published.fetch_add(1, Ordering::Relaxed);
        trames_memory::backing_changed();
        Ok(())
    }
    fn check(&self, _: u64) -> Result<(), trames_memory::MemoryError> {
        Ok(())
    }
    fn read(&self, offset: usize, out: &mut [u8]) -> Result<(), trames_memory::MemoryError> {
        self.bytes.copy_read(offset, out);
        Ok(())
    }
    fn write(&self, offset: usize, bytes: &[u8]) -> Result<(), trames_memory::MemoryError> {
        self.bytes.copy_write(offset, bytes);
        self.publish_write(offset, bytes.len())
    }
    fn sync(&self) -> Result<(), trames_memory::MemoryError> {
        Ok(())
    }
    fn version(&self) -> u64 {
        self.published.load(Ordering::Relaxed) as u64
    }
    fn writable(&self) -> bool {
        true
    }
    fn next_page(
        &self,
        _: u64,
    ) -> Result<Arc<dyn trames_memory::PageBacking>, trames_memory::MemoryError> {
        Err(trames_memory::MemoryError::InvalidRange)
    }
}

fn main() {
    for n in [1, 256, 1024, 4096, 1] {
        let mut reg = Registry::default();
        reg.use_hardware();
        let mut mem = Memory::default();
        let pages: Vec<_> = (0..n).map(|_| PublishedPage::new()).collect();
        let mut w = HardwareWrites::default();
        mem.map_backed(
            0x1000,
            pages
                .iter()
                .map(|p| p.clone() as Arc<dyn trames_memory::PageBacking>)
                .collect(),
            true,
            Permissions::RW,
            false,
        )
        .unwrap();
        for i in 1..=n {
            mem.write_array(i * 4096, [0]).unwrap();
        }
        let mut rows = [Vec::new(), Vec::new(), Vec::new(), Vec::new(), Vec::new()];
        for round in 0..140 {
            let a = Instant::now();
            let mut view = mem.parallel_view(&mut reg).unwrap();
            view.enable_hardware();
            let b = Instant::now();
            for i in 1..=n {
                let va = i * 4096;
                w.replace(va, Some(view.hardware_write_frame(va).unwrap()));
            }
            let c = Instant::now();
            for _ in 0..1000 {
                black_box(w.refresh_addresses(Some(black_box(&[4096..8192]))));
            }
            let d = Instant::now();
            w.publish(&view).unwrap();
            let e = Instant::now();
            drop(view);
            mem.commit_parallel().unwrap();
            let f = Instant::now();
            if round >= 12 {
                for (col, dt) in rows
                    .iter_mut()
                    .zip([b - a, c - b, (d - c) / 1000, e - d, f - e])
                {
                    col.push(dt.as_nanos());
                }
            }
        }
        for p in pages {
            assert!(p.published.load(Ordering::Relaxed) >= 140);
        }
        println!(
            "{} {:?}",
            n,
            rows.map(|mut v| {
                v.sort();
                v[64]
            })
        );
    }
}
