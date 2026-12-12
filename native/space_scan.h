#ifndef SPACE_SCAN_H
#define SPACE_SCAN_H

#include <stdint.h>

#include "space_bucket.h"

typedef struct DirectFile {
    wchar_t *path;
    uint64_t size;
} DirectFile;

typedef struct DirectFileList {
    DirectFile *items;
    size_t count;
    size_t capacity;
} DirectFileList;

typedef struct SpaceScanOutput {
    uint64_t total_bytes;
    uint32_t file_count;
    SpaceBucketMap *buckets;
    DirectFileList direct;
} SpaceScanOutput;

int space_scan_under_parent(const wchar_t *parent, SpaceScanOutput *out);
int space_scan_under_parent_ex(
    const wchar_t *parent,
    const wchar_t *const *child_paths,
    size_t child_count,
    SpaceScanOutput *out
);
void space_scan_output_free(SpaceScanOutput *out);

#endif