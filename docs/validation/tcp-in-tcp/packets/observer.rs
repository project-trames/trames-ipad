//! Same discounted likelihoods and backpressure guard as ../model.py.
//! The only network signal is the forward outer sender's own smoothed RTT.
use trames_tcpip_core::socket::tcp::Socket;

const SLOT_MS: usize = 40;
const SLOT_BYTES: f64 = 60_000.0; // fixed 12 Mbit/s reference, not a link query
pub const STOCK: u64 = 7000;
pub const MILD: u64 = 8333;

#[derive(Clone, Copy, Default)]
struct Sample {
    write: f64,
    full: bool,
    local: f64,
    network: f64,
}

#[derive(Default)]
pub struct Observer {
    base: u32,
    history: [Sample; 4],
    samples: usize,
    scores: [f64; 12],
    admitted: usize,
    blocked: bool,
}

impl Observer {
    pub fn start(&mut self, tcp: &Socket) {
        self.base = tcp.transport_info()[1];
        assert!(self.base > 0);
    }

    pub fn strength(&self) -> f64 {
        0.9 - 0.4 * self.p()
    }

    // Same proportional rate bound as the fluid model. Keep at least one
    // MSS per slot for liveness, even after a large delay excursion.
    pub fn limit(&self, k: f64, mss: usize) -> u64 {
        let units = 1.0 - k * (self.history[0].network - 0.30);
        let bytes = (units * SLOT_BYTES).max(mss as f64);
        (bytes * 1000.0 / SLOT_MS as f64).round() as u64
    }

    pub fn beta(&self) -> u64 {
        // Preserve the old relative strength k / 0.9 in the loss reduction.
        (10000.0 - 3000.0 * self.strength() / 0.9).round() as u64
    }

    pub fn p(&self) -> f64 {
        let offset = self.scores.iter().copied().fold(0.0, f64::max);
        let weight = |slice: &[f64]| slice.iter().map(|x| (x - offset).exp()).sum::<f64>() / 6.0;
        let both = 0.1 * weight(&self.scores[6..]);
        both / (0.5 * (-offset).exp() + 0.4 * weight(&self.scores[..6]) + both)
    }

    pub fn tick(&mut self, ms: usize, tcp: &Socket, written: usize, full: bool) {
        self.admitted += written;
        self.blocked |= full;
        if !(ms + 1).is_multiple_of(SLOT_MS) {
            return;
        }
        let srtt = tcp.transport_info()[1];
        self.base = self.base.min(srtt);
        self.update(Sample {
            write: self.admitted as f64 / SLOT_BYTES,
            full: self.blocked,
            local: tcp.lab_pending() as f64 / SLOT_BYTES,
            network: (srtt - self.base) as f64 / (1000 * SLOT_MS) as f64,
        });
        self.blocked = false;
        self.admitted = 0;
    }

    fn update(&mut self, sample: Sample) {
        self.history.rotate_right(1);
        self.history[0] = sample;
        self.samples += 1;
        let valid = self.samples >= 4 && !sample.full && !self.history[1].full;
        let delta = sample.write - self.history[1].write;
        for (j, score) in self.scores.iter_mut().enumerate() {
            *score *= 0.98;
            if valid {
                let h = if j % 6 < 3 { 0.25 } else { 0.5 };
                let lag = j % 3;
                let (a, b) = (self.history[lag + 1], self.history[lag]);
                let net = if j >= 6 { b.network - a.network } else { 0.0 };
                let mu = -h * (b.local - a.local + net);
                *score += mu * (delta - 0.5 * mu) / 0.06_f64.powi(2);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn model_rate_and_progress_floor() {
        let mut obs = Observer::default();
        obs.update(Sample {
            network: 0.8,
            ..Sample::default()
        });
        assert_eq!(obs.limit(0.9, 1448), 825000);
        assert_eq!(obs.limit(0.5, 1448), 1125000);
        obs.update(Sample {
            network: 1.5,
            ..Sample::default()
        });
        assert_eq!(obs.limit(0.9, 1448), 36200);
    }

    #[test]
    fn matches_the_python_observer_across_full_writes() {
        let mut obs = Observer::default();
        assert_eq!(obs.beta(), 7133);
        // model.Observer(0.98), same eleven observations.
        let reference = [
            0.1,
            0.1,
            0.1,
            0.09036010127343713,
            0.1562691639258708,
            0.15524046023946309,
            0.15418885900806342,
            0.3541847557073284,
            0.8836274720067846,
            0.8532378721907808,
            0.8548620463966423,
        ];
        for (i, expected) in reference.into_iter().enumerate() {
            obs.update(Sample {
                write: 0.65 - (i % 4) as f64 * 0.05,
                full: i == 5,
                local: 0.1 * (i % 3) as f64,
                network: 0.2 * (i % 4) as f64,
            });
            assert!((obs.p() - expected).abs() < 1e-12);
        }
    }
}
