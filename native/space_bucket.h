#ifndef SPACE_BUCKET_H
#define SPACE_BUCKET_H

#include <stdint.h>
#include <wchar.h>

typedef struct SpaceBucketMap SpaceBucketMap;

SpaceBucketMap *space_bucket_create(void);
void space_bucket_free(SpaceBucketMap *map);
void space_bucket_add(SpaceBucketMap *map, const wchar_t *child_path_norm, uint64_t size);

typedef void (*SpaceBucketIterFn)(const wchar_t *key, uint64_t size, void *ctx);
void space_bucket_foreach(SpaceBucketMap *map, SpaceBucketIterFn fn, void *ctx);

#endif