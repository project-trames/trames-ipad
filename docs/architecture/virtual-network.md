# Userspace virtual IP fabric

> The default CLI/iPad session uses [direct native networking](direct-network.md).
> `--virtual-network` selects the packet fabric explicitly. The Linux
> [network namespace implementation](container-network-design.md) uses the
> same stack for private interfaces and container traffic.

Each environment has an IP stack and independent service ports. A trusted
gateway bridges external TCP/UDP to supported native nonblocking sockets.
The host needs no virtual interface, route changes, VPN entitlement or raw socket.

~~~mermaid
flowchart LR
    A["Environment 2: 10.0.0.2 / fd00::2"] --> P["Bounded IP packet fabric"]
    B["Environment 3: 10.0.0.3 / fd00::3"] --> P
    P --> A
    P --> B
    P --> G["Gateway: 10.0.0.1 / fd00::1"]
    G --> D["Internal DNS / bounded system resolver"]
    G --> N["Nonblocking native TCP / UDP"]
    N --> H["Host network policy and OS"]
~~~

## Addresses and ownership

| Endpoint | Addresses |
| --- | --- |
| Gateway and DNS | 10.0.0.1, fd00::1; DNS UDP/TCP port 53 |
| Environment ID 2–254 | 10.0.0.ID, fd00::ID (IPv6 ID is the numeric value) |
| Private loopback in each environment | 127.0.0.1, ::1 |
| Logical interfaces | lo (index 1), eth0 (index 2), MTU 1500 |

Each fabric has its own environment IDs and bindings. Environments can
communicate through a shared fabric or a configured private Ethernet link.
Binding an unassigned unicast address normally returns EADDRNOTAVAIL.
A virtual bind alone opens no native listener. Overlapping binds take account
of the address family, device, peer, socket state, SO_REUSEADDR and SO_REUSEPORT.
A fresh TCP SYN may replace a TIME_WAIT entry after listener admission.

Off denies sockets and ingress. Loopback allows the environment's loopback and
own assigned addresses and denies peers and the gateway. Outbound and Full
allow virtual peers and ordinary unicast gateway egress. Both can listen on
their own or wildcard virtual addresses. Publishing a host port is an explicit
operation. Virtual IPv6 TCP and UDP sockets support mapped IPv4 addresses
by default. Set IPV6_V6ONLY before binding to restrict a socket to IPv6.

The library creates a Fabric with a fallible entropy check, then
Network::virtual_network(&fabric, id, mode) or
Vfs::configure_virtual_network(&fabric, id, mode). Fork/dup share the namespace,
sockets and open descriptions. A monotonic internal generation key protects
teardown and late work when an environment ID is reused. Socket metadata uses
weak references; it does not keep a dead session alive. Network::finish and
Vfs::finish_network end the namespace explicitly. Session-root exit invokes this
and cancels its native flows. Retaining a faulted Runtime requires the embedder
to end or drop its session, as with the native backend.

## Packets, transport and limits

[trames-tcpip](../../runtime/vendor/trames-tcpip) supplies the IP interface,
TCP sequencing, windows, retransmission, handshake and close, UDP datagrams,
ICMP, raw IP and checksums. Each node has its own address list, socket
table and packet port. The caller seeds initial sequences and ephemeral port
selection from host entropy. The library has no dependency on host sockets.

The [Runtime packet path](../../runtime/docs/architecture/packet-networking.md)
routes whole datagrams through policy and NAT before link fragmentation.
The [migration report](../../runtime/docs/validation/trames-tcpip-20261226.md)
covers packet traces, socket compatibility and throughput.
Reassembly accepts out-of-order spans and rejects overlapping sets. Each
family has a 4 MiB retention budget per cache. IPv4 entries expire after
30 seconds and IPv6 follows the namespace timeout. IPv4 UDP can carry
65,507 bytes and IPv6 UDP can carry 65,527 bytes without jumbograms.

Socket buffers can be resized. A UDP queue accounts for bytes and message
descriptors separately, including zero-byte messages. An empty receive queue
can take one datagram larger than its byte budget. The full payload counts
until the reader consumes it. Shrinking below occupancy preserves unread
data. TCP preserves receive credit already advertised to its peer. A full
nonblocking writer can advance pending protocol work before returning EAGAIN.

The scheduler combines protocol deadlines with native readiness. Only dirty
nodes, pending input and due timers need protocol polling. Native POLLOUT
is requested only for a pending connect or queued writes. Full receive
buffers stop native read interest. Closing a socket can retain its TCP handle
for up to 30 seconds to drain queued bytes and FIN. Explicit
namespace finish resets connections and releases native flows. TCP handshake
timeout is 60 seconds; established internal connections have no arbitrary idle
timeout. Gateway TCP flows remain live while a guest socket owns them, including
while receive-window backpressure pauses bridged IO. Ownerless flows expire
after 30 seconds without bridged IO; UDP flows expire after 60 seconds.
Configurable platform policy remains future work. Unsupported Linux timeout options still
return EOPNOTSUPP.

The gateway regression fills both guest receive and gateway send buffers with a
real native TCP stream, ages only the sweep timestamp by 121 seconds, then
verifies all bytes, a final tail and EOF. Dropping the final socket still lets
the orphan sweep release the flow. This replaces the former 120-second expiry
of live streams, which could abort an idle or slow consumer.

## Native gateway and DNS

A new external TCP SYN is held until the native nonblocking connect succeeds.
The gateway then creates a transparent stack endpoint with the logical remote
IP/port. Native failures produce a checked RST and the translated guest errno,
so EINPROGRESS/SO_ERROR/blocking connect remain meaningful. Both directions
respect short transfers and bounded capacity. Native EOF sends FIN; guest FIN
shuts down native writes after queued guest data is delivered. Valid stack resets
are translated after trames-tcpip checks their sequence. Out-of-window resets
cannot turn normal EOF into ECONNRESET.

UDP is reassembled before native forwarding. A connected native flow per
namespace/source/destination tuple preserves reply ownership. Replies re-enter
the gateway stack and fragment when needed. A bounded pending datagram can be
retained on EAGAIN; UDP can otherwise drop under congestion. The fabric reserves
10.0.0.0/24 and fd00::/64, including absent IDs, so absent virtual peers never
fall through to similarly addressed native services.

DNS implements bounded A/AAAA queries over UDP and TCP, including length-framed
TCP and truncated UDP replies. env2.trames, env3.trames etc resolve registered
environments; gateway.trames resolves the gateway; localhost resolves private
loopback; other .trames names return NXDOMAIN. Other names use the system
resolver via an owned request. The endpoint cancels outstanding requests at
teardown. Late completions are checked against their original request tokens.

ICMP echo operates inside the fabric and at the gateway. The guest API supports
SOCK_DGRAM/IPPROTO_ICMP or ICMPV6 and bounded guest SOCK_RAW ICMP packets, including
the raw ABI used by Alpine BusyBox ping. For external echo, the gateway accepts
8–1,400 byte ICMP messages and uses native unprivileged datagram sockets.
Echo flows expire after 60 idle seconds or on loss of their owner. Replies
retain guest identifiers and logical remote addresses. Host permission and
routing errors propagate to the caller. Physical iPad behavior still needs
device acceptance. AF_PACKET traffic stays within virtual interfaces.

The Linux control plane exposes guest interfaces, routes and statistics
through ioctls, NETLINK_ROUTE and proc/sys views. See the
[packet networking scope](../../runtime/docs/architecture/packet-networking.md)
for veth, bridge, VLAN, TUN/TAP, packet sockets, multicast and link operations.

HTTP/TLS stays end-to-end in the guest. The gateway neither terminates TLS nor
rewrites certificates or application requests. It opens no route unavailable to
the host and inherits no proxy credentials. Host routing, app sandbox and local
network consent still apply. Native SSH is the separate M4 transport.

## CLI

~~~sh
# A previously initialized Alpine store; enter the private network as env2.
target/release/trames-run --storage target/alpine --virtual-network 2 --guest --max-instructions 100000000 /bin/sh
~~~

The CLI creates a single environment per invocation. The library shared-Fabric
API provides multiple simultaneous network namespaces; interoperation is tested
at the socket layer. Concurrent UI/session scheduling across separate interpreter
Runtime instances belongs to the later frontend work. If /etc/resolv.conf is absent,
virtual mode creates it with nameserver 10.0.0.1; existing explicit configuration
is preserved. The default CLI backend remains the existing native backend.

Trusted --host-map VIRTUAL_IP=HOST_IP (at most 16 entries per fabric) explicitly
maps a logical external IP to a native service for integration tests or an
embedder's authorized forwarding. It is unavailable to guest syscalls, cannot
map a reserved/private/loopback virtual IP, and is the only way these fixtures
reach native loopback. No implicit mapping exposes host localhost.

See [validation](../validation/virtual-network.md) and
[ADR-006](../decisions/ADR-006-userspace-network.md). This is a userspace IP stack
with the stated socket subset, not a full Linux kernel networking subsystem or
an iPad device validation.
