//! Real inner IPv4 packets framed over one full-duplex outer TCP connection.
//! No host network or wall clock. See build.py for the isolated stack hooks.
mod link;
mod observer;
mod risk;

use link::{Case, Link, Sequence, tcp};
use observer::{MILD, Observer, STOCK};
use std::{collections::VecDeque, net::SocketAddr};
use trames_tcpip_core::{
    device::{Device, Packet, PacketMeta},
    iface::{Config, Interface, IpCidr, SocketHandle, SocketSet},
    socket::tcp::{Socket, State},
    time::Instant,
};

const BUF: usize = 512 * 1024;
const INNER_MTU: usize = 1400;

struct Port {
    mtu: usize,
    rx: VecDeque<Packet>,
    tx: Vec<Vec<u8>>,
}

impl Device for Port {
    fn mtu(&self) -> usize {
        self.mtu
    }

    fn transmit(&mut self, bytes: Vec<u8>, meta: PacketMeta) -> Result<(), Vec<u8>> {
        assert_eq!(meta.tcp_segment_size, 0);
        assert!(bytes.len() <= self.mtu);
        self.tx.push(bytes);
        Ok(())
    }

    fn receive(&mut self) -> Option<Packet> {
        self.rx.pop_front()
    }
}

struct End {
    iface: Interface,
    sockets: SocketSet<'static>,
    key: SocketHandle,
    port: Port,
}

impl End {
    fn new(id: usize, mtu: usize, floor: u64) -> Self {
        let addresses: [SocketAddr; 2] = [
            "10.0.0.1:3000".parse().unwrap(),
            "10.0.0.2:4000".parse().unwrap(),
        ];
        let addr = addresses[id];
        let config = Config {
            random_seed: (mtu + id) as u64,
            tcp_min_rto: std::time::Duration::from_millis(floor),
            ..Config::default()
        };
        let mut iface = Interface::new(config, Instant::ZERO);
        iface.update_ip_addrs(|ips| ips.push(IpCidr::new(addr.ip(), 24)));
        let mut socket = Socket::new(BUF, BUF);
        socket.set_nagle_enabled(false);
        if id == 0 {
            socket.connect(iface.context(), addresses[1], addr).unwrap();
        } else {
            socket.listen_queued(addr, 1).unwrap();
        }
        let mut sockets = SocketSet::new(Vec::new());
        let key = sockets.add(socket);
        Self {
            iface,
            sockets,
            key,
            port: Port {
                mtu,
                rx: VecDeque::new(),
                tx: Vec::new(),
            },
        }
    }

    fn tcp(&mut self) -> &mut Socket {
        self.sockets.get_mut::<Socket>(self.key)
    }

    fn poll(&mut self, now: usize) {
        for _ in 0..32 {
            let result = self.iface.poll(
                Instant::from_millis(now as u64),
                &mut self.port,
                &mut self.sockets,
            );
            if !result.budget_exhausted {
                assert_eq!(self.tcp().failure(), None);
                return;
            }
        }
        panic!("poll failed to quiesce at {now} ms");
    }

    fn push(&mut self, ip: Vec<u8>) {
        self.port.rx.push_back((ip, PacketMeta::default()));
    }
}

// Exclude setup. Both handshakes see the nominal propagation time, no losses.
fn pair(mtu: usize, half: usize, floor: u64) -> [End; 2] {
    let mut ends = [End::new(0, mtu, floor), End::new(1, mtu, floor)];
    for t in 0..5 {
        let dir = t % 2;
        ends[dir].poll(t * half);
        for packet in std::mem::take(&mut ends[dir].port.tx) {
            ends[1 - dir].push(packet);
        }
    }
    assert!(ends[1].tcp().accept_ready());
    ends[1].tcp().leave_accept_queue();
    for end in &mut ends {
        assert_eq!(end.tcp().state(), State::Established);
        assert!(end.port.rx.is_empty());
    }
    ends
}

#[derive(Default)]
struct Tunnel {
    // The sender may be blocked part way through a framed packet. The far
    // endpoint extracts packets only after in-order outer stream delivery.
    pending: VecDeque<u8>,
    decoded: Vec<u8>,
    overhead: usize,
    seq: Sequence,
}

impl Tunnel {
    fn encode(&mut self, ip: Vec<u8>) {
        let t = tcp(&ip);
        self.seq.track(t.seq, t.payload.len());
        self.overhead += 2 + ip.len() - t.payload.len();
        self.pending.extend((ip.len() as u16).to_be_bytes());
        self.pending.extend(ip);
    }

    fn write(&mut self, socket: &mut Socket) -> (usize, bool) {
        let n = socket.send_slice(self.pending.make_contiguous()).unwrap();
        self.pending.drain(..n);
        (
            n,
            !self.pending.is_empty() || socket.send_queue() == socket.buffer_limit(false),
        )
    }

    fn decode(&mut self, socket: &mut Socket, inner: &mut End) {
        let n = socket.recv_queue();
        if n == 0 {
            return;
        }
        self.decoded.extend(socket.peek(n).unwrap());
        assert_eq!(socket.discard_received(n).unwrap(), n);
        let mut at = 0;
        while self.decoded.len() - at >= 2 {
            let len = u16::from_be_bytes([self.decoded[at], self.decoded[at + 1]]) as usize;
            assert!((40..=INNER_MTU).contains(&len));
            if self.decoded.len() - at < len + 2 {
                break;
            }
            inner.push(self.decoded[at + 2..at + 2 + len].to_vec());
            at += len + 2;
        }
        self.decoded.drain(..at);
    }
}

struct File<'a> {
    bytes: &'a [u8],
    written: usize,
    read: usize,
    last_ms: usize,
    max_stall_ms: usize,
}

impl File<'_> {
    fn feed(&mut self, side: &mut End) {
        self.written += side.tcp().send_slice(&self.bytes[self.written..]).unwrap();
    }

    fn drain(&mut self, side: &mut End, ms: usize) {
        let n = side.tcp().recv_queue();
        if n == 0 {
            return;
        }
        let expected = &self.bytes[self.read..self.read + n];
        assert!(
            side.tcp().peek(n).unwrap() == expected,
            "wrong data at {}",
            self.read
        );
        assert_eq!(side.tcp().discard_received(n).unwrap(), n);
        self.read += n;
        self.max_stall_ms = self.max_stall_ms.max(ms - self.last_ms);
        self.last_ms = ms;
    }
}

#[derive(Default, Debug, PartialEq)]
struct Stats {
    ms: usize,
    stall: usize,
    wire: usize,
    inner_retx: usize,
    inner_rto: usize,
    outer_retx: usize,
    outer_rto: usize,
    hol_ms: usize,
    fifo: usize,
    random: usize,
    burst: usize,
    loss_events: usize,
    beta_sum: u64,
    k_sum: u64,
    first_cut_ms: usize,
    first_inner_rto_ms: usize,
    first_outer_rto_ms: usize,
    outer_headers: usize,
    encapsulation: usize,
    fifo_payload: usize,
}

impl Stats {
    fn mean_k(&self) -> usize {
        ((self.k_sum + self.ms as u64 / 2) / self.ms as u64) as usize
    }

    fn matched(&self) -> u64 {
        let n = self.loss_events as u64;
        if n == 0 {
            STOCK
        } else {
            (self.beta_sum + n / 2) / n
        }
    }
}

#[derive(Clone, Copy)]
enum Policy {
    Direct,
    Inner600,
    Outer100,
    Fixed(u64),
    Rate(Option<f64>),
    Adaptive,
}

fn trial(case: Case, seed: u64, policy: Policy, bytes: &[u8]) -> Stats {
    simulate(case, seed, policy, bytes, None)
}

fn simulate(
    case: Case,
    seed: u64,
    policy: Policy,
    bytes: &[u8],
    mut lab: Option<&mut risk::Lab<'_>>,
) -> Stats {
    let outer_floor = if matches!(policy, Policy::Outer100) {
        100
    } else {
        200
    };
    let mut outer = pair(1500, case.half_ms, outer_floor);
    let inner_floor = if matches!(policy, Policy::Inner600) {
        600
    } else {
        200
    };
    let mut inner =
        (!matches!(policy, Policy::Direct)).then(|| pair(INNER_MTU, case.half_ms, inner_floor));
    let mut frame = [Tunnel::default(), Tunnel::default()];
    let mut links = [Link::default(), Link::default()];
    let mut file = File {
        bytes,
        written: 0,
        read: 0,
        last_ms: 0,
        max_stall_ms: 0,
    };
    let mut stats = Stats::default();
    let mut observer = Observer::default();
    observer.start(outer[0].tcp());
    let mut quiet = 0;

    for ms in 0..300_000 {
        let now = 4 * case.half_ms + ms;
        let beta = match policy {
            Policy::Direct | Policy::Inner600 | Policy::Outer100 => STOCK,
            Policy::Rate(fixed) => {
                let k = fixed.unwrap_or_else(|| observer.strength());
                let sender = outer[0].tcp();
                sender.lab_rate(observer.limit(k, sender.send_mss()));
                if ms != 0 && file.read < bytes.len() {
                    stats.k_sum += (k * 1e6).round() as u64;
                }
                STOCK
            }
            Policy::Fixed(k) => k,
            Policy::Adaptive => observer.beta(),
        };
        outer[0].tcp().lab_beta(beta);
        for (d, link) in links.iter_mut().enumerate() {
            while link.arrivals.front().is_some_and(|(t, _)| *t <= ms) {
                outer[1 - d].push(link.arrivals.pop_front().unwrap().1);
            }
        }
        for side in &mut outer {
            side.poll(now);
        }
        stats.hol_ms += usize::from(outer[1].tcp().lab_gap());

        let mut admission = (0, false);
        if let Some(pair) = &mut inner {
            if let Some(lab) = lab.as_deref_mut()
                && outer[0].tcp().recv_queue() != 0
            {
                lab.sender.reverse_data(ms);
            }
            for d in 0..2 {
                frame[d].decode(outer[1 - d].tcp(), &mut pair[1 - d]);
            }
            file.feed(&mut pair[0]);
            for (d, side) in pair.iter_mut().enumerate() {
                side.poll(now);
                for ip in side.port.tx.drain(..) {
                    frame[d].encode(ip);
                }
                let write = frame[d].write(outer[d].tcp());
                if d == 0 {
                    admission = write;
                }
            }
            file.drain(&mut pair[1], ms);
            if stats.first_inner_rto_ms == 0 && pair[0].tcp().lab_timeouts() > 0 {
                stats.first_inner_rto_ms = ms;
            }
        } else {
            file.feed(&mut outer[0]);
            file.drain(&mut outer[1], ms);
        }

        let mut sent = false;
        for (d, side) in outer.iter_mut().enumerate() {
            side.poll(now);
            if d == 0
                && let Some(lab) = lab.as_deref_mut()
            {
                lab.sender.observe(ms, side.tcp());
            }
            for ip in side.port.tx.drain(..) {
                if d == 0
                    && let Some(lab) = lab.as_deref_mut()
                {
                    lab.sender.remember(&ip);
                }
                links[d].send(ms, ip, case, d, seed);
                sent = true;
            }
        }
        if let Some(lab) = lab.as_deref_mut() {
            if let Some(ip) = lab.sender.copy_head() {
                let before = links[0].arrivals.len();
                links[0].send_copy(ms, ip, case, seed);
                lab.dropped += usize::from(links[0].arrivals.len() == before);
                sent = true;
            }
            // Independent evaluation trace, inaccessible to the outer sender.
            lab.record(ms, inner.as_mut().unwrap()[0].tcp().lab_timeouts());
        }
        let losses = outer[0].tcp().lab_losses();
        if stats.first_cut_ms == 0 && losses > 0 {
            stats.first_cut_ms = ms;
        }
        if stats.first_outer_rto_ms == 0 && outer[0].tcp().lab_timeouts() > 0 {
            stats.first_outer_rto_ms = ms;
        }
        stats.beta_sum += beta * (losses - stats.loss_events) as u64;
        stats.loss_events = losses;
        if inner.is_some() {
            observer.tick(ms, outer[0].tcp(), admission.0, admission.1);
        }

        // Keep counting both directions, including trailing ACKs and repairs.
        if file.read == bytes.len()
            && !sent
            && links.iter().all(|l| l.arrivals.is_empty())
            && outer.iter_mut().all(|e| e.tcp().send_queue() == 0)
            && inner.as_mut().is_none_or(|p| p[0].tcp().send_queue() == 0)
        {
            quiet += 1;
            if quiet >= 50 {
                break;
            }
        } else {
            quiet = 0;
        }
    }

    assert_eq!(quiet, 50, "failed to drain, seed {seed}, got {}", file.read);
    assert_eq!(file.read, bytes.len());
    assert!(
        frame
            .iter()
            .all(|f| f.pending.is_empty() && f.decoded.is_empty())
    );
    if let Some(pair) = &mut inner {
        stats.inner_rto = pair[0].tcp().lab_timeouts();
        assert_eq!(frame[0].seq.unique, bytes.len());
        assert_eq!(frame[1].seq.unique, 0);
    }
    stats.ms = file.last_ms;
    stats.stall = file.max_stall_ms;
    stats.inner_retx = frame[0].seq.repeated;

    for (d, link) in links.iter().enumerate() {
        let data = if d == 0 {
            bytes.len() + stats.inner_retx
        } else {
            0
        };
        assert_eq!(link.seq.unique, data + frame[d].overhead);
        stats.outer_headers += link.headers;
        stats.encapsulation += frame[d].overhead;
        stats.fifo_payload += link.fifo_payload;
        stats.wire += link.wire;
        stats.outer_retx += link.seq.repeated;
        stats.outer_rto += outer[d].tcp().lab_timeouts();
        stats.fifo += link.fifo_drops;
        stats.random += link.erased;
        stats.burst += link.blacked_out;
    }
    assert_eq!(
        stats.wire + stats.fifo_payload,
        bytes.len()
            + stats.inner_retx
            + stats.encapsulation
            + stats.outer_retx
            + stats.outer_headers
    );
    stats
}

fn contents(n: usize) -> Vec<u8> {
    (0..n)
        .map(|i| (i.wrapping_mul(0x9e3779b1) >> 18) as u8)
        .collect()
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    if args[1] == "risk" {
        return risk::run(&args[2..]);
    }
    let case = Case::new(&args[1]);
    let seed = args[2].parse().unwrap();
    let file = contents(args[3].parse::<usize>().unwrap() * 1024);
    let adaptive = trial(case, seed, Policy::Adaptive, &file);
    let matched = adaptive.matched();
    let report = |name, s: &Stats| {
        let fields = [
            file.len(),
            s.ms,
            s.wire,
            s.inner_retx,
            s.inner_rto,
            s.outer_retx,
            s.outer_rto,
            s.hol_ms,
            s.stall,
            s.fifo,
            s.random,
            s.burst,
            s.loss_events,
            s.matched() as usize,
            s.first_cut_ms,
            s.first_inner_rto_ms,
            s.first_outer_rto_ms,
            s.outer_headers,
            s.encapsulation,
            s.fifo_payload,
            s.mean_k(),
        ];
        let values = fields.map(|x| x.to_string()).join(",");
        println!("{},{seed},{name},{values}", args[1]);
    };
    report("adaptive", &adaptive);
    let paced = trial(case, seed, Policy::Rate(None), &file);
    report("rate", &paced);
    let k = paced.mean_k() as f64 / 1e6;
    for (name, policy) in [
        ("direct", Policy::Direct),
        ("stock", Policy::Fixed(STOCK)),
        ("prior", Policy::Fixed(Observer::default().beta())),
        ("matched", Policy::Fixed(matched)),
        ("constant", Policy::Fixed(7250)),
        ("mild", Policy::Fixed(MILD)),
        ("inner600", Policy::Inner600),
        ("outer100", Policy::Outer100),
        ("rate_strong", Policy::Rate(Some(0.90))),
        ("rate_matched", Policy::Rate(Some(k))),
        ("rate_mild", Policy::Rate(Some(0.50))),
    ] {
        report(name, &trial(case, seed, policy, &file));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn partial_overlap_and_wrap() {
        let mut s = Sequence::default();
        s.track(u32::MAX - 7, 10);
        s.track(u32::MAX - 1, 9);
        s.track(1, 3);
        assert_eq!((s.unique, s.repeated), (15, 7));
    }

    #[test]
    fn no_perturbation_without_a_loss_event() {
        let data = contents(1024 * 1024);
        let case = Case::new("clean");
        let a = trial(case, 0, Policy::Adaptive, &data);
        assert_eq!(a, trial(case, 0, Policy::Fixed(STOCK), &data));
        assert_eq!(a, trial(case, 0, Policy::Fixed(MILD), &data));
        assert_eq!(a.inner_retx + a.outer_retx + a.hol_ms + a.fifo, 0);
        assert!(a.wire > trial(case, 0, Policy::Direct, &data).wire);
    }

    #[test]
    fn drop_tail_creates_outer_recovery_and_ordering_delay() {
        let data = contents(2048 * 1024);
        let case = Case::new("shallow");
        let a = trial(case, 0, Policy::Fixed(STOCK), &data);
        assert!(a.fifo > 0 && a.outer_retx > 0 && a.hol_ms > 0 && a.loss_events > 0);
        assert_eq!(a.random + a.burst, 0);
    }

    #[test]
    fn timeout_without_an_earlier_cut() {
        let data = contents(4096 * 1024);
        let case = Case::new("pulse");
        let a = trial(case, 1, Policy::Adaptive, &data);
        assert_eq!(a, trial(case, 1, Policy::Fixed(STOCK), &data));
        assert!(a.inner_rto > 0 && a.inner_retx > 0 && a.outer_rto > 0 && a.burst > 0);
        assert_eq!(a.loss_events, 0);
        let b = trial(case, 1, Policy::Inner600, &data);
        assert!(b.inner_retx < a.inner_retx);
    }

    #[test]
    fn timer_floor_changes_only_on_selected_endpoints() {
        for floor in [100, 200, 600] {
            let mut ends = pair(1500, 5, floor);
            assert_eq!(ends[0].tcp().transport_info()[0], floor as u32 * 1000);
        }
    }

    #[test]
    fn seeded_trial_repeats_exactly() {
        let data = contents(1024 * 1024);
        let case = Case::new("random");
        let one = trial(case, 17, Policy::Adaptive, &data);
        assert!(one.random > 0 && one.outer_retx > 0);
        assert_eq!(one, trial(case, 17, Policy::Adaptive, &data));
        assert_ne!(one, trial(case, 18, Policy::Adaptive, &data));
    }
}
