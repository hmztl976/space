#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include "space_scan.h"

typedef struct {
    PyObject *dict;
} BucketBuildCtx;

static void bucket_to_dict_cb(const wchar_t *key, uint64_t size, void *ctx) {
    BucketBuildCtx *b = (BucketBuildCtx *)ctx;
    PyObject *py_key = PyUnicode_FromWideChar(key, -1);
    PyObject *py_size;
    if (!py_key) return;
    py_size = PyLong_FromUnsignedLongLong(size);
    if (!py_size) {
        Py_DECREF(py_key);
        return;
    }
    PyDict_SetItem(b->dict, py_key, py_size);
    Py_DECREF(py_key);
    Py_DECREF(py_size);
}

static int collect_child_paths(PyObject *py_children, wchar_t ***paths_out, size_t *count_out) {
    Py_ssize_t n;
    wchar_t **paths;
    Py_ssize_t i;

    *paths_out = NULL;
    *count_out = 0;
    if (!py_children || py_children == Py_None) return 1;

    if (!PySequence_Check(py_children)) {
        PyErr_SetString(PyExc_TypeError, "child_paths must be a sequence");
        return 0;
    }
    n = PySequence_Length(py_children);
    if (n < 0) return 0;
    if (n == 0) return 1;

    paths = (wchar_t **)calloc((size_t)n, sizeof(wchar_t *));
    if (!paths) {
        PyErr_NoMemory();
        return 0;
    }

    for (i = 0; i < n; ++i) {
        PyObject *item = PySequence_GetItem(py_children, i);
        wchar_t *ws;
        if (!item) goto fail;
        if (!PyUnicode_Check(item)) {
            Py_DECREF(item);
            goto fail;
        }
        ws = PyUnicode_AsWideCharString(item, NULL);
        Py_DECREF(item);
        if (!ws) goto fail;
        paths[(size_t)i] = ws;
    }
    *paths_out = paths;
    *count_out = (size_t)n;
    return 1;

fail:
    {
        Py_ssize_t j;
        for (j = 0; j < i; ++j) PyMem_Free(paths[j]);
    }
    free(paths);
    return 0;
}

static void free_child_paths(wchar_t **paths, size_t count) {
    size_t i;
    if (!paths) return;
    for (i = 0; i < count; ++i) PyMem_Free(paths[i]);
    free(paths);
}

static PyObject *scan_under_parent(PyObject *self, PyObject *args, PyObject *kwargs) {
    PyObject *py_parent;
    PyObject *py_children = Py_None;
    wchar_t *parent;
    wchar_t **child_paths = NULL;
    size_t child_count = 0;
    SpaceScanOutput out;
    PyObject *result;
    PyObject *folder_buckets;
    PyObject *direct_files;
    BucketBuildCtx bctx;
    int ok;

    static char *kwlist[] = {"parent", "child_paths", NULL};
    (void)self;
    if (!PyArg_ParseTupleAndKeywords(args, kwargs, "U|O", kwlist, &py_parent, &py_children)) {
        return NULL;
    }

    if (!collect_child_paths(py_children, &child_paths, &child_count)) return NULL;

    parent = PyUnicode_AsWideCharString(py_parent, NULL);
    if (!parent) {
        free_child_paths(child_paths, child_count);
        return NULL;
    }

    Py_BEGIN_ALLOW_THREADS
    ok = space_scan_under_parent_ex(parent, (const wchar_t *const *)child_paths, child_count, &out);
    Py_END_ALLOW_THREADS

    PyMem_Free(parent);
    free_child_paths(child_paths, child_count);

    if (!ok) {
        PyErr_SetString(PyExc_RuntimeError, "Everything scan failed");
        return NULL;
    }

    result = PyDict_New();
    folder_buckets = PyDict_New();
    direct_files = PyList_New(0);
    if (!result || !folder_buckets || !direct_files) {
        Py_XDECREF(result);
        Py_XDECREF(folder_buckets);
        Py_XDECREF(direct_files);
        space_scan_output_free(&out);
        return PyErr_NoMemory();
    }

    PyDict_SetItemString(
        result, "total_bytes", PyLong_FromUnsignedLongLong(out.total_bytes));
    PyDict_SetItemString(
        result, "file_count", PyLong_FromUnsignedLong((unsigned long)out.file_count));
    PyDict_SetItemString(result, "folder_buckets", folder_buckets);
    PyDict_SetItemString(result, "direct_files", direct_files);
    Py_DECREF(folder_buckets);
    Py_DECREF(direct_files);

    bctx.dict = PyDict_GetItemString(result, "folder_buckets");
    space_bucket_foreach(out.buckets, bucket_to_dict_cb, &bctx);

    direct_files = PyDict_GetItemString(result, "direct_files");
    for (size_t i = 0; i < out.direct.count; ++i) {
        PyObject *tuple = Py_BuildValue(
            "UK",
            out.direct.items[i].path,
            out.direct.items[i].size);
        if (!tuple) break;
        PyList_Append(direct_files, tuple);
        Py_DECREF(tuple);
    }

    space_scan_output_free(&out);
    return result;
}

static PyMethodDef methods[] = {
    {"scan_under_parent", (PyCFunction)scan_under_parent, METH_VARARGS | METH_KEYWORDS,
     "Scan indexed files under parent; optional child_paths for fast bucketing"},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef module_def = {
    PyModuleDef_HEAD_INIT,
    .m_name = "space._space_native",
    .m_doc = "Everything index scan (C)",
    .m_size = -1,
    .m_methods = methods,
};

PyMODINIT_FUNC PyInit__space_native(void) {
    return PyModule_Create(&module_def);
}