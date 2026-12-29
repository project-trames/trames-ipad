//! Full duplex, byte-limited drop-tail queues with a virtual microsecond clock.
use std::collections::VecDeque;
use trames_tcpip_core::wire::{ip::IpPacket, transport::Tcp};

pub fn tcp(ip: &[u8]) -> Tcp<'_> {
    Tcp::parse(IpPacket::parse(ip).unwrap().payload).unwrap()
}

// Count re-sent byte ranges, including partial overlaps and multiple repairs.
// A sender first emits new bytes in order. Our trials span far less than 2 GiB.
#[derive(Default)]
pub struct Sequence {
    base: Option<u32>,
    pub unique: usize,
    pub repeated: usize,
}

impl Sequence {
    pub fn track(&mut self, seq: u32, len: usize) {
        if len == 0 {
            return;
        }
        let pos = seq.wrapping_sub(*self.base.get_or_insert(seq)) as usize;
        assert!(pos <= self.unique && pos + len < 1 << 31);
        self.repeated += len.min(self.unique - pos);
        self.unique = self.unique.max(pos + len);
    }
}

#[derive(Clone, Copy)]
pub struct Case {
    pub half_ms: usize,
    depth: usize,
    loss_per_mille: u64,
    burst: bool,
    pulse: bool,
}

impl Case {
    pub fn new(name: &str) -> Self {
        let (half_ms, depth, loss_per_mille, burst) = match name {
            "clean" | "pulse" => (20, 512, 0, false),
            "shallow" => (20, 12, 0, false),
            "random" => (20, 512, 10, false),
            "long" => (80, 512, 10, false),
            "burst" => (40, 512, 2, true),
            "mixed" => (40, 24, 5, true),
            _ => panic!("unknown link profile {name}"),
        };
        Self {
            half_ms,
            depth: depth * 1024,
            loss_per_mille,
            burst,
            pulse: name == "pulse",
        }
    }
}

fn mix(mut x: u64) -> u64 {
    x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

#[derive(Default)]
pub struct Link {
    busy_until: usize,
    pub arrivals: VecDeque<(usize, Vec<u8>)>,
    pub wire: usize,
    pub headers: usize,
    pub fifo_payload: usize,
    pub fifo_drops: usize,
    pub erased: usize,
    pub blacked_out: usize,
    pub seq: Sequence,
    packets: u64,
}

impl Link {
    pub fn send(&mut self, time_ms: usize, ip: Vec<u8>, case: Case, dir: usize, seed: u64) {
        const MBPS: usize = 12;
        let t = tcp(&ip);
        self.seq.track(t.seq, t.payload.len());
        let start = self.busy_until.max(1000 * time_ms);
        let finish = start + (ip.len() * 8).div_ceil(MBPS);
        if (finish - 1000 * time_ms) * MBPS > 8 * case.depth {
            self.fifo_drops += 1;
            self.fifo_payload += t.payload.len();
            return;
        }
        self.busy_until = finish;
        self.wire += ip.len();
        self.headers += ip.len() - t.payload.len();
        // Same erasures by serialized packet ordinal per direction in a
        // paired trial. Queue rejection does not consume a random draw.
        let key = mix(seed.wrapping_add(7)) ^ ((dir as u64) << 63);
        let random = mix(key ^ self.packets) % 1000;
        self.packets += 1;
        let phase = (mix(seed ^ 0xf0750de1) % 800) as usize + 800;
        let blackout = case.burst && (finish / 1000 + 2400 - phase) % 2400 < 240;
        let single = case.pulse && (1000..1320).contains(&(finish / 1000));
        if dir == 0 && (blackout || single) {
            self.blacked_out += 1;
        } else if random < case.loss_per_mille {
            self.erased += 1;
        } else {
            self.arrivals
                .push_back((finish.div_ceil(1000) + case.half_ms, ip));
        }
    }
}
