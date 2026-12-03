// SPDX-License-Identifier: GPL-3.0-or-later
//! CPU/transport + actual native dispatch. No application startup or Session
//! scheduler is timed; the separate syscall-context ELF covers that boundary.
use std::{hint::black_box, time::Instant};
use trames_engine::{Cpu as _, SliceOutcome};
use trames_execution::Registers;
#[cfg(target_os = "macos")]
use trames_hvf::kernel::{Cpu, Engine};
#[cfg(target_os = "linux")]
use trames_kvm::kernel::{Cpu, Engine};
use trames_memory::{parallel::Registry, Memory, Permissions};
use trames_vulkan::{Backend, Context, Invocation};

fn wire(m: &mut Memory, address: u64, words: &[u64]) {
    for (i, word) in words.iter().enumerate() {
        m.write_array(address + i as u64 * 8, word.to_le_bytes())
            .unwrap();
    }
}
fn call(c: &Context, m: &mut Memory, op: u64, args: &[u64]) {
    wire(m, 0x2000, args);
    assert_eq!(
        c.invoke(m, op, 0x2000, args.len() as u64 * 8, None)
            .0
            .unwrap(),
        Invocation::Complete(0)
    );
}
fn physical(c: &Context, m: &mut Memory) -> (u64, u32) {
    call(c, m, 1, &[0x3000]);
    let instance = m.read_u64(0x3000).unwrap();
    m.write_array(0x3100, 1u32.to_le_bytes()).unwrap();
    call(c, m, 3, &[instance, 0x3100, 0x3000]);
    let physical = m.read_u64(0x3000).unwrap();
    call(c, m, 6, &[physical, 0x3100, 0x3200]);
    let families = u32::from_le_bytes(m.read_array(0x3100).unwrap());
    let family = (0..families)
        .find(|i| u32::from_le_bytes(m.read_array(0x3200 + u64::from(*i) * 24).unwrap()) & 2 != 0)
        .unwrap();
    (physical, family)
}
fn device(c: &Context, m: &mut Memory, physical: u64, family: u32) -> u64 {
    call(c, m, 8, &[physical, u64::from(family), 0x3000]);
    m.read_u64(0x3000).unwrap()
}
fn tape(c: &Context, m: &mut Memory, batch: usize) -> (u64, u64) {
    tape_shared(c, m, batch, None)
}
fn tape_shared(
    c: &Context,
    m: &mut Memory,
    batch: usize,
    shared: Option<(bool, u64, u32)>,
) -> (u64, u64) {
    let (is_device, id, family) = shared.unwrap_or_else(|| {
        let (p, f) = physical(c, m);
        (false, p, f)
    });
    let device = if is_device {
        id
    } else {
        device(c, m, id, family)
    };
    call(c, m, 34, &[device, u64::from(family), 2, 0x3000]);
    let pool = m.read_u64(0x3000).unwrap();
    call(c, m, 36, &[device, pool, 0x3000]);
    let cmd = m.read_u64(0x3000).unwrap();
    call(c, m, 38, &[device, cmd, 0]);
    let mut frames = Vec::new();
    for _ in 0..batch {
        frames.extend([75 | (3 << 16) | (7 << 32), device, cmd, 32]);
        for pair in [0f32, 0., 64., 64., 0., 1.].chunks_exact(2) {
            frames.push(u64::from(pair[0].to_bits()) | (u64::from(pair[1].to_bits()) << 32));
        }
    }
    wire(m, 0x10000, &frames);
    wire(m, 0x2000, &[device, cmd, 0x10000, frames.len() as u64]);
    (device, cmd)
}
fn main() {
    let args: Vec<_> = std::env::args().collect();
    let mode = args.get(1).map(String::as_str).unwrap_or("svc");
    let n: usize = args.get(2).map_or(10000, |v| v.parse().unwrap());
    let batch: usize = args.get(3).map_or(1, |v| v.parse().unwrap());
    assert!(n > 0 && batch > 0 && batch <= 1024);
    if matches!(
        mode,
        "context-shared" | "context-separate" | "context-devices" | "context-pools"
    ) {
        let threads: usize = args.get(4).map_or(1, |v| v.parse().unwrap());
        assert!((1..=4).contains(&threads));
        let contexts: Vec<_> = (0..threads).map(|_| Context::new(Backend::new())).collect();
        let shared = if matches!(mode, "context-devices" | "context-pools") {
            let mut m = Memory::default();
            m.map(0x2000, 0x30000, Permissions::RW).unwrap();
            let (physical, family) = physical(&contexts[0], &mut m);
            Some(if mode == "context-pools" {
                (true, device(&contexts[0], &mut m, physical, family), family)
            } else {
                (false, physical, family)
            })
        } else {
            None
        };
        let barrier = std::sync::Barrier::new(threads);
        let initialization = std::sync::Mutex::new(());
        std::thread::scope(|scope| {
            let mut jobs = Vec::new();
            for thread in 0..threads {
                let context = if mode != "context-separate" {
                    &contexts[0]
                } else {
                    &contexts[thread]
                };
                let barrier = &barrier;
                let initialization = &initialization;
                jobs.push(scope.spawn(move || {
                    let mut m = Memory::default();
                    m.map(0x2000, 0x30000, Permissions::RW).unwrap();
                    // Driver initialization is excluded and serialized only in
                    // this harness; timed independent command recording is not.
                    let (device, cmd) = {
                        let _guard = initialization.lock().unwrap();
                        tape_shared(context, &mut m, batch, shared)
                    };
                    let mut rows = Vec::new();
                    for sample in 0..6 {
                        barrier.wait();
                        let start = Instant::now();
                        for _ in 0..n {
                            assert_eq!(context.invoke(&mut m, 277, 0x2000, 32, None).0.unwrap(), Invocation::Complete(0));
                        }
                        let ns = start.elapsed().as_nanos();
                        rows.push(format!("{{\"mode\":\"{mode}\",\"threads\":{threads},\"thread\":{thread},\"sample\":{sample},\"calls\":{n},\"batch\":{batch},\"ns\":{ns}}}"));
                    }
                    barrier.wait();
                    call(context, &mut m, 39, &[device, cmd]);
                    rows
                }));
            }
            for job in jobs {
                for row in job.join().unwrap() {
                    println!("{row}");
                }
            }
        });
        return;
    }
    let native = matches!(mode, "hlt" | "metadata" | "tape");
    assert!(native || mode == "svc");
    let mut memory = Memory::default();
    memory.map(0x1000, 4096, Permissions::RW).unwrap();
    memory.map(0x2000, 0x30000, Permissions::RW).unwrap();
    let words = if native {
        // MOV arguments; BL exact five-word native stub; B loop.
        vec![
            0xaa1303e0,
            0xaa1403e1,
            0xaa1503e2,
            0x94000002,
            0x17fffffc,
            0xd28000d0,
            0xf2a00030,
            0xd2800031,
            trames_accel::native::INSTRUCTION,
            0xd65f03c0,
        ]
    } else {
        vec![0xd4000001, 0x17ffffff]
    };
    for (i, word) in words.iter().enumerate() {
        memory
            .write_array(0x1000 + i as u64 * 4, word.to_le_bytes())
            .unwrap();
    }
    memory.protect(0x1000, 4096, Permissions::RX).unwrap();
    let context = Context::new(Backend::new());
    let command = (mode == "tape").then(|| tape(&context, &mut memory, batch));
    let metadata = (mode == "metadata").then(|| {
        memory.write(0x3000, &[0xa5; 64]).unwrap();
        call(&context, &mut memory, 79, &[0x3000]);
        let expected = memory.read_array::<64>(0x3000).unwrap();
        assert_ne!(expected, [0xa5; 64]);
        expected
    });
    let mut cpu = Cpu::new(0x1000, 0x30000);
    cpu.set_vulkan_calls(native);
    cpu.set_x(8, 172);
    cpu.set_x(19, if mode == "tape" { 277 } else { 79 });
    cpu.set_x(20, 0x2000);
    cpu.set_x(21, if mode == "tape" { 32 } else { 8 });
    let mut engine = Engine::default();
    let mut registry = Registry::default();
    Cpu::prepare_hardware_memory(&mut memory, &mut registry).unwrap();
    let mut view = memory.parallel_view(&mut registry).unwrap();
    Cpu::prepare_hardware_view(&mut view);
    let mut auth = trames_accel::native::Registry::default();
    for sample in 0..6 {
        let mut yields = 0;
        let mut checksum = 0u64;
        Cpu::begin_execution(&mut engine).unwrap();
        let start = Instant::now();
        for _ in 0..n {
            loop {
                match cpu.run_parallel(&mut engine, &mut view, 1_048_576) {
                    SliceOutcome::Yield { .. } => {
                        yields += 1;
                        assert!(yields < n * 10 + 100);
                        Cpu::finish_execution(&mut engine);
                        Cpu::begin_execution(&mut engine).unwrap();
                    }
                    SliceOutcome::Syscall { .. } if !native => {
                        cpu.set_x(0, 42);
                        checksum = checksum.wrapping_add(black_box(cpu.x(0)));
                        break;
                    }
                    SliceOutcome::NativeCall {
                        pc,
                        module,
                        function,
                        ..
                    } if native => {
                        assert_eq!(
                            (pc, module, function),
                            (0x1020, trames_accel::native::VULKAN_PROFILE, 1)
                        );
                        auth.authorize_stateful(&view, pc, module, function)
                            .unwrap();
                        let value = if mode == "hlt" {
                            0
                        } else {
                            let Invocation::Complete(value) = context
                                .invoke(&mut view, cpu.x(0), cpu.x(1), cpu.x(2), None)
                                .0
                                .unwrap()
                            else {
                                panic!("unexpected async call")
                            };
                            value
                        };
                        assert_eq!(value, 0);
                        cpu.set_x(0, value);
                        cpu.set_x(1, 0);
                        cpu.set_pc(pc + 4);
                        checksum = checksum.wrapping_add(black_box(value));
                        break;
                    }
                    other => panic!("unexpected outcome at {:#x}: {other:?}", cpu.pc()),
                }
            }
        }
        Cpu::finish_execution(&mut engine);
        let ns = start.elapsed().as_nanos();
        assert_eq!(cpu.pc(), if native { 0x1024 } else { 0x1004 });
        println!("{{\"mode\":\"{mode}\",\"calls\":{n},\"batch\":{batch},\"sample\":{sample},\"ns\":{ns},\"yields\":{yields},\"checksum\":{checksum}}}");
    }
    drop(view);
    memory.commit_parallel().unwrap();
    if let Some(expected) = metadata {
        assert_eq!(memory.read_array::<64>(0x3000).unwrap(), expected);
    }
    if let Some((device, cmd)) = command {
        call(&context, &mut memory, 39, &[device, cmd]);
    }
    for (i, word) in words.iter().enumerate() {
        assert_eq!(
            memory.read_array::<4>(0x1000 + i as u64 * 4).unwrap(),
            word.to_le_bytes()
        );
    }
}
