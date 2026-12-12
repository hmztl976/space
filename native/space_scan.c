#include "space_scan.h"

#include <stdlib.h>
#include <string.h>

#include "Everything.h"

#ifndef EVERYTHING_REQUEST_FULL_PATH_AND_FILE_NAME
#define EVERYTHING_REQUEST_FULL_PATH_AND_FILE_NAME 0x00000004
#endif

#define EVERYTHING_MAX_RESULTS 0xFFFFFFFFu

typedef struct {
    wchar_t *child_full;
    const wchar_t *seg_start;
    size_t seg_len;
    uint64_t size;
} ChildHint;

static int wcsnicmp_simple(const wchar_t *a, const wchar_t *b, size_t n) {
    for (size_t i = 0; i < n; ++i) {
        wchar_t ca = a[i];
        wchar_t cb = b[i];
        if (ca >= L'A' && ca <= L'Z') ca = (wchar_t)(ca + (L'a' - L'A'));
        if (cb >= L'A' && cb <= L'Z') cb = (wchar_t)(cb + (L'a' - L'A'));
        if (ca != cb) return (int)(ca - cb);
        if (ca == L'\0') return 0;
    }
    return 0;
}

static int ensure_parent_prefix(wchar_t *out, size_t out_chars, const wchar_t *parent) {
    size_t len = wcslen(parent);
    if (len >= out_chars) return 0;
    wcscpy_s(out, out_chars, parent);
    if (len > 0 && out[len - 1] != L'\\') {
        if (len + 1 >= out_chars) return 0;
        wcscat_s(out, out_chars, L"\\");
    }
    return 1;
}

static int direct_push(DirectFileList *list, const wchar_t *path, uint64_t size) {
    wchar_t *copy;
    if (list->count >= list->capacity) {
        size_t nc = list->capacity ? list->capacity * 2 : 64;
        DirectFile *ni = (DirectFile *)realloc(list->items, nc * sizeof(DirectFile));
        if (!ni) return 0;
        list->items = ni;
        list->capacity = nc;
    }
    copy = (wchar_t *)malloc((wcslen(path) + 1) * sizeof(wchar_t));
    if (!copy) return 0;
    wcscpy_s(copy, wcslen(path) + 1, path);
    list->items[list->count].path = copy;
    list->items[list->count].size = size;
    list->count++;
    return 1;
}

static void direct_free(DirectFileList *list) {
    size_t i;
    if (!list) return;
    for (i = 0; i < list->count; ++i) free(list->items[i].path);
    free(list->items);
    list->items = NULL;
    list->count = list->capacity = 0;
}

static void child_hints_free(ChildHint *hints, size_t n) {
    size_t i;
    if (!hints) return;
    for (i = 0; i < n; ++i) free(hints[i].child_full);
    free(hints);
}

static ChildHint *child_hints_build(const wchar_t *parent_prefix, const wchar_t *const *paths, size_t n, size_t *out_n) {
    ChildHint *hints;
    size_t i;
    size_t plen = wcslen(parent_prefix);

    *out_n = 0;
    if (!paths || n == 0) return NULL;

    hints = (ChildHint *)calloc(n, sizeof(ChildHint));
    if (!hints) return NULL;

    for (i = 0; i < n; ++i) {
        const wchar_t *full = paths[i];
        wchar_t *copy;
        const wchar_t *rest;
        const wchar_t *slash;
        size_t seg_len;

        if (!full) continue;
        copy = (wchar_t *)malloc((wcslen(full) + 1) * sizeof(wchar_t));
        if (!copy) continue;
        wcscpy_s(copy, wcslen(full) + 1, full);

        if (wcsnicmp_simple(copy, parent_prefix, plen) != 0) {
            free(copy);
            continue;
        }
        rest = copy + plen;
        if (rest[0] == L'\\') rest++;
        slash = wcschr(rest, L'\\');
        seg_len = slash ? (size_t)(slash - rest) : wcslen(rest);
        if (seg_len == 0) {
            free(copy);
            continue;
        }

        hints[*out_n].child_full = copy;
        hints[*out_n].seg_start = rest;
        hints[*out_n].seg_len = seg_len;
        hints[*out_n].size = 0;
        (*out_n)++;
    }
    return hints;
}

static void add_to_hint_or_bucket(
    ChildHint *hints,
    size_t hint_count,
    SpaceBucketMap *buckets,
    const wchar_t *parent_prefix,
    const wchar_t *rest,
    size_t seg_len,
    uint64_t size
) {
    size_t i;
    wchar_t child[32768];
    size_t plen;
    size_t pt_len;

    for (i = 0; i < hint_count; ++i) {
        if (hints[i].seg_len == seg_len &&
            wcsnicmp_simple(rest, hints[i].seg_start, seg_len) == 0) {
            hints[i].size += size;
            return;
        }
    }

    plen = wcslen(parent_prefix);
    pt_len = plen > 0 && parent_prefix[plen - 1] == L'\\' ? plen - 1 : plen;
    if (pt_len + 1 + seg_len + 1 > 32768) return;
    wcsncpy_s(child, 32768, parent_prefix, pt_len);
    child[pt_len] = L'\0';
    wcscat_s(child, 32768, L"\\");
    wcsncat_s(child, 32768, rest, seg_len);
    space_bucket_add(buckets, child, size);
}

static void process_file_path_ex(
    const wchar_t *parent_prefix,
    const wchar_t *full_path,
    uint64_t size,
    ChildHint *hints,
    size_t hint_count,
    SpaceScanOutput *out
) {
    size_t plen = wcslen(parent_prefix);
    const wchar_t *rest;
    const wchar_t *slash;
    size_t seg_len;

    if (wcsnicmp_simple(full_path, parent_prefix, plen) != 0) return;

    rest = full_path + plen;
    if (rest[0] == L'\0') return;

    slash = wcschr(rest, L'\\');
    if (!slash) {
        direct_push(&out->direct, full_path, size);
        return;
    }

    seg_len = (size_t)(slash - rest);
    if (seg_len == 0) return;

    if (hint_count > 0) {
        add_to_hint_or_bucket(hints, hint_count, out->buckets, parent_prefix, rest, seg_len, size);
    } else {
        wchar_t child[32768];
        size_t pt_len = plen > 0 && parent_prefix[plen - 1] == L'\\' ? plen - 1 : plen;
        if (pt_len + 1 + seg_len + 1 > 32768) return;
        wcsncpy_s(child, 32768, parent_prefix, pt_len);
        child[pt_len] = L'\0';
        wcscat_s(child, 32768, L"\\");
        wcsncat_s(child, 32768, rest, seg_len);
        space_bucket_add(out->buckets, child, size);
    }
}

static void flush_hints_to_buckets(ChildHint *hints, size_t hint_count, SpaceBucketMap *buckets) {
    size_t i;
    for (i = 0; i < hint_count; ++i) {
        if (hints[i].size > 0) space_bucket_add(buckets, hints[i].child_full, hints[i].size);
    }
}

int space_scan_under_parent_ex(
    const wchar_t *parent,
    const wchar_t *const *child_paths,
    size_t child_count,
    SpaceScanOutput *out
) {
    wchar_t parent_prefix[32768];
    wchar_t search[32770];
    DWORD i;
    DWORD count;
    ChildHint *hints = NULL;
    size_t hint_count = 0;
    size_t plen_fixed;

    memset(out, 0, sizeof(*out));
    out->buckets = space_bucket_create();
    if (!out->buckets) return 0;

    if (!ensure_parent_prefix(parent_prefix, 32768, parent)) {
        space_bucket_free(out->buckets);
        memset(out, 0, sizeof(*out));
        return 0;
    }

    hints = child_hints_build(parent_prefix, child_paths, child_count, &hint_count);

    if (swprintf_s(search, 32770, L"file:\"%s\"", parent_prefix) < 0) {
        child_hints_free(hints, hint_count);
        space_bucket_free(out->buckets);
        memset(out, 0, sizeof(*out));
        return 0;
    }

    Everything_Reset();
    Everything_SetSearchW(search);
    Everything_SetRequestFlags(
        EVERYTHING_REQUEST_FULL_PATH_AND_FILE_NAME | EVERYTHING_REQUEST_SIZE);
    Everything_SetSort(EVERYTHING_SORT_NAME_ASCENDING);
    Everything_SetMax(EVERYTHING_MAX_RESULTS);
    if (!Everything_QueryW(TRUE)) {
        child_hints_free(hints, hint_count);
        space_bucket_free(out->buckets);
        memset(out, 0, sizeof(*out));
        return 0;
    }

    plen_fixed = wcslen(parent_prefix);
    count = Everything_GetNumResults();
    for (i = 0; i < count; ++i) {
        wchar_t full[32768];
        LARGE_INTEGER sz;
        uint64_t file_size = 0;

        if (Everything_GetResultFullPathNameW(i, full, 32768) == 0) continue;
        if (Everything_GetResultSize(i, &sz)) {
            if (sz.QuadPart > 0) file_size = (uint64_t)sz.QuadPart;
        }
        out->total_bytes += file_size;
        out->file_count++;
        process_file_path_ex(parent_prefix, full, file_size, hints, hint_count, out);
    }

    Everything_Reset();

    if (hint_count > 0) flush_hints_to_buckets(hints, hint_count, out->buckets);

    child_hints_free(hints, hint_count);
    (void)plen_fixed;
    return 1;
}

int space_scan_under_parent(const wchar_t *parent, SpaceScanOutput *out) {
    return space_scan_under_parent_ex(parent, NULL, 0, out);
}

void space_scan_output_free(SpaceScanOutput *out) {
    if (!out) return;
    space_bucket_free(out->buckets);
    direct_free(&out->direct);
    memset(out, 0, sizeof(*out));
}