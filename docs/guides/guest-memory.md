# Guest Memory Configuration

Guest memory in Trames is **demand-backed**: virtual reservations (such as `PROT_NONE` arenas used by modern runtimes like Node.js or LLVM) do not consume RAM until pages are actually given read/write access and touched.

---

## Configuring Memory on iPad

Memory is configured **per environment** rather than globally:

1. Open **+ → Linux Environments → `<environment>` → Configuration**.
2. Keep **Memory** set to **`auto`** (recommended default) to use host-managed accounting without preallocating a fixed pool, or specify an explicit limit in the environment's TOML profile.
3. Tap **Save Configuration** and restart the environment for changes to take effect.

> **Important**: Guest memory limits cap committed guest pages—they do not reserve physical RAM from iPadOS or cap total app RSS (which also includes the interpreter cache, VFS metadata, and native libraries). Raising a limit does not increase the memory ceiling iPadOS enforces for the app.

---

## Configuring Memory via CLI (`trames-run`)

Without budget arguments, the CLI uses host-managed memory. Specify either
budget independently or supply both. A total budget also bounds each process.
A process-only budget leaves aggregate memory under host management.

```sh
trames-run --storage ./store --memory-budget 3GiB \
  --process-memory-budget 1GiB --guest /bin/ash
```

- Budgets must be positive multiples of 4 KiB.
- Per-process budget cannot exceed the aggregate session budget.
- Threads sharing an address space through `CLONE_VM` are accounted once. After `fork`, each independent address space is accounted conservatively.
- `/proc/meminfo` and `sysinfo` use live system memory reports unless an explicit aggregate budget applies. The default address-space resource limit is unlimited. The selected guest ABI still bounds valid virtual addresses.
- Physical iOS devices also apply the existing safety cap based on the app’s remaining allowance at startup. Other platforms can enforce their own OS and container limits.
