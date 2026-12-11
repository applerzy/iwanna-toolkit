/* The runner's reversible byte transforms. No game code is executed here. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdint.h>
#include <string.h>

static uint32_t load32(const unsigned char *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
           (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void store32(unsigned char *p, uint32_t v) {
    p[0] = (unsigned char)v; p[1] = (unsigned char)(v >> 8);
    p[2] = (unsigned char)(v >> 16); p[3] = (unsigned char)(v >> 24);
}
static uint32_t bswap32(uint32_t v) {
    return (v >> 24) | ((v >> 8) & 0xff00) |
           ((v << 8) & 0xff0000) | (v << 24);
}

static PyObject *swap_transform(PyObject *self, PyObject *args) {
    Py_buffer data, table;
    Py_ssize_t pos, size, i, j;
    int inverse;
    unsigned char reverse[256], seen[256] = {0}, *p, t;
    if (!PyArg_ParseTuple(args, "w*nny*p", &data, &pos, &size, &table, &inverse))
        return NULL;
    if (pos < 0 || size < 0 || pos > data.len || size > data.len - pos || table.len != 256) {
        PyErr_SetString(PyExc_ValueError, "invalid swap span/table");
        goto done;
    }
    for (i = 0; i < 256; ++i) {
        t = ((unsigned char *)table.buf)[i];
        if (seen[t]) {
            PyErr_SetString(PyExc_ValueError, "swap table is not a permutation");
            goto done;
        }
        seen[t] = 1; reverse[t] = (unsigned char)i;
    }
    p = (unsigned char *)data.buf + pos;
    Py_BEGIN_ALLOW_THREADS
    if (inverse) {
        for (i = 0; i < size; ++i) {
            j = i - ((unsigned char *)table.buf)[i & 255];
            if (j < 0) j = 0;
            t = p[i]; p[i] = p[j]; p[j] = t;
        }
        for (i = 1; i < size; ++i)
            p[i] = ((unsigned char *)table.buf)[(p[i] + p[i - 1] + i) & 255];
    } else {
        for (i = size - 1; i > 0; --i)
            p[i] = (unsigned char)(reverse[p[i]] - p[i - 1] - i);
        for (i = size - 1; i >= 0; --i) {
            j = i - ((unsigned char *)table.buf)[i & 255];
            if (j < 0) j = 0;
            t = p[i]; p[i] = p[j]; p[j] = t;
        }
    }
    Py_END_ALLOW_THREADS
done:
    PyBuffer_Release(&table); PyBuffer_Release(&data);
    if (PyErr_Occurred()) return NULL;
    Py_RETURN_NONE;
}

static PyObject *xor_transform(PyObject *self, PyObject *args) {
    Py_buffer data;
    Py_ssize_t offset, i, j = 0, count;
    unsigned long s1, s2;
    uint32_t *mult, a, b, mask;
    PyObject *values, *seq;
    if (!PyArg_ParseTuple(args, "w*kkOn", &data, &s1, &s2, &values, &offset)) return NULL;
    seq = PySequence_Fast(values, "multipliers must be a sequence");
    if (!seq) { PyBuffer_Release(&data); return NULL; }
    count = PySequence_Fast_GET_SIZE(seq);
    if (offset < 0 || offset >= data.len || count == 0 || count % 2) {
        PyErr_SetString(PyExc_ValueError, "invalid XOR span/multipliers");
        Py_DECREF(seq); PyBuffer_Release(&data); return NULL;
    }
    mult = PyMem_New(uint32_t, count);
    if (!mult) { Py_DECREF(seq); PyBuffer_Release(&data); return PyErr_NoMemory(); }
    for (i = 0; i < count; ++i)
        mult[i] = (uint32_t)PyLong_AsUnsignedLongMask(PySequence_Fast_GET_ITEM(seq, i));
    Py_DECREF(seq);
    if (PyErr_Occurred()) { PyMem_Free(mult); PyBuffer_Release(&data); return NULL; }
    a = (uint32_t)s1; b = (uint32_t)s2;
    Py_BEGIN_ALLOW_THREADS
    for (i = offset; i + 5 < data.len; i += 4) {
        a = (a & 65535) * mult[j] + (a >> 16);
        b = (b & 65535) * mult[j + 1] + (b >> 16);
        j += 2; if (j == count) j = 0;
        mask = ((a & 65535) << 16) | (b & 65535);
        store32((unsigned char *)data.buf + i, load32((unsigned char *)data.buf + i) ^ mask);
    }
    Py_END_ALLOW_THREADS
    PyMem_Free(mult); PyBuffer_Release(&data); Py_RETURN_NONE;
}

static PyObject *antidec_transform(PyObject *self, PyObject *args) {
    Py_buffer data;
    Py_ssize_t header, i;
    unsigned long xor, add, sub;
    uint32_t x, a, s, v;
    int inverse;
    if (!PyArg_ParseTuple(args, "w*nkkkp", &data, &header, &xor, &add, &sub, &inverse)) return NULL;
    if (header < 4 || header > data.len - 16) {
        PyBuffer_Release(&data); PyErr_SetString(PyExc_ValueError, "invalid antidec header"); return NULL;
    }
    x = (uint32_t)xor; a = (uint32_t)add; s = (uint32_t)sub;
    Py_BEGIN_ALLOW_THREADS
    for (i = data.len - 4; i >= header - 4; i -= 4) {
        v = load32((unsigned char *)data.buf + i);
        v = inverse ? (bswap32(v) - a) ^ x : bswap32((v ^ x) + a);
        store32((unsigned char *)data.buf + i, v);
        x -= s; a = bswap32(a) + 1;
    }
    Py_END_ALLOW_THREADS
    PyBuffer_Release(&data); Py_RETURN_NONE;
}

static PyMethodDef methods[] = {
    {"swap_transform", swap_transform, METH_VARARGS, NULL},
    {"xor_transform", xor_transform, METH_VARARGS, NULL},
    {"antidec_transform", antidec_transform, METH_VARARGS, NULL},
    {NULL, NULL, 0, NULL}
};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_crypto", NULL, -1, methods};
PyMODINIT_FUNC PyInit__crypto(void) { return PyModule_Create(&module); }
