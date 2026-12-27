// SPDX-License-Identifier: Apache-2.0
// Private CPython experiment. One owner per live operand, borrowed draw tables.
#define PY_SSIZE_T_CLEAN
#include <Python.h>

enum { DONE = -1, ERROR = -3, I_INDEX = 1, LIMIT = 5 };
typedef struct {
    PyObject *v[3];
    int used;
} Frame;
typedef struct {
    Frame path[LIMIT];
#ifdef RECORD
    int pushes, joins, leaves_drawn, checked, switched, child_tests;
#endif
    int height, limit;
    PyObject *range, *leaves, *ops;
} Source;

#ifdef RECORD
#define COUNT(s, name) (++(s)->name)
#else
#define COUNT(s, name) ((void)0)
#endif

static int pick(Source *s, int n) {
    PyObject *v = PyObject_CallFunction(s->range, "i", n);
    if (!v) return ERROR;
    long k = PyLong_AsLong(v);
    Py_DECREF(v);
    if (k < 0 || k >= n) {
        if (!PyErr_Occurred()) PyErr_SetString(PyExc_ValueError, "bad draw");
        return ERROR;
    }
    return (int)k;
}

static int push(Source *s) {
    int k = pick(s, 2);
    if (k < 0) return ERROR;
    COUNT(s, pushes);
    Frame *f = &s->path[s->height++];
    f->v[0] = Py_NewRef(PyTuple_GET_ITEM(s->ops, k));
    f->used = 1;
    return 0;
}

// A step completes any ready triples, then descends until one new leaf.
// Its ordinary return is the index already used to select that leaf.
// For Both, a leaf directly below the root also exits the observer.
static inline __attribute__((always_inline)) int advance(Source *s, int both) {
    Frame *f = &s->path[s->height - 1];
    while (f->used == 3) {
        if (s->height == 1) return DONE;
        PyObject *node = PyTuple_New(3);
        if (!node) return ERROR;
        for (int j = 0; j < 3; j++) PyTuple_SET_ITEM(node, j, f->v[j]);
        COUNT(s, joins);
        s->height--;
        f--;
        f->v[f->used++] = node;
    }
    while (s->height < s->limit) {
        int kind = pick(s, 4);
        if (kind < 0) return ERROR;
        if (!kind) break;
        if (push(s) < 0) return ERROR;
        f++;
    }
    int leaf = pick(s, 6);
    if (leaf < 0) return ERROR;
    COUNT(s, leaves_drawn);
    f->v[f->used++] = Py_NewRef(PyTuple_GET_ITEM(s->leaves, leaf));
    return both && f == s->path ? I_INDEX : leaf;
}

// Keep the draw and decision boundaries visible in the optimized binary.
// All three consumers return the same width and use the same exit lookup.
#define LEAF_STEP __attribute__((noinline, noclone))
static LEAF_STEP int next_leaf(Source *s) { return advance(s, 0); }
static LEAF_STEP int next_both(Source *s) { return advance(s, 1); }

static LEAF_STEP int ordinary(Source *s) {
    int k;
    do k = next_leaf(s); while (k >= 0);
    return k + 1;
}

// DONE + 2 selects the checked exit. DONE + 1 selects the ordinary exit.
// ERROR stays negative in both cases. The final DONE is not a leaf.
#define WATCH(name, step)                          \
static LEAF_STEP int name(Source *s) {              \
    int k;                                         \
    while ((k = step(s)) >= 0) {                   \
        COUNT(s, checked);                         \
        if (k == I_INDEX) {                        \
            COUNT(s, switched);                    \
            do k = next_leaf(s); while (k >= 0);   \
            return k + 1;                          \
        }                                          \
    }                                              \
    return k + 2;                                  \
}
WATCH(watch, next_leaf)
WATCH(require_both, next_both)

// Alternative for Both. Inspect only the two completed children on clean T.
static LEAF_STEP int late_both(Source *s) {
    int clean = watch(s);
    if (clean <= 0) return clean;
    COUNT(s, child_tests);
    if (!PyTuple_CheckExact(s->path[0].v[1])) return 0;
    COUNT(s, child_tests);
    return PyTuple_CheckExact(s->path[0].v[2]);
}

typedef int (*Consumer)(Source *);

static PyObject *generate(PyObject *args, Consumer consume) {
    PyObject *g, *result = NULL;
    int limit;
    if (!PyArg_ParseTuple(args, "Oi", &g, &limit)) return NULL;
    if (limit < 2 || limit > LIMIT) {
        PyErr_SetString(PyExc_ValueError, "unsupported T depth");
        return NULL;
    }
    PyObject *config = PyObject_GetAttrString(g, "_native");
    if (!config) return NULL;
    Source s = {.limit = limit};
    PyObject *ends;
    if (!PyTuple_Check(config)) {
        PyErr_SetString(PyExc_TypeError, "expected tuple");
        goto done;
    }
    if (!PyArg_ParseTuple(config, "O!O!O!", &PyTuple_Type, &s.leaves,
                          &PyTuple_Type, &s.ops, &PyTuple_Type, &ends))
        goto done;
    if (PyTuple_GET_SIZE(s.leaves) != 6 || PyTuple_GET_SIZE(s.ops) != 2 ||
        PyTuple_GET_SIZE(ends) != 2) {
        PyErr_SetString(PyExc_ValueError, "bad grammar");
        goto done;
    }
    PyObject *rng = PyObject_GetAttrString(g, "rng");
    if (!rng) goto done;
    s.range = PyObject_GetAttrString(rng, "randrange");
    Py_DECREF(rng);
    if (!s.range || push(&s) < 0) goto done;
    int choice = consume(&s);
    if (choice >= 0) {
#ifdef RECORD
        PyObject *trace = Py_BuildValue("(iiiiii)", s.pushes, s.joins, s.leaves_drawn,
                                        s.checked, s.switched, s.child_tests);
        if (!trace) goto done;
        int ok = PyObject_SetAttrString(g, "_trace", trace);
        Py_DECREF(trace);
        if (ok < 0) goto done;
#endif
        Frame *root = &s.path[0];
        PyObject *argv[] = {g, root->v[0], root->v[1], root->v[2]};
        result = PyObject_Vectorcall(PyTuple_GET_ITEM(ends, choice), argv, 4, NULL);
    }
done:
    for (int i = 0; i < s.height; i++)
        while (s.path[i].used) {
            --s.path[i].used;
            Py_DECREF(s.path[i].v[s.path[i].used]);
        }
    Py_XDECREF(s.range);
    Py_DECREF(config);
    return result;
}

#define ENTRY(name, kernel)                                               \
static PyObject *name(PyObject *self, PyObject *args) {                    \
    (void)self;                                                            \
    return generate(args, kernel);                                         \
}
ENTRY(raw, ordinary)
ENTRY(single, watch)
ENTRY(both, require_both)
ENTRY(late, late_both)

static PyMethodDef methods[] = {
    {"raw", raw, METH_VARARGS, NULL},
    {"single", single, METH_VARARGS, NULL},
    {"both", both, METH_VARARGS, NULL},
    {"late", late, METH_VARARGS, NULL},
    {NULL, NULL, 0, NULL}
};
#ifdef RECORD
#define NAME "_count_source"
#define INIT PyInit__count_source
#else
#define NAME "_native_source"
#define INIT PyInit__native_source
#endif

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, .m_name = NAME, .m_size = -1, .m_methods = methods
};
PyMODINIT_FUNC INIT(void) { return PyModule_Create(&module); }
