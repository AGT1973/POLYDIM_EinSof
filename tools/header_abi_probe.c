#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdalign.h>

typedef struct {
    uint32_t magic;
    uint32_t version;
    uint32_t D;
    uint32_t k;
    double isometry_error;
    double latency_us;
    uint64_t timestamp_ns;
    uint64_t heartbeat_ns;
    uint64_t sequence;
    uint64_t mac64;
} __attribute__((aligned(64))) AtelierSlabHeaderC;

_Static_assert(sizeof(AtelierSlabHeaderC) == 64, "sizeof(AtelierSlabHeaderC) != 64");
_Static_assert(alignof(AtelierSlabHeaderC) == 64, "alignof(AtelierSlabHeaderC) != 64");

int main(void) {
    printf(
        "{\"lang\":\"c\",\"sizeof\":%zu,\"alignof\":%zu,\"offsets\":{\"magic\":%zu,\"version\":%zu,\"D\":%zu,\"k\":%zu,\"isometry_error\":%zu,\"latency_us\":%zu,\"timestamp_ns\":%zu,\"heartbeat_ns\":%zu,\"sequence\":%zu,\"mac64\":%zu}}\n",
        sizeof(AtelierSlabHeaderC),
        alignof(AtelierSlabHeaderC),
        offsetof(AtelierSlabHeaderC, magic),
        offsetof(AtelierSlabHeaderC, version),
        offsetof(AtelierSlabHeaderC, D),
        offsetof(AtelierSlabHeaderC, k),
        offsetof(AtelierSlabHeaderC, isometry_error),
        offsetof(AtelierSlabHeaderC, latency_us),
        offsetof(AtelierSlabHeaderC, timestamp_ns),
        offsetof(AtelierSlabHeaderC, heartbeat_ns),
        offsetof(AtelierSlabHeaderC, sequence),
        offsetof(AtelierSlabHeaderC, mac64)
    );
    return 0;
}
