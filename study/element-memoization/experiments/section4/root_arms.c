// SPDX-License-Identifier: Apache-2.0
// Included by native_source.c in the root-specific build only.
// The root has positive child depth. Draw the kind exactly once per side.
// On an operation start its frame; on a direct leaf leave the draw pending.
static LEAF_STEP int child_kind(Source *s) {
    int k = pick(s, 4);
#ifdef TAIL_KIND
    // Keep push's original success result (zero) and negative errors.
    // The operation arm can then tail-call push directly.
    if (k < 0) return ERROR;
    if (k == 0) return 1;
    return push(s);
#else
    if (k <= 0) return k;
    return push(s) < 0 ? ERROR : 1;
#endif
}

#ifdef TAIL_KIND
#define IS_LEAF(k) ((k) != 0)
#else
#define IS_LEAF(k) ((k) == 0)
#endif

static LEAF_STEP int direct_leaf(Source *s) {
    int k = pick(s, 6);
    if (k < 0) return ERROR;
    COUNT(s, leaves_drawn);
    Frame *f = &s->path[0];
    f->v[f->used++] = Py_NewRef(PyTuple_GET_ITEM(s->leaves, k));
    return k;
}

// One step finishes the selected child or produces one new leaf. After
// rejection come back to this same step, without restarting the child.
#define FINISH() do {                              \
    do k = next_leaf(s); while (k >= 0);           \
    if (k != DONE) return ERROR;                   \
} while (0)

#define INSPECT(reject) do {                       \
    COUNT(s, checked);                             \
    if (k == I_INDEX) {                            \
        COUNT(s, switched);                        \
        goto reject;                               \
    }                                              \
} while (0)

#ifdef COMBINED
#define OBSERVE(reject) do {                       \
    FLAGS(next_leaf, reject);                      \
    if (k != DONE) return ERROR;                   \
} while (0)
#else
#define OBSERVE(reject) do {                       \
    while ((k = next_leaf(s)) >= 0)                \
        INSPECT(reject);                           \
    if (k != DONE) return ERROR;                   \
} while (0)
#endif

#define DRAW() do {                               \
    k = child_kind(s);                             \
    if (k < 0) return ERROR;                       \
} while (0)

#define DIRECT() do {                              \
    k = direct_leaf(s);                            \
    if (k < 0) return ERROR;                       \
} while (0)

#define PLAIN_CHILD() do {                         \
    DRAW();                                        \
    if (IS_LEAF(k)) DIRECT(); else FINISH();      \
} while (0)

static LEAF_STEP int ordinary(Source *s) {
    int k;
    PLAIN_CHILD();
    PLAIN_CHILD();
    return 0;
}

// Both requires two operations. The original leaf arm already rules it out.
static LEAF_STEP int require_both(Source *s) {
    int k;
    DRAW();
    if (IS_LEAF(k)) {
        DIRECT();
        COUNT(s, child_tests);
        goto raw_right;
    }
    OBSERVE(rest_left);
    DRAW();
    if (IS_LEAF(k)) {
        DIRECT();
        COUNT(s, child_tests);
        return 0;
    }
    OBSERVE(rest_right);
    return 1;

rest_left:
    FINISH();
raw_right:
    PLAIN_CHILD();
    return 0;
rest_right:
    FINISH();
    return 0;
}

// With just one operation, let the original grandchild check decide.
// Keep the type information in the branches, never in the operand frames.
static LEAF_STEP int watch(Source *s) {
    int k;
    DRAW();
    if (IS_LEAF(k)) {
        DIRECT();
        INSPECT(raw_right);
        DRAW();
        if (IS_LEAF(k)) {
            DIRECT();
            COUNT(s, child_tests);
            return 0;
        }
        OBSERVE(rest_right);
        return 3;  // inspect right grandchildren
    }
    OBSERVE(rest_left);
    DRAW();
    if (IS_LEAF(k)) {
        DIRECT();
        INSPECT(skip);
        return 2;  // inspect left grandchildren
    }
    OBSERVE(rest_right);
    return 1;

rest_left:
    FINISH();
raw_right:
    PLAIN_CHILD();
    return 0;
rest_right:
    FINISH();
skip:
    return 0;
}
