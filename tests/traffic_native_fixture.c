/* Run the native filter and classifier against deterministic, memory-only
 * packet headers. No AF_PACKET access or traffic generation is required.
 */
#define main counter_main
#include "../native/traffic-counter.c"
#undef main
#include <assert.h>

static unsigned snapshot(unsigned proto, unsigned direction, unsigned char *data, unsigned len)
{
    unsigned value = 0;
    for (size_t i = 0; i < sizeof(header_filter) / sizeof(*header_filter); i++) {
        const struct sock_filter *op = &header_filter[i];
        switch (op->code) {
        case BPF_LD | BPF_W | BPF_ABS:
            assert(op->k == (unsigned)(SKF_AD_OFF + SKF_AD_PROTOCOL) ||
                   op->k == (unsigned)(SKF_AD_OFF + SKF_AD_PKTTYPE));
            value = op->k == (unsigned)(SKF_AD_OFF + SKF_AD_PROTOCOL) ? proto : direction;
            break;
        case BPF_LD | BPF_B | BPF_ABS:
            if (op->k >= len) return 0;
            value = data[op->k];
            break;
        case BPF_LD | BPF_H | BPF_ABS:
            if (op->k + 1 >= len) return 0;
            value = (unsigned)data[op->k] << 8 | data[op->k + 1];
            break;
        case BPF_ALU | BPF_AND | BPF_K:
            value &= op->k;
            break;
        case BPF_JMP | BPF_JEQ | BPF_K:
            i += value == op->k ? op->jt : op->jf;
            break;
        case BPF_JMP | BPF_JA:
            i += op->k;
            break;
        case BPF_RET | BPF_K:
            return op->k < len ? op->k : len;
        default:
            abort();
        }
    }
    abort();
}

static void check_peer(struct nets *nets, const char *ip, int expected)
{
    unsigned char addr[16];
    int ipv6 = strchr(ip, ':') != NULL;
    assert(inet_pton(ipv6 ? AF_INET6 : AF_INET, ip, addr) == 1);
    assert(local_peer(addr, ipv6 ? 16 : 4, nets) == expected);
}

static void check_frame(struct nets *nets, int ipv6, unsigned ancillary_proto,
                        unsigned cooked_proto, unsigned tags, int outgoing, int local)
{
    unsigned char buf[128] = {0};
    unsigned proto = ipv6 ? ETH_P_IPV6 : ETH_P_IP;
    for (unsigned i = 0; i < tags; i++) {
        unsigned inner = i + 1 < tags ? ETH_P_8021Q : proto;
        buf[4 * i + 2] = inner >> 8;
        buf[4 * i + 3] = inner;
    }
    unsigned char *network = buf + tags * 4;
    network[0] = ipv6 ? 0x60 : 0x45;
    unsigned size = ipv6 ? 16 : 4;
    unsigned from = ipv6 ? 8 : 12;
    unsigned char *host = network + from + (outgoing ? 0 : size);
    unsigned char *peer = network + from + (outgoing ? size : 0);
    int family = ipv6 ? AF_INET6 : AF_INET;
    assert(inet_pton(family, ipv6 ? "fd01::1" : "192.168.1.1", host) == 1);
    assert(inet_pton(family, ipv6 ? (local ? "2001:db8:1::cafe" : "2606:4700::1111") :
                                      (local ? "203.0.113.8" : "1.1.1.1"), peer) == 1);
    network[ipv6 ? 5 : 3] = ipv6 ? 60 : 100;
    unsigned snap = snapshot(ancillary_proto, outgoing ? PACKET_OUTGOING : PACKET_HOST,
                             buf, sizeof(buf));
    assert(snap == (ipv6 ? 40 : 20) + tags * 4);
    struct totals totals = {0};
    count_packet(buf, snap, 100 + tags * 4, cooked_proto, outgoing, nets, &totals);
    assert(totals.bytes[!local][outgoing] == 100);
    assert(totals.bytes[local][outgoing] == 0 && totals.bytes[!local][!outgoing] == 0);
}

int main(void)
{
    struct nets nets = {0};
    struct sockaddr_in address = {.sin_family = AF_INET}, mask = {.sin_family = AF_INET};
    assert(inet_pton(AF_INET, "203.0.113.250", &address.sin_addr) == 1);
    assert(inet_pton(AF_INET, "255.255.255.0", &mask.sin_addr) == 1);
    assert(add_prefix(&nets, (void *)&address, (void *)&mask) == 0);
    assert(add_prefix(&nets, (void *)&address, (void *)&mask) == 0 && nets.count == 1);
    struct sockaddr_in6 addr6 = {.sin6_family = AF_INET6}, mask6 = {.sin6_family = AF_INET6};
    assert(inet_pton(AF_INET6, "2001:db8:1::bbbb", &addr6.sin6_addr) == 1);
    assert(inet_pton(AF_INET6, "ffff:ffff:ffff:ffff::", &mask6.sin6_addr) == 1);
    assert(add_prefix(&nets, (void *)&addr6, (void *)&mask6) == 0);
    check_peer(&nets, "203.0.113.33", 1);
    check_peer(&nets, "203.0.114.33", 0);
    check_peer(&nets, "100.63.255.255", 0);
    check_peer(&nets, "100.64.0.0", 1);
    check_peer(&nets, "100.127.255.255", 1);
    check_peer(&nets, "100.128.0.0", 0);
    check_peer(&nets, "172.15.255.255", 0);
    check_peer(&nets, "172.16.0.0", 1);
    check_peer(&nets, "172.31.255.255", 1);
    check_peer(&nets, "172.32.0.0", 0);
    check_peer(&nets, "224.0.0.1", 1);
    check_peer(&nets, "255.255.255.255", 1);
    check_peer(&nets, "2001:db8:1::44", 1);
    check_peer(&nets, "2001:db8:2::44", 0);
    check_peer(&nets, "fc01::46", 1);
    check_peer(&nets, "fe80::46", 1);
    check_peer(&nets, "ff02::1", 1);
    for (int ipv6 = 0; ipv6 < 2; ipv6++) {
        unsigned proto = ipv6 ? ETH_P_IPV6 : ETH_P_IP;
        for (int outgoing = 0; outgoing < 2; outgoing++) {
            for (int local = 0; local < 2; local++) {
                check_frame(&nets, ipv6, proto, proto, 0, outgoing, local);
                /* Cooked data starts at IP even when outer VLAN metadata remains. */
                check_frame(&nets, ipv6, ETH_P_8021Q, proto, 0, outgoing, local);
            }
        }
        check_frame(&nets, ipv6, ETH_P_8021Q, proto, 1, 0, 1);
        check_frame(&nets, ipv6, ETH_P_8021AD, proto, 2, 0, 0);
    }
    unsigned char dummy[60] = {0};
    assert(snapshot(ETH_P_ARP, PACKET_BROADCAST, dummy, sizeof(dummy)) == 0);
    struct totals t = {0};
    count_packet(dummy, 1, 10, ETH_P_IP, 0, &nets, &t);
    assert(t.bytes[0][0] == 0 && t.bytes[1][0] == 0);
    dummy[0] = 0x45;
    dummy[3] = 28;
    count_packet(dummy, 20, 46, ETH_P_IP, 0, &nets, &t);
    assert(t.bytes[0][0] == 28);
    count_packet(dummy, 20, 32000, ETH_P_IP, 1, &nets, &t);
    assert(t.bytes[0][1] == 32000);
    free(nets.items);
    return 0;
}
