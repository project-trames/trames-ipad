//! Forecast an inner timeout during a forward cumulative ACK stall.
//! Only the evaluation code sees the inner clock. Single-copy replays using
//! future labels are diagnostics, kept separate from all online policies.
use super::{Case, Policy, Socket, VecDeque, contents, link::mix, simulate, tcp};

const AGES: [usize; 4] = [80, 120, 160, 200];
const CELLS: usize = 512;

struct Action {
    name: String,
    at: usize,
    defer: bool,
    // Frozen before evaluation. Zero/one for a deterministic rule. The
    // randomized control uses a fractional probability per RTT group.
    rates: [u64; CELLS],
}

#[derive(Debug)]
struct Snapshot {
    age: usize,
    ms: usize,
    until: usize,
    srtt: usize,
    cell: usize,
}

#[derive(Default)]
pub struct Sender<'a> {
    active: bool,
    start: usize,
    una: u32,
    last_reverse: Option<usize>,
    open: usize,
    samples: Vec<Snapshot>,
    action: Option<&'a Action>,
    random: u64,
    want: bool,
    waiting: Option<usize>,
    requests: usize,
    copies: usize,
    cached: VecDeque<(u32, Vec<u8>)>,
    replay_at: Option<usize>,
    resumed: Option<usize>,
}

impl Sender<'_> {
    pub fn reverse_data(&mut self, ms: usize) {
        self.last_reverse = Some(ms);
    }

    // Only an outstanding flight can start a stall. A duplicate ACK, SACK,
    // timeout or retransmission never resets the cumulative ACK clock.
    fn clock(&mut self, ms: usize, una: u32, flight: usize) -> Option<usize> {
        if !self.active || self.una != una || flight == 0 {
            self.waiting = None;
            if self.copies > 0 {
                self.resumed.get_or_insert(ms);
            }
            for sample in &mut self.samples[self.open..] {
                sample.until = ms;
            }
            self.open = self.samples.len();
            self.active = flight > 0;
            self.start = ms;
            self.una = una;
            while self
                .cached
                .front()
                .is_some_and(|(end, _)| end.wrapping_sub(una) as i32 <= 0)
            {
                self.cached.pop_front();
            }
            return None;
        }
        let age = ms - self.start;
        AGES.contains(&age).then_some(age)
    }

    pub fn observe(&mut self, ms: usize, socket: &Socket) {
        let (una, flight, sacked) = socket.lab_ack();
        let age = self.clock(ms, una, flight);
        if self.waiting == Some(ms) {
            self.waiting = None;
            self.want = true;
            self.requests += 1;
        }
        let Some(age) = age else {
            return;
        };
        let info = socket.transport_info();
        let srtt = (info[1] as usize).div_ceil(1000);
        let rtt = [55, 100, 140].partition_point(|&x| x <= srtt);
        let reverse = match self.last_reverse {
            Some(t) if t > self.start => 0,
            Some(t) if self.start - t <= 10 => 1,
            Some(t) if self.start - t <= srtt => 2,
            _ => 3,
        };
        let segments = flight.div_ceil(info[3] as usize);
        let size = [4, 16, 64].partition_point(|&x| x < segments);
        let cell = rtt
            | usize::from(sacked != 0) << 2
            | reverse << 3
            | usize::from(socket.lab_timeouts() > 0) << 5
            | size << 6
            | usize::from(socket.lab_pending() > 0) << 8;
        if let Some(a) = self.action {
            if age == a.at && self.replay_at.is_none_or(|t| t == ms) {
                self.random = self.random.wrapping_add(0x9e3779b97f4a7c15);
                if mix(self.random) % 1_000_000 < a.rates[cell] {
                    if a.defer {
                        self.waiting = Some(ms + 2 * srtt.max(1));
                    } else {
                        self.want = true;
                        self.requests += 1;
                    }
                }
            }
        } else {
            self.samples.push(Snapshot {
                age,
                ms,
                until: 0,
                srtt,
                cell,
            });
        }
    }

    // Cache one copy of each packet extending the sequence frontier. The
    // lower layer only knows the outer IP packet and the current send UNA.
    pub fn remember(&mut self, ip: &[u8]) {
        if self.action.is_none() {
            return;
        }
        let t = tcp(ip);
        let end = t.seq.wrapping_add(t.payload.len() as u32);
        let high = self.cached.back().map_or(self.una, |x| x.0);
        if !t.payload.is_empty() && end.wrapping_sub(high) as i32 > 0 {
            self.cached.push_back((end, ip.to_vec()));
        }
    }

    // One unchanged datagram, through the same FIFO, no timer or cwnd edits.
    pub fn copy_head(&mut self) -> Option<Vec<u8>> {
        if !std::mem::take(&mut self.want) {
            return None;
        }
        let (end, ip) = self
            .cached
            .front()
            .expect("outstanding data must be cached");
        let t = tcp(ip);
        assert!(self.una.wrapping_sub(t.seq) < end.wrapping_sub(t.seq));
        self.copies += 1;
        Some(ip.clone())
    }
}

#[derive(Default)]
pub struct Lab<'a> {
    pub sender: Sender<'a>,
    pub dropped: usize,
    timeouts: Vec<usize>,
}

impl Lab<'_> {
    pub fn record(&mut self, ms: usize, total: usize) {
        if total != self.timeouts.len() {
            assert_eq!(total, self.timeouts.len() + 1);
            self.timeouts.push(ms);
        }
    }

    fn label(&self, s: &Snapshot) -> (usize, usize) {
        assert!(s.until > s.ms);
        let start = self.timeouts.partition_point(|&t| t <= s.ms);
        let end = self.timeouts.partition_point(|&t| t < s.until);
        let lead = if end > start {
            self.timeouts[start] - s.ms
        } else {
            0
        };
        (lead, end - start)
    }
}

// Re-run the original file from the start. Copy exactly once at one true
// opportunity, then compare against the *original* recovery deadline. Using
// the new ACK time here would confuse a shorter stall with an avoided RTO.
fn replay(case: Case, seed: u64, file: &[u8], original: &Lab<'_>, v: &Snapshot, defer: bool) {
    let rule = Action {
        name: "diagnostic".into(),
        at: v.age,
        defer,
        rates: [1_000_000; CELLS],
    };
    let mut lab = Lab::default();
    lab.sender.action = Some(&rule);
    lab.sender.replay_at = Some(v.ms);
    let result = simulate(
        case,
        seed,
        Policy::Fixed(super::STOCK),
        file,
        Some(&mut lab),
    );
    assert_eq!(lab.sender.copies, 1);
    let decision = v.ms + if defer { 2 * v.srtt.max(1) } else { 0 };
    assert_eq!(
        original
            .timeouts
            .iter()
            .take_while(|&&t| t <= decision)
            .collect::<Vec<_>>(),
        lab.timeouts
            .iter()
            .take_while(|&&t| t <= decision)
            .collect::<Vec<_>>()
    );
    let (_, left) = lab.label(v);
    let kind = if defer { "L" } else { "D" };
    println!(
        "{kind},{},{},{},{},{},{},{}",
        v.age,
        v.ms,
        lab.dropped,
        lab.sender.resumed.unwrap(),
        left,
        result.inner_rto,
        result.inner_retx
    );
}

fn actions(text: &str) -> Vec<Action> {
    text.lines()
        .map(|line| {
            let mut cols = line.split_whitespace();
            let name = cols.next().unwrap().to_owned();
            let defer = name.ends_with("_wait");
            let at = cols.next().unwrap().parse().unwrap();
            assert!(AGES.contains(&at));
            let rates: [u64; CELLS] = cols
                .map(|v| v.parse().unwrap())
                .collect::<Vec<_>>()
                .try_into()
                .unwrap();
            assert!(rates.iter().all(|&x| x <= 1_000_000));
            Action {
                name,
                at,
                rates,
                defer,
            }
        })
        .collect()
}

pub fn run(args: &[String]) {
    let replays = match args.get(4).map(String::as_str) {
        None => true,
        Some("--no-replay") => false,
        _ => panic!("unrecognized risk option"),
    };
    let case = Case::new(&args[0]);
    let seed = args[1].parse().unwrap();
    let file = contents(args[2].parse::<usize>().unwrap() * 1024);
    let rules = args
        .get(3)
        .map(|p| actions(&std::fs::read_to_string(p).unwrap()))
        .unwrap_or_default();
    for action in std::iter::once(None).chain(rules.iter().map(Some)) {
        let name = action.map_or("stock", |a| &a.name);
        let mut lab = Lab::default();
        lab.sender.action = action;
        lab.sender.random = mix(seed ^ 0xa8c6e513);
        let s = simulate(
            case,
            seed,
            Policy::Fixed(super::STOCK),
            &file,
            Some(&mut lab),
        );
        assert_eq!(s.inner_rto, lab.timeouts.len());
        assert_eq!(lab.sender.copies, lab.sender.requests);
        assert!(!lab.sender.active && lab.sender.cached.is_empty());
        println!(
            "S,{name},{},{},{},{},{},{},{},{},{},{},{}",
            file.len(),
            s.ms,
            s.wire,
            s.inner_retx,
            s.inner_rto,
            s.outer_retx,
            s.outer_rto,
            s.hol_ms,
            s.stall,
            lab.sender.copies,
            lab.dropped
        );
        if action.is_none() {
            for &t in &lab.timeouts {
                println!("T,{t}");
            }
            for v in &lab.sender.samples {
                let (lead, count) = lab.label(v);
                println!(
                    "E,{},{},{},{},{},{lead},{count}",
                    v.age, v.ms, v.until, v.srtt, v.cell
                );
                if replays && !rules.is_empty() && count > 0 {
                    replay(case, seed, &file, &lab, v, false);
                    if rules.iter().any(|a| a.defer) && v.age == 120 && lead > 2 * v.srtt.max(1) {
                        replay(case, seed, &file, &lab, v, true);
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn duplicate_ack_keeps_the_clock_and_idle_resets_it() {
        let mut s = Sender::default();
        assert_eq!(s.clock(1, 99, 0), None);
        assert_eq!(s.clock(81, 99, 4), None);
        assert_eq!(s.clock(100, 99, 8), None);
        assert_eq!(s.clock(161, 99, 8), Some(80));
        s.waiting = Some(201);
        assert_eq!(s.clock(201, 100, 7), None);
        assert_eq!(s.waiting, None);
        assert_eq!(s.clock(281, 107, 0), None);
        assert_eq!(s.clock(361, 107, 0), None);
    }

    #[test]
    fn exclude_past_same_tick_and_recovery_tick() {
        let lab = Lab {
            timeouts: vec![99, 100, 105, 110, 200],
            ..Lab::default()
        };
        let mut s = Snapshot {
            age: 80,
            ms: 100,
            until: 200,
            srtt: 40,
            cell: 1,
        };
        assert_eq!(lab.label(&s), (5, 2));
        s.ms = 110;
        assert_eq!(lab.label(&s), (0, 0));
    }

    #[test]
    fn pulse_warning_and_disabled_actions_are_passive() {
        let file = contents(4096 * 1024);
        let case = Case::new("pulse");
        let mut lab = Lab::default();
        let policy = Policy::Fixed(super::super::STOCK);
        let stock = simulate(case, 1, policy, &file, None);
        assert_eq!(stock, simulate(case, 1, policy, &file, Some(&mut lab)));
        assert_eq!(lab.timeouts, [1353]);
        assert!(
            lab.sender
                .samples
                .iter()
                .any(|s| s.age == 120 && lab.label(s).0 > 0)
        );
        let rule = Action {
            name: "off".into(),
            at: 120,
            defer: false,
            rates: [0; CELLS],
        };
        let mut off = Lab::default();
        off.sender.action = Some(&rule);
        assert_eq!(stock, simulate(case, 1, policy, &file, Some(&mut off)));
        assert_eq!(off.sender.copies, 0);
    }

    #[test]
    fn deferred_packet_stays_on_the_same_path() {
        let mut lab = Lab::default();
        let rule = Action {
            name: "all_wait".into(),
            at: 120,
            defer: true,
            rates: [1_000_000; CELLS],
        };
        lab.sender.action = Some(&rule);
        let stats = simulate(
            Case::new("pulse"),
            1,
            Policy::Fixed(super::super::STOCK),
            &contents(4096 * 1024),
            Some(&mut lab),
        );
        assert_eq!((lab.sender.copies, lab.dropped), (1, 1));
        assert_eq!(stats.first_inner_rto_ms, 1353);
    }
}
