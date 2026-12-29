"""Compile an isolated packet lab from the project's committed stack, offline."""
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
OUT = ROOT / "target/tcp-in-tcp-packets"
RUNTIME = "5cc321619e6c029e356b7ef18a6b78caa4ae37a9"
TCPIP = "vendor/trames-tcpip"


def edit(path, old, new):
    src = path.read_text()
    if src.count(old) != 1:
        raise RuntimeError(f"unexpected source at {path} for {old!r}")
    path.write_text(src.replace(old, new))


def instrument(tcp):
    # Keep a distinct branch for the unchanged stock reduction. Only an
    # experimental forward sender can opt in. Timeout and ECN stay untouched.
    cc = tcp / "congestion.rs"
    edit(cc, "pub(super) struct Path {", """pub(super) struct Path {
    pub lab_rate: Option<u64>,
    pub lab_beta: u64,
    pub lab_losses: usize,
    pub lab_timeouts: usize,""")
    edit(cc, "cwnd: 14600,", """cwnd: 14600,
            lab_rate: None, lab_beta: 7000, lab_losses: 0, lab_timeouts: 0,""")
    edit(cc, "let timeout = event == CongestionEvent::Timeout;", """
        self.lab_losses += usize::from(event == CongestionEvent::Loss);
        self.lab_timeouts += usize::from(event == CongestionEvent::Timeout);
        let timeout = event == CongestionEvent::Timeout;""")
    edit(cc, "flight / 2\n        } else {", """flight / 2
        } else if event == CongestionEvent::Loss && self.lab_beta != 7000 {
            (flight as u64 * self.lab_beta / 10000) as usize
        } else {""")
    # Apply a cap without resetting the original pacer or deleting its debt.
    edit(tcp / "pacing.rs", "pub fn pacing_rate(&self) -> Option<u64> {", """
    pub fn pacing_rate(&self) -> Option<u64> {
        let rate = self.lab_stock_rate();
        match self.path.lab_rate {
            Some(cap) => Some(rate.map_or(cap, |r| cap.min(r))),
            None => rate,
        }
    }
    fn lab_stock_rate(&self) -> Option<u64> {""")
    edit(tcp / "receive.rs", "impl Receive {", """impl Receive {
    pub fn lab_gap(&self) -> bool { !self.gaps.is_empty() }""")
    with (tcp / "mod.rs").open("a") as f:
        f.write("""
impl Socket {
    pub fn lab_rate(&mut self, cap: u64) { self.path.lab_rate = Some(cap); }
    pub fn lab_beta(&mut self, beta: u64) {
        assert!((7000..=8333).contains(&beta));
        self.path.lab_beta = beta;
    }
    pub fn lab_losses(&self) -> usize { self.path.lab_losses }
    pub fn lab_timeouts(&self) -> usize { self.path.lab_timeouts }
    pub fn lab_gap(&self) -> bool { self.rx.lab_gap() }
    pub fn lab_pending(&self) -> usize { self.tx.pending() }
    pub fn lab_ack(&self) -> (u32, usize, usize) {
        (self.tx.una, self.tx.flight, self.tx.scoreboard.sacked)
    }
}
""")


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    archive = subprocess.check_output([
        "git", "-C", ROOT / "runtime", "archive", f"{RUNTIME}:{TCPIP}",
        "crates/trames-tcpip-wire/src", "crates/trames-tcpip-core/src",
    ])
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        subprocess.run(["tar", "-xf", "-", "-C", tmp], input=archive, check=True)
        src = Path(tmp) / "crates"
        core = src / "trames-tcpip-core/src"
        instrument(core / "socket/tcp")
        flags = ["rustc", "--edition=2024", "-O", "-C", "overflow-checks=on",
                 "-L", f"dependency={tmp}"]
        wire = Path(tmp) / "libtrames_tcpip_wire.rlib"
        stack = Path(tmp) / "libtrames_tcpip_core.rlib"
        subprocess.run(flags + ["--crate-type=rlib", "--crate-name=trames_tcpip_wire",
                                src / "trames-tcpip-wire/src/lib.rs", "-o", wire], check=True)
        subprocess.run(flags + ["--crate-type=rlib", "--crate-name=trames_tcpip_core",
                                core / "lib.rs", "--extern", f"trames_tcpip_wire={wire}",
                                "-o", stack], check=True)
        exe = flags + [HERE / "main.rs", "--extern", f"trames_tcpip_core={stack}"]
        subprocess.run(exe + ["--test", "-o", OUT / "tests"], check=True)
        subprocess.run([OUT / "tests"], check=True)
        subprocess.run(exe + ["-o", OUT / "tunnel"], check=True)


if __name__ == "__main__":
    build()
