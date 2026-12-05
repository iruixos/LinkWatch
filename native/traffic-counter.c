/* Linux passive IP byte counter. Its only IPC is a line of aggregate counters.
 * Open one protocol-zero socket, drop privileges, then bind to one adapter.
 * Cooked header snapshots omit MAC headers and all transport/payload bytes.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <ifaddrs.h>
#include <inttypes.h>
#include <linux/capability.h>
#include <linux/filter.h>
#include <linux/if_ether.h>
#include <linux/if_packet.h>
#include <net/if.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

enum { NO_INTERFACE = 20, NO_ACCESS, SETUP_FAILED, READ_FAILED };
enum { BLOCK_SIZE = 65536, BLOCK_COUNT = 32, FRAME_SIZE = 256 };
static const uint64_t SECOND = 1000000000ULL;

struct prefix {
    unsigned char address[16], mask[16], size;
};
struct nets {
    struct prefix *items;
    size_t count;
};
struct totals {
    uint64_t bytes[2][2]; /* [local/internet][RX/TX] */
    uint64_t dropped;
    uint64_t revision;
};

static uint64_t monotonic_ns(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t) < 0)
        exit(READ_FAILED);
    return (uint64_t)t.tv_sec * SECOND + t.tv_nsec;
}

static const unsigned char *ip_bytes(const struct sockaddr *sa)
{
    if (sa->sa_family == AF_INET)
        return (const unsigned char *)&((const struct sockaddr_in *)sa)->sin_addr;
    return (const unsigned char *)&((const struct sockaddr_in6 *)sa)->sin6_addr;
}

static int add_prefix(struct nets *nets, const struct sockaddr *addr, const struct sockaddr *mask)
{
    struct prefix new = { .size = addr->sa_family == AF_INET ? 4 : 16 };
    for (unsigned i = 0; i < new.size; i++) {
        new.mask[i] = mask ? ip_bytes(mask)[i] : 255;
        new.address[i] = ip_bytes(addr)[i] & new.mask[i];
    }
    /* An interface's default /0 route does not imply that every peer is local. */
    if (!memcmp(new.mask, (unsigned char[16]){0}, new.size))
        return 0;
    for (size_t i = 0; i < nets->count; i++)
        if (!memcmp(&nets->items[i], &new, sizeof(new)))
            return 0;
    struct prefix *more = reallocarray(nets->items, nets->count + 1, sizeof(new));
    if (!more)
        return -1;
    nets->items = more;
    nets->items[nets->count++] = new;
    return 0;
}

static int compare_prefix(const void *left, const void *right)
{
    return memcmp(left, right, sizeof(struct prefix));
}

static int update_nets(const char *iface, struct nets *active, uint64_t *revision)
{
    struct ifaddrs *addresses = NULL;
    if (getifaddrs(&addresses) < 0)
        return -1;
    struct nets next = {0};
    int result = -1;
    for (struct ifaddrs *a = addresses; a; a = a->ifa_next) {
        if (!a->ifa_addr || strcmp(iface, a->ifa_name))
            continue;
        int family = a->ifa_addr->sa_family;
        if (family != AF_INET && family != AF_INET6)
            continue;
        const struct sockaddr *mask = a->ifa_netmask;
        if (mask && mask->sa_family != family)
            mask = NULL;
        if (add_prefix(&next, a->ifa_addr, mask) < 0)
            goto done;
        if ((a->ifa_flags & IFF_POINTOPOINT) && a->ifa_dstaddr &&
            a->ifa_dstaddr->sa_family == family && add_prefix(&next, a->ifa_dstaddr, NULL) < 0)
            goto done;
    }
    if (next.count > 1)
        qsort(next.items, next.count, sizeof(*next.items), compare_prefix);
    if (next.count != active->count ||
        (next.count && memcmp(next.items, active->items, next.count * sizeof(*next.items)))) {
        free(active->items);
        *active = next;
        next.items = NULL;
        ++*revision;
    }
    result = 0;
done:
    free(next.items);
    freeifaddrs(addresses);
    return result;
}

static int local_peer(const unsigned char *a, unsigned size, const struct nets *nets)
{
    if (size == 4) {
        if (a[0] == 10 || a[0] == 127 || (a[0] == 172 && (a[1] & 240) == 16) ||
            (a[0] == 192 && a[1] == 168) || (a[0] == 169 && a[1] == 254) ||
            (a[0] == 100 && (a[1] & 192) == 64) ||
            (a[0] & 240) == 224 || !memcmp(a, "\377\377\377\377", 4) ||
            !memcmp(a, (unsigned char[4]){0}, 4))
            return 1;
    } else if ((a[0] & 254) == 252 || (a[0] == 254 && (a[1] & 192) == 128) ||
               a[0] == 255 || (!memcmp(a, (unsigned char[15]){0}, 15) && a[15] <= 1)) {
        return 1;
    }
    for (size_t i = 0; i < nets->count; i++) {
        const struct prefix *p = &nets->items[i];
        if (p->size != size)
            continue;
        unsigned j = 0;
        while (j < size && (a[j] & p->mask[j]) == p->address[j])
            j++;
        if (j == size)
            return 1;
    }
    return 0;
}

/* Return only the 20/40 bytes containing IP addresses, plus any VLAN tags
 * preceding the IP header. Accelerated tags are stripped by the kernel.
 * A software-tagged outgoing skb may keep its outer VLAN protocol after
 * SOCK_DGRAM has pulled its data pointer past all link headers. Received
 * frames can still contain an inline tag (e.g. after QinQ decapsulation).
 */
static struct sock_filter header_filter[] = {
    BPF_STMT(BPF_LD | BPF_W | BPF_ABS, SKF_AD_OFF + SKF_AD_PROTOCOL),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_IP, 4, 0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_IPV6, 4, 0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_8021Q, 4, 0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_8021AD, 3, 0),
    BPF_STMT(BPF_RET | BPF_K, 0),
    BPF_STMT(BPF_RET | BPF_K, 20),
    BPF_STMT(BPF_RET | BPF_K, 40),

    /* Tagged skb. Outgoing cooked packets start with their IP header. */
    BPF_STMT(BPF_LD | BPF_W | BPF_ABS, SKF_AD_OFF + SKF_AD_PKTTYPE),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, PACKET_OUTGOING, 14, 0),
    BPF_STMT(BPF_LD | BPF_H | BPF_ABS, 2),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_IP, 4, 0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_IPV6, 4, 0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_8021Q, 4, 0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_8021AD, 3, 0),
    BPF_STMT(BPF_JMP | BPF_JA, 8),
    BPF_STMT(BPF_RET | BPF_K, 24),
    BPF_STMT(BPF_RET | BPF_K, 44),

    /* A second inline tag precedes the network header. */
    BPF_STMT(BPF_LD | BPF_H | BPF_ABS, 6),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_IP, 2, 0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, ETH_P_IPV6, 2, 0),
    BPF_STMT(BPF_RET | BPF_K, 0),
    BPF_STMT(BPF_RET | BPF_K, 28),
    BPF_STMT(BPF_RET | BPF_K, 48),

    /* Outer VLAN metadata and a stripped network header at offset zero. */
    BPF_STMT(BPF_LD | BPF_B | BPF_ABS, 0),
    BPF_STMT(BPF_ALU | BPF_AND | BPF_K, 0xf0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 0x40, 2, 0),
    BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 0x60, 2, 0),
    BPF_STMT(BPF_RET | BPF_K, 0),
    BPF_STMT(BPF_RET | BPF_K, 20),
    BPF_STMT(BPF_RET | BPF_K, 40)
};

static int install_filter(int fd)
{
    struct sock_fprog prog = {
        .len = sizeof(header_filter) / sizeof(*header_filter), .filter = header_filter
    };
    return setsockopt(fd, SOL_SOCKET, SO_ATTACH_FILTER, &prog, sizeof(prog));
}

static void count_packet(const unsigned char *data, unsigned snap, unsigned bytes,
                         unsigned proto, int outgoing, const struct nets *nets, struct totals *t)
{
    /* On modern Linux sockaddr_ll already names the inner protocol, including
     * when the bytes still have an inline tag. The filter selected the exact
     * header length, so its snap length identifies zero, one or two tags.
     */
    unsigned tags = 0;
    if (snap == 24 || snap == 44)
        tags = 4;
    else if (snap == 28 || snap == 48)
        tags = 8;
    if (tags) {
        unsigned inner = (unsigned)data[tags - 2] << 8 | data[tags - 1];
        if (bytes < snap || (proto != inner && proto != ETH_P_8021Q && proto != ETH_P_8021AD))
            return;
        proto = inner;
        data += tags;
        snap -= tags;
        bytes -= tags;
    } else if ((proto == ETH_P_8021Q || proto == ETH_P_8021AD) && snap) {
        proto = data[0] >> 4 == 6 ? ETH_P_IPV6 : ETH_P_IP;
    }
    unsigned size;
    unsigned declared;
    const unsigned char *peer;
    if (proto == ETH_P_IP && snap >= 20 && data[0] >> 4 == 4 && (data[0] & 15) >= 5) {
        size = 4;
        peer = data + (outgoing ? 16 : 12);
        declared = (unsigned)data[2] << 8 | data[3];
    } else if (proto == ETH_P_IPV6 && snap >= 40 && data[0] >> 4 == 6) {
        size = 16;
        peer = data + (outgoing ? 24 : 8);
        unsigned payload = (unsigned)data[4] << 8 | data[5];
        /* Zero can denote a jumbogram or an offloaded socket buffer. */
        declared = payload ? 40 + payload : 0;
    } else {
        return;
    }
    if (declared && declared < bytes && bytes <= ETH_ZLEN - ETH_HLEN)
        bytes = declared; /* Exclude trailing link-layer padding. */
    t->bytes[!local_peer(peer, size, nets)][outgoing] += bytes;
}

static int drain_block(unsigned char *base, const struct nets *nets, struct totals *t)
{
    struct tpacket_block_desc *block = (struct tpacket_block_desc *)base;
    struct tpacket_hdr_v1 *head = &block->hdr.bh1;
    if (!(__atomic_load_n(&head->block_status, __ATOMIC_ACQUIRE) & TP_STATUS_USER))
        return 0;
    unsigned offset = head->offset_to_first_pkt;
    for (unsigned i = 0; i < head->num_pkts; i++) {
        if (offset > BLOCK_SIZE - TPACKET3_HDRLEN)
            return -1;
        struct tpacket3_hdr *h = (struct tpacket3_hdr *)(base + offset);
        struct sockaddr_ll *addr = (struct sockaddr_ll *)((unsigned char *)h +
                                    TPACKET_ALIGN(sizeof(*h)));
        if (h->tp_net > BLOCK_SIZE - offset || h->tp_snaplen > BLOCK_SIZE - offset - h->tp_net)
            return -1;
        count_packet((unsigned char *)h + h->tp_net, h->tp_snaplen, h->tp_len,
                     ntohs(addr->sll_protocol), addr->sll_pkttype == PACKET_OUTGOING, nets, t);
        if (i + 1 < head->num_pkts && (!h->tp_next_offset || h->tp_next_offset > BLOCK_SIZE - offset))
            return -1;
        offset += h->tp_next_offset;
    }
    __atomic_store_n(&head->block_status, TP_STATUS_KERNEL, __ATOMIC_RELEASE);
    return 1;
}

static int stream(int fd, unsigned char *ring, const char *iface, unsigned index)
{
    struct nets nets = {0};
    struct totals t = {0};
    unsigned block = 0;
    uint64_t next_network = 0, next_report = 0;
    struct pollfd pollfd = { .fd = fd, .events = POLLIN };
    for (;;) {
        uint64_t now = monotonic_ns();
        if (now >= next_network) {
            if (if_nametoindex(iface) != index || update_nets(iface, &nets, &t.revision) < 0)
                return NO_INTERFACE;
            next_network = now + 5 * SECOND;
        }
        int ready = drain_block(ring + block * BLOCK_SIZE, &nets, &t);
        if (ready < 0)
            return READ_FAILED;
        if (ready)
            block = (block + 1) % BLOCK_COUNT;
        if (now >= next_report) {
            struct tpacket_stats_v3 stats;
            socklen_t n = sizeof(stats);
            if (getsockopt(fd, SOL_PACKET, PACKET_STATISTICS, &stats, &n) < 0)
                return READ_FAILED;
            t.dropped += stats.tp_drops;
            printf("%" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 "\n",
                   now, t.bytes[0][0], t.bytes[0][1], t.bytes[1][0], t.bytes[1][1], t.dropped, t.revision);
            if (fflush(stdout) != 0)
                return READ_FAILED;
            next_report = now + SECOND / 2;
        }
        if (!ready) {
            int ms = (int)((next_report - now + 999999) / 1000000);
            if (poll(&pollfd, 1, ms) < 0 && errno != EINTR)
                return READ_FAILED;
            if (pollfd.revents & (POLLHUP | POLLERR | POLLNVAL))
                return READ_FAILED;
        }
    }
}

int main(int argc, char **argv)
{
    if (argc != 2 || !argv[1][0] || strlen(argv[1]) >= IFNAMSIZ)
        return NO_INTERFACE;
    if (getuid() == 0 || geteuid() != getuid() ||
        prctl(PR_SET_NO_NEW_PRIVS, 1L, 0L, 0L, 0L) < 0 ||
        prctl(PR_SET_DUMPABLE, 0L, 0L, 0L, 0L) < 0)
        return NO_ACCESS;
    int fd = socket(AF_PACKET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return errno == EPERM || errno == EACCES ? NO_ACCESS : SETUP_FAILED;
    struct __user_cap_header_struct caps = { .version = _LINUX_CAPABILITY_VERSION_3 };
    struct __user_cap_data_struct empty[2] = {{0}};
    if (syscall(SYS_capset, &caps, empty) < 0 || prctl(PR_SET_DUMPABLE, 0L, 0L, 0L, 0L) < 0)
        return NO_ACCESS;
    unsigned index = if_nametoindex(argv[1]);
    if (!index)
        return NO_INTERFACE;
    struct tpacket_req3 req = { .tp_block_size = BLOCK_SIZE, .tp_block_nr = BLOCK_COUNT,
        .tp_frame_size = FRAME_SIZE, .tp_frame_nr = BLOCK_SIZE * BLOCK_COUNT / FRAME_SIZE,
        .tp_retire_blk_tov = 40 };
    int version = TPACKET_V3;
    if (install_filter(fd) < 0 ||
        setsockopt(fd, SOL_PACKET, PACKET_VERSION, &version, sizeof(version)) < 0 ||
        setsockopt(fd, SOL_PACKET, PACKET_RX_RING, &req, sizeof(req)) < 0)
        return SETUP_FAILED;
    size_t bytes = BLOCK_COUNT * BLOCK_SIZE;
    unsigned char *ring = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (ring == MAP_FAILED)
        return SETUP_FAILED;
    struct sockaddr_ll addr = { .sll_family = AF_PACKET, .sll_protocol = htons(ETH_P_ALL),
                                .sll_ifindex = (int)index };
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0)
        return NO_INTERFACE;
    return stream(fd, ring, argv[1], index);
}
