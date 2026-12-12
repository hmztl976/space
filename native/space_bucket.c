#include "space_bucket.h"

#include <stdlib.h>
#include <string.h>

typedef struct BucketNode {
    wchar_t *key;
    uint64_t size;
    struct BucketNode *next;
} BucketNode;

struct SpaceBucketMap {
    BucketNode **slots;
    size_t slot_count;
};

static uint64_t hash_key_lower(const wchar_t *s) {
    uint64_t h = 14695981039346656037ULL;
    for (; *s; ++s) {
        wchar_t c = *s;
        if (c >= L'A' && c <= L'Z') c = (wchar_t)(c + (L'a' - L'A'));
        h ^= (uint64_t)c;
        h *= 1099511628211ULL;
    }
    return h;
}

static wchar_t *wcsdup_lowerpath(const wchar_t *s) {
    size_t n = wcslen(s);
    wchar_t *out = (wchar_t *)malloc((n + 1) * sizeof(wchar_t));
    if (!out) return NULL;
    for (size_t i = 0; i <= n; ++i) {
        wchar_t c = s[i];
        if (c >= L'A' && c <= L'Z') c = (wchar_t)(c + (L'a' - L'A'));
        out[i] = c;
    }
    return out;
}

static int ensure_slot_capacity(SpaceBucketMap *map, size_t min_slots) {
    size_t want = map->slot_count ? map->slot_count : 64;
    while (want < min_slots) want *= 2;
    if (want == map->slot_count) return 1;
    BucketNode **ns = (BucketNode **)calloc(want, sizeof(BucketNode *));
    if (!ns) return 0;
    if (map->slots) {
        for (size_t i = 0; i < map->slot_count; ++i) {
            BucketNode *node = map->slots[i];
            while (node) {
                BucketNode *next = node->next;
                uint64_t h = hash_key_lower(node->key);
                size_t idx = (size_t)(h & (want - 1));
                node->next = ns[idx];
                ns[idx] = node;
                node = next;
            }
        }
        free(map->slots);
    }
    map->slots = ns;
    map->slot_count = want;
    return 1;
}

SpaceBucketMap *space_bucket_create(void) {
    SpaceBucketMap *m = (SpaceBucketMap *)calloc(1, sizeof(SpaceBucketMap));
    if (!m) return NULL;
    if (!ensure_slot_capacity(m, 64)) {
        free(m);
        return NULL;
    }
    return m;
}

void space_bucket_free(SpaceBucketMap *map) {
    if (!map) return;
    if (map->slots) {
        for (size_t i = 0; i < map->slot_count; ++i) {
            BucketNode *node = map->slots[i];
            while (node) {
                BucketNode *next = node->next;
                free(node->key);
                free(node);
                node = next;
            }
        }
        free(map->slots);
    }
    free(map);
}

void space_bucket_add(SpaceBucketMap *map, const wchar_t *child_path_norm, uint64_t size) {
    BucketNode *node;
    uint64_t h;
    size_t idx;
    wchar_t *copy;

    if (!map || !child_path_norm) return;

    if (map->slot_count < 64) {
        if (!ensure_slot_capacity(map, 64)) return;
    }

    h = hash_key_lower(child_path_norm);
    idx = (size_t)(h & (map->slot_count - 1));

    for (node = map->slots[idx]; node; node = node->next) {
        if (_wcsicmp(node->key, child_path_norm) == 0) {
            node->size += size;
            return;
        }
    }

    copy = wcsdup_lowerpath(child_path_norm);
    if (!copy) return;
    node = (BucketNode *)calloc(1, sizeof(BucketNode));
    if (!node) {
        free(copy);
        return;
    }
    node->key = copy;
    node->size = size;
    node->next = map->slots[idx];
    map->slots[idx] = node;
}

void space_bucket_foreach(SpaceBucketMap *map, SpaceBucketIterFn fn, void *ctx) {
    if (!map || !fn || !map->slots) return;
    for (size_t i = 0; i < map->slot_count; ++i) {
        BucketNode *node = map->slots[i];
        while (node) {
            fn(node->key, node->size, ctx);
            node = node->next;
        }
    }
}